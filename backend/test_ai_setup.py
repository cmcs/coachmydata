"""A missing or refused API key says what to fix (ai_setup.py)"""
import anthropic
import httpx
import pytest
from google.genai import errors as genai_errors

import ai_setup
from ai_setup import AISetupError, explain

BODY = {'messages': [{'role': 'user', 'content': [{'text': 'hi'}]}], 'tools': [], 'tool_handler': None}


def _claude(status, message):
    response = httpx.Response(status, request=httpx.Request('POST', 'https://api.anthropic.com/v1/messages'),
                              json={'type': 'error', 'error': {'type': 'x', 'message': message}})
    return anthropic.Anthropic(api_key='x')._make_status_error_from_response(response)


@pytest.mark.parametrize('error, expected', [
    (_claude(401, 'invalid x-api-key'), ai_setup.BAD_CLAUDE_KEY),
    (_claude(403, 'no permission'), ai_setup.CLAUDE_FORBIDDEN),
    (_claude(402, 'payment'), ai_setup.CLAUDE_BILLING),
    (_claude(400, 'Your credit balance is too low to access the API.'), ai_setup.CLAUDE_BILLING),
    (_claude(400, 'messages: roles must alternate'), None),
    (_claude(429, 'rate limited'), None),
    (_claude(529, 'overloaded'), None),
    (genai_errors.ClientError(400, {'error': {'message': 'API key not valid.'}}), ai_setup.BAD_GEMINI_KEY),
    (genai_errors.ClientError(429, {'error': {'message': 'quota'}}), None),
    (TypeError('unrelated'), None),
])
def test_only_setup_problems_are_explained(error, expected):
    assert explain(error) == expected


def test_no_claude_key(monkeypatch):
    """The real SDK's own error: it fails before sending anything"""
    from anthropic_client import AnthropicClient
    monkeypatch.setenv('CLAUDE_API_KEY', '')
    for name in ('ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN'):
        monkeypatch.delenv(name, raising=False)
    client = AnthropicClient()
    client.client = anthropic.Anthropic(api_key=None, base_url='http://127.0.0.1:9', max_retries=0)
    if client.client.api_key or client.client.auth_token or getattr(client.client, 'credentials', None):
        pytest.skip('this machine has its own Claude credentials')
    with pytest.raises(AISetupError, match='no Claude API key'):
        client.converse_with_tool_handler(**BODY)


def test_no_gemini_key(monkeypatch):
    from gemini_client import GeminiClient
    monkeypatch.delenv('GEMINI_API_KEY', raising=False)
    with pytest.raises(AISetupError, match='no Gemini API key'):
        GeminiClient()


def test_other_errors_pass_through():
    @ai_setup.explained
    def call():
        raise ValueError('something else')
    with pytest.raises(ValueError, match='something else'):
        call()
