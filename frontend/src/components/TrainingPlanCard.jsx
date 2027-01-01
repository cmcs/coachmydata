import { useEffect, useRef } from 'react';
import './TrainingPlanCard.css';

function TrainingPlanCard({ plan, onViewAll }) {
  const currentWeekRef = useRef(null);
  const dayNames = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

  useEffect(() => {
    // Scroll to current week when plan loads
    if (currentWeekRef.current) {
      currentWeekRef.current.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }, [plan]);

  if (!plan) return null;

  const groupWorkoutsByWeek = (workouts) => {
    const weeks = {};
    workouts.forEach(workout => {
      const weekNum = workout.week_number || 1;
      if (!weeks[weekNum]) {
        weeks[weekNum] = [];
      }
      weeks[weekNum].push(workout);
    });
    return weeks;
  };

  const getWeekVolume = (workouts) => {
    return workouts.reduce((total, w) => total + (w.distance_km || 0), 0);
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

  const getCurrentWeek = () => {
    if (!plan.plan.start_date) return 1;

    const startDate = new Date(plan.plan.start_date);
    const now = new Date();
    const diffTime = Math.abs(now - startDate);
    const diffDays = Math.ceil(diffTime / (1000 * 60 * 60 * 24));
    const weekNum = Math.ceil(diffDays / 7);

    return Math.max(1, Math.min(weekNum, plan.plan.total_weeks));
  };

  const weeks = groupWorkoutsByWeek(plan.workouts);
  const currentWeek = getCurrentWeek();
  const currentWeekWorkouts = weeks[currentWeek] || [];

  return (
    <div className="training-plan-card">
      <div className="plan-card-header">
        <div>
          <h3>{plan.plan.name}</h3>
          {plan.plan.description && (
            <p className="plan-description-short">{plan.plan.description}</p>
          )}
        </div>
        <button className="btn-view-all" onClick={onViewAll}>
          View Full Plan →
        </button>
      </div>

      {/* Current Week Expanded View */}
      {currentWeekWorkouts.length > 0 && (
        <div className="current-week-expanded">
          <div className="current-week-header">
            <h4>📅 Week {currentWeek} - This Week</h4>
          </div>
          <div className="current-week-workouts">
            {currentWeekWorkouts.sort((a, b) => a.day_of_week - b.day_of_week).map(workout => {
              const dayIndex = workout.day_of_week !== undefined ? workout.day_of_week : 0;
              // Clamp to valid range 0-6
              const validDayIndex = Math.min(Math.max(dayIndex, 0), 6);
              const fullDayNames = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
              const dayName = fullDayNames[validDayIndex];

              return (
                <div
                  key={workout.id}
                  className={`workout-expanded ${workout.workout_type} ${workout.completed ? 'completed' : ''} ${workout.skipped ? 'skipped' : ''}`}
                >
                  <div className="workout-expanded-header">
                    <div className="workout-expanded-left">
                      <span className="workout-icon-large">{getWorkoutIcon(workout.workout_type)}</span>
                      <div>
                        <div className="workout-day-large">{dayName}</div>
                        <div className="workout-type-large">{workout.workout_type.toUpperCase()}</div>
                      </div>
                    </div>
                  {workout.completed && <span className="completed-badge-large">✓ Completed</span>}
                  {workout.skipped && <span className="skipped-badge-large">⤼ Skipped</span>}
                </div>

                <div className="workout-expanded-body">
                  <div className="workout-description-large">{workout.description}</div>
                  {workout.skipped && workout.skipped_reason && (
                    <div className="workout-adjustment skip">{workout.skipped_reason}</div>
                  )}
                  {!workout.skipped && workout.adjustment_note && (
                    <div className="workout-adjustment">{workout.adjustment_note}</div>
                  )}

                  <div className="workout-details-row">
                    {workout.distance_km > 0 && (
                      <div className="workout-detail-large">
                        <span className="detail-icon">📏</span>
                        <span className="detail-label">Distance:</span>
                        <span className="detail-value">{workout.distance_km} km</span>
                      </div>
                    )}
                    {workout.target_pace && (
                      <div className="workout-detail-large">
                        <span className="detail-icon">⏱️</span>
                        <span className="detail-label">Pace:</span>
                        <span className="detail-value">{workout.target_pace}</span>
                      </div>
                    )}
                  </div>

                  {workout.intervals && (
                    <div className="intervals-detail">
                      <div className="intervals-header">🔥 Intervals:</div>
                      <div className="intervals-content">
                        {typeof workout.intervals === 'object' ? (
                          <>
                            {workout.intervals.reps && (
                              <div><strong>Reps:</strong> {workout.intervals.reps}</div>
                            )}
                            {workout.intervals.distance && (
                              <div><strong>Distance:</strong> {workout.intervals.distance}m</div>
                            )}
                            {workout.intervals.pace && (
                              <div><strong>Pace:</strong> {workout.intervals.pace}</div>
                            )}
                            {workout.intervals.rest && (
                              <div><strong>Recovery:</strong> {workout.intervals.rest}</div>
                            )}
                            {workout.intervals.sets && (
                              <div><strong>Sets:</strong> {workout.intervals.sets}</div>
                            )}
                            {workout.intervals.warmup_km && (
                              <div><strong>Warmup:</strong> {workout.intervals.warmup_km}km</div>
                            )}
                            {workout.intervals.cooldown_km && (
                              <div><strong>Cooldown:</strong> {workout.intervals.cooldown_km}km</div>
                            )}
                          </>
                        ) : (
                          <div>{JSON.stringify(workout.intervals)}</div>
                        )}
                      </div>
                    </div>
                  )}

                  {workout.notes && (
                    <div className="workout-notes">
                      <span className="notes-icon">💡</span>
                      {workout.notes}
                    </div>
                  )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* All Weeks Compact View */}
      <div className="weeks-section-header">
        <h4>All Weeks</h4>
      </div>
      <div className="weeks-scroll-container">
        {Object.entries(weeks)
          .sort(([a], [b]) => parseInt(a) - parseInt(b))
          .map(([weekNum, workouts]) => {
            const isCurrentWeek = parseInt(weekNum) === currentWeek;

            const weekVolume = getWeekVolume(workouts);

            return (
              <div
                key={weekNum}
                className={`week-mini ${isCurrentWeek ? 'current-week' : ''}`}
                ref={isCurrentWeek ? currentWeekRef : null}
              >
                <div className="week-mini-header">
                  <div className="week-header-left">
                    <span className="week-number">Week {weekNum}</span>
                    {isCurrentWeek && <span className="current-badge">Current</span>}
                  </div>
                  <span className="week-volume">{weekVolume.toFixed(1)} km</span>
                </div>
                <div className="week-mini-workouts">
                  {workouts.sort((a, b) => a.day_of_week - b.day_of_week).map(workout => {
                    const dayIndex = workout.day_of_week !== undefined ? workout.day_of_week : 0;
                    // Clamp to valid range 0-6
                    const validDayIndex = Math.min(Math.max(dayIndex, 0), 6);
                    const dayName = dayNames[validDayIndex];

                    return (
                      <div
                        key={workout.id}
                        className={`workout-mini ${workout.workout_type} ${workout.completed ? 'completed' : ''} ${workout.skipped ? 'skipped' : ''}`}
                        title={`${workout.description}${workout.target_pace ? '\nPace: ' + workout.target_pace : ''}`}
                      >
                        <div className="workout-mini-header">
                          <span className="workout-icon-mini">{getWorkoutIcon(workout.workout_type)}</span>
                          <span className="workout-day-mini">{dayName}</span>
                          {workout.completed && <span className="check-mini">✓</span>}
                          {workout.skipped && <span className="skip-mini">⤼</span>}
                        </div>
                      <div className="workout-type-mini">{workout.workout_type}</div>
                      {workout.distance_km > 0 && (
                        <div className="workout-distance-mini">{workout.distance_km}km</div>
                      )}
                      {workout.target_pace && workout.workout_type !== 'rest' && (
                        <div className="workout-pace-mini">{workout.target_pace}</div>
                      )}
                      </div>
                    );
                  })}
                </div>
              </div>
            );
          })}
      </div>
    </div>
  );
}

export default TrainingPlanCard;
