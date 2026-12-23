import { useState, useEffect } from 'react';
import './ActivitiesView.css';
import ActivityDetailView from './ActivityDetailView';
import { api } from '../api';
import ShoePicker from './ShoePicker';
import RouteIcon from './RouteIcon';
import { rowingLabel } from '../rowing';
import VolumeView from './VolumeCharts';

function ActivitiesView({ activities, onActivityStarChanged, initialTab = 'recent', onOpenChat, primarySport }) {
  const [selectedActivityId, setSelectedActivityId] = useState(null);
  const [activeTab, setActiveTab] = useState(initialTab);
  const [tabActivities, setTabActivities] = useState(activities);
  const [starredActivities, setStarredActivities] = useState({});
  const [shoes, setShoes] = useState([]);
  const [changedShoes, setChangedShoes] = useState({});
  const [searchFilters, setSearchFilters] = useState({
    from_date: '',
    to_date: '',
    activity_type: '',
    search: ''
  });
  const [isSearching, setIsSearching] = useState(false);

  useEffect(() => {
    if (activeTab === 'recent') {
      setTabActivities(activities);
    } else if (activeTab === 'starred') {
      // Fetch all starred activities via dedicated endpoint
      const loadStarred = async () => {
        try {
          const data = await api.getStarredActivities();
          setTabActivities(data.activities || []);
        } catch (err) {
          console.error('Failed to load starred activities:', err);
        }
      };
      loadStarred();
    }
  }, [activeTab, activities]);

  useEffect(() => {
    api.getShoes().then(data => setShoes(data.shoes)).catch(() => {});
  }, []);

  const handleShoeChanged = (activityId, shoe) => setChangedShoes(prev => ({ ...prev, [activityId]: shoe }));

  // Only once shoes are set up in Settings
  const showShoes = tabActivities?.some(a => a.shoe);

  const handleSearch = async (e) => {
    e.preventDefault();
    setIsSearching(true);
    try {
      const data = await api.searchActivities(
        searchFilters.from_date,
        searchFilters.to_date,
        searchFilters.activity_type,
        searchFilters.search
      );
      setTabActivities(data.activities || []);
    } catch (err) {
      console.error('Failed to search activities:', err);
    } finally {
      setIsSearching(false);
    }
  };

  if (selectedActivityId) {
    return (
      <ActivityDetailView
        activityId={selectedActivityId}
        onClose={() => setSelectedActivityId(null)}
        onShoeChanged={handleShoeChanged}
      />
    );
  }

  const handleToggleStar = async (e, activityId, isCurrentlyStarred) => {
    e.stopPropagation();
    try {
      if (isCurrentlyStarred) {
        await api.unstarActivity(activityId);
        setStarredActivities(prev => ({ ...prev, [activityId]: false }));
      } else {
        await api.starActivity(activityId);
        setStarredActivities(prev => ({ ...prev, [activityId]: true }));
      }
      if (onActivityStarChanged) {
        onActivityStarChanged(activityId, !isCurrentlyStarred);
      }
    } catch (err) {
      console.error('Failed to toggle star:', err);
    }
  };

  return (
    <div className="activities-view">
      <div className="activities-header">
        <h2>🏃 Running Activities</h2>
      </div>

      <div className="activities-tabs">
        <button
          className={`tab ${activeTab === 'recent' ? 'active' : ''}`}
          onClick={() => setActiveTab('recent')}
        >
          Recent
        </button>
        <button
          className={`tab ${activeTab === 'starred' ? 'active' : ''}`}
          onClick={() => setActiveTab('starred')}
        >
          Starred
        </button>
        <button
          className={`tab ${activeTab === 'past' ? 'active' : ''}`}
          onClick={() => setActiveTab('past')}
        >
          Past
        </button>
        <button
          className={`tab ${activeTab === 'volume' ? 'active' : ''}`}
          onClick={() => setActiveTab('volume')}
        >
          Volume
        </button>
      </div>

      {activeTab === 'volume' && <VolumeView onOpenChat={onOpenChat} primarySport={primarySport} />}

      {activeTab === 'past' && (
        <form className="search-form" onSubmit={handleSearch}>
          <div className="search-row">
            <div className="search-field">
              <label>From Date</label>
              <input
                type="date"
                value={searchFilters.from_date}
                onChange={(e) => setSearchFilters({...searchFilters, from_date: e.target.value})}
              />
            </div>
            <div className="search-field">
              <label>To Date</label>
              <input
                type="date"
                value={searchFilters.to_date}
                onChange={(e) => setSearchFilters({...searchFilters, to_date: e.target.value})}
              />
            </div>
            <div className="search-field">
              <label>Activity Type</label>
              <select
                value={searchFilters.activity_type}
                onChange={(e) => setSearchFilters({...searchFilters, activity_type: e.target.value})}
              >
                <option value="">All Types</option>
                <option value="running">Running</option>
                <option value="cycling">Cycling</option>
                <option value="swimming">Swimming</option>
              </select>
            </div>
            <div className="search-field">
              <label>Search Activity</label>
              <input
                type="text"
                placeholder="e.g. Marathon, Cork City..."
                value={searchFilters.search}
                onChange={(e) => setSearchFilters({...searchFilters, search: e.target.value})}
              />
            </div>
            <button type="submit" className="search-button" disabled={isSearching}>
              {isSearching ? 'Searching...' : 'Search'}
            </button>
          </div>
        </form>
      )}

      {activeTab !== 'volume' && (
        <div className={`activities-table-full ${showShoes ? 'with-shoes' : ''}`}>
          <div className="activity-table-header">
            <div className="activity-col-star"></div>
            <div className="activity-col-name">Activity</div>
            <div className="activity-col-distance">Distance</div>
            <div className="activity-col-duration">Time</div>
            <div className="activity-col-hr">Avg HR</div>
            <div className="activity-col-elevation">Elev / Split</div>
            {showShoes && <div className="activity-col-shoe">Shoe</div>}
            <div className="activity-col-date">Date</div>
          </div>
          {tabActivities.map((activity) => {
            const isStarred = starredActivities[activity.id] !== undefined
              ? starredActivities[activity.id]
              : activity.starred;
            return (
              <div
                key={activity.id}
                className="activity-table-row clickable"
                onClick={() => setSelectedActivityId(activity.id)}
                style={{ cursor: 'pointer' }}
              >
                <div
                  className="activity-col-star"
                  onClick={(e) => handleToggleStar(e, activity.id, isStarred)}
                >
                  {isStarred ? '★' : '☆'}
                </div>
                <div className="activity-col-name">
                  <RouteIcon path={activity.route} size={40} title={`Route of ${activity.name}`} />
                  <div className="activity-name-text">
                    <div className="activity-name">{activity.name}</div>
                    <div className="activity-type">{activity.type}</div>
                  </div>
                </div>
                <div className="activity-col-distance">
                  <span className="stat-value">{activity.distance_km}</span>
                  <span className="stat-unit">km</span>
                </div>
                <div className="activity-col-duration">
                  <span className="stat-value">{activity.duration}</span>
                </div>
                <div className="activity-col-hr">
                  {activity.avg_hr ? (
                    <>
                      <span className="stat-value">{activity.avg_hr}</span>
                      <span className="stat-unit">bpm</span>
                    </>
                  ) : (
                    <span className="stat-empty">—</span>
                  )}
                </div>
                <div className="activity-col-elevation">
                  {rowingLabel(activity.rowing) ? (
                    <span className="stat-value rowing-stat">{rowingLabel(activity.rowing)}</span>
                  ) : activity.elevation_gain != null ? (
                    <>
                      <span className="stat-value">↗ {activity.elevation_gain}</span>
                      <span className="stat-unit">m</span>
                    </>
                  ) : (
                    <span className="stat-empty">—</span>
                  )}
                </div>
                {showShoes && (
                  <div className="activity-col-shoe">
                    <ShoePicker
                      activityId={activity.id}
                      shoe={changedShoes[activity.id] || activity.shoe}
                      shoes={shoes}
                      onChanged={handleShoeChanged}
                    />
                  </div>
                )}
                <div className="activity-col-date">
                  {new Date(activity.start_time).toLocaleDateString('en-US', {
                    month: 'short',
                    day: 'numeric',
                    year: 'numeric'
                  })}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

export default ActivitiesView;
