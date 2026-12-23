import { useState } from 'react';

// WMO weather code groups, as Open-Meteo documents them
function conditionIcon(code) {
  if (code == null) return '🌡️';
  if (code <= 1) return '☀️';
  if (code === 2) return '⛅';
  if (code === 3) return '☁️';
  if (code === 45 || code === 48) return '🌫️';
  if (code >= 51 && code <= 57) return '🌦️';
  if ((code >= 61 && code <= 67) || (code >= 80 && code <= 82)) return '🌧️';
  if ((code >= 71 && code <= 77) || code === 85 || code === 86) return '🌨️';
  if (code >= 95) return '⛈️';
  return '🌡️';
}

const COMPASS = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'];
const compass = (deg) => (deg == null ? '' : COMPASS[Math.round(deg / 45) % 8]);
const round = (v) => (v == null ? '–' : Math.round(v));

// Arrow pointing the way the wind blows (it comes FROM `deg`)
function WindArrow({ deg, size = 22 }) {
  if (deg == null) return null;
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true">
      <g transform={`rotate(${deg + 180} 12 12)`}>
        <path d="M12 3 L17 16 L12 13 L7 16 Z" fill="#374151" />
      </g>
    </svg>
  );
}

// Three rows on one shared time axis (temperature, rain, wind): never two
// measures on one y-scale
function HourlyStrip({ hours }) {
  const [hover, setHover] = useState(null);
  const W = 520, pad = 28, colW = (W - 2 * pad) / hours.length;
  const x = (i) => pad + colW * (i + 0.5);

  const temps = hours.flatMap((h) => [h.temp_c, h.feels_c]).filter((v) => v != null);
  const lo = Math.min(...temps) - 1, hi = Math.max(...temps) + 1;
  const tY = (v) => 14 + (1 - (v - lo) / (hi - lo)) * 56;   // temperature row: y 14-70
  const maxRain = Math.max(1, ...hours.map((h) => h.precip_mm || 0));
  const rainBase = 112, rainH = 26;                           // rain row: y 86-112
  const windY = 136;                                          // wind row

  const line = (key) => hours
    .map((h, i) => (h[key] == null ? null : `${x(i)},${tY(h[key])}`)).filter(Boolean).join(' ');
  const during = hours.map((h, i) => (h.during ? i : null)).filter((i) => i != null);

  return (
    <div className="hourly-strip">
      <svg viewBox={`0 0 ${W} 182`} role="img" aria-label="Hourly weather across the activity">
        {during.length > 0 && (
          <rect x={pad + colW * during[0]} y={4} width={colW * during.length} height={150}
                rx={6} className="strip-during" />
        )}
        {during.length > 0 && (
          <text x={pad + colW * (during[0] + during.length / 2)} y={178} textAnchor="middle"
                className="strip-during-label">your activity</text>
        )}

        <text x={4} y={12} className="strip-row-label">°C</text>
        <polyline points={line('feels_c')} className="strip-feels" />
        <polyline points={line('temp_c')} className="strip-temp" />
        {hours.map((h, i) => (
          <g key={`t${i}`}>
            <circle cx={x(i)} cy={tY(h.temp_c)} r={4} className="strip-temp-dot" />
            {(i === 0 || i === hours.length - 1 || h.during) && (
              <text x={x(i)} y={tY(h.temp_c) - 8} textAnchor="middle" className="strip-value">
                {Math.round(h.temp_c)}°
              </text>
            )}
          </g>
        ))}

        <text x={4} y={rainBase - rainH + 8} className="strip-row-label">mm</text>
        <line x1={pad} x2={W - pad} y1={rainBase} y2={rainBase} className="strip-baseline" />
        {hours.map((h, i) => h.precip_mm > 0 && (
          <rect key={`r${i}`} x={x(i) - colW * 0.3} width={colW * 0.6}
                y={rainBase - (h.precip_mm / maxRain) * rainH} height={(h.precip_mm / maxRain) * rainH}
                rx={2} className="strip-rain" />
        ))}

        {hours.map((h, i) => (
          <g key={`w${i}`} transform={`translate(${x(i) - 9} ${windY - 9})`}>
            <WindArrow deg={h.wind_dir} size={18} />
          </g>
        ))}
        {hours.map((h, i) => (
          <text key={`l${i}`} x={x(i)} y={windY + 22} textAnchor="middle" className="strip-time">{h.label}</text>
        ))}

        {hours.map((h, i) => (
          <rect key={`h${i}`} x={pad + colW * i} y={0} width={colW} height={182} fill="transparent"
                onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}
                onClick={() => setHover(hover === i ? null : i)} />
        ))}
        {hover != null && (
          <line x1={x(hover)} x2={x(hover)} y1={4} y2={154} className="strip-crosshair" />
        )}
      </svg>
      <div className="strip-legend">
        <span><i className="key-temp" /> Temperature</span>
        <span><i className="key-feels" /> Feels like</span>
        <span><i className="key-rain" /> Rain</span>
        <span>Arrows: wind direction</span>
      </div>
      {hover != null && (
        <div className="strip-tooltip" style={{ left: `${(x(hover) / W) * 100}%` }}>
          <b>{hours[hover].label}</b>
          <span>{hours[hover].temp_c}°C, feels {hours[hover].feels_c}°C</span>
          <span>Rain {hours[hover].precip_mm ?? 0} mm · humidity {round(hours[hover].humidity)}%</span>
          <span>Wind {round(hours[hover].wind_kmh)} km/h {compass(hours[hover].wind_dir)}
            {hours[hover].gust_kmh != null && `, gusts ${round(hours[hover].gust_kmh)}`}</span>
        </div>
      )}
    </div>
  );
}

export default function ActivityWeather({ weather, garminWeather }) {
  const hours = weather.hours || [];
  const now = hours[weather.headline ?? -1];
  const temp = now ? now.temp_c : weather.temperature_c;
  const feels = now ? now.feels_c : weather.feels_like_c;
  const wind = now ? now.wind_kmh : weather.wind_speed_kmh;
  const dir = now ? now.wind_dir : weather.wind_direction_deg;
  const gust = now?.gust_kmh;
  const humidity = now ? now.humidity : weather.humidity_pct;
  const rain = hours.filter((h) => h.during).reduce((sum, h) => sum + (h.precip_mm || 0), 0);

  return (
    <section className="activity-weather">
      <div className="weather-now">
        <span className="weather-icon" aria-hidden="true">{conditionIcon(now ? now.code : weather.weather_code)}</span>
        <div>
          <div className="weather-temp">{round(temp)}°</div>
          <div className="weather-desc">
            {now?.during && `warmest while out · `}
            {weather.conditions || 'Weather'}{feels != null && ` · feels ${round(feels)}°`}
          </div>
          <div className="weather-chips">
            <span className="chip"><WindArrow deg={dir} size={14} /> {round(wind)} km/h {compass(dir)}
              {gust != null && ` · gusts ${round(gust)}`}</span>
            {humidity != null && <span className="chip">💧 {round(humidity)}%</span>}
            {hours.length > 0 && <span className="chip">☔ {rain.toFixed(1)} mm while out</span>}
          </div>
        </div>
      </div>
      {hours.length > 1 && <HourlyStrip hours={hours} />}
      <p className="weather-source">
        Weather data by <a href="https://open-meteo.com/" target="_blank" rel="noopener noreferrer">Open-Meteo.com</a>
        {' '}(<a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noopener noreferrer">CC BY 4.0</a>),
        hourly at the start point.
        {garminWeather && (
          <> Garmin's reading{garminWeather.station ? ` (${garminWeather.station})` : ''}:{' '}
            {round(garminWeather.temp_c)}°C, wind {round(garminWeather.wind_kmh)} km/h
            {garminWeather.conditions ? `, ${garminWeather.conditions.toLowerCase()}` : ''}.</>
        )}
      </p>
    </section>
  );
}
