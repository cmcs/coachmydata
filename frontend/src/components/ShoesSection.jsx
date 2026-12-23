import { useState, useEffect } from 'react';
import { api } from '../api';

const SLOTS = [
  { id: 'speed', label: 'Speed', hint: 'intervals, tempo' },
  { id: 'long', label: 'Long run', hint: "the plan's long run only" },
  { id: 'general', label: 'General', hint: 'easy runs' },
];

const label = (s) => `${s.name} · ${s.km}${s.max_km ? ` of ${s.max_km}` : ''} km`;

/** Settings → Shoes: the pair put on each type of planned run, in Garmin */
function ShoesSection() {
  const [shoes, setShoes] = useState([]);
  const [choices, setChoices] = useState({});
  const [state, setState] = useState('loading');  // loading, '', saving, saved, or an error message

  useEffect(() => {
    api.getShoes()
      .then(data => { setShoes(data.shoes); setChoices(data.choices); setState(''); })
      .catch(() => setState('Could not load your shoes.'));
  }, []);

  const save = async () => {
    setState('saving');
    try {
      const result = await api.put('/api/athlete-profile', { shoes_json: choices });
      if (!result.success) throw new Error(result.error);
      setState('saved');
    } catch (err) {
      setState(err.message || 'Could not save. Please try again.');
    }
  };

  const failed = !['loading', '', 'saving', 'saved'].includes(state);

  return (
    <section className="settings-section">
      <h3>Shoes</h3>
      <p className="settings-section-desc">
        {shoes.length || state === 'loading'
          ? 'Added to your planned runs in Garmin after each sync. Correct one run in Activities.'
          : 'No active shoes in your synced Garmin data. Add them in Garmin Connect, then sync.'}
      </p>
      {shoes.length > 0 && (
        <>
          {SLOTS.map(slot => {
            const chosen = choices[slot.id] || '';
            return (
              <label key={slot.id} className="shoe-slot">
                <span>{slot.label} <small>{slot.hint}</small></span>
                <select
                  value={chosen}
                  onChange={e => { setChoices(prev => ({ ...prev, [slot.id]: e.target.value || null })); setState(''); }}
                >
                  <option value="">None</option>
                  {chosen && !shoes.some(s => s.id === chosen) && (
                    <option value={chosen}>No longer active in Garmin</option>
                  )}
                  {shoes.map(s => <option key={s.id} value={s.id}>{label(s)}</option>)}
                </select>
              </label>
            );
          })}
          <div className="equipment-save">
            <button type="button" className="btn-primary" onClick={save} disabled={state === 'saving'}>
              {state === 'saving' ? 'Saving…' : 'Save shoes'}
            </button>
            {state === 'saved' && <span className="equipment-saved">Saved</span>}
          </div>
        </>
      )}
      {failed && <div className="settings-error">{state}</div>}
    </section>
  );
}

export default ShoesSection;
