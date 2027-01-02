"""Each athlete's token for Claude Code (Settings → Claude Code): one at a time,
good until it's removed or replaced. Only its SHA-256 is kept, so app.db can't
give it away"""
import hashlib
import secrets
from datetime import datetime, timezone

from models import MCPToken, User

PREFIX = 'cmd_'  # says where a stray token came from


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def create(db, user_id, password=None):
    """A new token, cancelling the athlete's old one. This is the only time it's seen"""
    token = PREFIX + secrets.token_urlsafe(32)
    db.merge(MCPToken(user_id=user_id, token_hash=_hash(token), password=password,
                      created_at=_now(), last_used_at=None))
    db.commit()
    return token


def remove(db, user_id):
    db.query(MCPToken).filter(MCPToken.user_id == user_id).delete()
    db.commit()


def status(db, user_id, password=None):
    row = db.get(MCPToken, user_id)
    if not row or row.password != password:
        return {'has_token': False}
    return {'has_token': True, 'created_at': row.created_at.isoformat() + 'Z',
            'last_used_at': row.last_used_at.isoformat() + 'Z' if row.last_used_at else None}


def user_for(db, token, password=None):
    """The athlete this token belongs to, or None. `password` is the site
    password's fingerprint now: a token from before a reset no longer works"""
    row = db.query(MCPToken).filter(MCPToken.token_hash == _hash(token)).first()
    if not row or row.password != password:
        return None
    row.last_used_at = _now()
    db.commit()
    return db.get(User, row.user_id)
