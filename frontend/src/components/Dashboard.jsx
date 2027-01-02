import { useState, useEffect, useRef } from 'react';
import { api } from '../api';
import { setSportIcon } from '../sportIcon';
import ChatDrawer from './ChatDrawer';
import CoachingPrompt from './CoachingPrompt';
import SettingsModal from './SettingsModal';
import GoalsView from './GoalsView';
import TrainingPlanView from './TrainingPlanView';
import Navigation from './Navigation';
import DashboardOverview from './DashboardOverview';
import ActivitiesView from './ActivitiesView';
import GarminCode from './GarminCode';
import HealthView from './HealthView';
import NutritionView from './NutritionView';
import './Dashboard.css';

function Dashboard({ user, onLogout }) {
  const [activeTab, setActiveTab] = useState('dashboard');
  // Bumped when the coach logs food or sets targets, so the Nutrition tab reloads
  const [nutritionKey, setNutritionKey] = useState(0);
  // Which Activities tab opens: Recent from the nav, Volume from the Volume card
  const [activitiesTab, setActivitiesTab] = useState('recent');
  const [dashboardData, setDashboardData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [chatOpen, setChatOpen] = useState(false);
  const [chatInitialMessage, setChatInitialMessage] = useState(null);
  const [coachingPromptOpen, setCoachingPromptOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [goalsOpen, setGoalsOpen] = useState(false);
  const [planOpen, setPlanOpen] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [syncStatus, setSyncStatus] = useState(null);
  // What to say until the next sync: {message, code}. code: Garmin wants a two-step
  // code; otherwise only the part of the sync the Garmin key can't do failed
  const [syncNotice, setSyncNotice] = useState(null);
  const noticeFrom = (status) => {
    const message = status.browser_error || (status.code_needed && status.error_message);
    return message ? { message, code: status.code_needed } : null;
  };
  // The sync whose first data (from the Garmin key) is already on the page
  const shownEarly = useRef(null);
  const [activePlan, setActivePlan] = useState(null);
  const [loadingPlan, setLoadingPlan] = useState(false);

  useEffect(() => {
    loadDashboard();
    loadActivePlan();
    checkForCode();
  }, []);

  // Runner or rower in the browser tab, once the sport is known
  const primarySport = dashboardData?.primary_sport;
  useEffect(() => { setSportIcon(primarySport); }, [primarySport]);

  const loadActivePlan = async () => {
    setLoadingPlan(true);
    try {
      const plansData = await api.getTrainingPlans();
      const activePlans = plansData.plans.filter(p => p.status === 'active');

      if (activePlans.length > 0) {
        // Load the most recent active plan
        const planDetails = await api.getTrainingPlan(activePlans[0].id);
        setActivePlan(planDetails);
      } else {
        setActivePlan(null);
      }
    } catch (err) {
      console.error('Failed to load active plan:', err);
    } finally {
      setLoadingPlan(false);
    }
  };

  const loadDashboard = async () => {
    try {
      const data = await api.getDashboard();
      setDashboardData(data);
      setError(null);
    } catch (err) {
      // 404: nothing synced yet, said below with a Sync button
      setError(err.status === 404 ? err.message : 'Failed to load dashboard');
      console.error(err);
    } finally {
      setLoading(false);
    }
  };

  // A sync already waiting for a Garmin code (the page was reloaded), or stopped for one
  const checkForCode = async () => {
    try {
      const status = await api.getSyncStatus();
      if (status.garmin_code) {
        setSyncing(true);
        checkSync();
      } else {
        setSyncNotice(noticeFrom(status));
      }
    } catch (err) {
      console.error('Error checking sync status:', err);
    }
  };

  // Follow the running sync until it's done
  const checkSync = async () => {
    try {
      const status = await api.getSyncStatus();

      if (status.status === 'running' || status.status === 'pending') {
        setSyncStatus({
          status: 'running',
          progress: status.progress || 10,
          message: status.progress_message || 'Syncing...',
          garminCode: status.garmin_code,
          records: status.records_synced
        });
        // The Garmin key's data is in: show it while the browser gets the rest
        if (status.data_ready && shownEarly.current !== status.id) {
          shownEarly.current = status.id;
          loadDashboard();
          loadActivePlan();
        }
        setTimeout(checkSync, 2000);
      } else if (status.status === 'success') {
        setSyncStatus({
          status: 'success',
          progress: 100,
          message: status.progress_message || 'Sync complete!',
          records: status.records_synced
        });
        setSyncNotice(noticeFrom(status));
        // The sync marks matched workouts completed, so reload the plan too.
        await Promise.all([loadDashboard(), loadActivePlan()]);
        setTimeout(() => {
          setSyncStatus(null);
          setSyncing(false);
        }, 4000);
      } else if (status.status === 'failed' && status.code_needed) {
        // Said by the banner, which stays
        setSyncNotice(noticeFrom(status));
        setSyncStatus(null);
        setSyncing(false);
      } else if (status.status === 'failed') {
        setSyncStatus({
          status: 'failed',
          progress: 0,
          message: 'Sync failed: ' + (status.error_message || 'Unknown error')
        });
        setTimeout(() => {
          setSyncStatus(null);
          setSyncing(false);
        }, 5000);
      }
    } catch (err) {
      console.error('Error checking sync status:', err);
      setTimeout(checkSync, 3000);
    }
  };

  const handleSync = async (full = false) => {
    if (full && !confirm('Sync all historic data from Garmin? This may take several minutes.')) {
      return;
    }

    setSyncing(true);
    setSyncNotice(null);
    setSyncStatus({
      status: 'starting',
      progress: 0,
      message: full ? 'Starting full sync...' : 'Syncing latest data...'
    });

    try {
      const started = await api.triggerSync(full ? { full: true } : {});
      if (started.demo) {
        setSyncStatus({ status: 'demo', progress: 0, message: started.message });
        setTimeout(() => {
          setSyncStatus(null);
          setSyncing(false);
        }, 5000);
        return;
      }
      setSyncStatus({
        status: 'running',
        progress: 5,
        message: full ? 'Sync started! Connecting to Garmin...' : 'Fetching latest data...'
      });

      setTimeout(checkSync, 2000);
    } catch (err) {
      console.error('Sync error:', err);
      setSyncStatus({
        status: 'failed',
        progress: 0,
        message: 'Failed to start sync: ' + err.message
      });
      setTimeout(() => {
        setSyncStatus(null);
        setSyncing(false);
      }, 5000);
    }
  };

  const changeTab = (tab) => {
    setActivitiesTab('recent');
    setActiveTab(tab);
  };
  const openVolume = () => {
    setActivitiesTab('volume');
    setActiveTab('activities');
  };

  if (loading) {
    return (
      <div className="dashboard">
        <div className="loading">Loading your data...</div>
      </div>
    );
  }

  // On every screen below, so a Garmin login or AI key can be fixed before any data is in
  const settings = (
    <>
      <SettingsModal
        isOpen={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        onOpenCoachingPrompt={() => setCoachingPromptOpen(true)}
        onProfileChanged={() => loadDashboard()}
        user={user}
      />
      <CoachingPrompt isOpen={coachingPromptOpen} onClose={() => setCoachingPromptOpen(false)} />
    </>
  );

  const syncNoticeBanner = syncNotice && (
    <div className="sync-progress code-needed" role="status">
      <span aria-hidden="true">{syncNotice.code ? '🔐' : '⚠️'}</span> {syncNotice.message}
    </div>
  );

  if (error || !dashboardData) {
    const noData = error === 'No Garmin data synced yet';
    return (
      <div className="dashboard">
        <Navigation
          activeTab={activeTab}
          onTabChange={changeTab}
          user={user}
          onGoalsClick={() => setGoalsOpen(true)}
          onSync={handleSync}
          onSettingsClick={() => setSettingsOpen(true)}
          onLogout={onLogout}
          onChatClick={() => setChatOpen(true)}
          syncing={syncing}
        />
        {syncNoticeBanner}
        <div className="dashboard-content" style={{display:'flex',flexDirection:'column',alignItems:'center',justifyContent:'center',gap:'1rem',padding:'3rem'}}>
          {syncStatus?.garminCode ? (
            <GarminCode state={syncStatus.garminCode} />
          ) : syncing && syncStatus ? (
            <>
              <p style={{color:'var(--text-secondary)'}}>Syncing Garmin data…</p>
              <p style={{color:'var(--text-secondary)',fontSize:'0.9rem'}}>{syncStatus.message || ''}</p>
              <p style={{color:'var(--text-secondary)',fontSize:'0.85rem',opacity:0.7}}>Progress: {syncStatus.progress || 0}%</p>
            </>
          ) : (
            <>
              <p style={{color:'var(--text-secondary)'}}>{error || 'No data available'}</p>
              {noData && (
                <button className="btn-primary" onClick={() => handleSync(true)} disabled={syncing}>
                  Sync Garmin Data
                </button>
              )}
            </>
          )}
        </div>
        {settings}
      </div>
    );
  }

  const { personal_records, race_predictions, weekly_summary, todays_health, recent_activities } = dashboardData;

  const openChatWith = (message) => {
    setChatInitialMessage(message);
    setChatOpen(true);
  };

  const handleViewFullPlan = () => {
    if (activePlan) {
      setPlanOpen(true);
    } else {
      setGoalsOpen(true);
    }
  };

  const renderTabContent = () => {
    switch (activeTab) {
      case 'dashboard':
        return (
          <DashboardOverview
            dashboardData={dashboardData}
            activePlan={activePlan}
            onViewFullPlan={handleViewFullPlan}
            onOpenChat={openChatWith}
            onOpenVolume={openVolume}
            onPlanChanged={loadActivePlan}
          />
        );
      case 'training':
        return (
          <TrainingPlanView
            isOpen={true}
            onClose={() => setActiveTab('dashboard')}
            embedded={true}
          />
        );
      case 'activities':
        return (
          <ActivitiesView
            activities={recent_activities}
            onActivityStarChanged={() => loadDashboard()}
            initialTab={activitiesTab}
            onOpenChat={openChatWith}
            primarySport={dashboardData?.primary_sport}
          />
        );
      case 'health':
        return <HealthView todays_health={todays_health} onOpenChat={openChatWith} />;
      case 'nutrition':
        return <NutritionView onOpenChat={openChatWith} refreshKey={nutritionKey} />;
      default:
        return null;
    }
  };

  return (
    <div className="dashboard">
      {/* New Navigation */}
      <Navigation
        activeTab={activeTab}
        onTabChange={changeTab}
        user={user}
        onGoalsClick={() => setGoalsOpen(true)}
        onSync={handleSync}
        onSettingsClick={() => setSettingsOpen(true)}
        onLogout={onLogout}
        onChatClick={() => setChatOpen(true)}
        syncing={syncing}
      />

      {syncNoticeBanner}

      {/* Sync Progress */}
      {syncStatus && (
        <div className={`sync-progress ${syncStatus.status}`}>
          <div className="sync-progress-header">
            <div className="sync-progress-icon">
              {syncStatus.status === 'running' && '🔄'}
              {syncStatus.status === 'success' && '✅'}
              {syncStatus.status === 'failed' && '❌'}
            </div>
            <div className="sync-progress-text">
              <div className="sync-progress-message">{syncStatus.message}</div>
              {syncStatus.records && (
                <div className="sync-progress-details">
                  {syncStatus.records} activities synced
                </div>
              )}
            </div>
          </div>
          {syncStatus.garminCode && <GarminCode state={syncStatus.garminCode} />}
          {syncStatus.status === 'running' && !syncStatus.garminCode && (
            <div className="sync-progress-bar-container">
              <div
                className="sync-progress-bar"
                style={{ width: `${Math.min(syncStatus.progress || 0, 100)}%` }}
              />
            </div>
          )}
        </div>
      )}

      {/* Tab Content */}
      <div className="dashboard-content">
        {renderTabContent()}
      </div>

      {/* Chat Button */}
      <button className="chat-fab" onClick={() => setChatOpen(true)} title="Chat with AI Coach">
        💬
      </button>

      {/* Chat Drawer */}
      <ChatDrawer
        isOpen={chatOpen}
        onClose={() => setChatOpen(false)}
        initialMessage={chatInitialMessage}
        onConsumeInitialMessage={() => setChatInitialMessage(null)}
        onPlanChanged={loadActivePlan}
        onNutritionChanged={() => setNutritionKey(k => k + 1)}
        primarySport={dashboardData?.primary_sport}
      />

      {settings}

      {/* Goals View */}
      <GoalsView
        isOpen={goalsOpen}
        onClose={() => setGoalsOpen(false)}
        onOpenChat={openChatWith}
        onPlanChanged={loadActivePlan}
      />

      {/* Training Plan View */}
      <TrainingPlanView isOpen={planOpen} onClose={() => setPlanOpen(false)} />
    </div>
  );
}

export default Dashboard;
