// State
let activeRunId = null;
let pollTimer = null;
let selectedFileId = null;
let uploadedFiles = {};
let isAnalyzing = false;
let selectedModel = null;
let conversationId = null;

// DOM Elements
const elements = {
    stopBtn: document.getElementById('stopBtn'),
    modelSelect: document.getElementById('modelSelect'),
    targetUrl: document.getElementById('targetUrl'),
    maxSteps: document.getElementById('maxSteps'),
    statusDot: document.querySelector('.status-dot'),
    statusText: document.querySelector('.status-text'),
    runInfo: document.getElementById('runInfo'),
    chatMessages: document.getElementById('chatMessages'),
    fileDrop: document.getElementById('fileDrop'),
    fileInput: document.getElementById('fileInput'),
    fileList: document.getElementById('fileList'),
    fileActions: document.getElementById('fileActions'),
    analyzeBtn: document.getElementById('analyzeBtn'),
    stringsBtn: document.getElementById('stringsBtn'),
    userInput: document.getElementById('userInput'),
    sendBtn: document.getElementById('sendBtn')
};

// Initialize
document.addEventListener('DOMContentLoaded', () => {
    loadModels();
    setupEventListeners();
    elements.userInput.focus();
});

// Setup Event Listeners
function setupEventListeners() {
    elements.stopBtn.addEventListener('click', stopAgent);
    
    // File Upload
    elements.fileDrop.addEventListener('click', () => elements.fileInput.click());
    elements.fileInput.addEventListener('change', handleFileUpload);
    elements.fileDrop.addEventListener('dragover', (e) => {
        e.preventDefault();
        elements.fileDrop.classList.add('dragover');
    });
    elements.fileDrop.addEventListener('dragleave', () => {
        elements.fileDrop.classList.remove('dragover');
    });
    elements.fileDrop.addEventListener('drop', (e) => {
        e.preventDefault();
        elements.fileDrop.classList.remove('dragover');
        if (e.dataTransfer.files.length) {
            handleSelectedFile(e.dataTransfer.files[0]);
        }
    });
    
    // File Analysis
    elements.analyzeBtn.addEventListener('click', analyzeFile);
    elements.stringsBtn.addEventListener('click', listStrings);
    
    // Manual input
    elements.sendBtn.addEventListener('click', sendMessage);
    elements.userInput.addEventListener('keypress', (e) => {
        if (e.key === 'Enter') sendMessage();
    });
    
    // Model selection
    elements.modelSelect.addEventListener('change', (e) => {
        selectedModel = e.target.value;
    });
}

// Load Models
async function loadModels() {
    elements.modelSelect.innerHTML = '<option value="">Loading models...</option>';
    
    try {
        const response = await fetch('/api/models');
        
        if (!response.ok) {
            throw new Error('Failed to load models');
        }
        
        const data = await response.json();
        renderModels(data.models || []);
    } catch (error) {
        elements.modelSelect.innerHTML = '<option value="">Ollama unavailable</option>';
        console.error('Failed to load models:', error);
    }
}

function renderModels(models, selectedModelParam = null) {
    elements.modelSelect.innerHTML = '';
    
    if (!models.length) {
        elements.modelSelect.innerHTML = '<option value="">No models found</option>';
        return;
    }
    
    models.forEach(model => {
        const option = document.createElement('option');
        option.value = model.name;
        option.textContent = model.running ? `${model.name} (running)` : model.name;
        option.selected = selectedModelParam === model.name;
        elements.modelSelect.appendChild(option);
    });
    
    if (!selectedModel && models.length > 0) {
        selectedModel = models[0].name;
        elements.modelSelect.value = selectedModel;
    }
}

// Handle File Upload
async function handleFileUpload(event) {
    const file = event.target.files[0];
    if (file) {
        await handleSelectedFile(file);
    }
}

async function handleSelectedFile(file) {
    const formData = new FormData();
    formData.append('file', file);
    
    try {
        const response = await fetch('/api/upload', {
            method: 'POST',
            body: formData
        });
        
        if (!response.ok) {
            throw new Error('Upload failed');
        }
        
        const data = await response.json();
        addFileToList(data);
        
        // Show message about file upload
        addUserMessage(`📁 I've uploaded ${data.filename}`);
        addAgentMessage(`Great! I've received the file "${data.filename}". It looks like a ${data.file_type}. What would you like me to do with it?\n\n• Click "Analyze File" to analyze it\n• Click "List Strings" to extract strings\n• Or just ask me questions about it!`);
    } catch (error) {
        console.error('Upload error:', error);
        addSystemMessage(`❌ Failed to upload file: ${error.message}`);
    }
}

function addFileToList(fileData) {
    uploadedFiles[fileData.file_id] = fileData;
    
    const fileEl = document.createElement('div');
    fileEl.className = 'file-item';
    fileEl.dataset.fileId = fileData.file_id;
    fileEl.innerHTML = `
        <div class="file-info">
            <div class="file-name">${escapeHtml(fileData.filename)}</div>
            <div class="file-details">
                ${formatFileSize(fileData.size)} • ${fileData.file_type} • ${fileData.md5.substring(0, 8)}...
            </div>
        </div>
        <span class="file-remove" data-action="remove">×</span>
    `;
    
    fileEl.addEventListener('click', (e) => {
        if (e.target.dataset.action === 'remove') {
            removeFile(fileData.file_id);
        } else {
            selectFile(fileData.file_id);
        }
    });
    
    elements.fileList.appendChild(fileEl);
    selectFile(fileData.file_id);
}

function selectFile(fileId) {
    selectedFileId = fileId;
    
    // Update UI
    document.querySelectorAll('.file-item').forEach(el => {
        el.classList.toggle('selected', el.dataset.fileId === fileId);
    });
    
    elements.fileActions.style.display = 'flex';
    elements.fileActions.style.flexDirection = 'column';
}

async function removeFile(fileId) {
    try {
        await fetch(`/api/files/${fileId}`, {
            method: 'DELETE'
        });
    } catch (error) {
        console.error('Delete error:', error);
    }
    
    delete uploadedFiles[fileId];
    const fileEl = document.querySelector(`[data-file-id="${fileId}"]`);
    if (fileEl) fileEl.remove();
    
    if (selectedFileId === fileId) {
        selectedFileId = null;
        elements.fileActions.style.display = 'none';
    }
}

function formatFileSize(bytes) {
    if (bytes < 1024) return bytes + ' B';
    else if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB';
    else return (bytes / (1024 * 1024)).toFixed(1) + ' MB';
}

// File Analysis
async function analyzeFile() {
    if (!selectedFileId || isAnalyzing) return;
    
    isAnalyzing = true;
    addUserMessage('🔍 Can you analyze this file?');
    await runFileAnalysis('analyze');
}

async function listStrings() {
    if (!selectedFileId || isAnalyzing) return;
    
    isAnalyzing = true;
    addUserMessage('📝 Extract all strings from this file');
    await runFileAnalysis('strings');
}

async function runFileAnalysis(mode) {
    setStatus('running');
    
    addAgentMessage(`Sure! Let me ${mode === 'analyze' ? 'analyze the file' : 'extract the strings'}...`);
    
    try {
        const response = await fetch(`/api/files/${selectedFileId}/analyze`, {
            method: 'POST'
        });
        
        if (!response.ok) {
            throw new Error('Analysis failed');
        }
        
        const data = await response.json();
        
        if (data.analysis) {
            if (mode === 'analyze') {
                addResultMessage(data.analysis);
                const fileType = data.analysis.file_info?.type || 'unknown';
                addAgentMessage(`I've analyzed the file. It appears to be ${fileType}. Is there anything specific you'd like me to look for?`);
            } else if (mode === 'strings' && data.analysis.strings) {
                const output = `=== Extracted Strings (${data.analysis.strings.length} total) ===\n\n` + 
                       data.analysis.strings.slice(0, 50).join('\n') +
                       (data.analysis.strings.length > 50 ? `\n\n... and ${data.analysis.strings.length - 50} more strings!` : '');
                addResultMessage({ output });
                addAgentMessage(`I've extracted ${data.analysis.strings.length} strings. Would you like me to search for anything specific in them?`);
            }
        }
    } catch (error) {
        addErrorMessage({ message: `Failed to analyze file: ${error.message}` });
    }
    
    isAnalyzing = false;
    setStatus('ready');
}

// Send Message - Now with real LLM support!
async function sendMessage() {
    const message = elements.userInput.value.trim();
    if (!message) return;
    
    elements.userInput.value = '';
    addUserMessage(message);
    
    // Handle special commands first
    const lowerMessage = message.toLowerCase();
    
    if (lowerMessage === 'help') {
        showHelp();
        return;
    }
    
    if (selectedFileId) {
        if (lowerMessage.includes('analyze') || lowerMessage.includes('look at') || lowerMessage.includes('what is')) {
            await analyzeFile();
            return;
        }
        if (lowerMessage.includes('string') || lowerMessage.includes('extract') || lowerMessage.includes('show')) {
            await listStrings();
            return;
        }
    }
    
    if (elements.targetUrl.value && (lowerMessage.includes('scan') || lowerMessage.includes('explore') || lowerMessage.includes('look at'))) {
        await startAgentForTarget(message);
        return;
    }
    
    // Otherwise, send to LLM for a real response!
    await sendToLLM(message);
}

async function sendToLLM(message) {
    if (!selectedModel) {
        addAgentMessage('Please select a model first from the dropdown!');
        return;
    }
    
    // Show a typing indicator
    const typingId = Date.now();
    addTypingIndicator(typingId);
    
    try {
        const response = await fetch('/api/chat', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                message: message,
                model: selectedModel,
                ollama_url: 'http://127.0.0.1:11434',
                conversation_id: conversationId
            })
        });
        
        if (!response.ok) {
            throw new Error('Failed to get response');
        }
        
        const data = await response.json();
        
        // 保存对话ID以便后续对话
        if (data.conversation_id) {
            conversationId = data.conversation_id;
        }
        
        // Remove typing indicator and add real response
        removeTypingIndicator(typingId);
        addAgentMessage(data.response);
    } catch (error) {
        removeTypingIndicator(typingId);
        addSystemMessage(`❌ Error: ${error.message}`);
        addAgentMessage('Oops, something went wrong. Make sure Ollama is running and you have selected a valid model!');
    }
}

function addTypingIndicator(id) {
    const messageEl = document.createElement('div');
    messageEl.className = 'message agent';
    messageEl.id = `typing-${id}`;
    messageEl.innerHTML = `
        <div class="message-avatar">🦊</div>
        <div class="message-content">
            <div class="message-header">
                <span class="message-name">CyberFox</span>
                <span class="message-time">${new Date().toLocaleTimeString()}</span>
            </div>
            <p>Typing...</p>
        </div>
    `;
    elements.chatMessages.appendChild(messageEl);
    elements.chatMessages.scrollTop = elements.chatMessages.scrollHeight;
}

function removeTypingIndicator(id) {
    const typingEl = document.getElementById(`typing-${id}`);
    if (typingEl) {
        typingEl.remove();
    }
}

function handleConversation(message) {
    let response = "I understand you want help with something. Let me clarify:\n\n";
    
    if (!selectedModel) {
        response += "⚠️ First, please select a model from the dropdown on the left.\n\n";
    }
    
    if (!elements.targetUrl.value && !selectedFileId) {
        response += "📋 You can:\n";
        response += "1. Enter a Target URL to scan a web application\n";
        response += "2. Upload a file for reverse engineering\n";
        response += "\nWhat would you like to do?";
    } else {
        if (selectedFileId) {
            response += `📁 I have your file: ${uploadedFiles[selectedFileId].filename}\n`;
            response += "Try saying \"analyze file\" or \"extract strings\"\n";
        }
        if (elements.targetUrl.value) {
            response += `🌐 Target URL set: ${elements.targetUrl.value}\n`;
            response += "Try saying \"scan this target\" or \"explore the website\"\n";
        }
    }
    
    addAgentMessage(response);
}

function showHelp() {
    addAgentMessage(`🦊 CyberFox Help\n\n` +
        `**Quick Commands:**\n` +
        `• "help" - Show this help\n` +
        `• "analyze file" - Analyze uploaded file\n` +
        `• "list strings" - Show strings from file\n` +
        `• "scan target" - Explore web target\n\n` +
        `**Features:**\n` +
        `• 🌐 Web vulnerability scanning\n` +
        `• 📁 Binary analysis & reverse engineering\n` +
        `• 🏁 Flag finding & detection\n` +
        `• 🔍 String extraction & searching\n\n` +
        `What would you like me to help you with?`);
}

// Start Agent for Target
async function startAgentForTarget(message) {
    if (!selectedModel) {
        addAgentMessage('Please select a model first from the dropdown!');
        return;
    }
    
    if (!elements.targetUrl.value && !selectedFileId) {
        addAgentMessage('Please either enter a target URL or upload a file first!');
        return;
    }
    
    const payload = {
        target: elements.targetUrl.value || 'file://' + (uploadedFiles[selectedFileId]?.filename || 'uploaded'),
        model: selectedModel,
        max_steps: parseInt(elements.maxSteps.value)
    };
    
    if (selectedFileId) {
        payload.file_id = selectedFileId;
    }
    
    setStatus('running');
    elements.stopBtn.style.display = 'block';
    
    try {
        const response = await fetch('/api/runs', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
        
        if (!response.ok) {
            throw new Error('Failed to start agent');
        }
        
        const data = await response.json();
        activeRunId = data.id;
        elements.runInfo.textContent = `Run ${data.id}`;
        
        pollTimer = window.setInterval(poll, 1000);
        poll();
    } catch (error) {
        setStatus('failed');
        elements.stopBtn.style.display = 'none';
        addSystemMessage(`❌ Error: ${error.message}`);
    }
}

function stopAgent() {
    if (pollTimer) {
        window.clearInterval(pollTimer);
        pollTimer = null;
    }
    activeRunId = null;
    setStatus('ready');
    elements.stopBtn.style.display = 'none';
}

// Poll for Updates
async function poll() {
    if (!activeRunId) return;
    
    try {
        const response = await fetch(`/api/runs/${activeRunId}`);
        const run = await response.json();
        
        renderEvents(run.events || []);
        
        if (run.status !== 'running') {
            window.clearInterval(pollTimer);
            pollTimer = null;
            setStatus(run.status);
            elements.stopBtn.style.display = 'none';
            
            if (run.message) {
                addAgentMessage(run.message);
            }
        }
    } catch (error) {
        console.error('Polling error:', error);
    }
}

function renderEvents(events) {
    if (!events.length) return;
    
    events.forEach(event => {
        if (!event.rendered) {
            renderEvent(event);
            event.rendered = true;
        }
    });
    
    elements.chatMessages.scrollTop = elements.chatMessages.scrollHeight;
}

function renderEvent(event) {
    if (event.kind === 'action') {
        addActionMessage(event.payload, event.created_at);
    } else if (event.kind === 'result') {
        addResultMessage(event.payload);
    } else if (event.kind === 'error') {
        addErrorMessage(event.payload);
    }
}

// Message Rendering
function addUserMessage(text) {
    const messageEl = document.createElement('div');
    messageEl.className = 'message user';
    messageEl.innerHTML = `
        <div class="message-content">
            <div class="message-header">
                <span class="message-name">You</span>
                <span class="message-time">${new Date().toLocaleTimeString()}</span>
            </div>
            <p>${escapeHtml(text)}</p>
        </div>
    `;
    elements.chatMessages.appendChild(messageEl);
    elements.chatMessages.scrollTop = elements.chatMessages.scrollHeight;
}

function addAgentMessage(text) {
    const messageEl = document.createElement('div');
    messageEl.className = 'message agent';
    
    // 尝试解析思考过程和回复
    let thinkingContent = '';
    let responseContent = text;
    
    // 检查是否有思考过程标记
    const thinkingMatch = text.match(/\*\*思考过程.*?\*\*[:]?\s*([\s\S]*?)(?:\*\*回复.*?\*\*|---|$)/i);
    const thinkingMatch2 = text.match(/思考过程.*?:\s*([\s\S]*?)(?:回复|---|$)/i);
    const responseMatch = text.match(/\*\*回复.*?\*\*[:]?\s*([\s\S]*)$/i);
    const responseMatch2 = text.match(/回复.*?:\s*([\s\S]*)$/i);
    
    if (thinkingMatch && thinkingMatch[1]) {
        thinkingContent = thinkingMatch[1].trim();
    } else if (thinkingMatch2 && thinkingMatch2[1]) {
        thinkingContent = thinkingMatch2[1].trim();
    }
    
    if (responseMatch && responseMatch[1]) {
        responseContent = responseMatch[1].trim();
    } else if (responseMatch2 && responseMatch2[1]) {
        responseContent = responseMatch2[1].trim();
    }
    
    // 构建消息HTML
    let messageHtml = `
        <div class="message-avatar">🦊</div>
        <div class="message-content">
            <div class="message-header">
                <span class="message-name">CyberFox</span>
                <span class="message-time">${new Date().toLocaleTimeString()}</span>
            </div>
    `;
    
    // 如果有思考过程，特殊展示
    if (thinkingContent) {
        messageHtml += `
            <div class="thinking-section">
                <div class="thinking-header">
                    💭 思考过程
                </div>
                <div class="thinking-content">${formatMessage(thinkingContent)}</div>
            </div>
        `;
    }
    
    // 添加回复
    messageHtml += `
        <div class="response-section">
            ${thinkingContent ? '<div class="response-header">回复</div>' : ''}
            <p>${formatMessage(responseContent)}</p>
        </div>
    `;
    
    messageHtml += `</div>`;
    messageEl.innerHTML = messageHtml;
    elements.chatMessages.appendChild(messageEl);
    elements.chatMessages.scrollTop = elements.chatMessages.scrollHeight;
}

function addSystemMessage(text) {
    const messageEl = document.createElement('div');
    messageEl.className = 'message system';
    messageEl.innerHTML = `
        <div class="message-content">
            <p>${escapeHtml(text)}</p>
        </div>
    `;
    elements.chatMessages.appendChild(messageEl);
    elements.chatMessages.scrollTop = elements.chatMessages.scrollHeight;
}

function addActionMessage(action, timestamp) {
    const messageEl = document.createElement('div');
    messageEl.className = 'message action';
    
    let content = `<p><strong>⚡ Action: ${escapeHtml(action.tool)}</strong></p>`;
    
    if (action.reason) {
        content += `<p><em>Reason:</em> ${escapeHtml(action.reason)}</p>`;
    }
    
    if (action.tool === 'http_request') {
        content += `<p><strong>${escapeHtml(action.method || 'GET')} ${escapeHtml(action.path || '/')}</strong></p>`;
        if (action.data) {
            content += `<pre>${escapeHtml(JSON.stringify(action.data, null, 2))}</pre>`;
        }
    } else if (action.tool === 'note') {
        content += `<p>${escapeHtml(action.message || '')}</p>`;
    }
    
    messageEl.innerHTML = `
        <div class="message-avatar">⚡</div>
        <div class="message-content">
            <div class="message-header">
                <span class="message-name">Agent Action</span>
                <span class="message-time">${new Date(timestamp).toLocaleTimeString()}</span>
            </div>
            ${content}
        </div>
    `;
    
    elements.chatMessages.appendChild(messageEl);
    elements.chatMessages.scrollTop = elements.chatMessages.scrollHeight;
}

function addResultMessage(result) {
    const messageEl = document.createElement('div');
    messageEl.className = 'message result';
    
    let output = '';
    if (result.output) {
        output = `<pre>${escapeHtml(result.output)}</pre>`;
    } else if (typeof result === 'string') {
        output = `<pre>${escapeHtml(result)}</pre>`;
    } else {
        output = `<pre>${escapeHtml(JSON.stringify(result, null, 2))}</pre>`;
    }
    
    messageEl.innerHTML = `
        <div class="message-avatar">📋</div>
        <div class="message-content">
            <div class="message-header">
                <span class="message-name">Result</span>
            </div>
            ${output}
        </div>
    `;
    
    elements.chatMessages.appendChild(messageEl);
    elements.chatMessages.scrollTop = elements.chatMessages.scrollHeight;
}

function addErrorMessage(error) {
    const messageEl = document.createElement('div');
    messageEl.className = 'message error';
    
    messageEl.innerHTML = `
        <div class="message-avatar">⚠️</div>
        <div class="message-content">
            <div class="message-header">
                <span class="message-name">Error</span>
            </div>
            <pre>${escapeHtml(error.message || 'An error occurred')}</pre>
        </div>
    `;
    
    elements.chatMessages.appendChild(messageEl);
    elements.chatMessages.scrollTop = elements.chatMessages.scrollHeight;
}

function formatMessage(text) {
    // Make it handle basic formatting
    let result = escapeHtml(text);
    result = result.replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>');
    result = result.replace(/\n/g, '<br>');
    return result;
}

// Status Management
function setStatus(status) {
    elements.statusDot.className = 'status-dot';
    if (status === 'running') {
        elements.statusDot.classList.add('running');
        elements.statusText.textContent = 'Running';
        elements.runInfo.textContent = 'Active';
    } else if (status === 'completed') {
        elements.statusDot.classList.add('completed');
        elements.statusText.textContent = 'Completed';
        elements.runInfo.textContent = 'Completed';
    } else if (status === 'failed') {
        elements.statusDot.classList.add('failed');
        elements.statusText.textContent = 'Failed';
        elements.runInfo.textContent = 'Failed';
    } else {
        elements.statusText.textContent = 'Ready';
        elements.runInfo.textContent = 'Idle';
    }
}

// Helper Functions
function escapeHtml(text) {
    if (typeof text !== 'string') {
        text = String(text);
    }
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
}
