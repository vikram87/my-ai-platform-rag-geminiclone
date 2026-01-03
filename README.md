# my-ai-platform-rag-geminiclone

Local AI platform scaffold (RAG backend + Web UI) for macOS (Apple Silicon).  
This repo expects a local Ollama-compatible model server and provides a browser UI that talks to a RAG backend.

Quick links
- UI: http://localhost:8501
- RAG API: http://localhost:8000
- Ollama model API (default): http://localhost:11434  
  (When running UI in Docker on macOS use `http://host.docker.internal:11434`.)

Contents
- `rag_service/` — backend API (FastAPI-style) that forwards model queries, manages sessions/uploads.
- `ui_service/` — frontend UI (templates, static JS/CSS) and endpoints the browser calls.
- `ui_service/templates/index.html` — main HTML layout.
- `ui_service/static/script.js` — frontend logic: sessions, model list, chat UI, file upload.
- `docker-compose.yml` — orchestrates services (if present).

Prerequisites (macOS / Apple Silicon)
- Docker Desktop (recommended) or Python 3.10+ if running services natively.
- Git (optional).
- Ollama installed and at least one model pulled and the Ollama server running (see next section).

Install Ollama and run models (pre-step)
1. Install Homebrew (if needed) and Ollama:
```bash
# (if you don't have Homebrew)
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"

# install Ollama
brew install ollama
```
Or follow the official installer at https://ollama.ai.

2. Pull example models (replace names with models you are allowed to use). On Apple Silicon prefer smaller/quantized models for CPU inference:
```bash
# examples (replace with available model names/tags)
ollama pull llama3.2:latest
ollama pull llama2:13b-chat
# smaller / quantized models (if available) for better CPU performance
# ollama pull some-quantized-model:latest
```

3. Start Ollama server (commands may vary by version):
```bash
ollama serve
# or
ollama daemon
```

4. Verify Ollama API:
```bash
curl http://localhost:11434/api/models
curl http://localhost:11434/health
```

How the code works (overview)

- rag_service (backend)
  - Exposes endpoints consumed by the UI: health, models list, create/list sessions, history, upload, chat/query.
  - Forwards user queries to the local model server (OLLAMA_BASE_URL) or runs a RAG flow if documents are indexed.
  - Persists sessions/messages to SQLite (`chat_history.db`) by default.

- ui_service (frontend)
  - Static single-page UI (`index.html`) and `script.js` implement the chat interface.
  - JS loads available models, lists sessions, fetches session history, creates sessions on demand, uploads PDFs, and posts chat queries to the backend.
  - Chat history is persisted via the backend to SQLite.

Important files and behavior
- `ui_service/templates/index.html` — layout and placeholders for chat, model selector, upload.
- `ui_service/static/script.js` — main frontend logic: loads sessions/models, handles new chat, uploads, sends queries, appends messages.
- `rag_service/*` — backend endpoints; expected endpoints used by the frontend:
  - `GET /api/models` — list available models (may proxy to Ollama).
  - `POST /api/sessions` — create session (returns session_id).
  - `GET /api/sessions` — list sessions.
  - `GET /api/history/{session_id}` — session message history.
  - `POST /api/upload` — upload document for indexing (PDF).
  - `POST /api/chat` — run a chat/query (RAG flow if file present; otherwise forward to model).
  - `POST /api/history/clear` — clear all sessions/messages.

Environment variables
- OLLAMA_BASE_URL — default `http://host.docker.internal:11434` (override to `http://localhost:11434` if running on host).
- RAG_SERVICE_URL — UI → RAG service address (e.g. `http://rag_service:8000` in Compose).
- DB location may be configured in code or via env in each service.

Run the full stack with Docker Compose
```bash
cd /Volumes/Work/docker_projects/my-ai-platform-rag-geminiclone
docker-compose up --build -d
# follow logs
docker-compose logs -f ui_service
docker-compose logs -f rag_service
```
Open http://localhost:8501

Rebuild / restart a single service (bonus)
- Rebuild and restart `rag_service` only:
```bash
docker-compose build rag_service
docker-compose up -d --no-deps --build rag_service
```
- Rebuild and restart `ui_service` only:
```bash
docker-compose build ui_service
docker-compose up -d --no-deps --build ui_service
```

Run services locally (no Docker)
- rag_service:
```bash
cd rag_service
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8000
```
- ui_service (static + simple server or Streamlit depending on implementation):
```bash
cd ui_service
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
# If UI is a Flask app:
export FLASK_APP=main.py
flask run --host=0.0.0.0 --port=8501
# If UI uses Streamlit:
streamlit run app.py --server.address=0.0.0.0
```

Persisting chat DB between runs
- Mount a host directory into the UI container (or rag service) so `chat_history.db` persists:
```yaml
# example docker-compose snippet under ui_service
volumes:
  - ./data:/app/data
```
Or run containers with `-v ~/my-ai-data:/app` so DB survives container removal.

Troubleshooting & notes
- host.docker.internal: use this for containers to reach host services on macOS Docker Desktop.
- CORS: enable CORS in backend if the UI is served from a different origin.
- Model names & licensing: only pull/use models you have rights to run locally.
- Performance: large models may not run well on CPU-only Apple Silicon; prefer smaller or quantized models.
- Streaming: this scaffold expects synchronous JSON responses; adapt backend/frontend for streaming/SSE if needed.

Next steps (suggested)
- Implement a vector store + embedding ingestion in `rag_service` for full RAG.
- Add authentication for API endpoints.
- Add streaming support and backpressure for long model responses.
- Add unit tests and CI, and use Git LFS for any large model files.

Recommended .gitignore (include in repo)
```text
// filepath: /Volumes/Work/docker_projects/my-ai-platform-rag-geminiclone/.gitignore
__pycache__/
*.pyc
.env
venv/
.DS_Store
*.db
*.sqlite3
node_modules/
dist/
```

Git / pushing to GitHub (quick)
```bash
cd /Volumes/Work/docker_projects/my-ai-platform-rag-geminiclone
git init
git add .
git commit -m "Initial commit"
# Using GitHub CLI:
# gh auth login
# gh repo create my-ai-platform-rag-geminiclone --public --source=. --remote=origin --push -y
# Or add remote and push:
# git remote add origin https://github.com/YOUR_USERNAME/my-ai-platform-rag-geminiclone.git
# git branch -M main
# git push -u origin main
```

Contact / References
- Ollama: https://ollama.ai  
- Docker Desktop (macOS): https://www.docker.com/products/docker