import { useState, useEffect, useCallback } from 'react';
import Dashboard from './components/Dashboard';
import LoginPage from './components/LoginPage';
import AIKeyStep from './components/AIKeyStep';
import SetupScreen from './components/SetupScreen';
import SyncingScreen from './components/SyncingScreen';
import BasicSignInWarning from './components/BasicSignInWarning';
import { api } from './api';
import './App.css';

function App() {
  const [user, setUser] = useState(null);
  // An admin's step before Garmin, on a server with no AI key; skippable
  const [needsAIKey, setNeedsAIKey] = useState(false);
  const [needsSetup, setNeedsSetup] = useState(false);
  // The first Garmin sync's progress, until it's done or the athlete goes on in
  const [firstSync, setFirstSync] = useState(false);
  const [loading, setLoading] = useState(true);

  const checkAuth = async () => {
    try {
      const data = await api.authMe();
      if (data.authenticated) {
        setUser(data.user);
        const setup = await api.getSetupStatus();
        setNeedsAIKey(setup.needs_ai_key);
        setNeedsSetup(setup.needs_setup);
        setFirstSync(setup.first_sync);
      }
    } catch (e) {}
    setLoading(false);
  };

  useEffect(() => { checkAuth(); }, []);

  const handleLogout = async () => {
    await api.authLogout();
    setUser(null);
    setNeedsAIKey(false);
    setNeedsSetup(false);
    setFirstSync(false);
  };

  const handleSetupComplete = () => {
    setNeedsSetup(false);
    setFirstSync(true);
  };
  const handleFirstSyncDone = useCallback(() => setFirstSync(false), []);

  if (loading) {
    return (
      <div className="loading-screen">
        <div className="loading-spinner"></div>
        <p>Loading CoachMyData...</p>
      </div>
    );
  }

  if (!user) return <LoginPage onLoggedIn={checkAuth} />;

  return (
    <>
      {user.sign_in === 'password' && <BasicSignInWarning plainHttp={user.plain_http} />}
      {needsAIKey
        ? <AIKeyStep plainHttp={user.plain_http} onDone={() => setNeedsAIKey(false)} />
        : needsSetup
        ? <SetupScreen user={user} onComplete={handleSetupComplete} onLogout={handleLogout} />
        : firstSync
          ? <SyncingScreen onComplete={handleFirstSyncDone} />
          : <Dashboard user={user} onLogout={handleLogout} />}
    </>
  );
}

export default App;
