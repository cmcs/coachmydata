import { useState } from 'react';
import { api } from '../api';
import './GarminCode.css';

// Garmin's two-step code for the running sync. state: needed | checking | rejected,
// from /api/sync/status
function GarminCode({ state }) {
  const [code, setCode] = useState('');
  const [sending, setSending] = useState(false);
  const [error, setError] = useState(null);

  const send = async (e) => {
    e.preventDefault();
    setSending(true);
    setError(null);
    try {
      await api.sendGarminCode(code);
      setCode('');
    } catch (err) {
      setError(err.message);
    } finally {
      setSending(false);
    }
  };

  const checking = state === 'checking';
  return (
    <form className="garmin-code" onSubmit={send}>
      <h2>🔐 Garmin sent you a code</h2>
      <p>Check your email or texts, then enter it here and the sync carries on.</p>
      <div className="garmin-code-row">
        <input
          type="text"
          inputMode="numeric"
          autoComplete="one-time-code"
          aria-label="Code from Garmin"
          value={code}
          onChange={(e) => setCode(e.target.value)}
          disabled={checking}
          autoFocus
        />
        <button type="submit" className="btn-primary" disabled={checking || sending || !code.trim()}>
          {checking ? 'Checking…' : 'Continue'}
        </button>
      </div>
      {(error || state === 'rejected') && (
        <p className="garmin-code-error" role="alert">
          {error || "That code didn't work. Check it and try again."}
        </p>
      )}
    </form>
  );
}

export default GarminCode;
