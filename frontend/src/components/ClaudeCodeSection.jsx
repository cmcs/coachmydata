import { useState, useEffect } from 'react';
import { api } from '../api';

const GUIDE_URL = 'https://github.com/cmcs/coachmydata/blob/main/docs/claude-code.md';

const day = iso => new Date(iso).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });

// Settings → Claude Code: the token that lets the athlete's own Claude Code use the
// coach (backend mcp_server.py). The server shows a token once, when it's made.
function ClaudeCodeSection() {
  const [status, setStatus] = useState(null);
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    api.getClaudeCode().then(setStatus).catch(e => setError(e.message));
  }, []);

  const run = async (action) => {
    setBusy(true);
    setError('');
    setCopied(false);
    try {
      setStatus(await action());
    } catch (e) {
      setError(e.message);
    }
    setBusy(false);
  };

  const create = () => {
    if (!status.has_token || window.confirm('Make a new token? The one you have now will stop working.')) {
      run(() => api.createClaudeCodeToken());
    }
  };

  const remove = () => {
    if (window.confirm('Remove your token? Claude Code will lose access.')) run(() => api.removeClaudeCodeToken());
  };

  const command = status?.token && 'claude mcp add --scope user --transport http coachmydata '
    + `${window.location.origin}/mcp --header "Authorization: Bearer ${status.token}"`;

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(command);
      setCopied(true);
    } catch {
      setError("Couldn't copy: select the command and copy it instead.");
    }
  };

  return (
    <section className="settings-section">
      <h3>Claude Code</h3>
      <p className="settings-section-desc">
        Talk to your coach from Claude Code, on your own Claude subscription. It can see and change everything the
        chat here can. <a href={GUIDE_URL} target="_blank" rel="noopener noreferrer">How it works</a>
      </p>
      {status && (
        <div className="ai-key-row">
          <div className="settings-sync-status">
            <span className={`sync-dot ${status.has_token ? 'connected' : 'disconnected'}`} />
            <span>
              {!status.has_token ? 'No token'
                : `Token made ${day(status.created_at)}, ${status.last_used_at
                  ? `last used ${day(status.last_used_at)}` : 'not used yet'}`}
            </span>
            <span className="ai-key-actions">
              <button type="button" className="btn-secondary" onClick={create} disabled={busy}>
                {status.has_token ? 'Replace token' : 'Create token'}
              </button>
              {status.has_token && (
                <button type="button" className="btn-secondary" onClick={remove} disabled={busy}
                        aria-label="Remove token">
                  Remove
                </button>
              )}
            </span>
          </div>
          {command && (
            <>
              <p className="settings-section-desc">
                Run this in a terminal, then type <code>/mcp__coachmydata__coach</code> in Claude Code. The token is
                only shown now. Anyone who has it can see and change your data, so keep it to yourself. If you've added
                CoachMyData before, run <code>claude mcp remove --scope user coachmydata</code> first.
              </p>
              <pre className="claude-code-command" tabIndex={0}>{command}</pre>
              {navigator.clipboard && (
                <button type="button" className="btn-secondary" onClick={copy}>
                  {copied ? '✓ Copied' : 'Copy command'}
                </button>
              )}
            </>
          )}
        </div>
      )}
      {error && <div className="settings-error" role="alert">{error}</div>}
    </section>
  );
}

export default ClaudeCodeSection;
