# Read the backup
with open('frontend/chat.html.backup', 'r', encoding='utf-8') as f:
    content = f.read()

# Find the ask function
old_ask = """async function ask(text) {
  text = (text || '').trim();
  if (!text || busy) return;
  busy = true; sendBtn.disabled = true; stopBtn.hidden = false;
  activeController = new AbortController();
  intro.classList.add('gone');
  document.querySelectorAll('.qp').forEach(q => q.style.display = 'none');
  addMsg('user', text);
  input.value = ''; input.style.height = 'auto'; saveDraft();
  finalBase = '';
  lat.textContent = 'cortex thinking...';
  const t0 = performance.now();
  const trow = typing();
  document.querySelector('.bar').classList.add('processing');
  try {
    const r = await fetch('/chat', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: text }),
      signal: activeController.signal
    });
    if (!r.ok) throw new Error('HTTP ' + r.status);
    const d = await r.json();
    d.reasoningMs = ((performance.now() - t0) / 1000).toFixed(1) + 's';
    trow.remove();
    const answer = d.answer || d.response || 'The cortex returned no content.';
    addMsg('bot', answer, d);
    speak(answer);
    lat.textContent = 'answered in ' + ((performance.now() - t0) / 1000).toFixed(1) + 's';
  } catch (err) {
    trow.remove();
    if (err.name === 'AbortError') {
      addMsg('bot', 'Generation stopped. The browser request was cancelled; a non-streaming backend task may still finish server-side.');
      lat.textContent = 'generation stopped';
    } else {
      addMsg('bot', 'Link to the cortex failed (' + err.message + '). Is the backend running? Try: python backend/main.py');
      lat.textContent = 'link error';
    }
  } finally {
    busy = false; activeController = null;
    sendBtn.disabled = false; stopBtn.hidden = true; input.focus();
    document.querySelector('.bar').classList.remove('processing');
  }
}"""

new_ask = """async function ask(text) {
  text = (text || '').trim();
  if (!text || busy) return;
  busy = true; sendBtn.disabled = true; stopBtn.hidden = false;
  activeController = new AbortController();
  intro.classList.add('gone');
  document.querySelectorAll('.qp').forEach(q => q.style.display = 'none');
  addMsg('user', text);
  input.value = ''; input.style.height = 'auto'; saveDraft();
  finalBase = '';
  lat.textContent = 'cortex thinking...';
  const t0 = performance.now();
  const trow = typing();
  document.querySelector('.bar').classList.add('processing');
  
  // Show streaming status
  const streamStatus = document.getElementById('stream-status');
  const streamStatusText = document.getElementById('stream-status-text');
  streamStatus.classList.add('active');
  streamStatusText.textContent = 'Connecting to cortex...';
  
  let answerBuffer = '';
  let thoughtBuffer = '';
  let currentThoughtRow = null;
  let subtaskCount = 0;
  let toolCount = 0;
  let lastEventTime = performance.now();
  
  try {
    const r = await fetch('/v1/chat/stream', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: text, mode: 'coding', stream: true, effort: 'balanced', extended_thinking: false, deep_research: false, artifacts: true }),
      signal: activeController.signal
    });
    if (!r.ok) throw new Error('HTTP ' + r.status);
    
    streamStatusText.textContent = 'Receiving stream...';
    const reader = r.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    
    const processEvent = (eventType, data) => {
      lastEventTime = performance.now();
      streamStatusText.textContent = eventType === 'thought' ? 'Reasoning...' : 
                                    eventType === 'tool_call' ? 'Using tool: ' + data.tool_id :
                                    eventType === 'observation' ? 'Tool completed' :
                                    eventType === 'answer' ? 'Finalizing...' : 'Processing...';
      
      if (eventType === 'start') {
        console.log('Stream started:', data.model);
      } else if (eventType === 'thought') {
        const content = data.content || '';
        if (content.trim()) {
          // Show thinking in real-time
          if (!currentThoughtRow) {
            currentThoughtRow = document.createElement('div');
            currentThoughtRow.className = 'row bot';
            currentThoughtRow.innerHTML = '<div class="bubble"><div class="meta"><span>NEXUS \u00b7 J.A.R.V.I.S.</span><span>thinking</span></div>' +
              '<div class="subtask-block"><div class="subtask-header"><span class="dot"></span><span>Thinking</span><span class="dur"></span></div>' +
              '<div class="subtask-body"></div></div></div>';
            box.appendChild(currentThoughtRow);
            scrollDown();
          }
          const body = currentThoughtRow.querySelector('.subtask-body');
          if (body) body.textContent = content;
          const dur = currentThoughtRow.querySelector('.dur');
          if (dur) dur.textContent = ((performance.now() - t0) / 1000).toFixed(1) + 's';
          scrollDown();
        }
      } else if (eventType === 'tool_call') {
        // Remove thinking row if exists
        if (currentThoughtRow) { currentThoughtRow.remove(); currentThoughtRow = null; }
        
        toolCount++;
        const toolId = data.tool_id || 'unknown';
        const params = data.params || {};
        const paramStr = JSON.stringify(params).slice(0, 200);
        
        // Determine tool type for styling
        let toolClass = '';
        if (toolId.includes('read') || toolId === 'grep' || toolId === 'find_files' || toolId === 'list_directory') toolClass = 'read';
        else if (toolId.includes('write') || toolId.includes('edit') || toolId === 'create_file') toolClass = 'write';
        else if (toolId.includes('shell') || toolId === 'run_shell') toolClass = 'shell';
        else if (toolId.includes('search')) toolClass = 'search';
        else toolClass = 'edit';
        
        // Create tool call card
        const toolRow = document.createElement('div');
        toolRow.className = 'row bot';
        const toolIcon = getToolIcon(toolId);
        const startTime = performance.now();
        toolRow.innerHTML = '<div class="bubble"><div class="meta"><span>NEXUS \u00b7 J.A.R.V.I.S.</span><span>tool</span></div>' +
          '<div class="subtask-block"><div class="subtask-header"><span class="dot"></span><span>Tool Call</span><span class="dur"></span></div>' +
          '<div class="subtask-body">' +
          '  <div class="subtask-tool ' + toolClass + '">' +
          '    <span class="icon">' + toolIcon + '</span>' +
          '    <span class="name">' + escapeHtml(toolId) + '</span>' +
          '    <span class="params">' + escapeHtml(paramStr) + '</span>' +
          '    <span class="duration">0.0s</span>' +
          '  </div>' +
          '  <div class="tool-result"></div>' +
          '</div></div></div>';
        box.appendChild(toolRow);
        scrollDown();
        
        // Store start time on element for duration updates
        toolRow.dataset.toolStart = startTime;
        toolRow.dataset.toolId = toolId;
      } else if (eventType === 'observation') {
        // Find the most recent tool call row and update it
        const toolRows = box.querySelectorAll('.row.bot .subtask-tool');
        if (toolRows.length > 0) {
          const lastTool = toolRows[toolRows.length - 1];
          const toolRow = lastTool.closest('.row');
          const startTime = parseFloat(toolRow.dataset.toolStart) || performance.now();
          const duration = ((performance.now() - startTime) / 1000).toFixed(1);
          
          // Update duration
          const durEl = toolRow.querySelector('.duration');
          if (durEl) durEl.textContent = duration + 's';
          
          // Show result
          const resultEl = toolRow.querySelector('.tool-result');
          const content = data.content || '';
          if (resultEl) {
            resultEl.textContent = content.slice(0, 2000);
            resultEl.classList.toggle('error', data.error || false);
          }
        }
      } else if (eventType === 'answer') {
        answerBuffer = data.content || '';
      } else if (eventType === 'subtask' || eventType === 'exploration') {
        // Handle subtask/exploration events
        subtaskCount++;
        const badge = document.createElement('div');
        badge.className = 'row bot';
        badge.innerHTML = '<div class="bubble">' +
          '<div class="exploration-badge">' +
          '  <span class="count">' + subtaskCount + '</span>' +
          '  <span>' + escapeHtml(data.description || data.message || 'Sub-task') + '</span>' +
          '</div></div>';
        box.appendChild(badge);
        scrollDown();
      }
    };
    
    const handleFrame = (frame) => {
      let event = 'message';
      let data = '';
      frame.split('\n').forEach((line) => {
        if (line.startsWith('event:')) event = line.slice(6).trim();
        else if (line.startsWith('data:')) data += line.slice(5).trim();
      });
      if (!data) return;
      try {
        processEvent(event, JSON.parse(data));
      } catch (e) {
        console.warn('Failed to parse SSE frame:', e);
      }
    };
    
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let split = buffer.indexOf('\n\n');
      while (split >= 0) {
        const frame = buffer.slice(0, split).trim();
        buffer = buffer.slice(split + 2);
        if (frame) handleFrame(frame);
        split = buffer.indexOf('\n\n');
      }
    }
    if (buffer.trim()) handleFrame(buffer.trim());
    
    streamStatus.classList.remove('active');
    trow.remove();
    
    // If we have an answer, show it
    if (answerBuffer) {
      const d = { answer: answerBuffer, reasoning: thoughtBuffer, tools_used: [], memories_recalled: 0 };
      d.reasoningMs = ((performance.now() - t0) / 1000).toFixed(1) + 's';
      addMsg('bot', answerBuffer, d);
      speak(answerBuffer);
    } else if (thoughtBuffer) {
      const d = { answer: thoughtBuffer, reasoning: thoughtBuffer, tools_used: [], memories_recalled: 0 };
      d.reasoningMs = ((performance.now() - t0) / 1000).toFixed(1) + 's';
      addMsg('bot', thoughtBuffer, d);
      speak(thoughtBuffer);
    } else {
      addMsg('bot', 'The cortex returned no content.');
    }
    lat.textContent = 'answered in ' + ((performance.now() - t0) / 1000).toFixed(1) + 's';
  } catch (err) {
    streamStatus.classList.remove('active');
    trow.remove();
    if (err.name === 'AbortError') {
      addMsg('bot', 'Generation stopped. The browser request was cancelled; a non-streaming backend task may still finish server-side.');
      lat.textContent = 'generation stopped';
    } else {
      addMsg('bot', 'Link to the cortex failed (' + err.message + '). Is the backend running? Try: python -m uvicorn nexus.infrastructure.api.main:app --host 127.0.0.1 --port 8000');
      lat.textContent = 'link error';
    }
  } finally {
    busy = false; activeController = null;
    sendBtn.disabled = false; stopBtn.hidden = true; input.focus();
    document.querySelector('.bar').classList.remove('processing');
    streamStatus.classList.remove('active');
  }
}

// Helper to get tool icon
function getToolIcon(toolId) {
  if (toolId.includes('read') || toolId === 'grep' || toolId === 'find_files' || toolId === 'list_directory') return '\uD83D\uDCD6';
  if (toolId.includes('write') || toolId === 'create_file') return '\u270F\uFE0F';
  if (toolId.includes('edit')) return '\u2702\uFE0F';
  if (toolId.includes('shell') || toolId === 'run_shell') return '\uD83D\uDC1A';
  if (toolId.includes('search') || toolId === 'find_files') return '\uD83D\uDD0D';
  if (toolId.includes('git')) return '\uD83C\uDF3F';
  if (toolId === 'calculator') return '\uD83E\uDD6E';
  if (toolId === 'current_datetime') return '\uD83D\uDD50';
  return '\uD83D\uDD27';
}"""

# Read the backup
with open('frontend/chat.html.backup', 'r', encoding='utf-8') as f:
    content = f.read()

# Find and replace the ask function
old_ask = """async function ask(text) {
  text = (text || '').trim();
  if (!text || busy) return;
  busy = true; sendBtn.disabled = true; stopBtn.hidden = false;
  activeController = new AbortController();
  intro.classList.add('gone');
  document.querySelectorAll('.qp').forEach(q => q.style.display = 'none');
  addMsg('user', text);
  input.value = ''; input.style.height = 'auto'; saveDraft();
  finalBase = '';
  lat.textContent = 'cortex thinking...';
  const t0 = performance.now();
  const trow = typing();
  document.querySelector('.bar').classList.add('processing');
  try {
    const r = await fetch('/chat', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: text }),
      signal: activeController.signal
    });
    if (!r.ok) throw new Error('HTTP ' + r.status);
    const d = await r.json();
    d.reasoningMs = ((performance.now() - t0) / 1000).toFixed(1) + 's';
    trow.remove();
    const answer = d.answer || d.response || 'The cortex returned no content.';
    addMsg('bot', answer, d);
    speak(answer);
    lat.textContent = 'answered in ' + ((performance.now() - t0) / 1000).toFixed(1) + 's';
  } catch (err) {
    trow.remove();
    if (err.name === 'AbortError') {
      addMsg('bot', 'Generation stopped. The browser request was cancelled; a non-streaming backend task may still finish server-side.');
      lat.textContent = 'generation stopped';
    } else {
      addMsg('bot', 'Link to the cortex failed (' + err.message + '). Is the backend running? Try: python backend/main.py');
      lat.textContent = 'link error';
    }
  } finally {
    busy = false; activeController = null;
    sendBtn.disabled = false; stopBtn.hidden = true; input.focus();
    document.querySelector('.bar').classList.remove('processing');
  }
}"""

new_ask = """async function ask(text) {
  text = (text || '').trim();
  if (!text || busy) return;
  busy = true; sendBtn.disabled = true; stopBtn.hidden = false;
  activeController = new AbortController();
  intro.classList.add('gone');
  document.querySelectorAll('.qp').forEach(q => q.style.display = 'none');
  addMsg('user', text);
  input.value = ''; input.style.height = 'auto'; saveDraft();
  finalBase = '';
  lat.textContent = 'cortex thinking...';
  const t0 = performance.now();
  const trow = typing();
  document.querySelector('.bar').classList.add('processing');
  
  // Show streaming status
  const streamStatus = document.getElementById('stream-status');
  const streamStatusText = document.getElementById('stream-status-text');
  streamStatus.classList.add('active');
  streamStatusText.textContent = 'Connecting to cortex...';
  
  let answerBuffer = '';
  let thoughtBuffer = '';
  let currentThoughtRow = null;
  let subtaskCount = 0;
  let toolCount = 0;
  let lastEventTime = performance.now();
  
  try {
    const r = await fetch('/v1/chat/stream', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: text, mode: 'coding', stream: true, effort: 'balanced', extended_thinking: false, deep_research: false, artifacts: true }),
      signal: activeController.signal
    });
    if (!r.ok) throw new Error('HTTP ' + r.status);
    
    streamStatusText.textContent = 'Receiving stream...';
    const reader = r.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    
    const processEvent = (eventType, data) => {
      lastEventTime = performance.now();
      streamStatusText.textContent = eventType === 'thought' ? 'Reasoning...' : 
                                    eventType === 'tool_call' ? 'Using tool: ' + data.tool_id :
                                    eventType === 'observation' ? 'Tool completed' :
                                    eventType === 'answer' ? 'Finalizing...' : 'Processing...';
      
      if (eventType === 'start') {
        console.log('Stream started:', data.model);
      } else if (eventType === 'thought') {
        const content = data.content || '';
        if (content.trim()) {
          // Show thinking in real-time
          if (!currentThoughtRow) {
            currentThoughtRow = document.createElement('div');
            currentThoughtRow.className = 'row bot';
            currentThoughtRow.innerHTML = '<div class="bubble"><div class="meta"><span>NEXUS \u00b7 J.A.R.V.I.S.</span><span>thinking</span></div>' +
              '<div class="subtask-block"><div class="subtask-header"><span class="dot"></span><span>Thinking</span><span class="dur"></span></div>' +
              '<div class="subtask-body"></div></div></div>';
            box.appendChild(currentThoughtRow);
            scrollDown();
          }
          const body = currentThoughtRow.querySelector('.subtask-body');
          if (body) body.textContent = content;
          const dur = currentThoughtRow.querySelector('.dur');
          if (dur) dur.textContent = ((performance.now() - t0) / 1000).toFixed(1) + 's';
          scrollDown();
        }
      } else if (eventType === 'tool_call') {
        // Remove thinking row if exists
        if (currentThoughtRow) { currentThoughtRow.remove(); currentThoughtRow = null; }
        
        toolCount++;
        const toolId = data.tool_id || 'unknown';
        const params = data.params || {};
        const paramStr = JSON.stringify(params).slice(0, 200);
        
        // Determine tool type for styling
        let toolClass = '';
        if (toolId.includes('read') || toolId === 'grep' || toolId === 'find_files' || toolId === 'list_directory') toolClass = 'read';
        else if (toolId.includes('write') || toolId.includes('edit') || toolId === 'create_file') toolClass = 'write';
        else if (toolId.includes('shell') || toolId === 'run_shell') toolClass = 'shell';
        else if (toolId.includes('search')) toolClass = 'search';
        else toolClass = 'edit';
        
        // Create tool call card
        const toolRow = document.createElement('div');
        toolRow.className = 'row bot';
        const toolIcon = getToolIcon(toolId);
        const startTime = performance.now();
        toolRow.innerHTML = '<div class="bubble"><div class="meta"><span>NEXUS \u00b7 J.A.R.V.I.S.</span><span>tool</span></div>' +
          '<div class="subtask-block"><div class="subtask-header"><span class="dot"></span><span>Tool Call</span><span class="dur"></span></div>' +
          '<div class="subtask-body">' +
          '  <div class="subtask-tool ' + toolClass + '">' +
          '    <span class="icon">' + toolIcon + '</span>' +
          '    <span class="name">' + escapeHtml(toolId) + '</span>' +
          '    <span class="params">' + escapeHtml(paramStr) + '</span>' +
          '    <span class="duration">0.0s</span>' +
          '  </div>' +
          '  <div class="tool-result"></div>' +
          '</div></div></div>';
        box.appendChild(toolRow);
        scrollDown();
        
        // Store start time on element for duration updates
        toolRow.dataset.toolStart = startTime;
        toolRow.dataset.toolId = toolId;
      } else if (eventType === 'observation') {
        // Find the most recent tool call row and update it
        const toolRows = box.querySelectorAll('.row.bot .subtask-tool');
        if (toolRows.length > 0) {
          const lastTool = toolRows[toolRows.length - 1];
          const toolRow = lastTool.closest('.row');
          const startTime = parseFloat(toolRow.dataset.toolStart) || performance.now();
          const duration = ((performance.now() - startTime) / 1000).toFixed(1);
          
          // Update duration
          const durEl = toolRow.querySelector('.duration');
          if (durEl) durEl.textContent = duration + 's';
          
          // Show result
          const resultEl = toolRow.querySelector('.tool-result');
          const content = data.content || '';
          if (resultEl) {
            resultEl.textContent = content.slice(0, 2000);
            resultEl.classList.toggle('error', data.error || false);
          }
        }
      } else if (eventType === 'answer') {
        answerBuffer = data.content || '';
      } else if (eventType === 'subtask' || eventType === 'exploration') {
        // Handle subtask/exploration events
        subtaskCount++;
        const badge = document.createElement('div');
        badge.className = 'row bot';
        badge.innerHTML = '<div class="bubble">' +
          '<div class="exploration-badge">' +
          '  <span class="count">' + subtaskCount + '</span>' +
          '  <span>' + escapeHtml(data.description || data.message || 'Sub-task') + '</span>' +
          '</div></div>';
        box.appendChild(badge);
        scrollDown();
      }
    };
    
    const handleFrame = (frame) => {
      let event = 'message';
      let data = '';
      frame.split('\n').forEach((line) => {
        if (line.startsWith('event:')) event = line.slice(6).trim();
        else if (line.startsWith('data:')) data += line.slice(5).trim();
      });
      if (!data) return;
      try {
        processEvent(event, JSON.parse(data));
      } catch (e) {
        console.warn('Failed to parse SSE frame:', e);
      }
    };
    
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let split = buffer.indexOf('\n\n');
      while (split >= 0) {
        const frame = buffer.slice(0, split).trim();
        buffer = buffer.slice(split + 2);
        if (frame) handleFrame(frame);
        split = buffer.indexOf('\n\n');
      }
    }
    if (buffer.trim()) handleFrame(buffer.trim());
    
    streamStatus.classList.remove('active');
    trow.remove();
    
    // If we have an answer, show it
    if (answerBuffer) {
      const d = { answer: answerBuffer, reasoning: thoughtBuffer, tools_used: [], memories_recalled: 0 };
      d.reasoningMs = ((performance.now() - t0) / 1000).toFixed(1) + 's';
      addMsg('bot', answerBuffer, d);
      speak(answerBuffer);
    } else if (thoughtBuffer) {
      const d = { answer: thoughtBuffer, reasoning: thoughtBuffer, tools_used: [], memories_recalled: 0 };
      d.reasoningMs = ((performance.now() - t0) / 1000).toFixed(1) + 's';
      addMsg('bot', thoughtBuffer, d);
      speak(thoughtBuffer);
    } else {
      addMsg('bot', 'The cortex returned no content.');
    }
    lat.textContent = 'answered in ' + ((performance.now() - t0) / 1000).toFixed(1) + 's';
  } catch (err) {
    streamStatus.classList.remove('active');
    trow.remove();
    if (err.name === 'AbortError') {
      addMsg('bot', 'Generation stopped. The browser request was cancelled; a non-streaming backend task may still finish server-side.');
      lat.textContent = 'generation stopped';
    } else {
      addMsg('bot', 'Link to the cortex failed (' + err.message + '). Is the backend running? Try: python -m uvicorn nexus.infrastructure.api.main:app --host 127.0.0.1 --port 8000');
      lat.textContent = 'link error';
    }
  } finally {
    busy = false; activeController = null;
    sendBtn.disabled = false; stopBtn.hidden = true; input.focus();
    document.querySelector('.bar').classList.remove('processing');
    streamStatus.classList.remove('active');
  }
}

// Helper to get tool icon
function getToolIcon(toolId) {
  if (toolId.includes('read') || toolId === 'grep' || toolId === 'find_files' || toolId === 'list_directory') return '\uD83D\uDCD6';
  if (toolId.includes('write') || toolId === 'create_file') return '\u270F\uFE0F';
  if (toolId.includes('edit')) return '\u2702\uFE0F';
  if (toolId.includes('shell') || toolId === 'run_shell') return '\uD83D\uDC1A';
  if (toolId.includes('search') || toolId === 'find_files') return '\uD83D\uDD0D';
  if (toolId.includes('git')) return '\uD83C\uDF3F';
  if (toolId === 'calculator') return '\uD83E\uDD6E';
  if (toolId === 'current_datetime') return '\uD83D\uDD50';
  return '\uD83D\uDD27';
}"""

if old_ask in content:
    content = content.replace(old_ask, new_ask)
    print('Replaced successfully')
else:
    print('NOT FOUND - searching...')
    # Try to find partial
    idx = content.find('async function ask(text)')
    if idx >= 0:
        print(f'Found at index {idx}')
        # Print context
        print(content[idx:idx+200])
    else:
        print('Function not found at all')

with open('frontend/chat.html', 'w', encoding='utf-8') as f:
    f.write(content)