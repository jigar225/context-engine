"""ctx: find what was done in past AI chats.

  ctx build   [--source claude,codex,opencode] [--since T] [--full]
  ctx outline [--project P] [--before T] [--limit N]
  ctx list    [--project P] [--limit N]   recent chats, last used first, and how the newest ended
  ctx search  [--project P] "query" [--session SID] [--before T] [--k N] [--words]
  ctx ask     [--project P] "question" ["question" ...]   2-4 of your own questions, best 8 each (user + AI words)
  ctx read    SID [START END] [--only UA]   no START: the end of the chat
  ctx quote   SID N "exact text"
  ctx stats
  ctx mcp     agent tools search_past_chats, list_past_chats, read_past_chat (MCP over stdio)
  ctx usage   [--since T] [--run TAG] [--sessions]   how ctx was used: calls, chars, ~tokens, time

--project defaults to the git project of the current folder. Use a folder path, a project
name, or "all". Search goes by meaning if the local model is installed (engine/model.sh), else by
words; --words forces words, best for exact names and error text. Every query first picks up new or changed chats (takes well under a second).

Environment (for benchmarks):
  CTX_BEFORE=2026-12-01   hide chats and lines after this time (default for --before)
  CTX_RUN=tag             label written into every log line, to group one benchmark run
  CTX_PROJECT=/path       treat this as the project (for runs inside a copy of a project folder)
  CTX_NO_REFRESH=1        don't pick up new chats before a query
  CTX_WORDS_ONLY=1        ignore the local model, search by words (how it worked before 2026-12-11)
"""
import argparse
import collections
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone

from . import layer, meaning
from .query import Ctx


LOG_VERSION = 2


def _agent():
    """Which agent called ctx, and which of its chats. Falls back to walking up the process tree."""
    env = os.environ
    if env.get('CLAUDE_CODE_SESSION_ID') or env.get('CLAUDECODE'):
        return 'claude', env.get('CLAUDE_CODE_SESSION_ID')
    for k in ('CODEX_THREAD_ID', 'CODEX_SESSION_ID'):
        if env.get(k):
            return 'codex', env[k]
    if env.get('OPENCODE'):
        agent = 'opencode'
    else:
        agent = None
    # no session id from the agent: use the agent's process id, stable for one running chat window
    pid = os.getppid()
    for _ in range(8):
        try:
            out = subprocess.run(['ps', '-o', 'ppid=,comm=', '-p', str(pid)], capture_output=True,
                                 text=True, timeout=1).stdout.strip()
        except Exception:
            break
        if not out:
            break
        ppid, comm = out.split(None, 1)
        name = os.path.basename(comm).lower()
        for tool in ('opencode', 'codex', 'claude'):
            if tool in name:
                return agent or tool, f'pid:{pid}'
        pid = int(ppid)
        if pid <= 1:
            break
    return agent or 'terminal', None


def _log(rec):
    try:
        os.makedirs(layer.HOME, exist_ok=True)
        with open(os.path.join(layer.HOME, 'log.jsonl'), 'a') as f:
            f.write(json.dumps(rec) + '\n')
    except OSError:
        pass


def _usage(since=None, run=None, per_session=False):
    p = os.path.join(layer.HOME, 'log.jsonl')
    if not os.path.exists(p):
        return 'no log yet'
    rows = []
    with open(p) as f:
        for line in f:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get('v') != LOG_VERSION or r.get('cmd') in ('build', 'stats', 'usage'):
                continue
            if since and r['at'] < since:
                continue
            if run and r.get('run') != run:
                continue
            rows.append(r)
    if not rows:
        return 'no ctx calls logged for that filter'
    by_sess = collections.defaultdict(list)
    for r in rows:
        by_sess[(r['agent'], r.get('session') or 'none')].append(r)
    calls = [len(v) for v in by_sess.values()]
    chars = [sum(x['chars'] for x in v) for v in by_sess.values()]
    ms = sorted(r['ms'] for r in rows)
    by_cmd = collections.Counter(r['cmd'] for r in rows)
    out = [f'{len(rows)} calls in {len(by_sess)} chats ({rows[0]["at"][:16]} .. {rows[-1]["at"][:16]})',
           f'per chat: {sum(calls) / len(calls):.1f} calls, {sum(chars) / len(chars):,.0f} chars '
           f'(~{sum(chars) / len(chars) / 4:,.0f} tokens) on average; most: {max(calls)} calls, {max(chars):,} chars',
           f'time per call: median {ms[len(ms) // 2]} ms, slowest {ms[-1]} ms',
           'by command: ' + ', '.join(f'{k} {v}' for k, v in by_cmd.most_common()),
           'by agent: ' + ', '.join(f'{k} {v}' for k, v in collections.Counter(r['agent'] for r in rows).most_common()),
           f'empty results: {sum(1 for r in rows if not r.get("found"))} of {len(rows)}']
    if per_session:
        out.append('')
        for (agent, sess), v in sorted(by_sess.items(), key=lambda kv: kv[1][0]['at']):
            out.append(f'{v[0]["at"][:16]} {agent:8} {sess[:14]:14} {v[0].get("project_name") or "":18} '
                       f'{len(v):3} calls {sum(x["chars"] for x in v):8,} chars  ' + ' > '.join(x['cmd'] for x in v))
    return '\n'.join(out)


def _refresh():
    if os.environ.get('CTX_NO_REFRESH'):
        return
    layer.build(quiet=True)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    ap = argparse.ArgumentParser(prog='ctx', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)

    b = sub.add_parser('build')
    b.add_argument('--source', default='claude,codex,opencode')
    b.add_argument('--since')
    b.add_argument('--full', action='store_true', help='rebuild everything from scratch')

    for name in ('outline', 'list', 'search', 'ask'):
        p = sub.add_parser(name)
        p.add_argument('--project')
        p.add_argument('--before', default=os.environ.get('CTX_BEFORE'))
        p.add_argument('--exclude', action='append')
        if name in ('outline', 'list'):
            p.add_argument('--limit', type=int, default=5 if name == 'list' else 40)
        elif name == 'ask':
            p.add_argument('questions', nargs='+')
        else:
            p.add_argument('query', nargs='+')
            p.add_argument('--session')
            p.add_argument('--k', type=int, help='how many results (default 20 by meaning, 5 by words)')
            p.add_argument('--words', action='store_true', help='match exact words instead of meaning')

    br = sub.add_parser('brief', help='3 lines: how many past chats, recent topics (for AGENTS.md or a session start)')
    br.add_argument('--project')
    br.add_argument('--before', default=os.environ.get('CTX_BEFORE'))
    br.add_argument('--recent', type=int, default=5)
    br.add_argument('--tool', action='store_true', help='text for agents that have the native tool (ctx mcp)')

    r = sub.add_parser('read')
    r.add_argument('sid'); r.add_argument('start', nargs='?'); r.add_argument('end', nargs='?')
    r.add_argument('--only', help='roles to show, e.g. UA = user + AI, no tool lines')
    q = sub.add_parser('quote')
    q.add_argument('sid'); q.add_argument('n'); q.add_argument('text', nargs='+')
    sub.add_parser('stats')
    sub.add_parser('mcp')
    u = sub.add_parser('usage')
    u.add_argument('--since')
    u.add_argument('--run')
    u.add_argument('--sessions', action='store_true', help='one line per chat')

    a = ap.parse_args(argv)
    if a.cmd == 'mcp':
        from .mcp import serve
        return serve()
    t0 = time.time()
    refresh_ms = 0
    error = None
    try:
        if a.cmd == 'build':
            st = layer.build(sources=tuple(a.source.split(',')), since=a.since, full=a.full)
            m = json.load(open(os.path.join(layer.LAYER, 'manifest.json')))
            out = (f'build: {st["new"]} new, {st["updated"]} updated, {st["unchanged"]} unchanged, '
                   f'{st["empty"]} empty, {st["errors"]} errors in {st["ms"]} ms\n'
                   f'scanned: {st["scanned"]}\n'
                   f'layer: {m["sessions"]} sessions {m["by_tool"]}, {m["projects"]} projects, '
                   f'{m["dup_groups"]} dup groups, {m["forks"]} forks, {m["lines"]} lines\n'
                   f'at: {layer.LAYER}')
            if meaning.available():
                m0 = time.time()
                new = meaning.prepare()
                out += ('\nmeaning: already being prepared by another process' if new is None else
                        f'\nmeaning: {new} messages prepared in {time.time() - m0:.0f} s')
        elif a.cmd == 'stats':
            out = open(os.path.join(layer.LAYER, 'manifest.json')).read()
        elif a.cmd == 'usage':
            print(_usage(a.since, a.run, a.sessions))
            return
        else:
            r0 = time.time()
            _refresh()
            refresh_ms = int((time.time() - r0) * 1000)
            q = Ctx(getattr(a, 'project', None), getattr(a, 'before', None) or os.environ.get('CTX_BEFORE'),
                    getattr(a, 'exclude', None))
            if a.cmd == 'outline':
                out = q.outline(limit=a.limit)
            elif a.cmd == 'list':
                out = q.recent(limit=a.limit)
            elif a.cmd == 'brief':
                out = q.brief(recent=a.recent, tool=a.tool)
            elif a.cmd == 'search':
                out = q.search(' '.join(a.query), session=a.session, k=a.k, words=a.words)
            elif a.cmd == 'ask':
                out = q.ask(a.questions)
            elif a.cmd == 'read':
                out = (q.read(a.sid, a.start, a.end or int(a.start) + 40, only=a.only) if a.start
                       else q.tail(a.sid, only=a.only or 'UA'))
            else:
                out = q.quote(a.sid, a.n, ' '.join(a.text))
    except SystemExit as ex:          # e.g. "session not found"
        out, error = str(ex), str(ex)
    except Exception as ex:
        out, error = f'ctx error: {ex}', repr(ex)
    print(out)
    agent, session = _agent()
    proj = None
    if a.cmd in ('outline', 'list', 'search', 'brief', 'ask'):
        try:
            proj = Ctx(a.project).project_filter()[1]
        except Exception:
            pass
    body = [l for l in out.splitlines() if l and not l.startswith('#')]
    found = not (error or out.startswith(('no hits', 'no past sessions', 'not found', 'empty query')))
    _log({'v': LOG_VERSION, 'at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
          'run': os.environ.get('CTX_RUN'), 'agent': agent, 'session': session,
          'cwd': os.getcwd(), 'project': proj, 'project_name': os.path.basename(proj.rstrip('/')) if proj else None,
          'cmd': a.cmd, 'args': argv[1:], 'before': getattr(a, 'before', None) or os.environ.get('CTX_BEFORE'),
          'chars': len(out), 'tokens_est': len(out) // 4, 'lines': len(body), 'found': found,
          'ms': int((time.time() - t0) * 1000), 'refresh_ms': refresh_ms, 'error': error})
    if error:
        sys.exit(1)


if __name__ == '__main__':
    main()
