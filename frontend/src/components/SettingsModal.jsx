import { useState, useEffect } from 'react';
import { api } from '../api';
import AIKeysSection from './AIKeysSection';
import GarminKeySection from './GarminKeySection';
import ClaudeCodeSection from './ClaudeCodeSection';
import AIUsageSection from './AIUsageSection';
import ShoesSection from './ShoesSection';
import UsersSection from './UsersSection';

// The AGPL asks that people using the app over a network be offered its source
const SOURCE_URL = 'https://github.com/cmcs/coachmydata';
const LICENSE_URL = 'https://www.gnu.org/licenses/agpl-3.0.html';
import './SettingsModal.css';

// Common kit; anything else goes in as a custom item. Stored on the athlete
// profile as equipment_json = [{item, label, note}], which the coach reads.
const EQUIPMENT = [
  { item: 'dumbbells', label: 'Dumbbells', hint: 'e.g. pairs 3, 5, 10, 12.5 kg' },
  { item: 'kettlebell', label: 'Kettlebell', hint: 'weights' },
  { item: 'barbell_rack', label: 'Barbell + rack', hint: 'plates up to…' },
  { item: 'bench', label: 'Bench' },
  { item: 'leg_curl_extension', label: 'Leg curl / extension', hint: 'bench attachment or machine' },
  { item: 'pull_up_bar', label: 'Pull-up bar' },
  { item: 'resistance_bands', label: 'Resistance bands' },
  { item: 'rowing_erg', label: 'Rowing erg' },
  { item: 'bike', label: 'Bike / turbo' },
  { item: 'treadmill', label: 'Treadmill' },
  { item: 'gym', label: 'Gym access' },
  { item: 'pool', label: 'Pool' },
];

const SPORTS = [
  { id: 'running', label: 'Running' },
  { id: 'rowing', label: 'Rowing' },
];

function SettingsModal({ isOpen, onClose, onOpenCoachingPrompt, onProfileChanged, user }) {
  const [garminEmail, setGarminEmail] = useState('');
  const [garminPassword, setGarminPassword] = useState('');
  const [hasPassword, setHasPassword] = useState(false);
  const [garminKey, setGarminKey] = useState(null);  // {saved, refused}, once a login is saved
  const [lastSync, setLastSync] = useState(null);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState('');
  const [sport, setSport] = useState('running');
  const [sportError, setSportError] = useState('');
  const [optionalMinutes, setOptionalMinutes] = useState(25);
  const [strengthGoal, setStrengthGoal] = useState('');
  const [savedGoal, setSavedGoal] = useState('');
  const [country, setCountry] = useState('');
  const [savedCountry, setSavedCountry] = useState('');
  // {item: {label, note}} for everything the athlete has
  const [equipment, setEquipment] = useState({});
  const [customItem, setCustomItem] = useState('');
  const [equipmentState, setEquipmentState] = useState('');  // '', 'saving', 'saved', 'error'

  useEffect(() => {
    if (!isOpen) return;
    setLoading(true);
    setError('');
    setSaved(false);
    api.get('/api/settings')
      .then(data => {
        setGarminEmail(data.garmin_email || '');
        setHasPassword(data.has_password || false);
        setLastSync(data.last_sync);
        setGarminKey(data.has_password ? { saved: data.has_key, refused: data.key_refused } : null);
        setGarminPassword('');
      })
      .catch(() => setError('Failed to load settings'))
      .finally(() => setLoading(false));
    // No profile yet (null) means the default, running
    api.get('/api/athlete-profile')
      .then(profile => {
        setSport(profile?.primary_sport || 'running');
        setOptionalMinutes(profile?.optional_session_minutes || 25);
        setStrengthGoal(profile?.strength_goal || '');
        setSavedGoal(profile?.strength_goal || '');
        setCountry(profile?.country || '');
        setSavedCountry(profile?.country || '');
        const owned = {};
        for (const e of profile?.equipment_json || []) {
          if (e?.item) owned[e.item] = { label: e.label || e.item, note: e.note || '' };
        }
        setEquipment(owned);
        setEquipmentState('');
      })
      .catch(() => {});
  }, [isOpen]);

  const handleSportChange = async (id) => {
    if (id === sport) return;
    const previous = sport;
    setSport(id);
    setSportError('');
    try {
      const result = await api.put('/api/athlete-profile', { primary_sport: id });
      if (!result.success) throw new Error(result.error);
      onProfileChanged?.();
    } catch {
      setSport(previous);
      setSportError('Could not save. Please try again.');
    }
  };

  const handleSave = async (e) => {
    e.preventDefault();
    setSaving(true);
    setError('');
    setSaved(false);
    try {
      const body = { garmin_email: garminEmail };
      if (garminPassword) body.garmin_password = garminPassword;
      const result = await api.put('/api/settings', body);
      if (result.success) {
        setSaved(true);
        setHasPassword(true);
        setGarminKey(prev => prev || { saved: false, refused: false });
        setGarminPassword('');
        setTimeout(() => setSaved(false), 3000);
      } else {
        setError(result.error || 'Save failed');
      }
    } catch {
      setError('Save failed. Please try again.');
    } finally {
      setSaving(false);
    }
  };

  const handleMinutesChange = async (value) => {
    const previous = optionalMinutes;
    setOptionalMinutes(value);
    setSportError('');
    try {
      const result = await api.put('/api/athlete-profile', { optional_session_minutes: value });
      if (!result.success) throw new Error(result.error);
    } catch {
      setOptionalMinutes(previous);
      setSportError('Could not save. Please try again.');
    }
  };

  // Saved on blur; the server only regenerates today's session when it changed
  const handleGoalBlur = async () => {
    const value = strengthGoal.trim();
    if (value === savedGoal) return;
    setSportError('');
    try {
      const result = await api.put('/api/athlete-profile', { strength_goal: value });
      if (!result.success) throw new Error(result.error);
      setSavedGoal(value);
      setStrengthGoal(value);
    } catch {
      setSportError('Could not save your strength goal. Please try again.');
    }
  };

  const handleCountryBlur = async () => {
    const value = country.trim();
    if (value === savedCountry) return;
    setSportError('');
    try {
      const result = await api.put('/api/athlete-profile', { country: value });
      if (!result.success) throw new Error(result.error);
      setSavedCountry(value);
      setCountry(value);
    } catch {
      setSportError('Could not save your country. Please try again.');
    }
  };

  const toggleEquipment = (item, label) => {
    setEquipment(prev => {
      const next = { ...prev };
      if (next[item]) delete next[item];
      else next[item] = { label, note: '' };
      return next;
    });
    setEquipmentState('');
  };

  const setEquipmentNote = (item, note) => {
    setEquipment(prev => ({ ...prev, [item]: { ...prev[item], note } }));
    setEquipmentState('');
  };

  const addCustomEquipment = () => {
    const label = customItem.trim();
    if (!label) return;
    setEquipment(prev => ({ ...prev, [label.toLowerCase()]: { label, note: '' } }));
    setCustomItem('');
    setEquipmentState('');
  };

  const saveEquipment = async () => {
    setEquipmentState('saving');
    const equipment_json = Object.entries(equipment).map(([item, { label, note }]) => (
      note.trim() ? { item, label, note: note.trim() } : { item, label }
    ));
    try {
      const result = await api.put('/api/athlete-profile', { equipment_json });
      if (!result.success) throw new Error(result.error);
      setEquipmentState('saved');
      onProfileChanged?.();
    } catch {
      setEquipmentState('error');
    }
  };

  const customItems = Object.keys(equipment).filter(item => !EQUIPMENT.some(e => e.item === item));

  if (!isOpen) return null;

  const formatSync = (iso) => {
    if (!iso) return 'Never';
    const d = new Date(iso);
    return d.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
  };

  return (
    <div className="settings-overlay" onClick={onClose}>
      <div className="settings-modal" onClick={e => e.stopPropagation()}>
        <div className="settings-header">
          <h2>Settings</h2>
          <button className="settings-close" onClick={onClose}>✕</button>
        </div>

        <div className="settings-body">
          {loading ? (
            <div className="settings-loading">Loading…</div>
          ) : (
            <>
              <section className="settings-section">
                <h3>Garmin Connection</h3>
                <div className="settings-sync-status">
                  <span className={`sync-dot ${hasPassword ? 'connected' : 'disconnected'}`} />
                  <span>{hasPassword ? 'Connected' : 'Not connected'}</span>
                  {lastSync && <span className="last-sync-time">Last sync: {formatSync(lastSync)}</span>}
                </div>

                <form onSubmit={handleSave} className="settings-form">
                  <div className="form-group">
                    <label htmlFor="s-email">Garmin email</label>
                    <input
                      id="s-email"
                      type="email"
                      value={garminEmail}
                      onChange={e => setGarminEmail(e.target.value)}
                      placeholder="your@email.com"
                      required
                    />
                  </div>

                  <div className="form-group">
                    <label htmlFor="s-password">
                      Garmin password
                      {hasPassword && <span className="field-hint"> — leave blank to keep existing</span>}
                    </label>
                    <input
                      id="s-password"
                      type="password"
                      value={garminPassword}
                      onChange={e => setGarminPassword(e.target.value)}
                      placeholder={hasPassword ? '••••••••' : 'Enter password'}
                      required={!hasPassword}
                      autoComplete="new-password"
                    />
                    <small className="form-help">Encrypted and stored on your server</small>
                  </div>

                  {error && <div className="settings-error">{error}</div>}

                  <div className="settings-actions">
                    <button
                      type="submit"
                      className="btn-primary"
                      disabled={saving || !garminEmail}
                    >
                      {saving ? 'Saving…' : saved ? '✓ Saved' : 'Save'}
                    </button>
                  </div>
                </form>

                {garminKey && (
                  <GarminKeySection hasKey={garminKey.saved} refused={garminKey.refused}
                                    onChanged={saved => setGarminKey({ saved, refused: false })} />
                )}
              </section>

              <section className="settings-section">
                <h3>Training focus</h3>
                <p className="settings-section-desc">
                  Your primary sport is what the coach and dashboard focus on; everything else counts as cross-training.
                </p>
                <div className="sport-toggle" role="radiogroup" aria-label="Primary sport">
                  {SPORTS.map(s => (
                    <button
                      key={s.id}
                      type="button"
                      role="radio"
                      aria-checked={sport === s.id}
                      className={`sport-btn ${sport === s.id ? 'active' : ''}`}
                      onClick={() => handleSportChange(s.id)}
                    >
                      {s.label}
                    </button>
                  ))}
                </div>
                <label className="optional-length">
                  Optional sessions up to
                  <select value={optionalMinutes} onChange={e => handleMinutesChange(Number(e.target.value))}>
                    {[15, 20, 25, 30, 45].map(m => <option key={m} value={m}>{m} min</option>)}
                  </select>
                </label>
                <label className="strength-goal">
                  Strength goal
                  <textarea
                    rows={2}
                    value={strengthGoal}
                    onChange={e => setStrengthGoal(e.target.value)}
                    onBlur={handleGoalBlur}
                    placeholder="e.g. 5 strict chin-ups"
                  />
                  <span className="strength-goal-hint">
                    Optional. Strength days build towards this as well as your sport. Saves when you click away.
                  </span>
                </label>
                <label className="strength-goal">
                  Country
                  <input
                    type="text"
                    value={country}
                    onChange={e => setCountry(e.target.value)}
                    onBlur={handleCountryBlur}
                    placeholder="e.g. Ireland"
                    autoComplete="country-name"
                  />
                  <span className="strength-goal-hint">
                    Optional. Food estimates and the coach go by what's usual there. Saves when you click away.
                  </span>
                </label>
                {sportError && <div className="settings-error">{sportError}</div>}
              </section>

              <section className="settings-section">
                <h3>Equipment</h3>
                <p className="settings-section-desc">
                  What you can train with. The coach only suggests strength and cross-training you can do with this.
                </p>
                <div className="equipment-list">
                  {[...EQUIPMENT, ...customItems.map(item => ({ item, label: equipment[item].label }))].map(e => {
                    const owned = Boolean(equipment[e.item]);
                    return (
                      <div key={e.item} className={`equipment-item ${owned ? 'owned' : ''}`}>
                        <label className="equipment-check">
                          <input type="checkbox" checked={owned} onChange={() => toggleEquipment(e.item, e.label)} />
                          {e.label}
                        </label>
                        {owned && (
                          <input
                            type="text"
                            className="equipment-note"
                            value={equipment[e.item].note}
                            onChange={ev => setEquipmentNote(e.item, ev.target.value)}
                            placeholder={e.hint || 'details (optional)'}
                            aria-label={`${e.label} details`}
                          />
                        )}
                      </div>
                    );
                  })}
                </div>
                <div className="equipment-add">
                  <input
                    type="text"
                    value={customItem}
                    onChange={e => setCustomItem(e.target.value)}
                    onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); addCustomEquipment(); } }}
                    placeholder="Add other…"
                    aria-label="Add other equipment"
                  />
                  <button type="button" className="btn-secondary" onClick={addCustomEquipment} disabled={!customItem.trim()}>Add</button>
                </div>
                <div className="equipment-save">
                  <button type="button" className="btn-primary" onClick={saveEquipment} disabled={equipmentState === 'saving'}>
                    {equipmentState === 'saving' ? 'Saving…' : 'Save equipment'}
                  </button>
                  {equipmentState === 'saved' && <span className="equipment-saved">Saved</span>}
                  {equipmentState === 'error' && <span className="settings-error">Could not save. Please try again.</span>}
                </div>
              </section>

              <ShoesSection />

              {user?.is_admin && <AIKeysSection />}

              <ClaudeCodeSection />

              <AIUsageSection />

              {user?.is_admin && <UsersSection me={user} />}

              <section className="settings-section settings-section-secondary">
                <h3>AI Coach</h3>
                <p className="settings-section-desc">See the instructions the coach gets at the start of a chat, with your details filled in.</p>
                <button className="btn-secondary" onClick={() => { onClose(); onOpenCoachingPrompt(); }}>
                  View coaching prompt →
                </button>
              </section>

              <section className="settings-section settings-section-secondary">
                <h3>About</h3>
                <p className="settings-section-desc">Version: {user?.version || 'built from source'}</p>
                <p className="settings-section-desc">
                  CoachMyData is free software under the{' '}
                  <a href={LICENSE_URL} target="_blank" rel="noopener noreferrer">GNU AGPL v3.0 or later</a>.
                  Garmin data downloaded with{' '}
                  <a href="https://github.com/nrvim/garmin-givemydata" target="_blank" rel="noopener noreferrer">garmin-givemydata</a>.{' '}
                  <a href={SOURCE_URL} target="_blank" rel="noopener noreferrer">Source code</a>
                </p>
              </section>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

export default SettingsModal;
