"""Requests over MAX_CONTENT_LENGTH (10 MB) are refused when a route reads them"""
from types import SimpleNamespace


def test_a_body_over_10_mb_is_refused(monkeypatch):
    import app as app_module
    monkeypatch.setattr(app_module, 'get_current_user', lambda: SimpleNamespace(id='u1', email='a@example.com'))
    app_module.app.config['TESTING'] = True
    with app_module.app.test_client() as c:
        big = b'"' + b'x' * (10 * 1024 * 1024) + b'"'
        assert c.post('/api/nutrition/parse', data=big, content_type='application/json').status_code == 413
