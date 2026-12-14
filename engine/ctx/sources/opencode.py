"""OpenCode: ~/.local/share/opencode/opencode.db (SQLite, read-only).

Only session/message/part tables are read. Child sessions (parent_id set) are sub-agents: skipped.
"""
import json
import os
import sqlite3
from datetime import datetime, timezone

from ..clean import EDIT_TOOLS, Session, tool_line, user_text

DB = os.environ.get('CTX_OPENCODE_DB', os.path.expanduser('~/.local/share/opencode/opencode.db'))


def _conn():
    return sqlite3.connect(f'file:{DB}?mode=ro', uri=True, timeout=5)


def _iso(ms):
    try:
        return datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')
    except Exception:
        return ''


def scan():
    if not os.path.exists(DB):
        return {}
    try:
        with _conn() as c:
            rows = c.execute('select id, time_updated from session where parent_id is null').fetchall()
    except sqlite3.Error:
        return {}
    return {'opencode:' + sid: str(tu) for sid, tu in rows}


def load(key):
    sid = key.split(':', 1)[1]
    with _conn() as c:
        row = c.execute('select directory, title from session where id=?', (sid,)).fetchone()
        if not row:
            return []
        s = Session(sid=sid, tool='opencode', cwd=row[0] or '', title=row[1] or '', source_key=key)
        msgs = c.execute('select id, time_created, data from message where session_id=? order by time_created, id',
                         (sid,)).fetchall()
        parts = {}
        for mid, tc, data in c.execute(
                'select message_id, time_created, data from part where session_id=? order by time_created, id', (sid,)):
            parts.setdefault(mid, []).append(data)
    for mid, tc, data in msgs:
        try:
            role = json.loads(data).get('role')
        except Exception:
            continue
        ts = _iso(tc)
        for pd in parts.get(mid, []):
            try:
                p = json.loads(pd)
            except Exception:
                continue
            kind = p.get('type')
            if kind == 'text' and not p.get('synthetic') and (p.get('text') or '').strip():
                if role == 'user':
                    u = user_text(p['text'])
                    if u:
                        s.rows.append((ts, 'U', u))
                else:
                    s.rows.append((ts, 'A', p['text']))
            elif kind == 'tool' and role == 'assistant':
                st = p.get('state') or {}
                name = p.get('tool') or '?'
                inp = st.get('input') or {}
                s.rows.append((ts, 'T', tool_line(name, inp)))
                fp = inp.get('filePath') if isinstance(inp, dict) else None
                if name in EDIT_TOOLS and fp:
                    b = os.path.basename(fp)
                    s.files[b] = s.files.get(b, 0) + 1
        if s.rows:
            s.start = s.start or s.rows[0][0]
            s.end = s.rows[-1][0]
    return [s]
