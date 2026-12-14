"""Codex: ~/.codex/sessions/YYYY/MM/DD/rollout-<time>-<thread>[_<page>].jsonl

A long Codex chat can be split over several files with the same thread id: we merge them.
Reviewer sub-agents (thread_source guardian_review / source subagent) are skipped.
"""
import glob
import json
import os
import re

from ..clean import iter_lines, Session, tool_line, user_text

ROOT = os.environ.get('CTX_CODEX_DIR', os.path.expanduser('~/.codex/sessions'))
NAME = re.compile(r'rollout-[0-9T:-]+?-([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})')
PATCH_FILE = re.compile(r'\*\*\* (?:Update|Add) File: (\S+)')


def _files():
    groups = {}
    for f in glob.glob(os.path.join(ROOT, '**', '*.jsonl'), recursive=True):
        m = NAME.search(os.path.basename(f))
        if m:
            groups.setdefault(m.group(1), []).append(f)
    return groups


def scan():
    out = {}
    for tid, files in _files().items():
        sig = []
        for f in sorted(files):
            try:
                st = os.stat(f)
            except OSError:
                continue
            sig.append(f'{st.st_mtime_ns}:{st.st_size}')
        out['codex:' + tid] = '|'.join(sig)
    return out


def _texts(content, kind):
    return [c.get('text', '') for c in content or [] if isinstance(c, dict) and c.get('type') == kind]


def load(key):
    tid = key.split(':', 1)[1]
    files = _files().get(tid, [])
    events = []
    meta = {}
    for f in files:
        for line in iter_lines(f):
            try:
                e = json.loads(line)
            except Exception:
                continue
            if e.get('type') == 'session_meta' and not meta:
                meta = e.get('payload') or {}
            events.append(e)
    src = str(meta.get('source', ''))
    if meta.get('thread_source') == 'guardian_review' or 'subagent' in src:
        return []
    events.sort(key=lambda e: (int(e.get('ordinal') or 0), e.get('timestamp') or ''))
    s = Session(sid=meta.get('id') or tid, tool='codex', cwd=meta.get('cwd') or '', source_key=key)
    hb = meta.get('history_base') or {}
    if isinstance(hb, dict) and hb.get('thread_id') and hb['thread_id'] != s.sid:
        s.fork_of, s.fork_via = hb['thread_id'], 'fork'
    seen = set()
    for e in events:
        if e.get('type') != 'response_item':
            continue
        p = e.get('payload') or {}
        pid = p.get('id')
        if pid and pid in seen:   # pages can overlap
            continue
        seen.add(pid)
        ts = e.get('timestamp') or ''
        kind = p.get('type')
        rows = []
        if kind == 'message' and p.get('role') == 'user':
            for x in _texts(p.get('content'), 'input_text'):
                u = user_text(x)
                if u:
                    rows.append((ts, 'U', u))
        elif kind == 'message' and p.get('role') == 'assistant':
            for x in _texts(p.get('content'), 'output_text'):
                if x.strip():
                    rows.append((ts, 'A', x))
        elif kind in ('function_call', 'custom_tool_call', 'local_shell_call'):
            name = p.get('name') or kind
            raw = p.get('arguments') if kind == 'function_call' else p.get('input') or p.get('action')
            inp = raw
            if isinstance(raw, str):
                try:
                    inp = json.loads(raw)
                except Exception:
                    inp = raw
            rows.append((ts, 'T', tool_line(name, inp)))
            for fn in PATCH_FILE.findall(raw if isinstance(raw, str) else json.dumps(raw)):
                b = os.path.basename(fn)
                s.files[b] = s.files.get(b, 0) + 1
        if rows:
            s.start = s.start or ts
            s.end = ts
            s.rows += rows
    return [s]
