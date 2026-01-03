from fastapi import FastAPI, UploadFile, File, HTTPException
from pydantic import BaseModel
import shutil
import os
from langchain_community.document_loaders import PyPDFLoader, TextLoader, Docx2txtLoader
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
        filename = file.filename
        temp_filename = f"temp_{filename}"
        
        # 1. Save file to disk temporarily
        with open(temp_filename, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        # 2. Select the correct Loader based on extension
        if filename.endswith(".pdf"):
            loader = PyPDFLoader(temp_filename)
        elif filename.endswith(".docx"):
            loader = Docx2txtLoader(temp_filename)
        elif filename.endswith(".txt") or filename.endswith(".md"):
            loader = TextLoader(temp_filename)
        else:
            os.remove(temp_filename)
            return {"error": "Unsupported file type. Please upload PDF, DOCX, TXT, or MD."}

        # 3. Load & Split
        docs = loader.load()
        text_splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=200)
        splits = text_splitter.split_documents(docs)

        # 4. Embed & Store
        embeddings = OllamaEmbeddings(model="nomic-embed-text", base_url=OLLAMA_URL)
        
        # Initialize or update the vector store
        vectorstore = Chroma.from_documents(documents=splits, embedding=embeddings, persist_directory=VECTOR_DB_PATH)

        # Cleanup
        os.remove(temp_filename)
        
        return {"status": "success", "message": f"Successfully indexed {filename}!"}
    except Exception as e:
        # Cleanup on error
        if os.path.exists(temp_filename):
            os.remove(temp_filename)
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/ask")
async def ask_question(request: QueryRequest):
    global vectorstore
    
    llm = ChatOllama(model=request.model, base_url=OLLAMA_URL)

    # Check for existing DB on disk
    if vectorstore is None and os.path.exists(VECTOR_DB_PATH):
        embeddings = OllamaEmbeddings(model="nomic-embed-text", base_url=OLLAMA_URL)
        vectorstore = Chroma(persist_directory=VECTOR_DB_PATH, embedding_function=embeddings)

    if vectorstore:
        retriever = vectorstore.as_retriever()
        
        # Hybrid Prompt logic
        template = """You are a helpful AI assistant.
        
        Instructions:
        1. Search the following 'Context' for the answer.
        2. If the answer is found in the 'Context', use it.
        3. If the 'Context' is irrelevant (e.g. user asks for general code or chat), IGNORE the context and answer using your own knowledge.
        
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
        # No docs loaded
        response = llm.invoke(request.question).content

    return {"answer": response}

@app.post("/reset")
async def reset_knowledge_base():
    global vectorstore
    vectorstore = None
    
    if os.path.exists(VECTOR_DB_PATH):
        try:
            shutil.rmtree(VECTOR_DB_PATH)
            return {"status": "success", "message": "Knowledge base cleared."}
        except Exception as e:
             raise HTTPException(status_code=500, detail=f"Failed to delete DB: {str(e)}")
    
    return {"status": "success", "message": "Knowledge base was already empty."}