"""The version in Settings → About"""
import subprocess

import pytest

import version


@pytest.mark.parametrize('built_as, shown', [
    ('v0.9.0', '0.9.0'), ('v0.9.0-rc.1', '0.9.0-rc.1'), ('v0.9.0-3-gabc1234', '0.9.0-3-gabc1234'),
    ('0.9.0', '0.9.0'), ('pr-27', 'pr-27'),
])
def test_the_images_version_without_the_v(monkeypatch, built_as, shown):
    monkeypatch.setenv('APP_VERSION', built_as)
    assert version.app_version() == shown


def test_a_checkout_asks_git(monkeypatch):
    monkeypatch.setenv('APP_VERSION', '')
    monkeypatch.setattr(version.subprocess, 'run', lambda *a, **kw: subprocess.CompletedProcess(a, 0, 'v0.9.0-3-gabc1234\n'))
    assert version.app_version() == '0.9.0-3-gabc1234'


@pytest.mark.parametrize('error', [FileNotFoundError('git'), subprocess.CalledProcessError(128, 'git')])
def test_unknown_without_either(monkeypatch, error):
    def run(*a, **kw):
        raise error
    monkeypatch.delenv('APP_VERSION', raising=False)
    monkeypatch.setattr(version.subprocess, 'run', run)
    assert version.app_version() is None


@pytest.mark.parametrize('signed_in', [True, False])
def test_only_someone_signed_in_is_told(monkeypatch, signed_in):
    from types import SimpleNamespace
    import app as app_module
    user = SimpleNamespace(id='u1', email='a@example.com', name='A', is_admin=False)
    monkeypatch.setattr(app_module, 'ensure_db', lambda: None)
    monkeypatch.setattr(app_module, 'get_current_user', lambda: user if signed_in else None)
    monkeypatch.setattr(app_module, 'sign_in_mode', lambda: 'google')
    monkeypatch.setattr(app_module, 'VERSION', '0.9.0')
    body = app_module.app.test_client().get('/api/auth/me').get_json()
    assert (body['user']['version'] == '0.9.0') if signed_in else ('0.9.0' not in str(body))
