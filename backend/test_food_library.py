"""
Tests for food_library — ingredients per 100 g/ml with portions, scaling an
amount, meals built from ingredients, supplements, and logging by value — plus
the ingredient estimate's parsing and the coach's my_foods / log_food.
"""
import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import food_library as lib
import food_parse
import nutrition
import nutrition_handler
from models import Food, FoodEntry, TrainingPlan, TrainingWorkout, User

TODAY = date(2026, 11, 1)   # a Sunday
BREAD = {'name': 'Wholegrain Premium', 'brand': 'Brennans', 'calories': 230, 'protein': 9.2, 'carbs': 40,
         'fat': 1.5, 'fiber': 4.6, 'sodium': 440, 'portions': [{'name': 'slice', 'amount': 40}],
         'source': 'label', 'confidence': 0.95}
EGG = {'name': 'Large eggs', 'brand': 'Tesco', 'calories': 131, 'protein': 12.6, 'fat': 9.0,
       'portions': [{'name': 'egg', 'amount': 60}], 'source': 'label', 'confidence': 0.95}
AVOCADO = {'name': 'Avocado', 'calories': 160, 'protein': 2, 'carbs': 8.5, 'fat': 14.7,
           'portions': [{'name': 'medium', 'amount': 150}], 'source': 'ai_estimate', 'confidence': 0.75}
MILK = {'name': 'Semi-skimmed milk', 'basis': 'ml', 'density': 1.03, 'calories': 47, 'protein': 3.5,
        'carbs': 4.8, 'fat': 1.7, 'portions': [{'name': 'glass', 'amount': 250}]}


@pytest.fixture
def db():
    from database import Base
    import models  # noqa: F401
    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    session.add(User(id='u1', email='a@b.c', name='Chris'))
    session.add(User(id='u2', email='x@y.z', name='Other'))
    session.commit()
    yield session
    session.close()


# ── Ingredients ─────────────────────────────────────────────────────────

def test_an_ingredient_keeps_per_100_values_portions_and_where_they_came_from(db):
    f = lib.save_food(db, 'u1', BREAD)
    d = lib.food_dict(f)
    assert (d['calories'], d['basis'], d['default_portion']) == (230, 'g', 'slice')
    assert d['portions'] == [{'name': 'slice', 'amount': 40}]
    assert (d['source'], d['confidence']) == ('label', 0.95)
    manual = lib.save_food(db, 'u1', {'name': 'Oats', 'calories': 375, 'confidence': 0.3})
    assert (manual.source, manual.confidence, manual.default_portion) == ('manual', 1.0, 'g')


def test_bad_ingredients_are_refused(db):
    for bad, why in (({'calories': 100}, 'needs a name'), ({'name': 'X'}, 'needs calories'),
                     ({'name': 'X', 'calories': 100, 'basis': 'cup'}, '100 g or per 100 ml'),
                     ({'name': 'X', 'calories': -5}, 'negative'),
                     ({'name': 'X', 'calories': 1, 'schedule': 'weekly'}, 'schedule')):
        with pytest.raises(ValueError, match=why):
            lib.save_food(db, 'u1', bad)


def test_correcting_a_label_ingredient_makes_it_the_athletes_own(db):
    f = lib.save_food(db, 'u1', BREAD)
    lib.save_food(db, 'u1', {**BREAD, 'source': None, 'portions': BREAD['portions'], 'name': 'Brennans WG'},
                  food_id=f.id)
    assert (f.source, f.name) == ('label', 'Brennans WG')   # renamed only: still the label's figures
    lib.save_food(db, 'u1', {**{k: v for k, v in BREAD.items() if k != 'source'}, 'fat': 1.2}, food_id=f.id)
    assert (f.source, f.confidence, f.fat) == ('manual', 1.0, 1.2)


def test_search_matches_name_and_brand_and_hides_other_athletes_and_archived(db):
    lib.save_food(db, 'u1', BREAD)
    lib.save_food(db, 'u1', EGG)
    lib.save_food(db, 'u2', {**BREAD, 'name': 'Their bread'})
    assert [f.name for f in lib.foods(db, 'u1', 'brennans')] == ['Wholegrain Premium']
    assert [f.name for f in lib.foods(db, 'u1', 'tesco egg')] == ['Large eggs']
    assert len(lib.foods(db, 'u1')) == 2


# ── Amounts ─────────────────────────────────────────────────────────────

def test_amounts_scale_from_per_100_values(db):
    bread = lib.save_food(db, 'u1', BREAD)
    two = lib.food_item(bread, 2, 'slice')
    assert (two['calories'], two['protein'], two['fat'], two['sodium']) == (184, 7.4, 1.2, 352)
    assert (two['serving_unit'], two['amount'], two['amount_unit']) == ('slice (40 g)', 80, 'g')
    assert lib.food_item(bread, 50, 'g')['calories'] == 115
    avocado = lib.save_food(db, 'u1', AVOCADO)
    assert lib.food_item(avocado, 0.5, 'medium')['calories'] == 120
    assert lib.food_item(avocado, 1, 'medium')['calories'] == 240


def test_liquids_are_per_100_ml_and_convert_with_density(db):
    milk = lib.save_food(db, 'u1', MILK)
    glass = lib.food_item(milk, 1, 'glass')
    assert (glass['calories'], glass['amount'], glass['amount_unit']) == (118, 250, 'ml')
    assert lib.food_item(milk, 103, 'g')['amount'] == 100   # 103 g of milk is 100 ml
    no_density = lib.save_food(db, 'u1', {**MILK, 'name': 'Juice', 'density': None})
    with pytest.raises(ValueError, match='density'):
        lib.food_item(no_density, 100, 'g')
    with pytest.raises(ValueError, match='no portion'):
        lib.food_item(milk, 1, 'cup')
    with pytest.raises(ValueError, match='How much'):
        lib.food_item(milk, 0, 'glass')


def test_logging_an_ingredient_copies_its_figures_and_records_the_amount(db):
    bread = lib.save_food(db, 'u1', BREAD)
    # Figures sent with a library reference are ignored: the app scales the label
    [e] = nutrition.add_items(db, 'u1', [{'food_id': bread.id, 'qty': 2, 'portion': 'slice', 'calories': 9999}],
                              TODAY, 'breakfast')
    assert (e.calories, e.food_id, e.amount, e.amount_unit) == (184, bread.id, 80, 'g')
    assert (e.source, e.confidence) == ('label', 0.95) and bread.use_count == 1
    # Correcting the ingredient later leaves the logged entry alone
    lib.save_food(db, 'u1', {**BREAD, 'calories': 250}, food_id=bread.id)
    assert e.calories == 184
    with pytest.raises(LookupError):
        nutrition.add_items(db, 'u2', [{'food_id': bread.id, 'qty': 1}], TODAY, 'breakfast')


def test_a_logged_ingredient_can_take_a_new_amount(db):
    avocado = lib.save_food(db, 'u1', AVOCADO)
    [e] = nutrition.add_items(db, 'u1', [{'food_id': avocado.id, 'qty': 0.5, 'portion': 'medium'}], TODAY, 'breakfast')
    nutrition.update_entry(db, 'u1', e.id, {'qty': 1, 'portion': 'medium'})
    assert (e.calories, e.amount, e.serving_qty) == (240, 150, 1)
    [free] = nutrition.add_items(db, 'u1', [{'food_name': 'Toast', 'calories': 100}], TODAY, 'breakfast')
    with pytest.raises(ValueError, match='ingredient'):
        nutrition.update_entry(db, 'u1', free.id, {'qty': 2})


def test_removing_an_ingredient_archives_it_when_something_uses_it(db):
    unused = lib.save_food(db, 'u1', EGG)
    assert lib.remove_food(db, 'u1', unused.id) == 'deleted'
    bread = lib.save_food(db, 'u1', BREAD)
    lib.save_meal(db, 'u1', 'Toast', [{'food_id': bread.id, 'qty': 2, 'portion': 'slice'}])
    assert lib.remove_food(db, 'u1', bread.id) == 'archived'
    assert lib.foods(db, 'u1') == [] and lib.foods(db, 'u1', include_archived=True) == [bread]


# ── Meals ───────────────────────────────────────────────────────────────

def _toast(db):
    bread, egg, avocado = (lib.save_food(db, 'u1', x) for x in (BREAD, EGG, AVOCADO))
    meal = lib.save_meal(db, 'u1', 'Avocado Egg Toast', [
        {'food_id': bread.id, 'qty': 2, 'portion': 'slice'},
        {'food_id': egg.id, 'qty': 2, 'portion': 'egg'},
        {'food_id': avocado.id, 'qty': 0.5, 'portion': 'medium'},
        {'item': {'food_name': 'Butter', 'calories': 72, 'fat': 8}, 'source': 'ai_estimate', 'confidence': 0.7},
    ], meal_time='breakfast')
    return meal, bread


def test_a_meal_follows_its_ingredients_but_logged_meals_stay_put(db):
    meal, bread = _toast(db)
    assert lib.meal_dict(db, 'u1', meal)['calories'] == 184 + 157 + 120 + 72
    logged = lib.log_meal(db, 'u1', meal.id, TODAY)
    assert {e.meal_id for e in logged} == {meal.id} and len({e.group_id for e in logged}) == 1
    assert [e.source for e in logged] == ['label', 'label', 'ai_estimate', 'ai_estimate']
    assert {e.meal_time for e in logged} == {'breakfast'} and meal.use_count == 1

    lib.save_food(db, 'u1', {**BREAD, 'calories': 250}, food_id=bread.id)
    assert lib.meal_dict(db, 'u1', meal)['calories'] == 200 + 157 + 120 + 72
    assert logged[0].calories == 184


def test_bad_meals_are_refused(db):
    bread = lib.save_food(db, 'u1', BREAD)
    with pytest.raises(ValueError, match='name'):
        lib.save_meal(db, 'u1', '', [{'food_id': bread.id, 'qty': 1}])
    with pytest.raises(ValueError, match='at least one'):
        lib.save_meal(db, 'u1', 'Empty', [])
    with pytest.raises(ValueError, match='no portion'):
        lib.save_meal(db, 'u1', 'Odd', [{'food_id': bread.id, 'qty': 1, 'portion': 'loaf'}])
    with pytest.raises(LookupError):
        lib.save_meal(db, 'u2', 'Theirs', [{'food_id': bread.id, 'qty': 1}])


def test_editing_a_meal_replaces_its_components(db):
    meal, bread = _toast(db)
    lib.save_meal(db, 'u1', 'Toast', [{'food_id': bread.id, 'qty': 3, 'portion': 'slice'}], 'breakfast', meal_id=meal.id)
    assert (meal.name, lib.meal_dict(db, 'u1', meal)['calories']) == ('Toast', 276)


# ── Supplements ─────────────────────────────────────────────────────────

def test_supplements_are_scheduled_ingredients_ticked_once_a_day(db):
    monday = TODAY - timedelta(days=TODAY.weekday())
    db.add(TrainingPlan(id='p1', user_id='u1', name='Plan', status='active',
                        start_date=datetime.combine(monday, datetime.min.time()), total_weeks=2))
    db.add(TrainingWorkout(plan_id='p1', week_number=1, day_of_week=6, workout_type='long', description='Long'))
    db.commit()
    creatine = lib.save_food(db, 'u1', {'name': 'Creatine', 'calories': 0,
                                        'portions': [{'name': 'scoop', 'amount': 5}], 'schedule': 'daily'})
    whey = lib.save_food(db, 'u1', {'name': 'Whey', 'calories': 400, 'protein': 80,
                                    'portions': [{'name': 'scoop', 'amount': 30}], 'schedule': 'key_days'})
    nutrition.take_supplement(db, 'u1', creatine.id, TODAY)
    nutrition.take_supplement(db, 'u1', creatine.id, TODAY)   # ticking twice logs once
    sups = {s['name']: s for s in nutrition.supplements_for(db, 'u1', TODAY, 'key')}
    assert sups['Creatine']['taken'] and not sups['Whey']['taken'] and sups['Whey']['due']
    assert sups['Whey']['dose'] == 'scoop (30 g)' and sups['Whey']['dose_calories'] == 120
    assert db.query(FoodEntry).filter(FoodEntry.food_id == creatine.id).count() == 1
    assert not nutrition.supplements_for(db, 'u1', TODAY, 'rest')[1]['due']
    nutrition.take_supplement(db, 'u1', creatine.id, TODAY, taken=False)
    assert db.query(FoodEntry).count() == 0


# ── Ingredient estimate ─────────────────────────────────────────────────

def test_an_ingredient_estimate_is_cleaned_into_food_fields():
    food = food_parse.clean_food({
        'name': 'Wholegrain Premium', 'brand': 'Brennans', 'basis': 'cup',
        'per_100': {'calories': '230', 'protein': 9.2, 'fat': -1, 'sodium': 440},
        'portions': [{'name': 'slice', 'amount': 40}, {'name': '', 'amount': 5}],
        'default_portion': 'slice', 'from_label': True, 'confidence': 0.95})
    assert (food['basis'], food['calories'], food['fat'], food['source']) == ('g', 230, 0, 'label')
    assert food['portions'] == [{'name': 'slice', 'amount': 40}]
    with pytest.raises(ValueError, match="Couldn't make out"):
        food_parse.clean_food({'name': None})


def test_an_ingredient_photo_goes_to_the_model_with_the_food_prompt(monkeypatch):
    import anthropic_client
    import llm_client
    from test_nutrition import PNG
    calls = []
    client = object.__new__(anthropic_client.AnthropicClient)
    client.chat_modes = {'standard': 'sonnet'}
    reply = {'name': 'Large eggs', 'brand': 'Tesco', 'basis': 'g', 'per_100': {'calories': 131},
             'portions': [{'name': 'egg', 'amount': 60}], 'from_label': True, 'confidence': 0.95}
    client.converse_with_tool_handler = lambda **kw: calls.append(kw) or {'content': [{'text': json.dumps(reply)}]}
    monkeypatch.setattr(llm_client, 'get_llm_client', lambda: client)
    food = food_parse.estimate_food(None, PNG)
    assert calls[0]['system_prompt'] == food_parse.FOOD_PROMPT
    assert calls[0]['messages'][0]['content'][0]['type'] == 'image'
    assert (food['name'], food['source']) == ('Large eggs', 'label')


# ── Coach tools ─────────────────────────────────────────────────────────

@pytest.fixture
def handler(db, tmp_path, monkeypatch):
    monkeypatch.setattr(nutrition_handler, 'SessionLocal', lambda: db)
    monkeypatch.setattr(nutrition_handler, 'garmin_db_for', lambda email: tmp_path / 'missing.db')
    monkeypatch.setattr(db, 'close', lambda: None)
    return nutrition_handler.NutritionToolHandler(SimpleNamespace(id='u1', email='a@b.c'), None)


def test_the_coach_sees_the_library_and_logs_ingredients_by_amount(handler, db):
    meal, bread = _toast(db)
    lib_view = handler.execute_tool('my_foods', {'query': 'brennans'})
    assert [f['name'] for f in lib_view['foods']] == ['Wholegrain Premium']
    assert lib_view['meals'][0]['name'] == 'Avocado Egg Toast'
    result = handler.execute_tool('log_food', {
        'meal_time': 'breakfast',
        'foods': [{'food_id': bread.id, 'qty': 2, 'portion': 'slice'}],
        'items': [{'food_name': 'Marmalade', 'calories': 40, 'confidence': 0.6}]})
    assert result['success'] is True
    assert [(e['food_name'], e['calories'], e['source']) for e in result['logged']] == [
        ('Wholegrain Premium', 184, 'label'), ('Marmalade', 40, 'ai_estimate')]
