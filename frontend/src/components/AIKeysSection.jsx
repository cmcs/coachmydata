import { useState, useEffect } from 'react';
import { api } from '../api';
import AIKeyField, { AI_KEYS } from './AIKeyField';

// Settings → AI keys, for admins: which keys the server has, and entering,
// replacing or removing them. One set in the server's .env can't be changed here.
function KeyRow({ name, source, onChanged }) {
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const run = async (action) => {
    setBusy(true);
    setError('');
    try {
      onChanged(await action());
      setEditing(false);
      setValue('');
    } catch (e) {
      setError(e.message);
    }
    setBusy(false);
  };

  const { label } = AI_KEYS[name];
  const remove = () => {
    if (window.confirm(`Remove the ${label} from this server?`)) run(() => api.removeAIKey(name));
  };

  return (
    <div className="ai-key-row">
      <div className="settings-sync-status">
        <span className={`sync-dot ${source ? 'connected' : 'disconnected'}`} />
        <span>{label}: {source === 'env' ? "set in the server's .env" : source ? 'saved' : 'not set'}</span>
        {source !== 'env' && !editing && (
          <span className="ai-key-actions">
            <button type="button" className="btn-secondary" onClick={() => setEditing(true)} disabled={busy}
                    aria-label={`${source ? 'Replace' : 'Add'} ${label}`}>
              {source ? 'Replace' : 'Add'}
            </button>
            {source && (
              <button type="button" className="btn-secondary" onClick={remove} disabled={busy}
                      aria-label={`Remove ${label}`}>
                Remove
              </button>
            )}
          </span>
        )}
      </div>
      {editing && (
        <form className="settings-form" onSubmit={e => { e.preventDefault(); run(() => api.saveAIKey(name, value)); }}>
          <AIKeyField name={name} value={value} onChange={setValue} disabled={busy} />
          <div className="settings-actions ai-key-actions">
            <button type="button" className="btn-secondary" disabled={busy}
                    onClick={() => { setEditing(false); setValue(''); setError(''); }}>
              Cancel
            </button>
            <button type="submit" className="btn-primary" disabled={busy || !value.trim()}>
              {busy ? 'Checking…' : 'Save'}
            </button>
          </div>
        </form>
      )}
      {error && <div className="settings-error" role="alert">{error}</div>}
    </div>
  );
}

function AIKeysSection() {
  const [status, setStatus] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    api.getAIKeys().then(setStatus).catch(e => setError(e.message));
  }, []);

  return (
    <section className="settings-section">
      <h3>AI keys</h3>
      <p className="settings-section-desc">
        For everyone on this server. Stored encrypted, and never shown again.
      </p>
      {error && <div className="settings-error" role="alert">{error}</div>}
      {status && Object.keys(AI_KEYS).map(name => (
        <KeyRow key={name} name={name} source={status.keys[name]} onChanged={setStatus} />
      ))}
    </section>
  );
}

export default AIKeysSection;
