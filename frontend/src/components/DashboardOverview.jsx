import { useState } from 'react';
import { api } from '../api';
import ThisWeekPlan from './ThisWeekPlan';
import OptionalSessionCard from './OptionalSessionCard';
import VolumeCard from './VolumeCard';
import WeekVolumeBar from './WeekVolumeBar';
import EstimateTrend from './EstimateTrend';
import { rowingLabel } from '../rowing';
import './DashboardOverview.css';

function DashboardOverview({ dashboardData, activePlan, onViewFullPlan, onOpenChat, onOpenVolume, onPlanChanged }) {
  const { personal_records, race_predictions, weekly_summary, todays_health, recent_activities,
          primary_sport, rowing_summary, recent_running } = dashboardData;
  const isRower = primary_sport === 'rowing';
  // Sits in the workouts column, filling the space under today's sessions
  const volumeCard = <VolumeCard sport={isRower ? 'rowing' : 'running'} onOpenChat={onOpenChat} onOpenVolume={onOpenVolume} />;
  // A rower's running PRs only earn space while they're still running
  const showRunningPRs = !isRower || recent_running;
  const [sendingId, setSendingId] = useState(null);
  const [garminResult, setGarminResult] = useState({});  // { workoutId: 'success'|'error' }

  // Get today's workout from active plan
  const getTodaysWorkout = () => {
    if (!activePlan || !activePlan.workouts) return null;

    const today = new Date();
    today.setHours(0, 0, 0, 0);

    const dayOfWeek = today.getDay(); // 0=Sunday, 6=Saturday

    // Convert to Monday=0 format (our database uses Monday=0, Sunday=6)
    const mondayIndex = dayOfWeek === 0 ? 6 : dayOfWeek - 1;

    // Find current week based on plan start date
    const startDate = new Date(activePlan.plan.start_date);
    startDate.setHours(0, 0, 0, 0);

    const diffTime = today - startDate;
    const diffDays = Math.floor(diffTime / (1000 * 60 * 60 * 24));
    const currentWeek = Math.floor(diffDays / 7) + 1; // Week numbers start at 1

    console.log('Today:', today.toDateString(), 'Day:', dayOfWeek, 'MondayIndex:', mondayIndex, 'Week:', currentWeek);

    // Find today's workout
    const workout = activePlan.workouts.find(
      w => w.week_number === currentWeek && w.day_of_week === mondayIndex
    );

    if (workout) {
      console.log('Found workout:', workout.workout_type, workout.description, 'week:', workout.week_number, 'day:', workout.day_of_week);
    } else {
      console.log('No workout found for week', currentWeek, 'day', mondayIndex);
    }

    return workout;
  };

  // Get tomorrow's workout
  const getTomorrowsWorkout = () => {
    if (!activePlan || !activePlan.workouts) return null;

    const tomorrow = new Date();
    tomorrow.setDate(tomorrow.getDate() + 1);
    tomorrow.setHours(0, 0, 0, 0);

    const dayOfWeek = tomorrow.getDay(); // 0=Sunday, 6=Saturday

    // Convert to Monday=0 format
    const mondayIndex = dayOfWeek === 0 ? 6 : dayOfWeek - 1;

    // Find week based on plan start date
    const startDate = new Date(activePlan.plan.start_date);
    startDate.setHours(0, 0, 0, 0);

    const diffTime = tomorrow - startDate;
    const diffDays = Math.floor(diffTime / (1000 * 60 * 60 * 24));
    const currentWeek = Math.floor(diffDays / 7) + 1;

    // Find tomorrow's workout
    return activePlan.workouts.find(
      w => w.week_number === currentWeek && w.day_of_week === mondayIndex
    );
  };

  const todaysWorkout = getTodaysWorkout();
  const tomorrowsWorkout = getTomorrowsWorkout();
  const dayNames = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];

  // Find today's completed activity
  const getTodaysActivity = () => {
    if (!recent_activities || !recent_activities.length) {
      console.log('No recent activities available');
      return null;
    }

    const today = new Date();
    const todayStr = today.toISOString().split('T')[0]; // YYYY-MM-DD

    console.log('Looking for activities on:', todayStr);
    console.log('Recent activities:', recent_activities.map(a => ({
      name: a.name,
      date: a.start_time,
      type: a.type,
      distance: a.distance_km
    })));

    // Find first running activity from today
    const activity = recent_activities.find(activity => {
      // Handle both ISO format (YYYY-MM-DDTHH:MM:SS) and space format (YYYY-MM-DD HH:MM:SS)
      const activityDate = activity.start_time.substring(0, 10); // Just take first 10 chars: YYYY-MM-DD
      const matches = activityDate === todayStr && activity.type === 'running';
      console.log(`Checking ${activity.name}: date=${activityDate} type=${activity.type} matches=${matches}`);
      return matches;
    });

    if (activity) {
      console.log('Found today\'s activity:', activity.name, activity.distance_km + 'km');
    } else {
      console.log('No activity found for today');
    }

    return activity;
  };

  const todaysActivity = getTodaysActivity();

  // Calculate pace from activity duration and distance
  const calculatePace = (activity) => {
    if (!activity || !activity.distance_km || !activity.duration) return null;

    // Parse duration (format: "1h 17m" or "45m")
    const durationStr = activity.duration;
    let totalMinutes = 0;

    const hourMatch = durationStr.match(/(\d+)h/);
    const minMatch = durationStr.match(/(\d+)m/);

    if (hourMatch) totalMinutes += parseInt(hourMatch[1]) * 60;
    if (minMatch) totalMinutes += parseInt(minMatch[1]);

    if (totalMinutes === 0) return null;

    // Calculate pace in min/km
    const paceMinPerKm = totalMinutes / activity.distance_km;
    const paceMin = Math.floor(paceMinPerKm);
    const paceSec = Math.round((paceMinPerKm - paceMin) * 60);

    return `${paceMin}:${paceSec.toString().padStart(2, '0')}/km`;
  };

  const todayDateStr = (() => {
    const d = new Date();
    return d.toISOString().split('T')[0];
  })();

  const tomorrowDateStr = (() => {
    const d = new Date();
    d.setDate(d.getDate() + 1);
    return d.toISOString().split('T')[0];
  })();

  const handleSendToGarmin = async (workoutId, isToday = false) => {
    setSendingId(workoutId);
    try {
      const scheduleDate = isToday ? todayDateStr : tomorrowDateStr;
      await api.sendWorkoutToGarmin(workoutId, scheduleDate);
      setGarminResult(r => ({ ...r, [workoutId]: 'success' }));
    } catch (err) {
      setGarminResult(r => ({ ...r, [workoutId]: err.message || 'error' }));
    } finally {
      setSendingId(null);
    }
  };

  const renderWorkoutCard = (workout, isToday = true) => {
    if (!workout) return null;

    const label = isToday ? "Today's Workout" : "Tomorrow's Workout";
    const dayLabel = isToday ? "Today" : "Tomorrow";
    const activity = isToday ? todaysActivity : null;
    const isCompleted = isToday && activity;

    return (
      <div className={`workout-card-compact ${workout.workout_type} ${isCompleted ? 'completed' : ''}`}>
        <div className="workout-card-header">
          <h3>
            {label}
            {isCompleted && <span className="completed-checkmark">✓</span>}
          </h3>
          <span className="workout-day-label">{dayLabel} • {dayNames[workout.day_of_week]}</span>
        </div>
        <div className="workout-card-body">
          <div className="workout-icon-large">{getWorkoutIcon(workout.workout_type)}</div>
          <div className="workout-info">
            <div className="workout-type-badge">{workout.workout_type.toUpperCase()}</div>
            <div className="workout-description">{workout.description}</div>

            {isCompleted ? (
              // Show actual stats from completed activity - compact single row
              <div className="workout-stats-actual-compact">
                <span className="stat-compact planned">{workout.distance_km}km</span>
                <span className="stat-arrow">→</span>
                <span className="stat-compact actual">{activity.distance_km}km</span>
                <span className="stat-separator">•</span>
                <span className="stat-compact">{calculatePace(activity)}</span>
                <span className="stat-separator">•</span>
                <span className="stat-compact">{activity.duration}</span>
                {activity.avg_hr && (
                  <>
                    <span className="stat-separator">•</span>
                    <span className="stat-compact">{activity.avg_hr} bpm</span>
                  </>
                )}
              </div>
            ) : (
              // Show planned stats
              <div className="workout-stats-row">
                {workout.distance_km > 0 && (
                  <span className="workout-stat-item">📏 {workout.distance_km}km</span>
                )}
                {workout.target_pace && (
                  <span className="workout-stat-item">⏱️ {workout.target_pace}</span>
                )}
              </div>
            )}
          </div>
        </div>
        {workout.coaching_tip && !isCompleted && (
          <div className="coaching-tip-compact">
            <strong>💡 Tip:</strong> {workout.coaching_tip}
          </div>
        )}
        {(isToday || !isToday) && workout.workout_type !== 'rest' && (
          <div className="send-to-watch-row">
            {garminResult[workout.id] === 'success' ? (
              <span className="send-to-watch-ok">Sent to watch</span>
            ) : (
              <button
                className="btn-send-to-watch"
                onClick={() => handleSendToGarmin(workout.id, isToday)}
                disabled={sendingId === workout.id}
                title="Upload to Garmin Connect and schedule on your watch"
              >
                {sendingId === workout.id ? 'Sending…' : 'Send to Watch'}
              </button>
            )}
            {garminResult[workout.id] && garminResult[workout.id] !== 'success' && (
              <span className="send-to-watch-err">{garminResult[workout.id]}</span>
            )}
          </div>
        )}
      </div>
    );
  };

  const getWorkoutIcon = (type) => {
    const icons = {
      'easy': '🏃',
      'tempo': '⚡',
      'intervals': '🔥',
      'long': '🛣️',
      'rest': '😴'
    };
    return icons[type] || '🏃';
  };

  // Helper to convert time string to seconds for comparison
  const timeToSeconds = (timeStr) => {
    if (!timeStr) return null;
    const parts = timeStr.split(':');
    if (parts.length === 3) {
      return parseInt(parts[0]) * 3600 + parseInt(parts[1]) * 60 + parseInt(parts[2]);
    } else if (parts.length === 2) {
      return parseInt(parts[0]) * 60 + parseInt(parts[1]);
    }
    return null;
  };

  const isEstimateBetter = (prTime, estTime) => {
    const prSeconds = timeToSeconds(prTime);
    const estSeconds = timeToSeconds(estTime);
    return prSeconds && estSeconds && estSeconds < prSeconds;
  };

  // Extract PR time and year from either old format (string) or new format (object)
  const getPRData = (pr) => {
    if (!pr) return { time: null, year: null };
    if (typeof pr === 'string') {
      return { time: pr, year: null };
    }
    return { time: pr.time || pr, year: pr.year || null };
  };

  return (
    <div className="dashboard-overview">
      {/* Compact PR Tiles */}
      {showRunningPRs && (
      <div className="pr-banner">
        {personal_records?.['1km'] && (() => {
          const { time, year } = getPRData(personal_records['1km']);
          return (
            <div className="pr-tile">
              <div className="pr-tile-header">
                <div className="pr-tile-distance">1 km</div>
                <div className="pr-tile-year">{year || '—'}</div>
              </div>
              <div className="pr-tile-time">{time}</div>
            </div>
          );
        })()}
        {[['5k', '5K'], ['10k', '10K'], ['half', 'Half'], ['marathon', 'Marathon']].map(([key, label]) => {
          if (!personal_records?.[key]) return null;
          const { time, year } = getPRData(personal_records[key]);
          const est = race_predictions?.[key];
          return (
            <div className="pr-tile" key={key}>
              <div className="pr-tile-header">
                <div className="pr-tile-distance">{label}</div>
                <div className="pr-tile-year">{year || '—'}</div>
              </div>
              <div className="pr-tile-time">{time}</div>
              {est && (
                <div className={`pr-tile-prediction ${isEstimateBetter(time, est) ? 'better' : ''}`}>
                  Est: {est}
                  <EstimateTrend trend={race_predictions?.trends?.[key]} />
                </div>
              )}
            </div>
          );
        })}
      </div>
      )}

      {/* Main Content Grid */}
      <div className="overview-grid">
        {/* Today's & Tomorrow's Workouts */}
        {todaysWorkout || tomorrowsWorkout ? (
          <div className="hero-workout">
            <div className="hero-header">
              <h2>Upcoming Workouts</h2>
              <button className="btn-view-plan" onClick={onViewFullPlan}>
                View Full Plan →
              </button>
            </div>
            {!isRower && <WeekVolumeBar activePlan={activePlan} />}
            <div className="workouts-preview">
              {todaysWorkout && renderWorkoutCard(todaysWorkout, true)}
              {tomorrowsWorkout && renderWorkoutCard(tomorrowsWorkout, false)}
            </div>
            <OptionalSessionCard onOpenChat={onOpenChat} />
            {volumeCard}
          </div>
        ) : (
          <div className="hero-workout">
            <h2>Training Plan</h2>
            {activePlan ? (
              <div className="no-workout-today">
                <p>No workout scheduled for today</p>
                <button className="btn-view-plan" onClick={onViewFullPlan}>
                  View Full Plan →
                </button>
              </div>
            ) : (
              <div className="no-active-plan">
                <p>No active training plan</p>
                <button className="btn-create-plan" onClick={onViewFullPlan}>
                  Create Plan →
                </button>
              </div>
            )}
            <OptionalSessionCard onOpenChat={onOpenChat} />
            {volumeCard}
          </div>
        )}

        {/* Rowers: the week's rowing comes first */}
        {isRower && rowing_summary && (
          <div className="summary-card rowing-week-card">
            <h3>🚣 Rowing — last 7 days</h3>
            <div className="summary-stats">
              <div className="summary-stat">
                <div className="stat-value-large">{rowing_summary.row_sessions}</div>
                <div className="stat-label-small">
                  Sessions{rowing_summary.row_sessions > 0 && ` (${rowing_summary.erg_sessions} erg, ${rowing_summary.water_sessions} water)`}
                </div>
              </div>
              <div className="summary-stat">
                <div className="stat-value-large">{rowing_summary.duration}</div>
                <div className="stat-label-small">Time</div>
              </div>
              <div className="summary-stat">
                <div className="stat-value-large">{rowing_summary.water_row_km} km</div>
                <div className="stat-label-small">On the water</div>
              </div>
            </div>
          </div>
        )}

        {/* This Week Plan - Planned vs Completed */}
        {activePlan ? (
          <ThisWeekPlan activePlan={activePlan} onOpenChat={onOpenChat} onPlanChanged={onPlanChanged} />
        ) : isRower ? null : (
          <div className="summary-card">
            <h3>📊 This Week</h3>
            <div className="summary-stats">
              <div className="summary-stat">
                <div className="stat-value-large">{weekly_summary.activities}</div>
                <div className="stat-label-small">Runs</div>
              </div>
              <div className="summary-stat">
                <div className="stat-value-large">{weekly_summary.distance_km} km</div>
                <div className="stat-label-small">Distance</div>
              </div>
              <div className="summary-stat">
                <div className="stat-value-large">{weekly_summary.duration}</div>
                <div className="stat-label-small">Time</div>
              </div>
            </div>
          </div>
        )}

        {/* Today's Health */}
        <div className="summary-card health-card-expanded">
          <h3>❤️ Health & Recovery</h3>

          <div className="health-sections">
            <div className="health-section">
              <div className="health-section-label">Today</div>
              <div className="health-metrics">
                <div className="health-metric">
                  <div className="health-metric-icon">👣</div>
                  <div className="health-metric-content">
                    <div className="health-metric-value">{todays_health.steps?.toLocaleString() || '—'}</div>
                    <div className="health-metric-label">Steps</div>
                  </div>
                </div>
                <div className="health-metric">
                  <div className="health-metric-icon">❤️</div>
                  <div className="health-metric-content">
                    <div className="health-metric-value">{todays_health.resting_hr || '—'}</div>
                    <div className="health-metric-label">RHR</div>
                  </div>
                </div>
                <div className="health-metric">
                  <div className="health-metric-icon">📊</div>
                  <div className="health-metric-content">
                    <div className="health-metric-value">{todays_health.hrv || '—'}</div>
                    <div className="health-metric-label">HRV</div>
                  </div>
                </div>
                <div className="health-metric">
                  <div className="health-metric-icon">🔋</div>
                  <div className="health-metric-content">
                    <div className="health-metric-value">{todays_health.body_battery || '—'}</div>
                    <div className="health-metric-label">Battery</div>
                  </div>
                </div>
                <div className="health-metric">
                  <div className="health-metric-icon">😴</div>
                  <div className="health-metric-content">
                    <div className="health-metric-value">{todays_health.sleep_hours ? `${todays_health.sleep_hours}h` : '—'}</div>
                    <div className="health-metric-label">Sleep</div>
                  </div>
                </div>
              </div>
            </div>

            <div className="health-section">
              <div className="health-section-label">7-Day Average</div>
              <div className="health-metrics">
                <div className="health-metric">
                  <div className="health-metric-icon">❤️</div>
                  <div className="health-metric-content">
                    <div className="health-metric-value">{todays_health.avg_resting_hr_7d || '—'}</div>
                    <div className="health-metric-label">Avg RHR</div>
                  </div>
                </div>
                <div className="health-metric">
                  <div className="health-metric-icon">📊</div>
                  <div className="health-metric-content">
                    <div className="health-metric-value">{todays_health.avg_hrv_7d || '—'}</div>
                    <div className="health-metric-label">Avg HRV</div>
                  </div>
                </div>
                <div className="health-metric">
                  <div className="health-metric-icon">😴</div>
                  <div className="health-metric-content">
                    <div className="health-metric-value">{todays_health.avg_sleep_hours_7d ? `${todays_health.avg_sleep_hours_7d}h` : '—'}</div>
                    <div className="health-metric-label">Avg Sleep</div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* Recent Activities - Compact */}
        <div className="recent-activities-compact">
          <h3>🏃 Recent Activities</h3>
          <div className="activities-compact-list">
            {recent_activities.slice(0, 3).map((activity) => (
              <div key={activity.id} className="activity-compact-item">
                <div className="activity-compact-left">
                  <div className="activity-compact-name">{activity.name}</div>
                  <div className="activity-compact-type">{activity.type}</div>
                </div>
                <div className="activity-compact-stats">
                  <span className="activity-compact-distance">
                    {rowingLabel(activity.rowing) || `${activity.distance_km} km`}
                  </span>
                  <span className="activity-compact-time">{activity.duration}</span>
                  <span className="activity-compact-date">
                    {new Date(activity.start_time).toLocaleDateString('en-US', { month: 'short', day: 'numeric' })}
                  </span>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

export default DashboardOverview;
