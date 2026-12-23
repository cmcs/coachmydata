import { useState, useEffect } from 'react';
import { api } from '../api';
import './LoginPage.css';

function LoginPage({ onLoggedIn }) {
  const [cfg, setCfg] = useState({ dev_login: false });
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
        <a href={api.googleLoginUrl()} className="login-btn google-btn">
          Sign in with Google
        </a>
        {cfg.dev_login && (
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
