import { useState, useRef, useEffect } from 'react';
import { api } from '../api';
import './Navigation.css';

// Desktop shows every action in the header. Narrower screens (iPad, phone)
// fold them into the account menu so the header never runs off the right
// edge, and phones move the tabs to a bottom bar with the coach alongside.
// The Garmin Connect picture with the Garmin badge level in its top-right
// corner. Falls back to `fallback` when there's no picture or it won't load.
function Avatar({ user, fallback, small }) {
  const [broken, setBroken] = useState(false);
  const url = !broken && user?.avatar_url;
  const level = user?.badge_level;
  return (
    <span className={`avatar${small ? ' avatar-small' : ''}`}>
      {url
        ? <img className="avatar-img" src={url} alt="" referrerPolicy="no-referrer" onError={() => setBroken(true)} />
        : <span className="avatar-fallback">{fallback}</span>}
      {level != null && (
        <span className="avatar-level" title={`Garmin Connect level ${level}`}>
          <svg viewBox="0 0 22 24" aria-hidden="true">
            <polygon points="11,1.5 20.5,7 20.5,17 11,22.5 1.5,17 1.5,7" />
          </svg>
          <span>{level}</span>
        </span>
      )}
    </span>
  );
}

function Navigation({ activeTab, onTabChange, user, onGoalsClick, onSync, onSettingsClick, onLogout, onChatClick, syncing }) {
  const [syncMenuOpen, setSyncMenuOpen] = useState(false);
  const [accountMenuOpen, setAccountMenuOpen] = useState(false);
  const [reportState, setReportState] = useState('idle'); // idle | loading | copied | error
  const menuRef = useRef(null);
  const accountRef = useRef(null);

  const handleReportClick = async () => {
    setReportState('loading');
    try {
      const data = await api.getTrainingReport();
      await navigator.clipboard.writeText(data.report);
      setReportState('copied');
      setTimeout(() => setReportState('idle'), 2500);
    } catch (e) {
      setReportState('error');
      setTimeout(() => setReportState('idle'), 2500);
    }
  };

  useEffect(() => {
    const handleClickOutside = (e) => {
      if (menuRef.current && !menuRef.current.contains(e.target)) {
        setSyncMenuOpen(false);
      }
      if (accountRef.current && !accountRef.current.contains(e.target)) {
        setAccountMenuOpen(false);
      }
    };
    document.addEventListener('pointerdown', handleClickOutside);
    return () => document.removeEventListener('pointerdown', handleClickOutside);
  }, []);

  // Close the account menu, then run the chosen action
  const fromMenu = (action) => () => {
    setAccountMenuOpen(false);
    action();
  };

  const tabs = [
    { id: 'dashboard', label: 'Dashboard', short: 'Today', icon: '🏠' },
    { id: 'training', label: 'Training', short: 'Plans', icon: '📅' },
    { id: 'activities', label: 'Activities', short: 'Activities', icon: '🏃' },
    { id: 'health', label: 'Health', short: 'Health', icon: '❤️' },
    { id: 'nutrition', label: 'Nutrition', short: 'Food', icon: '🥣' },
  ];

  const initial = (user?.name || 'U').trim()[0].toUpperCase();

  return (
    <>
      <header className="app-header">
        <div className="header-brand">
          <div className="logo">🏃 <span className="logo-text">CoachMyData</span></div>
        </div>

        <nav className="header-nav">
          {tabs.map(tab => (
            <button
              key={tab.id}
              className={`nav-tab ${activeTab === tab.id ? 'active' : ''}`}
              onClick={() => onTabChange(tab.id)}
            >
              <span className="nav-icon">{tab.icon}</span>
              <span className="nav-label">{tab.label}</span>
            </button>
          ))}
        </nav>

        <div className="header-actions">
          <button
            className="report-btn desktop-only"
            onClick={handleReportClick}
            disabled={reportState === 'loading'}
            title="Copy training report to clipboard for Gemini"
          >
            {reportState === 'loading' && '⏳ Generating...'}
            {reportState === 'copied' && '✅ Copied!'}
            {reportState === 'error' && '❌ Error'}
            {reportState === 'idle' && '📋 Report'}
          </button>
          <button
            className="goals-btn desktop-only"
            onClick={onGoalsClick}
            title="Goals & Training Plans"
          >
            🎯 Goals
          </button>
          <div className="sync-btn-group" ref={menuRef}>
            <button
              className="sync-btn"
              onClick={() => onSync(false)}
              disabled={syncing}
              title="Quick sync — fetch data since last sync"
              aria-label="Sync with Garmin"
            >
              <span className={syncing ? 'sync-spin' : ''}>{syncing ? '🔄' : '⬇️'}</span>
              <span className="sync-label">{syncing ? 'Syncing...' : 'Sync'}</span>
            </button>
            <button
              className="sync-dropdown-toggle desktop-only"
              onClick={() => setSyncMenuOpen(!syncMenuOpen)}
              disabled={syncing}
              title="Sync options"
            >
              ▾
            </button>
            {syncMenuOpen && (
              <div className="sync-dropdown-menu">
                <button onClick={() => { setSyncMenuOpen(false); onSync(false); }}>
                  ⚡ Quick sync
                  <span className="sync-option-desc">Since last sync</span>
                </button>
                <button onClick={() => { setSyncMenuOpen(false); onSync(true); }}>
                  📦 Full sync
                  <span className="sync-option-desc">All historic data</span>
                </button>
              </div>
            )}
          </div>
          <button className="settings-btn desktop-only" onClick={onSettingsClick} title="AI Settings">
            ⚙️
          </button>
          <div className="user-profile desktop-only">
            <Avatar user={user} fallback="👤" small />
          </div>
          {onLogout && (
            <button className="logout-btn desktop-only" onClick={onLogout} title="Sign out">
              Sign out
            </button>
          )}

          <div className="account-menu-wrap compact-only" ref={accountRef}>
            <button
              className="account-btn"
              onClick={() => setAccountMenuOpen(!accountMenuOpen)}
              aria-label="Menu"
              aria-expanded={accountMenuOpen}
            >
              <Avatar user={user} fallback={initial} />
            </button>
            {accountMenuOpen && (
              <div className="account-menu" role="menu">
                <div className="account-menu-name">{user?.name || 'User'}</div>
                <button role="menuitem" onClick={fromMenu(onGoalsClick)}>🎯 Goals &amp; plans</button>
                <button role="menuitem" onClick={fromMenu(onSettingsClick)}>⚙️ Settings</button>
                <button role="menuitem" onClick={fromMenu(() => onSync(true))} disabled={syncing}>
                  📦 Full sync
                  <span className="sync-option-desc">All historic data</span>
                </button>
                <button role="menuitem" onClick={handleReportClick} disabled={reportState === 'loading'}>
                  {reportState === 'loading' && '⏳ Generating...'}
                  {reportState === 'copied' && '✅ Report copied'}
                  {reportState === 'error' && '❌ Report failed'}
                  {reportState === 'idle' && '📋 Copy training report'}
                </button>
                {onLogout && (
                  <button role="menuitem" className="account-menu-logout" onClick={fromMenu(onLogout)}>
                    Sign out
                  </button>
                )}
              </div>
            )}
          </div>
        </div>
      </header>

      <nav className="bottom-nav" aria-label="Main">
        {tabs.map(tab => (
          <button
            key={tab.id}
            className={`bottom-tab ${activeTab === tab.id ? 'active' : ''}`}
            onClick={() => onTabChange(tab.id)}
            data-tab={tab.id}
          >
            <span className="bottom-tab-icon">{tab.icon}</span>
            <span className="bottom-tab-label">{tab.short}</span>
          </button>
        ))}
        <button className="bottom-tab coach" onClick={onChatClick} data-tab="coach">
          <span className="bottom-tab-icon">💬</span>
          <span className="bottom-tab-label">Coach</span>
        </button>
      </nav>
    </>
  );
}

export default Navigation;
