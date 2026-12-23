import { useState, useEffect } from 'react';
import { api } from '../api';

// Settings → AI usage: the month's estimated AI cost by feature, and what it
// produced, from GET /api/ai-usage. Admins see every user; others themselves.

const MODE_LABELS = { free: 'Free', standard: 'Standard', premium: 'Premium', ultra: 'Ultra' };
const ORDER = ['chat', 'plan', 'goal_check', 'optional_session', 'food', 'workout_feedback', 'activity_report', 'exercise_guide', 'untagged'];
const LABELS = {
  chat: 'Coach chat', plan: 'Plan builds', goal_check: 'Goal checks',
  optional_session: 'Optional sessions', food: 'Food estimates',
  workout_feedback: 'Workout feedback', activity_report: 'Activity reports',
  exercise_guide: 'Exercise how-tos', untagged: 'Other',
};

const thisMonth = () => new Date().toISOString().slice(0, 7);

function shiftMonth(month, by) {
  const [y, m] = month.split('-').map(Number);
  const d = new Date(Date.UTC(y, m - 1 + by, 1));
  return d.toISOString().slice(0, 7);
}

function monthName(month) {
  const [y, m] = month.split('-').map(Number);
  return new Date(Date.UTC(y, m - 1, 1)).toLocaleDateString(undefined, { month: 'long', year: 'numeric', timeZone: 'UTC' });
}

const usd = v => `$${(v || 0).toFixed(2)}`;
const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;

// What the feature produced this month, as a short line
function producedLine(feature, p) {
  if (!p) return null;
  switch (feature) {
    case 'plan': return `${p.built} built${p.rebuilt ? `, ${p.rebuilt} rebuilt` : ''}, ${p.active} still active`;
    case 'optional_session': return `${p.suggested} suggested, ${p.done} done${p.dismissed ? `, ${p.dismissed} dismissed` : ''}`;
    case 'food': return `${p.entries} ${p.entries === 1 ? 'entry' : 'entries'} logged`;
    case 'workout_feedback': return plural(p.notes, 'note');
    default: return null;
  }
}

// One row per feature that cost something or produced something
function rows(u) {
  const byFeature = Object.fromEntries(u.features.map(f => [f.feature, f]));
  const produced = u.produced || {};
  const active = feature => {
    const p = produced[feature];
    if (byFeature[feature]) return true;
    if (!p) return false;
    return (p.built || p.rebuilt || p.suggested || p.entries || p.notes) > 0;
  };
  return ORDER.filter(active).map(feature => ({
    feature,
    label: LABELS[feature],
    usage: byFeature[feature],
    produced: producedLine(feature, produced[feature]),
  }));
}

function AIUsageSection() {
  const [month, setMonth] = useState(thisMonth());
  const [data, setData] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    setError('');
    api.get(`/api/ai-usage?month=${month}`)
      .then(setData)
      .catch(() => setError('Could not load AI usage'));
  }, [month]);

  const many = data?.scope === 'all';
  const wasted = data ? data.failures.reduce((s, f) => s + f.cost_usd, 0) : 0;

  return (
    <section className="settings-section">
      <h3>AI usage</h3>
      <p className="settings-section-desc">
        Estimated cost of the coach's AI{many ? ' for everyone' : ''}, and what it produced.
      </p>

      <div className="usage-month">
        <button className="usage-month-btn" onClick={() => setMonth(shiftMonth(month, -1))} aria-label="Previous month">‹</button>
        <span>{monthName(month)}</span>
        <button className="usage-month-btn" onClick={() => setMonth(shiftMonth(month, 1))}
                disabled={month >= thisMonth()} aria-label="Next month">›</button>
      </div>

      {error && <div className="settings-error">{error}</div>}
      {!data && !error && <div className="settings-loading">Loading…</div>}

      {data && (
        <>
          <div className="usage-total">
            <span className="usage-total-amount">{usd(data.total_usd)}</span>
            <span className="usage-total-label">estimated</span>
          </div>
          {data.models?.length > 0 && (
            <div className="usage-models">
              {data.models.map(m => (
                <span key={m.model}>
                  {m.model} {m.free ? <span className="usage-free">free · {plural(m.calls, 'call')}</span> : usd(m.cost_usd)}
                </span>
              ))}
            </div>
          )}
          {data.partial && (
            <p className="usage-note">
              Only coach chat was costed before {data.logging_started}, so other features this month show
              “not recorded”.
            </p>
          )}

          {data.users.filter(u => !many || u.cost_usd > 0 || rows(u).length).map(u => (
            <div key={u.user_id} className="usage-user">
              {many && (
                <div className="usage-user-head">
                  <span>{u.name}</span>
                  <span>
                    {usd(u.cost_usd)}
                    {data.total_usd > 0 && <span className="usage-share"> {Math.round(100 * u.cost_usd / data.total_usd)}%</span>}
                  </span>
                </div>
              )}
              {rows(u).length === 0 && <div className="usage-empty">No AI use this month.</div>}
              {rows(u).map(r => (
                <div key={r.feature} className="usage-row">
                  <div className="usage-row-main">
                    <span className="usage-row-label">{r.label}</span>
                    <span className="usage-row-cost">
                      {r.usage ? usd(r.usage.cost_usd) : (data.partial ? 'not recorded' : usd(0))}
                    </span>
                  </div>
                  <div className="usage-row-sub">
                    {r.usage && <span>{plural(r.usage.calls, 'call')}</span>}
                    {r.produced && <span>{r.produced}</span>}
                    {r.usage?.failed > 0 && (
                      <span className="usage-failed">{r.usage.failed} failed ({usd(r.usage.wasted_usd)})</span>
                    )}
                  </div>
                  {r.feature === 'chat' && u.chat_modes.length > 0 && (
                    <div className="usage-modes">
                      {u.chat_modes.map(m => (
                        <span key={m.mode}>
                          {MODE_LABELS[m.mode] || m.mode}: {m.replies} × {usd(m.per_reply_usd)}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </div>
          ))}

          {data.failures.length > 0 && (
            <details className="usage-failures">
              <summary>{plural(data.failures.length, 'failed call')}, {usd(wasted)} wasted</summary>
              {data.failures.map((f, i) => (
                <div key={i} className="usage-failure">
                  <span>{f.at.slice(5, 16).replace('T', ' ')}{many ? ` · ${f.name}` : ''} · {f.label}</span>
                  <span>{f.outcome} · {usd(f.cost_usd)}</span>
                </div>
              ))}
            </details>
          )}

          <p className="usage-note">Estimates from token counts; the Anthropic Console has the actual bill.</p>
        </>
      )}
    </section>
  );
}

export default AIUsageSection;
