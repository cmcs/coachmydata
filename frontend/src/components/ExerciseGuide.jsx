import { useEffect, useState } from 'react';
import { api } from '../api';

// "How do I do this?" under an exercise on the optional session card: a
// picture where the library has one (two photos flip start ↔ finish) and a
// few cues. A plain lookup (exercise_guide.py maps each name once).
export default function ExerciseGuide({ name, note, onOpenChat }) {
  const [guide, setGuide] = useState(undefined); // undefined: loading, null: not mapped yet
  const [frame, setFrame] = useState(0);
  const [playing, setPlaying] = useState(true);
  const [question, setQuestion] = useState('');
  const [answer, setAnswer] = useState(null); // {q, text} | {q, error}
  const [asking, setAsking] = useState(false);

  const askQuestion = async (e) => {
    e.preventDefault();
    const q = question.trim();
    if (!q || asking) return;
    setAsking(true);
    try {
      const r = await api.askExerciseGuide(name, q, note);
      setAnswer({ q, text: r.answer });
      setQuestion('');
    } catch (err) {
      setAnswer({ q, error: err.message });
    } finally {
      setAsking(false);
    }
  };

  useEffect(() => {
    let live = true;
    setGuide(undefined);
    setFrame(0);
    api.getExerciseGuide(name)
      .then((r) => live && setGuide(r.guide || null))
      .catch(() => live && setGuide(null));
    return () => { live = false; };
  }, [name]);

  const images = guide?.images || [];
  useEffect(() => {
    if (images.length < 2 || !playing) return undefined;
    const t = setInterval(() => setFrame((f) => 1 - f), 1000);
    return () => clearInterval(t);
  }, [images.length, playing]);

  if (guide === undefined) return <div className="exercise-guide muted">Loading…</div>;
  const askBox = (
    <div className="guide-ask">
      {answer && (
        <div className={`guide-answer${answer.error ? ' error' : ''}`}>
          <div className="guide-answer-q">{answer.q}</div>
          <div>{answer.error || answer.text}</div>
          {onOpenChat && (
            <button type="button" className="guide-to-chat"
                    onClick={() => onOpenChat(`About ${name} in today's session: ${answer.q} `)}>
              Continue in chat →
            </button>
          )}
        </div>
      )}
      <form onSubmit={askQuestion}>
        <input type="text" value={question} onChange={(e) => setQuestion(e.target.value)}
               placeholder="Ask about this exercise, e.g. can I use rings from the overhead bar?"
               maxLength={500} aria-label={`Question about ${name}`} disabled={asking} />
        <button type="submit" disabled={asking || !question.trim()}>{asking ? '…' : 'Ask'}</button>
      </form>
    </div>
  );

  if (guide === null) {
    return (
      <div className="exercise-guide muted">
        <div>No how-to for this one yet: it's written shortly after the session is made.</div>
        {askBox}
      </div>
    );
  }

  const credit = guide.credit;
  return (
    <div className={`exercise-guide${images.length ? '' : ' no-picture'}`}>
      {images.length > 0 && (
        <button type="button" className="guide-frames" onClick={() => setPlaying((p) => !p)}
                title={images.length > 1 ? (playing ? 'Pause' : 'Play') : guide.picture_name}
                aria-label={`${guide.picture_name}${images.length > 1 ? (frame ? ', finish' : ', start') : ''}`}>
          {images.map((src, i) => (
            <img key={src} src={src} alt="" style={{ opacity: i === frame ? 1 : 0 }} />
          ))}
          {images.length > 1 && <span className="guide-frame-label">{frame ? 'Finish' : 'Start'}</span>}
        </button>
      )}
      <div className="guide-text">
        {guide.cues.length > 0 && (
          <ol className="guide-cues">
            {guide.cues.map((c, i) => <li key={i}>{c}</li>)}
          </ol>
        )}
        {guide.watch_for && <div className="guide-watch">Watch for: {guide.watch_for}</div>}
        {images.length > 0 && (
          <div className="guide-source">
            Picture: {guide.picture_name}{guide.variant_note ? ` (${guide.variant_note.replace(/\.$/, '')})` : ''}.{' '}
            {guide.source === 'wger' && credit ? (
              <>
                {credit.author ? `${credit.author}, ` : ''}
                <a href={credit.source_url} target="_blank" rel="noopener noreferrer">wger</a>
                {credit.licence && <>, {credit.licence_url
                  ? <a href={credit.licence_url} target="_blank" rel="noopener noreferrer">{credit.licence}</a>
                  : credit.licence}</>}
              </>
            ) : (
              <a href="https://github.com/yuhonas/free-exercise-db" target="_blank" rel="noopener noreferrer">free-exercise-db</a>
            )}
          </div>
        )}
        {askBox}
      </div>
    </div>
  );
}
