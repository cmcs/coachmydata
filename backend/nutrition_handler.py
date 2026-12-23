"""
Handler for nutrition tools
"""
import sqlite3
from datetime import date, timedelta

import food_library
import nutrition
from database import SessionLocal
from paths import garmin_db_for

# Tools that change nutrition data — the chat endpoint tells the UI to reload
# when one of these succeeds.
MUTATING_TOOLS = {'log_food', 'set_nutrition_targets'}


def _days(value, default):
    try:
        return max(1, min(int(value or default), 90))
    except (TypeError, ValueError):
        return default


class NutritionToolHandler:
    """Handles nutrition tool execution"""

    def __init__(self, user, user_settings):
        self.user = user
        self.settings = user_settings

    def _conn(self):
        path = garmin_db_for(self.user.email)
        return sqlite3.connect(f'file:{path}?mode=ro', uri=True) if path.exists() else None

    def execute_tool(self, tool_name, tool_input):
        tool_input = tool_input or {}
        db, conn = SessionLocal(), self._conn()
        today = date.today()
        uid = self.user.id
        try:
            if tool_name == 'nutrition_summary':
                return nutrition.nutrition_summary(db, conn, uid, today, _days(tool_input.get('days'), 7))
            if tool_name == 'energy_balance':
                return nutrition.energy_balance(db, conn, uid, today, _days(tool_input.get('days'), 14))
            if tool_name == 'weight_progress':
                result = nutrition.weight_progress(db, conn, uid, today, _days(tool_input.get('days'), 60))
                result.pop('series')  # weigh_ins carries the readings; the daily grid is for charts
                return result
            if tool_name == 'fuelling_check':
                day = tool_input.get('date') or (today + timedelta(days=1)).isoformat()
                return nutrition.fuelling_check(db, conn, uid, day, today)
            if tool_name == 'get_nutrition_rails':
                return {**nutrition.rails(db, conn, uid, today),
                        'target': nutrition.target_dict(nutrition.target_on(db, uid, today)),
                        'guardrail': nutrition.recovery_guardrail(conn, today)}
            if tool_name == 'my_foods':
                found = food_library.foods(db, uid, tool_input.get('query'))
                return {
                    'foods': [{k: v for k, v in food_library.food_dict(f).items()
                               if k not in ('archived', 'barcode') and v is not None} for f in found],
                    'meals': [{'id': m['id'], 'name': m['name'], 'meal_time': m['meal_time'],
                               'items': [' '.join(str(x) for x in (i['food_name'], i.get('serving_qty'), i.get('serving_unit'))
                                                  if x is not None) for i in m['items']],
                               'calories': m['calories'], 'protein': m['protein']}
                              for m in (food_library.meal_dict(db, uid, m) for m in food_library.meals(db, uid))],
                }
            if tool_name == 'log_food':
                items = ([{'food_id': f.get('food_id'), 'qty': f.get('qty'), 'portion': f.get('portion')}
                          for f in tool_input.get('foods') or []]
                         + [{**i, 'source': 'ai_estimate'} for i in tool_input.get('items') or []])
                entries = nutrition.add_items(db, uid, items, tool_input.get('date') or today,
                                              tool_input.get('meal_time'), source='ai_estimate')
                return {'success': True, 'logged': [nutrition.entry_dict(e) for e in entries],
                        'day': nutrition.day_view(db, conn, uid, entries[0].calendar_date, today)['totals']}
            if tool_name == 'set_nutrition_targets':
                fields = {k: tool_input[k] for k in nutrition.TARGET_FIELDS if k in tool_input}
                try:
                    t = nutrition.set_targets(db, conn, uid, today, fields, set_by='coach',
                                              reason=tool_input.get('reason'),
                                              effective_date=tool_input.get('effective_date'))
                except nutrition.TargetError as e:
                    return {'success': False, 'error': str(e)}
                return {'success': True, 'target': nutrition.target_dict(t)}
            return {'error': f'Unknown tool: {tool_name}'}
        except (ValueError, LookupError) as e:
            return {'success': False, 'error': str(e)}
        finally:
            db.close()
            if conn:
                conn.close()
