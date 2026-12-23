import { useState } from 'react';
import { api } from '../api';
import './ShoePicker.css';

/** The shoe Garmin has on a run. Choosing another changes it in Garmin Connect,
 * which takes a few seconds: it signs in first. */
function ShoePicker({ activityId, shoe, shoes, onChanged }) {
  const [pending, setPending] = useState(null);  // the choice being saved
  const [error, setError] = useState('');

  if (!shoe) return <span className="stat-empty">—</span>;

  const change = async (gearId) => {
    setPending(gearId);
    setError('');
    try {
      const result = await api.setActivityShoe(activityId, gearId || null);
      onChanged(activityId, result.shoe);
    } catch (err) {
      setError(err.message);
    } finally {
      setPending(null);
    }
  };

  const saving = pending !== null;
  // A retired pair, or two pairs on one run, isn't in the list of active shoes
  const listed = !shoe.id || shoes.some(s => s.id === shoe.id && s.name === shoe.name);
  const current = listed ? (shoe.id || '') : 'current';

  return (
    <div className="shoe-picker" onClick={e => e.stopPropagation()}>
      <select
        aria-label="Shoe"
        value={saving ? pending : current}
        disabled={saving}
        onChange={e => change(e.target.value)}
      >
        {!listed && <option value="current" disabled>{shoe.name}</option>}
        <option value="">No shoe</option>
        {shoes.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
      </select>
      {saving && <small>Saving…</small>}
      {error && <small className="shoe-error" role="alert">{error}</small>}
    </div>
  );
}

export default ShoePicker;
