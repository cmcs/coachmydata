import { useState, useEffect } from 'react';
import { api } from '../api';
import './PromptEditor.css';

function PromptEditor({ isOpen, onClose }) {
  const [prompt, setPrompt] = useState('');
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState('');

  useEffect(() => {
    if (isOpen) {
      loadPrompt();
    }
  }, [isOpen]);

  const loadPrompt = async () => {
    try {
      const data = await api.getCoachingPrompt();
      setPrompt(data.prompt);
    } catch (error) {
      console.error('Failed to load prompt:', error);
      setMessage('Failed to load prompt');
    } finally {
      setLoading(false);
    }
  };

  const handleSave = async () => {
    setSaving(true);
    setMessage('');

    try {
      await api.updateCoachingPrompt(prompt);
      setMessage('✓ Saved successfully');
      setTimeout(() => setMessage(''), 3000);
    } catch (error) {
      console.error('Failed to save:', error);
      setMessage('Failed to save prompt');
    } finally {
      setSaving(false);
    }
  };

  const handleReset = async () => {
    if (!confirm('Reset to default instructions? Your custom instructions will be deleted.')) {
      return;
    }

    setSaving(true);
    setMessage('');

    try {
      const data = await api.resetCoachingPrompt();
      setPrompt(data.prompt);
      setMessage('✓ Reset to default');
      setTimeout(() => setMessage(''), 3000);
    } catch (error) {
      console.error('Failed to reset:', error);
      setMessage('Failed to reset prompt');
    } finally {
      setSaving(false);
    }
  };

  if (!isOpen) return null;

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-content" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h2>⚙️ AI Coaching Instructions</h2>
          <button className="close-btn" onClick={onClose}>✕</button>
        </div>

        <div className="modal-body">
          {loading ? (
            <div className="loading-spinner">Loading...</div>
          ) : (
            <>
              <p className="modal-description">
                Customize how the AI coach responds. These instructions guide the AI's personality,
                coaching style, and how it uses your training data.
              </p>

              <div className="info-box">
                <strong>💡 Dynamic Variables:</strong>
                <p>These are replaced automatically in each conversation:</p>
                <ul>
                  <li><code>{'{current_date}'}</code> / <code>{'{season}'}</code> / <code>{'{season_context}'}</code></li>
                  <li><code>{'{sport_intro}'}</code> / <code>{'{sport_focus}'}</code> / <code>{'{sport_closing}'}</code> — running or rowing coach text, per athlete's primary sport</li>
                  <li><code>{'{athlete_name}'}</code> / <code>{'{age}'}</code> / <code>{'{gender}'}</code> / <code>{'{location}'}</code></li>
                  <li><code>{'{active_goals}'}</code> — every active goal, and which one the training plan is for</li>
                  <li><code>{'{primary_goal}'}</code> / <code>{'{next_race_name}'}</code> / <code>{'{next_race_date}'}</code> / <code>{'{weeks_to_race}'}</code></li>
                  <li><code>{'{last_race_name}'}</code> / <code>{'{last_race_time}'}</code> / <code>{'{last_race_date}'}</code></li>
                  <li><code>{'{current_vdot}'}</code> / <code>{'{vdot_source}'}</code> / <code>{'{garmin_vo2max}'}</code> / <code>{'{garmin_5k_prediction}'}</code></li>
                  <li><code>{'{resting_hr_7d}'}</code> / <code>{'{hrv_status}'}</code> / <code>{'{hrv_streak}'}</code> / <code>{'{body_battery_wake}'}</code></li>
                  <li><code>{'{avg_weekly_km_4w}'}</code> / <code>{'{current_week_km}'}</code> / <code>{'{avg_runs_per_week_4w}'}</code></li>
                  <li><code>{'{days_since_quality}'}</code> / <code>{'{days_since_race}'}</code> / <code>{'{training_phase}'}</code></li>
                  <li><code>{'{strength_frequency}'}</code> / <code>{'{other_cross_training}'}</code> / <code>{'{injury_status}'}</code></li>
                </ul>
              </div>

              <textarea
                className="prompt-textarea"
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                placeholder="Enter coaching instructions..."
              />

              {message && (
                <div className={`message ${message.startsWith('✓') ? 'success' : 'error'}`}>
                  {message}
                </div>
              )}
            </>
          )}
        </div>

        <div className="modal-footer">
          <button
            className="btn-reset"
            onClick={handleReset}
            disabled={saving || loading}
          >
            Reset to Default
          </button>
          <div className="modal-footer-right">
            <button className="btn-secondary" onClick={onClose}>
              Cancel
            </button>
            <button
              className="btn-primary"
              onClick={handleSave}
              disabled={saving || loading}
            >
              {saving ? 'Saving...' : 'Save Instructions'}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

export default PromptEditor;
