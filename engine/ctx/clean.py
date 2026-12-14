"""Shared cleaning: one chat -> numbered U/A/T lines.

Every source reader (claude, codex, opencode) yields the same Session shape;
everything after that is shared.
"""
import os
import re
from dataclasses import dataclass, field

from .redact import redact

MAX_CHARS = 2500      # per U/A line
TOOL_ARG_CHARS = 120  # per T line argument
OUTLINE_CHARS = 120

# Injected blocks that are not the user's own words (same list Orka uses).
CONTEXT_BLOCKS = re.compile(
    r'(?s)<(environment_context|INSTRUCTIONS|user_instructions|system-reminder|local-command-caveat|'
    r'command-name|command-message|command-args|local-command-stdout|local-command-stderr|'
    r'in-app-browser-context|external_codex_apps_open_page|codex_apps_client_time_context|recommended_plugins|'
    r'pasted_content[^>]*)(?:\s[^>]*)?>.*?</\1>')
SKIP_PREFIXES = (
    '# AGENTS.md instructions', '<environment_context', '<local-command', '<command-', '<INSTRUCTIONS',
    '<user_instructions', '<turn_aborted', '<task-notification', '<external_codex_apps', '<recommended_plugins',
    'This session is being continued from a previous conversation',
    'You are continuing a task from a previous context window',
    'Side conversation boundary.', 'Caveat: The messages below', '<system-reminder',
    '[Request interrupted by user',
)


def iter_lines(path, errors='ignore'):
    with open(path, errors=errors) as f:
        yield from f


@dataclass
class Session:
    sid: str                 # the tool's own id, full length
    tool: str                # claude | codex | opencode
    cwd: str = ''
    start: str = ''
    end: str = ''
    title: str = ''
    fork_of: str = ''        # parent session id when the tool says it was forked/continued from one
    fork_via: str = ''       # fork | resume | compact | continued
    rows: list = field(default_factory=list)   # (ts, role, text_raw)
    files: dict = field(default_factory=dict)  # basename -> edit count
    source_key: str = ''     # what we stat for incremental builds
    source_sig: str = ''


def user_text(t):
    """Return the user's own words, or None if the message is injected context."""
    if not t:
        return None
    whole = t.strip()
    if whole.startswith('<skill>') and whole.endswith('</skill>'):
        return None
    if '## My request:' in t:
        t = t.split('## My request:', 1)[1]
    t = CONTEXT_BLOCKS.sub('', t).strip()
    if not t or t.startswith(SKIP_PREFIXES):
        return None
    return t


def one_line(t, n):
    t = re.sub(r'\s+', ' ', t).strip()
    return t[:n] + (' …' if len(t) > n else '')


def first_line(t, n=OUTLINE_CHARS):
    for ln in t.splitlines():
        ln = ln.strip()
        if ln:
            return one_line(ln, n)
    return ''


ARG_KEYS = ('file_path', 'filePath', 'path', 'command', 'cmd', 'pattern', 'url', 'query',
            'description', 'prompt', 'skill', 'action', 'text')
EDIT_TOOLS = {'Edit', 'Write', 'MultiEdit', 'NotebookEdit', 'edit', 'write', 'apply_patch', 'patch'}


def tool_line(name, inp):
    """One short line for a tool call: name + its main argument (redacted)."""
    arg = ''
    if isinstance(inp, dict):
        for k in ARG_KEYS:
            v = inp.get(k)
            if v:
                arg = v if isinstance(v, str) else ' '.join(map(str, v)) if isinstance(v, list) else str(v)
                break
    elif isinstance(inp, str):
        arg = inp
    if isinstance(arg, str) and arg.startswith('/') and name in EDIT_TOOLS | {'Read', 'read'}:
        arg = os.path.basename(arg)
    return one_line(f'{name} {redact(str(arg))}', TOOL_ARG_CHARS + len(name) + 1)


def to_lines(sess):
    """Session rows -> list of (n, ts16, role, text) with redaction applied."""
    out = []
    for ts, role, text in sess.rows:
        if role == 'T':
            line = text  # already redacted + shortened by tool_line
        else:
            line = one_line(redact(text), MAX_CHARS)
        if not line:
            continue
        out.append((len(out) + 1, (ts or '')[:16], role, line))
    return out


def outline_of(sess, lines):
    """First line of every user message, keyed to the line number it lives on."""
    res = []
    users = [r for r in sess.rows if r[1] == 'U']
    ui = 0
    for n, ts, role, _ in lines:
        if role == 'U':
            raw = users[ui][2] if ui < len(users) else ''
            ui += 1
            res.append({'n': n, 'ts': ts, 'text': first_line(redact(raw))})
    return res
