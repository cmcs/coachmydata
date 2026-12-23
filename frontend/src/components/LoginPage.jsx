import { useState, useEffect } from 'react';
import { api } from '../api';
import { GOOGLE_GUIDE_URL } from './BasicSignInWarning';
import './LoginPage.css';

// Sign-in for a server without Google set up: the first visit chooses the
// password (and the account's email), later ones ask for it.
function PasswordForm({ status, plainHttp, onLoggedIn }) {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState(status.error || '');
  const [busy, setBusy] = useState(false);
  const choosing = !status.is_set;

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      await (choosing ? api.setPassword(password, email) : api.passwordSignIn(password));
      await onLoggedIn?.();
      // Signed in, this form is gone. Still here: the browser refused the cookie
      setError("The browser didn't keep the login. Over plain http:// the server needs CADDYFILE=Caddyfile.http.");
    } catch (err) {
      setError(err.message);
    }
    setBusy(false);
  };

  return (
    <>
      {error && <p className="login-error" role="alert">{error}</p>}
      {!status.error && (
        <form className="login-form" onSubmit={submit}>
          {choosing && status.needs_email && (
            <label className="login-field">
              Email
              <input className="login-email" type="email" value={email} required autoComplete="username"
                     onChange={e => setEmail(e.target.value)} />
              <small>Use the Google address you'd sign in with later, so your data carries over.</small>
            </label>
          )}
          <label className="login-field">
            {choosing ? 'Choose a password' : 'Password'}
            <input className="login-email" type="password" value={password} required
                   autoComplete={choosing ? 'new-password' : 'current-password'}
                   onChange={e => setPassword(e.target.value)} />
          </label>
          <button type="submit" className="login-btn" disabled={busy}>
            {choosing ? 'Set password' : 'Sign in'}
          </button>
        </form>
      )}
      <p className="login-warning">
        ⚠️ Basic protection only. Don't open this server to the internet until you've set up Google
        sign-in.{plainHttp && ' Without HTTPS, passwords cross the network unencrypted.'}{' '}
        <a href={GOOGLE_GUIDE_URL} target="_blank" rel="noopener noreferrer">How to</a>
      </p>
    </>
  );
}

function LoginPage({ onLoggedIn }) {
  const [cfg, setCfg] = useState(null);
  // Set by the Google callback when the email has no account and no invite
  const [notInvited] = useState(() => new URLSearchParams(window.location.search).get('login_error') === 'not_invited');

  useEffect(() => {
    api.authConfig().then(setCfg);
  }, []);

  const handleDevLogin = async () => {
    await api.devLogin();
    onLoggedIn?.();
  };

  return (
    <div className="login-page">
      <div className="login-card">
        <div className="login-logo">🏃</div>
        <h1>CoachMyData</h1>
        <p className="login-subtitle">Your AI running coach</p>
        {notInvited && (
          <p className="login-error" role="alert">
            This Google account hasn't been invited. Ask the person who runs this server to invite you.
          </p>
        )}
        {cfg?.unreachable && (
          <p className="login-error" role="alert">
            Can't reach the CoachMyData server. Check that it's running, then reload this page.
          </p>
        )}
        {cfg?.google && (
          <a href={api.googleLoginUrl()} className="login-btn google-btn">
            Sign in with Google
          </a>
        )}
        {cfg?.password && (
          <PasswordForm status={cfg.password} plainHttp={cfg.plain_http} onLoggedIn={onLoggedIn} />
        )}
        {cfg?.dev_login && (
          <button
            className="login-btn dev-btn"
            data-testid="dev-login"
            onClick={handleDevLogin}
          >
            Sign in as dev ({cfg.dev_login_email})
          </button>
        )}
      </div>
    </div>
  );
}

export default LoginPage;
