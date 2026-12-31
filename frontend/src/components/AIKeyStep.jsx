import { useState, useEffect } from 'react';
import { api } from '../api';
import AIKeyField from './AIKeyField';
import './SetupScreen.css';

// First setup step, for an admin on a server with no AI key: before connecting
// Garmin. Can be skipped; Settings → AI keys has the same fields.
function AIKeyStep({ onDone, plainHttp }) {
  const [fields, setFields] = useState(null);  // the keys to ask for, the needed one first
  const [values, setValues] = useState({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    api.getAIKeys()
      .then(({ keys, needed }) => setFields(
        [needed, ...Object.keys(keys).filter(name => name === 'gemini' && name !== needed && !keys[name])]))
      .catch(e => setError(e.message));
  }, []);

  const submit = async (e) => {
    e.preventDefault();
    setSaving(true);
    setError('');
    try {
      for (const name of fields) {
        if (values[name]?.trim()) await api.saveAIKey(name, values[name]);
      }
      onDone();
    } catch (err) {
      setError(err.message);
      setSaving(false);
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
          <h2>Connect the coach</h2>
          <p className="setup-description">
            The coach runs on an AI provider, through your own account with them. Keys are stored encrypted on
            this server.{plainHttp && ' This page isn\'t using HTTPS, so others on your network could read a key as you send it.'}
          </p>
          {error && <div className="error-message" role="alert">⚠️ {error}</div>}
          <form onSubmit={submit} className="setup-form">
            {fields?.map((name, i) => (
              <AIKeyField key={name} name={name} optional={i > 0} value={values[name] || ''} disabled={saving}
                          onChange={v => setValues(old => ({ ...old, [name]: v }))} />
            ))}
            <button type="submit" className="btn-primary" disabled={saving || !fields || !values[fields[0]]?.trim()}>
              {saving ? 'Checking…' : 'Save and continue'}
            </button>
            <button type="button" className="setup-skip" onClick={onDone} disabled={saving}>
              Skip for now
            </button>
            <small className="form-help setup-skip-help">
              Garmin still syncs without a key. You can add one later in Settings → AI keys.
            </small>
          </form>
        </div>
      </div>
    </div>
  );
}

export default AIKeyStep;
