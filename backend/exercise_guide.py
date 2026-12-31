"""
"How do I do this?" for each exercise on the optional session card.

The coach's choice of exercises is untouched. Each exercise name it
prescribes is mapped once, by Sonnet, to the closest picture in
exercise_library.json (free-exercise-db photos, else a wger picture; see
build_exercise_library.py), or to none, and given 3-4 short cues and one
thing to watch for. The result is stored in exercise_guides, shared by every
athlete, and showing the panel is a plain lookup: no model call.

Names are mapped right after a session is made (map_new_names, in the
background), and all at once by `python exercise_guide.py --backfill` for
names prescribed before this existed. Pictures are copied into
<DATA_DIR>/exercise_images the first time a guide is shown.
"""
import json
import logging
import re
import threading
from functools import lru_cache
from pathlib import Path

import requests
from sqlalchemy.exc import IntegrityError

import ai_usage
import database
from models import ExerciseGuide
from paths import data_dir

log = logging.getLogger(__name__)

LIBRARY = Path(__file__).parent / 'exercise_library.json'
SHORTLIST = 15  # library candidates offered to the model per name
STOPWORDS = {'with', 'the', 'a', 'and', 'from', 'on', 'of', 'to', 'in', 'each'}

SYSTEM_PROMPT = """You help a runner remember how to do one strength or mobility exercise their coach prescribed, at home.

Return JSON only:
{"cues": ["3 or 4 short imperative steps, each under 15 words, start position first"],
 "watch_for": "the one most common mistake, under 15 words",
 "match": "the key of the candidate picture showing the same movement, or null",
 "variant_note": "if the matched picture differs from the named exercise (equipment, one leg vs two, bar vs rings), say how in under 10 words, else null"}

The guide is stored per exercise name and shown every time the coach prescribes it, with different notes (dead hangs one day, negatives the next), so describe the standard form of the named exercise, not a particular session's variation. The coach's note for each session is shown separately.

Pick a match only if someone copying the picture would do the same movement pattern. A different load or equipment is fine (note it); a different movement is not: prefer null over a wrong picture. Prefer a free-exercise-db candidate (two photos) over a wger one when both fit equally."""


@lru_cache(maxsize=1)
def library():
    return {e['key']: e for e in json.loads(LIBRARY.read_text())}


def _words(name):
    s = name.lower().replace('-', ' ').replace("'", '')
    s = re.sub(r'[^a-z ]', ' ', s)
    for joined in ('pull up', 'push up', 'chin up', 'sit up'):
        s = s.replace(joined, joined.replace(' ', ''))
    words = set()
    for w in s.split():
        if w in STOPWORDS:
            continue
        words.add(w[:-1] if w.endswith('s') and len(w) > 3 else w)
    return words


def shortlist(name, k=SHORTLIST):
    """Library entries sharing the most words with the name, best first"""
    want = _words(name)
    if not want:
        return []
    scored = []
    for e in library().values():
        have = _words(e['name'])
        common = len(want & have)
        if common:
            score = common / len(want | have)
            scored.append((-score, 0 if e['key'].startswith('fdb:') else 1, e['name'], e['key']))
    return [library()[key] for *_, key in sorted(scored)[:k]]


def _message(name, candidates):
    lines = [f'Exercise: {name}']
    lines.append('Candidate pictures (key: name):')
    lines += [f"- {c['key']}: {c['name']}" + (' (two photos)' if c['key'].startswith('fdb:') else '')
              for c in candidates] or ['- none']
    return '\n'.join(lines)


def _parse(content):
    start, end = content.find('{'), content.rfind('}')
    if start == -1 or end == -1:
        raise ValueError(f'No JSON in exercise guide: {content[:200]}')
    return json.loads(content[start:end + 1])


def write_guide(name, llm=None):
    """Ask Sonnet for one exercise's cues and picture: the standard form of
    the named exercise, since one guide serves every session's variation.
    Returns the fields of an ExerciseGuide (not saved). Raises on a model or
    parsing error"""
    import llm_client
    from anthropic_client import CHAT_MODES
    llm = llm or llm_client.get_llm_client()
    candidates = shortlist(name)
    model = CHAT_MODES['standard'] if type(llm).__name__ == 'AnthropicClient' else None
    with ai_usage.tagged(ai_usage.EXERCISE_GUIDE, ref_id=name[:100]):
        response = llm.converse_with_tool_handler(
            messages=[{'role': 'user', 'content': [{'text': _message(name, candidates)}]}],
            tools=[], tool_handler=lambda n, p: {'error': 'no tools'},
            system_prompt=SYSTEM_PROMPT, max_iterations=1, max_tokens=500,
            **({'model_id': model} if model else {}))
    out = _parse(''.join(b['text'] for b in response['content'] if 'text' in b))
    keys = {c['key'] for c in candidates}
    match = out.get('match') if out.get('match') in keys else None
    cues = [str(c).strip() for c in (out.get('cues') or []) if str(c).strip()][:4]
    return {
        'name': name,
        'cues': cues or None,
        'watch_for': (out.get('watch_for') or None),
        'library_key': match,
        'variant_note': (out.get('variant_note') or None) if match else None,
    }


def map_names(names, llm=None):
    """Map every name that has no guide yet. Returns how many guides were
    written; a failed name is left for next time"""
    db = database.SessionLocal()
    written = 0
    try:
        have = {g.name for g in db.query(ExerciseGuide.name)}
        for name in dict.fromkeys(names):
            if not name or name in have:
                continue
            try:
                fields = write_guide(name, llm=llm)
            except Exception as e:
                log.warning('Exercise guide for %r failed (%s); will retry next time', name, e)
                continue
            db.add(ExerciseGuide(**fields))
            try:
                db.commit()
                written += 1
            except IntegrityError:  # another thread mapped it first
                db.rollback()
        return written
    finally:
        db.close()


def map_new_names(exercises):
    """After a session is made: map its exercise names that have no guide yet,
    in the background so the card isn't held up"""
    names = [ex.get('name') for ex in exercises or [] if ex.get('name')]
    if not names:
        return None
    thread = threading.Thread(target=map_names, args=(names,), daemon=True)
    thread.start()
    return thread


# ── Showing a guide ─────────────────────────────────────────────────────

def images_dir():
    return data_dir() / 'exercise_images'


def _copy_images(entry):
    """Copy a library entry's pictures into the data folder; their file names"""
    folder = images_dir() / entry['key'].replace(':', '_')
    folder.mkdir(parents=True, exist_ok=True)
    names = []
    for i, img in enumerate(entry['images']):
        ext = '.png' if img['url'].lower().endswith('.png') else '.jpg'
        path = folder / f'{i}{ext}'
        if not path.exists():
            resp = requests.get(img['url'], timeout=20,
                                headers={'User-Agent': 'coachmydata exercise pictures'})
            resp.raise_for_status()
            path.write_bytes(resp.content)
        names.append(f"{folder.name}/{path.name}")
    return names


def view(db, name):
    """The panel's content for an exercise name, or None if it isn't mapped
    yet. Copies the picture into the data folder the first time"""
    guide = db.query(ExerciseGuide).filter_by(name=name).first()
    if not guide:
        return None
    entry = library().get(guide.library_key) if guide.library_key else None
    if entry and not guide.images:
        try:
            guide.images = _copy_images(entry)
            db.commit()
        except Exception as e:
            log.warning('Copying pictures for %r failed (%s)', name, e)
    credit = entry.get('credit') if entry else None
    return {
        'name': guide.name,
        'cues': guide.cues or [],
        'watch_for': guide.watch_for,
        'images': [f'/api/exercise-images/{f}' for f in (guide.images or [])] if entry else [],
        'picture_name': entry['name'] if entry else None,
        'variant_note': guide.variant_note,
        'source': ('free-exercise-db' if guide.library_key.startswith('fdb:') else 'wger') if entry else None,
        'credit': credit,
    }


ASK_PROMPT = """You answer a runner's quick question about one exercise from today's optional session, at home.
Answer in 2-4 plain sentences: say yes or no first when the question allows it, then how. Use only the equipment they list.
If the change would make it a different exercise or a lot harder, or they mention pain, say so and suggest asking their coach.
No headings, lists or markdown."""


class AskUnavailable(Exception):
    """No free model to answer with (no Gemini key)"""


def ask(db, user_id, name, question, note=None, llm=None):
    """A quick answer about one exercise from Gemini's free tier, with the
    guide's cues, the coach's note for today and the athlete's equipment.
    Not saved. Never falls back to a paid model: raises AskUnavailable"""
    import llm_client
    from models import AthleteProfile
    llm = llm or llm_client.get_free_chat_client()
    if not llm:
        raise AskUnavailable('Quick answers need a Gemini API key: an admin can add one in Settings → AI keys')
    guide = db.query(ExerciseGuide).filter_by(name=name).first()
    profile = db.query(AthleteProfile).filter_by(user_id=user_id).first()
    kit = [e.get('label') or e.get('item') for e in (profile.equipment_json if profile else None) or []
           if isinstance(e, dict)]
    lines = [f'Exercise: {name}']
    if note:
        lines.append(f"Coach's note for today: {note}")
    if guide and guide.cues:
        lines.append('How it is described: ' + ' '.join(guide.cues))
    lines.append('Their equipment: ' + (', '.join(k for k in kit if k) or 'not listed'))
    lines.append(f'Question: {question}')
    with ai_usage.tagged(ai_usage.EXERCISE_GUIDE, user_id, ref_id=name[:100], detail='question'):
        response = llm.converse_with_tool_handler(
            messages=[{'role': 'user', 'content': [{'text': '\n'.join(lines)}]}],
            tools=[], tool_handler=lambda n, p: {'error': 'no tools'},
            system_prompt=ASK_PROMPT, max_iterations=1, max_tokens=300)
    return ''.join(b['text'] for b in response['content'] if 'text' in b).strip()


def _backfill():
    """Map every exercise name ever prescribed (all athletes)"""
    from models import OptionalSession
    db = database.SessionLocal()
    try:
        names = list(dict.fromkeys(ex['name'] for (exercises,) in db.query(OptionalSession.exercises)
                                   for ex in exercises or [] if ex.get('name')))
    finally:
        db.close()
    print(f'{len(names)} exercise names prescribed; mapping those without a guide...')
    print(f'Wrote {map_names(names)} guides')


if __name__ == '__main__':
    import sys
    if '--backfill' in sys.argv:
        _backfill()
    else:
        print(__doc__)
