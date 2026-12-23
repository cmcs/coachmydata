import { useEffect, useState } from 'react';
import { api } from '../api';
import { previousFourWeekAverage, ytdChange, hoursMinutes, METRICS, WEEKLY_QUESTIONS } from './VolumeCharts';
import './VolumeCharts.css';

// Dashboard summary of running (or, for a rower, rowing) volume; tapping it
// opens Activities → Volume. Loads on its own after the dashboard, and hides
// itself if that fails.
function VolumeCard({ sport = 'running', onOpenChat, onOpenVolume }) {
  const [data, setData] = useState(null);

  useEffect(() => {
    let cancelled = false;
    api.getVolume(sport)
      .then(d => { if (!cancelled) setData(d); })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [sport]);

  if (!data) return null;

  const metric = METRICS[sport];
  const rowing = sport === 'rowing';
  const weeks = data.weeks.slice(-12);
  const current = weeks[weeks.length - 1];
  const year = data.as_of.slice(0, 4);
  const change = ytdChange(data);
  const max = Math.max(...weeks.map(metric.total), rowing ? 0.5 : 1);
  const amount = (v) => rowing ? hoursMinutes(v) : `${v.toFixed(1)} km`;
  const waterKm = rowing ? Math.round(data.ytd_water_km[year] || 0) : 0;

  const ask = (e) => {
    e.stopPropagation();
    onOpenChat?.(WEEKLY_QUESTIONS[sport]);
  };

  return (
    <div className="summary-card vol-summary" role="button" tabIndex={0} onClick={onOpenVolume}
         onKeyDown={(e) => { if (e.key === 'Enter') onOpenVolume?.(); }}>
      <div className="vol-card-head">
        <h3>{rowing ? '🚣 Rowing volume' : '📈 Volume'}</h3>
        {onOpenChat && <button className="vol-ask" onClick={ask}>💬 Ask the coach</button>}
      </div>
      <div className="vol-summary-stats">
        <div>
          <div className="vol-summary-value">{rowing ? hoursMinutes(current.hours) : `${current.km} km`}</div>
          <div className="vol-summary-label">this week</div>
        </div>
        <div>
          <div className="vol-summary-value">{amount(previousFourWeekAverage(data.weeks, metric.total))}</div>
          <div className="vol-summary-label">prev 4-week avg</div>
        </div>
        <div>
          <div className="vol-summary-value">{Math.round(data.ytd[year] || 0).toLocaleString('en-IE')}{rowing && ' h'}</div>
          <div className="vol-summary-label">
            {rowing ? `in ${year}` : `km in ${year}`}
            {change != null && <> · <span className={change < 0 ? 'vol-down' : 'vol-up'}>{change > 0 ? '+' : ''}{change}%</span></>}
            {rowing && waterKm > 0 && <> · {waterKm.toLocaleString('en-IE')} km on the water</>}
          </div>
        </div>
      </div>
      <svg viewBox="0 0 360 48" className="vol-svg vol-spark"
           aria-label={`${rowing ? 'Rowing hours' : 'Running km'} per week, last 12 weeks`}>
        {weeks.map((w, i) => {
          const last = i === weeks.length - 1;
          const total = metric.total(w);
          // A week off still gets a stub, so it reads as zero rather than a gap
          if (!total) return <rect key={w.start} x={i * 30 + 2} y={46} width="26" height={2} rx="1" fill="#D1D5DB" />;
          // At least 2px tall, so a short week still shows
          const scale = Math.max(46 * total / max, 2) / total;
          let base = 0;
          return metric.segments.map(seg => {
            const h = w[seg.key] * scale;
            const bar = h > 0 && (
              <rect key={`${w.start}-${seg.key}`} x={i * 30 + 2} y={48 - base - h} width="26" height={h}
                    rx={metric.segments.length > 1 ? 1 : 2} fill={last ? seg.partial : seg.color} />
            );
            base += h;
            return bar;
          });
        })}
      </svg>
      <div className="vol-summary-foot">
        Last 12 weeks{rowing && ' · water and erg'} · tap for the full view
      </div>
    </div>
  );
}

export default VolumeCard;
