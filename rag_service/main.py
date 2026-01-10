import os
import shutil
import gc
import logging
import sys
import numpy as np
from typing import List, Dict, Any

from fastapi import FastAPI, UploadFile, File, HTTPException
from pydantic import BaseModel

# --- LANGCHAIN IMPORTS ---
from langchain_community.document_loaders import PyPDFLoader, TextLoader, Docx2txtLoader
from langchain_community.tools.tavily_search import TavilySearchResults
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_ollama import OllamaEmbeddings, ChatOllama
from langchain_chroma import Chroma
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.output_parsers import StrOutputParser
from langchain_core.messages import HumanMessage, AIMessage

# --- 0. LOGGING & CONFIG ---
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger("rag_app")

app = FastAPI()

OLLAMA_URL = os.getenv("OLLAMA_BASE_URL", "http://host.docker.internal:11434")
VECTOR_DB_PATH = "./chroma_db"
LOGIC_MODEL = "ministral-3:latest" 

# Global State
vectorstore = None
search_tool = TavilySearchResults(k=5)

# --- 1. CORE UTILITIES ---

def get_vectorstore():
    global vectorstore
    if vectorstore is None:
        if os.path.exists(VECTOR_DB_PATH) and os.listdir(VECTOR_DB_PATH):
            try:
                logger.info("📂 Loading vector store from disk...")
                embeddings = OllamaEmbeddings(model="nomic-embed-text", base_url=OLLAMA_URL)
                vectorstore = Chroma(persist_directory=VECTOR_DB_PATH, embedding_function=embeddings)
            except Exception as e:
                logger.error(f"⚠️ Failed to load DB: {e}")
                vectorstore = None
    return vectorstore

def format_history(history: List[Dict[str, str]]) -> List[Any]:
    messages = []
    for h in history:
        if h['role'] == 'user':
            messages.append(HumanMessage(content=h['content']))
        elif h['role'] == 'assistant':
            messages.append(AIMessage(content=h['content']))
    return messages

# --- 2. SEMANTIC ROUTING ENGINE ---

class SemanticRouter:
    def __init__(self):
        self.embeddings = OllamaEmbeddings(model="nomic-embed-text", base_url=OLLAMA_URL)
        self.rag_intents = [
            "summarise the document",
            "what is in the file?",
            "explain the uploaded pdf",
            "what is the total?",
            "key points from the document",
            "analyze the report",
            "what does the invoice say?",
            "data from the upload",
            "content of the file"
        ]
        self.intent_vectors = []
        logger.info("🧠 Initializing Semantic Router...")

    async def initialize(self):
        if not self.intent_vectors:
            try:
                self.intent_vectors = self.embeddings.embed_documents(self.rag_intents)
                logger.info(f"✅ Semantic Router Ready ({len(self.intent_vectors)} patterns loaded).")
            except Exception as e:
                logger.warning(f"⚠️ Semantic Router Init Failed: {e}")

    async def check_rag_intent(self, query: str) -> float:
        if not self.intent_vectors:
            await self.initialize()
            if not self.intent_vectors: return 0.0

        try:
            query_vector = self.embeddings.embed_query(query)
            scores = [np.dot(query_vector, iv) for iv in self.intent_vectors]
            return max(scores)
        except Exception as e:
            logger.error(f"Semantic Check Error: {e}")
            return 0.0

semantic_router_engine = SemanticRouter()

# --- 3. LOGIC PATTERNS ---

def is_standalone_task(query: str) -> bool:
    """Deterministic Guard: Checks if query is a direct command."""
    strong_verbs = ["write", "create", "draft", "generate", "code", "explain", "define", "list", "how to"]
    query_lower = query.lower().strip()
    if any(query_lower.startswith(v) for v in strong_verbs): return True
    if "code" in query_lower or "function" in query_lower or "script" in query_lower: return True
    return False

async def contextualize_question(query: str, history: List[Any]) -> str:
    """Reformulates the question (Optimized)."""
    if not history:
        return query
    if is_standalone_task(query):
        logger.info(f"🛡️ Detected Standalone Task. Bypassing Rewriter: '{query}'")
        return query

    llm = ChatOllama(model=LOGIC_MODEL, base_url=OLLAMA_URL, temperature=0)

    system_prompt = (
        "You are a Query Formulator. Rewrite the <user_input> into a standalone question using context.\n"
        "RULES: 1. DO NOT Answer. 2. Output ONLY the rewritten text.\n\n"
        "EXAMPLES:\n"
        "Input: And in Mysore? -> Output: What is the weather in Mysore?\n"
        "Input: Summarise it. -> Output: Summarise the uploaded file.\n"
        "NOW YOUR TURN:"
    )
    
    prompt = ChatPromptTemplate.from_messages([
        ("system", system_prompt),
        MessagesPlaceholder(variable_name="chat_history"),
        ("human", "<user_input>{input}</user_input>"),
    ])
    
    chain = prompt | llm | StrOutputParser()
    
    try:
        reformulated = chain.invoke({"chat_history": history, "input": query})
        clean_query = reformulated.replace("Output:", "").replace('"', '').strip()
        
        low_clean = clean_query.lower()
        fail_triggers = ["i cannot", "sorry", "context", "unable to", "here is", "sure"]
        if any(trig in low_clean for trig in fail_triggers):
            logger.warning("⚠️ Rewriter unsafe. Reverting.")
            return query
            
        logger.info(f"🔄 Contextualized: '{clean_query}'")
        return clean_query
    except:
        return query

async def route_request(query: str, has_docs: bool) -> str:
    """
    Decides route using KEYWORDS + SEMANTIC MATH + LLM fallback.
    """
    query_lower = query.lower()

    # [FIX 1] WEB FAST-TRACK (The Guard you needed)
    # If the user asks for weather/news, FORCE the Web. Don't ask the LLM.
    web_triggers = ["weather", "news", "stock price", "current time", "who is", "latest"]
    if any(t in query_lower for t in web_triggers):
        logger.info("⚡ Fast-Track: Query matches Web keywords.")
        return "WEB"

    # [FIX 2] SEMANTIC RAG CHECK
    if has_docs:
        rag_score = await semantic_router_engine.check_rag_intent(query)
        logger.info(f"🧮 Semantic RAG Score: {rag_score:.4f}")
        
        if rag_score > 0.60:
            logger.info("⚡ Semantic Router: High confidence match for DOCS.")
            return "DOCS"

    # 3. LLM FALLBACK (Only for ambiguous cases)
    llm = ChatOllama(model=LOGIC_MODEL, base_url=OLLAMA_URL, temperature=0)
    
    system = """You are an expert router. Determine the best tool.
    
    User Query: "{query}"
    Context: Documents Uploaded = {has_docs}
    
    Tools:
    1. DOCS: ONLY if Documents Uploaded = True. For questions about files.
    2. WEB: For real-time news, weather, stock prices.
    3. LLM: For general chat, coding, greetings, concepts.
    
    Return EXACTLY one word: DOCS, WEB, or LLM.
    """
    
    prompt = ChatPromptTemplate.from_template(system)
    chain = prompt | llm | StrOutputParser()
    
    try:
        route = chain.invoke({"query": query, "has_docs": str(has_docs)}).strip().upper()
        if "DOCS" in route and not has_docs: return "LLM"
        if "DOCS" in route: return "DOCS"
        if "WEB" in route: return "WEB"
        return "LLM"
    except:
        return "LLM"

# --- 4. API ENDPOINTS ---

class QueryRequest(BaseModel):
    question: str
    model: str = "llama3.2"
    history: List[Dict[str, str]] = []

@app.post("/ask")
async def ask(req: QueryRequest):
    logger.info(f"🗣️ Input: {req.question}")
    
    # 1. Prepare State
    history_msgs = format_history(req.history)
    vs = get_vectorstore()
    has_docs = True if (vs and vs._collection.count() > 0) else False

    # Initialize router if needed
    await semantic_router_engine.initialize()

    # 2. Contextualize
    standalone_query = await contextualize_question(req.question, history_msgs)
    
    # 3. Route
    route = await route_request(standalone_query, has_docs)
    logger.info(f"🧭 Route: [{route}]")

    # 4. Execute Retrieval
    context = ""
    source = "ai"

    if route == "WEB":
        logger.info("🔍 Searching Web...")
        try:
            results = search_tool.invoke(standalone_query)
            context = "\n".join([f"- {r['content']}" for r in results])
            source = "web"
        except: context = "Web search failed."

    elif route == "DOCS":
        logger.info("📚 Searching Docs...")
        try:
            retriever = vs.as_retriever(search_type="mmr", search_kwargs={"k": 8, "fetch_k": 30})
            docs = retriever.invoke(standalone_query)
            context = "\n\n".join([d.page_content for d in docs])
            source = "documents"
        except: context = "No documents found."
    
    elif route == "LLM":
        logger.info("🧠 Pure LLM...")
        context = "No context needed."
        source = "llm"

    # 5. Generate Answer
    logger.info("🤖 Generating answer...")
    llm = ChatOllama(model=req.model, base_url=OLLAMA_URL)
    
    if source == "llm":
        # Pass the question to the LLM!
        system_prompt = """You are a helpful AI assistant. 
        Answer the following question clearly and concisely.
        
        Question: {question}"""
    else:
        system_prompt = """You are a helpful AI assistant.
        Context from {source}:
        {context}
        
        Question: {question}
        
        Answer the question based strictly on the context provided.
        """

    prompt = ChatPromptTemplate.from_template(system_prompt)
    chain = prompt | llm | StrOutputParser()
    
    answer = chain.invoke({
        "source": source,
        "context": context,
        "question": standalone_query
    })
    
    logger.info("✅ Done.")
    return {"answer": answer, "source": source}

@app.post("/upload")
async def upload(file: UploadFile = File(...)):
    global vectorstore
    temp = f"temp_{file.filename}"
    
    try:
        # 1. Save File Temporarily
        with open(temp, "wb") as b: shutil.copyfileobj(file.file, b)
        
        if temp.endswith(".pdf"): loader = PyPDFLoader(temp)
        elif temp.endswith(".docx"): loader = Docx2txtLoader(temp)
        else: loader = TextLoader(temp)
        
        docs = loader.load()
        for doc in docs: doc.metadata["source"] = file.filename
        
        splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=200)
        chunks = splitter.split_documents(docs)
        
        embeddings = OllamaEmbeddings(model="nomic-embed-text", base_url=OLLAMA_URL)
        
        # --- NEW LOGIC: AUTO-WIPE (Single Document Mode) ---
        logger.info("🔄 Auto-Wipe: Clearing previous memory for new upload...")
        
        # Get the current DB reference
        vs = get_vectorstore()
        
        # If a DB exists, wipe the data collection completely
        if vs:
            vs.delete_collection()
            vectorstore = None # Clear global reference
            gc.collect() # Force memory cleanup
            
        # --- CREATE FRESH DB ---
        # Since we deleted the collection, this creates a brand new one
        vectorstore = Chroma.from_documents(chunks, embeddings, persist_directory=VECTOR_DB_PATH)
        
        os.remove(temp)
        logger.info(f"✅ Upload Success. Memory refreshed with {file.filename}")
        
        return {"status": "success", "message": f"Previous memory wiped. Indexed {file.filename}."}
        
    except Exception as e:
        if os.path.exists(temp): os.remove(temp)
        logger.error(f"❌ Upload Failed: {e}")
        raise HTTPException(500, str(e))

@app.post("/reset")
async def reset():
    global vectorstore
    logger.info("🗑️ Reset Request")
    try:
        vs = get_vectorstore()
        if vs:
            vs.delete_collection()
            vectorstore = None
            gc.collect()
            return {"status": "success", "message": "Knowledge base cleared."}
        return {"status": "success", "message": "Already empty."}
    except Exception as e:
        logger.error(f"❌ Reset Error: {e}")
        return {"status": "error", "message": str(e)}