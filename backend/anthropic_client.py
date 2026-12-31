"""
Anthropic (Claude API) client — same interface as BedrockClient

Callers speak Bedrock Converse shapes (toolSpec tools, {'text': ...} content
blocks), so this converts at the edges and returns a Bedrock-style message.

It also returns the exchange's full native transcript (thinking, tool calls,
tool results) so a saved chat can be replayed verbatim on the next turn —
see chat_store.py. Messages already in native form pass straight through.
"""
import json
import os
import re
import sys

import anthropic

import ai_usage
import ai_keys
from ai_setup import explained
from llm_client import ResponseTruncated

# Claude 5.x models think adaptively and that thinking counts against
# max_tokens. Callers size max_tokens for the visible answer, so add room
# for the thinking on top rather than let it eat the answer's budget.
THINKING_HEADROOM = 16000

# The most any current model can return in one response, thinking included
MAX_OUTPUT_TOKENS = 128000

# How hard each model thinks, always set: the defaults differ by model (Sonnet
# 5.5 high, the 5.6 models medium), so a model change would quietly change it.
# Haiku only writes the short workout feedback note. A model not listed (set by
# env var) runs at its own default. Logged with each call in ai_usage.effort.
EFFORT = {
    'claude-opus-5-6': 'medium',
    'claude-sonnet-5-6': 'medium',
    'claude-haiku-5-5': 'low',
}

# Server-side refusal fallback (re-runs a declined request on another model).
# Accepted by the current Fable/Opus/Sonnet; Haiku has no server-side fallback.
FALLBACK_BETA = 'server-side-fallback-2026-07-01'
FALLBACK_MODELS = ('claude-fable-5-2', 'claude-opus-5-6', 'claude-sonnet-5-6',
                   'claude-opus-5-5', 'claude-sonnet-5-5')

# Replayed thinking blocks are bound to the conversation that produced them.
# If that prefix changes (the coaching prompt was edited, tools changed in a
# deploy, the athlete switched model), drop the stale thinking instead of
# failing the request with a 400.
THINKING_BINDING_BETA = 'thinking-binding-controls-2026-08-01'

# Chat modes the UI offers, by the name the athlete sees
CHAT_MODES = {
    'standard': 'claude-sonnet-5-6',
    'premium': 'claude-opus-5-6',
    # 'ultra' (claude-fable-5-2) is shown locked behind a subscription: about
    # $0.65 a reply. Without an entry here a request for it gets Standard.
}

# USD per million tokens: input, output, cache read, cache write (5-minute TTL)
PRICES = {
    'claude-fable-5-2': (8.00, 40.00, 0.20, 10.00),
    'claude-opus-5-6': (4.00, 20.00, 0.20, 5.00),
    'claude-sonnet-5-6': (2.00, 10.00, 0.10, 2.50),
    # Where server-side fallback sends some declined requests
    'claude-opus-5-5': (4.00, 20.00, 0.20, 5.00),
    'claude-sonnet-5-5': (2.00, 10.00, 0.10, 2.50),
    # Up to 100K prompt tokens ($0.50 / $2.50 above that, which workout feedback never reaches)
    'claude-haiku-5-5': (0.10, 0.50, 0.01, 0.125),
    'claude-haiku-4-5': (1.00, 5.00, 0.10, 1.25),
    'claude-opus-4-8': (5.00, 25.00, 0.50, 6.25),
}


def price_for(model):
    """PRICES row for a model ID, also when the API answers with a dated
    snapshot ID (claude-haiku-4-5-20251001 for claude-haiku-4-5)"""
    if not model:
        return None
    return PRICES.get(model) or PRICES.get(re.sub(r'-\d{8}$', '', model))


def cost_of(model, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens):
    """Estimated USD for these token counts, or None if the model has no price"""
    price = price_for(model)
    if not price:
        return None
    tokens = (input_tokens or 0, output_tokens or 0, cache_read_tokens or 0, cache_write_tokens or 0)
    return sum(t * p for t, p in zip(tokens, price)) / 1_000_000


class AnthropicClient:
    """Client for the Claude API with tool calling, matching BedrockClient interface"""

    def __init__(self):
        # None falls back to the SDK's own lookup (ANTHROPIC_AUTH_TOKEN etc.)
        self.client = anthropic.Anthropic(api_key=ai_keys.get('claude'))
        self.model_id = os.getenv('ANTHROPIC_MODEL', 'claude-opus-5-6')
        self.model_lite = os.getenv('ANTHROPIC_MODEL_LITE', 'claude-haiku-5-5')
        self.chat_modes = CHAT_MODES
        self.keeps_transcript = True
        # A plan's JSON is long (one used 47,937 tokens, Nov 2026): give it all
        # the room the model has. Only what's used is billed
        self.plan_max_tokens = MAX_OUTPUT_TOKENS - THINKING_HEADROOM

    @explained
    def converse_with_tool_handler(self, messages, tools, tool_handler,
                                   system_prompt=None, max_iterations=10,
                                   max_tokens=4096, model_id=None):
        model = model_id or self.model_id
        conversation = self._convert_messages(messages)
        exchange_start = len(conversation)

        request = {
            'model': model,
            # Every current model, Haiku 5.5 included, thinks by default
            'max_tokens': max_tokens + THINKING_HEADROOM,
            # Caches tools + system + history between tool-loop iterations
            'cache_control': {'type': 'ephemeral'},
        }
        effort = EFFORT.get(model)
        if effort:
            request['output_config'] = {'effort': effort}
        if tools:
            request['tools'] = self._convert_tools(tools)
        if system_prompt:
            request['system'] = system_prompt
        if model in FALLBACK_MODELS:
            request['betas'] = [FALLBACK_BETA, THINKING_BINDING_BETA]
            request['extra_body'] = {
                'fallbacks': 'default',
                'thinking': {'type': 'adaptive',
                             'block_binding': {'prefix_mismatch_behavior': 'drop_block'}},
            }

        usage = {'model': model, 'effort': effort, 'input_tokens': 0, 'output_tokens': 0,
                 'cache_read_tokens': 0, 'cache_write_tokens': 0}

        with ai_usage.CallTimer('anthropic', usage) as call:
            # One round more than max_iterations: when the model is still calling
            # tools after max_iterations, the extra round has tools switched off,
            # so it answers from what it gathered instead of the call failing
            # (the optional session re-checked its data until it ran out, Dec 2026)
            for iteration in range(max_iterations + 1):
                last = iteration == max_iterations
                step = {**request, 'tool_choice': {'type': 'none'}} if last and tools else request
                # Streamed so long plan generations don't hit the HTTP timeout
                with self.client.beta.messages.stream(messages=conversation, **step) as stream:
                    response = stream.get_final_message()
                call.iterations += 1
                # response.model is the model that actually answered, which differs
                # from the one requested when a refusal fallback kicked in
                usage['model'] = response.model
                self._add_usage(usage, response.usage)

                # Append the full content (thinking blocks included) so the next
                # turn of the tool loop continues the same reasoning.
                conversation.append({'role': 'assistant', 'content': self._dump(response.content)})

                if response.stop_reason == 'tool_use':
                    tool_results = []
                    for block in response.content:
                        if block.type != 'tool_use':
                            continue
                        try:
                            result = tool_handler(block.name, block.input)
                            tool_results.append({
                                'type': 'tool_result',
                                'tool_use_id': block.id,
                                'content': json.dumps(result, default=str),
                            })
                        except Exception as e:
                            tool_results.append({
                                'type': 'tool_result',
                                'tool_use_id': block.id,
                                'content': f'Error: {str(e)}',
                                'is_error': True,
                            })
                    if tool_results:
                        conversation.append({'role': 'user', 'content': tool_results})
                        continue
                    # A tool_use stop with no tool_use block: sending back an empty
                    # user turn is a 400 (3 optional-session failures, Nov-Dec 2026),
                    # so finish with what came back. Block types logged to find out why.
                    print(f"anthropic: tool_use stop with no tool calls, blocks "
                          f"{[b.type for b in response.content]}", file=sys.stderr)

                if response.stop_reason == 'max_tokens':
                    raise ResponseTruncated(
                        f"Model response hit the {request['max_tokens']} output token limit and was "
                        f"truncated. Raise max_tokens or generate in smaller chunks."
                    )

                if response.stop_reason == 'refusal':
                    call.outcome = 'refusal'
                    return {
                        'role': 'assistant',
                        'content': [{'text': "Sorry, I can't help with that request."}],
                        'usage': usage,
                    }

                # A reply with no text (thinking only) is no answer: logged as
                # 'empty' so it shows in Settings → AI usage, as Gemini's does
                has_text = any(b.type == 'text' and b.text.strip() for b in response.content)
                call.outcome = 'ok' if has_text else 'empty'
                return {**self._to_bedrock_format(response.content), 'usage': usage,
                        'transcript': conversation[exchange_start:]}

            call.outcome = 'max_iterations'
            return {
                'role': 'assistant',
                'content': [{'text': 'Maximum tool iterations reached.'}],
                'usage': usage,
            }

    def _add_usage(self, usage, step):
        """Fold one API call's token counts into the running total and re-price it"""
        usage['input_tokens'] += step.input_tokens or 0
        usage['output_tokens'] += step.output_tokens or 0
        usage['cache_read_tokens'] += step.cache_read_input_tokens or 0
        usage['cache_write_tokens'] += step.cache_creation_input_tokens or 0
        cost = cost_of(usage['model'], usage['input_tokens'], usage['output_tokens'],
                       usage['cache_read_tokens'], usage['cache_write_tokens'])
        if cost is not None:
            usage['cost_usd'] = cost

    @staticmethod
    def _dump(content):
        """Response blocks as plain dicts: JSON-storable, and replayed in the
        same shape whether the next request is this loop or a later turn"""
        return [block.model_dump(mode='json', exclude_none=True) for block in content]

    def _convert_tools(self, bedrock_tools):
        """Convert Bedrock toolSpec format to Anthropic tool definitions"""
        converted = []
        for tool in bedrock_tools:
            spec = tool.get('toolSpec', tool)
            converted.append({
                'name': spec['name'],
                'description': spec.get('description', ''),
                'input_schema': spec.get('inputSchema', {}).get('json', {'type': 'object'}),
            })
        return converted

    def _convert_messages(self, bedrock_messages):
        """Convert Bedrock text-only messages to Anthropic content blocks"""
        converted = []
        for msg in bedrock_messages:
            content = msg.get('content', [])
            if content and all(isinstance(b, dict) and 'type' in b for b in content):
                converted.append(msg)  # already native (a saved transcript)
                continue
            blocks = [{'type': 'text', 'text': block['text']}
                      for block in msg.get('content', [])
                      if isinstance(block, dict) and block.get('text')]
            if blocks:
                converted.append({'role': msg['role'], 'content': blocks})
        return converted

    def _to_bedrock_format(self, content):
        """Convert an Anthropic response to a Bedrock-style response dict"""
        texts = [block.text for block in content if block.type == 'text']
        return {
            'role': 'assistant',
            'content': [{'text': t} for t in texts] if texts else [{'text': ''}]
        }
