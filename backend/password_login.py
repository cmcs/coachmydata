"""The basic sign-in for a server without Google set up: one password for its
one athlete.

The first visitor chooses it (and gives the account's email); the password is
kept as a salted hash in <DATA_DIR>/password. Deleting that file is the reset:
the next visitor chooses a new password and gets the existing account. Every
login carries the fingerprint of the password it used, so a reset signs out
every device. With Google set up none of this is reachable (app.sign_in_mode).
"""
import hashlib
import os
import re

from werkzeug.security import check_password_hash, generate_password_hash

from models import User
from paths import data_dir


class PasswordError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


SEVERAL_ACCOUNTS = ('This server has several accounts, so it needs Google sign-in: '
                    'one password can\'t tell them apart.')


def password_file():
    return data_dir() / 'password'


def is_set():
    return password_file().exists()


def fingerprint():
    """Identifies the current password in a login cookie; None with no password.
    The cookie is readable by its owner, so it holds a digest, not the hash"""
    try:
        return hashlib.sha256(password_file().read_bytes()).hexdigest()
    except FileNotFoundError:
        return None


def _the_user(db):
    """The one account, or None on a fresh server"""
    users = db.query(User).limit(2).all()
    if len(users) > 1:
        raise PasswordError(SEVERAL_ACCOUNTS, 409)
    return users[0] if users else None


def status(db):
    """What the sign-in page should ask for"""
    try:
        user = _the_user(db)
    except PasswordError as e:
        return {'error': str(e)}
    return {'is_set': is_set(), 'needs_email': user is None}


def _valid_email(email):
    email = email.strip().lower() if isinstance(email, str) else ''
    # The email names the athlete's folder (paths.garmin_dir_for): no separators
    if len(email) > 254 or not re.fullmatch(r'[^@\s/\\\x00]+@[^@\s/\\\x00]+', email):
        raise PasswordError('Enter an email address')
    return email


def _given(password):
    if not isinstance(password, str) or not password:
        raise PasswordError('Enter a password')
    return password


def set_password(db, password, email=None):
    """First visit, or the first one after a reset: keep the password and return
    the account, made here (as admin) on a fresh server"""
    if is_set():
        raise PasswordError('A password is already set', 409)
    password = _given(password)
    user = _the_user(db)
    if user is None:
        email = _valid_email(email)
        user = User(email=email, name=email.split('@')[0], is_admin=True)
        db.add(user)
        db.flush()
    try:
        # O_EXCL: of two first visitors at once, only one sets it
        fd = os.open(password_file(), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        db.rollback()
        raise PasswordError('A password is already set', 409)
    with os.fdopen(fd, 'w') as f:
        f.write(generate_password_hash(password))
    db.commit()
    return user


def sign_in(db, password):
    """The account, if the password is right"""
    password = _given(password)
    if not is_set():
        raise PasswordError('No password is set yet: reload the page', 409)
    if not check_password_hash(password_file().read_text(), password):
        raise PasswordError('Wrong password', 401)
    user = _the_user(db)
    if user is None:  # app.db was removed, the password file wasn't
        raise PasswordError('There is no account yet: delete the password file in the data folder '
                            'and reload to start again', 409)
    return user
