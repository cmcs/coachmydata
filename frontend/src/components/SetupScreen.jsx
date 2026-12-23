import { useState } from 'react';
import { api } from '../api';
import './SetupScreen.css';

function SetupScreen({ onComplete, user }) {
  const [garminEmail, setGarminEmail] = useState(user?.email || '');
  const [garminPassword, setGarminPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setLoading(true);

    try {
      const result = await api.configure(garminEmail, garminPassword);

      if (result.success) {
        onComplete();
      } else {
        setError(result.error || 'Configuration failed');
      }
    } catch (err) {
      setError('Failed to configure. Please try again.');
      console.error(err);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="setup-screen">
      <div className="setup-container">
        <div className="setup-header">
          <h1>🏃 CoachMyData</h1>
          <p className="setup-subtitle">AI-Powered Training Guidance</p>
        </div>

        <div className="setup-card">
          <h2>Welcome{user?.name ? `, ${user.name}` : ''}! 👋</h2>
          <p className="setup-description">
            Let's connect your Garmin account to get started. Your data is stored on your own
            server and your password is encrypted. To coach you, the app sends parts of your data to its
            AI provider, and run locations to Open-Meteo for weather and elevation.
          </p>

          <form onSubmit={handleSubmit} className="setup-form">
            <div className="form-group">
              <label htmlFor="email">Garmin Email</label>
              <input
                id="email"
                type="email"
                value={garminEmail}
                onChange={(e) => setGarminEmail(e.target.value)}
                placeholder="your-email@example.com"
                required
                autoComplete="email"
              />
            </div>

            <div className="form-group">
              <label htmlFor="password">Garmin Password</label>
              <input
                id="password"
                type="password"
                value={garminPassword}
                onChange={(e) => setGarminPassword(e.target.value)}
                placeholder="Your Garmin Connect password"
                required
                autoComplete="current-password"
              />
              <small className="form-help">
                🔒 Encrypted and stored on your own server
              </small>
            </div>

            {error && (
              <div className="error-message">
                ⚠️ {error}
              </div>
            )}

            <button
              type="submit"
              className="btn-primary"
              disabled={loading || !garminEmail || !garminPassword}
            >
              {loading ? 'Connecting...' : 'Connect & Sync Data'}
            </button>
          </form>

          <div className="setup-info">
            <p><strong>What happens next?</strong></p>
            <ul>
              <li>We'll securely connect to your Garmin account</li>
              <li>Download your last 90 days of health & activity data</li>
              <li>This may take 5-10 minutes on first sync</li>
              <li>You can use the app immediately after</li>
            </ul>
          </div>
        </div>

        <div className="setup-footer">
          <p>Self-hosted • Your data is stored on your own server</p>
        </div>
      </div>
    </div>
  );
}

export default SetupScreen;
