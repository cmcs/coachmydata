"""The server's AI keys (Claude, Gemini). One set in the environment always wins;
otherwise an admin enters it in the app (the setup step, or Settings → AI keys)
and it's kept encrypted in app.db. Never sent back to the browser."""
import os
import sys

from cryptography.fernet import InvalidToken

import database
from errors import UserError
from models import AIKey

# Where each key may be set, first match wins. ANTHROPIC_API_KEY is the SDK's own name
ENV = {'claude': ('CLAUDE_API_KEY', 'ANTHROPIC_API_KEY'), 'gemini': ('GEMINI_API_KEY',)}
NEEDED = {'anthropic': 'claude', 'gemini': 'gemini'}  # by LLM_PROVIDER; Bedrock uses AWS's


class AIKeyError(UserError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _from_env(name):
    return next((v for v in ((os.getenv(var) or '').strip() for var in ENV[name]) if v), None)


def _saved(name):
    from crypto import decrypt_password
    with database.SessionLocal() as db:
        row = db.get(AIKey, name)
    if not row:
        return None
    try:
        return decrypt_password(row.key_encrypted)
    except InvalidToken:  # ENCRYPTION_KEY changed: it has to be entered again
        print(f"[ai] the saved {name} key can't be read with this ENCRYPTION_KEY", file=sys.stderr)
        return None


def get(name):
    """The key to use, or None"""
    return _from_env(name) or _saved(name)


def status():
    """Where each key comes from ('env', 'app' or None), and the one the coach
    can't run without (None on Bedrock)"""
    return {
        'keys': {name: 'env' if _from_env(name) else 'app' if _saved(name) else None for name in ENV},
        'needed': NEEDED.get(os.getenv('LLM_PROVIDER') or 'anthropic'),
    }


def missing():
    """The coach has no key to run on"""
    needed = status()['needed']
    return needed is not None and not get(needed)


def _known(name):
    if name not in ENV:
        raise AIKeyError('Unknown AI provider', 404)


CHECK_TIMEOUT = 10  # seconds


def _list_a_model(name, key):
    """The cheapest call that needs a valid key: it runs no model"""
    if name == 'claude':
        import anthropic
        anthropic.Anthropic(api_key=key, timeout=CHECK_TIMEOUT, max_retries=0).models.list(limit=1)
    else:
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=CHECK_TIMEOUT * 1000))
        client.models.list(config={'page_size': 1})


def _refused(name, key):
    """Whether the provider says the key is wrong. Not reaching it says nothing
    about the key; nor does a good answer say the account has credit"""
    from ai_setup import BAD_CLAUDE_KEY, BAD_GEMINI_KEY, explain
    try:
        _list_a_model(name, key)
    except Exception as e:
        if explain(e) in (BAD_CLAUDE_KEY, BAD_GEMINI_KEY):
            return True
        print(f"[ai] couldn't check the {name} key, saving it anyway: {type(e).__name__}", file=sys.stderr)
    return False


def save(db, name, key):
    from crypto import encrypt_password
    _known(name)
    if _from_env(name):
        raise AIKeyError("This key is set in the server's settings (.env), which win over the app. "
                         'Change it there.', 409)
    key = key.strip() if isinstance(key, str) else ''
    if not key:
        raise AIKeyError('Enter a key')
    # It's sent in a request header, which can't hold anything else
    if not (key.isascii() and key.isprintable()) or ' ' in key:
        raise AIKeyError("That doesn't look like an API key: it has spaces or unusual characters in it")
    if _refused(name, key):
        raise AIKeyError(f"{name.capitalize()} didn't accept this key. Check that you copied all of it")
    db.merge(AIKey(name=name, key_encrypted=encrypt_password(key)))
    db.commit()


def remove(db, name):
    _known(name)
    db.query(AIKey).filter(AIKey.name == name).delete()
    db.commit()
