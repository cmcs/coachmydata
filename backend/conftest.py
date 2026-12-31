import os

import pytest

# Tests run without a .env (a fresh clone, CI): give crypto.py and app.py
# throwaway keys before any test module imports them, or they'd make and save real ones
# in data/ (server_keys.py). A real key from the environment wins.
if not os.getenv('ENCRYPTION_KEY'):
    from cryptography.fernet import Fernet
    os.environ['ENCRYPTION_KEY'] = Fernet.generate_key().decode()

if not os.getenv('FLASK_SECRET_KEY'):
    os.environ['FLASK_SECRET_KEY'] = 'only-for-tests'


@pytest.fixture(autouse=True)
def _no_quick_model(monkeypatch):
    """Tests source the real .env: never send food estimates to Gemini"""
    monkeypatch.delenv('QUICK_LLM_PROVIDER', raising=False)


@pytest.fixture(autouse=True)
def _no_usage_writes(monkeypatch, request):
    """Model calls in tests mustn't write ai_usage rows to a real app.db;
    test_ai_usage.py opts out to test the recording itself"""
    if request.node.get_closest_marker('records_usage'):
        return
    import ai_usage
    monkeypatch.setattr(ai_usage, 'record', lambda *a, **k: None)


@pytest.fixture(autouse=True)
def _no_exercise_guide_calls(monkeypatch, request):
    """A new optional session maps its exercise names with a model call in a
    background thread: never in tests (test_exercise_guide.py tests it directly)"""
    import exercise_guide
    monkeypatch.setattr(exercise_guide, 'map_new_names', lambda exercises: None)


@pytest.fixture(autouse=True)
def _no_saved_ai_keys(monkeypatch, request):
    """Tests mustn't read (or call a model with) keys saved in a real app.db;
    test_ai_keys.py opts out to test them on its own database"""
    if request.node.get_closest_marker('saved_ai_keys'):
        return
    import ai_keys
    monkeypatch.setattr(ai_keys, '_saved', lambda name: None)


def pytest_configure(config):
    config.addinivalue_line('markers', 'saved_ai_keys: read AI keys saved in the (test) DB')
    config.addinivalue_line('markers', 'records_usage: let ai_usage.record write (to a test DB)')
