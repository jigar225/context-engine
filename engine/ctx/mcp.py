"""`ctx mcp`: three agent tools over stdio: search_past_chats (`ctx ask`), list_past_chats (`ctx list`), read_past_chat (`ctx read`).
In our tests agents looked about 3x as often with a real tool as with a shell command they had to remember."""
import json
import os
import subprocess
import sys

# Sent to the model when it connects (MCP `instructions`), so nobody has to edit AGENTS.md or CLAUDE.md. Tested wording
# (2026-12-14, OpenCode + DeepSeek): coding tasks searched 9/10 (no note 2/10); it also searches on many small tasks (7/10).
NOTE = ('Before you change code or answer a question about this project, call search_past_chats (MCP server `ctx`): earlier '
        'decisions and agreements about limits, formats and names are often written only there. For "continue" or "where did we '
        'leave off" call list_past_chats.')

TOOL = {'name': 'search_past_chats',
        # Claude Code shows other MCP tools by name only until the model loads them; this shows ours from the start. Others ignore it.
        '_meta': {'anthropic/alwaysLoad': True},
        # Name and wording picked by the user (2026-12-13), not benchmarked. The questions box below is still the tested one (ask3).
        'description': "Search this user's past AI chats in this project (Claude Code, Codex, OpenCode). Returns matching messages: what "
                       'the user said and what the AI answered, with date, chat id and line number. Use it to find what was asked, '
                       'decided or run about a topic, before or during a task; the code does not show these things. To continue earlier work '
                       'use list_past_chats instead; to see more around a match use read_past_chat.',
        'inputSchema': {'type': 'object', 'required': ['task', 'questions'],
                        'properties': {'task': {'type': 'string', 'description': "the user's request"},
                                       'questions': {'type': 'array', 'items': {'type': 'string'},
                                                     'description': '2-4 short questions about what the user or other people may have said '
                                                                    'about this, which the code cannot show: who uses the result, formats, '
                                                                    'limits, names, agreements'}}}}


# Claude Code shows other MCP tools by name only until the model loads them; this shows ours from the start.
LOAD = {'anthropic/alwaysLoad': True}

LIST = {'name': 'list_past_chats', '_meta': LOAD,
        'description': "List this user's recent AI chats in this project, most recently used first, with their last messages and how the "
                       'newest one ended. Use it for "continue", "where did we leave off", or to see what was worked on lately.',
        'inputSchema': {'type': 'object', 'properties': {'limit': {'type': 'integer', 'description': 'how many chats (default 5)'}}}}

READ = {'name': 'read_past_chat', '_meta': LOAD,
        'description': "Read one of this user's past AI chats: what they said and what the AI answered, with time and line number. "
                       'Without start and end you get the end of the chat. The chat_id comes from search_past_chats or list_past_chats.',
        'inputSchema': {'type': 'object', 'required': ['chat_id'],
                        'properties': {'chat_id': {'type': 'string'}, 'start': {'type': 'integer', 'description': 'first line'},
                                       'end': {'type': 'integer', 'description': 'last line'},
                                       'tools': {'type': 'boolean', 'description': 'also show the commands and tool calls'}}}}


def _command(name, args):
    """The `ctx` arguments behind a tool call."""
    if name == 'list_past_chats':
        return ['list', '--limit', str(int(args.get('limit') or 5))]
    if name == 'read_past_chat':
        start, end = args.get('start'), args.get('end')
        span = [str(int(start)), str(int(end or int(start) + 40))] if start else []
        only = [] if args.get('tools') else ['--only', 'UA']
        return ['read', *only, '--', str(args.get('chat_id', '')), *span]
    qs = args.get('questions') or []
    qs = [str(q) for q in (qs if isinstance(qs, list) else [qs]) if str(q).strip()][:4] or [str(args.get('task', ''))]
    return ['ask', '--', *qs]


def _answer(m):
    meth, params = m.get('method'), m.get('params') or {}
    if meth == 'initialize':
        return {'protocolVersion': params.get('protocolVersion', '2024-11-05'), 'capabilities': {'tools': {}},
                'serverInfo': {'name': 'ctx', 'version': '1'}, 'instructions': NOTE}
    if meth == 'tools/list':
        # All three only read. Without this mark `codex exec` blocks the call ("requires approval").
        return {'tools': [dict(t, annotations={'readOnlyHint': True}) for t in (TOOL, LIST, READ)]}
    if meth == 'tools/call':
        try:
            cmd = _command(params.get('name'), params.get('arguments') or {})
        except (TypeError, ValueError) as ex:
            return {'content': [{'type': 'text', 'text': f'bad arguments: {ex}'}], 'isError': True}
        r = subprocess.run([sys.executable, '-m', 'ctx', *cmd], capture_output=True, text=True, stdin=subprocess.DEVNULL,
                           env=dict(os.environ, CTX_TOOL='1'))
        return {'content': [{'type': 'text', 'text': (r.stdout or r.stderr).strip()}], 'isError': r.returncode != 0}
    return {}


def serve():
    for line in sys.stdin:
        if not line.strip():
            continue
        m = json.loads(line)
        if 'id' in m:
            print(json.dumps({'jsonrpc': '2.0', 'id': m['id'], 'result': _answer(m)}), flush=True)
