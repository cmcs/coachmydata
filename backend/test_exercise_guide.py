"""Exercise guides: mapped once per name by a model, then shown by lookup"""
import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import database
import exercise_guide as eg
from database import Base
from models import ExerciseGuide


@pytest.fixture
def db(monkeypatch, tmp_path):
    engine = create_engine('sqlite:///:memory:', connect_args={'check_same_thread': False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    monkeypatch.setattr(database, 'SessionLocal', Session)
    monkeypatch.setenv('DATA_DIR', str(tmp_path))
    s = Session()
    yield s
    s.close()


class FakeLLM:
    """Answers with the given JSON; records what it was asked"""
    def __init__(self, answer=None, fail=False):
        self.answer, self.fail, self.asked = answer, fail, []

    def converse_with_tool_handler(self, messages, **kw):
        self.asked.append(messages[0]['content'][0]['text'])
        if self.fail:
            raise RuntimeError('model down')
        return {'content': [{'text': json.dumps(self.answer)}]}


def _key(name, source='fdb'):
    return next(k for k, e in eg.library().items() if e['name'] == name and k.startswith(source))


class TestShortlist:
    def test_exact_name_comes_first(self):
        assert eg.shortlist('Inverted Row')[0]['name'] == 'Inverted Row'

    def test_garmin_spelling_still_finds_the_library_one(self):
        assert 'Pullups' in [c['name'] for c in eg.shortlist('Pull up')]
        assert 'Bird Dog' in [c['name'] for c in eg.shortlist('Bird dog')]

    def test_nothing_shared_nothing_offered(self):
        assert eg.shortlist('Zzzz') == []


class TestWriteGuide:
    def test_cues_and_match_from_the_shortlist(self):
        key = _key('Inverted Row')
        llm = FakeLLM({'cues': ['Hang under the rings', 'Pull chest up', 'Lower slowly'],
                       'watch_for': 'Hips sagging', 'match': key, 'variant_note': 'Shown on a bar'})
        g = eg.write_guide('Inverted Row', llm=llm)
        assert g['library_key'] == key and g['variant_note'] == 'Shown on a bar'
        assert g['cues'] == ['Hang under the rings', 'Pull chest up', 'Lower slowly']
        assert 'Exercise: Inverted Row' in llm.asked[0] and key in llm.asked[0]

    def test_a_key_not_offered_is_no_picture(self):
        llm = FakeLLM({'cues': ['x'], 'watch_for': None, 'match': 'fdb:Made_Up', 'variant_note': 'n'})
        g = eg.write_guide('Inverted Row', llm=llm)
        assert g['library_key'] is None and g['variant_note'] is None

    def test_at_most_four_cues(self):
        g = eg.write_guide('Plank', llm=FakeLLM({'cues': list('abcdef'), 'match': None}))
        assert g['cues'] == ['a', 'b', 'c', 'd']


class TestMapNames:
    def test_maps_new_names_once(self, db):
        llm = FakeLLM({'cues': ['a'], 'watch_for': 'b', 'match': None})
        assert eg.map_names(['Banded Clam Shells', 'Plank', 'Plank'], llm=llm) == 2
        assert eg.map_names(['Plank', 'Dead Bug'], llm=llm) == 1
        assert len(llm.asked) == 3
        assert db.query(ExerciseGuide).count() == 3

    def test_a_failure_is_retried_next_time(self, db):
        assert eg.map_names(['Plank'], llm=FakeLLM(fail=True)) == 0
        assert db.query(ExerciseGuide).count() == 0
        assert eg.map_names(['Plank'], llm=FakeLLM({'cues': ['a'], 'match': None})) == 1


class TestView:
    @pytest.fixture
    def downloads(self, monkeypatch):
        got = []

        class Resp:
            content = b'picture'

            def raise_for_status(self):
                pass

        def get(url, **kw):
            got.append(url)
            return Resp()
        monkeypatch.setattr(eg.requests, 'get', get)
        return got

    def test_unmapped_is_none(self, db):
        assert eg.view(db, 'Plank') is None

    def test_photos_copied_once_then_served_locally(self, db, downloads):
        key = _key('Inverted Row')
        db.add(ExerciseGuide(name='Inverted Row', cues=['a'], watch_for='b', library_key=key,
                             variant_note='Shown on a bar'))
        db.commit()
        v = eg.view(db, 'Inverted Row')
        assert len(v['images']) == 2 and v['images'][0].startswith('/api/exercise-images/fdb_')
        assert v['source'] == 'free-exercise-db' and v['credit'] is None
        assert v['variant_note'] == 'Shown on a bar'
        assert (eg.images_dir() / v['images'][0].split('/api/exercise-images/')[1]).read_bytes() == b'picture'
        eg.view(db, 'Inverted Row')
        assert len(downloads) == 2  # not fetched again

    def test_wger_picture_carries_its_credit(self, db, downloads):
        key = _key('Bird Dog', 'wger')
        db.add(ExerciseGuide(name='Opposite Arm and Leg Balance', cues=['a'], library_key=key))
        db.commit()
        v = eg.view(db, 'Opposite Arm and Leg Balance')
        assert v['source'] == 'wger' and len(v['images']) == 1
        assert v['credit']['licence'] and v['credit']['source_url'].startswith('https://wger.de/')

    def test_no_picture_still_has_cues(self, db, downloads):
        db.add(ExerciseGuide(name='Banded Clam Shells', cues=['Lie on your side'], library_key=None))
        db.commit()
        v = eg.view(db, 'Banded Clam Shells')
        assert v['images'] == [] and v['cues'] == ['Lie on your side'] and downloads == []


class TestAsk:
    def test_answer_uses_the_guide_note_and_equipment(self, db):
        from models import AthleteProfile, User
        db.add(User(id='u1', email='a@example.com', name='A'))
        db.add(AthleteProfile(user_id='u1', equipment_json=[{'item': 'rings', 'label': 'Gymnastic rings'},
                                                           {'item': 'pullup_bar', 'label': 'P-3 bar'}]))
        db.add(ExerciseGuide(name='Inverted Row', cues=['Hang under the bar']))
        db.commit()
        llm = FakeLLM()
        llm.converse_with_tool_handler = lambda messages, **kw: (
            llm.asked.append(messages[0]['content'][0]['text']) or {'content': [{'text': ' Yes, hang them low. '}]})
        answer = eg.ask(db, 'u1', 'Inverted Row', 'Can I hang rings from the overhead bar?',
                        note='On rings, feet on floor', llm=llm)
        assert answer == 'Yes, hang them low.'
        asked = llm.asked[0]
        for part in ("Coach's note for today: On rings", 'Hang under the bar', 'Gymnastic rings, P-3 bar',
                     'Question: Can I hang rings'):
            assert part in asked

    def test_no_free_model_no_paid_fallback(self, db, monkeypatch):
        import llm_client
        monkeypatch.setattr(llm_client, 'get_free_chat_client', lambda: None)
        with pytest.raises(eg.AskUnavailable):
            eg.ask(db, 'u1', 'Plank', 'How long?')
