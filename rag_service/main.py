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
# IMPORTANT: Use host.docker.internal to reach Ollama on the host machine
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
        temp_filename = f"temp_{file.filename}"
        with open(temp_filename, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        loader = PyPDFLoader(temp_filename)
        docs = loader.load()
        text_splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=200)
        splits = text_splitter.split_documents(docs)

        embeddings = OllamaEmbeddings(model="nomic-embed-text", base_url=OLLAMA_URL)
        vectorstore = Chroma.from_documents(documents=splits, embedding=embeddings, persist_directory=VECTOR_DB_PATH)

        os.remove(temp_filename)
        return {"status": "success", "message": "File indexed! RAG mode active."}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/ask")
async def ask_question(request: QueryRequest):
    global vectorstore
    
    # 1. Choose Model based on User Request
    llm = ChatOllama(model=request.model, base_url=OLLAMA_URL)

    # 2. Check if we have documents for RAG
    if vectorstore:
        retriever = vectorstore.as_retriever()
        template = """Answer the question based ONLY on the following context:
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
        # 3. No docs? Just chat normally
        response = llm.invoke(request.question).content

    return {"answer": response}