/**
 * API client for CoachMyData backend
 */

const API_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:5001';

export const api = {
  // Auth endpoints
  async authMe() {
    const res = await fetch(`${API_URL}/api/auth/me`, { credentials: 'include' });
    if (res.status === 401) return { authenticated: false };
    return res.json();
  },

  async authLogout() {
    return this.post('/api/auth/logout', {});
  },

  googleLoginUrl() {
    return `${API_URL}/api/auth/google`;
  },

  // Tells the SPA which sign-in affordances to render. Always {dev_login: false}
  // in production — see backend DEV_LOGIN_ENABLED. `password` is set when the
  // server has no Google sign-in (backend password_login.py).
  async authConfig() {
    try {
      const res = await fetch(`${API_URL}/api/auth/config`, { credentials: 'include' });
      return res.ok ? await res.json() : { unreachable: true };
    } catch {
      return { unreachable: true };
    }
  },

  // Both throw with the server's message (wrong password, already set, ...)
  passwordSignIn(password) {
    return this.send('POST', '/api/auth/password', { password });
  },

  setPassword(password, email) {
    return this.send('POST', '/api/auth/password/setup', { password, email });
  },

  async devLogin() {
    return this.post('/api/auth/dev-login', {});
  },

  // Setup endpoints
  async getSetupStatus() {
    const res = await fetch(`${API_URL}/api/setup/status`, { credentials: 'include' });
    return res.json();
  },

  async configure(garminEmail, garminPassword) {
    const res = await fetch(`${API_URL}/api/setup/configure`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify({ garmin_email: garminEmail, garmin_password: garminPassword })
    });
    return res.json();
  },

  // Admins: where each AI key comes from ({keys: {claude, gemini}: 'env' | 'app' | null, needed})
  getAIKeys() {
    return this.send('GET', '/api/admin/ai-keys');
  },

  saveAIKey(name, key) {
    return this.send('PUT', `/api/admin/ai-keys/${name}`, { key });
  },

  removeAIKey(name) {
    return this.send('DELETE', `/api/admin/ai-keys/${name}`);
  },

  // The athlete's own Garmin key: both give {has_key}, and throw with the server's message
  saveGarminKey(key) {
    return this.send('PUT', '/api/settings/garmin-key', { key });
  },

  removeGarminKey() {
    return this.send('DELETE', '/api/settings/garmin-key');
  },

  // Claude Code's token. Only the answer to createClaudeCodeToken ever holds it
  getClaudeCode() {
    return this.send('GET', '/api/settings/claude-code');
  },

  createClaudeCodeToken() {
    return this.send('POST', '/api/settings/claude-code');
  },

  removeClaudeCodeToken() {
    return this.send('DELETE', '/api/settings/claude-code');
  },

  // Sync endpoints
  async getSyncStatus() {
    const res = await fetch(`${API_URL}/api/sync/status`, { credentials: 'include' });
    return res.json();
  },

  async sendGarminCode(code) {
    const res = await fetch(`${API_URL}/api/sync/code`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify({ code })
    });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      throw new Error(data.error || "Couldn't send the code. Try again.");
    }
  },

  async triggerSync(options = {}) {
    const res = await fetch(`${API_URL}/api/sync/trigger`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify(options)
    });
    return res.json();
  },

  // Dashboard endpoints
  async getDashboard() {
    const res = await fetch(`${API_URL}/api/dashboard`, { credentials: 'include' });
    if (!res.ok) {
      const body = await res.json().catch(() => ({}));
      const err = new Error(body.error || 'Failed to load dashboard');
      err.status = res.status;
      throw err;
    }
    return res.json();
  },

  // Chat endpoints
  // The current saved chat, if its last message is under 12 h old ({conversation_id, messages}); history lives on the server
  async getCurrentChat() {
    const res = await fetch(`${API_URL}/api/chat/current`, { credentials: 'include' });
    if (!res.ok) throw new Error('Failed to load chat');
    return res.json();
  },

  // conversationId null starts a new chat; the response carries the id to continue it
  async sendChatMessage(message, conversationId, mode) {
    const res = await fetch(`${API_URL}/api/chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify({ message, conversation_id: conversationId, mode })
    });
    if (!res.ok) {
      const body = await res.json().catch(() => ({}));
      const err = new Error(body.error || 'Failed to send message');
      err.setup = body.setup;  // no API key, or one that's refused: the message says what to fix
      throw err;
    }
    return res.json();
  },

  // What the coach is told, filled in for this athlete (read-only)
  async getCoachingPrompt() {
    const res = await fetch(`${API_URL}/api/coaching-prompt`, { credentials: 'include' });
    if (!res.ok) throw new Error('Failed to load prompt');
    return res.json();
  },

  // Goals endpoints
  async getGoals() {
    const res = await fetch(`${API_URL}/api/goals`, { credentials: 'include' });
    if (!res.ok) throw new Error('Failed to load goals');
    return res.json();
  },

  async createGoal(goalData) {
    const res = await fetch(`${API_URL}/api/goals`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify(goalData)
    });
    if (!res.ok) throw new Error('Failed to create goal');
    return res.json();
  },

  async updateGoal(goalId, changes) {
    const res = await fetch(`${API_URL}/api/goals/${goalId}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify(changes)
    });
    const json = await res.json();
    if (!res.ok) throw new Error(json.error || 'Failed to save goal');
    return json;
  },

  async deleteGoal(goalId) {
    const res = await fetch(`${API_URL}/api/goals/${goalId}`, {
      method: 'DELETE',
      credentials: 'include',
    });
    if (!res.ok) {
      const error = await res.json();
      throw new Error(error.error || 'Failed to delete goal');
    }
    return res.json();
  },

  async assessGoalFeasibility(goalData) {
    return this.post('/api/goals/assess-feasibility', goalData);
  },

  async generatePlan(goalId) {
    const res = await fetch(`${API_URL}/api/goals/${goalId}/generate-plan`, {
      method: 'POST',
      credentials: 'include',
    });
    if (!res.ok) throw new Error('Failed to generate plan');
    return res.json();
  },

  async getTrainingPlans() {
    const res = await fetch(`${API_URL}/api/training-plans`, { credentials: 'include' });
    if (!res.ok) throw new Error('Failed to load plans');
    return res.json();
  },

  async getTrainingPlan(planId) {
    const res = await fetch(`${API_URL}/api/training-plans/${planId}`, { credentials: 'include' });
    if (!res.ok) throw new Error('Failed to load plan');
    return res.json();
  },

  async sendWorkoutToGarmin(workoutId, date) {
    return this.post(`/api/workouts/${workoutId}/send-to-garmin`, { date });
  },

  // Optional session under today's workout. Generating one can take ~20s the
  // first time each day; later calls return the saved one.
  async getOptionalSession() {
    return this.get('/api/optional-session/today');
  },

  // How to do one exercise: cues and a picture, once its name has been mapped
  async getExerciseGuide(name) {
    return this.get(`/api/exercise-guide?name=${encodeURIComponent(name)}`);
  },

  // A quick question about one exercise, answered by Gemini's free tier
  async askExerciseGuide(name, question, note) {
    return this.post('/api/exercise-guide/ask', { name, question, note });
  },

  // Running km (or, with 'rowing', rowing hours) by week, month per year, and year to date
  async getVolume(sport = 'running') {
    return this.get(sport === 'rowing' ? '/api/volume?sport=rowing' : '/api/volume');
  },

  // HRV, overnight HR, resting HR, sleep score and training load for every
  // night of the last `days` (at most 1095, 3 years)
  async getRecoveryTrends(days = 365) {
    return this.get(`/api/recovery-trends?days=${days}`);
  },

  async getWeightHistory() {
    return this.get('/api/weight-history');
  },

  // reason: one of no_time | tired | sore | dislike | no_kit, or null
  async dismissOptionalSession(id, reason = null) {
    return this.post(`/api/optional-session/${id}/dismiss`, { reason });
  },

  // Tick or untick one exercise; { session, analyse } — analyse: ask for the coach's note next
  async checkOptionalExercise(id, index, checked) {
    return this.post(`/api/optional-session/${id}/check`, { index, checked });
  },

  async analyseOptionalSession(id) {
    return this.post(`/api/optional-session/${id}/analysis`, {});
  },

  async regenerateOptionalSession(id) {
    return this.post(`/api/optional-session/${id}/regenerate`, {});
  },

  async sendOptionalSessionToGarmin(id) {
    return this.post(`/api/optional-session/${id}/send-to-garmin`, {});
  },

  async skipWorkout(workoutId, reason) {
    return this.post(`/api/workouts/${workoutId}/skip`, { reason });
  },

  async unskipWorkout(workoutId) {
    const res = await fetch(`${API_URL}/api/workouts/${workoutId}/skip`, {
      method: 'DELETE',
      credentials: 'include',
    });
    const json = await res.json();
    if (!res.ok) throw new Error(json.error || 'Failed to restore workout');
    return json;
  },

  // Nutrition: send() throws with the server's message (a refused target says why)
  async send(method, path, body) {
    const res = await fetch(`${API_URL}${path}`, {
      method,
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const json = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(json.error || `${method} ${path} failed`);
    return json;
  },

  async getNutritionDay(date) {
    return this.send('GET', `/api/nutrition/day${date ? `?date=${date}` : ''}`);
  },

  async getNutritionWeek(days = 28) {
    return this.send('GET', `/api/nutrition/week?days=${days}`);
  },

  // Free text and/or a photo (a data: URL of a label or the food) to items
  // with estimated macros; nothing is saved
  async estimateFood(text, image = null) {
    return this.send('POST', '/api/nutrition/parse', { text, image });
  },

  async addFoodEntries(date, mealTime, items, source = 'manual') {
    return this.send('POST', '/api/nutrition/entries', { date, meal_time: mealTime, items, source });
  },

  async updateFoodEntry(id, fields) {
    return this.send('PUT', `/api/nutrition/entries/${id}`, fields);
  },

  async deleteFoodEntry(id, wholeMeal = false) {
    return this.send('DELETE', `/api/nutrition/entries/${id}${wholeMeal ? '?meal=1' : ''}`);
  },

  async repeatMeal(mealTime, fromDate, toDate) {
    return this.send('POST', '/api/nutrition/repeat', { meal_time: mealTime, from_date: fromDate, to_date: toDate });
  },

  // The ingredient library: per 100 g/ml with portions
  async getFoods(query = '') {
    return this.send('GET', `/api/nutrition/foods${query ? `?q=${encodeURIComponent(query)}` : ''}`);
  },

  async saveFood(food) {
    return food.id
      ? this.send('PUT', `/api/nutrition/foods/${food.id}`, food)
      : this.send('POST', '/api/nutrition/foods', food);
  },

  // 'deleted', or 'archived' when a meal or a logged entry uses it
  async deleteFood(id) {
    return this.send('DELETE', `/api/nutrition/foods/${id}`);
  },

  // An ingredient read off a label photo or estimated from its name; not saved
  async estimateIngredient(text, image = null) {
    return this.send('POST', '/api/nutrition/foods/estimate', { text, image });
  },

  async getMeals() {
    return this.send('GET', '/api/nutrition/meals');
  },

  async saveMeal(meal) {
    return meal.id
      ? this.send('PUT', `/api/nutrition/meals/${meal.id}`, meal)
      : this.send('POST', '/api/nutrition/meals', meal);
  },

  async deleteMeal(id) {
    return this.send('DELETE', `/api/nutrition/meals/${id}`);
  },

  async logMeal(id, date, mealTime) {
    return this.send('POST', `/api/nutrition/meals/${id}/log`, { date, meal_time: mealTime });
  },

  async setSupplement(foodId, date, taken) {
    return this.send(taken ? 'POST' : 'DELETE', `/api/nutrition/supplements/${foodId}?date=${date}`);
  },

  async setNutritionTargets(targets) {
    return this.send('POST', '/api/nutrition/targets', targets);
  },

  nutritionExportUrl() {
    return `${API_URL}/api/nutrition/export.csv`;
  },

  async getTrainingReport() {
    return this.get('/api/training-report');
  },

  // Stats, route, weather, wind and any saved report: never calls a model
  async getActivityDetail(activityId) {
    return this.send('GET', `/api/activities/${activityId}/detail`);
  },

  // Makes (or remakes) the coaching report, a paid model call, and saves it
  async createActivityCoachingReport(activityId, focus = 'all') {
    return this.send('POST', `/api/activities/${activityId}/coaching-report`, { focus });
  },

  async get(path) {
    const res = await fetch(`${API_URL}${path}`, { credentials: 'include' });
    if (!res.ok) throw new Error(`GET ${path} failed`);
    return res.json();
  },

  async put(path, body) {
    const res = await fetch(`${API_URL}${path}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify(body)
    });
    return res.json();
  },

  async post(path, body) {
    const res = await fetch(`${API_URL}${path}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify(body),
    });
    const json = await res.json();
    if (!res.ok) throw new Error(json.error || `POST ${path} failed`);
    return json;
  },

  async starActivity(activityId) {
    return this.post(`/api/activities/${activityId}/star`, {});
  },

  async unstarActivity(activityId) {
    return this.post(`/api/activities/${activityId}/unstar`, {});
  },

  async getShoes() {
    return this.send('GET', '/api/shoes');
  },

  async setActivityShoe(activityId, gearId) {
    return this.send('PUT', `/api/activities/${activityId}/shoe`, { gear_id: gearId });
  },

  async searchActivities(fromDate, toDate, activityType, searchTerm, limit = 50, offset = 0) {
    const params = new URLSearchParams();
    if (fromDate) params.append('from_date', fromDate);
    if (toDate) params.append('to_date', toDate);
    if (activityType) params.append('activity_type', activityType);
    if (searchTerm) params.append('search', searchTerm);
    params.append('limit', limit);
    params.append('offset', offset);

    const res = await fetch(`${API_URL}/api/activities/search?${params}`, { credentials: 'include' });
    if (!res.ok) throw new Error('Search failed');
    return res.json();
  },

  async getStarredActivities() {
    const res = await fetch(`${API_URL}/api/activities/starred`, { credentials: 'include' });
    if (!res.ok) throw new Error('Failed to load starred activities');
    return res.json();
  },
};
