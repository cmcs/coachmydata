import { Fragment, useEffect, useState } from 'react';
import { api } from '../api';
import ExerciseGuide from './ExerciseGuide';
import './OptionalSessionCard.css';

const KIND = {
  strength: { icon: '💪', label: 'Strength' },
  mobility: { icon: '🧘', label: 'Mobility' },
  cross_train: { icon: '🚴', label: 'Cross-training' },
};

function prescription(ex) {
  const amount = ex.reps ? `${ex.reps}` : ex.seconds ? `${ex.seconds} s` : '';
  return ex.sets > 1 ? `${ex.sets} × ${amount}` : amount;
}

function formatSets(sets) {
  if (!sets?.length) return null;
  return sets
    .map(s => (s.reps ? `${s.reps}${s.kg ? ` @ ${s.kg}` : ''}` : s.seconds ? `${s.seconds} s` : '✓'))
    .join(', ');
}

const SOURCE_LABEL = { watch: 'watch', ticked: 'ticked', chat: 'chat' };

// "8, 8 · ticked 23 Nov": the last time an exercise was done, and how it was recorded
function formatLast(last) {
  const sets = formatSets(last?.sets);
  if (!sets) return null;
  const day = last.date
    ? new Date(`${last.date}T12:00:00`).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })
    : '';
  const how = SOURCE_LABEL[last.source] || '';
  return (
    <>
      {sets}
      {(how || day) && <span className="optional-last-source"> · {[how, day].filter(Boolean).join(' ')}</span>}
    </>
  );
}

function doneSets(done, name) {
  return formatSets((done || []).find(d => d.name === name)?.sets);
}

// One-tap answers to "Not today" (optional): the coach sees them next time
const SKIP_REASONS = [
  ['no_time', 'No time'],
  ['tired', 'Too tired'],
  ['sore', 'Sore'],
  ['dislike', "Don't fancy it"],
  ['no_kit', 'Missing kit'],
];

// Short optional work the coach suggests under today's workout: strength on
// easy/rest days, mobility on hard ones, or nothing. Loads after the dashboard
// so the ~20s first-of-the-day generation never holds the page up.
function OptionalSessionCard({ onOpenChat }) {
  const [session, setSession] = useState(null);
  const [openGuide, setOpenGuide] = useState(null); // index of the exercise whose how-to is open
  const [state, setState] = useState('loading');   // loading | ready | busy | hidden
  const [watch, setWatch] = useState('');          // '', 'sending', 'sent', or an error message
  const [asking, setAsking] = useState(false);     // "Not today" → showing the reasons
  const [analysing, setAnalysing] = useState(false);

  useEffect(() => {
    let cancelled = false;
    api.getOptionalSession()
      .then(r => { if (!cancelled) { setSession(r.session); setState(r.session ? 'ready' : 'hidden'); } })
      .catch(() => { if (!cancelled) setState('hidden'); });
    return () => { cancelled = true; };
  }, []);

  if (state === 'hidden' || (state === 'ready' && !session)) return null;

  if (state === 'loading') {
    return (
      <div className="optional-card loading">
        <span className="optional-spinner" /> Your coach is picking today's optional session…
      </div>
    );
  }

  if (session.status === 'dismissed') return null;

  if (session.kind === 'none') {
    return <div className="optional-card quiet">Recovery first today: no extras.</div>;
  }

  const kind = KIND[session.kind] || { icon: '✨', label: 'Optional' };
  const done = session.status === 'done';
  const logged = done && !!session.activity_id;   // a watch activity: its sets can be shown
  const isStrength = session.kind === 'strength';
  const checked = session.checked || [];

  // Optimistic tick; once everything is ticked the coach's note follows
  const toggle = async (index, on) => {
    const before = session;
    setSession({ ...session, checked: on ? [...checked, index] : checked.filter(i => i !== index) });
    try {
      const r = await api.checkOptionalExercise(session.id, index, on);
      setSession(r.session);
      if (r.analyse) {
        setAnalysing(true);
        try {
          setSession((await api.analyseOptionalSession(r.session.id)).session);
        } catch {
          /* no note this time */
        } finally {
          setAnalysing(false);
        }
      }
    } catch {
      setSession(before);
    }
  };

  const act = async (fn) => {
    setState('busy');
    try {
      const r = await fn(session.id);
      setSession(r.session);
      setWatch(r.session?.sent_to_watch ? 'sent' : '');
    } catch {
      /* keep the current suggestion on failure */
    } finally {
      setState('ready');
    }
  };

  const sendToWatch = async () => {
    setWatch('sending');
    try {
      await api.sendOptionalSessionToGarmin(session.id);
      setWatch('sent');
    } catch (err) {
      setWatch(err.message || 'Could not send');
    }
  };

  const askCoach = () => onOpenChat?.(
    `About today's optional ${kind.label.toLowerCase()} session "${session.title}": `
  );

  return (
    <div className={`optional-card ${done ? 'done' : ''} ${state === 'busy' ? 'busy' : ''}`}>
      <div className="optional-head">
        <strong>{kind.icon} {session.title}{done && ' ✓'}</strong>
        <span className="optional-meta">
          <span className={`optional-pill ${done ? 'done' : ''}`}>{done ? 'DONE' : 'OPTIONAL'}</span>
          {session.minutes ? ` · ~${session.minutes} min` : ''}
        </span>
      </div>
      {session.rationale && <p className="optional-why">{session.rationale}</p>}
      {session.strength_goal && <div className="optional-goal">🎯 Towards: {session.strength_goal}</div>}

      {session.exercises.length > 0 && (
        <table className="optional-exercises">
          <thead>
            <tr>
              <th>Exercise</th>
              <th>{logged ? 'Suggested' : 'Sets × reps'}</th>
              <th>{logged ? 'Logged' : isStrength ? 'Last time' : 'Load'}</th>
              <th className="tick" title="Done"><span aria-label="Done">✓</span></th>
            </tr>
          </thead>
          <tbody>
            {session.exercises.map((ex, i) => (
              <Fragment key={i}>
              <tr className={`${checked.includes(i) ? 'ticked' : ''}${openGuide === i ? ' guide-open' : ''}`}>
                <td>
                  <button type="button" className={`exercise-name${openGuide === i ? ' open' : ''}`}
                          aria-expanded={openGuide === i}
                          onClick={() => setOpenGuide(openGuide === i ? null : i)}>
                    {ex.name}
                  </button>
                  {ex.note && <div className="optional-note">{ex.note}</div>}
                </td>
                <td className="num">{prescription(ex)}{(logged || isStrength) && ex.load_kg ? ` @ ${ex.load_kg} kg` : ''}</td>
                <td className="num">
                  {(logged ? doneSets(session.done_exercises, ex.name)
                    : isStrength ? formatLast(ex.last)
                    : ex.load_kg ? `${ex.load_kg} kg` : null) || '—'}
                </td>
                <td className="tick">
                  <input
                    type="checkbox"
                    checked={checked.includes(i)}
                    onChange={e => toggle(i, e.target.checked)}
                    aria-label={`Done: ${ex.name}`}
                  />
                </td>
              </tr>
              {openGuide === i && (
                <tr className="guide-row">
                  <td colSpan={4}><ExerciseGuide name={ex.name} note={ex.note} onOpenChat={onOpenChat} /></td>
                </tr>
              )}
              </Fragment>
            ))}
          </tbody>
        </table>
      )}

      {analysing && (
        <div className="optional-analysis loading"><span className="optional-spinner" /> Your coach is looking at it…</div>
      )}
      {session.analysis && <div className="optional-analysis">💬 {session.analysis}</div>}

      {!done && asking && (
        <div className="optional-actions optional-reasons">
          <span>Not today, because…</span>
          {SKIP_REASONS.map(([key, label]) => (
            <button type="button" key={key} disabled={state === 'busy'}
              onClick={() => act(id => api.dismissOptionalSession(id, key))}>
              {label}
            </button>
          ))}
          <button type="button" disabled={state === 'busy'} onClick={() => act(id => api.dismissOptionalSession(id))}>
            Just skip
          </button>
          <button type="button" className="link" onClick={() => setAsking(false)}>Cancel</button>
        </div>
      )}

      {!done && !asking && (
        <div className="optional-actions">
          <button type="button" onClick={() => setAsking(true)} disabled={state === 'busy'}>
            Not today
          </button>
          <button type="button" onClick={() => act(id => api.regenerateOptionalSession(id))} disabled={state === 'busy'}>
            {state === 'busy' ? 'Thinking…' : 'Suggest something else'}
          </button>
          <button type="button" onClick={askCoach}>Ask coach</button>
          {session.kind === 'strength' && (
            watch === 'sent' || session.sent_to_watch ? (
              <span className="optional-sent">Sent to watch</span>
            ) : (
              <button type="button" className="primary" onClick={sendToWatch} disabled={watch === 'sending'}>
                {watch === 'sending' ? 'Sending…' : 'Send to watch'}
              </button>
            )
          )}
        </div>
      )}
      {watch && !['sending', 'sent'].includes(watch) && <div className="optional-error">{watch}</div>}
    </div>
  );
}

export default OptionalSessionCard;
