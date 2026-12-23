import { useState } from 'react';
import { api } from '../api';
import './ThisWeekPlan.css';
import RouteIcon from './RouteIcon';

const MONTHS = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
const FULL_DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
const NON_RUN_TYPES = ['rest', 'cross-train'];

function ThisWeekPlan({ activePlan, onOpenChat, onPlanChanged }) {
  const [menuFor, setMenuFor] = useState(null);      // workout id whose Adjust menu is open
  const [skipFor, setSkipFor] = useState(null);      // workout id showing the skip-reason form
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  if (!activePlan || !activePlan.workouts) return null;

  const dayNames = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

  const startDate = new Date(activePlan.plan.start_date);
  startDate.setHours(0, 0, 0, 0);
  const today = new Date();
  today.setHours(0, 0, 0, 0);

  const diffDays = Math.floor((today - startDate) / (1000 * 60 * 60 * 24));
  const currentWeek = Math.floor(diffDays / 7) + 1;

  const weekStartDate = new Date(startDate);
  weekStartDate.setDate(startDate.getDate() + (currentWeek - 1) * 7);
  const weekDateStr = `${MONTHS[weekStartDate.getMonth()]} ${weekStartDate.getDate()}`;

  const todayDayOfWeek = (today.getDay() + 6) % 7;

  const thisWeekWorkouts = activePlan.workouts
    .filter(w => w.week_number === currentWeek)
    .sort((a, b) => a.day_of_week - b.day_of_week);

  // Only runs count: rest and cross-training days aren't runs.
  // A deliberate skip isn't a run the athlete still owes, so it leaves the total.
  const runs = thisWeekWorkouts.filter(w => !NON_RUN_TYPES.includes(w.workout_type));
  const totalPlanned = runs.filter(w => !w.skipped).length;
  const totalCompleted = runs.filter(w => w.completed).length;
  // Every Run and Treadmill activity since Monday, planned or not (from the backend)
  const kmToDate = activePlan.week_run_km;

  const closeMenus = () => { setMenuFor(null); setSkipFor(null); setReason(''); setError(null); };

  const handleSkip = async (workout) => {
    setBusy(true);
    setError(null);
    try {
      await api.skipWorkout(workout.id, reason.trim());
      closeMenus();
      onPlanChanged?.();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const handleUnskip = async (workout) => {
    setBusy(true);
    try {
      await api.unskipWorkout(workout.id);
      onPlanChanged?.();
    } catch (err) {
      console.error('Failed to restore workout:', err);
    } finally {
      setBusy(false);
    }
  };

  const handleAskCoach = (workout) => {
    const day = FULL_DAYS[workout.day_of_week];
    const what = workout.distance_km > 0
      ? `${workout.workout_type} (${workout.distance_km}km)`
      : workout.workout_type;
    closeMenus();
    onOpenChat?.(`I need to skip ${day}'s ${what}. Reason: `
      + `\n\nCan you adapt the rest of my week?`);
  };

  return (
    <div className="this-week-plan">
      <div className="this-week-header">
        <div className="this-week-title">
          <h3>📅 This Week's Plan</h3>
          <span className="week-date-label">Week {currentWeek} · {weekDateStr}</span>
        </div>
        <div className="week-progress">
          <span className="progress-count">{totalCompleted}/{totalPlanned}</span>
          <span className="progress-label">runs</span>
          {kmToDate != null && <span className="progress-km">{kmToDate.toFixed(1)} km</span>}
        </div>
      </div>

      <div className="week-plan-list">
        {thisWeekWorkouts.map(workout => {
          const isPast = workout.day_of_week < todayDayOfWeek;
          const isToday = workout.day_of_week === todayDayOfWeek;
          const isSkipped = !!workout.skipped;
          const isMissed = isPast && !workout.completed && !isSkipped && workout.workout_type !== 'rest';
          const canAdjust = !workout.completed && !isSkipped && workout.workout_type !== 'rest';
          const menuOpen = menuFor === workout.id;

          return (
            <div
              key={workout.id}
              className={`plan-item ${workout.completed ? 'completed' : ''} ${isMissed ? 'missed' : ''} ${isSkipped ? 'skipped' : ''} ${isToday && !isSkipped ? 'today' : ''}`}
            >
              <div className="plan-item-day">
                {dayNames[workout.day_of_week]}
                {isToday && <span className="today-indicator">●</span>}
              </div>
              <div className="plan-item-main">
                <div className="plan-item-content">
                  <div className="plan-item-type">{workout.workout_type}</div>
                  {!workout.completed && !isSkipped && workout.distance_km > 0 && (
                    <div className="plan-item-distance">{workout.distance_km}km</div>
                  )}
                </div>
                {isSkipped && (
                  <div className="plan-item-note skip">
                    Skipped{workout.skipped_reason ? `: ${workout.skipped_reason}` : ''}
                    {!isPast && (
                      <button className="link-btn" onClick={() => handleUnskip(workout)} disabled={busy}>
                        Undo
                      </button>
                    )}
                  </div>
                )}
                {!isSkipped && workout.adjustment_note && (
                  <div className="plan-item-note">{workout.adjustment_note}</div>
                )}
                {workout.completed && workout.actual_distance_km && (
                  <div className="plan-item-actuals">
                    <span>📊 {workout.actual_distance_km}km <span className="planned-distance">({workout.distance_km}km)</span></span>
                    {workout.actual_avg_pace && <span>· ⏱️ {workout.actual_avg_pace}</span>}
                    {workout.actual_duration && <span>· {workout.actual_duration}</span>}
                    {workout.actual_avg_hr && <span>· {workout.actual_avg_hr}bpm</span>}
                  </div>
                )}
                {isToday && workout.completed && workout.workout_type === 'intervals' && workout.intervals && (
                  <div className="plan-item-intervals">
                    {workout.intervals.reps}× {workout.intervals.distance >= 1000 ? `${(workout.intervals.distance / 1000).toFixed(1)}km` : `${workout.intervals.distance}m`}
                  </div>
                )}
                {workout.completed && workout.workout_feedback && (
                  <div className="plan-item-feedback">{workout.workout_feedback}</div>
                )}

                {menuOpen && skipFor !== workout.id && (
                  <div className="adjust-menu">
                    <button onClick={() => setSkipFor(workout.id)}>
                      ⤼ Skip this session
                      <small>Mark it skipped, with a reason</small>
                    </button>
                    <button onClick={() => handleAskCoach(workout)}>
                      💬 Ask coach to adapt
                      <small>Rework the rest of the week with the coach</small>
                    </button>
                  </div>
                )}
                {skipFor === workout.id && (
                  <form className="skip-form" onSubmit={(e) => { e.preventDefault(); handleSkip(workout); }}>
                    <input
                      type="text"
                      value={reason}
                      onChange={(e) => setReason(e.target.value)}
                      placeholder="Why? e.g. legs heavy after Sunday's hike"
                      autoFocus
                    />
                    <div className="skip-form-actions">
                      <button type="submit" className="btn-skip" disabled={busy}>
                        {busy ? 'Skipping…' : 'Skip'}
                      </button>
                      <button type="button" className="link-btn" onClick={closeMenus}>Cancel</button>
                    </div>
                    {error && <div className="skip-error">{error}</div>}
                  </form>
                )}
              </div>
              <div className="plan-item-status">
                {canAdjust && (
                  <button
                    className="adjust-btn"
                    onClick={() => (menuOpen ? closeMenus() : (closeMenus(), setMenuFor(workout.id)))}
                  >
                    Adjust ▾
                  </button>
                )}
                {workout.completed && <RouteIcon path={workout.route} title="Route of this run" />}
                {workout.completed && <span className="status-icon completed">✓</span>}
                {isSkipped && <span className="status-icon skipped" title={workout.skipped_reason || 'Skipped'}>⤼</span>}
                {isMissed && <span className="status-icon missed">✗</span>}
                {!workout.completed && !isMissed && !isSkipped && workout.workout_type !== 'rest' && (
                  <span className="status-icon pending">○</span>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

export default ThisWeekPlan;
