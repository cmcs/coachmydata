"""When the model is still calling tools after max_iterations, one more round
with tools switched off gets an answer instead of a failure"""
import types

import pytest

from test_ai_usage import _Block

TOOLS = [{'toolSpec': {'name': 'recent_load', 'description': 'd',
                       'inputSchema': {'json': {'type': 'object'}}}}]


def _tool_call(n):
    return types.SimpleNamespace(
        model='claude-sonnet-5-5', stop_reason='tool_use',
        content=[_Block(type='tool_use', id=f'tu{n}', name='recent_load', input={})],
        usage=types.SimpleNamespace(input_tokens=10, output_tokens=5,
                                    cache_read_input_tokens=0, cache_creation_input_tokens=0))


def _answer(text='{"kind": "none"}'):
    return types.SimpleNamespace(
        model='claude-sonnet-5-5', stop_reason='end_turn',
        content=[_Block(type='text', text=text)],
        usage=types.SimpleNamespace(input_tokens=10, output_tokens=5,
                                    cache_read_input_tokens=0, cache_creation_input_tokens=0))


def _client(*responses):
    from anthropic_client import AnthropicClient
    client = AnthropicClient.__new__(AnthropicClient)
    client.model_id = 'claude-sonnet-5-5'
    queue, sent = list(responses), []

    class _Stream:
        def __enter__(self):
            return types.SimpleNamespace(get_final_message=lambda: queue.pop(0))

        def __exit__(self, *a):
            return False

    def stream(**kw):
        sent.append(kw)
        return _Stream()
    client.client = types.SimpleNamespace(beta=types.SimpleNamespace(
        messages=types.SimpleNamespace(stream=stream)))
    return client, sent


def _ask(client, max_iterations=3):
    tool_calls = []
    out = client.converse_with_tool_handler(
        [{'role': 'user', 'content': [{'text': 'hello'}]}], TOOLS,
        lambda name, params: tool_calls.append(name) or {'ok': True},
        max_iterations=max_iterations, model_id='claude-sonnet-5-5')
    return out, tool_calls


def test_still_calling_tools_at_the_limit_gets_a_last_round_without_tools():
    client, sent = _client(_tool_call(1), _tool_call(2), _tool_call(3), _answer())
    out, tool_calls = _ask(client)
    assert out['content'] == [{'text': '{"kind": "none"}'}]
    assert len(tool_calls) == 3 and len(sent) == 4
    assert all('tool_choice' not in kw for kw in sent[:3])
    assert sent[3]['tool_choice'] == {'type': 'none'}
    assert sent[3]['tools']  # still defined: the history holds tool calls
    assert out['transcript'][-1]['content'][0]['text'] == '{"kind": "none"}'


def test_an_answer_within_the_limit_never_switches_tools_off():
    client, sent = _client(_tool_call(1), _answer())
    out, _ = _ask(client)
    assert out['content'] == [{'text': '{"kind": "none"}'}]
    assert len(sent) == 2 and all('tool_choice' not in kw for kw in sent)


def test_a_tool_call_even_in_the_last_round_still_fails_as_before():
    client, sent = _client(_tool_call(1), _tool_call(2), _tool_call(3), _tool_call(4))
    out, _ = _ask(client)
    assert out['content'] == [{'text': 'Maximum tool iterations reached.'}]
    assert len(sent) == 4


@pytest.mark.records_usage
def test_a_reply_with_no_text_is_logged_as_empty(monkeypatch):
    import ai_usage
    recorded = []
    monkeypatch.setattr(ai_usage, 'record', lambda provider, usage, outcome, *a, **kw: recorded.append(outcome))
    thinking_only = _answer()
    thinking_only.content = [_Block(type='thinking', thinking='', signature='s')]
    client, _ = _client(thinking_only)
    out, _ = _ask(client)
    assert out['content'] == [{'text': ''}]
    assert recorded == ['empty']
