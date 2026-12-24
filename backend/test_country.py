"""The athlete's country reaches the food and coaching prompts; none is assumed"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import coaching_prompt
import database
import food_parse
from models import Base, User


@pytest.fixture
def client(monkeypatch, tmp_path):
    import app as app_module
    monkeypatch.setenv('DATA_DIR', str(tmp_path))
    engine = create_engine(f'sqlite:///{tmp_path}/app.db')
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    monkeypatch.setattr(database, 'SessionLocal', Session)
    monkeypatch.setattr(app_module, 'SessionLocal', Session)
    user = User(id='country1', email='country@example.com', name='C')
    monkeypatch.setattr(app_module, 'get_current_user', lambda: user)
    return app_module.app.test_client()


def _location():
    prompt = coaching_prompt.get_system_message(user_id='country1')
    return next(line for line in prompt.splitlines() if line.startswith('- Location:'))


def test_country_is_saved_and_used(client, monkeypatch, tmp_path):
    monkeypatch.setattr(coaching_prompt, 'CUSTOM_PROMPT_FILE', tmp_path / 'none.txt')
    prompts = []
    monkeypatch.setattr(food_parse, '_ask', lambda m, prompt, *a: prompts.append(prompt) or {})

    def ask_both():
        prompts.clear()
        for path in ('/api/nutrition/parse', '/api/nutrition/foods/estimate'):
            assert client.post(path, json={'text': 'toast'}).status_code == 200
        return prompts

    assert ask_both() == [food_parse.SYSTEM_PROMPT, food_parse.FOOD_PROMPT]
    assert _location() == '- Location: Unknown'

    assert client.put('/api/athlete-profile', json={'country': ' New Zealand '}).status_code == 200
    assert client.get('/api/athlete-profile').json['country'] == 'New Zealand'
    assert all('They live in New Zealand' in p for p in ask_both())
    assert _location() == '- Location: New Zealand'

    client.put('/api/athlete-profile', json={'country': ''})
    assert client.get('/api/athlete-profile').json['country'] is None


def test_no_prompt_assumes_ireland():
    for prompt in (food_parse.SYSTEM_PROMPT, food_parse.FOOD_PROMPT, coaching_prompt.SYSTEM_PROMPT):
        assert 'Ireland' not in prompt and 'Irish' not in prompt
