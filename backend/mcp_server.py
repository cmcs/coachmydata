"""
The coach for Claude Code: an MCP server at /mcp, so an athlete can use the coach
with their own Claude subscription (docs/claude-code.md).

It offers exactly what the app's chat has: the same tools (coach_tools.py), and the
chat's instructions as the `coach` prompt, which Claude Code shows as a command, and as
a tool, for a shorter /coach command of the athlete's own (docs/claude-code.md). The app's own model isn't involved, except in the tools that call one themselves (SLOW_TOOLS).

Written against the MCP specification of 2026-07-28 (one POST per request, no
sessions), and answers the handshake older versions of Claude Code use. Written by hand
because the `mcp` package's server needs ASGI and this is Flask.
"""
import contextvars
import json
import queue
import threading
import traceback

from flask import Response, jsonify

import ai_usage
import mcp_tokens
from coach_tools import TOOLS, CoachTools
from coaching_prompt import CONFIRM_FIRST, ELEVATION_NOTE, UNLOGGED_NOTE, get_system_message
from errors import SERVER_ERROR
from models import UserSettings
from paths import garmin_db_for
from version import VERSION

MODERN = '2026-07-28'
LEGACY = ('2025-11-25', '2025-06-18', '2025-03-26')  # these start with `initialize`
VERSION_KEY = 'io.modelcontextprotocol/protocolVersion'
CAPABILITIES_KEY = 'io.modelcontextprotocol/clientCapabilities'

# These call a model inside the app, which costs API credit, and can take minutes.
# Claude Code gives up on a server that's silent for 60 seconds, so they report progress
SLOW_TOOLS = {'generate_training_plan', 'rebuild_plan_from', 'create_goal', 'update_goal',
              'activity_coaching_report'}
PROGRESS_SECONDS = 15

# Claude Code may run these side by side, and retry one that fails. Anything not listed
# counts as making a change
READ_ONLY = {
    'garmin_query', 'garmin_schema', 'garmin_activities', 'garmin_records', 'garmin_health_summary',
    'garmin_today', 'garmin_week_summary', 'recent_load', 'rowing_sessions', 'strength_history',
    'optional_session_history', 'run_volume_history', 'row_volume_history', 'recovery_trends',
    'body_metrics', 'athlete_profile', 'garmin_activity_splits', 'garmin_race_predictions',
    'garmin_activity_trackpoints', 'list_goals', 'list_training_plans', 'get_training_plan',
    'get_current_week_workouts', 'get_upcoming_workouts', 'preview_rebuild', 'nutrition_summary',
    'energy_balance', 'weight_progress', 'fuelling_check', 'get_nutrition_rails', 'my_foods',
}

COACH = {
    'name': 'coach',
    'title': 'Coach',
    'description': "Start a chat with your CoachMyData coach, with the same instructions as the app's chat",
}

# Only here: the chat already has its instructions
COACH_INSTRUCTIONS = {
    'name': 'coach_instructions',
    'description': "The coach's full instructions, as the coach prompt gives them. Call this when the athlete "
                   'runs their /coach command or asks for their coach, then follow what it returns.',
    'inputSchema': {'type': 'object', 'properties': {}},
    'annotations': {'readOnlyHint': True},
}

# Claude Code cuts these at 4,096 characters
INSTRUCTIONS = f"""CoachMyData holds the athlete's Garmin data (activities, sleep, HRV, recovery, weight), goals, training plan, strength and food log. Search for these tools when they ask about their training, a run, recovery, races, their plan, strength or eating.

For coaching, the athlete starts with the `coach` prompt (/mcp__coachmydata__coach), or their own /coach command, which give the coach's full instructions. If they ask for advice, or to build or change a plan, without having run one, call `coach_instructions` first and follow it. These apply either way:

{CONFIRM_FIRST}

{ELEVATION_NOTE}
{UNLOGGED_NOTE}"""


class RPCError(Exception):
    def __init__(self, code, message, status=400, data=None):
        super().__init__(message)
        self.code, self.status, self.data = code, status, data


def _tool(spec):
    read_only = spec['name'] in READ_ONLY
    return {'name': spec['name'], 'description': spec['description'],
            'inputSchema': spec['inputSchema']['json'], 'annotations': {'readOnlyHint': read_only}}


MCP_TOOLS = [COACH_INSTRUCTIONS] + [_tool(t['toolSpec']) for t in TOOLS]
TOOL_NAMES = {t['name'] for t in MCP_TOOLS}


def handle(request, password):
    """Answer one request to /mcp. `password` is the site password's fingerprint
    (None when people sign in another way)"""
    from database import SessionLocal

    # Claude Code sends no Origin: one means a web page is asking
    if request.headers.get('Origin'):
        return jsonify({'error': 'Not for web pages'}), 403
    if request.method != 'POST':
        return jsonify({'error': 'POST only'}), 405, {'Allow': 'POST'}

    scheme, _, token = request.headers.get('Authorization', '').partition(' ')
    with SessionLocal() as db:
        user = mcp_tokens.user_for(db, token.strip(), password) if scheme.lower() == 'bearer' else None
        if not user:
            return (jsonify({'error': 'Unknown token. Make a new one in Settings → Claude Code'}), 401,
                    {'WWW-Authenticate': 'Bearer'})
        settings = db.query(UserSettings).filter(UserSettings.user_id == user.id).first()
        db.expunge_all()  # both are only read from here on, in another thread for a slow tool

    message = request.get_json(silent=True)
    if not isinstance(message, dict) or message.get('jsonrpc') != '2.0' or not isinstance(message.get('method'), str):
        return _error(None, RPCError(-32600, 'Not a JSON-RPC request'))
    if 'id' not in message:
        return '', 202  # a notification: nothing here needs one
    request_id = message['id']
    try:
        params = message.get('params') or {}
        if not isinstance(params, dict):
            raise RPCError(-32602, 'params must be an object')
        modern = _check_version(request.headers, message['method'], params)
        result = _answer(message['method'], params, user, settings, modern)
        if callable(result):  # a slow tool
            token = (params.get('_meta') or {}).get('progressToken')
            return _stream(request_id, result, token)
        return jsonify(_result(request_id, result))
    except RPCError as e:
        return _error(request_id, e)
    except Exception as e:
        traceback.print_exception(e)
        return _error(request_id, RPCError(-32603, SERVER_ERROR, 500))


def _check_version(headers, method, params):
    """Whether this is a request of the 2026-07-28 kind, which carries its version in the
    body and repeats the main fields in headers. They must agree"""
    meta = params.get('_meta') or {}
    if not isinstance(meta, dict):
        raise RPCError(-32602, '_meta must be an object')
    header, asked = headers.get('MCP-Protocol-Version'), meta.get(VERSION_KEY)
    if asked is None and (method == 'initialize' or header is None or header in LEGACY):
        return False
    if header != asked:
        raise RPCError(-32020, 'MCP-Protocol-Version does not match the request')
    if asked != MODERN:
        raise RPCError(-32022, 'Unsupported protocol version',
                       data={'supported': [MODERN, *LEGACY], 'requested': asked})
    if not isinstance(meta.get(CAPABILITIES_KEY), dict):
        raise RPCError(-32602, f'Missing {CAPABILITIES_KEY}')
    if headers.get('Mcp-Method') != method:
        raise RPCError(-32020, 'Mcp-Method does not match the request')
    # Our names are plain ASCII, so the encoded form of this header can't name one
    if method in ('tools/call', 'prompts/get') and headers.get('Mcp-Name') != params.get('name'):
        raise RPCError(-32020, 'Mcp-Name does not match the request')
    return True


def _answer(method, params, user, settings, modern):
    """The result, or for a slow tool a function that gives it"""
    about = {'capabilities': {'tools': {}, 'prompts': {}}, 'instructions': INSTRUCTIONS}
    server = {'name': 'coachmydata', 'title': 'CoachMyData', 'version': VERSION or 'dev'}
    if method == 'server/discover':
        return {**about, 'supportedVersions': [MODERN, *LEGACY], **_cache(),
                '_meta': {'io.modelcontextprotocol/serverInfo': server}}
    if method == 'initialize' and not modern:
        asked = params.get('protocolVersion')
        return {**about, 'protocolVersion': asked if asked in LEGACY else LEGACY[0], 'serverInfo': server}
    if method == 'ping' and not modern:
        return {}
    if method == 'tools/list':
        return {'tools': MCP_TOOLS, **_cache()}
    if method == 'prompts/list':
        return {'prompts': [COACH], **_cache()}
    if method == 'prompts/get':
        if params.get('name') != COACH['name']:
            raise RPCError(-32602, 'Unknown prompt')
        return {'description': COACH['description'],
                'messages': [{'role': 'user', 'content': {'type': 'text', 'text': coach_prompt(user)}}]}
    if method == 'tools/call':
        name, arguments = params.get('name'), params.get('arguments') or {}
        if name not in TOOL_NAMES:
            raise RPCError(-32602, 'Unknown tool')
        if not isinstance(arguments, dict):
            raise RPCError(-32602, 'arguments must be an object')
        if name == COACH_INSTRUCTIONS['name']:
            return _text(coach_prompt(user))
        if name in SLOW_TOOLS:
            return lambda: call_tool(user, settings, name, arguments)
        return call_tool(user, settings, name, arguments)
    raise RPCError(-32601, f'Method not found: {method}', 404)


def _cache():
    """Ask again each time: an update to the app can change any of these"""
    return {'ttlMs': 0, 'cacheScope': 'private'}


def coach_prompt(user):
    """The app's chat instructions, word for word, and that they start the chat"""
    instructions = get_system_message(user_name=user.name, db_path=garmin_db_for(user.email), user_id=user.id)
    return (f'{instructions}\n\n---\n\nThese are your instructions for this conversation: you are the coach, and the '
            "tools they name are the coachmydata server's. If the athlete has already asked something, answer it. "
            "Otherwise greet them in a sentence and ask what they'd like to talk about.")


def call_tool(user, settings, name, arguments):
    """Run a tool as the app's chat does; an error goes back to the model as its result"""
    if not settings:
        return _text('Error: Connect your Garmin account in the app first', True)
    try:
        # Model calls the tool makes are logged as the chat's are, with via='claude_code'
        with ai_usage.tagged(ai_usage.CLAUDE_CODE, user.id):
            return _text(json.dumps(CoachTools(user, settings).run(name, arguments), default=str))
    except Exception as e:
        traceback.print_exception(e)
        return _text(f'Error: {e}', True)


def _text(text, is_error=False):
    return {'content': [{'type': 'text', 'text': text}], 'isError': is_error}


def _result(request_id, result):
    return {'jsonrpc': '2.0', 'id': request_id, 'result': {'resultType': 'complete', **result}}


def _error(request_id, e):
    error = {'code': e.code, 'message': str(e)}
    if e.data:
        error['data'] = e.data
    return jsonify({'jsonrpc': '2.0', 'id': request_id, 'error': error}), e.status


def _stream(request_id, work, progress_token):
    """Run `work` in a thread and report progress until it's done. If Claude Code goes
    away the tool still finishes, as it does when the app is closed: a half-built plan
    is no use to anyone"""
    done = queue.Queue()
    context = contextvars.copy_context()
    threading.Thread(target=lambda: done.put(context.run(work)), daemon=True).start()

    def events():
        ticks = 0
        yield ': working\n\n'  # the answer has to start within 60 seconds
        while True:
            try:
                yield _event(_result(request_id, done.get(timeout=PROGRESS_SECONDS)))
                return
            except queue.Empty:
                ticks += 1
                if progress_token is None:
                    yield ': working\n\n'
                else:
                    yield _event({'jsonrpc': '2.0', 'method': 'notifications/progress', 'params': {
                        'progressToken': progress_token, 'progress': ticks * PROGRESS_SECONDS,
                        'message': f'Working, {ticks * PROGRESS_SECONDS} seconds so far'}})

    return Response(events(), mimetype='text/event-stream',
                    headers={'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no'})


def _event(message):
    return f'event: message\ndata: {json.dumps(message)}\n\n'
