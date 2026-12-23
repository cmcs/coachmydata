# Star Activities Feature — Implementation Plan

## Context

Users want to permanently preserve important activities (races, PBs) by "starring" them. Currently, FIT files are pruned after 7 days (except auto-detected race efforts in `backend/fit_cleanup.py`), but there's no user-controlled mechanism to protect specific activities. The star feature gives users explicit control, accessible from both the UI and chatbot.

**Key discovery**: Activity rows in garmin.db are never deleted — only FIT files are pruned. So "starring" primarily protects FIT files, but also serves as a user bookmark for surfacing important activities in the list.

---

## Phase 1: Schema — Add `starred` column to garmin.db

**File**: `garmin-givemydata/garmin_mcp/db.py`

The activity table schema is defined here. Add `starred INTEGER DEFAULT 0` to the `activity` table CREATE TABLE statement.

Since there's no migration system (the project uses `CREATE TABLE IF NOT EXISTS` + `ALTER TABLE ADD COLUMN` fallbacks), add a migration block in `init_db()`:

```python
try:
    conn.execute("ALTER TABLE activity ADD COLUMN starred INTEGER DEFAULT 0")
except:
    pass  # Column already exists
```

This pattern is already used in the codebase (e.g., `body_battery_change` column was added this way).

**Current activity table** has 54 columns (see full DDL in garmin.db). None are starred/pinned/favourite. The new column is the 55th.

---

## Phase 2: FIT Cleanup — Respect starred flag

**File**: `backend/fit_cleanup.py`

The `cleanup()` method (line 85) iterates FIT files and deletes old ones, keeping:
- Files from last 7 days
- Files that look like race efforts (`_is_race_effort()`)

Add a third check: **keep starred activities**.

After line 116 (`if activity_id and self._is_race_effort(activity_id):`), add:

```python
# Keep if starred by user
if activity_id and self._is_starred(activity_id):
    kept_starred += 1
    continue
```

Add `_is_starred()` method to `FitCleaner`:

```python
def _is_starred(self, activity_id: str) -> bool:
    """Check if activity is starred by user"""
    if not self.db_path.exists():
        return False
    conn = sqlite3.connect(str(self.db_path))
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT starred FROM activity WHERE activity_id = ?", (activity_id,))
        row = cursor.fetchone()
        return row is not None and row[0] == 1
    finally:
        conn.close()
```

Update the return dict to include `kept_starred` count. Update the progress message in `garmin_sync.py` line 219 to mention starred count.

---

## Phase 3: Backend API — Star/unstar endpoints

**File**: `backend/app.py`

Add two endpoints (before the frontend-serving catch-all route at line ~700):

```python
@app.route('/api/activities/<activity_id>/star', methods=['POST'])
def star_activity(activity_id):
    """Star an activity to protect from cleanup"""
    ...

@app.route('/api/activities/<activity_id>/unstar', methods=['POST'])
def unstar_activity(activity_id):
    """Unstar an activity"""
    ...
```

Both endpoints should:
1. `require_auth()`
2. Get user settings to find garmin.db path
3. Execute `UPDATE activity SET starred=1/0 WHERE activity_id=?`
4. Return the updated activity details as confirmation

**Pattern to follow**: See existing endpoint `get_activity_coaching_report` at line ~700 in app.py for auth + garmin.db access pattern.

**File**: `backend/garmin_router.py`

Add methods to `GarminRouter` class:

```python
def star_activity(self, activity_id):
    """Star an activity"""
    conn = self._get_connection()
    try:
        conn.execute("UPDATE activity SET starred = 1 WHERE activity_id = ?", (activity_id,))
        conn.commit()
        # Return activity details for confirmation
        cursor = conn.cursor()
        cursor.execute("SELECT activity_id, activity_name, start_time_local, ROUND(distance_meters/1000.0, 2) FROM activity WHERE activity_id = ?", (activity_id,))
        row = cursor.fetchone()
        if not row:
            return {'error': f'Activity {activity_id} not found'}
        return {'activity_id': row[0], 'name': row[1], 'date': row[2], 'distance_km': row[3], 'starred': True}
    finally:
        conn.close()

def unstar_activity(self, activity_id):
    """Unstar an activity"""
    # Same as above but SET starred = 0, return starred: False
```

---

## Phase 4: Dashboard — Include starred status in activity list

**File**: `backend/garmin_router.py`

### Modify `get_recent_activities()` (line 225)

Currently returns the most recent N activities. Change to:
1. Include `COALESCE(starred, 0) as starred` in the SELECT
2. Include `starred` in the response dict for each activity
3. UNION starred activities with recent ones, so old starred activities still appear

```sql
SELECT activity_id, activity_name, activity_type, start_time_local,
       ROUND(distance_meters / 1000.0, 2) as distance_km,
       duration_seconds, ROUND(average_hr, 0) as avg_hr,
       ROUND(elevation_gain, 0) as elevation_gain,
       COALESCE(starred, 0) as starred
FROM activity
WHERE COALESCE(starred, 0) = 1
UNION
SELECT activity_id, activity_name, activity_type, start_time_local,
       ROUND(distance_meters / 1000.0, 2) as distance_km,
       duration_seconds, ROUND(average_hr, 0) as avg_hr,
       ROUND(elevation_gain, 0) as elevation_gain,
       COALESCE(starred, 0) as starred
FROM activity
ORDER BY start_time_local DESC
LIMIT ?
```

Add `'starred': bool(starred)` to each activity dict in the response (line 255).

### Also modify `get_activities_by_date_range()` and `search_activities()`

Add the same `COALESCE(starred, 0) as starred` to those queries too, for consistency.

---

## Phase 5: Frontend — Star icon in activity list

**File**: `frontend/src/components/ActivitiesView.jsx`

Current structure: Each activity is a clickable `div.activity-table-row`. Activities come as props from Dashboard.

Changes:
1. Import `useState` (already imported)
2. Add a star column to the header
3. Add a star icon (★/☆) as the first element in each row
4. On star click: call API, update local state, prevent coaching report from opening

```jsx
<div className="activity-col-star" onClick={(e) => {
  e.stopPropagation();  // Don't open detail view
  handleToggleStar(activity.id, activity.starred);
}}>
  {activity.starred ? '★' : '☆'}
</div>
```

The `handleToggleStar` function:
```javascript
const handleToggleStar = async (activityId, isCurrentlyStarred) => {
  try {
    if (isCurrentlyStarred) {
      await api.unstarActivity(activityId);
    } else {
      await api.starActivity(activityId);
    }
    // Update local state
    // Either: lift state up and refetch dashboard
    // Or: maintain local starred overrides in component state
  } catch (err) {
    console.error('Failed to toggle star:', err);
  }
};
```

**CSS**: Style the star — gold filled (★) for starred, gray outline (☆) for unstarred. Add hover effect.

**File**: `frontend/src/api.js`

Add methods:

```javascript
async starActivity(activityId) {
  return this.post(`/api/activities/${activityId}/star`, {});
},

async unstarActivity(activityId) {
  return this.post(`/api/activities/${activityId}/unstar`, {});
},
```

---

## Phase 6: MCP Tool — Star/unstar via chatbot

**File**: `backend/mcp_tools.py`

Add tool definition to `GARMIN_MCP_TOOLS` list:

```python
{
    'toolSpec': {
        'name': 'star_activity',
        'description': (
            'Star or unstar a running activity to permanently protect it from FIT file cleanup. '
            'IMPORTANT: Before starring, first use garmin_activities to find the activity and '
            'confirm the activity details (name, date, distance) with the user. '
            'Only call this tool after the user confirms.'
        ),
        'inputSchema': {
            'json': {
                'type': 'object',
                'properties': {
                    'activity_id': {
                        'type': 'string',
                        'description': 'The Garmin activity ID to star/unstar'
                    },
                    'starred': {
                        'type': 'boolean',
                        'description': 'true to star, false to unstar'
                    }
                },
                'required': ['activity_id', 'starred']
            }
        }
    }
}
```

**File**: `backend/mcp_handler.py`

Add handler in `execute_tool()` (before the `else: Unknown tool` block):

```python
elif tool_name == 'star_activity':
    activity_id = tool_input.get('activity_id')
    starred = tool_input.get('starred', True)
    
    if starred:
        return self.router.star_activity(activity_id)
    else:
        return self.router.unstar_activity(activity_id)
```

Note: `self.router` is already a `GarminRouter` instance (set in `__init__` line 16).

### Chatbot conversation flow

The tool description instructs the LLM to confirm before starring. Expected flow:

1. **User**: "Star the marathon from June 2026"
2. **LLM** calls `garmin_activities` to search → finds matching activity
3. **LLM** responds: "I found Cork City Marathon on 2026-06-14 (42.2km, 3:45:12). Shall I star this activity?"
4. **User**: "Yes"
5. **LLM** calls `star_activity` with `activity_id` and `starred: true`
6. **LLM** responds: "Done — Cork City Marathon is now starred and protected from cleanup."

---

## Files Summary

| File | Action | Purpose |
|------|--------|---------|
| `garmin-givemydata/garmin_mcp/db.py` | Modify | Add `starred` column + ALTER TABLE migration |
| `backend/fit_cleanup.py` | Modify | Add `_is_starred()`, respect flag in `cleanup()` |
| `backend/garmin_router.py` | Modify | Add star/unstar methods, include starred in all activity queries |
| `backend/app.py` | Modify | Add `/api/activities/<id>/star` and `/unstar` endpoints |
| `frontend/src/components/ActivitiesView.jsx` | Modify | Add star icon column with toggle |
| `frontend/src/components/ActivitiesView.css` | Modify | Style star icon |
| `frontend/src/api.js` | Modify | Add `starActivity()` / `unstarActivity()` |
| `backend/mcp_tools.py` | Modify | Add `star_activity` tool definition |
| `backend/mcp_handler.py` | Modify | Add `star_activity` handler |

---

## Verification

1. **Schema**: `sqlite3 garmin.db "PRAGMA table_info(activity)" | grep starred` → confirms column exists
2. **API star**: `curl -X POST localhost:5001/api/activities/12345/star` → 200 with activity details
3. **API unstar**: `curl -X POST localhost:5001/api/activities/12345/unstar` → 200
4. **UI**: Click star icon → filled/outline toggles, persists on page refresh
5. **UI**: Star click does NOT open coaching report (stopPropagation works)
6. **FIT cleanup**: Star an old activity, run sync → verify its FIT file is NOT deleted
7. **Activities list**: Star a very old activity → verify it appears in the Running Activities list
8. **Chatbot**: "Star the marathon from June 2026" → LLM confirms details → user says yes → star applied
9. **Chatbot**: "Unstar the marathon" → works in reverse
