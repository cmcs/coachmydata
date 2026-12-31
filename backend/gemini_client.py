"""
Google Gemini client for AI interactions — same interface as BedrockClient
"""
import base64
import os
from google import genai
from google.genai import types

import ai_keys
import ai_usage
from ai_setup import NO_GEMINI_KEY, AISetupError, explained
from llm_client import ResponseTruncated

# Gemini's thinking counts against max_output_tokens. Callers size max_tokens
# for the visible answer, so leave room for the thinking on top.
THINKING_HEADROOM = 8000


class GeminiClient:
    """Client for Google Gemini with tool calling, matching BedrockClient interface"""

    def __init__(self, model_id=None, timeout=None):
        api_key = ai_keys.get('gemini')
        if not api_key:
            raise AISetupError(NO_GEMINI_KEY)

        # timeout (seconds) per request, so a slow model fails fast and the
        # caller can fall back; None waits as long as the SDK does
        http_options = types.HttpOptions(timeout=int(timeout * 1000)) if timeout else None
        self.client = genai.Client(api_key=api_key, http_options=http_options)
        self.model_id = model_id or os.getenv('GEMINI_MODEL', 'gemini-3.8-flash')
        self.model_lite = os.getenv('GEMINI_MODEL_LITE', 'gemini-2.5-flash')

    @explained
    def converse_with_tool_handler(self, messages, tools, tool_handler,
                                   system_prompt=None, max_iterations=10,
                                   max_tokens=4096, model_id=None):
        gemini_tools = self._convert_tools(tools)
        gemini_messages = self._convert_messages(messages)
        model = model_id or self.model_id

        config = types.GenerateContentConfig(
            tools=gemini_tools if tools else None,
            max_output_tokens=max_tokens + THINKING_HEADROOM,
            # Tool calls are handled in the loop below, not by the SDK
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        if system_prompt:
            config.system_instruction = system_prompt

        # Free tier: tokens are counted for the chat drawer, cost is nil
        usage = {'model': model, 'input_tokens': 0, 'output_tokens': 0, 'cost_usd': 0.0}

        with ai_usage.CallTimer('gemini', usage) as call:
            for iteration in range(max_iterations):
                response = self.client.models.generate_content(
                    model=model,
                    contents=gemini_messages,
                    config=config,
                )
                call.iterations += 1
                meta = getattr(response, 'usage_metadata', None)
                if meta:
                    usage['input_tokens'] += meta.prompt_token_count or 0
                    usage['output_tokens'] += (meta.candidates_token_count or 0) + (meta.thoughts_token_count or 0)

                if not response.candidates or not response.candidates[0].content:
                    call.outcome = 'empty'
                    return self._empty_response()

                candidate = response.candidates[0]
                gemini_messages.append(candidate.content)

                function_calls = [
                    part for part in candidate.content.parts
                    if part.function_call
                ]

                if not function_calls:
                    # Gemini reports a hit output cap as finish_reason MAX_TOKENS.
                    # Returning the partial text would surface downstream as a JSON
                    # parse error, hiding the real cause.
                    if str(getattr(candidate, 'finish_reason', '')).endswith('MAX_TOKENS'):
                        raise ResponseTruncated(
                            f"Model response hit the {max_tokens} output token limit and was "
                            f"truncated. Raise max_tokens or generate in smaller chunks."
                        )
                    call.outcome = 'ok'
                    return {**self._to_bedrock_format(candidate.content), 'usage': usage}

                function_responses = []
                for fc in function_calls:
                    tool_name = fc.function_call.name
                    tool_input = dict(fc.function_call.args) if fc.function_call.args else {}

                    try:
                        result = tool_handler(tool_name, tool_input)
                        function_responses.append(
                            types.Part.from_function_response(
                                name=tool_name,
                                response=result if isinstance(result, dict) else {'result': str(result)}
                            )
                        )
                    except Exception as e:
                        function_responses.append(
                            types.Part.from_function_response(
                                name=tool_name,
                                response={'error': str(e)}
                            )
                        )

                gemini_messages.append(types.Content(
                    role='user',
                    parts=function_responses
                ))

            call.outcome = 'max_iterations'
            return {
                'role': 'assistant',
                'content': [{'text': 'Maximum tool iterations reached.'}],
                'usage': usage,
            }

    def _convert_tools(self, bedrock_tools):
        """Convert Bedrock toolSpec format to Gemini function declarations"""
        declarations = []
        for tool in bedrock_tools:
            spec = tool.get('toolSpec', tool)
            schema = spec.get('inputSchema', {}).get('json', {})

            properties = schema.get('properties', {})
            gemini_props = {}
            for prop_name, prop_def in properties.items():
                gemini_props[prop_name] = self._convert_property(prop_def)

            func_decl = {
                'name': spec['name'],
                'description': spec.get('description', ''),
            }

            if gemini_props:
                func_decl['parameters'] = {
                    'type': 'OBJECT',
                    'properties': gemini_props,
                }
                if 'required' in schema:
                    func_decl['parameters']['required'] = schema['required']

            declarations.append(func_decl)

        return [types.Tool(function_declarations=declarations)]

    def _convert_property(self, prop_def):
        """Convert a JSON Schema property to Gemini schema format"""
        type_map = {
            'string': 'STRING',
            'number': 'NUMBER',
            'integer': 'INTEGER',
            'boolean': 'BOOLEAN',
            'array': 'ARRAY',
            'object': 'OBJECT',
        }

        result = {
            'type': type_map.get(prop_def.get('type', 'string'), 'STRING'),
        }
        if 'description' in prop_def:
            result['description'] = prop_def['description']
        if 'enum' in prop_def:
            result['enum'] = prop_def['enum']
        # Gemini rejects an ARRAY without items, and nested objects lose their
        # shape unless their properties are carried through.
        if 'items' in prop_def:
            result['items'] = self._convert_property(prop_def['items'])
        elif result['type'] == 'ARRAY':
            result['items'] = {'type': 'STRING'}
        if prop_def.get('properties'):
            result['properties'] = {name: self._convert_property(sub)
                                    for name, sub in prop_def['properties'].items()}
            if 'required' in prop_def:
                result['required'] = prop_def['required']

        return result

    def _convert_messages(self, bedrock_messages):
        """Convert Bedrock message format to Gemini Content objects"""
        gemini_messages = []
        for msg in bedrock_messages:
            role = 'user' if msg['role'] == 'user' else 'model'
            parts = []
            for block in msg.get('content', []):
                if not isinstance(block, dict):
                    continue
                if 'text' in block:
                    parts.append(types.Part.from_text(text=block['text']))
                elif block.get('type') == 'image' and block.get('source', {}).get('type') == 'base64':
                    # A native Claude image block (food_parse photos)
                    src = block['source']
                    parts.append(types.Part.from_bytes(data=base64.b64decode(src['data']),
                                                       mime_type=src['media_type']))
            if parts:
                gemini_messages.append(types.Content(role=role, parts=parts))
        return gemini_messages

    def _to_bedrock_format(self, content):
        """Convert Gemini response to Bedrock-style response dict"""
        text_parts = []
        for part in content.parts:
            if part.text:
                text_parts.append(part.text)

        return {
            'role': 'assistant',
            'content': [{'text': t} for t in text_parts] if text_parts else [{'text': ''}]
        }

    def _empty_response(self):
        return {
            'role': 'assistant',
            'content': [{'text': 'No response generated.'}]
        }
