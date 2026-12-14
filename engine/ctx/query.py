"""list / outline / search / read / quote over the layer."""
import os
import re

from . import layer, meaning

READ_MAX = 120     # lines per read call
READ_CHARS = 12000 # characters per read call
NEAR = 15          # quote must be within ±NEAR lines of the cited line
TAIL_CHARS = 8000  # characters when reading the end of a chat

WHEN_TOOL = ('The `ctx_search_past_chats` tool searches them with your own questions about what people said, which the code '
             'cannot show.')   # a fact, not an order: the best version (2026-12-12) needed no rule line


class Ctx:
    def __init__(self, project=None, before=None, exclude=None):
        self.sessions = layer.load_sessions()
        self.before = _norm_time(before)
        self.exclude = set(x for x in (exclude or []) if x)
        for var in ('CLAUDE_CODE_SESSION_ID', 'CODEX_THREAD_ID', 'CODEX_SESSION_ID'):
            if os.environ.get(var):
                self.exclude.add(os.environ[var])   # never show the chat you're in right now
        self.project_arg = project
        self._prefix = self._prefix_len()

    # ---- ids ----
    def _prefix_len(self):
        sids = list(self.sessions)
        n = 8
        while n < 40 and len({s[:n] for s in sids}) < len(sids):
            n += 2
        return n

    def short(self, sid):
        return sid[:self._prefix]

    def resolve(self, sid):
        if sid in self.sessions:
            return sid
        hits = [s for s in self.sessions if s.startswith(sid)]
        if len(hits) == 1:
            return hits[0]
        raise SystemExit(f'session not found: {sid}' if not hits else f'ambiguous id {sid}: {len(hits)} matches')

    # ---- project filter ----
    def project_filter(self):
        p = self.project_arg
        if p == 'all':
            return lambda s: True, 'all projects'
        if not p:
            p = os.environ.get('CTX_PROJECT') or os.getcwd()   # CTX_PROJECT: when running in a copy of a project
        if '/' in p or p.startswith('~') or p == '.':
            root = layer.project_root(os.path.abspath(os.path.expanduser(p)))
            return (lambda s: s['project'] == root or s['project'].startswith(root.rstrip('/') + '/')), root
        return (lambda s: s['project_name'] == p), p

    def visible(self):
        keep, label = self.project_filter()
        out = []
        for s in self.sessions.values():
            if s['sid'] in self.exclude or not keep(s):
                continue
            if self.before and s['start'] and s['start'] > self.before:
                continue
            out.append(s)
        return sorted(out, key=lambda s: s['end']), label   # by last use, so a long chat used today comes last

    def _unique(self, ss):
        """Chats with the messages a more recently used copy doesn't already show. Only chats the tools' own markers
        call copies or forks of each other are compared, so two unrelated chats saying "done" both keep it.
        Returns ([(chat, its user messages not shown elsewhere)], number of chats that were only copies)."""
        parent = {}

        def find(x):
            while parent.setdefault(x, x) != x:
                x = parent[x]
            return x

        for s in ss:
            for other in (s['fork_of'], s['dup_group']):
                if other:
                    parent[find(s['sid'])] = find(other)
        outline, seen, out, copies = layer.load_outline(), set(), [], 0
        for s in reversed(ss):
            family = find(s['sid'])
            items = [it for it in outline.get(s['sid'], []) if not (self.before and it['ts'] and it['ts'] > self.before)]
            new = [it for it in items if (family, it['text']) not in seen]
            seen.update((family, it['text']) for it in items)
            if items and not new:
                copies += 1
                continue
            out.append((s, new))
        return out[::-1], copies

    @staticmethod
    def _how_to_read(sid='CHAT_ID'):
        if os.environ.get('CTX_TOOL'):          # called through the MCP server: name the tool, not the command
            return f'read_past_chat(chat_id="{sid}", start, end)'
        return f'`ctx read {sid} START END`'

    # ---- commands ----
    def recent(self, limit=5):
        """The chats used most recently, newest first, and how the newest one ended."""
        ss, label = self.visible()
        if not ss:
            return f'no past sessions for {label}'
        rows, copies = self._unique(ss)
        shown = rows[::-1][:max(1, int(limit))]
        out = [f'# {len(shown)} of {len(rows)} past chats for {label}, most recently used first. '
               f'Read one with {self._how_to_read()}.' + (f' {copies} copies of these chats are not repeated.' if copies else '')]
        for i, (s, items) in enumerate(shown):
            sid = self.short(s['sid'])
            title = f' | {s["title"][:60]}' if s.get('title') else ''
            out.append(f'## {sid} | {s["tool"]} | last used {s["end"][:16]} | {s["n_user"]} msgs{title}')
            out += [f'  L{it["n"]} {it["ts"][:10]}: {it["text"][:160]}' for it in items[-3:]]
            if i == 0:
                lines = [r for r in layer.read_text(s['sid'], s['project_key'])
                         if r[2] != 'T' and not (self.before and r[1] > self.before)]
                asked = next((r for r in reversed(lines) if r[2] == 'U'), None)
                reply = next((r for r in reversed(lines) if r[2] == 'A' and (not asked or r[0] > asked[0])), None)
                if asked:
                    out.append(f'  How it ended:\n  L{asked[0]} U: {asked[3][:600]}')
                    out.append(f'  L{reply[0]} A (end of reply): {reply[3][-1500:]}' if reply else '  (no reply to it)')
        return '\n'.join(out)

    def outline(self, limit=40):
        ss, label = self.visible()
        if not ss:
            return f'no past sessions for {label}'
        rows, copies = self._unique(ss)
        hidden = 0
        if limit and len(rows) > limit:
            hidden = len(rows) - limit
            rows = rows[-limit:]
        parts = [f'# {len(rows)} sessions for {label} (last used at the bottom)'
                 + (f'; {hidden} older not shown, use --limit 0' if hidden else '')
                 + (f'; {copies} copies not repeated' if copies else '')]
        for s, items in rows:
            tags = ''.join(f' {k}={v}' for k, v in (('dup', s['dup_group']),
                                                       ('fork_of', s['fork_of'] and self.short(s['fork_of']))) if v)
            title = f' | {s["title"][:60]}' if s.get('title') else ''
            parts.append(f'{self.short(s["sid"])} | {s["tool"]} | {s["start"][:16]} .. {s["end"][:16]} | '
                         f'{s["n_user"]} msgs{tags}{title}')
            parts += [f'  L{it["n"]}: {it["text"]}' for it in items]
        return '\n'.join(parts)

    def brief(self, recent=5, tool=False):
        """A few lines saying past chats exist and what they were about. Facts only, no orders.
        tool=True: the text tested with the native tool (`ctx mcp`): when to call it, and no topics."""
        ss, label = self.visible()
        if not ss:
            return ''
        outline = layer.load_outline()
        tools = sorted({s['tool'] for s in ss})
        topics = []
        for s in reversed(ss):
            t = s.get('title') or next((it['text'] for it in outline.get(s['sid'], [])), '') or s.get('first_user_msg', '')
            t = re.sub(r'\s+', ' ', t).strip()
            if t and t not in topics:
                topics.append(t[:70] + ('…' if len(t) > 70 else ''))
            if len(topics) >= recent:
                break
        name = os.path.basename(label.rstrip('/')) or label
        topics_line = '' if tool else 'Recent topics: ' + '; '.join(topics) + '.\n'
        return (f'Past AI chats for {name}: {len(ss)} chats ({", ".join(tools)}), '
                f'{min(x["start"] for x in ss)[:10]} to {ss[-1]["end"][:10]}. They hold what the user said, decided, ran and '
                f'found, which files, git and notes may not.\n'
                + topics_line +
                f'Search them with `ctx search "words"`; try 2-3 phrasings if the first finds nothing clear.'
                + ('\n' + WHEN_TOOL if tool else ''))

    def search(self, query, session=None, k=None, words=False):
        """By meaning when the local model is installed, else (or with words=True) by words."""
        if not words and query.strip() and meaning.available():
            out = self._search_meaning(query, session, k or 20)
            if out is not None:
                return out
        return self._search_words(query, session, k or 5)

    def _search_meaning(self, query, session, k):
        """One line per hit (what the user typed), so many fit and the agent picks the right one itself.
        None when the past chats are not prepared yet."""
        allowed = {self.resolve(session)} if session else {s['sid'] for s in self.visible()[0]}
        if not allowed:
            return 'no past sessions here'
        db = layer._db()
        rows = [r for r in db.execute('select sid, a, b, ts, text from ex order by rowid')
                if r[0] in allowed and not (self.before and r[3] and r[3] > self.before)]
        order = meaning.rank(query, [r[4] for r in rows])
        if order is None:
            db.close()
            return None
        hits = {}                        # text -> [row, other chats with the same exchange (forks, copies)]
        for i in order:
            r = rows[i]
            if r[4] in hits:
                hits[r[4]][1].append(self.short(r[0]))
            elif len(hits) < k:
                hits[r[4]] = [r, []]
        out = [f'# {len(hits)} closest past messages by meaning, best first. The right one may be anywhere in the list; '
               f'open it with {self._how_to_read()}.']
        for (sid, a, b, ts, text), also in hits.values():
            said = next((t for n, _, r, t in layer.read_text(sid, self.sessions[sid]['project_key']) if n == int(a) and r == 'U'), text)
            out.append(f'{self.short(sid)}:{a}-{b} | {ts[:10]} | {" ".join(said.split())[:220]}'
                       + (f'  (also in {", ".join(also[:3])}{"…" if len(also) > 3 else ""})' if also else ''))
        db.close()
        return '\n'.join(out)

    def ask(self, questions, k=8):
        """The agent's own questions (2-4), each searched by meaning over what the user said and what the AI answered.
        Best k per question, merged in order, no repeats. Raw search: nothing is picked or summarised ahead of time.
        Tested best on 2026-12-12 (bench/big/notice/real_run.py, version ask3)."""
        qs = [' '.join(str(q).split()) for q in questions if str(q).strip()][:4]
        if not qs:
            return 'empty query'
        allowed = {s['sid'] for s in self.visible()[0]}
        if not allowed:
            return 'no past sessions here'
        orders = None
        if meaning.available():
            db = layer._db()
            rows = [r for r in db.execute('select sid, a, b, ts, text from ex order by rowid')
                    if r[0] in allowed and not (self.before and r[3] and r[3] > self.before)]
            db.close()
            orders = meaning.rank_many(qs, [r[4] for r in rows])
        if orders is None:                  # no model, or not prepared yet: words, a few per question
            return '\n\n'.join(f'# {q}\n' + self._search_words(q, k=3) for q in qs)
        picked, texts = [], set()
        for order in orders:
            n = 0
            for i in order:
                if n >= k:
                    break
                if rows[i][4] in texts:
                    continue
                texts.add(rows[i][4]); picked.append(rows[i]); n += 1
        cache, out = {}, [f'# {len(picked)} past messages that match your questions (what the user said | what the AI answered). '
                          f'Read more with {self._how_to_read()}.']
        for sid, a, b, ts, text in picked:
            if sid not in cache:
                cache[sid] = layer.read_text(sid, self.sessions[sid]['project_key'])
            part = [(r, t) for n, _, r, t in cache[sid] if int(a) <= n <= int(b)]
            said = next((t for r, t in part if r == 'U'), text)
            reply = next((t for r, t in part if r == 'A'), '')
            out.append(f'{self.short(sid)}:{a}-{b} | {ts[:10]} | user: {" ".join(said.split())[:220]} | AI: {" ".join(reply.split())[:120]}')
        return '\n'.join(out)

    def _search_words(self, query, session=None, k=5):
        """Best-matching exchanges (a user message + the AI's answer), each shown as numbered lines.
        Scored on user + AI words only; tool lines are shown for context but don't count."""
        words = re.findall(r'\w+', query.lower())
        if not words:
            return 'empty query'
        if session:
            allowed = {self.resolve(session)}
        else:
            allowed = {s['sid'] for s in self.visible()[0]}
        if not allowed:
            return 'no past sessions here'
        fts = ' OR '.join('"' + w.replace('"', '') + '"' for w in words)
        db = layer._db()
        rows = db.execute('select sid, a, b, ts, text from ex where ex match ? order by bm25(ex) limit 2000',
                          (fts,)).fetchall()
        n_ex = db.execute('select count(*) from ex').fetchone()[0] or 1
        common = {w for w in set(words)
                  if db.execute('select count(*) from ex where ex match ?', ('"' + w + '"',)).fetchone()[0] > n_ex / 4}
        db.close()
        hits, copies = [], {}
        for sid, a, b, ts, text in rows:
            if sid not in allowed or (self.before and ts and ts > self.before):
                continue
            key = text
            if key in copies:            # same exchange in a fork/copy of a chat: show once
                copies[key].append(self.short(sid))
                continue
            if len(hits) >= k:
                continue
            copies[key] = []
            hits.append((key, sid, int(a), int(b), ts, text))
        if not hits:
            return ('no hits. Try other words: synonyms, file or function names, error text, '
                    'or `ctx outline` to browse by topic.')
        out = []
        for key, sid, a, b, ts, text in hits:
            s = self.sessions[sid]
            rows = [r for r in layer.read_text(sid, s['project_key']) if a <= r[0] <= b and r[2] != 'T']
            shown = rows if len(rows) <= 4 else rows[:2] + rows[-2:]
            also = (f'  (also in {", ".join(copies[key][:3])}{"…" if len(copies[key]) > 3 else ""})'
                    if copies[key] else '')
            out.append(f'## {self.short(sid)}:{a}-{b} | {ts[:16]}{also}')
            out += [f'{self.short(sid)}:{n} | {r} | {t[:220]}' for n, _, r, t in shown]
        # weak match: few of the query's distinctive words appear in the best exchange
        rare = [w for w in dict.fromkeys(words) if w not in common and len(w) > 2] or list(dict.fromkeys(words))
        best = hits[0][5].lower()
        found = sum(1 for w in rare if w[:5] in best)
        if found * 2 < len(rare):
            out.append(f'# weak match ({found}/{len(rare)} of your distinctive words in the top result). '
                       'Try 2-3 other phrasings: synonyms, file or function names, error text.')
        return '\n'.join(out)

    def read(self, sid, start, end, only=None):
        """Lines START..END. Stops at READ_MAX lines or READ_CHARS characters, and says where to go on."""
        sid = self.resolve(sid)
        s = self.sessions[sid]
        start, end = int(start), min(int(end), s['lines'])
        roles = set(only.upper().replace(',', '')) if only else None
        out, used, last = [], 0, start - 1
        for n, ts, r, t in layer.read_text(sid, s['project_key']):
            if n < start or n > end:
                continue
            if roles and r not in roles:
                last = n
                continue
            line = f'{n}\t{ts}\t{r}\t{t}'
            if out and (len(out) >= READ_MAX or used + len(line) > READ_CHARS):  # always give at least one line
                break
            out.append(line)
            used += len(line) + 1
            last = n
        head = (f'# {self.short(sid)} | {s["tool"]} | {s["project_name"]} | lines {start}-{last} of {s["lines"]}'
                f' | format: line<TAB>time<TAB>U(user)/A(AI)/T(tool)<TAB>text'
                + (f' | only {"".join(sorted(roles))}' if roles else ' | add --only UA to skip tool lines'))
        if last < end:
            more = (f'read_past_chat(chat_id="{self.short(sid)}", start={last + 1}, end={end})' if os.environ.get('CTX_TOOL')
                    else f'ctx read {self.short(sid)} {last + 1} {end}')
            head += f'\n# stopped early to stay small; continue with: {more}'
        return '\n'.join([head] + out)

    def tail(self, sid, only='UA'):
        """The last lines of a chat that fit in TAIL_CHARS."""
        sid = self.resolve(sid)
        s = self.sessions[sid]
        roles = set((only or 'UAT').upper().replace(',', ''))
        out, used, first = [], 0, s['lines']
        for n, ts, r, t in reversed(layer.read_text(sid, s['project_key'])):
            if r not in roles or (self.before and ts > self.before):
                continue
            if out and used + len(t) > TAIL_CHARS:
                break
            if len(t) > TAIL_CHARS:
                t = '[start cut] ' + t[-TAIL_CHARS:]
            out.append(f'{n}\t{ts}\t{r}\t{t}')
            used += len(t)
            first = n
        head = (f'# {self.short(sid)} | {s["tool"]} | {s["project_name"]} | the end of the chat, from line {first} of {s["lines"]}'
                f' | format: line<TAB>time<TAB>U(user)/A(AI)/T(tool)<TAB>text')
        if first > 1:
            head += f'\n# earlier lines: {self._how_to_read(self.short(sid))}'
        return '\n'.join([head] + out[::-1])

    def quote(self, sid, n, text):
        sid = self.resolve(sid)
        n = int(n)
        q = _norm(text)
        if len(q.split()) < 3:
            return 'not found: quote too short (use at least 3 words)'
        rows = layer.read_text(sid, self.sessions[sid]['project_key'])
        near = [r for r in rows if abs(r[0] - n) <= NEAR]
        for r in sorted(near, key=lambda r: abs(r[0] - n)):
            if q in _norm(r[3]):
                return f'ok: {self.short(sid)}:{r[0]}'
        # a quote may run across two neighbouring lines
        for a, b in zip(near, near[1:]):
            if q in _norm(a[3] + ' ' + b[3]):
                return f'ok: {self.short(sid)}:{a[0]}-{b[0]}'
        for r in rows:
            if q in _norm(r[3]):
                return f'not found near line {n}; it is at {self.short(sid)}:{r[0]}'
        return 'not found'


def _norm(s):
    s = (s or '').replace('…', ' ').replace('’', "'").replace('“', '"').replace('”', '"')
    s = re.sub(r'\s+', ' ', s).strip().lower()
    return s.strip(' "\'`.')


def _norm_time(t):
    if not t:
        return None
    return t.replace(' ', 'T')[:19]
