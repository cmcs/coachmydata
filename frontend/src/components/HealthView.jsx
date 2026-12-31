import { useEffect, useRef, useState } from 'react';
import { api } from '../api';
import './VolumeCharts.css';
import './HealthView.css';

// Overnight recovery over the last 7 days to 3 years, drawn as plain SVG like the
// Volume charts. Numbers only; what they mean is the coach's call, so each
// chart has an Ask link.

const COLOR = { hrv: '#667eea', hrvDot: '#A5B4FC', band: '#EEF2FF', bandEdge: '#C7D2FE',
                hr: '#E11D48', hrDot: '#FECDD3', resting: '#6B7280', grid: '#E5E7EB',
                sleep: '#0D9488', sleepDot: '#99F6E4',
                load: '#EA580C', loadBand: '#FFEDD5', loadBandEdge: '#FED7AA', chronic: '#6B7280',
                weight: '#7C3AED', weightDot: '#C4B5FD' };
const STATUS = { BALANCED: 'Balanced', UNBALANCED: 'Unbalanced', LOW: 'Low', POOR: 'Poor' };

const parseDay = (iso) => new Date(`${iso}T12:00:00`);
const shortDate = (iso) => parseDay(iso).toLocaleDateString('en-IE', { day: 'numeric', month: 'short' });
const monthLabel = (iso) => parseDay(iso).toLocaleDateString('en-IE', { month: 'short' });
const longDate = (iso) => parseDay(iso).toLocaleDateString('en-IE', { day: 'numeric', month: 'short', year: 'numeric' });

// The nightly charts' spans, shared by all four: [button, nights, "last …", "… average"].
// The page loads the longest once and cuts the rest from it, so switching is instant.
const TREND_SPANS = [['7d', 7, '7 days', '7-day'], ['30d', 30, '30 days', '30-day'],
                     ['1y', 365, '12 months', '12-month'], ['3y', 1095, '3 years', '3-year']];
const TREND_SPAN_KEY = 'healthTrendSpan';
const TREND_DAYS = Math.max(...TREND_SPANS.map(([, days]) => days));

// The x-axis for a span of `count` nights ending `nights`: ticks, and labels as
// [index, text]. A day each over a week, Mondays over a month, months over a
// year (named mid-month), and quarters over longer, with the year at January.
function nightTicks(nights) {
  const count = nights.length;
  const ticks = [], labels = [];
  nights.forEach((n, i) => {
    const d = parseDay(n.date);
    const day = d.getDate(), month = d.getMonth();
    if (count <= 10) {
      ticks.push(i);
      labels.push([i, d.toLocaleDateString('en-IE', { weekday: 'short', day: 'numeric' })]);
    } else if (count <= 62) {
      if (d.getDay() === 1) { ticks.push(i); labels.push([i, shortDate(n.date)]); }
    } else if (count <= 400) {
      if (day === 1) ticks.push(i);
      if (day === 15) labels.push([i, monthLabel(n.date)]);
    } else if (day === 1 && month % 3 === 0) {
      ticks.push(i);
      labels.push([i, month === 0 ? String(d.getFullYear()) : monthLabel(n.date)]);
    }
  });
  return { ticks, labels };
}

function average(nights, key) {
  const values = nights.map(n => n[key]).filter(v => v != null);
  return values.length ? Math.round(values.reduce((s, v) => s + v, 0) / values.length) : null;
}

// A reading for the value box: whole numbers, or a dash for a missing night
const val = (v) => v == null ? '—' : Math.round(v);

// The most recent night with a reading for `key`
const latest = (nights, key) => [...nights].reverse().find(n => n[key] != null);

// One path through a series, broken wherever a night has no value
function linePath(nights, key, x, y) {
  let d = '', open = false;
  nights.forEach((n, i) => {
    if (n[key] == null) { open = false; return; }
    d += `${open ? 'L' : 'M'}${x(i).toFixed(1)},${y(n[key]).toFixed(1)}`;
    open = true;
  });
  return d;
}

// Shaded range between two series, one polygon per unbroken run of nights
function bandPath(nights, lowKey, highKey, x, y) {
  const runs = [];
  let run = [];
  nights.forEach((n, i) => {
    if (n[lowKey] != null && n[highKey] != null) run.push(i);
    else if (run.length) { runs.push(run); run = []; }
  });
  if (run.length) runs.push(run);
  return runs.map(r => {
    const top = r.map(i => `${x(i).toFixed(1)},${y(nights[i][highKey]).toFixed(1)}`);
    const bottom = [...r].reverse().map(i => `${x(i).toFixed(1)},${y(nights[i][lowKey]).toFixed(1)}`);
    return `M${top.join('L')}L${bottom.join('L')}Z`;
  }).join('');
}

// Value box text: about this wide per character, in px of rendered text
const TIP_FONT = 12, TIP_CHAR = 0.6;

// A Date as YYYY-MM-DD in local time, the inverse of parseDay
const isoDay = (t) => {
  const dt = new Date(t);
  return `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, '0')}-${String(dt.getDate()).padStart(2, '0')}`;
};

// `wide` draws twice as wide at the same height, for a chart spanning the row.
// `hoverDate` is the day under the pointer on any of the charts (the weight
// chart included), so all of them mark the same day; `tip` lists what to show.
function NightlyChart({ nights, dots, line, extra, band, step, label, tip, hoverDate, onHover, spanText, wide = false }) {
  const svgRef = useRef(null);
  const found = hoverDate ? nights.findIndex(n => n.date === hoverDate) : -1;
  const hover = found >= 0 ? found : null;
  // Rendered px per viewBox unit, so the value box text stays a readable size
  const [scale, setScale] = useState(1);
  const w = wide ? 1240 : 620, h = 240, L = 34, R = 8, T = 12, B = 28;
  useEffect(() => {
    const el = svgRef.current;
    if (!el) return;
    const measure = () => setScale(el.getBoundingClientRect().width / w || 1);
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [w]);
  const keys = [dots?.key, line.key, extra?.key, band?.low, band?.high].filter(Boolean);
  const values = nights.flatMap(n => keys.map(k => n[k])).filter(v => v != null);
  if (!values.length) return <div className="vol-empty">No readings in the last {spanText}.</div>;
  // Every series here is a count, a rate or a score, never below 0
  const lo = Math.max(0, Math.floor((Math.min(...values) - 2) / step) * step);
  const hi = Math.ceil((Math.max(...values) + 2) / step) * step;
  const slot = (w - L - R) / Math.max(1, nights.length - 1);
  const x = (i) => L + i * slot;
  const y = (v) => T + (h - T - B) * (1 - (v - lo) / (hi - lo));
  // The ringed latest reading: the dots, or the line on a chart without dots
  const lastKey = dots?.key || line.key;
  const last = latest(nights, lastKey);
  const lastIndex = last ? nights.indexOf(last) : -1;
  const axis = nightTicks(nights);
  // Bigger dots when there are few nights, so a week isn't a few specks
  const dotR = nights.length <= 62 ? 3 : 1.6;

  const grid = [];
  for (let v = lo; v <= hi; v += step) {
    grid.push(
      <g key={v}>
        <line x1={L} x2={w - R} y1={y(v)} y2={y(v)} stroke={COLOR.grid} />
        <text x={L - 6} y={y(v) + 4} textAnchor="end" className="vol-axis">{v}</text>
      </g>
    );
  }

  const move = (e) => {
    const r = svgRef.current.getBoundingClientRect();
    const i = Math.round(((e.clientX - r.left) * (w / r.width) - L) / slot);
    onHover(nights[Math.max(0, Math.min(nights.length - 1, i))].date);
  };

  const marker = () => {
    const n = nights[hover];
    const hx = x(hover);
    const font = TIP_FONT / scale, pad = 6 / scale, lineH = font * 1.35;
    // A night the watch recorded nothing for (not worn, not synced yet)
    const empty = keys.every(k => n[k] == null);
    const lines = [shortDate(n.date), ...(empty ? ['no reading'] : tip(n))];
    const boxW = Math.max(...lines.map(t => t.length)) * font * TIP_CHAR + pad * 2;
    const boxH = lines.length * lineH + pad * 1.5;
    const boxX = hx + 10 + boxW > w - R ? hx - 10 - boxW : hx + 10;
    return (
      <g className="health-hover" pointerEvents="none">
        <line x1={hx} x2={hx} y1={T - 4} y2={h - B} stroke="#111827" strokeWidth={1 / scale} strokeDasharray="3 3" />
        {[[dots?.key, line.color], [line.key, line.color], [extra?.key, extra?.color]].map(([k, color]) =>
          k && n[k] != null && (
            <circle key={k} cx={hx} cy={y(n[k])} r={3.5} fill="#fff" stroke={color} strokeWidth="2" />
          ))}
        <rect x={boxX} y={T} width={boxW} height={boxH} rx={4 / scale} fill="#fff" stroke="#D1D5DB" strokeWidth={1 / scale} />
        {lines.map((t, j) => (
          <text key={j} x={boxX + pad} y={T + pad + font + j * lineH} fontSize={font}
                fontWeight={j === 0 ? 700 : 400} fill={j === 0 ? '#111827' : '#374151'}>{t}</text>
        ))}
      </g>
    );
  };

  return (
    <svg ref={svgRef} viewBox={`0 0 ${w} ${h}`} className="vol-svg health-svg" role="img" aria-label={label}
         onPointerMove={move} onPointerDown={move} onPointerLeave={() => onHover(null)}>
      {grid}
      {axis.ticks.map(i => (
        <line key={`t${i}`} x1={x(i)} x2={x(i)} y1={h - B} y2={h - B + 4} stroke={COLOR.grid} />
      ))}
      {/* A label too close to either end would be cut off */}
      {axis.labels.map(([i, text]) => {
        const anchor = x(i) < L + 14 ? 'start' : x(i) > w - R - 14 ? 'end' : 'middle';
        return <text key={`l${i}`} x={x(i)} y={h - 8} textAnchor={anchor} className="vol-axis">{text}</text>;
      })}
      {band && <path d={bandPath(nights, band.low, band.high, x, y)} fill={band.color || COLOR.band}
                     stroke={band.edge || COLOR.bandEdge} strokeWidth="0.5" />}
      {dots && nights.map((n, i) => n[dots.key] != null && (
        <circle key={n.date} cx={x(i)} cy={y(n[dots.key])} r={dotR} fill={dots.color} />
      ))}
      {extra && <path d={linePath(nights, extra.key, x, y)} fill="none" stroke={extra.color} strokeWidth="1.5" strokeDasharray="4 3" />}
      <path d={linePath(nights, line.key, x, y)} fill="none" stroke={line.color} strokeWidth="2" />
      {last && hover == null && <circle cx={x(lastIndex)} cy={y(last[lastKey])} r="4" fill="#fff" stroke={line.color} strokeWidth="2" />}
      {hover != null && nights[hover] && marker()}
    </svg>
  );
}

// Weigh-ins are sparse (weeks or months apart), so unlike NightlyChart this
// plots each one on a date axis over years, with the monthly average as a
// line that breaks wherever 3 or more months pass without a weigh-in.
// It follows the shared hover day: on a weigh-in day it shows the reading,
// otherwise an estimate read off the monthly-average line (straight between
// mid-month points), and "no estimate" where no line is drawn.
const WEIGHT_SPANS = [['1y', 1], ['5y', 5], ['All', null]];
const SPAN_KEY = 'healthWeightSpan';

const monthIndex = (ym) => Number(ym.slice(0, 4)) * 12 + Number(ym.slice(5, 7)) - 1;

function WeightChart({ data, years, asOf, hoverDate, onHover, wide = false }) {
  const svgRef = useRef(null);
  const [scale, setScale] = useState(1);
  const w = wide ? 1240 : 620, h = 240, L = 34, R = 8, T = 12, B = 28;
  useEffect(() => {
    const el = svgRef.current;
    if (!el) return;
    const measure = () => setScale(el.getBoundingClientRect().width / w || 1);
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [w]);

  const end = parseDay(asOf).getTime();
  const DAY = 86400000;
  const first = data.weigh_ins[0] ? parseDay(data.weigh_ins[0].date).getTime() : end - 365 * DAY;
  const start = years ? Math.max(first, end - years * 365.25 * DAY) : first;
  const points = data.weigh_ins.filter(p => parseDay(p.date).getTime() >= start);
  if (!points.length) return <div className="vol-empty">No weigh-ins in this period.</div>;
  // Each monthly average sits mid-month, so only months whose middle is on the chart
  const months = data.monthly.filter(m => parseDay(`${m.month}-15`).getTime() >= start);

  const kgs = points.map(p => p.kg);
  const lo = Math.floor(Math.min(...kgs) - 1), hi = Math.ceil(Math.max(...kgs) + 1);
  const step = hi - lo > 12 ? 4 : 2;
  const yLo = Math.floor(lo / step) * step, yHi = Math.ceil(hi / step) * step;
  const x = (t) => L + (w - L - R) * (t - start) / Math.max(DAY, end - start);
  const y = (v) => T + (h - T - B) * (1 - (v - yLo) / (yHi - yLo));

  // The line's segments: each joins two consecutive monthly averages
  // less than 3 months apart, exactly as drawn
  let d = '', prev = null;
  const segments = [];
  months.forEach(m => {
    const i = monthIndex(m.month);
    const t = parseDay(`${m.month}-15`).getTime();
    const join = prev != null && i - prev.i < 3;
    d += `${join ? 'L' : 'M'}${x(t).toFixed(1)},${y(m.kg).toFixed(1)}`;
    if (join) segments.push([prev.t, prev.kg, t, m.kg]);
    prev = { i, t, kg: m.kg };
  });
  const estimate = (t) => {
    const s = segments.find(([t0, , t1]) => t0 <= t && t <= t1);
    return s ? s[1] + (s[3] - s[1]) * (t - s[0]) / (s[2] - s[0]) : null;
  };

  // Axis labels: years over a long span, months over one year
  const ticks = [];
  const s0 = new Date(start), spanYears = (end - start) / (365.25 * DAY);
  if (spanYears > 1.5) {
    const every = spanYears > 8 ? 2 : 1;
    for (let yr = s0.getFullYear() + 1; yr <= new Date(end).getFullYear(); yr++) {
      if ((yr - s0.getFullYear()) % every === 0) ticks.push([new Date(yr, 0, 1).getTime(), String(yr)]);
    }
  } else {
    for (let dt = new Date(s0.getFullYear(), s0.getMonth() + 1, 1); dt.getTime() <= end; dt.setMonth(dt.getMonth() + 1)) {
      ticks.push([dt.getTime(), dt.toLocaleDateString('en-IE', { month: 'short' })]);
    }
  }

  const grid = [];
  for (let v = yLo; v <= yHi; v += step) {
    grid.push(
      <g key={v}>
        <line x1={L} x2={w - R} y1={y(v)} y2={y(v)} stroke={COLOR.grid} />
        <text x={L - 6} y={y(v) + 4} textAnchor="end" className="vol-axis">{v}</text>
      </g>
    );
  }

  // The day under the pointer, day by day like the nightly charts
  const move = (e) => {
    const r = svgRef.current.getBoundingClientRect();
    const px = (e.clientX - r.left) * (w / r.width);
    const t = start + (px - L) / (w - L - R) * Math.max(DAY, end - start);
    onHover(isoDay(Math.max(start, Math.min(end, t))));
  };

  const hoverT = hoverDate ? parseDay(hoverDate).getTime() : null;
  const onChart = hoverT != null && hoverT >= start - DAY / 2 && hoverT <= end + DAY / 2;

  const marker = () => {
    // The day's weigh-in (the last, if there were several), else the line's value
    const p = points.findLast(q => q.date === hoverDate);
    const kg = p ? p.kg : estimate(hoverT);
    const hx = x(hoverT);
    const font = TIP_FONT / scale, pad = 6 / scale, lineH = font * 1.35;
    const lines = [longDate(hoverDate),
      ...(p ? [`${p.kg.toFixed(1)} kg`, ...(p.body_fat_pct != null ? [`body fat ${p.body_fat_pct}%`] : [])]
        : kg != null ? [`≈ ${kg.toFixed(1)} kg (estimate)`] : ['no estimate'])];
    const boxW = Math.max(...lines.map(t => t.length)) * font * TIP_CHAR + pad * 2;
    const boxH = lines.length * lineH + pad * 1.5;
    const boxX = hx + 10 + boxW > w - R ? hx - 10 - boxW : hx + 10;
    return (
      <g className="health-hover" pointerEvents="none">
        <line x1={hx} x2={hx} y1={T - 4} y2={h - B} stroke="#111827" strokeWidth={1 / scale} strokeDasharray="3 3" />
        {kg != null && <circle cx={hx} cy={y(kg)} r={4.5} fill="#fff" stroke={COLOR.weight} strokeWidth="2" />}
        <rect x={boxX} y={T} width={boxW} height={boxH} rx={4 / scale} fill="#fff" stroke="#D1D5DB" strokeWidth={1 / scale} />
        {lines.map((t, j) => (
          <text key={j} x={boxX + pad} y={T + pad + font + j * lineH} fontSize={font}
                fontWeight={j === 0 ? 700 : 400} fill={j === 0 ? '#111827' : '#374151'}>{t}</text>
        ))}
      </g>
    );
  };

  const last = points[points.length - 1];
  return (
    <svg ref={svgRef} viewBox={`0 0 ${w} ${h}`} className="vol-svg health-svg" role="img"
         aria-label="Each weigh-in and the monthly average weight"
         onPointerMove={move} onPointerDown={move} onPointerLeave={() => onHover(null)}>
      {grid}
      {ticks.map(([t, text]) => (
        <g key={t}>
          <line x1={x(t)} x2={x(t)} y1={h - B} y2={h - B + 4} stroke={COLOR.grid} />
          <text x={x(t)} y={h - 8} textAnchor="middle" className="vol-axis">{text}</text>
        </g>
      ))}
      {points.map(p => (
        <circle key={p.date} cx={x(parseDay(p.date).getTime())} cy={y(p.kg)} r="2.5" fill={COLOR.weightDot} />
      ))}
      <path d={d} fill="none" stroke={COLOR.weight} strokeWidth="2" strokeLinejoin="round" />
      {!onChart && <circle cx={x(parseDay(last.date).getTime())} cy={y(last.kg)} r="4" fill="#fff" stroke={COLOR.weight} strokeWidth="2" />}
      {onChart && marker()}
    </svg>
  );
}

function loadSpan(key, spans, fallback) {
  try {
    const saved = localStorage.getItem(key);
    if (spans.some(([label]) => label === saved)) return saved;
  } catch { /* storage unavailable */ }
  return fallback;
}

function saveSpan(key, label) {
  try { localStorage.setItem(key, label); } catch { /* not persisted, still applies */ }
}

function SpanPicker({ spans, value, onChange, label }) {
  return (
    <div className="health-span" role="radiogroup" aria-label={label}>
      {spans.map(([text]) => (
        <button key={text} role="radio" aria-checked={value === text}
                className={value === text ? 'active' : ''} onClick={() => onChange(text)}>{text}</button>
      ))}
    </div>
  );
}

// Matches the CSS breakpoint where the charts sit two to a row
function useTwoColumns() {
  const query = '(min-width: 900px)';
  const [matches, setMatches] = useState(() => window.matchMedia(query).matches);
  useEffect(() => {
    const mq = window.matchMedia(query);
    const onChange = () => setMatches(mq.matches);
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);
  return matches;
}

function Legend({ items }) {
  return (
    <span className="vol-legend health-legend">
      {items.map(([text, color, kind]) => (
        <span key={text}><i className={`health-key-${kind}`} style={{ background: color, borderColor: color }} />{text}</span>
      ))}
    </span>
  );
}

function Tile({ icon, label, value, sub }) {
  return (
    <div className="health-card">
      <div className="health-card-icon">{icon}</div>
      <div className="health-card-content">
        <div className="health-card-label">{label}</div>
        <div className="health-card-value">{value}</div>
        {sub && <div className="health-card-sub">{sub}</div>}
      </div>
    </div>
  );
}

function HealthView({ todays_health, onOpenChat }) {
  const [trends, setTrends] = useState(null);
  const [error, setError] = useState(null);
  const twoColumns = useTwoColumns();
  // The day under the pointer (YYYY-MM-DD), shared so every chart marks it
  const [hoverDate, setHoverDate] = useState(null);
  const [weights, setWeights] = useState(null);
  const [span, setSpan] = useState(() => loadSpan(SPAN_KEY, WEIGHT_SPANS, '5y'));
  const [trendSpan, setTrendSpan] = useState(() => loadSpan(TREND_SPAN_KEY, TREND_SPANS, '1y'));

  useEffect(() => {
    let cancelled = false;
    api.getRecoveryTrends(TREND_DAYS)
      .then(d => { if (!cancelled) setTrends(d); })
      .catch(err => { if (!cancelled) setError(err.message || 'Could not load recovery trends'); });
    // The weight card just stays away if this fails; the rest of the page doesn't depend on it
    api.getWeightHistory()
      .then(d => { if (!cancelled) setWeights(d); })
      .catch(err => console.error('Failed to load weight history:', err));
    return () => { cancelled = true; };
  }, []);

  const chooseSpan = (label) => { setSpan(label); saveSpan(SPAN_KEY, label); };
  const chooseTrendSpan = (label) => { setTrendSpan(label); saveSpan(TREND_SPAN_KEY, label); };

  // Every night loaded (3 years) for the tiles and the last 7 nights; the
  // charts and their span averages use only the chosen span's nights
  const allNights = trends?.nights || [];
  const [, spanDays, spanText, spanAdj] = TREND_SPANS.find(([label]) => label === trendSpan);
  const nights = allNights.slice(-spanDays);
  // A first sync fetches 90 days: when most of the span is empty before the
  // first reading, say where the rest comes from
  const firstNight = nights.findIndex(n => n.hrv != null || n.sleep_hr != null || n.sleep_score != null || n.acute_load != null);
  const mostlyEmpty = firstNight > nights.length / 2;
  // Over a 7-day span the span average is the last 7 nights again, so it's left out
  const showSpanAvg = spanDays > 7;
  // The 7 nights up to the latest reading, so a few unsynced days don't empty it
  const end = allNights.findLastIndex(n => n.hrv != null || n.sleep_hr != null);
  const week = allNights.slice(Math.max(0, end - 6), end + 1);
  const lastHrv = latest(allNights, 'hrv');
  const lastSleepHr = latest(allNights, 'sleep_hr');
  const hrv7 = average(week, 'hrv'), hrvSpan = average(nights, 'hrv');
  const sleepHr7 = average(week, 'sleep_hr'), sleepHrSpan = average(nights, 'sleep_hr');
  const resting7 = average(week, 'resting_hr'), restingSpan = average(nights, 'resting_hr');
  const lastScore = latest(allNights, 'sleep_score');
  const score7 = average(week, 'sleep_score'), scoreSpan = average(nights, 'sleep_score');
  const lastLoad = latest(allNights, 'acute_load');
  const loadSpanAvg = average(nights, 'acute_load');
  const loadRatio = lastLoad?.chronic_load ? (lastLoad.acute_load / lastLoad.chronic_load).toFixed(1) : null;
  const loadVsRange = !lastLoad || lastLoad.load_low == null ? null
    : lastLoad.acute_load < lastLoad.load_low ? 'below the range'
    : lastLoad.acute_load > lastLoad.load_high ? 'above the range' : 'within the range';
  const lastWeigh = weights?.weigh_ins?.at(-1);
  const yearAgo = weights?.weigh_ins?.filter(p => p.date <= `${Number(trends?.as_of?.slice(0, 4)) - 1}${trends?.as_of?.slice(4)}`).at(-1);

  const card = (title, note, question, chart, control = null) => (
    <section className="vol-card">
      <header className="vol-card-head">
        <h3>{title}</h3>
        {control}
        {onOpenChat && <button className="vol-ask" onClick={() => onOpenChat(question)}>💬 Ask the coach</button>}
      </header>
      <p className="vol-note">{note}</p>
      {chart}
    </section>
  );

  const charts = () => {
    if (error) return <div className="vol-empty">{error}</div>;
    if (!trends) return <div className="vol-empty">Loading recovery trends…</div>;
    return (
      <>
      <div className="health-trend-bar">
        <SpanPicker spans={TREND_SPANS} value={trendSpan} onChange={chooseTrendSpan} label="Span of the nightly charts" />
      </div>
      {mostlyEmpty && (
        <p className="health-data-start">
          Your data here starts on {longDate(nights[firstNight].date)}. <strong>Full sync</strong>, in the menu at the
          top of the page, fetches the last 3 years from Garmin.
        </p>
      )}
      <div className="health-charts">
        {card(`HRV, last ${spanText}`,
          <>
            Overnight average HRV each night, Garmin's 7-day average, and your baseline range.
            {hrv7 != null && ` Last 7 nights ${hrv7} ms${showSpanAvg ? `; ${spanAdj} average ${hrvSpan} ms` : ''}.`}{' '}
            <Legend items={[['night', COLOR.hrvDot, 'dot'], ['7-day', COLOR.hrv, 'line'], ['baseline', COLOR.band, 'band']]} />
          </>,
          `My HRV has averaged ${hrv7 ?? '?'} ms over the last 7 nights`
            + (showSpanAvg ? ` against ${hrvSpan ?? '?'} ms over the last ${spanText}` : '') + '. '
            + `Looking at the trend over the last ${spanText} and my baseline, what is it telling you about my recovery and training?`,
          <NightlyChart nights={nights} step={10} hoverDate={hoverDate} onHover={setHoverDate} spanText={spanText}
                        tip={n => [`HRV ${val(n.hrv)} ms${n.hrv_status ? ` · ${STATUS[n.hrv_status] || n.hrv_status}` : ''}`,
                                   `7-day ${val(n.hrv_7d)}`,
                                   `baseline ${val(n.hrv_baseline_low)}–${val(n.hrv_baseline_high)}`]}
                        dots={{ key: 'hrv', color: COLOR.hrvDot }}
                        line={{ key: 'hrv_7d', color: COLOR.hrv }}
                        band={{ low: 'hrv_baseline_low', high: 'hrv_baseline_high' }}
                        label={`Overnight HRV each night for the last ${spanText}, with the 7-day average and baseline range`} />)}
        {card(`Overnight heart rate, last ${spanText}`,
          <>
            Average heart rate while asleep each night and its 7-day average, with resting HR (7-day) for comparison.
            {sleepHr7 != null && ` Last 7 nights ${sleepHr7} bpm asleep, ${resting7} resting${showSpanAvg ? `; ${spanAdj} average ${sleepHrSpan} and ${restingSpan}` : ''}.`}{' '}
            <Legend items={[['night', COLOR.hrDot, 'dot'], ['7-day asleep', COLOR.hr, 'line'], ['7-day resting', COLOR.resting, 'dash']]} />
          </>,
          `My overnight heart rate has averaged ${sleepHr7 ?? '?'} bpm over the last 7 nights`
            + (showSpanAvg ? ` against ${sleepHrSpan ?? '?'} bpm over the last ${spanText}` : '') + '. '
            + 'What does that, with my resting HR, say about my recovery?',
          <NightlyChart nights={nights} step={5} hoverDate={hoverDate} onHover={setHoverDate} spanText={spanText}
                        tip={n => [`asleep ${val(n.sleep_hr)} bpm · 7-day ${val(n.sleep_hr_7d)}`,
                                   `resting ${val(n.resting_hr)} bpm · 7-day ${val(n.resting_hr_7d)}`]}
                        dots={{ key: 'sleep_hr', color: COLOR.hrDot }}
                        line={{ key: 'sleep_hr_7d', color: COLOR.hr }}
                        extra={{ key: 'resting_hr_7d', color: COLOR.resting }}
                        label={`Average heart rate while asleep each night for the last ${spanText}, with 7-day averages of it and of resting heart rate`} />)}
        {card(`Sleep score, last ${spanText}`,
          <>
            Garmin's sleep score (0–100) each night and its 7-day average. Garmin calls 80+ good and 90+ excellent.
            {score7 != null && ` Last 7 nights ${score7}${showSpanAvg ? `; ${spanAdj} average ${scoreSpan}` : ''}.`}{' '}
            <Legend items={[['night', COLOR.sleepDot, 'dot'], ['7-day', COLOR.sleep, 'line']]} />
          </>,
          `My sleep score has averaged ${score7 ?? '?'} over the last 7 nights`
            + (showSpanAvg ? ` against ${scoreSpan ?? '?'} over the last ${spanText}` : '') + '. '
            + 'How is my sleep affecting my recovery and training, and is there anything in the pattern worth acting on?',
          <NightlyChart nights={nights} step={10} hoverDate={hoverDate} onHover={setHoverDate} spanText={spanText}
                        tip={n => [`score ${val(n.sleep_score)} · 7-day ${val(n.sleep_score_7d)}`]}
                        dots={{ key: 'sleep_score', color: COLOR.sleepDot }}
                        line={{ key: 'sleep_score_7d', color: COLOR.sleep }}
                        label={`Garmin sleep score each night for the last ${spanText}, with the 7-day average`} />)}
        {card(`Training load, last ${spanText}`,
          <>
            Garmin's acute load (the last 7 days, weighted) against chronic load (the last 4 weeks) and the optimal range Garmin sets from it.
            {lastLoad && ` Latest ${Math.round(lastLoad.acute_load)} acute, ${val(lastLoad.chronic_load)} chronic`}
            {loadRatio && `, ratio ${loadRatio}`}{loadVsRange && `, ${loadVsRange}`}{lastLoad && '.'}
            {showSpanAvg && loadSpanAvg != null && ` ${spanAdj[0].toUpperCase()}${spanAdj.slice(1)} average ${loadSpanAvg}.`}{' '}
            <Legend items={[['acute', COLOR.load, 'line'], ['chronic', COLOR.chronic, 'dash'], ['optimal range', COLOR.loadBand, 'band']]} />
          </>,
          `My acute training load is ${lastLoad ? Math.round(lastLoad.acute_load) : '?'} against a chronic load of `
            + `${lastLoad ? val(lastLoad.chronic_load) : '?'}${loadVsRange ? `, ${loadVsRange} Garmin sets` : ''}`
            + (showSpanAvg ? `, and has averaged ${loadSpanAvg ?? '?'} over the last ${spanText}` : '') + '. '
            + `Reading it alongside my HRV, overnight heart rate and sleep over the last ${spanText}, is my recovery following my training, or is something else going on?`,
          <NightlyChart nights={nights} step={200} hoverDate={hoverDate} onHover={setHoverDate} spanText={spanText}
                        tip={n => [`acute ${val(n.acute_load)} · chronic ${val(n.chronic_load)}`,
                                   ...(n.acute_load != null && n.chronic_load ? [`ratio ${(n.acute_load / n.chronic_load).toFixed(1)}`] : []),
                                   ...(n.load_low != null ? [`range ${val(n.load_low)}–${val(n.load_high)}`] : []),
                                   ...(n.load_status ? [n.load_status] : [])]}
                        line={{ key: 'acute_load', color: COLOR.load }}
                        extra={{ key: 'chronic_load', color: COLOR.chronic }}
                        band={{ low: 'load_low', high: 'load_high', color: COLOR.loadBand, edge: COLOR.loadBandEdge }}
                        label={`Garmin's acute and chronic training load each day for the last ${spanText}, with its optimal range`} />)}
        {weights?.weigh_ins?.length > 0 && card('Weight',
          <>
            Each weigh-in and the monthly average.
            {lastWeigh && ` Latest ${lastWeigh.kg.toFixed(1)} kg (${shortDate(lastWeigh.date)})`}
            {lastWeigh && yearAgo && `; a year before ${yearAgo.kg.toFixed(1)} kg (${longDate(yearAgo.date)})`}{lastWeigh && '.'}{' '}
            <Legend items={[['weigh-in', COLOR.weightDot, 'dot'], ['monthly average', COLOR.weight, 'line']]} />
          </>,
          `My latest weigh-in is ${lastWeigh ? `${lastWeigh.kg.toFixed(1)} kg` : '?'}`
            + `${yearAgo ? `, against ${yearAgo.kg.toFixed(1)} kg a year earlier` : ''}. `
            + 'How is my weight trending, and how does it bear on my running and my goals?',
          // The odd card out, so it spans the row when the charts are two to a row
          <WeightChart data={weights} asOf={trends.as_of} wide={twoColumns}
                       hoverDate={hoverDate} onHover={setHoverDate}
                       years={WEIGHT_SPANS.find(([label]) => label === span)[1]} />,
          <SpanPicker spans={WEIGHT_SPANS} value={span} onChange={chooseSpan} label="Weight chart span" />)}
      </div>
      </>
    );
  };

  return (
    <div className="health-view">
      <div className="health-header">
        <h2>❤️ Health & Recovery Metrics</h2>
      </div>

      <div className="health-grid">
        <Tile icon="💓" label="HRV (Last Night)"
              value={lastHrv ? `${lastHrv.hrv} ms` : '—'}
              sub={lastHrv && [STATUS[lastHrv.hrv_status] || lastHrv.hrv_status,
                               lastHrv.hrv_baseline_low != null && `baseline ${lastHrv.hrv_baseline_low}–${lastHrv.hrv_baseline_high}`,
                               lastHrv.date !== trends?.as_of && shortDate(lastHrv.date)]
                .filter(Boolean).join(' · ')} />
        <Tile icon="🌙" label="Overnight HR"
              value={lastSleepHr ? `${Math.round(lastSleepHr.sleep_hr)} bpm` : '—'}
              sub={lastSleepHr && [lastSleepHr.sleep_hr_7d != null && `7-day ${Math.round(lastSleepHr.sleep_hr_7d)}`,
                                   lastSleepHr.date !== trends?.as_of && shortDate(lastSleepHr.date)]
                .filter(Boolean).join(' · ')} />
        <Tile icon="❤️" label="Resting HR"
              value={todays_health.resting_hr ? `${todays_health.resting_hr} bpm` : '—'}
              sub={todays_health.avg_resting_hr_7d && `7-day ${todays_health.avg_resting_hr_7d}`} />
        <Tile icon="😴" label="Sleep (Last Night)"
              value={todays_health.sleep_hours ? `${todays_health.sleep_hours} hrs` : '—'}
              sub={[lastScore && `score ${lastScore.sleep_score}${lastScore.date !== trends?.as_of ? ` (${shortDate(lastScore.date)})` : ''}`,
                    todays_health.avg_sleep_hours_7d && `7-day ${todays_health.avg_sleep_hours_7d} hrs`]
                .filter(Boolean).join(' · ')} />
        <Tile icon="🔋" label="Body Battery" value={todays_health.body_battery || '—'} />
        <Tile icon="👣" label="Steps Today" value={todays_health.steps?.toLocaleString() || '—'} />
      </div>

      {charts()}
    </div>
  );
}

export default HealthView;
