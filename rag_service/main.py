from fastapi import FastAPI, UploadFile, File, HTTPException
from pydantic import BaseModel
import shutil
import os
from langchain_community.document_loaders import PyPDFLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_ollama import OllamaEmbeddings, ChatOllama
from langchain_chroma import Chroma
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnablePassthrough
from langchain_core.output_parsers import StrOutputParser

app = FastAPI()

# --- CONFIGURATION ---
OLLAMA_URL = "http://host.docker.internal:11434"
VECTOR_DB_PATH = "./chroma_db"

vectorstore = None

class QueryRequest(BaseModel):
    question: str
    model: str = "llama3.2:latest" 

@app.post("/upload")
async def upload_document(file: UploadFile = File(...)):
    global vectorstore
    try:
        # 1. Save temp file
        temp_filename = f"temp_{file.filename}"
        with open(temp_filename, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        # 2. Load & Split
        loader = PyPDFLoader(temp_filename)
        docs = loader.load()
        text_splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=200)
        splits = text_splitter.split_documents(docs)

        # 3. Embed & Store
        embeddings = OllamaEmbeddings(model="nomic-embed-text", base_url=OLLAMA_URL)
        # Load existing DB if available, or create new
        vectorstore = Chroma.from_documents(documents=splits, embedding=embeddings, persist_directory=VECTOR_DB_PATH)

        os.remove(temp_filename)
        
        # --- RETURN MESSAGE FOR FRONTEND ---
        return {"status": "success", "message": "File indexed! It is now part of the knowledge base."}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/ask")
async def ask_question(request: QueryRequest):
    global vectorstore
    
    # Initialize LLM
    llm = ChatOllama(model=request.model, base_url=OLLAMA_URL)

    # Check if DB exists on disk even if global var is None (e.g. after restart)
    if vectorstore is None and os.path.exists(VECTOR_DB_PATH):
        embeddings = OllamaEmbeddings(model="nomic-embed-text", base_url=OLLAMA_URL)
        vectorstore = Chroma(persist_directory=VECTOR_DB_PATH, embedding_function=embeddings)

    if vectorstore:
        retriever = vectorstore.as_retriever()
        
        # --- HYBRID PROMPT ---
        template = """You are a helpful AI assistant.
        
        Instructions:
        1. Search the following 'Context' for the answer.
        2. If the answer is found in the 'Context', use it.
        3. If the 'Context' is irrelevant or does not contain the answer (e.g. user asks for general python code or a greeting), IGNORE the context and answer using your own general knowledge.
        
        Context:
        {context}
        
        Question: {question}
        """
        
        prompt = ChatPromptTemplate.from_template(template)
        
        chain = (
            {"context": retriever, "question": RunnablePassthrough()}
            | prompt
            | llm
            | StrOutputParser()
        )
        response = chain.invoke(request.question)
    else:
        # Pure Chat Mode (No docs uploaded yet)
        response = llm.invoke(request.question).content

    return {"answer": response}

@app.post("/reset")
async def reset_knowledge_base():
    global vectorstore
    vectorstore = None
    
    # Delete the database folder from disk
    if os.path.exists(VECTOR_DB_PATH):
        try:
            shutil.rmtree(VECTOR_DB_PATH)
            return {"status": "success", "message": "Knowledge base cleared. All files removed."}
        except Exception as e:
             raise HTTPException(status_code=500, detail=f"Failed to delete DB: {str(e)}")
    
    return {"status": "success", "message": "Knowledge base was already empty."}