from flask import Flask, render_template, request, jsonify
import requests
import sqlite3
import uuid
import os
from datetime import datetime

app = Flask(__name__)

# --- CONFIGURATION ---
RAG_SERVICE_URL = "http://rag_service:8000"
OLLAMA_BASE_URL = "http://host.docker.internal:11434"
DB_FILE = "chat_history.db"

# --- DATABASE SETUP ---
def init_db():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS sessions
                 (id TEXT PRIMARY KEY, title TEXT, created_at TIMESTAMP)''')
    c.execute('''CREATE TABLE IF NOT EXISTS messages
                 (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, role TEXT, content TEXT, created_at TIMESTAMP)''')
    conn.commit()
    conn.close()

init_db()

# --- HELPER: KEEP 15 CHATS ---
def cleanup_old_sessions():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("""
        SELECT id FROM sessions 
        WHERE id NOT IN (
            SELECT id FROM sessions ORDER BY created_at DESC LIMIT 15
        )
    """)
    rows_to_delete = c.fetchall()
    
    for row in rows_to_delete:
        session_id = row[0]
        c.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
        c.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
    
    conn.commit()
    conn.close()

# --- ROUTES ---

@app.route('/')
def home():
    return render_template('index.html')

@app.route('/api/sessions', methods=['GET', 'POST'])
def sessions():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    
    if request.method == 'POST':
        session_id = str(uuid.uuid4())
        title = "New Chat"
        c.execute("INSERT INTO sessions (id, title, created_at) VALUES (?, ?, ?)", 
                  (session_id, title, datetime.now()))
        conn.commit()
        conn.close()
        cleanup_old_sessions()
        return jsonify({"id": session_id, "title": title})
    
    c.execute("SELECT id, title FROM sessions ORDER BY created_at DESC")
    rows = c.fetchall()
    conn.close()
    return jsonify([{"id": r[0], "title": r[1]} for r in rows])

@app.route('/api/history/<session_id>')
def get_history(session_id):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT role, content FROM messages WHERE session_id = ? ORDER BY id ASC", (session_id,))
    rows = c.fetchall()
    conn.close()
    return jsonify([{"role": r[0], "content": r[1]} for r in rows])

@app.route('/api/history/clear', methods=['POST'])
def clear_history():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("DELETE FROM sessions")
    c.execute("DELETE FROM messages")
    conn.commit()
    conn.close()
    return jsonify({"status": "success"})

@app.route('/api/models')
def get_models():
    try:
        resp = requests.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=3)
        if resp.status_code == 200:
            data = resp.json()
            models = [m["name"] for m in data.get("models", []) if "embed" not in m["name"]]
            return jsonify(models)
    except Exception as e:
        print(f"Error fetching models: {e}")
    return jsonify(["llama3.2:latest"])

@app.route('/api/chat', methods=['POST'])
def chat():
    data = request.json
    session_id = data.get('session_id')
    query = data.get('query')
    model = data.get('model', 'llama3.2:latest')

    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    
    # --- 1. FETCH RECENT HISTORY (Enterprise Context Pattern) ---
    c.execute("""
        SELECT role, content FROM messages 
        WHERE session_id = ? 
        ORDER BY id DESC LIMIT 2
    """, (session_id,))
    
    # Reverse to keep chronological order (Oldest -> Newest)
    history_rows = c.fetchall()[::-1] 
    history = [{"role": r[0], "content": r[1]} for r in history_rows]

    # Save Current User Message
    c.execute("INSERT INTO messages (session_id, role, content, created_at) VALUES (?, ?, ?, ?)", 
              (session_id, 'user', query, datetime.now()))
    
    # Update title if first message
    c.execute("SELECT count(*) FROM messages WHERE session_id = ?", (session_id,))
    if c.fetchone()[0] == 1:
        short_title = query[:30] + "..."
        c.execute("UPDATE sessions SET title = ? WHERE id = ?", (short_title, session_id))
    conn.commit()
    conn.close()

    # --- 2. SEND QUERY + HISTORY TO BACKEND ---
    try:
        rag_payload = {
            "question": query, 
            "model": model,
            "history": history 
        }
        resp = requests.post(f"{RAG_SERVICE_URL}/ask", json=rag_payload)
        
        if resp.status_code == 200:
            answer = resp.json().get("answer", "No answer returned.")
        else:
            answer = f"RAG Error: {resp.text}"
    except Exception as e:
        answer = f"System Error: {str(e)}"

    # Save Assistant Message
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("INSERT INTO messages (session_id, role, content, created_at) VALUES (?, ?, ?, ?)", 
              (session_id, 'assistant', answer, datetime.now()))
    conn.commit()
    conn.close()

    return jsonify({"answer": answer})

@app.route('/api/upload', methods=['POST'])
def upload():
    if 'file' not in request.files:
        return jsonify({"error": "No file part"}), 400
    file = request.files['file']
    files = {'file': (file.filename, file.read(), file.content_type)}
    try:
        resp = requests.post(f"{RAG_SERVICE_URL}/upload", files=files)
        return jsonify(resp.json())
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/reset', methods=['POST'])
def reset_rag():
    try:
        resp = requests.post(f"{RAG_SERVICE_URL}/reset")
        return jsonify(resp.json())
    except Exception as e:
        return jsonify({"error": str(e)}), 500

if __name__ == "__main__":
    app.run(host='0.0.0.0', port=5000, debug=True)