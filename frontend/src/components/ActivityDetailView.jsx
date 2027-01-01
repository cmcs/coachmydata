import { useState, useEffect, lazy, Suspense } from 'react';
import { api } from '../api';
import ActivityWeather from './ActivityWeather';
import ShoePicker from './ShoePicker';
import './ActivityDetailView.css';

// MapLibre is large: load it only when an activity with a route is opened
const ActivityMap = lazy(() => import('./ActivityMap'));

const MODEL_NAMES = {
  'claude-sonnet-5-6': 'Sonnet 5.6',
  'claude-opus-5-6': 'Opus 5.6',
  'claude-sonnet-5-5': 'Sonnet 5.5',
  'claude-opus-5-5': 'Opus 5.5',
  'claude-fable-5-2': 'Fable 5.2',
  'claude-haiku-4-5': 'Haiku 4.5',
};
const modelName = (id) => MODEL_NAMES[id] || id;

function duration(seconds) {
  if (!seconds) return '–';
  const s = Math.round(seconds), h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
  const sec = String(s % 60).padStart(2, '0');
  return h ? `${h}:${String(m).padStart(2, '0')}:${sec}` : `${m}:${sec}`;
}

const pace = (secPerKm) => (secPerKm ? `${Math.floor(secPerKm / 60)}:${String(secPerKm % 60).padStart(2, '0')} /km` : null);
const ON_FOOT = /run|walk|hik/;

function when(startLocal) {
  const d = new Date(String(startLocal).replace(' ', 'T'));
  return `${d.toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' })}`
    + ` · ${d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })}`;
}

function Stats({ summary }) {
  const items = [
    summary.distance_km && ['Distance', `${summary.distance_km} km`],
    ['Time', duration(summary.duration_seconds)],
    ON_FOOT.test(summary.type || '') && pace(summary.pace_sec_per_km) && ['Avg pace', pace(summary.pace_sec_per_km)],
    summary.average_hr && ['Avg HR', Math.round(summary.average_hr)],
    summary.elevation_gain != null && summary.distance_km && ['Ascent', `+${Math.round(summary.elevation_gain)} m`],
  ].filter(Boolean);
  return (
    <div className="activity-stats">
      {items.map(([label, value]) => (
        <div key={label}><b>{value}</b>{label}</div>
      ))}
    </div>
  );
}

function ReportBody({ report }) {
  return (
    <>
      <section className="summary-card">
        <p className="summary-text">{report.summary}</p>
      </section>

      <div className="cards-grid">
        <section className="card went-well-card">
          <h3 className="card-title">✓ What Went Well</h3>
          {report.went_well && report.went_well.length > 0 ? (
            <ul className="coaching-list">
              {report.went_well.map((item, i) => (
                <li key={i}>{item}</li>
              ))}
            </ul>
          ) : (
            <p className="no-items">No items</p>
          )}
        </section>

        <section className="card improvements-card">
          <h3 className="card-title">→ Areas for Improvement</h3>
          {report.improvements && report.improvements.length > 0 ? (
            <ul className="coaching-list">
              {report.improvements.map((item, i) => (
                <li key={i}>{item}</li>
              ))}
            </ul>
          ) : (
            <p className="no-items">No items</p>
          )}
        </section>
      </div>

      {report.critical_errors && report.critical_errors.length > 0 && (
        <section className="card errors-card">
          <h3 className="card-title">⚠️ Critical Errors</h3>
          <ul className="coaching-list error-list">
            {report.critical_errors.map((item, i) => (
              <li key={i}>{item}</li>
            ))}
          </ul>
        </section>
      )}

      {report.metric_analysis && (
        <section className="card metrics-card">
          <details className="metric-analysis-section">
            <summary className="card-title">📊 Detailed Metric Analysis</summary>
            <div className="metric-analysis-content">
              {report.metric_analysis.strength && (
                <div className="metric-subsection">
                  <h4>Sets and Progress</h4>
                  <p>{report.metric_analysis.strength}</p>
                </div>
              )}

              {report.metric_analysis.pacing && (
                <div className="metric-subsection">
                  <h4>Pacing</h4>
                  <p>{report.metric_analysis.pacing}</p>
                </div>
              )}

              {report.metric_analysis.hr_zones && (
                <div className="metric-subsection">
                  <h4>Heart Rate</h4>
                  <p>{report.metric_analysis.hr_zones}</p>
                </div>
              )}

              {report.metric_analysis.dynamics && (
                <div className="metric-subsection">
                  <h4>Running Dynamics</h4>
                  <p>{report.metric_analysis.dynamics}</p>
                </div>
              )}
            </div>
          </details>
        </section>
      )}

      {report.activity_intent && (
        <div className="activity-intent-footer">
          <small>📌 {report.activity_intent}</small>
        </div>
      )}

      {report.weather_source && (
        <p className="weather-credit">
          Weather data by <a href="https://open-meteo.com/" target="_blank" rel="noopener noreferrer">Open-Meteo.com</a>
          {' '}(<a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noopener noreferrer">CC BY 4.0</a>)
        </p>
      )}
    </>
  );
}

function ActivityDetailView({ activityId, onClose, onShoeChanged }) {
  const [detail, setDetail] = useState(null);
  const [error, setError] = useState(null);
  const [shoes, setShoes] = useState([]);
  const [report, setReport] = useState(null);
  const [analysing, setAnalysing] = useState(false);
  const [reportError, setReportError] = useState(null);

  const load = async () => {
    try {
      setError(null);
      setDetail(null);
      const data = await api.getActivityDetail(activityId);
      setDetail(data);
      setReport(data.report);
      if (data.shoe) api.getShoes().then(r => setShoes(r.shoes)).catch(() => {});
    } catch (err) {
      setError(err.message);
    }
  };

  useEffect(() => {
    load();
  }, [activityId]);

  // A paid model call: only when asked, and saved so reopening shows it
  const analyse = async () => {
    try {
      setAnalysing(true);
      setReportError(null);
      setReport(await api.createActivityCoachingReport(activityId));
    } catch (err) {
      setReportError(err.message);
    } finally {
      setAnalysing(false);
    }
  };

  const summary = detail?.summary;

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-content activity-detail" onClick={(e) => e.stopPropagation()}>
        <button className="modal-close-btn" onClick={onClose}>✕</button>

        {!detail && !error && (
          <div className="loading-state">
            <div className="loading-spinner"></div>
            <p>Loading activity...</p>
          </div>
        )}

        {error && (
          <div className="error-state">
            <p className="error-message">⚠️ {error}</p>
            <button onClick={load} className="retry-btn">Retry</button>
          </div>
        )}

        {detail && (
          <div className="report-content">
            <header className="activity-head">
              <h2 className="report-title">{summary.name}</h2>
              <p className="activity-when">{when(summary.start_time_local)} · {(summary.type || '').replace(/_/g, ' ')}</p>
            </header>
            <Stats summary={summary} />
            {detail.shoe && (
              <div className="activity-shoe">
                <span>Shoe</span>
                <ShoePicker
                  activityId={activityId}
                  shoe={detail.shoe}
                  shoes={shoes}
                  onChanged={(id, shoe) => {
                    setDetail(prev => ({ ...prev, shoe }));
                    onShoeChanged?.(id, shoe);
                  }}
                />
              </div>
            )}

            {detail.route && (
              <Suspense fallback={<div className="activity-map"><div className="activity-map-canvas" /></div>}>
                <ActivityMap route={detail.route} pace={detail.pace} hr={detail.hr}
                             hrZones={detail.hr_zones} wind={detail.wind} />
              </Suspense>
            )}
            {detail.weather && <ActivityWeather weather={detail.weather} garminWeather={detail.garmin_weather} />}

            {report ? (
              <section className="coaching-section">
                <div className="coaching-head">
                  <h3>Coaching analysis</h3>
                  <span className="coaching-meta">
                    {report.model && modelName(report.model)}
                    {report.created_at && ` · ${new Date(report.created_at + 'Z').toLocaleDateString()}`}
                  </span>
                  <button className="analyse-btn secondary" onClick={analyse} disabled={analysing}>
                    {analysing ? 'Analysing…' : 'Regenerate'}
                  </button>
                </div>
                {reportError && <p className="error-message">⚠️ {reportError}</p>}
                <ReportBody report={report} />
              </section>
            ) : (
              <section className="analyse-prompt">
                <div>
                  <b>Coaching analysis</b>
                  <p>Pacing, heart rate and the conditions on the day, from the coach. Saved once made.</p>
                  {reportError && <p className="error-message">⚠️ {reportError}</p>}
                </div>
                <button className="analyse-btn" onClick={analyse} disabled={analysing}>
                  {analysing ? 'Analysing…' : 'Analyse this activity'}
                </button>
              </section>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

export default ActivityDetailView;
