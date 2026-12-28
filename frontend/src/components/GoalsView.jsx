import { useState, useEffect } from 'react';
import { api } from '../api';
import './GoalsView.css';

const DISTANCE_LABELS = { '5k': '5K', '10k': '10K', half: 'Half Marathon', marathon: 'Marathon' };

// Cycled while the feasibility check is in flight (it's a real LLM + MCP
// round-trip, a few seconds) so the wait reads as progress, not a freeze.
const FEASIBILITY_STATUS_MESSAGES = [
  'Checking your recent training…',
  'Comparing to your race predictions…',
  'Weighing the training cycle…',
  'Factoring in your profile…',
];

const STATUS_LABELS = { active: 'Active', achieved: 'Achieved', missed: 'Missed', cancelled: 'Cancelled' };

const EMPTY_GOAL = { name: '', race_distance: '10k', race_date: '', target_time: '', notes: '', status: 'active' };

function GoalsView({ isOpen, onClose, onOpenChat, onPlanChanged }) {
  const [goals, setGoals] = useState([]);
  const [loading, setLoading] = useState(true);
  const [showNewGoal, setShowNewGoal] = useState(false);
  const [generating, setGenerating] = useState(null);
  const [feasibility, setFeasibility] = useState({ status: 'idle' });
  const [feasibilityStatusIdx, setFeasibilityStatusIdx] = useState(0);

  // The goal in the form: a new one, or `editing` with its fields filled in
  const [draft, setDraft] = useState(EMPTY_GOAL);
  const [editing, setEditing] = useState(null);
  const [showPast, setShowPast] = useState(false);
  const [planNotice, setPlanNotice] = useState(null); // { goalId, message } after an edit

  useEffect(() => {
    if (isOpen) {
      loadGoals();
    }
  }, [isOpen]);

  const loadGoals = async () => {
    try {
      const data = await api.getGoals();
      setGoals(data.goals);
    } catch (err) {
      console.error('Failed to load goals:', err);
    } finally {
      setLoading(false);
    }
  };

  // Only assesses once distance + date + a valid target time are all
  // present (a target time is otherwise optional and skips this entirely —
  // see docs/design/goal-feasibility.md Decisions #3). Re-fires on any
  // change to those fields, including "Use this target instead" below. It's a
  // paid call, so an edit that leaves all three as saved doesn't make it.
  useEffect(() => {
    const seconds = parseTimeToSeconds(draft.target_time);

    const asSaved = editing && draft.race_distance === editing.race_distance
      && draft.race_date === editing.race_date.slice(0, 10)
      && seconds === editing.target_time_seconds;

    if (!draft.race_distance || !draft.race_date || !seconds || asSaved) {
      setFeasibility({ status: 'idle' });
      return;
    }

    // Flip to loading immediately (not just once the debounce fires) so
    // Create Goal stays disabled for the whole window — the check is
    // blocking by design (Decisions #4).
    setFeasibility({ status: 'loading' });

    const timer = setTimeout(async () => {
      try {
        const result = await api.assessGoalFeasibility({
          race_distance: draft.race_distance,
          race_date: new Date(draft.race_date).toISOString(),
          target_time_seconds: seconds,
        });
        setFeasibility({ status: 'ready', ...result });
      } catch (err) {
        console.error('Feasibility check failed:', err);
        setFeasibility({ status: 'error', error: err.message });
      }
    }, 700);

    return () => clearTimeout(timer);
  }, [draft.race_distance, draft.race_date, draft.target_time, editing]);

  useEffect(() => {
    if (feasibility.status !== 'loading') return;
    setFeasibilityStatusIdx(0);
    const interval = setInterval(() => {
      setFeasibilityStatusIdx(i => (i + 1) % FEASIBILITY_STATUS_MESSAGES.length);
    }, 1400);
    return () => clearInterval(interval);
  }, [feasibility.status]);

  const parseTimeToSeconds = (timeStr) => {
    if (!timeStr || !timeStr.trim()) return null;

    const parts = timeStr.split(':').map(p => parseInt(p));

    if (parts.length === 3) {
      // HH:MM:SS
      return parts[0] * 3600 + parts[1] * 60 + parts[2];
    } else if (parts.length === 2) {
      // MM:SS
      return parts[0] * 60 + parts[1];
    } else if (parts.length === 1) {
      // Just seconds
      return parts[0];
    }

    return null;
  };

  const closeForm = () => {
    setShowNewGoal(false);
    setEditing(null);
    setDraft(EMPTY_GOAL);
    setFeasibility({ status: 'idle' });
  };

  const handleNewGoal = () => {
    closeForm();
    setPlanNotice(null);
    setShowNewGoal(true);
  };

  const handleEditGoal = (goal) => {
    closeForm();
    setPlanNotice(null);
    setDraft({
      name: goal.name,
      race_distance: goal.race_distance,
      race_date: goal.race_date.slice(0, 10),
      target_time: formatTime(goal.target_time_seconds),
      notes: goal.notes || '',
      status: goal.status
    });
    setEditing(goal);
  };

  const handleSaveGoal = async (e) => {
    e.preventDefault();

    // Advisory only (Decisions #2) — a verdict never blocks saving. This
    // only guards against submitting while the check is still in flight.
    if (feasibility.status === 'loading') return;

    const goalData = {
      name: draft.name,
      race_distance: draft.race_distance,
      race_date: new Date(draft.race_date).toISOString(),
      target_time_seconds: parseTimeToSeconds(draft.target_time),
      notes: draft.notes
    };

    try {
      if (editing) {
        const result = await api.updateGoal(editing.id, { ...goalData, status: draft.status });
        if (draft.status !== editing.status) onPlanChanged?.();
        setPlanNotice(result.plan_notice && { goalId: editing.id, message: result.plan_notice.message });
      } else {
        await api.createGoal(goalData);
      }
      closeForm();
      loadGoals();
    } catch (err) {
      console.error('Failed to save goal:', err);
      alert('Failed to save goal: ' + err.message);
    }
  };

  // A goal that's no longer active ends its plan, so the dashboard reloads it
  const handleSetStatus = async (goalId, status) => {
    try {
      await api.updateGoal(goalId, { status });
      setPlanNotice(null);
      onPlanChanged?.();
      loadGoals();
    } catch (err) {
      console.error('Failed to save goal:', err);
      alert('Failed to save goal: ' + err.message);
    }
  };

  const handleUseSuggestedTarget = () => {
    if (feasibility.status !== 'ready' || !feasibility.suggested_target_seconds) return;
    setDraft({ ...draft, target_time: formatTime(feasibility.suggested_target_seconds) });
  };

  const handleDiscussInChat = () => {
    if (feasibility.status !== 'ready') return;
    const distanceLabel = DISTANCE_LABELS[draft.race_distance] || draft.race_distance;
    const message = `I'm considering a ${distanceLabel} in ${draft.target_time} on ${draft.race_date}. ` +
      `You said: "${feasibility.narrative}" — can we talk through it?`;
    onOpenChat?.(message);
    // Close (not cancel) so the chat drawer isn't stacked underneath this
    // modal's overlay — the draft goal/verdict stay in state, so reopening
    // Goals picks up right where this left off.
    onClose();
  };

  const handleGeneratePlan = async (goalId) => {
    if (!confirm('Generate AI training plan for this goal? This may take a minute.')) {
      return;
    }

    setGenerating(goalId);
    try {
      await api.generatePlan(goalId);
      setPlanNotice(null);
      alert('Training plan generated! Check the Training Plans section.');
      loadGoals();
    } catch (err) {
      console.error('Failed to generate plan:', err);
      alert('Failed to generate plan: ' + err.message);
    } finally {
      setGenerating(null);
    }
  };

  const handleDeleteGoal = async (goalId, goalName) => {
    if (!confirm(`Delete goal "${goalName}"? Any training plan(s) linked to it will be deleted too. This cannot be undone.`)) {
      return;
    }

    try {
      await api.deleteGoal(goalId);
      loadGoals();
    } catch (err) {
      console.error('Failed to delete goal:', err);
      alert('Failed to delete goal: ' + err.message);
    }
  };

  const formatDate = (dateStr) => {
    return new Date(dateStr).toLocaleDateString('en-US', {
      month: 'short',
      day: 'numeric',
      year: 'numeric'
    });
  };

  const formatTime = (seconds) => {
    if (!seconds) return '';
    const hours = Math.floor(seconds / 3600);
    const minutes = Math.floor((seconds % 3600) / 60);
    const secs = seconds % 60;
    if (hours > 0) {
      return `${hours}:${minutes.toString().padStart(2, '0')}:${secs.toString().padStart(2, '0')}`;
    }
    return `${minutes}:${secs.toString().padStart(2, '0')}`;
  };

  if (!isOpen) return null;

  const currentGoals = goals.filter(g => g.status === 'active');
  const pastGoals = goals.filter(g => g.status !== 'active').reverse(); // latest race first

  // The race's calendar day against today's, both as YYYY-MM-DD
  const raceDayPassed = (goal) => goal.race_date.slice(0, 10) < new Date().toLocaleDateString('en-CA');

  const goalForm = (
    <div className="new-goal-form">
      <h3>{editing ? 'Edit Goal' : 'Create New Goal'}</h3>
      <form onSubmit={handleSaveGoal}>
        <div className="form-group">
          <label>Goal Name</label>
          <input
            type="text"
            value={draft.name}
            onChange={(e) => setDraft({...draft, name: e.target.value})}
            placeholder="e.g., Spring Half Marathon"
            required
          />
        </div>

        <div className="form-row">
          <div className="form-group">
            <label>Distance</label>
            <select
              value={draft.race_distance}
              onChange={(e) => setDraft({...draft, race_distance: e.target.value})}
            >
              <option value="5k">5K</option>
              <option value="10k">10K</option>
              <option value="half">Half Marathon</option>
              <option value="marathon">Marathon</option>
            </select>
          </div>

          <div className="form-group">
            <label>Race Date</label>
            <input
              type="date"
              value={draft.race_date}
              onChange={(e) => setDraft({...draft, race_date: e.target.value})}
              required
            />
          </div>
        </div>

        <div className="form-group">
          <label>Target Time (optional)</label>
          <input
            type="text"
            value={draft.target_time}
            onChange={(e) => setDraft({...draft, target_time: e.target.value})}
            placeholder="e.g., 40:00 or 1:30:00"
          />
          <small className="form-help">Format: MM:SS or HH:MM:SS</small>
        </div>

        {feasibility.status === 'loading' && (
          <div className="feasibility-panel feasibility-loading">
            <span className="feasibility-spinner" />
            <span>{FEASIBILITY_STATUS_MESSAGES[feasibilityStatusIdx]}</span>
          </div>
        )}

        {feasibility.status === 'error' && (
          <div className="feasibility-panel feasibility-error">
            Couldn't check feasibility right now — you can still save this goal.
          </div>
        )}

        {feasibility.status === 'ready' && (
          <div className={`feasibility-panel feasibility-card ${feasibility.verdict}`}>
            <span className="feasibility-label">{feasibility.verdict}</span>
            <p className="feasibility-narrative">{feasibility.narrative}</p>
            <div className="feasibility-actions">
              {feasibility.suggested_target_seconds && (
                <button type="button" className="btn-feasibility" onClick={handleUseSuggestedTarget}>
                  Use {formatTime(feasibility.suggested_target_seconds)} instead
                </button>
              )}
              <button type="button" className="btn-feasibility-ghost" onClick={handleDiscussInChat}>
                Discuss with Coach Assistant
              </button>
            </div>
          </div>
        )}

        <div className="form-group">
          <label>Notes (optional)</label>
          <textarea
            value={draft.notes}
            onChange={(e) => setDraft({...draft, notes: e.target.value})}
            placeholder="Additional context about this goal..."
          />
        </div>

        {editing && (
          <div className="form-group">
            <label htmlFor="goal-status">Status</label>
            <select
              id="goal-status"
              value={draft.status}
              onChange={(e) => setDraft({...draft, status: e.target.value})}
            >
              {Object.entries(STATUS_LABELS).map(([value, label]) => (
                <option key={value} value={value}>{label}</option>
              ))}
            </select>
          </div>
        )}

        <div className="form-actions">
          <button type="button" className="btn-secondary" onClick={closeForm}>
            Cancel
          </button>
          <button type="submit" className="btn-primary" disabled={feasibility.status === 'loading'}>
            {feasibility.status === 'loading' ? 'Checking…' : editing ? 'Save Changes' : 'Create Goal'}
          </button>
        </div>
      </form>
    </div>
  );

  const renderGoal = (goal) => editing?.id === goal.id ? (
    <div key={goal.id}>{goalForm}</div>
  ) : (
    <div key={goal.id} className={`goal-card${goal.active_plan ? ' has-active-plan' : ''}`}>
      <div className="goal-header">
        <h3>{goal.name}</h3>
        <div className="goal-header-actions">
          <span className={`goal-status ${goal.status}`}>{goal.status}</span>
          <button
            className="btn-edit-icon"
            onClick={() => handleEditGoal(goal)}
            title="Edit goal"
            aria-label={`Edit ${goal.name}`}
          >
            ✏️
          </button>
          <button
            className="btn-delete-icon"
            onClick={() => handleDeleteGoal(goal.id, goal.name)}
            title="Delete goal"
          >
            🗑️
          </button>
        </div>
      </div>
      {goal.active_plan && (
        <div className="goal-active-plan">
          📅 <strong>Current training plan</strong>
          <span>{goal.active_plan}</span>
        </div>
      )}
      <div className="goal-details">
        <div className="goal-detail">
          <strong>Distance:</strong> {goal.race_distance.toUpperCase()}
        </div>
        <div className="goal-detail">
          <strong>Date:</strong> {formatDate(goal.race_date)}
        </div>
        {goal.target_time_seconds && (
          <div className="goal-detail">
            <strong>Target:</strong> {formatTime(goal.target_time_seconds)}
          </div>
        )}
      </div>
      {goal.notes && (
        <div className="goal-notes">{goal.notes}</div>
      )}
      {planNotice?.goalId === goal.id && (
        <div className="goal-plan-notice" role="status">{planNotice.message}</div>
      )}
      {goal.status === 'active' && raceDayPassed(goal) && (
        <div className="goal-outcome">
          <strong>Race day has passed. How did it go?</strong>
          <div className="goal-outcome-buttons">
            {['achieved', 'missed', 'cancelled'].map(status => (
              <button key={status} className="btn-feasibility-ghost" onClick={() => handleSetStatus(goal.id, status)}>
                {STATUS_LABELS[status]}
              </button>
            ))}
          </div>
        </div>
      )}
      {goal.status === 'active' && !raceDayPassed(goal) && (
        <div className="goal-actions">
          <button
            className="btn-generate"
            onClick={() => handleGeneratePlan(goal.id)}
            disabled={generating === goal.id}
          >
            {generating === goal.id ? '⏳ Generating...' : '🤖 Generate Training Plan'}
          </button>
        </div>
      )}
    </div>
  );

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-content goals-modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h2>🎯 Goals & Training Plans</h2>
          <button className="close-btn" onClick={onClose}>✕</button>
        </div>

        <div className="modal-body">
          {loading ? (
            <div className="loading-spinner">Loading goals...</div>
          ) : (
            <>
              <div className="goals-header">
                <button className="btn-primary" onClick={handleNewGoal}>
                  + New Goal
                </button>
              </div>

              {showNewGoal && goalForm}

              <div className="goals-list">
                {currentGoals.length === 0 ? (
                  <div className="empty-state">
                    <p>{goals.length ? 'No active goals.' : 'No goals yet. Create your first racing goal!'}</p>
                  </div>
                ) : (
                  currentGoals.map(renderGoal)
                )}
                {pastGoals.length > 0 && (
                  <button className="btn-past-goals" onClick={() => setShowPast(!showPast)} aria-expanded={showPast}>
                    {showPast ? 'Hide past goals' : `Show past goals (${pastGoals.length})`}
                  </button>
                )}
                {showPast && pastGoals.map(renderGoal)}
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

export default GoalsView;
