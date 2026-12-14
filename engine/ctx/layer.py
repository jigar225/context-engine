"""The clean layer on disk + incremental build.

layer/
  manifest.json                 version, build time, sources, counts, list of projects
  projects/<name>-<code>/       one folder per project (the unit Orka shares)
    project.json                {key, name, path}
    sessions.jsonl              one row per chat
    outline.jsonl               {sid, items:[{n, ts, text}]}
    text/<sid>.txt              "n<TAB>ts<TAB>U|A|T<TAB>text"  (redacted)
  index/fts.db                  SQLite FTS5 (BM25) over all projects. Local only, never shared.
  index/state.json              source signatures for incremental builds. Local only.

<code> is a short hash of the project path, so two folders both named "backend" stay apart.
"""
import collections
import fcntl
import hashlib
import json
import os
import re
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone

from .clean import iter_lines, outline_of, to_lines
from .sources import READERS

VERSION = '1'
HOME = os.environ.get('CTX_HOME', os.path.expanduser('~/.orka-context'))
LAYER = os.path.join(HOME, 'layer')
PROJECTS = os.path.join(LAYER, 'projects')
INDEX = os.path.join(LAYER, 'index')


def _safe(sid):
    return re.sub(r'[^A-Za-z0-9_.-]', '_', sid)


def project_key(path):
    name = re.sub(r'[^a-z0-9]+', '-', os.path.basename(path or 'no-project').lower()).strip('-') or 'project'
    return f'{name}-{hashlib.md5((path or "").encode()).hexdigest()[:4]}'


def text_path(sid, key):
    return os.path.join(PROJECTS, key, 'text', _safe(sid) + '.txt')


def _write_atomic(path, data):
    tmp = path + '.tmp'
    with open(tmp, 'w') as f:
        f.write(data)
    os.replace(tmp, path)


@contextmanager
def _lock():
    os.makedirs(INDEX, exist_ok=True)
    with open(os.path.join(LAYER, '.lock'), 'w') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


# ---------- projects ----------
_root_cache = {}


def project_root(path):
    """The git root above a folder (or the folder itself). Works even if the folder is gone."""
    path = os.path.normpath(os.path.expanduser(path or '')) if path else ''
    if not path:
        return ''
    if path in _root_cache:
        return _root_cache[path]
    p = path
    home = os.path.expanduser('~')
    root = path
    while p and p != '/' and p != home:
        if os.path.exists(os.path.join(p, '.git')):
            root = p
            break
        p = os.path.dirname(p)
    _root_cache[path] = root
    return root


# ---------- load / save ----------
def _project_dirs():
    if not os.path.isdir(PROJECTS):
        return []
    return sorted(d for d in os.listdir(PROJECTS)
                  if not d.startswith('.') and os.path.isdir(os.path.join(PROJECTS, d)))


def _load_jsonl(name):
    for key in _project_dirs():
        p = os.path.join(PROJECTS, key, name)
        if os.path.exists(p):
            for line in iter_lines(p):
                if line.strip():
                    yield json.loads(line)


def load_sessions():
    return {r['sid']: r for r in _load_jsonl('sessions.jsonl')}


def load_outline():
    return {r['sid']: r['items'] for r in _load_jsonl('outline.jsonl')}


def read_text(sid, key):
    rows = []
    p = text_path(sid, key)
    if not os.path.exists(p):
        return rows
    for line in iter_lines(p):
        n, ts, r, t = line.rstrip('\n').split('\t', 3)
        rows.append((int(n), ts, r, t))
    return rows


def _db():
    c = sqlite3.connect(os.path.join(INDEX, 'fts.db'))
    c.execute("create virtual table if not exists lines using fts5("
              "text, sid unindexed, n unindexed, ts unindexed, role unindexed, project unindexed, "
              "tokenize='porter unicode61')")
    # one row per exchange: a user message plus everything until the next one (user + AI words only)
    c.execute("create virtual table if not exists ex using fts5("
              "text, sid unindexed, a unindexed, b unindexed, ts unindexed, project unindexed, "
              "tokenize='porter unicode61')")
    return c


def exchanges(lines):
    """Group numbered lines into exchanges: (first line, last line, time, user+AI text). Tool lines are left out
    of the text (they still count for the line range), so commands don't compete with what people said."""
    out, cur = [], []
    for row in lines:
        if row[2] == 'U' and cur:
            out.append(cur)
            cur = []
        cur.append(row)
    if cur:
        out.append(cur)
    return [(e[0][0], e[-1][0], e[0][1], ' '.join(t for _, _, r, t in e if r != 'T')) for e in out]


def _index(db, sid, lines, proj):
    db.execute('delete from lines where sid=?', (sid,))
    db.execute('delete from ex where sid=?', (sid,))
    db.executemany('insert into lines(text, sid, n, ts, role, project) values (?,?,?,?,?,?)',
                   [(t, sid, n, ts, r, proj) for n, ts, r, t in lines])
    db.executemany('insert into ex(text, sid, a, b, ts, project) values (?,?,?,?,?,?)',
                   [(t, sid, a, b, ts, proj) for a, b, ts, t in exchanges(lines)])


# ---------- duplicates ----------
def _norm_first(t):
    t = re.sub(r'<[^>]+>', '', t or '')
    t = re.sub(r'\W+', ' ', t.lower()).strip()
    return t[:80]


def group_duplicates(sessions):
    """Same project + (same opening message, or same full user text) => one dup_group.
    Very short openings ("hi", "continue") are too common to mean anything, so they need the full-text match."""
    parent = {}

    def find(x):
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    keys = collections.defaultdict(list)
    for s in sessions.values():
        nf = _norm_first(s.get('first_user_msg'))
        if len(nf) >= 25:
            keys[('first', s['project'], nf)].append(s['sid'])
        keys[('fp', s['project'], s.get('_fp', ''))].append(s['sid'])
    for k, members in keys.items():
        if not k[2]:
            continue
        for m in members[1:]:
            union(members[0], m)
    sizes = collections.Counter(find(sid) for sid in sessions)
    for sid, s in sessions.items():
        r = find(sid)
        s['dup_group'] = ('G' + hashlib.md5(r.encode()).hexdigest()[:6]) if sizes[r] > 1 else None
    return sessions


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def _write_projects(rows, outline):
    """Write each project's own files, and delete anything that no longer belongs (old or moved chats)."""
    by_key = collections.defaultdict(list)
    for r in rows:
        by_key[r['project_key']].append(r)
    for key, rs in by_key.items():
        d = os.path.join(PROJECTS, key)
        os.makedirs(os.path.join(d, 'text'), exist_ok=True)
        _write_atomic(os.path.join(d, 'project.json'),
                      json.dumps({'key': key, 'name': rs[0]['project_name'], 'path': rs[0]['project']}, indent=1))
        _write_atomic(os.path.join(d, 'sessions.jsonl'), ''.join(json.dumps(r) + '\n' for r in rs))
        _write_atomic(os.path.join(d, 'outline.jsonl'),
                      ''.join(json.dumps({'sid': r['sid'], 'items': outline.get(r['sid'], [])}) + '\n' for r in rs))
        keep = {_safe(r['sid']) + '.txt' for r in rs}
        for f in os.listdir(os.path.join(d, 'text')):
            if f.endswith('.txt') and f not in keep:
                _remove(os.path.join(d, 'text', f))
    for key in _project_dirs():
        if key not in by_key:      # project has no chats left
            d = os.path.join(PROJECTS, key)
            for root, dirs, files in os.walk(d, topdown=False):
                for f in files:
                    _remove(os.path.join(root, f))
                for x in dirs:
                    os.rmdir(os.path.join(root, x))
            os.rmdir(d)


# ---------- build ----------
def build(sources=('claude', 'codex', 'opencode'), since=None, quiet=False, full=False):
    t0 = time.time()
    with _lock():
        os.makedirs(PROJECTS, exist_ok=True)
        state_p = os.path.join(INDEX, 'state.json')
        state = json.load(open(state_p)) if (os.path.exists(state_p) and not full) else {}
        sessions = load_sessions() if not full else {}
        outline = load_outline() if not full else {}
        db = _db()
        if not full and db.execute('select 1 from lines limit 1').fetchone() and \
                not db.execute('select 1 from ex limit 1').fetchone():
            full, state, sessions, outline = True, {}, {}, {}   # layer from before exchanges: rebuild once
        if full:
            db.execute('delete from lines')
            db.execute('delete from ex')
        stats = collections.Counter()
        scanned = {}
        for name in sources:
            reader = READERS[name]
            found = reader.scan()
            scanned[name] = len(found)
            for key, sig in found.items():
                if state.get(key, {}).get('sig') == sig:
                    stats['unchanged'] += 1
                    continue
                try:
                    loaded = reader.load(key)
                except Exception as ex:  # one broken file must not stop the build
                    stats['errors'] += 1
                    if not quiet:
                        print(f'  skip {key}: {ex}')
                    state[key] = {'sig': sig, 'sids': []}
                    continue
                sids = []
                skipped_by_since = False
                for s in loaded:
                    if since and s.end and s.end < since:
                        skipped_by_since = True
                        continue
                    lines = to_lines(s)
                    users = [l for l in lines if l[2] == 'U']
                    if not users or len(users) == len(lines):  # nothing typed, or the AI never replied
                        stats['empty'] += 1
                        if s.sid in sessions:   # it may have had content before
                            _remove(text_path(s.sid, sessions[s.sid]['project_key']))
                            sessions.pop(s.sid, None)
                            outline.pop(s.sid, None)
                            db.execute('delete from lines where sid=?', (s.sid,))
                            db.execute('delete from ex where sid=?', (s.sid,))
                            stats['updated'] += 1
                        continue
                    proj = project_root(s.cwd)
                    pkey = project_key(proj)
                    old = sessions.get(s.sid)
                    if old and old.get('project_key') != pkey:   # chat moved to another project
                        _remove(text_path(s.sid, old.get('project_key', '')))
                    os.makedirs(os.path.dirname(text_path(s.sid, pkey)), exist_ok=True)
                    _write_atomic(text_path(s.sid, pkey), ''.join(f'{n}\t{ts}\t{r}\t{t}\n' for n, ts, r, t in lines))
                    ol = outline_of(s, lines)
                    outline[s.sid] = ol
                    is_new = s.sid not in sessions
                    sessions[s.sid] = dict(
                        sid=s.sid, tool=s.tool, project=proj, project_name=os.path.basename(proj), project_key=pkey,
                        cwd=s.cwd, start=s.start[:19], end=s.end[:19], title=s.title,
                        dup_group=None, fork_of=s.fork_of or None, fork_via=s.fork_via or None,
                        files_touched=[f for f, _ in sorted(s.files.items(), key=lambda x: -x[1])[:10]],
                        first_user_msg=ol[0]['text'] if ol else '', last_user_msg=ol[-1]['text'] if ol else '',
                        n_user=len(users), lines=len(lines),
                        _fp=hashlib.md5(' '.join(t for _, _, r, t in users).encode()).hexdigest()[:12])
                    _index(db, s.sid, lines, proj)
                    stats['new' if is_new else 'updated'] += 1
                    sids.append(s.sid)
                if not skipped_by_since:  # so a later full build still picks it up
                    state[key] = {'sig': sig, 'sids': sids}
        db.commit()
        db.close()
        changed = stats['new'] + stats['updated']
        if changed or full or not os.path.exists(os.path.join(LAYER, 'manifest.json')):
            group_duplicates(sessions)
            rows = sorted(sessions.values(), key=lambda r: r['start'])
            _write_projects(rows, outline)
            by_tool = collections.Counter(r['tool'] for r in rows)
            manifest = dict(version=VERSION, built_at=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                            sources=list(sources), sessions=len(rows), by_tool=dict(by_tool),
                            projects=len({r['project'] for r in rows}),
                            project_list=sorted({r['project_key'] for r in rows}),
                            dup_groups=len({r['dup_group'] for r in rows if r['dup_group']}),
                            forks=sum(1 for r in rows if r['fork_of']),
                            lines=sum(r['lines'] for r in rows))
            _write_atomic(os.path.join(LAYER, 'manifest.json'), json.dumps(manifest, indent=1))
        _write_atomic(state_p, json.dumps(state))
    stats['ms'] = int((time.time() - t0) * 1000)
    stats['scanned'] = scanned
    return stats
