"""
Tests for nutrition — logging, energy balance, the weight trend, the recovery
guardrail and the rails on targets — plus the free-text estimate's parsing
and the coach's nutrition tools.
"""
import json
import sqlite3
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import food_parse
import nutrition
import nutrition_handler
from models import FoodEntry, Goal, NutritionTarget, TrainingPlan, TrainingWorkout, User

TODAY = date(2026, 10, 31)   # a Saturday
BREAD = {'food_name': 'Wholemeal bread', 'serving_qty': 2, 'serving_unit': 'slice',
         'calories': 190, 'protein': 8, 'carbs': 32, 'fat': 2, 'fiber': 5}


def _iso(n):
    """The date n days before TODAY"""
    return (TODAY - timedelta(days=n)).isoformat()


@pytest.fixture
def db():
    from database import Base
    import models  # noqa: F401
    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    session.add(User(id='u1', email='a@b.c', name='Chris'))
    session.commit()
    yield session
    session.close()


@pytest.fixture
def conn():
    c = sqlite3.connect(':memory:')
    c.executescript("""
        CREATE TABLE daily_summary (calendar_date TEXT PRIMARY KEY, bmr_kilocalories REAL,
                                    active_kilocalories REAL);
        CREATE TABLE activity (activity_id INTEGER, activity_type TEXT, start_time_local TEXT,
                               distance_meters REAL, duration_seconds REAL);
        CREATE TABLE weight (timestamp INTEGER PRIMARY KEY, calendar_date TEXT, weight REAL,
                             body_fat REAL, body_water REAL, bone_mass REAL, muscle_mass REAL, source TEXT);
        CREATE TABLE hrv (calendar_date TEXT, last_night_avg REAL, weekly_avg REAL,
                          baseline_low REAL, baseline_upper REAL, status TEXT, raw_json TEXT);
        CREATE TABLE sleep (calendar_date TEXT, average_hr_sleep REAL, raw_json TEXT,
                            sleep_score_overall INTEGER);
        CREATE TABLE heart_rate (calendar_date TEXT, resting_hr INTEGER);
    """)
    yield c
    c.close()


def _burn(c, days_back, bmr=2100, active=600):
    c.execute('INSERT INTO daily_summary VALUES (?,?,?)', (_iso(days_back), bmr, active))


def _weigh(c, days_back, kg, source='INDEX_SCALE'):
    c.execute('INSERT INTO weight (timestamp, calendar_date, weight, source) VALUES (?,?,?,?)',
              (10_000 - days_back, _iso(days_back), kg * 1000, source))


def _eat(db, days_back, kcal, meal='dinner', **macros):
    nutrition.add_items(db, 'u1', [{'food_name': 'Food', 'calories': kcal, **macros}], _iso(days_back), meal)


def _night(c, days_back, status=None, resting=None, score=None):
    if status:
        c.execute('INSERT INTO hrv VALUES (?,?,?,?,?,?,?)', (_iso(days_back), 40, 42, 37, 56, status, '{}'))
    if score is not None:
        c.execute('INSERT INTO sleep VALUES (?,?,?,?)', (_iso(days_back), 50, '{}', score))
    if resting is not None:
        c.execute('INSERT INTO heart_rate VALUES (?,?)', (_iso(days_back), resting))


def _plan(db, workouts):
    """An active plan starting on the Monday of TODAY's week, {days_from_monday: type}"""
    monday = TODAY - timedelta(days=TODAY.weekday())
    db.add(TrainingPlan(id='p1', user_id='u1', name='Plan', status='active',
                        start_date=datetime.combine(monday, datetime.min.time()), total_weeks=4))
    for offset, kind in workouts.items():
        db.add(TrainingWorkout(plan_id='p1', week_number=offset // 7 + 1, day_of_week=offset % 7,
                               workout_type=kind, description=kind, distance_km=16 if kind == 'long' else 8))
    db.commit()


# ── Logging ─────────────────────────────────────────────────────────────

def test_a_meal_of_several_items_shares_a_group_and_estimates_keep_confidence(db):
    entries = nutrition.add_items(db, 'u1', [{**BREAD, 'confidence': 0.7},
                                             {'food_name': 'Butter', 'calories': 72, 'confidence': 2}],
                                  TODAY, 'lunch', source='ai_estimate')
    assert len({e.group_id for e in entries}) == 1
    assert [e.confidence for e in entries] == [0.7, 0.99]
    assert nutrition.entry_dict(entries[0])['estimate'] is True


def test_a_meal_built_from_several_sources_is_one_group_with_each_items_own_source(db):
    entries = nutrition.add_items(db, 'u1', [
        {**BREAD, 'source': 'label', 'confidence': 0.95},
        {'food_name': 'Avocado', 'calories': 240, 'source': 'ai_estimate', 'confidence': 0.7},
        {'food_name': 'Eggs', 'calories': 180, 'source': 'manual', 'confidence': 0.4},
        {'food_name': 'Butter', 'calories': 72},
    ], TODAY, 'breakfast')
    assert len({e.group_id for e in entries}) == 1
    assert [(e.source, e.confidence) for e in entries] == [
        ('label', 0.95), ('ai_estimate', 0.7), ('manual', 1.0), ('manual', 1.0)]
    with pytest.raises(ValueError, match='source'):
        nutrition.add_items(db, 'u1', [{**BREAD, 'source': 'guess'}], TODAY, 'breakfast')


def test_manual_items_are_exact_and_bad_items_are_refused(db):
    [e] = nutrition.add_items(db, 'u1', [{**BREAD, 'confidence': 0.3}], TODAY, 'lunch')
    assert e.confidence == 1.0 and e.source == 'manual'
    with pytest.raises(ValueError, match='needs calories'):
        nutrition.add_items(db, 'u1', [{'food_name': 'Toast'}], TODAY, 'lunch')
    with pytest.raises(ValueError, match='meal_time'):
        nutrition.add_items(db, 'u1', [BREAD], TODAY, 'brunch')
    with pytest.raises(ValueError, match='negative'):
        nutrition.add_items(db, 'u1', [{**BREAD, 'fat': -1}], TODAY, 'lunch')


def test_editing_an_estimate_makes_it_the_athletes_own_figures(db):
    [e] = nutrition.add_items(db, 'u1', [{**BREAD, 'confidence': 0.6}], TODAY, 'lunch', source='ai_estimate')
    nutrition.update_entry(db, 'u1', e.id, {'meal_time': 'dinner'})
    assert (e.source, e.confidence) == ('ai_estimate', 0.6)
    nutrition.update_entry(db, 'u1', e.id, {'calories': 220})
    assert (e.calories, e.source, e.confidence, e.protein) == (220, 'manual', 1.0, 8)


def test_delete_one_item_or_the_whole_meal(db):
    a, b, c = nutrition.add_items(db, 'u1', [BREAD, BREAD, BREAD], TODAY, 'lunch')
    assert nutrition.delete_entry(db, 'u1', a.id) == 1
    assert nutrition.delete_entry(db, 'u1', b.id, whole_meal=True) == 2
    assert db.query(FoodEntry).count() == 0
    with pytest.raises(LookupError):
        nutrition.delete_entry(db, 'u1', 'nope')


def test_repeat_yesterdays_breakfast(db):
    nutrition.add_items(db, 'u1', [BREAD, {'food_name': 'Milk', 'calories': 90}], _iso(1), 'breakfast')
    _eat(db, 1, 700, 'dinner')
    copies = nutrition.repeat_meal(db, 'u1', 'breakfast', _iso(1), TODAY)
    assert sorted(c.food_name for c in copies) == ['Milk', 'Wholemeal bread']
    assert {c.calendar_date for c in copies} == {TODAY.isoformat()}
    with pytest.raises(LookupError):
        nutrition.repeat_meal(db, 'u1', 'lunch', _iso(1), TODAY)






def test_csv_export_has_every_entry(db):
    _eat(db, 0, 500, protein=30)
    _eat(db, 1, 600)
    lines = nutrition.export_csv(db, 'u1').strip().splitlines()
    assert lines[0].startswith('calendar_date,meal_time,logged_at,food_name')
    assert len(lines) == 3


# ── Expenditure and balance ─────────────────────────────────────────────

def test_todays_expenditure_is_projected_from_a_full_days_bmr(conn):
    for n in range(1, 8):
        _burn(conn, n, bmr=2100)
    _burn(conn, 0, bmr=800, active=300)   # a partial day at sync time
    exp = nutrition.expenditure_by_day(conn, TODAY - timedelta(days=1), TODAY, TODAY)
    assert exp[TODAY] == {'bmr': 2100, 'active': 300, 'total': 2400, 'complete': False}
    assert exp[TODAY - timedelta(days=1)]['complete'] is True


def test_a_past_day_synced_part_way_through_is_not_complete(conn):
    for n in range(2, 9):
        _burn(conn, n, bmr=2100)
    _burn(conn, 1, bmr=800, active=50)
    exp = nutrition.expenditure_by_day(conn, TODAY - timedelta(days=1), TODAY - timedelta(days=1), TODAY)
    assert exp[TODAY - timedelta(days=1)] == {'bmr': 2100, 'active': 50, 'total': 2150, 'complete': False}


def test_unlogged_days_are_left_out_never_counted_as_zero(db, conn):
    for n in range(0, 10):
        _burn(conn, n)
    for n in (1, 2, 3):
        _eat(db, n, 2200)
    nutrition.add_items(db, 'u1', [{'food_name': 'Creatine', 'calories': 0}], _iso(4), 'supplement')
    result = nutrition.energy_balance(db, conn, 'u1', TODAY, days=7)
    by_date = {d['date']: d for d in result['days']}
    assert by_date[_iso(4)]['logged'] is False and by_date[_iso(4)]['intake_kcal'] is None
    assert by_date[_iso(1)]['balance_kcal'] == -500
    # Today is under way, so it has no balance yet
    assert by_date[_iso(0)]['balance_kcal'] is None
    # 3 logged days is too few for a 7-day average
    assert by_date[_iso(1)]['balance_7d_kcal'] is None
    assert result['last_7_days'] == {'logged_days': 3, 'balance_kcal': -1500, 'target_balance_kcal': None}


def test_rolling_balance_and_projected_loss(db, conn):
    for n in range(0, 12):
        _burn(conn, n)
    for n in range(1, 6):
        _eat(db, n, 2300)
    result = nutrition.energy_balance(db, conn, 'u1', TODAY, days=7)
    assert result['balance_7d_kcal'] == -400
    assert result['projected_kg_per_week'] == round(-400 * 7 / 7700, 2)


# ── Weight ──────────────────────────────────────────────────────────────

def test_weight_rate_needs_three_weeks_and_ignores_profile_weights(db, conn):
    for n in (0, 3, 6, 9):
        _weigh(conn, n, 86.0)
    _weigh(conn, 1, 70.0, source='USER_SETTING')
    progress = nutrition.weight_progress(db, conn, 'u1', TODAY)
    assert progress['rate_kg_per_week'] is None and 'Needs weigh-ins spanning 21 days' in progress['trend_note']
    assert progress['current_kg_7d'] == 86.0


def test_weight_rate_eta_and_too_fast(db, conn):
    # Losing 0.5 kg a week over 4 weeks
    for n in range(0, 28, 2):
        _weigh(conn, n, round(86 + n * 0.5 / 7, 2))
    db.add(NutritionTarget(user_id='u1', effective_date=_iso(30), goal_weight_kg=80))
    db.commit()
    progress = nutrition.weight_progress(db, conn, 'u1', TODAY)
    assert progress['rate_kg_per_week'] == pytest.approx(-0.5, abs=0.01)
    assert progress['eta']['weeks'] == pytest.approx((progress['current_kg_7d'] - 80) / 0.5, abs=0.2)
    assert progress['losing_too_fast'] is False

    conn.execute('DELETE FROM weight')
    for n in range(0, 28, 2):
        _weigh(conn, n, round(86 + n * 1.0 / 7, 2))   # 1 kg a week
    assert nutrition.weight_progress(db, conn, 'u1', TODAY)['losing_too_fast'] is True


# ── Recovery guardrail ──────────────────────────────────────────────────

def test_guardrail_is_quiet_when_recovery_is_fine(conn):
    for n in range(0, 10):
        _night(conn, n, status='BALANCED', resting=48, score=80)
    g = nutrition.recovery_guardrail(conn, TODAY)
    assert g['pause_deficit'] is False and g['reasons'] == []


def test_guardrail_three_low_hrv_nights_running(conn):
    for n in range(3, 10):
        _night(conn, n, status='BALANCED')
    _night(conn, 2, status='UNBALANCED')
    _night(conn, 1, status='LOW')
    assert nutrition.recovery_guardrail(conn, TODAY)['pause_deficit'] is False
    _night(conn, 0, status='LOW')
    g = nutrition.recovery_guardrail(conn, TODAY)
    assert g['pause_deficit'] is True and g['hrv_low_nights'] == 3
    assert g['reasons'] == ['HRV LOW for 3 nights running']


def test_guardrail_resting_hr_up_on_the_previous_week(conn):
    for n in range(1, 8):
        _night(conn, n, resting=48)
    _night(conn, 0, resting=51)
    assert nutrition.recovery_guardrail(conn, TODAY)['pause_deficit'] is False
    conn.execute('UPDATE heart_rate SET resting_hr = 52 WHERE calendar_date = ?', (_iso(0),))
    g = nutrition.recovery_guardrail(conn, TODAY)
    assert g['pause_deficit'] is True and g['resting_hr_rise'] == 4


def test_guardrail_poor_sleep_on_four_of_seven_nights(conn):
    for n, score in enumerate([55, 70, 58, 80, 59, 75, 82]):
        _night(conn, n, score=score)
    assert nutrition.recovery_guardrail(conn, TODAY)['pause_deficit'] is False
    conn.execute('UPDATE sleep SET sleep_score_overall = 50 WHERE calendar_date = ?', (_iso(1),))
    assert nutrition.recovery_guardrail(conn, TODAY)['poor_sleep_nights'] == 4


# ── Targets and the rails ───────────────────────────────────────────────

def test_floor_is_1800_or_bmr_and_the_deficit_cap_scales_with_weight():
    assert nutrition.kcal_floor(None) == 1800
    assert nutrition.kcal_floor(2099) == 2099
    assert nutrition.max_deficit(86) == 770          # 0.7 kg a week
    assert nutrition.max_deficit(60) == 660          # 1% of 60 kg = 0.6 kg a week


def test_targets_below_the_floor_or_too_fast_are_refused(db, conn):
    for n in range(1, 15):
        _burn(conn, n, bmr=2100, active=600)
    for n in range(0, 7):
        _weigh(conn, n, 86)
    with pytest.raises(nutrition.TargetError, match='below the safe minimum of 2100'):
        nutrition.set_targets(db, conn, 'u1', TODAY, {'kcal_target': 2000})
    with pytest.raises(nutrition.TargetError, match='cap'):
        nutrition.set_targets(db, conn, 'u1', TODAY, {'deficit_kcal': 900})
    # 2,700 maintenance (Garmin) less 2,200 is a 500 deficit: allowed
    t = nutrition.set_targets(db, conn, 'u1', TODAY, {'kcal_target': 2200, 'deficit_kcal': 500, 'protein_g': 150})
    assert (t.kcal_target, t.deficit_kcal, t.protein_g) == (2200, 500, 150)
    with pytest.raises(nutrition.TargetError, match='faster'):
        nutrition.set_targets(db, conn, 'u1', TODAY, {'target_rate_kg_per_week': 1.0})
    assert db.query(NutritionTarget).count() == 1


def test_new_targets_carry_over_fields_left_out(db, conn):
    nutrition.set_targets(db, conn, 'u1', TODAY - timedelta(days=5), {'kcal_target': 2400, 'protein_g': 150})
    t = nutrition.set_targets(db, conn, 'u1', TODAY, {'protein_g': 160}, set_by='coach', reason='more protein')
    assert (t.kcal_target, t.protein_g, t.set_by) == (2400, 160, 'coach')
    assert nutrition.target_on(db, 'u1', TODAY - timedelta(days=2)).protein_g == 150


def test_observed_maintenance_from_intake_and_weight_trend(db, conn):
    for n in range(1, 29):
        _burn(conn, n, bmr=2100, active=800)   # Garmin says 2,900
        _eat(db, n, 2400)
    for n in range(1, 29, 2):
        _weigh(conn, n, round(86 + (n - 1) * 0.35 / 7, 3))   # losing 0.35 kg a week
    obs = nutrition.observed_maintenance(db, conn, 'u1', TODAY)
    assert obs['kcal'] == pytest.approx(2400 + 0.35 / 7 * 7700, abs=15)   # ~2,785
    assert obs['garmin_kcal'] == 2900 and obs['garmin_minus_observed'] > 100
    assert nutrition.maintenance(db, conn, 'u1', TODAY)['basis'] == 'observed from intake and weight trend'


def test_observed_maintenance_waits_for_three_weeks(db, conn):
    for n in range(1, 10):
        _eat(db, n, 2400)
    obs = nutrition.observed_maintenance(db, conn, 'u1', TODAY)
    assert obs['kcal'] is None and 'Needs 21 logged days' in obs['note']


# ── Summary, supplements and fuelling ───────────────────────────────────

def test_summary_warns_on_low_intake_by_day_kind(db, conn):
    _plan(db, {3: 'tempo', 4: 'rest'})          # Thursday tempo, Friday rest
    for n in range(0, 7):
        _weigh(conn, n, 86)
    _eat(db, 2, 1700, protein=120)               # Thursday: training day under 1,800
    _eat(db, 1, 1700)                            # Friday: rest day over 1,600
    s = nutrition.nutrition_summary(db, conn, 'u1', TODAY)
    assert [w['date'] for w in s['warnings']] == [_iso(2)]
    thursday = next(d for d in s['days'] if d['date'] == _iso(2))
    assert thursday['day_kind'] == 'key' and thursday['protein_per_kg'] == round(120 / 86, 2)
    assert s['logged_days'] == 2 and s['averages']['calories'] == 1700




def test_fuelling_check_flags_a_deficit_before_a_long_run(db, conn):
    _plan(db, {6: 'long'})                       # Sunday long run, tomorrow
    _burn(conn, 1, bmr=2100, active=600)
    _eat(db, 1, 2000, carbs=200)                 # Friday short; Saturday (today) under way
    db.add(NutritionTarget(user_id='u1', effective_date=_iso(10), kcal_target=2300, deficit_kcal=400))
    db.commit()
    result = nutrition.fuelling_check(db, conn, 'u1', TODAY + timedelta(days=1), TODAY)
    assert result['session']['kind'] == 'key' and result['session']['planned']['type'] == 'long'
    assert [f['kind'] for f in result['flags']] == ['deficit_target_on_key_day']

    friday = nutrition.fuelling_check(db, conn, 'u1', TODAY, TODAY)
    assert friday['session']['kind'] == 'rest' and friday['flags'] == []


def test_race_day_is_a_key_day(db, conn):
    db.add(Goal(user_id='u1', name='5K', race_distance='5k',
                race_date=datetime.combine(TODAY + timedelta(days=1), datetime.min.time()) + timedelta(hours=10)))
    db.commit()
    _burn(conn, 1)
    _eat(db, 1, 2200)
    result = nutrition.fuelling_check(db, conn, 'u1', TODAY + timedelta(days=1), TODAY)
    assert result['session']['race'] is True and result['session']['kind'] == 'key'


def test_everything_works_before_the_first_garmin_sync(db):
    _eat(db, 0, 500)
    view = nutrition.day_view(db, None, 'u1', TODAY, TODAY)
    assert view['totals']['calories'] == 500 and view['expenditure'] is None
    assert view['guardrail']['pause_deficit'] is False
    assert nutrition.energy_balance(db, None, 'u1', TODAY)['days'][-1]['logged'] is True


# ── Free-text estimate ──────────────────────────────────────────────────

def test_estimate_reply_is_cleaned():
    reply = '```json\n' + json.dumps({'meal_time': 'elevenses', 'items': [
        {'food_name': 'Ham', 'serving_qty': '2', 'calories': 60.4, 'protein': 10, 'confidence': 1.5},
        {'food_name': 'Mystery', 'protein': 3},
        {'food_name': 'Cheddar', 'calories': 125, 'fat': -2, 'confidence': 'high'},
    ]}) + '\n```'
    result = food_parse.clean_estimate(food_parse._parse_json(reply))
    assert result['meal_time'] is None
    assert [i['food_name'] for i in result['items']] == ['Ham', 'Cheddar']
    ham, cheese = result['items']
    assert (ham['calories'], ham['serving_qty'], ham['confidence']) == (60, 2.0, 0.99)
    assert cheese['fat'] == 0 and cheese['confidence'] == 0.5


def test_estimate_calls_the_model_once_without_tools(monkeypatch):
    calls = []

    class FakeLLM:
        chat_modes = {'standard': 'sonnet'}

        def converse_with_tool_handler(self, **kw):
            calls.append(kw)
            return {'content': [{'text': json.dumps({'meal_time': 'lunch', 'items': [BREAD]})}]}

    import llm_client
    monkeypatch.setattr(llm_client, 'get_llm_client', lambda: FakeLLM())
    result = food_parse.estimate('2 slices wholemeal')
    assert result['meal_time'] == 'lunch' and result['items'][0]['calories'] == 190
    assert calls[0]['tools'] == [] and calls[0]['model_id'] == 'sonnet'
    with pytest.raises(ValueError):
        food_parse.estimate('  ')


# ── Coach tools ─────────────────────────────────────────────────────────

@pytest.fixture
def handler(db, tmp_path, monkeypatch):
    path = tmp_path / 'garmin.db'
    c = sqlite3.connect(path)
    c.execute('CREATE TABLE daily_summary (calendar_date TEXT, bmr_kilocalories REAL, active_kilocalories REAL)')
    c.execute('INSERT INTO daily_summary VALUES (?,?,?)', (date.today().isoformat(), 2100, 100))
    c.commit()
    c.close()
    monkeypatch.setattr(nutrition_handler, 'SessionLocal', lambda: db)
    monkeypatch.setattr(nutrition_handler, 'garmin_db_for', lambda email: path)
    monkeypatch.setattr(db, 'close', lambda: None)
    return nutrition_handler.NutritionToolHandler(SimpleNamespace(id='u1', email='a@b.c'), None)


def test_log_food_tool_saves_ai_estimates(handler, db):
    result = handler.execute_tool('log_food', {'meal_time': 'lunch', 'items': [{**BREAD, 'confidence': 0.7}]})
    assert result['success'] is True and result['logged'][0]['source'] == 'ai_estimate'
    assert result['day']['calories'] == 190
    assert handler.execute_tool('log_food', {'meal_time': 'lunch', 'items': []})['success'] is False


def test_set_targets_tool_returns_the_refusal(handler, db):
    result = handler.execute_tool('set_nutrition_targets', {'kcal_target': 1500})
    assert result['success'] is False and 'safe minimum' in result['error']
    ok = handler.execute_tool('set_nutrition_targets', {'kcal_target': 2300, 'reason': 'start a small deficit'})
    assert ok['success'] is True and ok['target']['set_by'] == 'coach'


def test_read_tools_answer(handler):
    assert 'days' in handler.execute_tool('nutrition_summary', {'days': 3})
    assert 'maintenance' in handler.execute_tool('energy_balance', {})
    assert 'series' not in handler.execute_tool('weight_progress', {})
    assert 'flags' in handler.execute_tool('fuelling_check', {})
    rails = handler.execute_tool('get_nutrition_rails', {})
    assert rails['kcal_floor'] == 1800 and 'guardrail' in rails


# ── Photos ──────────────────────────────────────────────────────────────

PNG = 'data:image/png;base64,' + 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=='


def test_photos_are_checked_before_anything_is_sent():
    assert food_parse.decode_image(PNG)[0] == 'image/png'
    for bad, why in (('not a data url', "couldn't be read"), ('data:image/png;base64,@@@', "couldn't be read"),
                     ('data:application/pdf;base64,AAAA', 'JPEG, PNG or WebP')):
        with pytest.raises(ValueError, match=why):
            food_parse.decode_image(bad)


def test_a_label_photo_goes_to_the_model_as_an_image_and_comes_back_as_label_items(monkeypatch):
    import anthropic_client
    import llm_client
    calls = []
    client = object.__new__(anthropic_client.AnthropicClient)
    client.chat_modes = {'standard': 'sonnet'}
    reply = {'meal_time': None, 'items': [{'food_name': 'Brennans Wholegrain', 'serving_qty': 2,
                                           'serving_unit': 'slice (40 g)', 'calories': 184, 'protein': 7.4,
                                           'from_label': True, 'confidence': 0.95}]}
    client.converse_with_tool_handler = lambda **kw: calls.append(kw) or {'content': [{'text': json.dumps(reply)}]}
    monkeypatch.setattr(llm_client, 'get_llm_client', lambda: client)

    result = food_parse.estimate('2 slices', PNG)
    [message] = calls[0]['messages']
    assert message['content'][0]['type'] == 'image' and message['content'][0]['source']['media_type'] == 'image/png'
    assert message['content'][1] == {'type': 'text', 'text': '2 slices'}
    assert result['items'][0]['from_label'] is True and result['items'][0]['confidence'] == 0.95


def test_photos_need_a_provider_that_takes_them(monkeypatch):
    import llm_client
    monkeypatch.setattr(llm_client, 'get_llm_client', lambda: SimpleNamespace(chat_modes={}))
    with pytest.raises(ValueError, match='Claude API or Gemini'):
        food_parse.estimate(None, PNG)


def test_label_items_keep_their_confidence_until_edited(db):
    [e] = nutrition.add_items(db, 'u1', [{**BREAD, 'confidence': 0.95}], TODAY, 'breakfast', source='label')
    assert (e.source, e.confidence) == ('label', 0.95)
    nutrition.update_entry(db, 'u1', e.id, {'fat': 1.2})
    assert (e.source, e.confidence) == ('manual', 1.0)


def test_estimates_go_to_the_quick_model_first_and_fall_back_to_the_main_one(monkeypatch):
    import llm_client
    calls = []

    class Fake:
        def __init__(self, name, fail=False):
            self.name, self.fail = name, fail

        def converse_with_tool_handler(self, **kw):
            calls.append(self.name)
            if self.fail:
                raise RuntimeError('429 RESOURCE_EXHAUSTED')
            return {'content': [{'text': json.dumps({'meal_time': 'lunch', 'items': [BREAD]})}]}

    monkeypatch.setattr(llm_client, 'get_llm_client', lambda: Fake('claude'))
    monkeypatch.setattr(llm_client, 'get_quick_client', lambda: Fake('gemini'))
    assert food_parse.estimate('2 slices')['items'][0]['calories'] == 190
    assert calls == ['gemini']
    calls.clear()
    monkeypatch.setattr(llm_client, 'get_quick_client', lambda: Fake('gemini', fail=True))
    assert food_parse.estimate('2 slices')['items'][0]['calories'] == 190
    assert calls == ['gemini', 'claude']


def test_the_quick_client_is_gemini_only_when_asked_for(monkeypatch):
    import llm_client
    monkeypatch.setenv('GEMINI_API_KEY', 'k')
    assert llm_client.get_quick_client() is None
    monkeypatch.setenv('QUICK_LLM_PROVIDER', 'gemini')
    quick = llm_client.get_quick_client()
    assert type(quick).__name__ == 'GeminiClient' and quick.model_id == 'gemini-3.5-flash-lite'


def test_gemini_gets_the_photo_as_image_bytes(monkeypatch):
    from gemini_client import GeminiClient
    monkeypatch.setenv('GEMINI_API_KEY', 'k')
    [content] = GeminiClient()._convert_messages([food_parse._photo_message('2 slices', PNG)])
    image, note = content.parts
    assert image.inline_data.mime_type == 'image/png' and image.inline_data.data.startswith(b'\x89PNG')
    assert note.text == '2 slices'


def test_free_chat_is_gemini_with_a_key_and_counts_tokens_at_no_cost(monkeypatch):
    from types import SimpleNamespace as NS
    import llm_client
    from gemini_client import GeminiClient
    monkeypatch.delenv('GEMINI_API_KEY', raising=False)
    assert llm_client.get_free_chat_client() is None
    monkeypatch.setenv('GEMINI_API_KEY', 'k')
    client = llm_client.get_free_chat_client()
    assert isinstance(client, GeminiClient) and client.model_id == 'gemini-3.5-flash-lite'
    from google.genai import types
    reply = NS(candidates=[NS(content=types.Content(role='model', parts=[types.Part.from_text(text='Hi')]),
                              finish_reason='STOP')],
               usage_metadata=NS(prompt_token_count=900, candidates_token_count=20, thoughts_token_count=30))
    client.client = NS(models=NS(generate_content=lambda **kw: reply))
    response = client.converse_with_tool_handler([{'role': 'user', 'content': [{'text': 'hi'}]}], [], None)
    assert response['content'] == [{'text': 'Hi'}]
    assert response['usage'] == {'model': 'gemini-3.5-flash-lite', 'input_tokens': 900,
                                 'output_tokens': 50, 'cost_usd': 0.0}
