"""Settings → Users: listing, deleting, the admin flag, invites and the
sign-in gate (admin_users.py and the /api/admin routes)"""
from datetime import date, datetime

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import database
import paths
from models import (AIUsage, Base, Conversation, Goal, Invite, Message, StarredActivity,
                    SyncJob, TrainingPlan, TrainingWorkout, User, UserSettings)


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setenv('DATA_DIR', str(tmp_path))
    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    monkeypatch.setattr(database, 'SessionLocal', Session)
    s = Session()
    s.add_all([User(id='admin', email='admin@example.com', name='Admin', is_admin=True),
               User(id='u2', email='two@example.com', name='Two'),
               User(id='u3', email='three@example.com', name='Three')])
    s.commit()
    yield s
    s.close()


@pytest.fixture
def client(db, monkeypatch):
    import app as app_module
    monkeypatch.setattr(app_module, 'SessionLocal', database.SessionLocal)
    signed_in = {}
    monkeypatch.setattr(app_module, 'get_current_user',
                        lambda: signed_in.get('user') and db.get(User, signed_in['user']))
    app_module.app.config['TESTING'] = True
    with app_module.app.test_client() as c:
        c.sign_in = lambda uid: signed_in.update(user=uid)
        c.module = app_module
        yield c


def _write(path, size):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b'x' * size)


def _seed_user_data(db, uid, email):
    folder = paths.garmin_dir_for(email)
    _write(folder / 'garmin.db', 100)
    _write(folder / 'garmin 2.db-shm', 5)
    _write(folder / 'fit' / 'a.fit', 30)
    _write(folder / 'browser_profile' / 'Default' / 'Cookies', 200)
    _write(folder / 'debug.log', 7)
    db.add(UserSettings(user_id=uid, garmin_email=email, garmin_data_dir=str(folder)))
    db.add(Goal(id=f'g-{uid}', user_id=uid, name='5K', race_distance='5K', race_date=date(2027, 3, 1)))
    db.add(TrainingPlan(id=f'p-{uid}', user_id=uid, name='Plan'))
    db.add(TrainingWorkout(id=f'w-{uid}', plan_id=f'p-{uid}', week_number=1, day_of_week=1,
                           workout_type='easy', description='Easy run'))
    db.add(Conversation(id=f'c-{uid}', user_id=uid))
    db.add(Message(conversation_id=f'c-{uid}', user_id=uid, role='user', content='hi'))
    db.add(StarredActivity(user_id=uid, activity_id=1))
    db.add(AIUsage(user_id=uid, feature='chat', outcome='ok', cost_usd=0.5))
    db.commit()


# ── Storage ──────────────────────────────────────────────────────────────

def test_storage_is_split_into_buckets(db):
    import admin_users
    _seed_user_data(db, 'u2', 'two@example.com')
    assert admin_users.storage_for('two@example.com') == {
        'garmin_db': 105, 'fit': 30, 'browser_profile': 200, 'other': 7, 'total': 342}
    assert admin_users.storage_for('nobody@example.com')['total'] == 0


def test_list_shows_everyone_with_last_sync_and_storage(db, client):
    _seed_user_data(db, 'u2', 'two@example.com')
    db.add(SyncJob(user_id='u2', status='success', completed_at=datetime(2026, 12, 14, 7, 0)))
    db.add(SyncJob(user_id='u2', status='failed', completed_at=datetime(2026, 12, 15, 7, 0)))
    db.commit()
    client.sign_in('admin')
    users = {u['id']: u for u in client.get('/api/admin/users').get_json()['users']}
    assert set(users) == {'admin', 'u2', 'u3'}
    assert users['u2']['last_sync'] == '2026-12-14T07:00:00'
    assert users['u2']['storage']['total'] == 342
    assert users['admin']['is_admin'] is True and users['u3']['last_sync'] is None


# ── Access ───────────────────────────────────────────────────────────────

def test_admin_routes_are_for_admins_only(db, client):
    client.sign_in('u2')
    assert client.get('/api/admin/users').status_code == 403
    assert client.delete('/api/admin/users/u3').status_code == 403
    assert client.put('/api/admin/users/u2/admin', json={'is_admin': True}).status_code == 403
    assert client.post('/api/admin/invites', json={'email': 'x@example.com'}).status_code == 403
    client.sign_in(None)
    assert client.get('/api/admin/users').status_code == 401
    assert db.get(User, 'u3') is not None and not db.get(User, 'u2').is_admin


# ── Delete ───────────────────────────────────────────────────────────────

def test_delete_removes_every_row_and_the_folder_and_keeps_ai_cost(db, client):
    _seed_user_data(db, 'u2', 'two@example.com')
    _seed_user_data(db, 'u3', 'three@example.com')
    client.sign_in('admin')
    r = client.delete('/api/admin/users/u2')
    assert r.status_code == 200
    db.expire_all()

    for table in Base.metadata.sorted_tables:
        if 'user_id' in table.c and table.name != 'ai_usage':
            n = db.execute(text(f'SELECT COUNT(*) FROM {table.name} WHERE user_id = :u'), {'u': 'u2'}).scalar()
            assert n == 0, table.name
    assert db.get(User, 'u2') is None
    assert db.get(TrainingWorkout, 'w-u2') is None
    assert not paths.garmin_dir_for('two@example.com').exists()
    # Cost is kept, without the user
    assert db.query(AIUsage).filter(AIUsage.user_id.is_(None)).one().cost_usd == 0.5

    # The other user is untouched
    assert db.get(TrainingWorkout, 'w-u3') is not None
    assert db.query(Message).filter(Message.user_id == 'u3').count() == 1
    assert paths.garmin_dir_for('three@example.com').exists()


def test_cant_delete_yourself_or_during_a_sync(db, client):
    client.sign_in('admin')
    assert client.delete('/api/admin/users/admin').status_code == 400
    db.add(SyncJob(user_id='u2', status='running', started_at=datetime.utcnow()))
    db.commit()
    r = client.delete('/api/admin/users/u2')
    assert r.status_code == 409 and 'sync' in r.get_json()['error']
    assert client.delete('/api/admin/users/nobody').status_code == 404
    db.expire_all()
    assert db.get(User, 'u2') is not None and db.get(User, 'admin') is not None


# ── Admin flag ───────────────────────────────────────────────────────────

def test_grant_and_remove_admin_but_not_your_own(db, client):
    client.sign_in('admin')
    assert client.put('/api/admin/users/u2/admin', json={'is_admin': True}).get_json()['is_admin'] is True
    assert client.put('/api/admin/users/u2/admin', json={'is_admin': False}).get_json()['is_admin'] is False
    assert client.put('/api/admin/users/admin/admin', json={'is_admin': False}).status_code == 400
    db.expire_all()
    assert db.get(User, 'admin').is_admin and not db.get(User, 'u2').is_admin


# ── Invites ──────────────────────────────────────────────────────────────

def test_invites_add_list_and_revoke(db, client):
    client.sign_in('admin')
    assert client.post('/api/admin/invites', json={'email': ' New@Example.com '}).get_json() == {'email': 'new@example.com'}
    assert client.post('/api/admin/invites', json={'email': 'new@example.com'}).status_code == 409
    assert client.post('/api/admin/invites', json={'email': 'two@example.com'}).status_code == 409
    assert client.post('/api/admin/invites', json={'email': 'not an email'}).status_code == 400
    assert [i['email'] for i in client.get('/api/admin/invites').get_json()['invites']] == ['new@example.com']
    assert client.delete('/api/admin/invites/NEW@example.com').status_code == 200
    assert client.get('/api/admin/invites').get_json()['invites'] == []
    assert client.delete('/api/admin/invites/new@example.com').status_code == 404


# ── Sign-in gate ─────────────────────────────────────────────────────────

def _google_returns(client, monkeypatch, email):
    monkeypatch.setattr(client.module, 'ensure_db', lambda: None)
    monkeypatch.setattr(client.module.oauth.google, 'authorize_access_token',
                        lambda: {'userinfo': {'email': email, 'name': 'Someone'}})
    return client.get('/api/auth/callback/google')


def test_existing_user_signs_in_without_an_invite(db, client, monkeypatch):
    r = _google_returns(client, monkeypatch, 'Two@example.com')
    assert r.status_code == 302 and r.headers['Location'] == '/'
    with client.session_transaction() as s:
        assert s['user_id'] == 'u2'


def test_invited_email_gets_an_account_and_the_invite_is_used_up(db, client, monkeypatch):
    db.add(Invite(email='new@example.com', invited_by='admin'))
    db.commit()
    r = _google_returns(client, monkeypatch, 'new@example.com')
    assert r.headers['Location'] == '/'
    db.expire_all()
    user = db.query(User).filter(User.email == 'new@example.com').one()
    assert db.get(Invite, 'new@example.com') is None
    with client.session_transaction() as s:
        assert s['user_id'] == user.id


def test_unknown_email_is_turned_away(db, client, monkeypatch):
    r = _google_returns(client, monkeypatch, 'stranger@example.com')
    assert r.headers['Location'] == '/?login_error=not_invited'
    assert db.query(User).filter(User.email == 'stranger@example.com').first() is None
    with client.session_transaction() as s:
        assert 'user_id' not in s


def test_first_sign_in_on_a_fresh_install_gets_in_as_admin(db, client, monkeypatch):
    db.query(User).delete()
    db.commit()
    _google_returns(client, monkeypatch, 'owner@example.com')
    db.expire_all()
    assert db.query(User).filter(User.email == 'owner@example.com').one().is_admin
    # The next one needs an invite
    r = _google_returns(client, monkeypatch, 'second@example.com')
    assert r.headers['Location'] == '/?login_error=not_invited'


# ── Coaching prompt: one for everyone, so only admins change it ──────────

def test_coaching_prompt_needs_a_login_and_only_admins_change_it(db, client, monkeypatch, tmp_path):
    from pathlib import Path
    real_path = Path
    # The routes write <repo>/data/custom_prompt.txt next to backend/app.py: point that at tmp_path
    monkeypatch.setattr(client.module, 'Path', lambda *a: real_path(tmp_path / 'backend' / 'app.py') if a and str(a[0]).endswith('app.py') else real_path(*a))
    assert client.get('/api/coaching-prompt').status_code == 401
    assert client.post('/api/coaching-prompt', json={'prompt': 'x'}).status_code == 401
    assert client.delete('/api/coaching-prompt').status_code == 401
    client.sign_in('u2')
    assert client.get('/api/coaching-prompt').status_code == 200
    assert client.post('/api/coaching-prompt', json={'prompt': 'x'}).status_code == 403
    assert client.delete('/api/coaching-prompt').status_code == 403
    client.sign_in('admin')
    assert client.post('/api/coaching-prompt', json={'prompt': 'custom'}).status_code == 200
    assert (tmp_path / 'data' / 'custom_prompt.txt').read_text() == 'custom'
    assert client.delete('/api/coaching-prompt').status_code == 200
    assert not (tmp_path / 'data' / 'custom_prompt.txt').exists()
