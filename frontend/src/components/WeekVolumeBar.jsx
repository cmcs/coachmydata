import './WeekVolumeBar.css';

// Run vs planned km for the plan's current week, under the Upcoming Workouts
// title. Planned km is every run session's distance, skipped ones included;
// run km is every Run and Treadmill activity since Monday (week_run_km). The
// chip compares the week's planned km with the average run over the previous
// four weeks (prev_4wk_run_km, the Volume card's "prev 4-week avg").

const NON_RUN_TYPES = ['rest', 'cross-train'];

function plannedKm(workouts, week) {
  return workouts
    .filter(w => w.week_number === week && !NON_RUN_TYPES.includes(w.workout_type))
    .reduce((sum, w) => sum + (w.distance_km || 0), 0);
}

function WeekVolumeBar({ activePlan }) {
  if (!activePlan?.workouts || !activePlan.plan?.start_date) return null;

  const start = new Date(activePlan.plan.start_date);
  start.setHours(0, 0, 0, 0);
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  // Whole days first, so a clock change inside the week can't shift it
  const days = Math.round((today - start) / (1000 * 60 * 60 * 24));
  const week = Math.floor(days / 7) + 1;

  const planned = plannedKm(activePlan.workouts, week);
  if (week < 1 || planned <= 0) return null;

  const run = activePlan.week_run_km ?? 0;
  const next = plannedKm(activePlan.workouts, week + 1);
  const avg = activePlan.prev_4wk_run_km;
  const change = avg > 0 ? Math.round(100 * (planned - avg) / avg) : null;
  const toGo = planned - run;

  return (
    <div className="week-volume">
      <div className="week-volume-top">
        <span>
          <span className="week-volume-run">{run.toFixed(1)}</span>
          <span className="week-volume-muted"> of </span>
          <b>{planned.toFixed(1)} km</b>
          <span className="week-volume-muted"> planned this week</span>
        </span>
        {change != null && (
          <span className="week-volume-trend"
                title={`Planned ${planned.toFixed(1)} km vs your previous 4-week average of ${avg.toFixed(1)} km`}>
            {change > 0 ? '▲' : change < 0 ? '▼' : '='} {Math.abs(change)}%
            <span className="week-volume-trend-label"> vs 4-wk avg</span>
          </span>
        )}
      </div>
      <div className="week-volume-track" role="progressbar" aria-valuemin={0}
           aria-valuemax={planned} aria-valuenow={run}
           aria-label={`${run.toFixed(1)} of ${planned.toFixed(1)} km planned this week`}>
        <div className="week-volume-fill" style={{ width: `${Math.min(100, 100 * run / planned)}%` }} />
      </div>
      {(toGo > 0 || next > 0) && (
        <div className="week-volume-foot">
          {[toGo > 0 && `${toGo.toFixed(1)} km to go`,
            next > 0 && `next week ${next.toFixed(1).replace(/\.0$/, '')} km planned`]
            .filter(Boolean).join(' · ')}
        </div>
      )}
    </div>
  );
}

export default WeekVolumeBar;
