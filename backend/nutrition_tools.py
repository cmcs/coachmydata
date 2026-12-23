"""
Nutrition tools for the AI chatbot: intake, energy balance, weight trend and
fuelling (from nutrition.py), plus logging food and setting targets
"""

_ITEM_PROPS = {
    'food_name': {'type': 'string'},
    'serving_qty': {'type': 'number'},
    'serving_unit': {'type': 'string', 'description': 'e.g. "slice (40 g)", "g", "scoop"'},
    'calories': {'type': 'number', 'description': 'kcal'},
    'protein': {'type': 'number', 'description': 'g'},
    'carbs': {'type': 'number', 'description': 'g'},
    'fat': {'type': 'number', 'description': 'g'},
    'fiber': {'type': 'number', 'description': 'g'},
    'sugar': {'type': 'number', 'description': 'g'},
    'saturated_fat': {'type': 'number', 'description': 'g'},
    'sodium': {'type': 'number', 'description': 'mg'},
    'confidence': {'type': 'number', 'description': 'How sure you are of the calories, 0-1'},
}


def _tool(name, description, properties=None, required=None):
    return {'toolSpec': {'name': name, 'description': description,
                         'inputSchema': {'json': {'type': 'object', 'properties': properties or {},
                                                  'required': required or []}}}}


NUTRITION_TOOLS = [
    _tool('nutrition_summary',
          'Food the athlete logged, day by day: kcal, protein, carbs, fat, fibre, protein and carbs per kg '
          '(7-day average weight), when meals were logged, supplements taken, the share of calories that are AI '
          'estimates, and each day\'s training (key / training / rest). Days with nothing logged are '
          'logged=false, never 0 kcal. Also returns averages over finished logged days, the current targets, '
          'warnings (low intake on a day, losing faster than the cap) and the recovery guardrail.',
          {'days': {'type': 'integer', 'description': 'Days back including today (default 7, max 90)'}}),
    _tool('energy_balance',
          "Intake against Garmin's expenditure (resting + active calories) day by day, the balance on finished "
          'logged days and its 7-day average, the last 7 days against the target deficit, projected kg per week, '
          'weight and its 7-day average, and the training each day held. Maintenance is observed from intake and '
          'the weight trend once there are 3 weeks of data (trust it over Garmin, whose active calories run '
          "high), else Garmin's 14-day average.",
          {'days': {'type': 'integer', 'description': 'Days back including today (default 14, max 90)'}}),
    _tool('weight_progress',
          'Weigh-ins with 7- and 14-day moving averages, the rate in kg/week (a least-squares trend over 4 weeks, '
          'only once weigh-ins span 3 weeks), the goal weight from the targets and the ETA to it, the weekly loss '
          'cap and whether the athlete is losing faster than it. Judge progress by this trend, never one weigh-in.',
          {'days': {'type': 'integer', 'description': 'Days of weigh-ins to return (default 60)'}}),
    _tool('fuelling_check',
          "Fuelling around one day's session (default tomorrow): the planned session and whether it's a key "
          'session or race, the day before\'s and that day\'s intake, carbs and protein per kg and balance, and '
          'flags when a deficit lands on or the day before a key session or race. Use before advising on a '
          'quality session, long run or race.',
          {'date': {'type': 'string', 'description': 'YYYY-MM-DD (default tomorrow)'}}),
    _tool('my_foods',
          "The athlete's own food library: ingredients recorded from nutrition labels or estimates (per 100 g or "
          '100 ml, with their portions, e.g. slice = 40 g) and saved meals made from them. Check it before '
          'estimating anything they log: use their ingredient (log_food foods) whenever it matches.',
          {'query': {'type': 'string', 'description': 'Words to match in name or brand (default: everything)'}}),
    _tool('log_food',
          'Log food the athlete describes in chat. Use their own ingredients from my_foods where they match '
          '(foods: id, quantity, portion, scaled by the app from the label figures) and estimate only the rest '
          '(items, saved as AI estimates with your confidence). Show what you will log as a table and ONLY call '
          'this after the athlete confirms.',
          {'date': {'type': 'string', 'description': 'YYYY-MM-DD the food was eaten (default today)'},
           'meal_time': {'type': 'string', 'enum': ['breakfast', 'lunch', 'dinner', 'snack', 'supplement']},
           'foods': {'type': 'array', 'description': 'Ingredients from my_foods',
                     'items': {'type': 'object', 'properties': {
                         'food_id': {'type': 'string'},
                         'qty': {'type': 'number', 'description': 'How many portions, or g/ml'},
                         'portion': {'type': 'string', 'description': 'A portion name from my_foods, or g / ml'}},
                         'required': ['food_id', 'qty']}},
           'items': {'type': 'array', 'description': 'Estimated items not in their library',
                     'items': {'type': 'object', 'properties': _ITEM_PROPS,
                               'required': ['food_name', 'calories']}}},
          ['meal_time']),
    _tool('set_nutrition_targets',
          'Set daily targets from a date on (fields left out carry over). The app refuses a kcal target below '
          'the safe minimum (1,800 kcal or Garmin\'s BMR) or a deficit faster than ~0.7 kg / 1% of body weight a '
          'week, and returns the reason; get_nutrition_rails shows the limits first. ALWAYS show the athlete the '
          'current and proposed targets and get their confirmation before calling this.',
          {'kcal_target': {'type': 'number'},
           'protein_g': {'type': 'number'},
           'carbs_g': {'type': 'number'},
           'fat_g': {'type': 'number'},
           'deficit_kcal': {'type': 'number', 'description': 'Planned daily deficit below maintenance'},
           'goal_weight_kg': {'type': 'number'},
           'target_rate_kg_per_week': {'type': 'number', 'description': 'Planned loss per week, kg (positive)'},
           'effective_date': {'type': 'string', 'description': 'YYYY-MM-DD (default today)'},
           'reason': {'type': 'string', 'description': "Why, in a sentence, for the targets' history"}}),
    _tool('get_nutrition_rails',
          'The limits a target is checked against: the kcal floor, the maximum daily deficit and weekly loss, '
          'the 7-day weight, maintenance and what it is based on, the current targets and the recovery guardrail '
          '(pause_deficit with its reasons: HRV low 3 nights running, resting HR >3 bpm up, or poor sleep).'),
]
