"""
Build exercise_library.json: the exercises that have pictures, from two free
libraries, for the optional session card's "how do I do this?" panel
(exercise_guide.py).

- free-exercise-db (github.com/yuhonas/free-exercise-db), public domain: two
  photos per exercise, start and end position. Preferred.
- wger (wger.de), per-image Creative Commons licences (CC BY-SA, CC BY or
  CC0): one picture per exercise, credited to its author under it.

Only names, image URLs and credits are kept; images are copied into the data
folder when first shown. Re-run to pick up library changes, then commit:

    python build_exercise_library.py
"""
import json
from pathlib import Path

import requests

FDB_JSON = 'https://raw.githubusercontent.com/yuhonas/free-exercise-db/main/dist/exercises.json'
FDB_IMAGES = 'https://raw.githubusercontent.com/yuhonas/free-exercise-db/main/exercises/'
WGER = 'https://wger.de/api/v2'
OUT = Path(__file__).parent / 'exercise_library.json'
HEADERS = {'User-Agent': 'coachmydata exercise library builder'}


def _get(url):
    resp = requests.get(url, headers=HEADERS, timeout=60)
    resp.raise_for_status()
    return resp.json()


def free_exercise_db():
    out = []
    for e in _get(FDB_JSON):
        if not e.get('images'):
            continue
        out.append({
            'key': f"fdb:{e['id']}",
            'name': e['name'],
            'images': [{'url': FDB_IMAGES + path} for path in e['images'][:2]],
            'credit': None,  # public domain
        })
    return out


def wger():
    licences = {l['id']: l for l in _get(f'{WGER}/license/?limit=100')['results']}
    images = _get(f'{WGER}/exerciseimage/?limit=2000')['results']
    info = _get(f'{WGER}/exerciseinfo/?limit=2000&language=2')['results']
    names = {}
    for e in info:
        for t in e.get('translations') or []:
            if t.get('language') == 2 and t.get('name'):
                names[e['id']] = t['name'].strip()
    by_exercise = {}
    for img in images:
        if img.get('exercise') in names:
            by_exercise.setdefault(img['exercise'], []).append(img)
    out = []
    for ex_id, imgs in by_exercise.items():
        # The main image only; one picture per exercise
        img = next((i for i in imgs if i.get('is_main')), imgs[0])
        lic = licences.get(img.get('license')) or {}
        url = (img.get('thumbnails') or {}).get('medium') or img['image']
        out.append({
            'key': f'wger:{ex_id}',
            'name': names[ex_id],
            'images': [{'url': url}],
            'credit': {
                'author': (img.get('license_author') or '').strip() or None,
                'licence': (lic.get('short_name') or '').strip() or None,
                'licence_url': lic.get('url'),
                'source_url': f'https://wger.de/en/exercise/{ex_id}/view/',
                'ai_generated': bool(img.get('is_ai_generated')),
            },
        })
    return out


def main():
    fdb, wg = free_exercise_db(), wger()
    library = sorted(fdb + wg, key=lambda e: (e['name'].lower(), e['key']))
    OUT.write_text(json.dumps(library, separators=(',', ':'), ensure_ascii=False))
    print(f'{len(fdb)} free-exercise-db + {len(wg)} wger exercises -> {OUT.name} '
          f'({OUT.stat().st_size // 1024} KB)')


if __name__ == '__main__':
    main()
