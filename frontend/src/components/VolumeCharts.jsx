import { useEffect, useState } from 'react';
import { api } from '../api';
import './VolumeCharts.css';

// Running and rowing volume charts, drawn as plain SVG like RouteIcon. They
// show numbers only; what the numbers mean is the coach's call, so each one
// has an Ask link.

const COLOR = { run: '#667eea', partial: '#A5B4FC', avg: '#111827', grid: '#E5E7EB', axis: '#6B7280',
                plan: '#ECFDF5', planEdge: '#A7F3D0', planText: '#047857',
                water: '#0891B2', waterPartial: '#A5F3FC' };
// Newest year first: this year, last year, then older years fading out
const YEAR_COLORS = ['#667eea', '#D97706', '#9CA3AF', '#D1D5DB'];
const MONTHS = ['J', 'F', 'M', 'A', 'M', 'J', 'J', 'A', 'S', 'O', 'N', 'D'];

const parseDay = (iso) => new Date(`${iso}T12:00:00`);
const shortDate = (iso) => parseDay(iso).toLocaleDateString('en-IE', { day: 'numeric', month: 'short' });
const km = (v) => Math.round(v).toLocaleString('en-IE');
const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;

// 3.52 -> '3h 31m', 0.75 -> '45m'
export function hoursMinutes(hours) {
  const total = Math.round(hours * 60);
  const h = Math.floor(total / 60), m = total % 60;
  return h ? `${h}h ${String(m).padStart(2, '0')}m` : `${m}m`;
}

// What each sport's volume is measured in. Rowing is time, not distance: erg
// distance from a watch that isn't paired to the erg is a guess.
export const METRICS = {
  running: {
    unit: 'km',
    total: (w) => w.km,
    // Bars per week, stacked bottom to top
    segments: [{ key: 'km', color: COLOR.run, partial: COLOR.partial }],
    barLabel: (v) => Math.round(v),
    weekTitle: (w) => `${w.km} km, ${plural(w.runs, 'run')}`,
    axis: (v) => v,
    yearTotal: (v) => km(v),
    weekStep: 20, monthStep: 100,
    ytdStep: (max) => max > 1500 ? 500 : 250, ytdRound: 500,
    phrase: (v) => `${km(v)} km`,
  },
  rowing: {
    unit: 'h',
    total: (w) => w.hours,
    segments: [{ key: 'water_hours', label: 'water', color: COLOR.water, partial: COLOR.waterPartial },
               { key: 'erg_hours', label: 'erg', color: COLOR.run, partial: COLOR.partial }],
    barLabel: (v) => v ? v.toFixed(1) : '0',
    weekTitle: (w) => `${hoursMinutes(w.hours)} (water ${hoursMinutes(w.water_hours)}`
      + `${w.water_km ? `, ${w.water_km} km` : ''}; erg ${hoursMinutes(w.erg_hours)}), ${plural(w.sessions, 'session')}`,
    axis: (v) => `${v}h`,
    yearTotal: (v) => `${Math.round(v)} h`,
    weekStep: 2, monthStep: 5,
    ytdStep: (max) => max > 100 ? 50 : 25, ytdRound: 25,
    phrase: (v) => `${Math.round(v)} hours`,
  },
};

// Label positions nudged apart so lines ending close together stay readable
function spreadLabels(ys, gap) {
  const order = ys.map((y, i) => [y, i]).sort((a, b) => a[0] - b[0]);
  for (let k = 1; k < order.length; k++) {
    order[k][0] = Math.max(order[k][0], order[k - 1][0] + gap);
  }
  const out = [];
  order.forEach(([y, i]) => { out[i] = y; });
  return out;
}

function niceMax(value, step) {
  return Math.max(step, Math.ceil(value / step) * step);
}

function Gridlines({ max, step, y, left, right, format = (v) => v }) {
  const lines = [];
  for (let v = 0; v <= max; v += step) {
    lines.push(
      <g key={v}>
        <line x1={left} x2={right} y1={y(v)} y2={y(v)} stroke={COLOR.grid} />
        <text x={left - 6} y={y(v) + 4} textAnchor="end" className="vol-axis">{format(v)}</text>
      </g>
    );
  }
  return lines;
}

// Previous 4 full weeks, so a part-done current week doesn't drag it down
export function previousFourWeekAverage(weeks, total = METRICS.running.total) {
  const prev = weeks.slice(-5, -1);
  return prev.length ? prev.reduce((sum, w) => sum + total(w), 0) / prev.length : 0;
}

// This year's year-to-date against the same date last year, as a % change
export function ytdChange(data) {
  const year = data.as_of.slice(0, 4);
  const now = data.ytd[year];
  const before = data.ytd[String(Number(year) - 1)];
  if (now == null || !before) return null;
  return Math.round(((now - before) / before) * 100);
}

export function WeeklyChart({ weeks, plan, metric = METRICS.running }) {
  const w = 620, h = 240, L = 34, R = 8, T = 16, B = 28;
  const max = niceMax(Math.max(...weeks.map(metric.total)), metric.weekStep);
  const slot = (w - L - R) / weeks.length;
  const x = (i) => L + i * slot;
  const y = (v) => T + (h - T - B) * (1 - v / max);

  // Rolling 4-week average, from the 4th week on so every point is a full average
  const avg = weeks.map((_, i) => i < 3 ? null
    : weeks.slice(i - 3, i + 1).reduce((s, k) => s + metric.total(k), 0) / 4);
  const avgPath = avg.map((v, i) => v == null ? '' : `${i === 3 ? 'M' : 'L'}${x(i) + slot / 2},${y(v)}`).join('');

  const inPlan = (k) => plan && k.start >= plan.start && k.start <= plan.end;
  const planFirst = weeks.findIndex(inPlan);
  const planLast = weeks.map(inPlan).lastIndexOf(true);

  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="vol-svg" role="img"
         aria-label={`${metric === METRICS.rowing ? 'Rowing hours' : 'Running km'} per week for the last ${weeks.length} weeks`}>
      <Gridlines max={max} step={metric.weekStep} y={y} left={L} right={w - R} format={metric.axis} />
      {planFirst >= 0 && (
        <g>
          <rect x={x(planFirst)} y={T - 8} width={x(planLast + 1) - x(planFirst)} height={h - T - B + 8}
                rx="6" fill={COLOR.plan} stroke={COLOR.planEdge} />
          <text x={x(planFirst) + 4} y={T + 2} className="vol-plan-label">plan</text>
        </g>
      )}
      {weeks.map((k, i) => {
        const current = i === weeks.length - 1;
        const total = metric.total(k);
        let base = 0;
        return (
          <g key={k.start}>
            <title>{`Week of ${shortDate(k.start)}: ${metric.weekTitle(k)}${current ? ' (so far)' : ''}`}</title>
            {metric.segments.map(seg => {
              const v = k[seg.key];
              const top = base + v;
              const bar = v > 0 && (
                <rect key={seg.key} x={x(i) + 3} y={y(top)} width={slot - 6} height={y(base) - y(top)}
                      rx={metric.segments.length > 1 ? 1 : 3} fill={current ? seg.partial : seg.color} />
              );
              base = top;
              return bar;
            })}
            <text x={x(i) + slot / 2} y={y(total) - 4} textAnchor="middle" className="vol-value">{metric.barLabel(total)}</text>
            {i % 3 === 0 && (
              <text x={x(i) + slot / 2} y={h - 8} textAnchor="middle" className="vol-axis">{shortDate(k.start)}</text>
            )}
          </g>
        );
      })}
      <path d={avgPath} fill="none" stroke={COLOR.avg} strokeWidth="2" />
    </svg>
  );
}

// Colour key for a stacked weekly chart; nothing for a single series
export function SegmentLegend({ metric }) {
  if (metric.segments.length < 2) return null;
  return (
    <span className="vol-legend">
      {metric.segments.map(seg => (
        <span key={seg.key}><i style={{ background: seg.color }} />{seg.label}</span>
      ))}
    </span>
  );
}

export function MonthlyChart({ months, asOf, metric = METRICS.running }) {
  const w = 620, h = 240, L = 34, R = 92, T = 12, B = 28;
  const years = Object.keys(months).sort().reverse();
  const values = years.flatMap(yr => months[yr].filter(v => v != null));
  const max = niceMax(Math.max(...values, 0), metric.monthStep);
  const x = (m) => L + m * ((w - L - R) / 11);
  const y = (v) => T + (h - T - B) * (1 - v / max);
  const currentMonth = Number(asOf.slice(5, 7)) - 1;

  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="vol-svg" role="img"
         aria-label={`${metric === METRICS.rowing ? 'Rowing hours' : 'Running km'} per month, one line per year`}>
      <Gridlines max={max} step={metric.monthStep} y={y} left={L} right={w - R} format={metric.axis} />
      {MONTHS.map((m, i) => <text key={i} x={x(i)} y={h - 8} textAnchor="middle" className="vol-axis">{m}</text>)}
      {[...years].reverse().map(yr => {
        const color = YEAR_COLORS[Math.min(years.indexOf(yr), YEAR_COLORS.length - 1)];
        const current = yr === years[0];
        const pts = months[yr].map((v, i) => v == null ? null : [x(i), y(v)]);
        // The current month is still in progress: draw its segment dotted
        const solidEnd = current ? currentMonth - 1 : 11;
        let solid = '';
        pts.forEach((p, i) => {
          if (!p || i > solidEnd) return;
          solid += `${pts[i - 1] ? 'L' : 'M'}${p.join(',')}`;
        });
        const last = current ? pts[currentMonth] : [...pts].reverse().find(Boolean);
        return (
          <g key={yr}>
            <path d={solid} fill="none" stroke={color} strokeWidth={current ? 3 : 2} />
            {current && pts[currentMonth] && pts[currentMonth - 1] && (
              <path d={`M${pts[currentMonth - 1].join(',')}L${pts[currentMonth].join(',')}`}
                    fill="none" stroke={color} strokeWidth="3" strokeDasharray="2 4" />
            )}
            {current && last && <circle cx={last[0]} cy={last[1]} r="4" fill="#fff" stroke={color} strokeWidth="2" />}
            {last && (
              <text x={last[0] + 8} y={last[1] + 4} fill={color} className="vol-year">
                {current ? `${yr} so far` : yr}
              </text>
            )}
          </g>
        );
      })}
    </svg>
  );
}

export function YtdChart({ months, ytd, asOf, metric = METRICS.running }) {
  const w = 620, h = 240, L = 44, R = 92, T = 30, B = 28;
  const years = Object.keys(ytd).sort().reverse();
  const today = parseDay(asOf);
  const daysInMonth = new Date(today.getFullYear(), today.getMonth() + 1, 0).getDate();
  const nowX = today.getMonth() + today.getDate() / daysInMonth;   // in months since 1 Jan

  const series = years.map(yr => {
    let total = 0;
    const pts = [[0, 0]];
    months[yr].forEach((v, i) => {
      if (v == null) return;
      total += v;
      pts.push([yr === years[0] && i === today.getMonth() ? nowX : i + 1, total]);
    });
    return { yr, pts, total };
  });
  const max = niceMax(Math.max(...series.map(s => s.total), 0), metric.ytdRound);
  const x = (m) => L + m * ((w - L - R) / 12);
  const y = (v) => T + (h - T - B) * (1 - v / max);
  const step = metric.ytdStep(max);
  const labelY = spreadLabels(series.map(({ pts }) => y(pts[pts.length - 1][1]) + 4), 18);

  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="vol-svg" role="img"
         aria-label={`Cumulative ${metric === METRICS.rowing ? 'rowing hours' : 'running km'} through the year, one line per year`}>
      <Gridlines max={max} step={step} y={y} left={L} right={w - R}
                 format={metric === METRICS.running ? km : metric.axis} />
      {MONTHS.map((m, i) => <text key={i} x={x(i + 0.5)} y={h - 8} textAnchor="middle" className="vol-axis">{m}</text>)}
      <line x1={x(nowX)} x2={x(nowX)} y1={T - 6} y2={h - B} stroke={COLOR.avg} strokeDasharray="3 3" />
      <text x={x(nowX)} y={T - 12} textAnchor="middle" className="vol-marker">{shortDate(asOf)}</text>
      {[...series].reverse().map(({ yr, pts, total }) => {
        const i = years.indexOf(yr);
        const color = YEAR_COLORS[Math.min(i, YEAR_COLORS.length - 1)];
        const last = pts[pts.length - 1];
        return (
          <g key={yr}>
            <path d={pts.map((p, j) => `${j ? 'L' : 'M'}${x(p[0])},${y(p[1])}`).join('')}
                  fill="none" stroke={color} strokeWidth={i === 0 ? 3 : 2} />
            <text x={x(last[0]) + 6} y={labelY[i]} fill={color} className="vol-year">
              {yr} · {metric.yearTotal(total)}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

// Per-sport wording for Activities → Volume
const VIEW_TEXT = {
  running: {
    weeklyNote: 'Running km per Monday–Sunday week. The line is the 4-week average; this week (lighter) is still in progress.',
    monthlyNote: 'Running km per calendar month, one line per year. This month is dotted until it ends.',
    monthlyQuestion: 'How does my monthly running volume this year compare with previous years, and what does that pattern mean for my goal?',
    ytdNote: (data) => `Running km since 1 January. By ${shortDate(data.as_of)}: ${Object.keys(data.ytd).sort().reverse()
      .map(yr => `${yr} ${km(data.ytd[yr])}`).join(' · ')} km.`,
    footnote: "Running only, treadmill and trail included. Walks, hikes and rowing aren't counted.",
  },
  rowing: {
    weeklyNote: 'Rowing hours per Monday–Sunday week, on the water and on the erg. The line is the 4-week average; this week (lighter) is still in progress.',
    monthlyNote: 'Rowing hours per calendar month, one line per year. This month is dotted until it ends.',
    monthlyQuestion: 'How does my monthly rowing volume this year compare with previous years, and what does that pattern mean for my rowing?',
    ytdNote: (data) => `Rowing hours since 1 January. By ${shortDate(data.as_of)}: ${Object.keys(data.ytd).sort().reverse()
      .map(yr => `${yr} ${Math.round(data.ytd[yr])} h, ${km(data.ytd_water_km[yr] || 0)} km on the water`).join(' · ')}.`,
    footnote: "Erg and on-the-water rowing, as session time with rests included. Erg distance isn't measured (the watch isn't paired to the erg), so only on-water km is shown.",
  },
};

export const WEEKLY_QUESTIONS = {
  running: 'Looking at my weekly running volume over the last 16 weeks, how is my build going, and what should the next couple of weeks look like?',
  rowing: 'Looking at my weekly rowing over the last 16 weeks, on the water and on the erg, how is my training going, and what should the next couple of weeks look like?',
};
export const WEEKLY_QUESTION = WEEKLY_QUESTIONS.running;

export function ytdQuestion(data, sport) {
  const metric = METRICS[sport];
  const year = data.as_of.slice(0, 4);
  const change = ytdChange(data);
  const what = `${metric.phrase(data.ytd[year] || 0)} of ${sport === 'rowing' ? 'rowing' : 'running'} this year`;
  return change == null
    ? `I'm at ${what}. How does that fit what I'm training for?`
    : `I'm at ${what}, ${Math.abs(change)}% ${change < 0 ? 'behind' : 'ahead of'} the same date last year. Does that matter for what I'm training for?`;
}

// Activities → Volume. Rowers can switch between their rowing and running.
function VolumeView({ onOpenChat, primarySport }) {
  const sports = primarySport === 'rowing' ? ['rowing', 'running'] : ['running'];
  const [sport, setSport] = useState(sports[0]);
  // Kept with the sport they're for, so a switch never draws one sport's
  // numbers with the other's scales while the new ones load
  const [loaded, setLoaded] = useState({ sport: null, data: null, error: null });

  useEffect(() => {
    let cancelled = false;
    api.getVolume(sport)
      .then(d => { if (!cancelled) setLoaded({ sport, data: d, error: null }); })
      .catch(err => { if (!cancelled) setLoaded({ sport, data: null, error: err.message || 'Could not load volume' }); });
    return () => { cancelled = true; };
  }, [sport]);
  const { data, error } = loaded.sport === sport ? loaded : { data: null, error: null };

  const metric = METRICS[sport];
  const text = VIEW_TEXT[sport];

  const switcher = sports.length > 1 && (
    <div className="vol-sports" role="tablist">
      {sports.map(s => (
        <button key={s} role="tab" aria-selected={s === sport}
                className={`vol-sport ${s === sport ? 'active' : ''}`} onClick={() => setSport(s)}>
          {s === 'rowing' ? '🚣 Rowing' : '🏃 Running'}
        </button>
      ))}
    </div>
  );

  const body = () => {
    if (error) return <div className="vol-empty">{error}</div>;
    if (!data) return <div className="vol-empty">Loading volume…</div>;

    const card = (title, note, question, chart) => (
      <section className="vol-card">
        <header className="vol-card-head">
          <h3>{title}</h3>
          {onOpenChat && <button className="vol-ask" onClick={() => onOpenChat(question)}>💬 Ask the coach</button>}
        </header>
        <p className="vol-note">{note}</p>
        {chart}
      </section>
    );

    return (
      <div className="vol-view">
        {card('Weekly, last 16 weeks',
          <>{text.weeklyNote} <SegmentLegend metric={metric} /></>,
          WEEKLY_QUESTIONS[sport],
          <WeeklyChart weeks={data.weeks} plan={data.plan} metric={metric} />)}
        {card('Monthly, year against year',
          text.monthlyNote,
          text.monthlyQuestion,
          <MonthlyChart months={data.months} asOf={data.as_of} metric={metric} />)}
        {card('Year to date',
          text.ytdNote(data),
          ytdQuestion(data, sport),
          <YtdChart months={data.months} ytd={data.ytd} asOf={data.as_of} metric={metric} />)}
        <p className="vol-footnote">{text.footnote}</p>
      </div>
    );
  };

  return (
    <>
      {switcher}
      {body()}
    </>
  );
}

export default VolumeView;
