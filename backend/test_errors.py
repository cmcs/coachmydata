"""Unexpected errors: the browser gets a plain message, the log the details"""
from types import SimpleNamespace

import pytest
from werkzeug.exceptions import Unauthorized

import app as app_module
from ai_setup import AISetupError
from errors import SERVER_ERROR, UserError, server_error

SECRET = 'no such table: x (/app/data/garmin/a@example.com/garmin.db)'


def _answer(error):
    with app_module.app.app_context():
        response, status = server_error(error)
        return response.json['error'], status


def test_the_details_go_to_the_log_only(capsys):
    assert _answer(RuntimeError(SECRET)) == (SERVER_ERROR, 500)
    assert SECRET in capsys.readouterr().err


@pytest.mark.parametrize('error', [UserError('Garmin login failed'), AISetupError('Garmin login failed')])
def test_messages_written_for_the_athlete_are_shown(error):
    assert _answer(error) == ('Garmin login failed', 500)


def test_not_signed_in_stays_a_401():
    assert _answer(Unauthorized('Not authenticated')) == ('Not authenticated', 401)


ROUTES = [('GET', '/api/activities/1/detail'), ('POST', '/api/goals/g/generate-plan'),
          ('PUT', '/api/settings'), ('POST', '/api/chat'), ('POST', '/api/sync/trigger'),
          ('GET', '/api/optional-session/today')]


@pytest.mark.parametrize('method, path', ROUTES)
def test_a_route_that_breaks_says_nothing_about_why(monkeypatch, method, path):
    def broken():
        raise RuntimeError(SECRET)
    monkeypatch.setattr(app_module, 'require_auth', broken)
    r = app_module.app.test_client().open(path, method=method, json={'message': 'hi'})
    assert 'no such table' not in r.text and 'garmin.db' not in r.text


@pytest.mark.parametrize('method, path', ROUTES[:-1])
def test_signed_out_is_a_401_not_a_server_error(monkeypatch, method, path):
    monkeypatch.setattr(app_module, 'get_current_user', lambda: None)
    r = app_module.app.test_client().open(path, method=method, json={'message': 'hi'})
    assert (r.status_code, r.json) == (401, {'error': 'Not authenticated'})


def test_a_bad_reply_from_the_model_is_not_passed_on(monkeypatch):
    import goal_feasibility
    monkeypatch.setattr(app_module, 'require_auth', lambda: SimpleNamespace(id='u1'))
    settings = SimpleNamespace(query=lambda *a: SimpleNamespace(
        filter=lambda *a: SimpleNamespace(first=lambda: object())), close=lambda: None)
    monkeypatch.setattr(app_module, 'SessionLocal', lambda: settings)

    def bad_reply(*a):
        raise ValueError(f'Failed to parse\nResponse: {SECRET}')
    monkeypatch.setattr(goal_feasibility, 'assess_goal_feasibility', bad_reply)
    ask = lambda day: app_module.app.test_client().post('/api/goals/assess-feasibility', json={
        'race_distance': '10k', 'race_date': day, 'target_time_seconds': 2400})
    assert (ask('2027-06-06').status_code, ask('2027-06-06').json) == (500, {'error': SERVER_ERROR})
    assert (ask('soon').status_code, ask('soon').json) == (400, {'error': 'race_date is not a date'})


def test_a_workout_garmin_refuses_says_so_without_garmins_reply(monkeypatch, caplog):
    from garmin_connect_api import GarminConnectAPI
    api = object.__new__(GarminConnectAPI)
    monkeypatch.setattr(api, '_api_write', lambda *a, **k: {'ok': False, 'status': 400, 'data': SECRET}, raising=False)
    with pytest.raises(UserError) as e:
        api.upload_workout({})
    assert str(e.value) == 'Garmin refused the workout (HTTP 400)' and SECRET in caplog.text


@pytest.mark.parametrize('reply', [SECRET, '{' + SECRET + '}'])
def test_an_unreadable_food_estimate_is_not_passed_on(reply):
    from food_parse import _parse_json
    with pytest.raises(ValueError, match="^Couldn't read the estimate. Please try again$"):
        _parse_json(reply)
