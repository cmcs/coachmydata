import { useState, useEffect } from 'react';
import { api } from '../api';
import './TrainingPlanView.css';

function TrainingPlanView({ isOpen, onClose, embedded = false }) {
  const [plans, setPlans] = useState([]);
  const [selectedPlan, setSelectedPlan] = useState(null);
  const [loading, setLoading] = useState(true);

  const dayNames = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];

  useEffect(() => {
    if (isOpen) {
      loadPlans();
    }
  }, [isOpen]);

  useEffect(() => {
    if (embedded) return;
    const handler = (e) => { if (e.key === 'Escape') { setSelectedPlan(null); onClose(); } };
    if (isOpen) document.addEventListener('keydown', handler);
    return () => document.removeEventListener('keydown', handler);
  }, [isOpen, onClose, embedded]);

  const loadPlans = async () => {
    setLoading(true);
    try {
      const data = await api.getTrainingPlans();
      setPlans(data.plans);
      // With only one active plan the list is a redundant click: open it directly
      const active = data.plans.filter(p => p.status === 'active');
      if (active.length === 1) {
        await loadPlanDetails(active[0].id);
      }
    } catch (err) {
      console.error('Failed to load plans:', err);
    } finally {
      setLoading(false);
    }
  };

  const loadPlanDetails = async (planId) => {
    try {
      const data = await api.getTrainingPlan(planId);
      setSelectedPlan(data);
    } catch (err) {
      console.error('Failed to load plan details:', err);
    }
  };

  const groupWorkoutsByWeek = (workouts) => {
    if (!workouts || !Array.isArray(workouts)) {
      return {};
    }

    const weeks = {};
    workouts.forEach(workout => {
      const weekNum = workout.week_number || workout.week || 1;
      if (!weeks[weekNum]) {
        weeks[weekNum] = [];
      }
      weeks[weekNum].push(workout);
    });
    return weeks;
  };

  const getWorkoutIcon = (type) => {
    const icons = {
      'easy': '🏃',
      'tempo': '⚡',
      'intervals': '🔥',
      'long': '🛣️',
      'rest': '😴',
      'cross-train': '🚴'
    };
    return icons[type] || '🏃';
  };

  if (!isOpen) return null;

  const today = new Date();
  today.setHours(0, 0, 0, 0);

  // Plan day N as a local date (day 0 is the plan's start date)
  const planDay = (n) => {
    if (!selectedPlan?.plan?.start_date) return null;
    const [y, m, d] = selectedPlan.plan.start_date.slice(0, 10).split('-').map(Number);
    return new Date(y, m - 1, d + n);
  };

  const months = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
  const formatDay = (d) => `${months[d.getMonth()]} ${d.getDate()}`;

  const getWeekRangeLabel = (weekNum) => {
    const start = planDay((weekNum - 1) * 7);
    return start ? `${formatDay(start)} – ${formatDay(planDay((weekNum - 1) * 7 + 6))}` : '';
  };

  // Days since the plan started; null before it starts or without a start date
  const daysIn = planDay(0) && today >= planDay(0)
    ? Math.round((today - planDay(0)) / 86400000)
    : null;
  const currentWeekNum = daysIn === null ? null : Math.floor(daysIn / 7) + 1;

  // A week is past once the day after its Sunday has started (local time)
  const isPastWeek = (weekNum) => currentWeekNum !== null && weekNum < currentWeekNum;

  // Rest and cross-training days carry a 0 km distance and an "n/a" pace
  const hasPace = (pace) => Boolean(pace) && String(pace).trim().toLowerCase() !== 'n/a';

  const sortedWeeks = selectedPlan
    ? Object.entries(groupWorkoutsByWeek(selectedPlan.workouts))
        .sort(([a], [b]) => parseInt(a) - parseInt(b))
    : [];
  const pastWeeks = sortedWeeks.filter(([weekNum]) => isPastWeek(parseInt(weekNum)));
  const upcomingWeeks = sortedWeeks.filter(([weekNum]) => !isPastWeek(parseInt(weekNum)));

  const renderWeek = ([weekNum, workouts]) => {
    const weekVolume = workouts.reduce((sum, w) => sum + (w.distance_km || 0), 0);
    const isCurrentWeek = parseInt(weekNum) === currentWeekNum;

    return (
      <div key={weekNum} className="week-block">
        <div className="week-block-header">
          <h4>Week {weekNum} <span className="week-date-inline">{getWeekRangeLabel(parseInt(weekNum))}</span></h4>
          {isCurrentWeek && <span className="week-current-badge">This week</span>}
          {weekVolume > 0 && (
            <span className="week-volume" title="Planned running distance this week">
              {weekVolume.toFixed(1)} km planned
            </span>
          )}
        </div>
        <div className="week-workouts">
        {workouts.sort((a, b) => (a.day_of_week || 0) - (b.day_of_week || 0)).map(workout => {
          const workoutType = workout.workout_type || workout.type || 'easy';
          const workoutDay = workout.day_of_week !== undefined ? workout.day_of_week : 0;
          const isToday = isCurrentWeek && workoutDay === daysIn % 7;
          const showDistance = workout.distance_km > 0;
          const showPace = hasPace(workout.target_pace);

          return (
            <div key={workout.id} className={`workout-card ${workoutType} ${workout.completed ? 'completed' : ''} ${workout.skipped ? 'skipped' : ''} ${isToday ? 'today' : ''}`}>
              <div className="workout-header">
                <span className="workout-icon">{getWorkoutIcon(workoutType)}</span>
                <span className="workout-day">{dayNames[workoutDay]}</span>
                {isToday && <span className="today-badge">Today</span>}
                {workout.completed && <span className="completed-badge">✓</span>}
                {workout.skipped && <span className="skipped-badge" title={workout.skipped_reason || ''}>⤼ Skipped</span>}
              </div>
              <div className="workout-type">{workoutType.toUpperCase()}</div>
              <div className="workout-description">{workout.description || 'No description'}</div>
              {workout.skipped && workout.skipped_reason && (
                <div className="workout-adjustment skip">{workout.skipped_reason}</div>
              )}
              {!workout.skipped && workout.adjustment_note && (
                <div className="workout-adjustment">{workout.adjustment_note}</div>
              )}
              {(showDistance || showPace) && (
                <div className="workout-details">
                  {showDistance && <span className="workout-detail">📏 {workout.distance_km} km</span>}
                  {showPace && <span className="workout-detail">⏱️ {workout.target_pace}</span>}
                </div>
              )}
            </div>
          );
        })}
        </div>
      </div>
    );
  };

  const body = (
        <div className="modal-body">
          {loading ? (
            <div className="loading-spinner">Loading plans...</div>
          ) : selectedPlan ? (
            // Show plan details
            <div className="plan-details">
              {plans.filter(p => p.status === 'active').length > 1 && (
                <button className="btn-back" onClick={() => setSelectedPlan(null)}>
                  ← Back to Plans
                </button>
              )}

              <div className="plan-header">
                <h3>{selectedPlan.plan.name}</h3>
                <span className={`plan-status ${selectedPlan.plan.status}`}>
                  {selectedPlan.plan.status}
                </span>
              </div>

              <div className="plan-meta">
                {selectedPlan.plan.phase_type && <span>{selectedPlan.plan.phase_type} phase</span>}
                <span>{selectedPlan.plan.total_weeks} weeks</span>
                {currentWeekNum !== null && currentWeekNum <= selectedPlan.plan.total_weeks && (
                  <span>Week {currentWeekNum} of {selectedPlan.plan.total_weeks}</span>
                )}
              </div>

              {(selectedPlan.plan.description || selectedPlan.plan.rationale) && (
                <details className="plan-definition">
                  <summary>Plan description &amp; rationale</summary>
                  {selectedPlan.plan.description && (
                    <div className="plan-description">
                      <strong>Description:</strong>
                      <p>{selectedPlan.plan.description}</p>
                    </div>
                  )}

                  {selectedPlan.plan.rationale && (
                    <div className="plan-rationale">
                      <strong>Why this plan:</strong>
                      <p>{selectedPlan.plan.rationale}</p>
                    </div>
                  )}
                </details>
              )}

              <div className="workouts-calendar">
                {pastWeeks.length > 0 && (
                  <details className="past-weeks">
                    <summary>
                      Past weeks ({pastWeeks.length === 1 ? `Week ${pastWeeks[0][0]}` : `Weeks ${pastWeeks[0][0]}–${pastWeeks[pastWeeks.length - 1][0]}`})
                    </summary>
                    {pastWeeks.map(renderWeek)}
                  </details>
                )}
                {upcomingWeeks.map(renderWeek)}
              </div>
            </div>
          ) : (
            // Show plans list (only active plans by default)
            <div className="plans-list">
              {plans.filter(p => p.status === 'active').length === 0 ? (
                <div className="empty-state">
                  <p>No active training plans.</p>
                  <p>Create a goal and generate a plan to get started!</p>
                </div>
              ) : (
                plans.filter(p => p.status === 'active').map(plan => (
                  <div key={plan.id} className="plan-card" onClick={() => loadPlanDetails(plan.id)}>
                    <div className="plan-card-header">
                      <h3>{plan.name}</h3>
                      <span className={`plan-status ${plan.status}`}>{plan.status}</span>
                    </div>
                    <div className="plan-card-details">
                      <div className="plan-detail">
                        <strong>Type:</strong> {plan.phase_type}
                      </div>
                      <div className="plan-detail">
                        <strong>Duration:</strong> {plan.total_weeks} weeks
                      </div>
                      <div className="plan-detail">
                        <strong>Progress:</strong> {plan.completed_count}/{plan.workout_count} workouts
                      </div>
                    </div>
                    {plan.description && (
                      <div className="plan-card-description">{plan.description}</div>
                    )}
                    <div className="plan-card-footer">
                      <span className="view-link">View Details →</span>
                    </div>
                  </div>
                ))
              )}
            </div>
          )}
        </div>
  );

  if (embedded) {
    return (
      <div className="training-plan-page">
        <div className="training-plan-page-header">
          <h2>📅 Training Plans</h2>
        </div>
        {body}
      </div>
    );
  }

  return (
    <div className="modal-overlay" onClick={() => {
      setSelectedPlan(null);
      onClose();
    }}>
      <div className="modal-content training-plan-modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h2>📅 Training Plans</h2>
          <button className="close-btn" onClick={() => {
            setSelectedPlan(null);
            onClose();
          }}>✕</button>
        </div>
        {body}
      </div>
    </div>
  );
}

export default TrainingPlanView;
