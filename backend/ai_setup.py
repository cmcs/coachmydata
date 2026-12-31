"""Says what to fix when a model call fails because of the server's setup: no API
key, a key the provider refuses, or no credit. Every client's
converse_with_tool_handler is wrapped in `explained`, so whatever shows an
error's text (the chat, plans, goals, food) shows this instead of the SDK's.
"""
from functools import wraps

from errors import UserError


class AISetupError(UserError):
    """The message is for the person using the app, and safe to show"""


# An admin enters the key in the app, unless it's set in .env (ai_keys.py).
# `docker compose restart` keeps the old .env; `up -d` reads the new one
RESTART = 'in the .env file, then restart the app (with Docker: docker compose up -d).'
CHECK = 'An admin can change it in Settings → AI keys (or in the .env file, if it was set there).'
ADD = 'An admin can add one in Settings → AI keys.'
NO_CLAUDE_KEY = f"AI isn't set up: this server has no Claude API key. {ADD}"
BAD_CLAUDE_KEY = f"Claude didn't accept this server's API key. {CHECK}"
CLAUDE_FORBIDDEN = "This server's Claude API key isn't allowed to do this. Check its access in the Claude Console."
CLAUDE_BILLING = ('Claude refused the request because of billing: the account may be out of credit or '
                  'over its spend limit. Check it in the Claude Console.')
NO_GEMINI_KEY = f"AI isn't set up: this server has no Gemini API key. {ADD}"
BAD_GEMINI_KEY = f"Gemini didn't accept this server's API key. {CHECK}"
AWS_REFUSED = f"AWS Bedrock didn't accept this server's credentials. Check the AWS settings {RESTART}"

AWS_CODES = {'UnrecognizedClientException', 'InvalidSignatureException', 'ExpiredTokenException',
             'AccessDeniedException'}


def explain(error):
    """What to fix, or None when the error isn't about the setup"""
    module, text = type(error).__module__.split('.')[0], str(error)
    if module == 'anthropic':
        status = getattr(error, 'status_code', None)
        # Billing has its own status, but spend limits come back as a 400
        if status == 402 or (status == 400 and any(
                s in text.lower() for s in ('credit balance', 'spend limit', 'usage limits'))):
            return CLAUDE_BILLING
        return {401: BAD_CLAUDE_KEY, 403: CLAUDE_FORBIDDEN}.get(status)
    if isinstance(error, TypeError) and 'Could not resolve authentication method' in text:
        return NO_CLAUDE_KEY  # what the Anthropic SDK raises with no key at all
    if module == 'google':
        code = getattr(error, 'code', None)
        if code in (401, 403) or (code == 400 and 'api key' in text.lower()):
            return BAD_GEMINI_KEY
    if module == 'botocore':
        code = (getattr(error, 'response', None) or {}).get('Error', {}).get('Code')
        if code in AWS_CODES or type(error).__name__ in ('NoCredentialsError', 'PartialCredentialsError'):
            return AWS_REFUSED
    return None


def explained(call):
    """Raise AISetupError in place of an error `explain` recognises"""
    @wraps(call)
    def wrapper(*args, **kwargs):
        try:
            return call(*args, **kwargs)
        except Exception as e:
            message = explain(e)
            if message:
                raise AISetupError(message) from e
            raise
    return wrapper
