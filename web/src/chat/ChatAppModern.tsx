/**
 * Modern Enterprise Chat App
 * Clean, enterprise-grade chat UI with semantic memory and tool integration
 */

import React, { useState, useEffect, useRef, useCallback, useMemo } from 'react';
import { useStandaloneChatController } from './useStandaloneChatController';
import { Paperclip, Send, Mic, Bot, User, Menu, X, Search, Sparkles, MoreVertical, Paperclip as PaperclipIcon, ArrowRight, Check, RotateCcw, Copy, Download, Code2, Bug, ChevronDown, ChevronRight } from 'lucide-react';
import { api } from '../services/api';
import './ChatStyles.css';

interface Message {
  id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  timestamp: string;
  thinking?: string;
  toolsUsed?: string[];
  attachments?: Array<{
    id: string;
    name: string;
    type: string;
    size: number;
    previewUrl?: string;
  }>;
}

interface Conversation {
  id: string;
  title: string;
  preview: string;
  timestamp: string;
  messageCount: number;
}

interface Attachment {
  id: string;
  file: File;
  kind: 'image' | 'video' | 'audio' | 'doc';
  previewUrl: string | null;
}

export const ChatAppModern: React.FC = () => {
  const chat = useStandaloneChatController();
  const [view, setView] = useState<'chat' | 'sessions'>('chat');
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [input, setInput] = useState('');
  const [isNearBottom, setIsNearBottom] = useState(true);
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const [attachError, setAttachError] = useState('');
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [currentConversationId, setCurrentConversationId] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [isStreaming, setIsStreaming] = useState(false);
  const [showNewChat, setShowNewChat] = useState(false);
  const [newChatTitle, setNewChatTitle] = useState('');
  
  const scrollRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const searchInputRef = useRef<HTMLInputElement>(null);
  const shouldStickToBottomRef = useRef(true);
  const lastAutoScrolledMessageIdRef = useRef<string | null>(null);

  // Sample conversations for demo
  const sampleConversations: Conversation[] = [
    { id: '1', title: 'Project Planning', preview: 'Discussed Q4 roadmap and resource allocation...', timestamp: '2h ago', messageCount: 12 },
    { id: '2', title: 'Code Review', preview: 'Reviewed PR #234 - authentication module...', timestamp: '5h ago', messageCount: 8 },
    { id: '3', title: 'API Design', preview: 'Designed new REST endpoints for user management...', timestamp: '1d ago', messageCount: 15 },
    { id: '4', title: 'Bug Investigation', preview: 'Debugged memory leak in data processing pipeline...', timestamp: '2d ago', messageCount: 22 },
    { id: '5', title: 'Team Sync', preview: 'Weekly standup notes and action items...', timestamp: '3d ago', messageCount: 6 },
  ];

  const [messages, setMessages] = useState<Message[]>([
    {
      id: 'msg-1',
      role: 'assistant',
      content: `Welcome to **Nexus Enterprise Chat**! 👋

I'm your AI assistant powered by enterprise-grade models with access to:
- **Semantic memory** search across your conversations
- **Tool integration** for code execution, file operations, web search
- **Multi-model support** with automatic routing
- **Semantic code search** and dependency analysis

**Quick start:**
- Type \`/\` for slash commands (tools, search, etc.)
- Attach files with the paperclip icon
- Use \`Cmd+Enter\` to send, \`Shift+Enter\` for new line

How can I help you today?`,
      timestamp: new Date().toISOString(),
    }
  ]);

  const filteredConversations = useMemo(() => {
    const query = searchQuery.trim().toLowerCase();
    if (!query) return conversations;
    return conversations.filter(c => 
      c.title.toLowerCase().includes(query) || 
      c.preview.toLowerCase().includes(query)
    );
  }, [conversations, searchQuery]);

  const scrollToBottom = useCallback((behavior: ScrollBehavior = 'smooth') => {
    const el = scrollRef.current;
    if (!el) return;
    shouldStickToBottomRef.current = true;
    setIsNearBottom(true);
    el.scrollTo({ top: el.scrollHeight, behavior });
  }, []);

  const handleScroll = useCallback(() => {
    const el = scrollRef.current;
    if (!el) return;
    const distance = el.scrollHeight - el.scrollTop - el.clientHeight;
    const nearBottom = distance < 100;
    shouldStickToBottomRef.current = nearBottom;
    setIsNearBottom(nearBottom);
  }, []);

  useEffect(() => {
    const frame = requestAnimationFrame(() => scrollToBottom('auto'));
    return () => cancelAnimationFrame(frame);
  }, [messages, scrollToBottom]);

  useEffect(() => {
    if (view !== 'chat' || !scrollRef.current) return;
    const latest = messages[messages.length - 1];
    const latestId = latest?.id || null;
    const userJustSent = latest?.role === 'user' && latestId !== lastAutoScrolledMessageIdRef.current;
    if (userJustSent || shouldStickToBottomRef.current) {
      const frame = requestAnimationFrame(() => scrollToBottom('auto'));
      lastAutoScrolledMessageIdRef.current = latestId;
      return () => cancelAnimationFrame(frame);
    }
    lastAutoScrolledMessageIdRef.current = messages[messages.length - 1]?.id || null;
  }, [messages, scrollToBottom]);

  useEffect(() => {
    const ta = textareaRef.current;
    if (!ta) return;
    ta.style.height = '0px';
    ta.style.height = `${Math.min(ta.scrollHeight, 180)}px`;
  }, [input]);

  const handleSend = useCallback(async (e?: React.FormEvent) => {
    e?.preventDefault();
    const query = input.trim();
    if (!query && !attachments.length) return;
    
    shouldStickToBottomRef.current = true;
    setIsNearBottom(true);
    
    const userMessage: Message = {
      id: `msg-${Date.now()}`,
      role: 'user',
      content: query,
      timestamp: new Date().toISOString(),
      attachments: attachments.length > 0 ? attachments.map(a => ({
        id: a.id,
        name: a.file.name,
        type: a.file.type,
        size: a.file.size,
        previewUrl: a.previewUrl || undefined,
      })) : undefined,
    };
    
    setMessages(prev => [...prev, userMessage]);
    setInput('');
    setAttachments([]);
    setIsStreaming(true);
    
    try {
      const response = await api.sendMessage({
        message: query,
        model: 'auto',
        session_id: currentConversationId || undefined,
        image_urls: attachments
          .filter(a => a.kind === 'image')
          .map(a => a.previewUrl!)
          .filter(Boolean),
      });
      
      const assistantMessage: Message = {
        id: `msg-${Date.now() + 1}`,
        role: 'assistant',
        content: response.response || 'Sorry, I encountered an error.',
        timestamp: new Date().toISOString(),
      };
      
      setMessages(prev => [...prev, assistantMessage]);
    } catch (error) {
      const errorMessage: Message = {
        id: `msg-${Date.now() + 1}`,
        role: 'assistant',
        content: `Error: ${error instanceof Error ? error.message : 'Failed to get response'}`,
        timestamp: new Date().toISOString(),
      };
      setMessages(prev => [...prev, errorMessage]);
    } finally {
      setIsStreaming(false);
    }
  }, [input, attachments, currentConversationId]);

  const handleAttachFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files;
    e.target.value = '';
    if (!files || !files.length) return;
    
    const filesArray = Array.from(files) as File[];
    for (const f of filesArray) {
      const sizeMB = f.size / (1024 * 1024);
      if (sizeMB > 8) {
        alert(`${f.name} exceeds the 8 MB limit`);
        return;
      }
    }
    
    const newAttachments: Attachment[] = filesArray.map(f => ({
      id: `att-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
      file: f,
      kind: f.type.startsWith('image/') ? 'image' : 
            f.type.startsWith('video/') ? 'video' :
            f.type.startsWith('audio/') ? 'audio' : 'doc',
      previewUrl: f.type.startsWith('image/') || f.type.startsWith('video/') 
        ? URL.createObjectURL(f) : null,
    }));
    
    setAttachments(prev => [...prev, ...newAttachments]);
    const names = filesArray.map(f => f.name).join(', ');
    alert(`${filesArray.length} file${filesArray.length > 1 ? 's' : ''} attached: ${names}`);
  };

  const removeAttachment = (id: string) => {
    setAttachments(prev => {
      const target = prev.find(a => a.id === id);
      if (target?.previewUrl) URL.revokeObjectURL(target.previewUrl);
      return prev.filter(a => a.id !== id);
    });
  };

  const handleNewChat = () => {
    setShowNewChat(true);
    setNewChatTitle('');
  };

  const createNewChat = () => {
    if (!newChatTitle.trim()) return;
    const newConv: Conversation = {
      id: `conv-${Date.now()}`,
      title: newChatTitle.trim(),
      preview: '',
      timestamp: 'Just now',
      messageCount: 0,
    };
    setConversations(prev => [newConv, ...prev]);
    setCurrentConversationId(newConv.id);
    setMessages([
      {
        id: `msg-${Date.now()}`,
        role: 'assistant',
        content: `Starting new conversation: **${newChatTitle.trim()}**\n\nHow can I help you?`,
        timestamp: new Date().toISOString(),
      }
    ]);
    setShowNewChat(false);
    setNewChatTitle('');
    setView('chat');
  };

  const handleSearchChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    setSearchQuery(e.target.value);
  };

  const formatTime = (ts: string) => {
    const date = new Date(ts);
    const now = new Date();
    const diff = now.getTime() - date.getTime();
    const mins = Math.floor(diff / 60000);
    const hours = Math.floor(diff / 3600000);
    const days = Math.floor(diff / 86400000);
    
    if (mins < 1) return 'Just now';
    if (mins < 60) return `${mins}m ago`;
    if (hours < 24) return `${hours}h ago`;
    if (days < 7) return `${days}d ago`;
    return date.toLocaleDateString();
  };

  const copyMessage = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      alert('Copied!');
    } catch {
      alert('Failed to copy');
    }
  };

  const toggleSidebar = () => setSidebarOpen(!sidebarOpen);

  const insertPrompt = (prompt: string) => {
    setInput(prompt);
    setTimeout(() => textareaRef.current?.focus(), 50);
  };

  return (
    <div className="chat-app">
      <div className="chat-layout">
        {/* Sidebar Overlay */}
        {sidebarOpen && window.innerWidth < 900 && (
          <div className="chat-sidebar-overlay visible" onClick={() => setSidebarOpen(false)} />
        )}

        {/* Sidebar */}
        <aside className={`chat-sidebar ${sidebarOpen ? 'open' : 'collapsed'}`}>
          <header className="sidebar-header">
            <div className="sidebar-title">
              <div className="sidebar-logo">N</div>
              <span>Nexus Chat</span>
            </div>
            <button className="sidebar-toggle" onClick={toggleSidebar} aria-label="Toggle sidebar">
              <Menu size={20} />
            </button>
          </header>

          <section className="sidebar-section">
            <button className="new-chat-btn" onClick={handleNewChat}>
              <Sparkles size={18} />
              <span>New Chat</span>
            </button>
          </section>

          <section className="sidebar-section">
            <div className="sidebar-section-title">Search</div>
            <div className="chat-search" style={{maxWidth: 'none'}}>
              <Search className="search-icon" size={16} />
              <input
                ref={searchInputRef}
                type="search"
                placeholder="Search conversations..."
                value={searchQuery}
                onChange={handleSearchChange}
                className="search-input"
                style={{width: '100%', paddingLeft: '36px'}}
              />
            </div>
          </section>

          <section className="sidebar-section">
            <div className="sidebar-section-title">Conversations</div>
            <div className="conversation-list">
              {filteredConversations.length === 0 ? (
                <div className="empty-conversations">
                  <div className="empty-icon">💬</div>
                  <p className="empty-title">No conversations</p>
                  <p className="empty-desc">Start a new chat to begin</p>
                  <button className="new-chat-btn" onClick={handleNewChat} style={{width: 'auto', marginTop: '8px'}}>
                    <Sparkles size={16} /> New Chat
                  </button>
                </div>
              ) : (
                filteredConversations.map(conv => (
                  <button
                    key={conv.id}
                    className={`conversation-item ${currentConversationId === conv.id ? 'active' : ''}`}
                    onClick={() => {
                      setCurrentConversationId(conv.id);
                      setView('chat');
                      setSidebarOpen(false);
                    }}
                  >
                    <div className="conversation-icon">
                      <Bot size={18} />
                    </div>
                    <div className="conversation-content">
                      <div className="conversation-title">{conv.title}</div>
                      <div className="conversation-preview">{conv.preview}</div>
                    </div>
                    <div className="conversation-meta">
                      <span className="conversation-time">{conv.timestamp}</span>
                      <span className="conversation-badge">{conv.messageCount}</span>
                    </div>
                  </button>
                ))
              )}
            </div>
          </section>
        </aside>

        {window.innerWidth < 900 && sidebarOpen && (
          <div className="chat-sidebar-overlay visible" onClick={() => setSidebarOpen(false)} />
        )}

        {/* Main Chat Area */}
        <main className="chat-main">
          {/* Top Bar */}
          <header className="chat-topbar">
            <div className="topbar-left">
              <button className="mobile-menu-btn" onClick={toggleSidebar} aria-label="Toggle sidebar">
                <Menu size={20} />
              </button>
              <div className="sidebar-title" style={{fontSize: '16px'}}>
                <Bot size={22} style={{color: 'var(--chat-primary)'}} />
                <span>Nexus Enterprise Chat</span>
              </div>
            </div>

            <div className="topbar-center">
              <div className="model-selector" onClick={() => {}}>
                <Sparkles className="model-selector-icon" size={16} />
                <span>Auto (Nemotron 3.5 VL)</span>
                <ChevronDown size={14} />
              </div>

              <div className="chat-search">
                <Search className="search-icon" size={16} />
                <input
                  ref={searchInputRef}
                  type="search"
                  placeholder="Search messages..."
                  className="search-input"
                  style={{width: '300px'}}
                />
              </div>
            </div>

            <div className="topbar-right">
              <button className="icon-btn" title="Settings">
                <MoreVertical size={20} />
              </button>
              <div className="user-menu-btn">
                <div className="user-avatar">U</div>
                <span className="user-name">User</span>
                <ChevronDown size={16} />
              </div>
            </div>
          </header>

          {/* Messages Area */}
          <div className="chat-messages" ref={scrollRef} onScroll={handleScroll}>
            {messages.length === 0 && !isStreaming && (
              <div className="welcome-state">
                <div className="welcome-icon">
                  <Sparkles size={40} />
                </div>
                <h1 className="welcome-title">Welcome to Nexus Enterprise Chat</h1>
                <p className="welcome-desc">
                  Your AI assistant with semantic memory, tool integration, and multi-model intelligence.
                </p>
                <div className="welcome-suggestions">
                  <button className="suggestion-chip" onClick={() => insertPrompt('Create a Python FastAPI project with authentication')}>
                    <Code2 size={14} style={{marginRight: '6px'}} /> Create a FastAPI project
                  </button>
                  <button className="suggestion-chip" onClick={() => insertPrompt('Explain the difference between REST and GraphQL')}>
                    <Search size={14} style={{marginRight: '6px'}} /> Explain REST vs GraphQL
                  </button>
                  <button className="suggestion-chip" onClick={() => insertPrompt('Debug this memory leak in my Node.js application')}>
                    <Bug size={14} style={{marginRight: '6px'}} /> Debug memory leak
                  </button>
                  <button className="suggestion-chip" onClick={() => insertPrompt('Write comprehensive unit tests for a React component')}>
                    <Check size={14} style={{marginRight: '6px'}} /> Write unit tests
                  </button>
                </div>
              </div>
            )}

            {messages.map((message, index) => (
              <div key={message.id} className={`message ${message.role}`}>
                <div className="message-avatar">
                  {message.role === 'user' ? <User size={18} /> : <Bot size={18} />}
                </div>
                <div className="message-content">
                  <div className="message-header">
                    <span className="message-role">{message.role === 'user' ? 'You' : 'Nexus'}</span>
                    <span className="message-time">{formatTime(message.timestamp)}</span>
                  </div>
                  <div className="message-bubble">
                    <div className="message-text" dangerouslySetInnerHTML={{__html: message.content.replace(/\n/g, '<br>')}} />
                    {message.attachments && message.attachments.length > 0 && (
                      <div className="attachment-preview" style={{marginTop: '12px'}}>
                        {message.attachments.map(att => (
                          <div key={att.id} className="attachment-preview" style={{margin: '4px 0', padding: '8px', flexDirection: 'row'}}>
                            {att.previewUrl && att.type.startsWith('image/') && (
                              <img src={att.previewUrl} alt={att.name} style={{width: '60px', height: '60px', objectFit: 'cover', borderRadius: '8px'}} />
                            )}
                            <div className="attachment-info">
                              <div className="attachment-name">{att.name}</div>
                              <div className="attachment-size">{(att.size / 1024).toFixed(1)} KB</div>
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                  <div className="message-actions">
                    <button className="message-action-btn" onClick={() => copyMessage(message.content)} title="Copy">
                      <Copy size={14} />
                    </button>
                    <button className="message-action-btn" title="Regenerate">
                      <RotateCcw size={14} />
                    </button>
                    <button className="message-action-btn" title="More">
                      <MoreVertical size={14} />
                    </button>
                  </div>
                </div>
              </div>
            ))}

            {isStreaming && (
              <div className="typing-indicator">
                <div className="typing-dots">
                  <div className="typing-dot"></div>
                  <div className="typing-dot"></div>
                  <div className="typing-dot"></div>
                </div>
                <span>Nexus is thinking...</span>
              </div>
            )}

            <div ref={el => { if (el) el.scrollIntoView({behavior: 'auto'}) }} />
          </div>

          {/* Composer */}
          <div className="chat-composer">
            {attachments.length > 0 && (
              <div className="composer-attachments">
                {attachments.map(att => (
                  <div key={att.id} className="attachment-chip">
                    <PaperclipIcon size={14} />
                    <span>{att.file.name}</span>
                    <button className="remove-btn" onClick={() => removeAttachment(att.id)}>
                      <X size={10} />
                    </button>
                  </div>
                ))}
              </div>
            )}

            <div className="composer-main">
              <div className="composer-input-wrapper">
                <textarea
                  ref={textareaRef}
                  value={input}
                  onChange={e => setInput(e.target.value)}
                  onKeyDown={e => {
                    if (e.key === 'Enter' && !e.shiftKey) {
                      e.preventDefault();
                      handleSend();
                    }
                  }}
                  placeholder={isStreaming ? 'Nexus is responding...' : 'Message Nexus... (Cmd+Enter to send)'}
                  className="composer-textarea"
                  disabled={isStreaming}
                  rows={1}
                />
              </div>

              <div className="composer-actions">
                <button
                  className="composer-btn"
                  onClick={() => fileInputRef.current?.click()}
                  title="Attach files"
                  disabled={isStreaming}
                >
                  <PaperclipIcon size={20} />
                </button>
                <input
                  ref={fileInputRef}
                  type="file"
                  multiple
                  accept="image/*,video/*,audio/*,.txt,.md,.py,.js,.jsx,.ts,.tsx,.json,.csv,.html,.css,.xml,.yaml,.yml,.toml,.sql,.sh,text/*"
                  onChange={handleAttachFile}
                  style={{display: 'none'}}
                />
                <button
                  className="composer-btn send-btn"
                  onClick={handleSend}
                  disabled={isStreaming || (!input.trim() && !attachments.length)}
                  title="Send (Cmd+Enter)"
                >
                  <Send size={20} />
                </button>
              </div>
            </div>
          </div>
        </main>
      </div>
    </div>
  );
};

export default ChatAppModern;