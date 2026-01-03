let currentSessionId = null;
let currentModel = "llama3.2:latest"; // Default fallback

document.addEventListener('DOMContentLoaded', () => {
    // 1. Initial Load
    loadSessions();
    loadModels(); 
    resetUI(); // Just reset UI, don't create DB entry yet

    // 2. DOM Elements
    const sendBtn = document.querySelector('.send-btn');
    const inputArea = document.getElementById('chat-input');
    const newChatBtn = document.querySelector('.new-chat-btn');
    const uploadBtn = document.querySelector('.upload-btn');
    const fileInput = document.getElementById('file-upload');
    const menuBtn = document.getElementById('menu-btn');
    const sidebar = document.getElementById('sidebar');
    const clearHistoryBtn = document.getElementById('clear-history-btn');
    
    // Model Dropdown Elements
    const modelSelectorBtn = document.getElementById('model-selector-btn');
    const modelDropdownList = document.getElementById('model-dropdown-list');

    // --- EVENT LISTENERS ---

    // Sidebar Toggle
    menuBtn.addEventListener('click', () => sidebar.classList.toggle('collapsed'));

    // New Chat Button
    newChatBtn.addEventListener('click', () => {
        currentSessionId = null; 
        resetUI(); 
    });

    // Clear History Button
    clearHistoryBtn.addEventListener('click', async () => {
        if (confirm("Are you sure you want to erase all chat history?")) {
            try {
                await fetch('/api/history/clear', { method: 'POST' });
                
                // Reset everything
                currentSessionId = null;
                resetUI();
                loadSessions(); // This will now show an empty list
                
            } catch (e) {
                console.error("Error clearing history", e);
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

    // Auto-resize Textarea
    inputArea.addEventListener('input', function() {
        this.style.height = 'auto';
        this.style.height = (this.scrollHeight) + 'px';
    });

    // File Upload
    uploadBtn.addEventListener('click', () => fileInput.click());
    fileInput.addEventListener('change', handleFileUpload);

    // Model Dropdown Toggle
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
                if (!models.includes(currentModel)) {
                    currentModel = models[0];
                }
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
            console.error("Error loading models", e);
            document.getElementById('current-model-name').innerText = "Model Error";
        }
    }

    function updateModelUI(name) {
        document.getElementById('current-model-name').innerText = name;
    }

    // Helper to create session in Backend ONLY when needed
    async function getOrCreateSession() {
        if (currentSessionId) return currentSessionId;

        try {
            const res = await fetch('/api/sessions', { method: 'POST' });
            const data = await res.json();
            currentSessionId = data.id;
            return currentSessionId;
        } catch (e) {
            console.error("Error creating session", e);
            return null;
        }
    }

    // Just resets the visuals, doesn't touch DB
    function resetUI() {
        document.querySelector('.chat-feed').innerHTML = `
            <div class="welcome-message">
                <h1>Hello, Mr Vikram.</h1>
                <p>How can I help you today?</p>
            </div>`;
    }

    async function handleFileUpload(e) {
        const file = e.target.files[0];
        if (!file) return;

        appendMessage(`Uploading ${file.name}...`, 'user');

        const formData = new FormData();
        formData.append('file', file);

        try {
            const res = await fetch('/api/upload', {
                method: 'POST',
                body: formData
            });
            const data = await res.json();
            
            if (res.ok) {
                appendMessage(`System: ${data.message || 'File indexed successfully.'}`, 'assistant');
            } else {
                appendMessage(`Error: ${data.error}`, 'assistant');
            }
        } catch (err) {
            appendMessage(`Error uploading file.`, 'assistant');
        }
        fileInput.value = '';
    }

    async function handleSearch() {
        const query = inputArea.value.trim();
        if (!query) return;

        // Ensure we have a session ID before sending
        if (!currentSessionId) {
            await getOrCreateSession();
        }

        // UI Updates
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
            
            // Refresh the sidebar to show the new chat title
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
        // Clear welcome message if it's the first chat
        if (feed.querySelector('.welcome-message')) {
            feed.innerHTML = '';
        }

        const msgDiv = document.createElement('div');
        msgDiv.className = `message ${sender}`; 
        
        const id = 'msg-' + Date.now();
        msgDiv.id = id;

        if (isLoading) msgDiv.style.color = '#888';
        
        let formattedText = text.replace(/\*\*(.*?)\*\*/g, '<b>$1</b>').replace(/\n/g, '<br>');
        msgDiv.innerHTML = formattedText;

        feed.appendChild(msgDiv);
        feed.scrollTop = feed.scrollHeight;
        return id;
    }

    function removeMessage(id) {
        const el = document.getElementById(id);
        if (el) el.remove();
    }
});