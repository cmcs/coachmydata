import { useState, useEffect } from 'react';
import { api } from '../api';
import './CoachingPrompt.css';

/** What the coach is told at the start of a chat, with this athlete's details filled in. Read-only. */
function CoachingPrompt({ isOpen, onClose }) {
  const [prompt, setPrompt] = useState(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!isOpen) return;
    setPrompt(null);
    setFailed(false);
    api.getCoachingPrompt()
      .then((data) => setPrompt(data.prompt))
      .catch((error) => {
        console.error('Failed to load prompt:', error);
        setFailed(true);
      });
  }, [isOpen]);

  if (!isOpen) return null;

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-content" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h2>What the coach is told</h2>
          <button className="close-btn" onClick={onClose} aria-label="Close">✕</button>
        </div>

        <div className="modal-body">
          <p className="modal-description">
            These are the coach's instructions at the start of a chat, with your details filled in as
            they are now. The coach looks up anything else it needs in your data. They can't be edited here.
          </p>
          {failed && <div className="message error">Couldn't load the instructions. Please try again.</div>}
          {!failed && prompt === null && <div className="loading-spinner">Loading...</div>}
          {prompt !== null && <pre className="prompt-text" tabIndex={0}>{prompt}</pre>}
        </div>
      </div>
    </div>
  );
}

export default CoachingPrompt;
