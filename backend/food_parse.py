"""
Free-text food entry: "2 slices wholemeal, ham, cheese, butter" → items with
estimated macros, for the athlete to check and edit before anything is saved.
Or a photo: of a nutrition label, whose figures are read off exactly, or of
the food itself, which is estimated like a description.

One model call, no tools: Gemini when QUICK_LLM_PROVIDER=gemini (free tier),
falling back to the main provider (Sonnet on the Claude API) if it fails. Every item
carries the model's own confidence; the Nutrition tab flags these as AI
estimates (or label readings) until the athlete edits them. Photos are sent
to the model and never stored.
"""
import base64
import binascii
import json
import logging

from nutrition import NUTRIENTS, MEALS

log = logging.getLogger(__name__)

FOOD_PROMPT = """You record one food as an ingredient for someone's nutrition log: its nutrients per 100 g (or per 100 ml for a drink or other liquid) and the portions they'd measure it in.

They send either a photo of a nutrition label, or a short description ("avocado", "Tesco large eggs", "semi-skimmed milk").

From a label photo: read the per-100 g (or per-100 ml) column exactly, and use the product name and brand on the pack. If only per-serving figures are printed, convert them using the serving weight. Salt on a label is salt, not sodium: sodium mg = salt g x 400. Take portions from the label ("1 slice (40 g)", "1 scoop = 30 g"). confidence 0.95; set "from_label": true. If a figure can't be read, leave it null rather than guess.
From a description: use typical values for that food, and give its usual portions with their weights (a medium avocado ~150 g of flesh, a large egg ~60 g without shell, a glass of milk 250 ml). confidence ~0.75 for a well-known food, lower for something vague.

basis is "ml" only for liquids measured by volume; then give density in g per ml if you know it (milk 1.03), else null.

Reply with JSON only, no prose:
{"name": "Wholegrain Premium", "brand": "Brennans", "basis": "g", "density": null,
 "per_100": {"calories": 230, "protein": 9.2, "carbs": 40, "fat": 1.5, "fiber": 4.6, "sugar": 2.0,
             "saturated_fat": 0.4, "sodium": 440},
 "portions": [{"name": "slice", "amount": 40}], "default_portion": "slice",
 "from_label": true, "confidence": 0.95}

Units: calories in kcal, sodium in mg, everything else in grams. Portion amounts are in the basis unit.
If the photo isn't a food or a nutrition label, reply {"name": null}."""

SYSTEM_PROMPT = """You estimate the nutrition of food someone has eaten, from their own short description.
Assume typical portions (e.g. "a slice of wholemeal" is a ~40 g slice of brown bread, "a yoghurt" a 125 g pot) unless they say otherwise.

Split the description into separate items, one per food. For each, estimate the amount eaten and its nutrients for that amount.
Count the fats people forget (butter on bread, oil in cooking) when the description implies them, as their own item.

Reply with JSON only, no prose:
{"meal_time": "breakfast|lunch|dinner|snack|supplement or null if not obvious",
 "items": [{"food_name": "Wholemeal bread", "serving_qty": 2, "serving_unit": "slice (40 g)",
            "calories": 190, "protein": 8, "carbs": 32, "fat": 2, "fiber": 5, "sugar": 3,
            "saturated_fat": 0.4, "sodium": 380, "confidence": 0.8}]}

Units: calories in kcal, sodium in mg, everything else in grams.
confidence (0-1) is how sure you are of the calories: ~0.9 for a packaged or exactly weighed food, ~0.7 for a typical portion, ~0.5 or lower when the amount is vague.

They may send a photo, with or without a note such as "2 slices":
- A nutrition label: read the figures off it exactly (per 100 g or per serving, whichever is printed), scale them to the amount in their note (else one serving as the label states it), and set "from_label": true. Use the product name on the pack. Salt on a label is salt, not sodium: sodium mg = salt g x 400. confidence 0.95 when the amount is given or is the label's own serving, 0.85 when you had to assume it. If a figure is unreadable, say so in the food_name rather than guess it.
- Food on a plate or in a bowl: estimate it as you would a description, using the note for anything the photo can't show.
- Anything else: reply {"meal_time": null, "items": []}."""

# Photos the model can take, and the most a resized phone photo should need
IMAGE_TYPES = ('image/jpeg', 'image/png', 'image/webp')
MAX_IMAGE_BYTES = 5 * 1024 * 1024


def _parse_json(content):
    if '```json' in content:
        content = content.split('```json')[1].split('```')[0]
    elif '```' in content:
        content = content.split('```')[1].split('```')[0]
    start, end = content.find('{'), content.rfind('}')
    try:
        if start == -1 or end == -1:
            raise ValueError('no JSON')
        return json.loads(content[start:end + 1])
    except ValueError as e:
        log.warning('Unreadable food estimate (%s): %s', e, content[:200])
        raise ValueError("Couldn't read the estimate. Please try again") from e


def _number(v):
    try:
        return max(0.0, round(float(v), 1))
    except (TypeError, ValueError):
        return None


def clean_estimate(data):
    """The model's reply as {meal_time, items}; items without a name or calories are dropped"""
    items = []
    for raw in data.get('items') or []:
        name = (raw.get('food_name') or raw.get('name') or '').strip()
        kcal = _number(raw.get('calories'))
        if not name or kcal is None:
            continue
        item = {'food_name': name[:200],
                'serving_qty': _number(raw.get('serving_qty')),
                'serving_unit': (raw.get('serving_unit') or '').strip()[:40] or None}
        for n in NUTRIENTS:
            item[n] = _number(raw.get(n))
        item['calories'] = round(kcal)
        try:
            item['confidence'] = max(0.05, min(float(raw.get('confidence') or 0.5), 0.99))
        except (TypeError, ValueError):
            item['confidence'] = 0.5
        item['from_label'] = bool(raw.get('from_label'))
        items.append(item)
    meal = data.get('meal_time')
    return {'meal_time': meal if meal in MEALS else None, 'items': items}


def decode_image(data_url):
    """(media_type, base64 data) from a data: URL, checked"""
    try:
        header, data = data_url.split(',', 1)
        media_type = header.split(':', 1)[1].split(';', 1)[0]
        size = len(base64.b64decode(data, validate=True))
    except (ValueError, IndexError, binascii.Error):
        raise ValueError("That photo couldn't be read")
    if media_type not in IMAGE_TYPES:
        raise ValueError('Send a JPEG, PNG or WebP photo')
    if size > MAX_IMAGE_BYTES:
        raise ValueError('That photo is too large')
    return media_type, data


def _photo_message(text, image):
    """A native Claude user turn with the photo and the athlete's note
    (the Gemini client converts it)"""
    media_type, data = decode_image(image)
    note = text[:1000] if text else 'No note: read the label, or estimate what is shown.'
    return {'role': 'user', 'content': [
        {'type': 'image', 'source': {'type': 'base64', 'media_type': media_type, 'data': data}},
        {'type': 'text', 'text': note},
    ]}


def _takes_photos(llm):
    from anthropic_client import AnthropicClient
    from gemini_client import GeminiClient
    return isinstance(llm, (AnthropicClient, GeminiClient))


def _ask(message, system_prompt, max_tokens, parse):
    """parse(reply text) from the quick client, else from the main one"""
    import llm_client
    has_photo = any(b.get('type') == 'image' for b in message['content'])
    quick = llm_client.get_quick_client()
    if quick:
        try:
            return parse(_reply(quick, message, system_prompt, max_tokens))
        except Exception as e:
            log.warning('Quick model failed (%s), falling back to the main one', e)
    llm = llm_client.get_llm_client()
    if has_photo and not _takes_photos(llm):
        raise ValueError('Photos need the Claude API or Gemini')
    return parse(_reply(llm, message, system_prompt, max_tokens))


def _reply(llm, message, system_prompt, max_tokens):
    response = llm.converse_with_tool_handler(
        messages=[message],
        tools=[], tool_handler=lambda name, params: {'error': 'no tools'},
        system_prompt=system_prompt, max_iterations=1, max_tokens=max_tokens,
        # Standard mode (Sonnet) where the provider offers modes
        model_id=getattr(llm, 'chat_modes', {}).get('standard'),
    )
    return ''.join(b['text'] for b in response['content'] if 'text' in b)


def clean_food(data):
    """The model's ingredient as save_food() fields (not saved)"""
    name = (data.get('name') or '').strip()
    per = data.get('per_100') or {}
    kcal = _number(per.get('calories'))
    if not name or kcal is None:
        raise ValueError("Couldn't make out a food or nutrition label in that")
    basis = data.get('basis') if data.get('basis') in ('g', 'ml') else 'g'
    portions = [{'name': (p.get('name') or '').strip()[:40], 'amount': _number(p.get('amount'))}
                for p in data.get('portions') or []]
    portions = [p for p in portions if p['name'] and p['amount']]
    try:
        confidence = max(0.05, min(float(data.get('confidence') or 0.6), 0.99))
    except (TypeError, ValueError):
        confidence = 0.6
    food = {'name': name[:120], 'brand': (data.get('brand') or '').strip()[:80] or None,
            'basis': basis, 'density': _number(data.get('density')) or None,
            'portions': portions, 'default_portion': data.get('default_portion'),
            'source': 'label' if data.get('from_label') else 'ai_estimate', 'confidence': confidence}
    for n in NUTRIENTS:
        food[n] = _number(per.get(n))
    food['calories'] = round(kcal, 1)
    return food


def _for_country(prompt, country):
    if not country:
        return prompt
    return f"{prompt}\n\nThey live in {country}: assume the products and portion sizes usual there unless told otherwise."


def estimate_food(text, image=None, country=None):
    """An ingredient from a label photo (a data: URL) or a description, per
    100 g/ml with portions, for the athlete to check before saving"""
    text = (text or '').strip()
    if not text and not image:
        raise ValueError('Name the food, or take a photo of its label')
    message = _photo_message(text, image) if image else {'role': 'user', 'content': [{'text': text[:300]}]}
    return _ask(message, _for_country(FOOD_PROMPT, country), 1200, lambda reply: clean_food(_parse_json(reply)))


def estimate(text, image=None, country=None):
    """Items and macros for a description, a photo (a data: URL) or both;
    nothing is saved"""
    text = (text or '').strip()
    if not text and not image:
        raise ValueError('Describe what you ate')
    message = _photo_message(text, image) if image else {'role': 'user', 'content': [{'text': text[:1000]}]}
    return _ask(message, _for_country(SYSTEM_PROMPT, country), 1500, _clean_meal)


def _clean_meal(reply):
    result = clean_estimate(_parse_json(reply))
    if not result['items']:
        raise ValueError("Couldn't make out any food or nutrition label in that")
    return result
