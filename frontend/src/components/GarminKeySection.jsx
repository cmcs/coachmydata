import { useState } from 'react';
import { api } from '../api';

const KEY_URL = 'https://connect.garmin.com/app/settings/personalApiToken';

// Settings → Garmin Connection: the athlete's own Garmin API key (backend
// garmin_key.py), used first in each sync. The server never sends it back.
function GarminKeySection({ hasKey, refused, onChanged }) {
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const close = () => {
    setEditing(false);
    setValue('');
    setError('');
  };

  const run = async (action) => {
    setBusy(true);
    setError('');
    try {
      const result = await action();
      close();
      onChanged(result.has_key);
    } catch (e) {
      setError(e.message);
    }
    setBusy(false);
  };

  const remove = () => {
    if (window.confirm('Remove your Garmin key from this server?')) run(() => api.removeGarminKey());
  };

  const state = !hasKey ? 'not set' : refused ? 'no longer accepted' : 'saved';

  return (
    <div className="ai-key-row garmin-key">
      <div className="settings-sync-status">
        <span className={`sync-dot ${hasKey && !refused ? 'connected' : 'disconnected'}`} />
        <span>Garmin key: {state}</span>
        {!editing && (
          <span className="ai-key-actions">
            <button type="button" className="btn-secondary" onClick={() => setEditing(true)} disabled={busy}
                    aria-label={`${hasKey ? 'Replace' : 'Add'} Garmin key`}>
              {hasKey ? 'Replace' : 'Add'}
            </button>
            {hasKey && (
              <button type="button" className="btn-secondary" onClick={remove} disabled={busy}
                      aria-label="Remove Garmin key">
                Remove
              </button>
            )}
          </span>
        )}
      </div>
      {hasKey && refused && (
        <div className="settings-error" role="alert">
          Garmin didn't accept your key at the last sync. It may have expired or been deleted: create a new one and
          replace it here. Until then, syncs use your password.
        </div>
      )}
      <p className="settings-section-desc">
        Optional. Gets your runs, sleep and HRV in seconds; your password is still used for the rest.
      </p>
      {editing && (
        <form className="settings-form" onSubmit={e => { e.preventDefault(); run(() => api.saveGarminKey(value)); }}>
          <div className="form-group">
            <label htmlFor="garmin-key">Garmin key</label>
            {/* new-password: browsers would otherwise fill in the sign-in password */}
            <input id="garmin-key" type="password" value={value} onChange={e => setValue(e.target.value)}
                   disabled={busy} autoComplete="new-password" spellCheck={false} />
            <small className="form-help">
              Create one in <a href={KEY_URL} target="_blank" rel="noopener noreferrer">Garmin Connect</a>. It lasts up
              to a year, and is stored encrypted.
            </small>
            <small className="form-help">
              Garmin's terms: a key is for your own use, in tools you run yourself, and mustn't be shared with anyone
              else. If someone else runs this server, adding it here shares it with them.
            </small>
          </div>
          <div className="settings-actions ai-key-actions">
            <button type="button" className="btn-secondary" disabled={busy} onClick={close}>Cancel</button>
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

export default GarminKeySection;
