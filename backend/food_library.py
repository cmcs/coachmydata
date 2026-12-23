"""
The athlete's food library: ingredients recorded once, from a nutrition label,
an AI estimate or typed in, and meals built from them

An ingredient's nutrients are per 100 g, or per 100 ml for a liquid, with
named portions ("slice" = 40 g, "glass" = 250 ml). An amount is a quantity of
a portion or of the unit itself, and its figures are scaled from the per-100
values; grams of a liquid or ml of a solid need the ingredient's density.

A meal's components refer to ingredients, so correcting an ingredient
corrects every meal made with it. Logging copies the figures into
food_entries, where they never change.
"""
from datetime import datetime

from models import Food, FoodEntry, Meal

UNITS = ('g', 'ml')
NUTRIENTS = ('calories', 'protein', 'fat', 'carbs', 'fiber', 'sugar', 'saturated_fat', 'sodium')
FOOD_SOURCES = ('label', 'ai_estimate', 'manual')
SCHEDULES = ('daily', 'key_days')


def _num(v, name):
    if v in (None, ''):
        return None
    try:
        v = float(v)
    except (TypeError, ValueError):
        raise ValueError(f'{name} must be a number')
    if v < 0:
        raise ValueError(f'{name} cannot be negative')
    return v


def _clean_portions(raw):
    out, seen = [], set()
    for p in raw or []:
        name = (p.get('name') or '').strip()[:40]
        amount = _num(p.get('amount'), f'Portion "{name}"')
        if not name or not amount or name.lower() in seen or name in UNITS:
            continue
        seen.add(name.lower())
        out.append({'name': name, 'amount': round(amount, 1)})
    return out


# ── Ingredients ─────────────────────────────────────────────────────────

def food_dict(f):
    return {'id': f.id, 'name': f.name, 'brand': f.brand, 'barcode': f.barcode, 'basis': f.basis,
            'density': f.density, **{n: getattr(f, n) for n in NUTRIENTS},
            'portions': f.portions or [], 'default_portion': f.default_portion or f.basis,
            'source': f.source, 'confidence': f.confidence, 'schedule': f.schedule,
            'archived': bool(f.archived), 'use_count': f.use_count}


def owned_food(db, user_id, food_id):
    return db.query(Food).filter(Food.id == food_id, Food.user_id == user_id).first()


def save_food(db, user_id, data, food_id=None):
    """Create an ingredient, or update one. Changing a model-read ingredient's
    numbers makes them the athlete's own (source manual). Commits."""
    name = (data.get('name') or '').strip()
    if not name:
        raise ValueError('An ingredient needs a name')
    basis = data.get('basis') or 'g'
    if basis not in UNITS:
        raise ValueError('Nutrients are per 100 g or per 100 ml')
    schedule = data.get('schedule') or None
    if schedule and schedule not in SCHEDULES:
        raise ValueError(f'schedule must be one of {", ".join(SCHEDULES)}')
    values = {n: _num(data.get(n), n) for n in NUTRIENTS}
    if values['calories'] is None:
        raise ValueError(f'"{name}" needs calories per 100 {basis}')
    portions = _clean_portions(data.get('portions'))
    default = data.get('default_portion') or (portions[0]['name'] if portions else basis)
    if default not in UNITS and default not in {p['name'] for p in portions}:
        default = basis

    if food_id:
        f = owned_food(db, user_id, food_id)
        if not f:
            raise LookupError('Ingredient not found')
        figures_changed = any(getattr(f, n) != values[n] for n in NUTRIENTS) or f.basis != basis
        if figures_changed and 'source' not in data and f.source != 'manual':
            f.source, f.confidence = 'manual', 1.0
    else:
        f = Food(user_id=user_id)
        db.add(f)
        source = data.get('source') or 'manual'
        if source not in FOOD_SOURCES:
            raise ValueError(f'source must be one of {", ".join(FOOD_SOURCES)}')
        f.source = source
        f.confidence = 1.0 if source == 'manual' else max(0.05, min(float(data.get('confidence') or 0.7), 0.99))
    if food_id and data.get('source') in FOOD_SOURCES:
        f.source = data['source']
        f.confidence = 1.0 if f.source == 'manual' else max(0.05, min(float(data.get('confidence') or f.confidence), 0.99))
    f.name, f.brand = name[:120], (data.get('brand') or '').strip()[:80] or None
    f.barcode = (data.get('barcode') or '').strip()[:32] or None
    f.basis, f.density = basis, _num(data.get('density'), 'density') or None
    for n, v in values.items():
        setattr(f, n, v)
    f.portions, f.default_portion, f.schedule = portions, default, schedule
    db.commit()
    return f


def remove_food(db, user_id, food_id):
    """Delete an ingredient, or archive it (hidden, still read by meals and
    past entries) when a meal or a logged entry uses it. Commits."""
    f = owned_food(db, user_id, food_id)
    if not f:
        raise LookupError('Ingredient not found')
    used = (db.query(FoodEntry).filter(FoodEntry.user_id == user_id, FoodEntry.food_id == f.id).first()
            or any(c.get('food_id') == f.id for m in meals(db, user_id) for c in m.components or []))
    if used:
        f.archived = True
        db.commit()
        return 'archived'
    db.delete(f)
    db.commit()
    return 'deleted'


def foods(db, user_id, query=None, include_archived=False):
    """The library, most used first; `query` matches name or brand"""
    q = db.query(Food).filter(Food.user_id == user_id)
    if not include_archived:
        q = q.filter(Food.archived.is_(False))
    out = q.order_by(Food.use_count.desc(), Food.name).all()
    if query:
        words = query.lower().split()
        out = [f for f in out if all(w in f'{f.name} {f.brand or ""}'.lower() for w in words)]
    return out


# ── Amounts ─────────────────────────────────────────────────────────────

def base_amount(food, qty, portion):
    """How much of the basis unit `qty` × `portion` is: (amount, unit)"""
    qty = _num(qty, 'Quantity')
    if not qty:
        raise ValueError(f'How much {food.name}?')
    portion = portion or food.default_portion or food.basis
    if portion in UNITS:
        if portion == food.basis:
            return qty, food.basis
        if not food.density:
            raise ValueError(f'{food.name} is measured in {food.basis}; add its density to use {portion}')
        # density is g per ml
        return (qty * food.density if portion == 'ml' else qty / food.density), food.basis
    match = next((p for p in food.portions or [] if p['name'] == portion), None)
    if not match:
        raise ValueError(f'{food.name} has no portion "{portion}"')
    return qty * match['amount'], food.basis


def portion_label(food, qty, portion):
    portion = portion or food.default_portion or food.basis
    if portion in UNITS:
        return portion
    match = next((p for p in food.portions or [] if p['name'] == portion), None)
    return f"{portion} ({match['amount']:g} {food.basis})" if match else portion


def food_item(food, qty, portion):
    """The food_entries figures for an amount of an ingredient"""
    amount, unit = base_amount(food, qty, portion)
    k = amount / 100
    item = {'food_name': food.name, 'brand_name': food.brand,
            'serving_qty': round(float(qty), 2), 'serving_unit': portion_label(food, qty, portion),
            'source': food.source, 'confidence': food.confidence,
            'food_id': food.id, 'amount': round(amount, 1), 'amount_unit': unit}
    for n in NUTRIENTS:
        v = getattr(food, n)
        item[n] = None if v is None else round(v * k, 1 if n != 'calories' else 0)
    return item


def resolve(db, user_id, raw):
    """An item to log: a library reference {food_id, qty, portion} becomes the
    ingredient's scaled figures (whatever figures came with it); anything
    else, including items already scaled, is taken as given"""
    if not raw.get('food_id') or 'qty' not in raw:
        return raw
    f = owned_food(db, user_id, raw['food_id'])
    if not f:
        raise LookupError('Ingredient not found')
    f.use_count = (f.use_count or 0) + 1
    f.last_used = datetime.now()
    return food_item(f, raw.get('qty'), raw.get('portion'))


# ── Meals ───────────────────────────────────────────────────────────────

def owned_meal(db, user_id, meal_id):
    return db.query(Meal).filter(Meal.id == meal_id, Meal.user_id == user_id).first()


def meals(db, user_id):
    return (db.query(Meal).filter(Meal.user_id == user_id)
            .order_by(Meal.use_count.desc(), Meal.name).all())


def _clean_components(db, user_id, raw):
    from nutrition import clean_item
    out = []
    for c in raw or []:
        if c.get('food_id'):
            f = owned_food(db, user_id, c['food_id'])
            if not f:
                raise LookupError('Ingredient not found')
            base_amount(f, c.get('qty'), c.get('portion'))   # checks the amount
            out.append({'food_id': f.id, 'qty': float(c['qty']), 'portion': c.get('portion') or f.default_portion})
        else:
            raw = c.get('item') or c
            source = c.get('source') or raw.get('source') or 'manual'
            source = source if source in FOOD_SOURCES else 'manual'
            confidence = c.get('confidence') or raw.get('confidence') or 0.5
            out.append({'item': clean_item(raw), 'source': source,
                        'confidence': 1.0 if source == 'manual' else max(0.05, min(float(confidence), 0.99))})
    if not out:
        raise ValueError('A meal needs at least one item')
    return out


def save_meal(db, user_id, name, components, meal_time=None, meal_id=None):
    """Create a meal, or replace one's contents. Commits."""
    from nutrition import MEALS
    name = (name or '').strip()
    if not name:
        raise ValueError('A meal needs a name')
    if meal_time and meal_time not in MEALS:
        raise ValueError(f'meal_time must be one of {", ".join(MEALS)}')
    cleaned = _clean_components(db, user_id, components)
    if meal_id:
        m = owned_meal(db, user_id, meal_id)
        if not m:
            raise LookupError('Meal not found')
    else:
        m = Meal(user_id=user_id)
        db.add(m)
    m.name, m.components, m.meal_time = name[:120], cleaned, meal_time or None
    db.commit()
    return m


def meal_items(db, user_id, meal):
    """The meal's items with today's figures: ingredients scaled from the
    library as it is now, estimated items as saved"""
    items = []
    for c in meal.components or []:
        if c.get('food_id'):
            f = owned_food(db, user_id, c['food_id'])
            if f:
                items.append(food_item(f, c['qty'], c.get('portion')))
        else:
            items.append({**c['item'], 'source': c.get('source', 'manual'), 'confidence': c.get('confidence', 1.0)})
    return items


def meal_dict(db, user_id, m):
    items = meal_items(db, user_id, m)
    return {'id': m.id, 'name': m.name, 'meal_time': m.meal_time, 'components': m.components,
            'items': items, 'use_count': m.use_count,
            'calories': round(sum(i.get('calories') or 0 for i in items)),
            'protein': round(sum(i.get('protein') or 0 for i in items), 1)}


def log_meal(db, user_id, meal_id, calendar_date, meal_time=None):
    """Log a saved meal (one group of entries). Commits."""
    from nutrition import add_items
    m = owned_meal(db, user_id, meal_id)
    if not m:
        raise LookupError('Meal not found')
    items = meal_items(db, user_id, m)
    entries = add_items(db, user_id, items, calendar_date, meal_time or m.meal_time or 'snack', meal_id=m.id)
    m.use_count = (m.use_count or 0) + 1
    m.last_used = datetime.now()
    db.commit()
    return entries
