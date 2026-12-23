import { useId } from 'react';
import './RouteIcon.css';

// Points closer than this (in the 100x100 box) count as the same place, so a
// loop gets one start marker instead of two overlapping ones.
const LOOP_GAP = 8;

// "M x yLx y..." from route_shape.py -> [[x, y], ...]
function parsePoints(path) {
  return path
    .slice(1)
    .split('L')
    .map((pair) => pair.trim().split(/\s+/).map(Number))
    .filter(([x, y]) => Number.isFinite(x) && Number.isFinite(y));
}

// Catmull-Rom through the points as cubic Béziers, so the simplified GPS
// track reads as a run rather than a chain of straight segments.
function smoothPath(points) {
  const f = (n) => n.toFixed(1);
  let d = `M${f(points[0][0])} ${f(points[0][1])}`;
  for (let i = 0; i < points.length - 1; i++) {
    const p0 = points[i - 1] || points[i];
    const [p1, p2] = [points[i], points[i + 1]];
    const p3 = points[i + 2] || p2;
    const c1 = [p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6];
    const c2 = [p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6];
    d += `C${f(c1[0])} ${f(c1[1])} ${f(c2[0])} ${f(c2[1])} ${f(p2[0])} ${f(p2[1])}`;
  }
  return d;
}

// A run's GPS track as a small outline with start and finish marked. `path` is
// an SVG path in a 100x100 box, built by the backend (route_shape.py); indoor
// runs have none.
function RouteIcon({ path, size = 44, title = 'Route' }) {
  const gradientId = useId();
  const points = path ? parsePoints(path) : [];
  if (points.length < 2) return null;
  const start = points[0];
  const end = points[points.length - 1];
  const isLoop = Math.hypot(end[0] - start[0], end[1] - start[1]) < LOOP_GAP;
  // The colour runs from the start to the furthest point out, so an
  // out-and-back (most runs) still shows which way it went.
  const far = points.reduce((best, p) =>
    Math.hypot(p[0] - start[0], p[1] - start[1]) > Math.hypot(best[0] - start[0], best[1] - start[1]) ? p : best);
  const d = smoothPath(points);

  return (
    <svg
      className="route-icon"
      width={size}
      height={size}
      viewBox="-6 -6 112 112"
      role="img"
      aria-label={title}
    >
      <title>{title}</title>
      <defs>
        <linearGradient id={gradientId} gradientUnits="userSpaceOnUse"
          x1={start[0]} y1={start[1]} x2={far[0]} y2={far[1]}>
          <stop offset="0" stopColor="#22c55e" />
          <stop offset="1" stopColor="#5a67d8" />
        </linearGradient>
      </defs>
      <path className="route-icon-halo" d={d} />
      <path className="route-icon-track" d={d} stroke={`url(#${gradientId})`} />
      {!isLoop && <circle className="route-icon-finish" cx={end[0]} cy={end[1]} r="6" />}
      <circle className="route-icon-start" cx={start[0]} cy={start[1]} r="7" />
    </svg>
  );
}

export default RouteIcon;
