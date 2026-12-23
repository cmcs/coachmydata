import { useState, useEffect } from 'react';
import { api } from '../api';
import './SyncingScreen.css';

function SyncingScreen({ onComplete }) {
  const [syncStatus, setSyncStatus] = useState({
    status: 'pending',
    progress: 0,
    progress_message: 'Starting sync...'
  });

  useEffect(() => {
    // Poll sync status every 2 seconds
    const interval = setInterval(async () => {
      try {
        const status = await api.getSyncStatus();
        setSyncStatus(status);

        if (status.status === 'success') {
          // Wait a moment to show success, then complete
          setTimeout(() => {
            onComplete();
          }, 2000);
        } else if (status.status === 'failed') {
          clearInterval(interval);
        }
      } catch (error) {
        console.error('Failed to get sync status:', error);
      }
    }, 2000);

    return () => clearInterval(interval);
  }, [onComplete]);

  const getStatusEmoji = () => {
    switch (syncStatus.status) {
      case 'pending':
      case 'running':
        return '⏳';
      case 'success':
        return '✅';
      case 'failed':
        return '❌';
      default:
        return '🔄';
    }
  };

  const getStatusText = () => {
    switch (syncStatus.status) {
      case 'pending':
        return 'Preparing to sync...';
      case 'running':
        return 'Syncing Your Garmin Data';
      case 'success':
        return 'Sync Complete!';
      case 'failed':
        return 'Sync Failed';
      default:
        return 'Syncing...';
    }
  };

  return (
    <div className="syncing-screen">
      <div className="syncing-container">
        <div className="syncing-card">
          <div className="syncing-icon">
            <span className="emoji-large">{getStatusEmoji()}</span>
          </div>

          <h1>{getStatusText()}</h1>

          {syncStatus.status === 'failed' ? (
            <div className="sync-error">
              <p><strong>Error:</strong> {syncStatus.error_message || 'Unknown error'}</p>
              <button onClick={() => window.location.reload()} className="btn-retry">
                Try Again
              </button>
            </div>
          ) : (
            <>
              <div className="progress-bar">
                <div
                  className="progress-fill"
                  style={{ width: `${syncStatus.progress || 0}%` }}
                />
              </div>

              <p className="progress-text">
                {syncStatus.progress || 0}% complete
              </p>

              <p className="progress-message">
                {syncStatus.progress_message || 'Please wait...'}
              </p>

              <div className="syncing-info">
                <p><strong>What's happening:</strong></p>
                <ul>
                  <li>Connecting to Garmin Connect</li>
                  <li>Downloading activity data</li>
                  <li>Fetching health metrics</li>
                  <li>Processing personal records</li>
                </ul>
                <p className="syncing-note">
                  This may take 5-10 minutes. Feel free to grab a coffee ☕
                </p>
              </div>

              {syncStatus.records_synced && (
                <p className="records-count">
                  📊 {syncStatus.records_synced} activities synced
                </p>
              )}
            </>
          )}
        </div>

        <div className="syncing-footer">
          <p>Your data is being stored on your home server</p>
        </div>
      </div>
    </div>
  );
}

export default SyncingScreen;
