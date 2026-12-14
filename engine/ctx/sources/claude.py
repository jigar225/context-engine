"""Claude Code: ~/.claude/projects/<folder>/<sid>.jsonl (subagent files in sub-folders are skipped)."""
import glob
import json
import os

from ..clean import iter_lines, EDIT_TOOLS, Session, tool_line, user_text

ROOT = os.environ.get('CTX_CLAUDE_DIR', os.path.expanduser('~/.claude/projects'))


def scan():
    out = {}
    for f in glob.glob(os.path.join(ROOT, '*', '*.jsonl')):
        try:
            st = os.stat(f)
        except OSError:
            continue
        out[f] = f'{st.st_mtime_ns}:{st.st_size}'
    return out


def load(path):
    sid = os.path.basename(path)[:-6]
    s = Session(sid=sid, tool='claude', source_key=path)
    relocated = ''
    for line in iter_lines(path):
        try:
            e = json.loads(line)
        except Exception:
            continue
        if not isinstance(e, dict):
            continue
        t = e.get('type')
        ts = e.get('timestamp') or ''
        if t == 'custom-title' and e.get('customTitle'):
            s.title = e['customTitle']
        elif t == 'derived-from' and not s.fork_of:
            # fork/resume/compact = this chat carries an earlier chat's content.
            # launch/clear = a fresh chat that was only started from another one: not a copy.
            for d in e.get('sessions') or []:
                if isinstance(d, dict) and d.get('id') and d.get('id') != sid \
                        and d.get('via') in ('fork', 'resume', 'compact'):
                    s.fork_of, s.fork_via = d['id'], d['via']
                    break
        elif t == 'relocated' and e.get('relocatedCwd'):
            relocated = e['relocatedCwd']
        if t not in ('user', 'assistant'):
            continue
        if e.get('isSidechain') or e.get('isMeta') or e.get('isCompactSummary') or e.get('isApiErrorMessage'):
            continue
        if ts:
            s.start = s.start or ts
            s.end = ts
        if e.get('cwd') and not s.cwd:
            s.cwd = e['cwd']
        # a "continued" chat carries copied entries from the chat it came from
        other = e.get('sessionId')
        if other and other != sid and not s.fork_of:
            s.fork_of, s.fork_via = other, 'continued'
        c = (e.get('message') or {}).get('content')
        if t == 'user':
            texts = [c] if isinstance(c, str) else [
                b.get('text', '') for b in (c or []) if isinstance(b, dict) and b.get('type') == 'text']
            for x in texts:
                u = user_text(x)
                if u:
                    s.rows.append((ts, 'U', u))
        elif isinstance(c, list):
            for b in c:
                if not isinstance(b, dict):
                    continue
                if b.get('type') == 'text' and (b.get('text') or '').strip():
                    s.rows.append((ts, 'A', b['text']))
                elif b.get('type') == 'tool_use':
                    name, inp = b.get('name') or '?', b.get('input') or {}
                    s.rows.append((ts, 'T', tool_line(name, inp)))
                    if name in EDIT_TOOLS and isinstance(inp, dict) and inp.get('file_path'):
                        fn = os.path.basename(inp['file_path'])
                        s.files[fn] = s.files.get(fn, 0) + 1
    if relocated:
        s.cwd = relocated
    if not s.cwd:
        # fall back to the folder name Claude used (lossy: '-' could be '/' or ' ')
        s.cwd = os.path.basename(os.path.dirname(path)).replace('-', '/')
    return [s]
