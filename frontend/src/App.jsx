import { useState, useEffect } from 'react';
import Dashboard from './components/Dashboard';
import LoginPage from './components/LoginPage';
import SetupScreen from './components/SetupScreen';
import BasicSignInWarning from './components/BasicSignInWarning';
import { api } from './api';
import './App.css';

function App() {
  const [user, setUser] = useState(null);
  const [needsSetup, setNeedsSetup] = useState(false);
  const [loading, setLoading] = useState(true);

  const checkAuth = async () => {
    try {
      const data = await api.authMe();
      if (data.authenticated) {
        setUser(data.user);
        const setup = await api.getSetupStatus();
        setNeedsSetup(setup.needs_setup);
      }
    } catch (e) {}
    setLoading(false);
  };

  useEffect(() => { checkAuth(); }, []);

  const handleLogout = async () => {
    await api.authLogout();
    setUser(null);
    setNeedsSetup(false);
  };

  const handleSetupComplete = () => setNeedsSetup(false);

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
      {needsSetup
        ? <SetupScreen user={user} onComplete={handleSetupComplete} onLogout={handleLogout} />
        : <Dashboard user={user} onLogout={handleLogout} />}
    </>
  );
}

export default App;
