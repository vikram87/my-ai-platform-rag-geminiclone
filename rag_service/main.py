from fastapi import FastAPI, UploadFile, File, HTTPException
from pydantic import BaseModel
import shutil
import os
import json

# Document Loaders
from langchain_community.document_loaders import PyPDFLoader, TextLoader, Docx2txtLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter

# AI & Vector DB
from langchain_ollama import OllamaEmbeddings, ChatOllama
from langchain_chroma import Chroma

# LangChain Core
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnablePassthrough
from langchain_core.output_parsers import StrOutputParser

# Web Search Tool
from langchain_community.tools import DuckDuckGoSearchRun

app = FastAPI()

# --- CONFIGURATION ---
OLLAMA_URL = "http://host.docker.internal:11434"
VECTOR_DB_PATH = "./chroma_db"

vectorstore = None
search_tool = DuckDuckGoSearchRun()  # Initialize Web Search

class QueryRequest(BaseModel):
    question: str
    model: str = "llama3.2:latest" 

# --- INTELLIGENT ROUTER ---
def route_query(question: str, model: str, has_docs: bool):
    """
    Decides if the query needs Web Search, RAG (Docs), or General LLM.
    Returns: "WEB", "RAG", or "LLM"
    """
    
    # 1. KEYWORD FAST-TRACK (Skip LLM for obvious commands)
    q_lower = question.lower()
    if q_lower.startswith(("search for", "google", "find online", "lookup", "what is the price", "current weather", "who won")):
        return "WEB"
    
    # 2. LLM DECISION (JSON Mode)
    llm = ChatOllama(model=model, base_url=OLLAMA_URL, temperature=0, format="json")
    
    # Only offer RAG as an option if documents actually exist
    rag_option = ""
    if has_docs:
        rag_option = '"RAG": Use this ONLY if the question refers to "context", "this file", "uploaded document", or specific specific details likely in a user PDF.'

    router_template = f"""You are a routing system. Analyze the user's question and output a JSON object with a single key "action".
    
    Valid "action" values:
    "WEB": Use for current events (2024-2026), news, real-time data, or if the user asks for "latest" info.
    {rag_option}
    "LLM": Use for general knowledge, coding, logic, translations, history (pre-2023), or greetings.
    
    Rules:
    - If the question is about coding (Python, JS) and doesn't mention "this file", choose "LLM".
    - If the question is "Who is the president?" or "Stock price?", choose "WEB".
    
    Question: {{question}}
    
    Output JSON ONLY:
    """
    
    prompt = ChatPromptTemplate.from_template(router_template)
    chain = prompt | llm | StrOutputParser()
    
    try:
        result = chain.invoke({"question": question})
        data = json.loads(result)
        action = data.get("action", "LLM").strip().upper()
        
        # Safety Validation
        valid_actions = ["WEB", "LLM"]
        if has_docs: valid_actions.append("RAG")
        
        return action if action in valid_actions else "LLM"
    except Exception as e:
        print(f"Router Error: {e}")
        return "LLM" # Fallback to general chat

# --- ENDPOINTS ---

@app.post("/upload")
async def upload_document(file: UploadFile = File(...)):
    global vectorstore
    try:
        filename = file.filename
        temp_filename = f"temp_{filename}"
        
        with open(temp_filename, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        # Select Loader
        if filename.endswith(".pdf"):
            loader = PyPDFLoader(temp_filename)
        elif filename.endswith(".docx"):
            loader = Docx2txtLoader(temp_filename)
        elif filename.endswith(".txt") or filename.endswith(".md"):
            loader = TextLoader(temp_filename)
        else:
            os.remove(temp_filename)
            return {"error": "Unsupported file type."}

        # Process
        docs = loader.load()
        text_splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=200)
        splits = text_splitter.split_documents(docs)

        embeddings = OllamaEmbeddings(model="nomic-embed-text", base_url=OLLAMA_URL)
        vectorstore = Chroma.from_documents(documents=splits, embedding=embeddings, persist_directory=VECTOR_DB_PATH)

        os.remove(temp_filename)
        return {"status": "success", "message": f"Indexed {filename}. RAG is ready."}
    except Exception as e:
        if os.path.exists(temp_filename): os.remove(temp_filename)
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/ask")
async def ask_question(request: QueryRequest):
    global vectorstore
    
    # Initialize Vector Store from disk if needed
    if vectorstore is None and os.path.exists(VECTOR_DB_PATH):
        embeddings = OllamaEmbeddings(model="nomic-embed-text", base_url=OLLAMA_URL)
        vectorstore = Chroma(persist_directory=VECTOR_DB_PATH, embedding_function=embeddings)

    has_docs = vectorstore is not None

    # 1. ROUTE THE QUERY
    category = route_query(request.question, request.model, has_docs)
    print(f"⚡ [ROUTER] Selected Path: {category}") 

    llm = ChatOllama(model=request.model, base_url=OLLAMA_URL)

    # 2. EXECUTE PATH
    
    if category == "WEB":
        # --- WEB SEARCH PATH ---
        try:
            print("🔍 Performing Web Search...")
            search_results = search_tool.run(request.question)
            
            web_template = """Answer the question based strictly on the following search results. 
            Summarize the information clearly.
            
            Search Results:
            {context}
            
            Question: {question}
            """
            prompt = ChatPromptTemplate.from_template(web_template)
            chain = prompt | llm | StrOutputParser()
            
            response = chain.invoke({"context": search_results, "question": request.question})
            return {"answer": f"🌐 [Web Search]: {response}"}
            
        except Exception as e:
            return {"answer": f"Web search failed: {str(e)}"}

    elif category == "RAG" and has_docs:
        # --- DOCUMENT RAG PATH ---
        print("📄 Searching Documents...")
        retriever = vectorstore.as_retriever()
        
        rag_template = """Answer the question based ONLY on the provided Context. 
        If the context is missing the answer, say so.
        
        Context:
        {context}
        
        Question: {question}
        """
        prompt = ChatPromptTemplate.from_template(rag_template)
        chain = (
            {"context": retriever, "question": RunnablePassthrough()} 
            | prompt 
            | llm 
            | StrOutputParser()
        )
        response = chain.invoke(request.question)
        return {"answer": f"📄 [Document]: {response}"}

    else:
        # --- GENERAL LLM PATH ---
        print("🤖 Using General Knowledge...")
        response = llm.invoke(request.question).content
        return {"answer": response}

@app.post("/reset")
async def reset_knowledge_base():
    global vectorstore
    vectorstore = None
    if os.path.exists(VECTOR_DB_PATH):
        shutil.rmtree(VECTOR_DB_PATH)
    return {"status": "success", "message": "Memory cleared."}