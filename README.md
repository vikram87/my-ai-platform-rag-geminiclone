# my-ai-platform-rag-geminiclone

Local AI platform (RAG backend + Web UI) scaffolded for macOS (Apple Silicon).  
This repo expects a local Ollama-compatible model server and provides a Streamlit/Flask-like UI + JS frontend that talks to a RAG backend.

Quick links
- UI: http://localhost:8501
- RAG API: http://localhost:8000
- Ollama model API (default): http://localhost:11434 (or from inside Docker use `http://host.docker.internal:11434`)

Contents
- `rag_service/` — backend API (FastAPI/Flask style) that forwards model queries, manages sessions/uploads.
- `ui_service/` — frontend UI (templates, static JS/CSS) and endpoints the browser calls.
- `ui_service/templates/index.html` — main HTML layout.
- `ui_service/static/script.js` — frontend logic: session management, model list, chat UI, file upload, and calls to backend endpoints.
- `docker-compose.yml` — orchestrates services (if present).

Prerequisites (macOS / Apple Silicon)
- Docker Desktop (recommended)
- Python 3.10+ (if running services directly)
- Ollama installed and a model pulled and running (instructions below)

Install Ollama and run a model (pre-step)
1. Install Homebrew (if needed) and Ollama:
```bash
/bin/bash -c 