import { useEffect, useRef, useState } from 'react';
import { api } from '../api';
import './VolumeCharts.css';
import './NutritionView.css';

// Food logged in the app against Garmin's expenditure and the weight trend.
// Ingredients are recorded once in the Foods view (from a label photo, an
// estimate or typed in) and logged by amount, or as saved meals made from
// them; anything else can be estimated. Logging has to take under 30
// seconds. What the numbers mean is the coach's call, so the charts have
// Ask links.

const MEALS = ['breakfast', 'lunch', 'dinner', 'snack', 'supplement'];
const MACROS = [
  { key: 'calories', target: 'kcal_target', label: 'kcal', color: '#667eea', track: '#EEF2FF' },
  { key: 'protein', target: 'protein_g', label: 'protein', unit: 'g', color: '#059669', track: '#ECFDF5' },
  { key: 'carbs', target: 'carbs_g', label: 'carbs', unit: 'g', color: '#D97706', track: '#FFFBEB' },
  { key: 'fat', target: 'fat_g', label: 'fat', unit: 'g', color: '#DB2777', track: '#FDF2F8' },
];
const COLOR = { intake: '#F59E0B', out: '#667eea', weight: '#667eea', weightDot: '#9CA3AF', grid: '#E5E7EB',
                key: '#DC2626', training: '#9CA3AF' };
const SCHEDULES = { daily: 'every day', key_days: 'quality & long days' };

const parseDay = (iso) => new Date(`${iso}T12:00:00`);
const isoDay = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
const addDays = (iso, n) => { const d = parseDay(iso); d.setDate(d.getDate() + n); return isoDay(d); };
const dayLabel = (iso) => parseDay(iso).toLocaleDateString('en-IE', { weekday: 'short', day: 'numeric', month: 'short' });
const shortDate = (iso) => parseDay(iso).toLocaleDateString('en-IE', { day: 'numeric', month: 'short' });
const fmt = (v) => v == null ? '—' : Math.round(v).toLocaleString('en-IE');
const cap = (s) => s ? s[0].toUpperCase() + s.slice(1) : s;

// The meal you're most likely logging right now
function mealNow() {
  const h = new Date().getHours() + new Date().getMinutes() / 60;
  if (h < 10.5) return 'breakfast';
  if (h < 15) return 'lunch';
  if (h >= 17.5 && h < 21.5) return 'dinner';
  return 'snack';
}

// A phone photo resized to at most 1568 px on its long side (what the model
// reads anyway) as a JPEG data: URL, so the upload and the model call stay small
function shrinkPhoto(file, maxSide = 1568) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      const scale = Math.min(1, maxSide / Math.max(img.width, img.height));
      const canvas = document.createElement('canvas');
      canvas.width = Math.round(img.width * scale);
      canvas.height = Math.round(img.height * scale);
      canvas.getContext('2d').drawImage(img, 0, 0, canvas.width, canvas.height);
      URL.revokeObjectURL(url);
      resolve(canvas.toDataURL('image/jpeg', 0.85));
    };
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error("That photo couldn't be opened")); };
    img.src = url;
  });
}

// The first image on the clipboard (a screenshot of a label from a shop's
// site, say), as a Blob for shrinkPhoto
async function clipboardImage() {
  if (!navigator.clipboard?.read) throw new Error("This browser can't read the clipboard: click the box and press ⌘V instead");
  let items;
  try {
    items = await navigator.clipboard.read();
  } catch {
    throw new Error("The clipboard couldn't be read: allow it, or click the box and press ⌘V");
  }
  for (const item of items) {
    const type = item.types.find(t => t.startsWith('image/'));
    if (type) return item.getType(type);
  }
  throw new Error('There is no image on the clipboard');
}

function Ring({ value, target, label, unit = '', color, track }) {
  const r = 28, c = 2 * Math.PI * r;
  const share = target ? Math.min(value / target, 1) : 0;
  return (
    <div className="nut-ring">
      <svg viewBox="0 0 70 70" width="76" height="76" role="img"
           aria-label={`${fmt(value)}${unit} ${label}${target ? ` of ${fmt(target)}${unit}` : ''}`}>
        <circle cx="35" cy="35" r={r} fill="none" stroke={track} strokeWidth="8" />
        {target ? <circle cx="35" cy="35" r={r} fill="none" stroke={value > target * 1.05 ? '#B45309' : color}
                          strokeWidth="8" strokeLinecap="round" strokeDasharray={`${share * c} ${c}`}
                          transform="rotate(-90 35 35)" /> : null}
        <text x="35" y="39" textAnchor="middle" className="nut-ring-value">{fmt(value)}{unit}</text>
      </svg>
      <div className="nut-ring-label">{label}{target ? <> of {fmt(target)}{unit}</> : null}</div>
    </div>
  );
}

const UNITS = ['g', 'ml'];
const NUTRIENT_FIELDS = [['calories', 'kcal'], ['protein', 'protein g'], ['carbs', 'carbs g'], ['fat', 'fat g'],
                         ['fiber', 'fibre g'], ['sugar', 'sugar g'], ['saturated_fat', 'sat fat g'], ['sodium', 'sodium mg']];

// How much of the basis unit qty × portion is, as food_library.base_amount
// works it out; null when it can't be (an unknown portion, or g of a liquid
// with no density)
function baseAmount(food, qty, portion) {
  const q = Number(qty);
  if (!q || q <= 0) return null;
  const p = portion || food.default_portion || food.basis;
  if (UNITS.includes(p)) {
    if (p === food.basis) return q;
    if (!food.density) return null;
    return p === 'ml' ? q * food.density : q / food.density;
  }
  const match = (food.portions || []).find(x => x.name === p);
  return match ? q * match.amount : null;
}

// An ingredient's figures for an amount, scaled from its per-100 values
function scaleFood(food, qty, portion) {
  const amount = baseAmount(food, qty, portion);
  if (amount == null) return null;
  const k = amount / 100;
  const out = { amount };
  ['calories', 'protein', 'carbs', 'fat', 'fiber'].forEach(n => { out[n] = food[n] == null ? null : food[n] * k; });
  return out;
}

const portionOptions = (food) => [
  ...(food.portions || []).map(p => ({ value: p.name, label: `${p.name} (${p.amount} ${food.basis})` })),
  { value: food.basis, label: food.basis },
  ...(food.density ? [{ value: food.basis === 'g' ? 'ml' : 'g', label: food.basis === 'g' ? 'ml' : 'g' }] : []),
];

function SourceBadge({ source, confidence }) {
  if (source === 'label') return <span className="nut-ai nut-label" title="From a nutrition label">Label</span>;
  if (source === 'ai_estimate') {
    return <span className="nut-ai" title={`AI estimate, ${Math.round((confidence || 0) * 100)}% sure`}>AI {Math.round((confidence || 0) * 100)}%</span>;
  }
  return null;
}

// Words of the query all found in the ingredient's name or brand
const matches = (food, query) => {
  const hay = `${food.name} ${food.brand || ''}`.toLowerCase();
  return query.toLowerCase().split(/\s+/).filter(Boolean).every(w => hay.includes(w));
};

const blankItem = () => ({ food_name: '', serving_qty: null, serving_unit: '', calories: null, protein: null, carbs: null, fat: null });

// A row of a meal being put together: an ingredient from the library
// ({kind: 'food', food, qty, portion}), or an item with its own figures
// ({kind: 'item', item, origin, confidence}) from an estimate or typed in
const foodRow = (food, qty, portion) => ({ kind: 'food', food, qty: qty ?? 1, portion: portion || food.default_portion });
const itemRow = (item, origin = 'manual', confidence = 1) => ({ kind: 'item', item, origin, confidence });

// The rows as add_items() / save_meal() take them
const rowsForLogging = (rows) => rows.flatMap(r => {
  if (r.kind === 'food') return [{ food_id: r.food.id, qty: Number(r.qty), portion: r.portion }];
  const it = r.item;
  if (!it.food_name || it.calories == null || it.calories === '') return [];
  const source = r.edited ? 'manual' : r.origin;
  return [{ ...itemFields(it), source, confidence: source === 'manual' ? 1 : r.confidence }];
});
const rowsForMeal = (rows) => rows.flatMap(r => {
  if (r.kind === 'food') return [{ food_id: r.food.id, qty: Number(r.qty), portion: r.portion }];
  const it = r.item;
  if (!it.food_name || it.calories == null || it.calories === '') return [];
  const source = r.edited ? 'manual' : r.origin;
  return [{ item: itemFields(it), source, confidence: source === 'manual' ? 1 : r.confidence }];
});

const itemFields = (it) => ({
  food_name: it.food_name, serving_qty: it.serving_qty, serving_unit: it.serving_unit || null,
  calories: it.calories, protein: it.protein, carbs: it.carbs, fat: it.fat, fiber: it.fiber,
  sugar: it.sugar, saturated_fat: it.saturated_fat, sodium: it.sodium,
});

const rowTotals = (row) => row.kind === 'food' ? (scaleFood(row.food, row.qty, row.portion) || {}) : row.item;

// The meal being put together: ingredients by amount (figures scale as you
// change it) and estimated or typed items with editable figures
function MealRows({ rows, setRows }) {
  const set = (i, patch) => setRows(rows.map((r, j) => j === i ? { ...r, ...patch } : r));
  const setItem = (i, key, raw) => {
    const value = ['food_name', 'serving_unit'].includes(key) ? raw : (raw === '' ? null : Number(raw));
    set(i, { item: { ...rows[i].item, [key]: value }, edited: true });
  };
  return (
    <div className="nut-items">
      <table>
        <thead><tr><th>Item</th><th>Amount</th><th>kcal</th><th>P</th><th>C</th><th>F</th><th /></tr></thead>
        <tbody>
          {rows.map((r, i) => {
            const remove = <td><button className="nut-x" aria-label="Remove" onClick={() => setRows(rows.filter((_, j) => j !== i))}>×</button></td>;
            if (r.kind === 'food') {
              const t = scaleFood(r.food, r.qty, r.portion);
              return (
                <tr key={i} className="nut-food-row">
                  <td><span className="nut-name">{r.food.name}<SourceBadge source={r.food.source} confidence={r.food.confidence} /></span>
                    {r.food.brand && <div className="nut-dim nut-small">{r.food.brand}</div>}</td>
                  <td><span className="nut-amount">
                    <input type="number" inputMode="decimal" min="0" step="any" value={r.qty} aria-label="How many"
                           onChange={e => set(i, { qty: e.target.value })} />
                    <select value={r.portion} onChange={e => set(i, { portion: e.target.value })} aria-label="Portion">
                      {portionOptions(r.food).map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
                    </select></span></td>
                  {t ? ['calories', 'protein', 'carbs', 'fat'].map(k => <td key={k} className="nut-calc">{fmt1(t[k], k)}</td>)
                     : <td colSpan={4} className="nut-error">Set an amount</td>}
                  {remove}
                </tr>
              );
            }
            const it = r.item;
            return (
              <tr key={i}>
                <td><span className="nut-name">
                  <input value={it.food_name} placeholder="Food" onChange={e => setItem(i, 'food_name', e.target.value)} />
                  {!r.edited && <SourceBadge source={r.origin} confidence={r.confidence} />}</span></td>
                <td><input value={[it.serving_qty, it.serving_unit].filter(v => v != null && v !== '').join(' ')} placeholder="e.g. 1 bowl"
                           onChange={e => {
                             const m = e.target.value.match(/^\s*([\d.]+)?\s*(.*)$/);
                             set(i, { item: { ...it, serving_qty: m[1] ? Number(m[1]) : null, serving_unit: m[2] }, edited: true });
                           }} /></td>
                {['calories', 'protein', 'carbs', 'fat'].map(k => (
                  <td key={k}><input type="number" inputMode="decimal" min="0" value={it[k] ?? ''} onChange={e => setItem(i, k, e.target.value)} /></td>
                ))}
                {remove}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

const fmt1 = (v, k) => v == null ? '—' : k === 'calories' ? Math.round(v) : Math.round(v * 10) / 10;

// Search the library as you type: saved meals first, then ingredients.
// Picking an ingredient adds it at its usual portion, a meal adds its items
function FoodSearch({ foods, meals = [], query, onPick, onPickMeal }) {
  if (!query.trim()) return null;
  const foundMeals = meals.filter(m => matches(m, query)).slice(0, 3);
  const found = foods.filter(f => matches(f, query)).slice(0, 6);
  if (!found.length && !foundMeals.length) return null;
  return (
    <div className="nut-suggest">
      {foundMeals.map(m => (
        <button key={`meal-${m.id}`} type="button" className="nut-suggest-item" onClick={() => onPickMeal(m)}>
          <span>{m.name}<span className="nut-dim"> · meal</span></span>
          <span className="nut-dim">{fmt(m.calories)} kcal</span>
        </button>
      ))}
      {found.map(f => (
        <button key={f.id} type="button" className="nut-suggest-item" onClick={() => onPick(f)}>
          <span>{f.name}{f.brand && <span className="nut-dim"> · {f.brand}</span>}</span>
          <span className="nut-dim">{fmt(f.calories)} kcal/100 {f.basis}</span>
        </button>
      ))}
    </div>
  );
}

// The camera, straight away: photos go to the app and aren't kept in the
// phone's camera roll or anywhere else
function CameraButton({ label, title, disabled, onPhoto, onError }) {
  const input = useRef(null);
  const choose = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    try {
      await onPhoto(await shrinkPhoto(file));
    } catch (err) {
      onError(err.message);
    }
  };
  return (
    <>
      <button type="button" className="nut-btn nut-btn-plain" disabled={disabled} title={title}
              onClick={() => input.current?.click()}>{label}</button>
      <input ref={input} type="file" accept="image/*" capture="environment" hidden onChange={choose} />
    </>
  );
}

function AddFood({ date, foods, meals, onSaved }) {
  const [text, setText] = useState('');
  const [meal, setMeal] = useState(mealNow());
  const [rows, setRows] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [mealName, setMealName] = useState(null);
  const [adding, setAdding] = useState(false);   // the New ingredient panel
  const [added, setAdded] = useState(null);      // the ingredient just saved

  const reset = () => { setRows([]); setText(''); setMealName(null); };

  const estimate = async (image = null) => {
    if (!text.trim() && !image) return;
    setBusy(true); setError(null);
    try {
      const result = await api.estimateFood(text, image);
      setRows(r => [...r, ...result.items.map(it => itemRow(it, it.from_label ? 'label' : 'ai_estimate', it.confidence))]);
      if (result.meal_time && !rows.length) setMeal(result.meal_time);
      setText('');
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const pickFood = (f) => { setRows(r => [...r, foodRow(f)]); setText(''); };

  // A saved meal's items added to the meal being put together, to check or
  // change before logging
  const addMealRows = (m) => {
    const byId = Object.fromEntries(foods.map(f => [f.id, f]));
    if (!rows.length && m.meal_time) setMeal(m.meal_time);
    setRows(r => [...r, ...m.components.map((c, i) => c.food_id && byId[c.food_id]
      ? foodRow(byId[c.food_id], c.qty, c.portion)
      : itemRow(c.item || m.items[i], c.source || 'manual', c.confidence ?? 1))]);
    setText('');
  };

  // A saved meal's chip: logged straight away, or added to the meal being put together
  const useMeal = async (m) => {
    setError(null);
    if (rows.length) { addMealRows(m); return; }
    try {
      await api.logMeal(m.id, date, m.meal_time || meal);
      onSaved();
    } catch (err) {
      setError(err.message);
    }
  };

  const log = async () => {
    const items = rowsForLogging(rows);
    if (!items.length) { setError('Each item needs a name and calories'); return; }
    setBusy(true); setError(null);
    try {
      await api.addFoodEntries(date, meal, items);
      if (mealName?.trim()) await api.saveMeal({ name: mealName.trim(), meal_time: meal, components: rowsForMeal(rows) });
      reset();
      onSaved();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const saveMealOnly = async () => {
    setBusy(true); setError(null);
    try {
      await api.saveMeal({ name: mealName.trim(), meal_time: meal, components: rowsForMeal(rows) });
      reset();
      onSaved();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const repeatYesterday = async () => {
    setError(null);
    try {
      await api.repeatMeal(meal, addDays(date, -1), date);
      onSaved();
    } catch (err) {
      setError(err.message);
    }
  };

  const total = rows.reduce((s, r) => s + (Number(rowTotals(r).calories) || 0), 0);

  return (
    <section className="vol-card">
      <header className="vol-card-head"><h3>Add food</h3></header>
      <form className="nut-quick" onSubmit={e => { e.preventDefault(); estimate(); }}>
        <input value={text} onChange={e => setText(e.target.value)} disabled={busy}
               placeholder="Find an ingredient, or describe a meal to estimate"
               aria-label="Find an ingredient or describe a meal" />
        <button type="submit" className="nut-btn" disabled={busy || !text.trim()}
                title="Estimate with AI (about 1¢)">{busy ? 'Estimating…' : '✨ Estimate'}</button>
        <CameraButton label="📷 Photo" title="Photo of what you're eating, estimated by AI (about 1¢). For a packet, use + New ingredient and photograph its label."
                      disabled={busy} onPhoto={img => estimate(img)} onError={setError} />
      </form>
      <FoodSearch foods={foods} meals={meals} query={text} onPick={pickFood} onPickMeal={addMealRows} />
      <div className="nut-chips">
        {meals.map(m => (
          <button key={m.id} className="nut-chip" onClick={() => useMeal(m)}
                  title={`${fmt(m.calories)} kcal · ${fmt(m.protein)} g protein${rows.length ? ' (adds to this meal)' : ' (logs it)'}`}>
            {rows.length ? '+ ' : ''}{m.name}</button>
        ))}
        {!rows.length && <button className="nut-chip nut-chip-plain" onClick={repeatYesterday}>↻ Yesterday's {meal}</button>}
        {!rows.length && <button className="nut-chip nut-chip-plain" onClick={() => setRows([itemRow(blankItem())])}>✎ Enter manually</button>}
        {!adding && <button className="nut-chip nut-chip-plain" onClick={() => { setAdding(true); setAdded(null); }}>＋ New ingredient</button>}
      </div>
      {error && <div className="nut-error">{error}</div>}
      {adding && (
        <div className="nut-draft">
          <div className="nut-draft-head">
            <b>New ingredient</b>
            <button className="nut-link" onClick={() => setAdding(false)}>Close</button>
          </div>
          <NewIngredient onSaved={food => { setAdding(false); setAdded(food); onSaved(); }} />
        </div>
      )}
      {added && (
        <div className="nut-saved">
          ✓ {added.name} is in My foods.
          <button className="nut-link" onClick={() => { setRows(r => [...r, foodRow(added)]); setAdded(null); }}>Add it to this meal</button>
          <button className="nut-link nut-dim" onClick={() => setAdded(null)}>Done</button>
        </div>
      )}
      {rows.length > 0 && (
        <div className="nut-draft">
          <div className="nut-draft-head">
            <b>{fmt(total)} kcal</b>
            <span className="nut-note">Find more ingredients above, or tap a meal to add it.</span>
          </div>
          <MealRows rows={rows} setRows={setRows} />
          <button className="nut-link" onClick={() => setRows([...rows, itemRow(blankItem())])}>+ Add an item that isn't in my foods</button>
          <div className="nut-draft-actions">
            <select value={meal} onChange={e => setMeal(e.target.value)} aria-label="Meal">
              {MEALS.map(m => <option key={m} value={m}>{cap(m)}</option>)}
            </select>
            <button className="nut-btn" onClick={log} disabled={busy}>Log to {cap(meal)}</button>
            <button className="nut-btn nut-btn-plain" onClick={reset} disabled={busy}>Cancel</button>
            {mealName == null
              ? <button className="nut-link" onClick={() => setMealName('')}>☆ Save as a meal…</button>
              : <span className="nut-fav-form">
                  <input value={mealName} onChange={e => setMealName(e.target.value)} placeholder="Meal name" aria-label="Meal name" />
                  <button className="nut-btn nut-btn-plain" onClick={saveMealOnly} disabled={busy || !mealName.trim()}
                          title="Keep it in your meals without logging anything">Save meal only</button>
                </span>}
          </div>
        </div>
      )}
    </section>
  );
}

function EntryRow({ entry, food, onChanged }) {
  const [editing, setEditing] = useState(null);
  const [error, setError] = useState(null);
  const startEdit = () => setEditing(food
    ? foodRow(food, entry.serving_qty, portionOptions(food).some(o => o.value === entry.serving_unit?.split(' (')[0])
      ? entry.serving_unit.split(' (')[0] : food.default_portion)
    : itemRow({ ...entry }, entry.source, entry.confidence));
  const save = async () => {
    try {
      if (editing.kind === 'food') await api.updateFoodEntry(entry.id, { qty: Number(editing.qty), portion: editing.portion });
      else await api.updateFoodEntry(entry.id, editing.edited ? itemFields(editing.item) : {});
      setEditing(null);
      onChanged();
    } catch (err) {
      setError(err.message);
    }
  };
  const remove = async (whole) => {
    try {
      await api.deleteFoodEntry(entry.id, whole);
      onChanged();
    } catch (err) {
      setError(err.message);
    }
  };
  if (editing) {
    return (
      <li className="nut-entry nut-entry-edit">
        <MealRows rows={[editing]} setRows={rows => rows.length && setEditing(rows[0])} />
        {editing.kind === 'food' && <div className="nut-note">Rescaled from {food.name}'s figures as they are now.</div>}
        {error && <div className="nut-error">{error}</div>}
        <div className="nut-draft-actions">
          <button className="nut-btn" onClick={save}>Save</button>
          <button className="nut-btn nut-btn-plain" onClick={() => setEditing(null)}>Cancel</button>
          <button className="nut-link nut-danger" onClick={() => remove(false)}>Delete</button>
          {entry.group_size > 1 && <button className="nut-link nut-danger" onClick={() => remove(true)}>Delete whole meal</button>}
        </div>
      </li>
    );
  }
  return (
    <li className="nut-entry" onClick={startEdit} role="button" tabIndex={0} onKeyDown={e => e.key === 'Enter' && startEdit()}>
      <span>
        {entry.food_name}
        {entry.serving_qty != null && <span className="nut-dim"> · {entry.serving_qty} {entry.serving_unit || ''}</span>}
        <SourceBadge source={entry.source} confidence={entry.confidence} />
      </span>
      <span className="nut-dim">{fmt(entry.calories)} kcal · {fmt(entry.protein)} g P</span>
    </li>
  );
}

const blankFood = () => ({ name: '', brand: '', basis: 'g', density: '', portions: [], default_portion: 'g',
                           source: 'manual', confidence: 1, schedule: '',
                           ...Object.fromEntries(NUTRIENT_FIELDS.map(([k]) => [k, ''])) });

// Check and correct an ingredient: per-100 figures, portions, supplement schedule
function FoodEditor({ initial, onDone }) {
  const [f, setF] = useState({ ...initial, density: initial.density ?? '', schedule: initial.schedule || '' });
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const set = (k, v) => setF(prev => ({ ...prev, [k]: v }));
  const setPortion = (i, k, v) => set('portions', f.portions.map((p, j) => j === i ? { ...p, [k]: v } : p));
  const save = async () => {
    setBusy(true); setError(null);
    try {
      const body = { ...f, density: f.density === '' ? null : Number(f.density), schedule: f.schedule || null,
                     portions: f.portions.filter(p => p.name && p.amount).map(p => ({ name: p.name.trim(), amount: Number(p.amount) })),
                     ...Object.fromEntries(NUTRIENT_FIELDS.map(([k]) => [k, f[k] === '' || f[k] == null ? null : Number(f[k])])) };
      if (initial.id) delete body.source;   // the server decides whether a correction makes it 'manual'
      const { food } = await api.saveFood(body);
      onDone(true, food);
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  };
  const remove = async () => {
    if (!window.confirm(`Remove ${initial.name}?`)) return;
    try {
      const { result } = await api.deleteFood(initial.id);
      if (result === 'archived') window.alert(`${initial.name} is used in a meal or a past entry, so it's hidden rather than deleted.`);
      onDone(true);
    } catch (err) {
      setError(err.message);
    }
  };
  const portionChoices = [...f.portions.filter(p => p.name).map(p => p.name), f.basis];
  return (
    <div className="nut-draft">
      <div className="nut-draft-head">
        <b>{initial.id ? 'Edit ingredient' : 'Check the figures'}</b>
        <SourceBadge source={f.source} confidence={f.confidence} />
        {f.source === 'label' && <span className="nut-note">Read from the label: check it against the pack.</span>}
        {f.source === 'ai_estimate' && <span className="nut-note">Typical values: correct them from the pack if you have it.</span>}
      </div>
      <div className="nut-food-form">
        <label>Name<input value={f.name} onChange={e => set('name', e.target.value)} /></label>
        <label>Brand<input value={f.brand || ''} onChange={e => set('brand', e.target.value)} /></label>
        <label>Per 100
          <select value={f.basis} onChange={e => set('basis', e.target.value)}>
            <option value="g">g</option><option value="ml">ml</option>
          </select></label>
        <label title="g per ml: lets you give a liquid in grams, or a solid in ml">Density g/ml
          <input type="number" inputMode="decimal" step="any" value={f.density} onChange={e => set('density', e.target.value)} placeholder="optional" /></label>
      </div>
      <div className="nut-food-form">
        {NUTRIENT_FIELDS.map(([k, label]) => (
          <label key={k}>{label}<input type="number" inputMode="decimal" step="any" min="0" value={f[k] ?? ''} onChange={e => set(k, e.target.value)} /></label>
        ))}
      </div>
      <div className="nut-portions">
        <span className="nut-note">Portions:</span>
        {f.portions.map((p, i) => (
          <span key={i} className="nut-portion">
            <input value={p.name} placeholder="slice" aria-label="Portion name" onChange={e => setPortion(i, 'name', e.target.value)} />
            =<input type="number" inputMode="decimal" step="any" value={p.amount} aria-label="Portion amount" onChange={e => setPortion(i, 'amount', e.target.value)} />{f.basis}
            <button className="nut-x" aria-label="Remove portion" onClick={() => set('portions', f.portions.filter((_, j) => j !== i))}>×</button>
          </span>
        ))}
        <button className="nut-link" onClick={() => set('portions', [...f.portions, { name: '', amount: '' }])}>+ portion</button>
      </div>
      <div className="nut-food-form">
        <label>Usually logged as
          <select value={portionChoices.includes(f.default_portion) ? f.default_portion : f.basis} onChange={e => set('default_portion', e.target.value)}>
            {portionChoices.map(p => <option key={p} value={p}>{p}</option>)}
          </select></label>
        <label>Supplement
          <select value={f.schedule} onChange={e => set('schedule', e.target.value)}>
            <option value="">No</option><option value="daily">Every day</option><option value="key_days">Quality & long days</option>
          </select></label>
      </div>
      {error && <div className="nut-error">{error}</div>}
      <div className="nut-draft-actions">
        <button className="nut-btn" onClick={save} disabled={busy}>Save ingredient</button>
        <button className="nut-btn nut-btn-plain" onClick={() => onDone(false)} disabled={busy}>Cancel</button>
        {initial.id && <button className="nut-link nut-danger" onClick={remove}>Remove</button>}
      </div>
    </div>
  );
}

function MealEditor({ meal, foods, onDone }) {
  const byId = Object.fromEntries(foods.map(f => [f.id, f]));
  const [name, setName] = useState(meal.name);
  const [mealTime, setMealTime] = useState(meal.meal_time || '');
  const [rows, setRows] = useState(meal.components.map((c, i) => c.food_id && byId[c.food_id]
    ? foodRow(byId[c.food_id], c.qty, c.portion)
    : itemRow(c.item || meal.items[i], c.source || 'manual', c.confidence ?? 1)));
  const [text, setText] = useState('');
  const [error, setError] = useState(null);
  const save = async () => {
    try {
      await api.saveMeal({ id: meal.id, name, meal_time: mealTime || null, components: rowsForMeal(rows) });
      onDone(true);
    } catch (err) {
      setError(err.message);
    }
  };
  const remove = async () => {
    if (!window.confirm(`Delete the meal "${meal.name}"? Meals already logged stay.`)) return;
    try {
      await api.deleteMeal(meal.id);
      onDone(true);
    } catch (err) {
      setError(err.message);
    }
  };
  return (
    <div className="nut-draft">
      <div className="nut-fav-form nut-fav-edit">
        <input value={name} onChange={e => setName(e.target.value)} placeholder="Meal name" aria-label="Meal name" />
        <select value={mealTime} onChange={e => setMealTime(e.target.value)} aria-label="Usual meal">
          <option value="">Any meal</option>
          {MEALS.map(m => <option key={m} value={m}>{cap(m)}</option>)}
        </select>
      </div>
      <input className="nut-search" value={text} onChange={e => setText(e.target.value)} placeholder="Add an ingredient…" aria-label="Add an ingredient" />
      <FoodSearch foods={foods} query={text} onPick={f => { setRows([...rows, foodRow(f)]); setText(''); }} />
      <MealRows rows={rows} setRows={setRows} />
      {error && <div className="nut-error">{error}</div>}
      <div className="nut-draft-actions">
        <button className="nut-btn" onClick={save}>Save meal</button>
        <button className="nut-btn nut-btn-plain" onClick={() => onDone(false)}>Cancel</button>
        <button className="nut-link nut-danger" onClick={remove}>Delete meal</button>
      </div>
    </div>
  );
}

// Add an ingredient to the library: read off a label photo, estimated from
// its name, or typed in, then checked in the editor before it's saved.
// onSaved(food) gets the saved ingredient.
function NewIngredient({ onSaved }) {
  const [draft, setDraft] = useState(null);
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  const lookup = async (name, image) => {
    setBusy(true); setError(null);
    try {
      const { food } = await api.estimateIngredient(name, image);
      setDraft({ ...blankFood(), ...food, default_portion: food.default_portion || food.basis });
      setText('');
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const readImage = async (blob) => {
    try {
      await lookup(null, await shrinkPhoto(blob));
    } catch (err) {
      setError(err.message);
    }
  };
  const pasteButton = async () => {
    setError(null);
    try {
      await readImage(await clipboardImage());
    } catch (err) {
      setError(err.message);
    }
  };
  // ⌘V of an image into the name box reads it as a label; text pastes as usual
  const pasteIntoBox = (e) => {
    const file = [...e.clipboardData.files].find(f => f.type.startsWith('image/'));
    if (!file) return;
    e.preventDefault();
    readImage(file);
  };

  return (
    <>
      <p className="vol-note">Once it's in My foods you log it by amount, and the figures scale from its label.</p>
      {!draft && (
        <form className="nut-quick" onSubmit={e => { e.preventDefault(); if (text.trim()) lookup(text); }}>
          <CameraButton label="📷 From a label" title="Photograph the nutrition panel" disabled={busy}
                        onPhoto={img => lookup(null, img)} onError={setError} />
          <button type="button" className="nut-btn nut-btn-plain" disabled={busy} onClick={pasteButton}
                  title="Paste a copied image or screenshot of the nutrition panel">📋 Paste label</button>
          <input value={text} onChange={e => setText(e.target.value)} onPaste={pasteIntoBox} disabled={busy}
                 placeholder="or name it: avocado, semi-skimmed milk" aria-label="Ingredient to estimate" />
          <button type="submit" className="nut-btn" disabled={busy || !text.trim()}>{busy ? 'Reading…' : '✨ Estimate'}</button>
          <button type="button" className="nut-btn nut-btn-plain" disabled={busy} onClick={() => setDraft(blankFood())}>✎ Manual</button>
        </form>
      )}
      {busy && <div className="nut-note">Reading the label…</div>}
      {error && <div className="nut-error">{error}</div>}
      {draft && <FoodEditor key="new" initial={draft}
                            onDone={(changed, food) => { setDraft(null); if (changed) onSaved(food); }} />}
    </>
  );
}

// The library: ingredients from labels, estimates or typed in, and meals
function FoodsPanel({ refreshKey }) {
  const [foods, setFoods] = useState(null);
  const [meals, setMeals] = useState([]);
  const [query, setQuery] = useState('');
  const [editing, setEditing] = useState(null);   // {food} | {meal}
  const [error, setError] = useState(null);
  const [reload, setReload] = useState(0);

  useEffect(() => {
    let cancelled = false;
    Promise.all([api.getFoods(), api.getMeals()])
      .then(([f, m]) => { if (!cancelled) { setFoods(f.foods); setMeals(m.meals); } })
      .catch(err => { if (!cancelled) setError(err.message); });
    return () => { cancelled = true; };
  }, [reload, refreshKey]);

  const done = (changed) => { setEditing(null); if (changed) setReload(r => r + 1); };

  if (!foods) return <div className="vol-empty">{error || 'Loading…'}</div>;
  const shown = foods.filter(f => matches(f, query));
  return (
    <div className="nut-today">
      <section className="vol-card">
        <header className="vol-card-head"><h3>Add an ingredient</h3></header>
        <NewIngredient onSaved={() => setReload(r => r + 1)} />
      </section>

      <section className="vol-card">
        <header className="vol-card-head"><h3>My foods</h3><span className="nut-dim">{foods.length}</span></header>
        {editing?.food && <FoodEditor key={editing.food.id} initial={editing.food} onDone={done} />}
        <input className="nut-search" value={query} onChange={e => setQuery(e.target.value)} placeholder="Search your foods…" aria-label="Search your foods" />
        {shown.length === 0 && <div className="vol-empty">{foods.length ? 'No match.' : 'No ingredients yet. Photograph a label to add your first.'}</div>}
        <ul className="nut-list">
          {shown.map(f => (
            <li key={f.id} className="nut-entry" role="button" tabIndex={0} onClick={() => setEditing({ food: f })}
                onKeyDown={e => e.key === 'Enter' && setEditing({ food: f })}>
              <span>{f.name}{f.brand && <span className="nut-dim"> · {f.brand}</span>}<SourceBadge source={f.source} confidence={f.confidence} />
                {f.schedule && <span className="nut-dim"> · supplement</span>}</span>
              <span className="nut-dim">{fmt(f.calories)} kcal/100 {f.basis}{f.portions.length ? ` · ${f.portions.map(p => `${p.name} ${p.amount}${f.basis}`).join(', ')}` : ''}</span>
            </li>
          ))}
        </ul>
      </section>

      <section className="vol-card">
        <header className="vol-card-head"><h3>My meals</h3></header>
        <p className="vol-note">Build one in Day → Add food and tap "☆ Save as a meal". Meals follow your ingredients: correct the bread and every meal with bread is corrected.</p>
        {editing?.meal && <MealEditor key={editing.meal.id} meal={editing.meal} foods={foods} onDone={done} />}
        <ul className="nut-list">
          {meals.map(m => (
            <li key={m.id} className="nut-entry" role="button" tabIndex={0} onClick={() => setEditing({ meal: m })}
                onKeyDown={e => e.key === 'Enter' && setEditing({ meal: m })}>
              <span>{m.name}{m.meal_time && <span className="nut-dim"> · {m.meal_time}</span>}</span>
              <span className="nut-dim">{m.items.map(i => i.food_name).join(', ')} · {fmt(m.calories)} kcal</span>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

function Targets({ target, rails, onSaved, onAskCoach }) {
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({});
  const [error, setError] = useState(null);
  const fields = [['kcal_target', 'kcal'], ['protein_g', 'protein g'], ['carbs_g', 'carbs g'], ['fat_g', 'fat g'],
                  ['deficit_kcal', 'deficit kcal'], ['goal_weight_kg', 'goal kg']];
  const start = () => { setForm(Object.fromEntries(fields.map(([k]) => [k, target?.[k] ?? '']))); setError(null); setOpen(true); };
  const save = async () => {
    try {
      const body = Object.fromEntries(Object.entries(form).map(([k, v]) => [k, v === '' ? null : Number(v)]));
      await api.setNutritionTargets(body);
      setOpen(false);
      onSaved();
    } catch (err) {
      setError(err.message);
    }
  };
  return (
    <div className="nut-targets">
      {!open && (
        <span className="nut-target-links">
          <button className="nut-link" onClick={start}>{target ? 'Edit targets' : 'Set targets'}</button>
          {onAskCoach && <button className="nut-link" onClick={() => onAskCoach(target
            ? 'Review my nutrition targets against my weight trend, recovery and training, and propose any changes.'
            : 'Set my nutrition targets: calories, protein, carbs and fat, based on my weight, maintenance, recovery and training.')}>
            💬 {target ? 'Ask the coach to review them' : 'Ask the coach to set them'}</button>}
        </span>
      )}
      {open && (
        <div className="nut-target-form">
          {fields.map(([k, label]) => (
            <label key={k}>{label}
              <input type="number" inputMode="decimal" value={form[k]} onChange={e => setForm({ ...form, [k]: e.target.value })} />
            </label>
          ))}
          <div className="nut-note">
            Lowest allowed {fmt(rails?.kcal_floor)} kcal; deficit at most {fmt(rails?.max_deficit_kcal)} kcal/day
            ({rails?.max_loss_kg_per_week} kg a week){rails?.maintenance_kcal ? `; maintenance ~${fmt(rails.maintenance_kcal)} kcal (${rails.maintenance_basis})` : ''}.
          </div>
          {error && <div className="nut-error">{error}</div>}
          <div className="nut-draft-actions">
            <button className="nut-btn" onClick={save}>Save targets</button>
            <button className="nut-btn nut-btn-plain" onClick={() => setOpen(false)}>Cancel</button>
          </div>
        </div>
      )}
    </div>
  );
}

function sessionText(t) {
  if (!t) return null;
  if (t.race) return 'Race day';
  if (t.planned && !t.planned.skipped && t.planned.type !== 'rest') {
    return `${cap(t.planned.type)}${t.planned.distance_km ? ` ${t.planned.distance_km} km` : ''}`;
  }
  if (t.activities?.length) return t.activities.map(a => `${a.type.replace(/_/g, ' ')}${a.km ? ` ${a.km} km` : ''}`).join(', ');
  return 'Rest';
}

function TodayPanel({ date, setDate, today, refreshKey, onOpenChat }) {
  const [day, setDay] = useState(null);
  const [foods, setFoods] = useState([]);
  const [error, setError] = useState(null);
  const [reload, setReload] = useState(0);
  const refresh = () => setReload(r => r + 1);

  useEffect(() => {
    let cancelled = false;
    Promise.all([api.getNutritionDay(date), api.getFoods()])
      .then(([d, f]) => { if (!cancelled) { setDay(d); setFoods(f.foods); setError(null); } })
      .catch(err => { if (!cancelled) setError(err.message); });
    return () => { cancelled = true; };
  }, [date, reload, refreshKey]);

  if (error) return <div className="vol-empty">{error}</div>;
  if (!day) return <div className="vol-empty">Loading…</div>;

  const toggleSupplement = async (s) => {
    await api.setSupplement(s.id, date, !s.taken);
    refresh();
  };
  const foodById = Object.fromEntries(foods.map(f => [f.id, f]));

  const groups = {};
  day.entries.forEach(e => { groups[e.group_id] = (groups[e.group_id] || 0) + 1; });
  const byMeal = MEALS.map(m => [m, day.entries.filter(e => e.meal_time === m).map(e => ({ ...e, group_size: groups[e.group_id] }))])
    .filter(([, es]) => es.length);
  const t = day.target, totals = day.totals, exp = day.expenditure;

  return (
    <div className="nut-today">
      <div className="nut-daynav">
        <button className="nut-btn nut-btn-plain" onClick={() => setDate(addDays(date, -1))} aria-label="Previous day">‹</button>
        <b>{date === today ? `Today · ${dayLabel(date)}` : dayLabel(date)}</b>
        <button className="nut-btn nut-btn-plain" onClick={() => setDate(addDays(date, 1))} disabled={date >= today} aria-label="Next day">›</button>
        {date !== today && <button className="nut-link" onClick={() => setDate(today)}>Back to today</button>}
      </div>

      {day.guardrail?.pause_deficit && (
        <div className="nut-alert" role="alert">
          <b>Recovery markers are down:</b> {day.guardrail.reasons.join('; ')}. Eat at maintenance, not in a deficit, until they recover.
          {onOpenChat && <button className="vol-ask" onClick={() => onOpenChat('My recovery markers are flagging a pause on my calorie deficit. What should I eat while they recover?')}>💬 Ask the coach</button>}
        </div>
      )}

      <section className="vol-card">
        <div className="nut-rings">
          {MACROS.map(m => <Ring key={m.key} value={totals[m.key] || 0} target={t?.[m.target]} label={m.label}
                                 unit={m.unit} color={m.color} track={m.track} />)}
        </div>
        <p className="vol-note">
          {!exp ? 'No Garmin expenditure for this day yet'
            : exp.complete
              ? <>Garmin: {fmt(exp.total)} kcal out ({fmt(exp.bmr)} resting + {fmt(exp.active)} active)</>
              : <>Garmin: {fmt(exp.total)} kcal out so far, counting a full day's resting calories ({fmt(exp.bmr)}) + {fmt(exp.active)} active</>}
          {day.protein_per_kg != null && totals.protein > 0 && <> · protein {day.protein_per_kg} g/kg</>}
          {totals.estimated_share > 0 && <> · {Math.round(totals.estimated_share * 100)}% of kcal estimated</>}
        </p>
        <p className="vol-note">
          {cap(day.training.kind === 'key' ? 'key session' : day.training.kind)} day: {sessionText(day.training)}
          {date === today && day.tomorrow && <> · tomorrow: <b>{sessionText(day.tomorrow)}</b></>}
        </p>
        <Targets target={t} rails={day.rails} onSaved={refresh} onAskCoach={onOpenChat} />
      </section>

      <AddFood date={date} foods={foods} meals={day.meals} onSaved={refresh} />

      {day.supplements.length > 0 && (
        <section className="vol-card">
          <header className="vol-card-head"><h3>Supplements</h3></header>
          <div className="nut-supps">
            {day.supplements.map(s => (
              <label key={s.id} className={s.due ? '' : 'nut-dim'}>
                <input type="checkbox" checked={s.taken} onChange={() => toggleSupplement(s)} />
                {s.name} <span className="nut-dim">{s.dose} · {SCHEDULES[s.schedule]}{!s.due && ' · not today'}</span>
              </label>
            ))}
          </div>
        </section>
      )}

      <section className="vol-card">
        <header className="vol-card-head">
          <h3>Logged</h3>
          <a className="nut-link" href={api.nutritionExportUrl()}>Export CSV</a>
        </header>
        {byMeal.length === 0 && <div className="vol-empty">Nothing logged yet.</div>}
        {byMeal.map(([meal, es]) => (
          <div key={meal} className="nut-meal">
            <div className="nut-meal-head">{cap(meal)} <span className="nut-dim">{fmt(es.reduce((s, e) => s + (e.calories || 0), 0))} kcal</span></div>
            <ul>{es.map(e => <EntryRow key={e.id} entry={e} food={foodById[e.food_id]} onChanged={refresh} />)}</ul>
          </div>
        ))}
      </section>
    </div>
  );
}

// Intake against expenditure (bars), weight (7-day average over weigh-ins)
// and each day's training, in one SVG so one hover marker covers all three
function WeekChart({ days }) {
  const svgRef = useRef(null);
  const [hover, setHover] = useState(null);
  const w = 900, L = 44, R = 10;
  const top = { y: 10, h: 150 }, mid = { y: 190, h: 90 }, low = { y: 300, h: 22 };
  const h = low.y + low.h + 20;
  const slot = (w - L - R) / days.length;
  const cx = (i) => L + slot * (i + 0.5);

  const kcal = days.flatMap(d => [d.intake_kcal, d.expenditure_kcal]).filter(v => v != null);
  const kHi = Math.ceil((Math.max(2500, ...kcal) + 100) / 500) * 500;
  const ky = (v) => top.y + top.h * (1 - v / kHi);
  const kg = days.flatMap(d => [d.weight_kg, d.weight_7d_kg]).filter(v => v != null);
  const gLo = kg.length ? Math.floor(Math.min(...kg) - 0.5) : 0, gHi = kg.length ? Math.ceil(Math.max(...kg) + 0.5) : 1;
  const gy = (v) => mid.y + mid.h * (1 - (v - gLo) / (gHi - gLo));

  let path = '', open = false;
  days.forEach((d, i) => {
    if (d.weight_7d_kg == null) { open = false; return; }
    path += `${open ? 'L' : 'M'}${cx(i).toFixed(1)},${gy(d.weight_7d_kg).toFixed(1)}`;
    open = true;
  });

  const move = (e) => {
    const r = svgRef.current.getBoundingClientRect();
    const i = Math.floor(((e.clientX - r.left) * (w / r.width) - L) / slot);
    setHover(Math.max(0, Math.min(days.length - 1, i)));
  };
  const bw = Math.min(14, slot * 0.36);
  const every = Math.ceil(days.length / 10);

  const tip = () => {
    const d = days[hover];
    const lines = [dayLabel(d.date),
      d.logged ? `in ${fmt(d.intake_kcal)} kcal` : 'not logged',
      `out ${fmt(d.expenditure_kcal)} kcal${d.expenditure_complete === false ? ' so far' : ''}`,
      d.balance_kcal != null && `balance ${d.balance_kcal > 0 ? '+' : ''}${fmt(d.balance_kcal)}`,
      d.weight_kg != null && `weight ${d.weight_kg} kg`,
      sessionText(d.training)].filter(Boolean);
    const boxW = Math.max(...lines.map(t => t.length)) * 7 + 14, boxH = lines.length * 16 + 10;
    const x = cx(hover) + 12 + boxW > w - R ? cx(hover) - 12 - boxW : cx(hover) + 12;
    return (
      <g pointerEvents="none">
        <line x1={cx(hover)} x2={cx(hover)} y1={top.y} y2={low.y + low.h} stroke="#111827" strokeDasharray="3 3" />
        <rect x={x} y={top.y} width={boxW} height={boxH} rx="6" fill="#fff" stroke="#E5E7EB" />
        {lines.map((t, j) => <text key={j} x={x + 7} y={top.y + 20 + j * 16} className="nut-tip">{t}</text>)}
      </g>
    );
  };

  return (
    <svg ref={svgRef} viewBox={`0 0 ${w} ${h}`} className="vol-svg" role="img"
         aria-label="Daily intake against Garmin expenditure, weight and training"
         onPointerMove={move} onPointerLeave={() => setHover(null)}>
      {[0, kHi / 2, kHi].map(v => (
        <g key={v}><line x1={L} x2={w - R} y1={ky(v)} y2={ky(v)} stroke={COLOR.grid} />
          <text x={L - 6} y={ky(v) + 4} textAnchor="end" className="vol-axis">{fmt(v)}</text></g>
      ))}
      {days.map((d, i) => (
        <g key={d.date}>
          {d.intake_kcal != null && <rect x={cx(i) - bw - 1} y={ky(d.intake_kcal)} width={bw} height={top.y + top.h - ky(d.intake_kcal)} fill={COLOR.intake} />}
          {d.expenditure_kcal != null && <rect x={cx(i) + 1} y={ky(d.expenditure_kcal)} width={bw} height={top.y + top.h - ky(d.expenditure_kcal)}
                                               fill={COLOR.out} opacity={d.expenditure_complete ? 1 : 0.45} />}
          {i % every === 0 && <text x={cx(i)} y={top.y + top.h + 14} textAnchor="middle" className="vol-axis">{shortDate(d.date)}</text>}
        </g>
      ))}
      {kg.length > 0 && [gLo, gHi].map(v => (
        <g key={v}><line x1={L} x2={w - R} y1={gy(v)} y2={gy(v)} stroke={COLOR.grid} />
          <text x={L - 6} y={gy(v) + 4} textAnchor="end" className="vol-axis">{v} kg</text></g>
      ))}
      {days.map((d, i) => d.weight_kg != null && <circle key={d.date} cx={cx(i)} cy={gy(d.weight_kg)} r="3" fill={COLOR.weightDot} />)}
      <path d={path} stroke={COLOR.weight} strokeWidth="2.5" fill="none" />
      {!kg.length && <text x={L} y={mid.y + mid.h / 2} className="vol-axis">No weigh-ins in this period</text>}
      {days.map((d, i) => {
        const k = d.training.kind;
        return k !== 'rest' && <rect key={d.date} x={cx(i) - slot * 0.4} y={low.y} width={slot * 0.8} height={low.h} rx="4"
                                     fill={k === 'key' ? COLOR.key : COLOR.training} opacity={k === 'key' ? 0.85 : 0.5} />;
      })}
      <text x={L - 6} y={low.y + 15} textAnchor="end" className="vol-axis">train</text>
      <rect x={L} y={top.y} width={w - L - R} height={low.y + low.h - top.y} fill="transparent" />
      {hover != null && tip()}
    </svg>
  );
}

function WeekPanel({ refreshKey, onOpenChat }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    let cancelled = false;
    api.getNutritionWeek(28)
      .then(d => { if (!cancelled) setData(d); })
      .catch(err => { if (!cancelled) setError(err.message); });
    return () => { cancelled = true; };
  }, [refreshKey]);

  if (error) return <div className="vol-empty">{error}</div>;
  if (!data) return <div className="vol-empty">Loading…</div>;
  const s = data.summary, wt = data.weight, last7 = data.last_7_days, obs = data.observed_maintenance;
  const stat = (value, label, foot) => (
    <div><div className="vol-summary-value">{value}</div><div className="vol-summary-label">{label}</div>
      {foot && <div className="vol-summary-foot">{foot}</div>}</div>
  );
  return (
    <div className="nut-week">
      {s.guardrail?.pause_deficit && <div className="nut-alert" role="alert"><b>Recovery markers are down:</b> {s.guardrail.reasons.join('; ')}.</div>}
      {s.warnings.map((w, i) => <div key={i} className="nut-alert nut-alert-soft">{w.message} ({shortDate(w.date)})</div>)}
      <section className="vol-card vol-summary">
        <header className="vol-card-head"><h3>Last 7 days</h3></header>
        <div className="vol-summary-stats">
          {stat(data.balance_7d_kcal != null ? `${data.balance_7d_kcal > 0 ? '+' : ''}${fmt(data.balance_7d_kcal)}` : '—', 'kcal/day balance',
                last7.logged_days < 4 ? `only ${last7.logged_days} of 7 days logged` : `${last7.logged_days} of 7 days logged`)}
          {stat(s.averages ? fmt(s.averages.calories) : '—', 'kcal/day eaten', s.target?.kcal_target ? `target ${fmt(s.target.kcal_target)}` : null)}
          {stat(s.averages?.protein_per_kg ?? '—', 'g protein per kg', s.averages ? `${fmt(s.averages.protein)} g/day` : null)}
          {stat(wt.rate_kg_per_week != null ? `${wt.rate_kg_per_week > 0 ? '+' : ''}${wt.rate_kg_per_week}` : '—', 'kg per week',
                wt.rate_kg_per_week == null ? 'needs 3 weeks of weigh-ins' : wt.eta ? `goal ~${shortDate(wt.eta.date)}` : `${wt.current_kg_7d} kg (7-day)`)}
          {stat(obs.kcal ? fmt(obs.kcal) : '—', 'kcal maintenance (observed)',
                obs.kcal ? `Garmin says ${fmt(obs.garmin_kcal)}` : `after 21 logged days (${obs.logged_days} so far)`)}
        </div>
      </section>
      <section className="vol-card">
        <header className="vol-card-head">
          <h3>Intake, expenditure and weight, last 4 weeks</h3>
          {onOpenChat && <button className="vol-ask" onClick={() => onOpenChat('Looking at my food log, Garmin expenditure and weight trend over the last 4 weeks, how is my fat loss going, and am I fuelling my key sessions well?')}>💬 Ask the coach</button>}
        </header>
        <p className="vol-note">
          Eaten against Garmin's resting + active calories each day (paler while the day is under way), the 7-day weight average over your weigh-ins, and key sessions in red.{' '}
          <span className="vol-legend">
            <span><i style={{ background: COLOR.intake }} />eaten</span>
            <span><i style={{ background: COLOR.out }} />burned</span>
            <span><i style={{ background: COLOR.weight }} />weight 7-day</span>
            <span><i style={{ background: COLOR.key }} />key session</span>
          </span>
        </p>
        <WeekChart days={data.days} />
      </section>
    </div>
  );
}

function NutritionView({ onOpenChat, refreshKey }) {
  const today = isoDay(new Date());
  const [view, setView] = useState('today');
  const [date, setDate] = useState(today);
  return (
    <div className="nutrition-view">
      <div className="nut-header">
        <h2>🥣 Nutrition</h2>
        <div className="vol-sports">
          <button className={`vol-sport ${view === 'today' ? 'active' : ''}`} onClick={() => setView('today')}>Day</button>
          <button className={`vol-sport ${view === 'week' ? 'active' : ''}`} onClick={() => setView('week')}>Trends</button>
          <button className={`vol-sport ${view === 'foods' ? 'active' : ''}`} onClick={() => setView('foods')}>Foods</button>
        </div>
      </div>
      {view === 'today' && <TodayPanel date={date} setDate={setDate} today={today} refreshKey={refreshKey} onOpenChat={onOpenChat} />}
      {view === 'week' && <WeekPanel refreshKey={refreshKey} onOpenChat={onOpenChat} />}
      {view === 'foods' && <FoodsPanel refreshKey={refreshKey} />}
    </div>
  );
}

export default NutritionView;
