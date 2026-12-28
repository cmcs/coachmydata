import { useState, useRef, useEffect } from 'react';
import { marked } from 'marked';
import DOMPurify from 'dompurify';
import { api } from '../api';
import './ChatDrawer.css';

// marked lets HTML in a reply through as it is: DOMPurify cleans it before it's shown
marked.setOptions({
  breaks: true,
  gfm: true
});

// What the athlete picks between; the backend maps each to a model.
const CHAT_MODES = [
  { id: 'free', label: 'Free', hint: "Gemini Flash-Lite: free, quick answers; Standard steps in if it's busy" },
  { id: 'standard', label: 'Standard', hint: 'Sonnet: everyday questions at about half the cost' },
  { id: 'premium', label: 'Premium', hint: 'Opus: deeper reasoning for plan changes and tricky calls' },
  { id: 'ultra', label: 'Ultra', hint: 'Ultra (Fable) needs a subscription', locked: true },
];
const isSelectable = id => CHAT_MODES.some(m => m.id === id && !m.locked);
// Saved replies from before the rename carry the old mode ids
const LEGACY_MODES = { thoughtful: 'premium', efficient: 'standard' };
const MODE_KEY = 'coachChatMode';
const WIDE_KEY = 'coachChatWide';

function loadMode() {
  try {
    const saved = localStorage.getItem(MODE_KEY);
    if (isSelectable(saved)) return saved;
  } catch { /* storage unavailable — fall through to default */ }
  return 'standard';
}

function loadWide() {
  try { return localStorage.getItem(WIDE_KEY) === '1'; } catch { return false; }
}

// claude-opus-5-5 -> "Opus 5.5", gemini-3.5-flash-lite -> "Gemini 3.5 Flash Lite"
function formatModel(id) {
  if ((id || '').startsWith('gemini-')) {
    return id.split('-').map(w => w[0].toUpperCase() + w.slice(1)).join(' ');
  }
  const [family, ...version] = (id || '').replace(/^claude-/, '').split('-');
  if (!family) return '';
  return `${family[0].toUpperCase()}${family.slice(1)} ${version.join('.')}`.trim();
}

function formatCost(usd) {
  if (usd === 0) return 'free';
  return `$${usd < 0.01 ? usd.toFixed(3) : usd.toFixed(2)}`;
}

function ChatDrawer({ isOpen, onClose, initialMessage, onConsumeInitialMessage, onPlanChanged, onNutritionChanged, primarySport }) {
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [mode, setMode] = useState(loadMode);
  const [wide, setWide] = useState(loadWide);
  const [conversationId, setConversationId] = useState(null);
  const chatLoadedRef = useRef(false);
  const messagesEndRef = useRef(null);
  const inputRef = useRef(null);

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  };

  useEffect(() => {
    scrollToBottom();
  }, [messages]);

  useEffect(() => {
    if (isOpen) {
      setTimeout(() => inputRef.current?.focus(), 300);
    }
  }, [isOpen]);

  // First open: pick up today's chat where it was left (on this or another device)
  useEffect(() => {
    if (!isOpen || chatLoadedRef.current) return;
    chatLoadedRef.current = true;
    api.getCurrentChat()
      .then(chat => {
        if (!chat.conversation_id) return;
        // Don't clobber a message sent while this was loading
        setMessages(prev => (prev.length ? prev : chat.messages));
        setConversationId(id => id ?? chat.conversation_id);
      })
      .catch(err => console.error('Failed to load chat:', err));
  }, [isOpen]);

  const handleNewChat = () => {
    setMessages([]);
    setConversationId(null);
    setInput('');
    inputRef.current?.focus();
  };

  // Handoff from elsewhere in the app (e.g. "Discuss with Coach Assistant"
  // on a goal's feasibility check) — pre-fill, don't auto-send, same as a
  // quick action, so the user can review/edit before sending.
  useEffect(() => {
    if (isOpen && initialMessage) {
      setInput(initialMessage);
      onConsumeInitialMessage?.();
    }
  }, [isOpen, initialMessage]);

  useEffect(() => {
    const handler = (e) => { if (e.key === 'Escape') onClose(); };
    if (isOpen) document.addEventListener('keydown', handler);
    return () => document.removeEventListener('keydown', handler);
  }, [isOpen, onClose]);

  const quickActions = primarySport === 'rowing' ? [
    "How was my rowing this week?",
    "How was my last erg session?",
    "Compare my water sessions this month",
    "How's my training load?",
    "Am I recovered enough for a hard piece?"
  ] : [
    "What were my runs this week?",
    "Show my personal records",
    "How's my training load?",
    "Analyze my last long run",
    "I need to adjust this week's plan"
  ];

  const handleModeChange = (id) => {
    if (!isSelectable(id)) return;
    setMode(id);
    try { localStorage.setItem(MODE_KEY, id); } catch { /* not persisted, still applies */ }
  };

  const toggleWide = () => {
    setWide(w => {
      try { localStorage.setItem(WIDE_KEY, w ? '0' : '1'); } catch { /* not persisted, still applies */ }
      return !w;
    });
  };

  const sessionCost = messages.reduce((sum, m) => sum + (m.cost ?? 0), 0);
  const hasCost = messages.some(m => m.cost != null);

  const handleQuickAction = (action) => {
    setInput(action);
    inputRef.current?.focus();
  };

  const handleSend = async () => {
    if (!input.trim() || loading) return;

    const userMessage = input.trim();
    setInput('');

    // Add user message to chat
    const newMessages = [...messages, { role: 'user', content: userMessage }];
    setMessages(newMessages);
    setLoading(true);

    try {
      // The server holds the history; it only needs to know which chat this is
      const response = await api.sendChatMessage(userMessage, conversationId, mode);

      const reply = {
        role: 'assistant',
        content: response.response,
        mode,
        model: response.usage?.model,
        cost: response.usage?.cost_usd,
      };
      // A different id back means the server started a fresh chat (e.g. the
      // old one had been idle for 12 hours), so the earlier messages aren't part of it.
      const freshChat = conversationId && response.conversation_id !== conversationId;
      setConversationId(response.conversation_id);
      setMessages(prev => (freshChat
        ? [{ role: 'user', content: userMessage }, reply]
        : [...prev, reply]));
      // The coach skipped, moved or rebuilt something — refresh the plan behind the drawer.
      if (response.plan_changed) onPlanChanged?.();
      if (response.nutrition_changed) onNutritionChanged?.();
    } catch (error) {
      console.error('Chat error:', error);
      setMessages(prev => [...prev, {
        role: 'assistant',
        content: error.setup ? error.message : 'Sorry, I encountered an error. Please try again.'
      }]);
    } finally {
      setLoading(false);
    }
  };

  const handleKeyPress = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  return (
    <>
      {isOpen && <div className="chat-backdrop" onClick={onClose} />}
      <div className={`chat-drawer ${isOpen ? 'open' : ''} ${wide ? 'wide' : ''}`}>
        <div className="chat-header">
          <div className="chat-title">
            <h2>
              🏃 <span className="title-full">AI Coaching Assistant</span>
              <span className="title-short">Coach</span>
            </h2>
            {hasCost && (
              <div className="session-cost" title="Estimated cost of this chat session">
                Session {formatCost(sessionCost)}
              </div>
            )}
          </div>
          <div className="chat-header-actions">
            <div className="mode-toggle" role="radiogroup" aria-label="Coach mode">
              {CHAT_MODES.map(m => (
                <button
                  key={m.id}
                  role="radio"
                  aria-checked={mode === m.id}
                  aria-disabled={m.locked || undefined}
                  className={`mode-btn ${mode === m.id ? 'active' : ''} ${m.locked ? 'locked' : ''}`}
                  onClick={() => handleModeChange(m.id)}
                  disabled={loading}
                  title={m.hint}
                >
                  {m.label}
                  {m.locked && (
                    <svg className="mode-lock" width="11" height="11" viewBox="0 0 16 16" fill="none" aria-label="needs a subscription">
                      <rect x="3" y="7" width="10" height="7" rx="1.5" fill="currentColor"/>
                      <path d="M5.5 7V5a2.5 2.5 0 0 1 5 0v2" stroke="currentColor" strokeWidth="1.8"/>
                    </svg>
                  )}
                </button>
              ))}
            </div>
            <button
              className="widen-btn"
              onClick={toggleWide}
              title={wide ? 'Narrower' : 'Wider'}
              aria-label={wide ? 'Make chat narrower' : 'Make chat wider'}
              aria-pressed={wide}
            >
              <svg width="18" height="18" viewBox="0 0 20 20" fill="none" aria-hidden="true">
                {wide ? (
                  <path d="M2 10h6M8 10l-2.5-2.5M8 10l-2.5 2.5M18 10h-6M12 10l2.5-2.5M12 10l2.5 2.5" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"/>
                ) : (
                  <path d="M3 10h14M3 10l3-3M3 10l3 3M17 10l-3-3M17 10l-3 3" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"/>
                )}
              </svg>
            </button>
            {messages.length > 0 && (
              <button
                className="new-chat-btn"
                onClick={handleNewChat}
                disabled={loading}
                title="New chat"
                aria-label="New chat"
              >
                <svg width="18" height="18" viewBox="0 0 20 20" fill="none" aria-hidden="true">
                  <path d="M10 4v12M4 10h12" stroke="currentColor" strokeWidth="2" strokeLinecap="round"/>
                </svg>
              </button>
            )}
            <button className="close-btn" onClick={onClose}>✕</button>
          </div>
        </div>

        <div className="chat-messages">
          {messages.length === 0 && (
            <div className="chat-welcome">
              <div className="welcome-icon">🏃‍♂️💨</div>
              <h3>Your AI Running Coach</h3>
              <p>I have access to all your Garmin training data. Ask me anything about your runs, health metrics, or get personalized coaching advice.</p>

              <div className="quick-actions">
                <div className="quick-actions-label">Try asking:</div>
                {quickActions.map((action, idx) => (
                  <button
                    key={idx}
                    className="quick-action-btn"
                    onClick={() => handleQuickAction(action)}
                  >
                    {action}
                  </button>
                ))}
              </div>
            </div>
          )}

          {messages.map((msg, idx) => (
            <div key={idx} className={`message ${msg.role} message-animate`}>
              <div className="message-avatar">
                {msg.role === 'user' ? '👤' : '🏃'}
              </div>
              <div className="message-bubble">
                {msg.role === 'assistant' ? (
                  <div
                    className="message-content"
                    dangerouslySetInnerHTML={{ __html: DOMPurify.sanitize(marked.parse(msg.content)) }}
                  />
                ) : (
                  <div className="message-content">
                    {msg.content}
                  </div>
                )}
                {msg.cost != null && (
                  <span
                    className="message-cost"
                    title={`${CHAT_MODES.find(m => m.id === (LEGACY_MODES[msg.mode] || msg.mode))?.label} mode · estimated cost`}
                  >
                    {msg.model && `${formatModel(msg.model)} `}{formatCost(msg.cost)}
                  </span>
                )}
              </div>
            </div>
          ))}

          {loading && (
            <div className="message assistant message-animate">
              <div className="message-avatar">🏃</div>
              <div className="message-bubble">
                <div className="message-content typing-content">
                  <div className="typing-indicator">
                    <span></span>
                    <span></span>
                    <span></span>
                  </div>
                  <span className="typing-text">Analyzing your data...</span>
                </div>
              </div>
            </div>
          )}

          <div ref={messagesEndRef} />
        </div>

        <div className="chat-input-container">
          <div className="input-wrapper">
            <textarea
              ref={inputRef}
              className="chat-input"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyPress={handleKeyPress}
              placeholder="Ask me about your training..."
              rows={1}
              disabled={loading}
            />
            <button
              className="send-btn"
              onClick={handleSend}
              disabled={!input.trim() || loading}
              title="Send message"
            >
              <svg width="20" height="20" viewBox="0 0 20 20" fill="none">
                <path d="M2 10L18 2L10 18L8 11L2 10Z" fill="currentColor" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"/>
              </svg>
            </button>
          </div>
        </div>
      </div>
    </>
  );
}

export default ChatDrawer;
