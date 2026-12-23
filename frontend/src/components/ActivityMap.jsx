import { useEffect, useMemo, useRef, useState } from 'react';
import maplibregl from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';

// OpenFreeMap's Positron: light grey with sparse labels so the route stands
// out. Free, no key. (CARTO's light tiles, the same style, now need an API
// key: they came back stamped "API KEY REQUIRED" on 22 Nov 2026.)
const STYLE = 'https://tiles.openfreemap.org/styles/positron';

// Pace, diverging around this run's median pace, in the wind view's colours:
// faster than the median red, slower blue, about the median grey. An even
// easy run stays mostly grey and strides or surges stand out
const FAST = [229, 40, 36];    // #e52824, purer than the wind view's red: most stretches sit part way along
const SLOW = [24, 108, 230];   // #186ce6
const MEDIAN = [138, 138, 134]; // #8a8a86
// Stopped: pale, so it doesn't read as the median's grey
const STOPPED = '#D1D5DB';

// Wind, diverging: headwind red, tailwind blue, crosswind grey
const HEAD = [227, 73, 72];   // #e34948
const TAIL = [42, 120, 214];  // #2a78d6
const CROSS = [138, 138, 134]; // #8a8a86
const ROUTE = '#667eea';

// HR: Garmin's zones in Garmin Connect's zone colours, so the map reads the
// same as the watch and Connect. Below zone 1 is pale grey
const ZONE_COLOURS = ['#9E9E9E', '#2D8FE0', '#3FAE49', '#F5A623', '#E5484D'];
const BELOW_ZONES = '#D1D5DB';

export function hrZone(bpm, floors) {
  if (bpm == null || !floors) return null;
  let zone = 0;
  floors.forEach((floor, i) => { if (bpm >= floor) zone = i + 1; });
  return zone;
}

function mix(a, b, t) {
  return `rgb(${a.map((v, i) => Math.round(v + (b[i] - v) * t)).join(',')})`;
}

// A headwind component (km/h) as a colour, scaled to the strongest wind on
// this route so a calm day still shows which way was harder
export function windColour(component, strongest) {
  if (component == null || !strongest) return mix(CROSS, CROSS, 0);
  const t = Math.min(1, Math.abs(component) / strongest);
  return mix(CROSS, component > 0 ? HEAD : TAIL, t);
}

export function formatPace(secPerKm) {
  const s = Math.round(secPerKm);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')} /km`;
}

function percentile(sorted, p) {
  return sorted[Math.min(sorted.length - 1, Math.max(0, Math.round(p * (sorted.length - 1))))];
}

// Full red at FULL_COLOUR_SEC per km faster than the run's median pace, full
// blue that much slower. Fixed, not scaled to each run's extremes: that
// stretched an even easy run's ordinary wobble (hills, crossings) into
// speckles of full red and blue, while strides (minutes per km faster) and
// interval reps still go full red
const FULL_COLOUR_SEC = 60;

export function paceScale(pace) {
  const known = (pace || []).filter((p) => p != null).sort((a, b) => a - b);
  if (!known.length) return null;
  const median = percentile(known, 0.5);
  return { fast: median - FULL_COLOUR_SEC, median, slow: median + FULL_COLOUR_SEC };
}

export function paceColour(secPerKm, scale) {
  if (secPerKm == null || !scale) return STOPPED;
  // Square root: colour comes in quickly near the median, so a stretch 15 s/km
  // off is already half-coloured instead of a muddy grey-pink
  const t = Math.sqrt(Math.min(1, Math.abs(secPerKm - scale.median) / FULL_COLOUR_SEC));
  return mix(MEDIAN, secPerKm < scale.median ? FAST : SLOW, t);
}

function segments(route, mode, pace, hr, hrZones, wind, scale, strongest) {
  return {
    type: 'FeatureCollection',
    features: route.slice(1).map((point, i) => {
      let color = ROUTE;
      let label = null;
      if (mode === 'pace') {
        color = paceColour(pace[i], scale);
        label = pace[i] != null ? formatPace(pace[i]) : 'Stopped';
      } else if (mode === 'hr') {
        const zone = hrZone(hr[i], hrZones);
        color = zone == null ? STOPPED : zone === 0 ? BELOW_ZONES : ZONE_COLOURS[zone - 1];
        label = hr[i] != null ? `${hr[i]} bpm${zone ? ` · Z${zone}` : ''}` : null;
      } else if (mode === 'wind') {
        color = windColour(wind[i], strongest);
        label = wind[i] == null ? null
          : wind[i] > 0 ? `Headwind ${wind[i]} km/h`
          : wind[i] < 0 ? `Tailwind ${-wind[i]} km/h` : 'Crosswind';
      }
      return {
        type: 'Feature',
        properties: { color, label },
        geometry: { type: 'LineString', coordinates: [[route[i][1], route[i][0]], [point[1], point[0]]] },
      };
    }),
  };
}

export default function ActivityMap({ route, pace, hr, hrZones, wind }) {
  const container = useRef(null);
  const map = useRef(null);
  const scale = useMemo(() => paceScale(pace), [pace]);
  const strongest = wind ? Math.max(0, ...wind.filter((w) => w != null).map(Math.abs)) : 0;
  const hasHr = !!(hrZones && hr && hr.some((h) => h != null));
  const modes = [scale && 'pace', hasHr && 'hr', strongest > 0 && 'wind'].filter(Boolean);
  const [mode, setMode] = useState(modes[0] || 'plain');
  const data = useMemo(() => segments(route, mode, pace, hr, hrZones, wind, scale, strongest),
                       [route, mode, pace, hr, hrZones, wind, scale, strongest]);

  useEffect(() => {
    const lons = route.map((p) => p[1]);
    const lats = route.map((p) => p[0]);
    const m = new maplibregl.Map({
      container: container.current,
      style: STYLE,
      bounds: [[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]],
      fitBoundsOptions: { padding: 28 },
      scrollZoom: false,
      dragRotate: false,
      pitchWithRotate: false,
      // The map credit (OpenStreetMap etc.) shows in full; MapLibre folds it
      // into an (i) button only on maps 640 px wide or less
      attributionControl: { customAttribution: '<a href="https://maplibre.org/" target="_blank">MapLibre</a>' },
    });
    m.touchZoomRotate.disableRotation();
    m.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-left');
    const popup = new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: 8 });

    m.on('load', () => {
      m.addSource('route', { type: 'geojson', data });
      // A white casing under the line keeps it clear of the map beneath
      m.addLayer({ id: 'route-casing', type: 'line', source: 'route',
                   layout: { 'line-cap': 'round', 'line-join': 'round' },
                   paint: { 'line-color': '#ffffff', 'line-width': 8 } });
      m.addLayer({ id: 'route', type: 'line', source: 'route',
                   layout: { 'line-cap': 'round', 'line-join': 'round' },
                   paint: { 'line-color': ['get', 'color'], 'line-width': 5 } });
      const ends = (point, fill, label) => ({
        type: 'Feature', properties: { fill, label },
        geometry: { type: 'Point', coordinates: [point[1], point[0]] },
      });
      m.addSource('ends', { type: 'geojson', data: { type: 'FeatureCollection', features: [
        ends(route[0], '#10B981', 'Start'), ends(route[route.length - 1], '#111827', 'Finish'),
      ] } });
      m.addLayer({ id: 'ends', type: 'circle', source: 'ends',
                   paint: { 'circle-radius': 7, 'circle-color': ['get', 'fill'],
                            'circle-stroke-color': '#ffffff', 'circle-stroke-width': 2 } });
    });

    for (const layer of ['route', 'ends']) {
      m.on('mousemove', layer, (e) => {
        const label = e.features[0]?.properties?.label;
        if (!label || label === 'null') return;
        m.getCanvas().style.cursor = 'pointer';
        popup.setLngLat(e.lngLat).setText(label).addTo(m);
      });
      m.on('mouseleave', layer, () => {
        m.getCanvas().style.cursor = '';
        popup.remove();
      });
    }
    map.current = m;
    return () => { popup.remove(); m.remove(); map.current = null; };
    // The map is built once per route; colour changes go through setData below
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [route]);

  useEffect(() => {
    const source = map.current?.getSource('route');
    if (source) source.setData(data);
  }, [data]);

  return (
    <div className="activity-map">
      <div ref={container} className="activity-map-canvas" />
      {modes.length > 1 && (
        <div className="map-mode" role="group" aria-label="Colour the route by">
          {modes.map((m) => (
            <button key={m} type="button" className={mode === m ? 'on' : ''}
                    aria-pressed={mode === m} onClick={() => setMode(m)}>
              {{ pace: 'Pace', hr: 'HR', wind: 'Wind' }[m]}
            </button>
          ))}
        </div>
      )}
      {mode === 'pace' && scale && (
        <div className="map-legend" aria-label="Route colour: pace">
          <span>Slower</span>
          <span className="map-legend-bar pace" />
          <span>Faster</span>
          <small>{formatPace(scale.slow).replace(' /km', '')} · {formatPace(scale.median).replace(' /km', '')} · {formatPace(scale.fast)}</small>
        </div>
      )}
      {mode === 'hr' && (
        <div className="map-legend" aria-label="Route colour: heart rate zone">
          {ZONE_COLOURS.map((c, i) => (
            <span key={i} className="zone-key" title={`Zone ${i + 1}: from ${hrZones[i]} bpm`}>
              <span className="zone-swatch" style={{ background: c }} />Z{i + 1}
              <small>{hrZones[i]}</small>
            </span>
          ))}
        </div>
      )}
      {mode === 'wind' && (
        <div className="map-legend" aria-label="Route colour: wind along the route">
          <span>Headwind</span>
          <span className="map-legend-bar wind" />
          <span>Tailwind</span>
          <small>up to {Math.round(strongest)} km/h</small>
        </div>
      )}
    </div>
  );
}
