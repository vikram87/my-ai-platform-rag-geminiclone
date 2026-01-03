let currentSessionId = null;
let currentModel = "llama3.2:latest"; // Default fallback

document.addEventListener('DOMContentLoaded', () => {
    // 1. Initial Load
    loadSessions();
    loadModels(); 
    resetUI(); // Start fresh

    // 2. DOM Elements
    const sendBtn = document.querySelector('.send-btn');
    const inputArea = document.getElementById('chat-input');
    const newChatBtn = document.querySelector('.new-chat-btn');
    const uploadBtn = document.querySelector('.upload-btn');
    const resetBtn = document.getElementById('reset-btn');
    const fileInput = document.getElementById('file-upload');
    const menuBtn = document.getElementById('menu-btn');
    const sidebar = document.getElementById('sidebar');
    const clearHistoryBtn = document.getElementById('clear-history-btn');
    
    // Model Dropdown
    const modelSelectorBtn = document.getElementById('model-selector-btn');
    const modelDropdownList = document.getElementById('model-dropdown-list');

    // --- EVENT LISTENERS ---

    // Toggle Sidebar
    menuBtn.addEventListener('click', () => sidebar.classList.toggle('collapsed'));

    // New Chat
    newChatBtn.addEventListener('click', () => {
        currentSessionId = null; 
        resetUI(); 
    });

    // Clear Chat History
    clearHistoryBtn.addEventListener('click', async () => {
        if (confirm("Are you sure you want to erase all chat logs?")) {
            try {
                await fetch('/api/history/clear', { method: 'POST' });
                currentSessionId = null;
                resetUI();
                loadSessions(); 
            } catch (e) {
                console.error(e);
            }
        }
    });

    // Reset Knowledge Base (Docs)
    resetBtn.addEventListener('click', async () => {
        if (confirm("This will delete ALL uploaded PDFs from memory. The AI will forget the documents. Continue?")) {
            // If current session exists, create a system message
            if (!currentSessionId) await getOrCreateSession();
            appendMessage("System: Clearing knowledge base...", 'assistant');
            
            try {
                const res = await fetch('/api/reset', { method: 'POST' });
                const data = await res.json();
                appendMessage(`System: ${data.message}`, 'assistant');
            } catch (e) {
                appendMessage("Error resetting memory.", 'assistant');
            }
        }
    });

    // Send Message
    sendBtn.addEventListener('click', handleSearch);
    inputArea.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault();
            handleSearch();
        }
    });

    // Auto-resize
    inputArea.addEventListener('input', function() {
        this.style.height = 'auto';
        this.style.height = (this.scrollHeight) + 'px';
    });

    // File Upload
    uploadBtn.addEventListener('click', () => fileInput.click());
    fileInput.addEventListener('change', handleFileUpload);

    // Model Dropdown Logic
    modelSelectorBtn.addEventListener('click', (e) => {
        e.stopPropagation(); 
        modelDropdownList.classList.toggle('show');
    });

    document.addEventListener('click', () => {
        modelDropdownList.classList.remove('show');
    });

    // --- FUNCTIONS ---

    async function loadModels() {
        try {
            const res = await fetch('/api/models');
            const models = await res.json();
            
            modelDropdownList.innerHTML = '';
            
            if (models.length > 0) {
                if (!models.includes(currentModel)) currentModel = models[0];
                updateModelUI(currentModel);

                models.forEach(model => {
                    const li = document.createElement('li');
                    li.innerText = model;
                    if (model === currentModel) li.classList.add('selected');
                    li.addEventListener('click', () => {
                        currentModel = model;
                        updateModelUI(model);
                        document.querySelectorAll('.model-dropdown li').forEach(el => el.classList.remove('selected'));
                        li.classList.add('selected');
                    });
                    modelDropdownList.appendChild(li);
                });
            }
        } catch (e) {
            console.error(e);
            document.getElementById('current-model-name').innerText = "Model Error";
        }
    }

    function updateModelUI(name) {
        document.getElementById('current-model-name').innerText = name;
    }

    async function getOrCreateSession() {
        if (currentSessionId) return currentSessionId;
        try {
            const res = await fetch('/api/sessions', { method: 'POST' });
            const data = await res.json();
            currentSessionId = data.id;
            return currentSessionId;
        } catch (e) { return null; }
    }

    function resetUI() {
        document.querySelector('.chat-feed').innerHTML = `
            <div class="welcome-message">
                <h1>Hello, Mr Vikram.</h1>
                <p>How can I help you today?</p>
            </div>`;
    }

    // UPDATED: Robust File Upload Handler
    async function handleFileUpload(e) {
        const file = e.target.files[0];
        if (!file) return;
        
        if (!currentSessionId) await getOrCreateSession();
        appendMessage(`Uploading ${file.name}...`, 'user');

        const formData = new FormData();
        formData.append('file', file);

        try {
            const res = await fetch('/api/upload', {
                method: 'POST',
                body: formData
            });

            let data;
            try {
                data = await res.json();
            } catch (err) {
                throw new Error("Invalid server response");
            }
            
            if (res.ok) {
                // Check for 'message' or fallback
                const msg = data.message || "File indexed successfully.";
                appendMessage(`System: ${msg}`, 'assistant');
            } else {
                // Check for 'error' (Flask) or 'detail' (FastAPI)
                const errorMsg = data.error || data.detail || "Unknown error";
                appendMessage(`Error: ${errorMsg}`, 'assistant');
            }
        } catch (err) {
            console.error(err);
            appendMessage(`System Error: Upload failed.`, 'assistant');
        }
        fileInput.value = '';
    }

    async function handleSearch() {
        const query = inputArea.value.trim();
        if (!query) return;

        if (!currentSessionId) await getOrCreateSession();

        appendMessage(query, 'user');
        inputArea.value = '';
        inputArea.style.height = 'auto';
        
        const loadingId = appendMessage('Thinking...', 'assistant', true);

        try {
            const res = await fetch('/api/chat', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ 
                    query: query, 
                    session_id: currentSessionId,
                    model: currentModel
                })
            });
            const data = await res.json();
            removeMessage(loadingId);
            appendMessage(data.answer, 'assistant');
            loadSessions(); 
        } catch (e) {
            removeMessage(loadingId);
            appendMessage("Error connecting to server.", 'assistant');
        }
    }

    async function loadSessions() {
        const res = await fetch('/api/sessions');
        const sessions = await res.json();
        const historyList = document.querySelector('.history-section');
        historyList.innerHTML = '<div class="section-label">Recent</div>';
        
        sessions.forEach(session => {
            const div = document.createElement('div');
            div.className = 'history-item';
            div.innerHTML = `<span class="material-symbols-rounded">chat_bubble</span><span class="text-label">${session.title}</span>`;
            div.onclick = () => loadChatHistory(session.id);
            historyList.appendChild(div);
        });
    }

    async function loadChatHistory(id) {
        currentSessionId = id;
        const res = await fetch(`/api/history/${id}`);
        const messages = await res.json();
        const feed = document.querySelector('.chat-feed');
        feed.innerHTML = ''; 
        messages.forEach(msg => appendMessage(msg.content, msg.role));
    }

    function appendMessage(text, sender, isLoading = false) {
        const feed = document.querySelector('.chat-feed');
        if (feed.querySelector('.welcome-message')) feed.innerHTML = '';

        const msgDiv = document.createElement('div');
        msgDiv.className = `message ${sender}`; 
        msgDiv.id = 'msg-' + Date.now();

        if (isLoading) msgDiv.style.color = '#888';
        
        let formattedText = text.replace(/\*\*(.*?)\*\*/g, '<b>$1</b>').replace(/\n/g, '<br>');
        msgDiv.innerHTML = formattedText;

        feed.appendChild(msgDiv);
        feed.scrollTop = feed.scrollHeight;
        return msgDiv.id;
    }

    function removeMessage(id) {
        const el = document.getElementById(id);
        if (el) el.remove();
    }
});