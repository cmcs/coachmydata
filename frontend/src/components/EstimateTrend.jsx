import { useEffect, useRef, useState } from 'react';
import './EstimateTrend.css';

// The trend marker beside a PB tile's Est: time (garmin_router._race_prediction_trends):
// green ▼ when Garmin's estimate got faster over 28 days, red ▲ when slower,
// grey ▬ under 0.5%. Hovering (or tapping, on a phone) opens the last 6 months:
// a line of the daily estimate and the change over 28 days, 3 and 6 months.

const ARROWS = { faster: '▼', slower: '▲', flat: '▬' };
const POPOVER_WIDTH = 280;

export function formatDelta(seconds) {
  const abs = Math.abs(seconds);
  if (abs === 0) return '0s';
  const sign = seconds < 0 ? '−' : '+';
  if (abs < 60) return `${sign}${abs}s`;
  const m = Math.floor(abs / 60);
  return `${sign}${m}:${String(abs % 60).padStart(2, '0')}`;
}

function formatTime(seconds) {
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = String(seconds % 60).padStart(2, '0');
  return h ? `${h}:${String(m).padStart(2, '0')}:${s}` : `${m}:${s}`;
}

function formatDate(iso, withYear = false) {
  return new Date(`${iso}T00:00:00`).toLocaleDateString(undefined, {
    day: 'numeric', month: 'short', ...(withYear ? { year: 'numeric' } : {}),
  });
}

const W = 248;
const H = 96;
const PAD = { top: 8, right: 8, bottom: 18, left: 44 };

// Up is slower, matching the ▲ marker
function HistoryChart({ history }) {
  const [hover, setHover] = useState(null);
  if (history.length < 2) return null;

  const times = history.map(([d]) => new Date(`${d}T00:00:00`).getTime());
  const values = history.map(([, v]) => v);
  const t0 = times[0];
  const t1 = times[times.length - 1];
  let lo = Math.min(...values);
  let hi = Math.max(...values);
  if (hi === lo) { lo -= 5; hi += 5; }
  const x = (t) => PAD.left + ((t - t0) / (t1 - t0 || 1)) * (W - PAD.left - PAD.right);
  const y = (v) => PAD.top + (1 - (v - lo) / (hi - lo)) * (H - PAD.top - PAD.bottom);

  const path = history.map((_, i) => `${i ? 'L' : 'M'}${x(times[i]).toFixed(1)},${y(values[i]).toFixed(1)}`).join('');

  const onMove = (e) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const px = ((e.clientX - rect.left) / rect.width) * W;
    let best = 0;
    for (let i = 1; i < times.length; i++) {
      if (Math.abs(x(times[i]) - px) < Math.abs(x(times[best]) - px)) best = i;
    }
    setHover(best);
  };

  const shown = hover ?? history.length - 1;

  return (
    <div className="est-chart">
      <div className="est-chart-readout">
        <span>{formatDate(history[shown][0], true)}</span>
        <strong>{formatTime(values[shown])}</strong>
      </div>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        width="100%"
        role="img"
        aria-label={`Estimate from ${formatTime(values[0])} on ${formatDate(history[0][0])} to ${formatTime(values[values.length - 1])} on ${formatDate(history[history.length - 1][0])}`}
        onPointerMove={onMove}
        onPointerLeave={() => setHover(null)}
      >
        {[hi, lo].map((v) => (
          <g key={v}>
            <line className="est-grid" x1={PAD.left} x2={W - PAD.right} y1={y(v)} y2={y(v)} />
            <text className="est-axis" x={PAD.left - 6} y={y(v)} dy="0.35em" textAnchor="end">{formatTime(v)}</text>
          </g>
        ))}
        <text className="est-axis" x={PAD.left} y={H - 4}>{formatDate(history[0][0])}</text>
        <text className="est-axis" x={W - PAD.right} y={H - 4} textAnchor="end">{formatDate(history[history.length - 1][0])}</text>
        <path className="est-line" d={path} />
        {hover !== null && (
          <line className="est-crosshair" x1={x(times[hover])} x2={x(times[hover])} y1={PAD.top} y2={H - PAD.bottom} />
        )}
        <circle className="est-dot" cx={x(times[shown])} cy={y(values[shown])} r="4" />
        <rect x={PAD.left} y={0} width={W - PAD.left - PAD.right} height={H} fill="transparent" />
      </svg>
    </div>
  );
}

function EstimateTrend({ trend }) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState(null);
  const wrapRef = useRef(null);
  const markerRef = useRef(null);
  const closeTimer = useRef(null);
  const pointerType = useRef('mouse');

  const place = () => {
    const r = markerRef.current?.getBoundingClientRect();
    if (!r) return;
    const width = Math.min(POPOVER_WIDTH, window.innerWidth - 16);
    const left = Math.max(8, Math.min(r.left + r.width / 2 - width / 2, window.innerWidth - width - 8));
    setPos({ left, top: r.bottom + 6, width });
  };

  const show = () => {
    clearTimeout(closeTimer.current);
    place();
    setOpen(true);
  };
  const hideSoon = () => {
    clearTimeout(closeTimer.current);
    closeTimer.current = setTimeout(() => setOpen(false), 150);
  };

  // A tap elsewhere or a scroll closes it (the popover is fixed to where the marker was)
  useEffect(() => {
    if (!open) return undefined;
    const onDown = (e) => { if (!wrapRef.current?.contains(e.target)) setOpen(false); };
    const onScroll = () => setOpen(false);
    document.addEventListener('pointerdown', onDown);
    window.addEventListener('scroll', onScroll, true);
    return () => {
      document.removeEventListener('pointerdown', onDown);
      window.removeEventListener('scroll', onScroll, true);
    };
  }, [open]);

  useEffect(() => () => clearTimeout(closeTimer.current), []);

  if (!trend) return null;

  const mouseOnly = (fn) => (e) => { if (e.pointerType === 'mouse') fn(); };

  return (
    <span
      className="pr-trend-wrap"
      ref={wrapRef}
      onPointerEnter={mouseOnly(show)}
      onPointerLeave={mouseOnly(hideSoon)}
    >
      <button
        type="button"
        ref={markerRef}
        className={`pr-trend ${trend.direction}`}
        aria-expanded={open}
        aria-label={`${formatDelta(trend.delta_s)} since ${formatDate(trend.since)}, ${trend.direction}. Show the last 6 months`}
        onPointerDown={(e) => { pointerType.current = e.pointerType; }}
        onClick={() => {
          if (pointerType.current === 'mouse') return;
          if (open) setOpen(false); else show();
        }}
      >
        {ARROWS[trend.direction]} {formatDelta(trend.delta_s)}
      </button>
      {open && pos && (
        <div className="est-popover" role="dialog" style={{ left: pos.left, top: pos.top, width: pos.width }}>
          <div className="est-popover-title">Garmin's estimate, last 6 months</div>
          <HistoryChart history={trend.history || []} />
          <table className="est-changes">
            <tbody>
              {(trend.changes || []).map((c) => (
                <tr key={c.label}>
                  <th scope="row">{c.label}</th>
                  <td className={`est-change ${c.direction}`}>{ARROWS[c.direction]} {formatDelta(c.delta_s)}</td>
                  <td className="est-pct">{c.pct > 0 ? '+' : ''}{c.pct}%</td>
                  <td className="est-since">since {formatDate(c.since)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="est-popover-note">Up is slower. Under 0.5% counts as no change.</div>
        </div>
      )}
    </span>
  );
}

export default EstimateTrend;
