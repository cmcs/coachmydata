import { useState, useEffect, useCallback } from 'react';
import { api } from '../api';
import { GOOGLE_GUIDE_URL } from './BasicSignInWarning';

// Settings → Users, for admins: every account with what its data takes on disk,
// the admin flag, deleting an account with all its data, and the invite list
// that decides who Google sign-in lets create an account (admin_users.py).

const BUCKETS = [
  { key: 'garmin_db', label: 'garmin.db', color: '#667eea' },
  { key: 'fit', label: 'FIT files', color: '#10B981' },
  { key: 'browser_profile', label: 'Browser profile', color: '#F59E0B' },
  { key: 'other', label: 'Logs and other', color: '#9CA3AF' },
];

function size(bytes) {
  if (!bytes) return '0 MB';
  if (bytes >= 1e9) return `${(bytes / 1e9).toFixed(1)} GB`;
  if (bytes >= 1e6) return `${Math.round(bytes / 1e6)} MB`;
  return `${Math.max(1, Math.round(bytes / 1e3))} KB`;
}

function when(iso) {
  if (!iso) return '–';
  const d = new Date(iso.endsWith('Z') ? iso : `${iso}Z`);  // the API's times are UTC
  const days = Math.floor((Date.now() - d) / 86400000);
  if (days < 1) return 'today';
  if (days === 1) return 'yesterday';
  if (days < 30) return `${days} days ago`;
  return d.toLocaleDateString(undefined, { month: 'short', year: 'numeric' });
}

function StorageBar({ storage }) {
  const title = BUCKETS.map(b => `${b.label}: ${size(storage[b.key])}`).join('\n');
  return (
    <div className="users-storage" title={title}>
      <span>{size(storage.total)}</span>
      <div className="users-bar">
        {storage.total > 0 && BUCKETS.map(b => (
          <i key={b.key} style={{ width: `${(100 * storage[b.key]) / storage.total}%`, background: b.color }} />
        ))}
      </div>
    </div>
  );
}

function DeleteDialog({ user, onCancel, onDeleted }) {
  const [typed, setTyped] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const matches = typed.trim().toLowerCase() === user.email.toLowerCase();

  const confirm = async () => {
    setBusy(true);
    setError('');
    try {
      await api.send('DELETE', `/api/admin/users/${encodeURIComponent(user.id)}`);
      onDeleted();
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  };

  return (
    <div className="users-confirm">
      <p>
        Delete <b>{user.name || user.email}</b> and all their data: plans, chats, food log, settings and
        their Garmin folder ({size(user.storage.total)}). This can't be undone. Their Garmin Connect
        account isn't touched.
      </p>
      <label>
        <span>Type <b>{user.email}</b> to confirm</span>
        <input type="text" value={typed} onChange={e => setTyped(e.target.value)} autoFocus
               aria-label="Email to confirm" />
      </label>
      {error && <div className="settings-error">{error}</div>}
      <div className="users-confirm-actions">
        <button type="button" className="btn-secondary" onClick={onCancel} disabled={busy}>Cancel</button>
        <button type="button" className="users-btn-danger" onClick={confirm} disabled={!matches || busy}>
          {busy ? 'Deleting…' : 'Delete'}
        </button>
      </div>
    </div>
  );
}

function UsersSection({ me }) {
  const [users, setUsers] = useState(null);
  const [invites, setInvites] = useState([]);
  const [error, setError] = useState('');
  const [deleting, setDeleting] = useState(null);
  const [email, setEmail] = useState('');
  const [inviteError, setInviteError] = useState('');

  const load = useCallback(() => {
    setError('');
    Promise.all([api.send('GET', '/api/admin/users'), api.send('GET', '/api/admin/invites')])
      .then(([u, i]) => { setUsers(u.users); setInvites(i.invites); })
      .catch(() => setError('Could not load users'));
  }, []);

  useEffect(() => { load(); }, [load]);

  const toggleAdmin = async (u) => {
    setError('');
    try {
      await api.send('PUT', `/api/admin/users/${encodeURIComponent(u.id)}/admin`, { is_admin: !u.is_admin });
      load();
    } catch (e) {
      setError(e.message);
    }
  };

  const invite = async () => {
    setInviteError('');
    try {
      await api.send('POST', '/api/admin/invites', { email });
      setEmail('');
      load();
    } catch (e) {
      setInviteError(e.message);
    }
  };

  const revoke = async (address) => {
    setInviteError('');
    try {
      await api.send('DELETE', `/api/admin/invites/${encodeURIComponent(address)}`);
      load();
    } catch (e) {
      setInviteError(e.message);
    }
  };

  return (
    <section className="settings-section">
      <h3>Users</h3>
      <p className="settings-section-desc">Everyone with an account, and what their data takes on disk.</p>

      {error && <div className="settings-error">{error}</div>}
      {!users && !error && <div className="settings-loading">Loading…</div>}

      {users && (
        <>
          <div className="users-list">
            {users.map(u => {
              const self = u.id === me?.id;
              return (
                <div key={u.id} className="users-row">
                  <div className="users-row-main">
                    <div className="users-who">
                      <span className="users-name">
                        {u.name || u.email}
                        {u.is_admin && <span className="users-pill">Admin</span>}
                        {self && <span className="users-you">you</span>}
                      </span>
                      <span className="users-email">{u.email}</span>
                    </div>
                    <StorageBar storage={u.storage} />
                  </div>
                  <div className="users-row-sub">
                    <span>Joined {when(u.created_at)}</span>
                    <span>Signed in {when(u.last_login)}</span>
                    <span>Synced {when(u.last_sync)}</span>
                    <span className="users-actions">
                      {!(self && u.is_admin) && (
                        <button type="button" className="users-btn" onClick={() => toggleAdmin(u)}>
                          {u.is_admin ? 'Remove admin' : 'Make admin'}
                        </button>
                      )}
                      {!self && (
                        <button type="button" className="users-btn users-btn-delete" onClick={() => setDeleting(u)}>
                          Delete
                        </button>
                      )}
                    </span>
                  </div>
                  {deleting?.id === u.id && (
                    <DeleteDialog user={u} onCancel={() => setDeleting(null)}
                                  onDeleted={() => { setDeleting(null); load(); }} />
                  )}
                </div>
              );
            })}
          </div>
          <div className="users-legend">
            {BUCKETS.map(b => <span key={b.key} style={{ '--c': b.color }}>{b.label}</span>)}
          </div>

          <h4 className="users-subhead">Invites</h4>
          {me?.sign_in === 'password' ? (
            <p className="settings-section-desc">
              This server signs in with one password, for one athlete. To invite other people,{' '}
              <a href={GOOGLE_GUIDE_URL} target="_blank" rel="noopener noreferrer">set up Google sign-in</a>.
            </p>
          ) : (
          <>
          <p className="settings-section-desc">
            Only invited emails, and people who already have an account, can sign in. While your Google
            app is in Testing, add them as test users in Google Cloud too.
          </p>
          <div className="equipment-add">
            <input type="email" value={email} onChange={e => setEmail(e.target.value)}
                   onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); invite(); } }}
                   placeholder="email@example.com" aria-label="Email to invite" />
            <button type="button" className="btn-secondary" onClick={invite} disabled={!email.trim()}>Invite</button>
          </div>
          {inviteError && <div className="settings-error">{inviteError}</div>}
          {invites.length === 0 && <div className="usage-empty">No open invites.</div>}
          {invites.map(i => (
            <div key={i.email} className="users-invite">
              <span>{i.email}</span>
              <span className="users-invite-when">{when(i.created_at)}</span>
              <button type="button" className="users-btn" onClick={() => revoke(i.email)}>Revoke</button>
            </div>
          ))}
          </>
          )}
        </>
      )}
    </section>
  );
}

export default UsersSection;
