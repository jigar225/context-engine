"""Small tests: cleaning, redaction, quote check, duplicate/fork grouping.
Run: cd engine && python3 -m unittest discover -s tests -v
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from ctx import clean, layer, mcp, meaning  # noqa: E402
from ctx.query import Ctx  # noqa: E402
from ctx.redact import redact  # noqa: E402
from ctx.sources import claude  # noqa: E402

FAKE_KEY = 'sk-' + 'A1b2C3d4E5f6G7h8I9j0K1l2'   # built at runtime so no real-looking key sits in the file


def entry(sid, typ, content, ts, **kw):
    e = {'type': typ, 'sessionId': sid, 'timestamp': ts, 'cwd': '/tmp/ctxproj',
         'message': {'role': typ, 'content': content}}
    e.update(kw)
    return json.dumps(e) + '\n'


class Cleaning(unittest.TestCase):
    def test_injected_context_dropped(self):
        self.assertIsNone(clean.user_text('<system-reminder>be nice</system-reminder>'))
        self.assertIsNone(clean.user_text('# AGENTS.md instructions for /x\n...'))
        self.assertIsNone(clean.user_text('This session is being continued from a previous conversation ...'))
        self.assertEqual(clean.user_text('<system-reminder>x</system-reminder> fix the login bug'), 'fix the login bug')

    def test_tool_line_short_and_basename(self):
        line = clean.tool_line('Edit', {'file_path': '/a/b/c/app.py', 'old_string': 'x'})
        self.assertEqual(line, 'Edit app.py')
        long = clean.tool_line('Bash', {'command': 'echo ' + 'x' * 500})
        self.assertLess(len(long), 140)

    def test_outline_is_first_line(self):
        s = clean.Session(sid='s', tool='claude', rows=[('2026-01-01T00:00:00Z', 'U', 'first line\nsecond line'),
                                                         ('2026-01-01T00:00:01Z', 'A', 'ok')])
        lines = clean.to_lines(s)
        self.assertEqual([l[2] for l in lines], ['U', 'A'])
        self.assertEqual(clean.outline_of(s, lines), [{'n': 1, 'ts': '2026-01-01T00:00', 'text': 'first line'}])


class Redaction(unittest.TestCase):
    def test_secrets_hidden(self):
        cases = [
            f'my key is {FAKE_KEY}',
            'export OPENAI_API_KEY=abc123def456ghi',
            'Authorization: Bearer abc.def.ghi123',
            '{"password": "hunter2hunter2"}',
            'curl https://user:s3cretpass@example.com/x',
            '-----BEGIN RSA PRIVATE KEY-----\nMIIEow\n-----END RSA PRIVATE KEY-----',
        ]
        for c in cases:
            out = redact(c)
            self.assertIn('[REDACTED]', out, c)
        self.assertNotIn(FAKE_KEY, redact(f'x {FAKE_KEY} y'))
        self.assertNotIn('hunter2hunter2', redact('{"password": "hunter2hunter2"}'))

    def test_prose_kept(self):
        for c in ['we hit the token budget again', 'reset your password from settings',
                  'see https://news.example.com/funding/byteask-raises-seed-round-2026']:
            self.assertEqual(redact(c), c)


class LayerTests(unittest.TestCase):
    """Builds a tiny layer from fake Claude chats in a temp folder."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        self.old = (layer.HOME, layer.LAYER, layer.PROJECTS, layer.INDEX, claude.ROOT)
        layer.HOME = t
        layer.LAYER = os.path.join(t, 'layer')
        layer.PROJECTS = os.path.join(layer.LAYER, 'projects')
        layer.INDEX = os.path.join(layer.LAYER, 'index')
        claude.ROOT = os.path.join(t, 'claude')
        pdir = os.path.join(claude.ROOT, '-tmp-ctxproj')
        os.makedirs(pdir)
        opening = 'please set up the payment webhook for stripe in the api'
        # A: original chat
        with open(os.path.join(pdir, 'aaaaaaaa-0000-0000-0000-000000000001.jsonl'), 'w') as f:
            f.write(entry('aaaaaaaa-0000-0000-0000-000000000001', 'user', opening, '2026-01-01T10:00:00Z'))
            f.write(entry('aaaaaaaa-0000-0000-0000-000000000001', 'assistant',
                          [{'type': 'text', 'text': 'We moved the signature check into middleware.'}],
                          '2026-01-01T10:01:00Z'))
            f.write(entry('aaaaaaaa-0000-0000-0000-000000000001', 'user', f'use this key {FAKE_KEY}',
                          '2026-01-01T10:02:00Z'))
        # B: same opening message, scheduled re-run -> same dup group
        with open(os.path.join(pdir, 'bbbbbbbb-0000-0000-0000-000000000002.jsonl'), 'w') as f:
            f.write(entry('bbbbbbbb-0000-0000-0000-000000000002', 'user', opening, '2026-01-02T10:00:00Z'))
            f.write(entry('bbbbbbbb-0000-0000-0000-000000000002', 'assistant', [{'type': 'text', 'text': 'done'}],
                          '2026-01-02T10:00:05Z'))
        # C: a fork of A
        with open(os.path.join(pdir, 'cccccccc-0000-0000-0000-000000000003.jsonl'), 'w') as f:
            f.write(json.dumps({'type': 'derived-from', 'sessionId': 'cccccccc-0000-0000-0000-000000000003',
                                'sessions': [{'type': 'claude_code_session',
                                              'id': 'aaaaaaaa-0000-0000-0000-000000000001', 'via': 'fork'}]}) + '\n')
            f.write(entry('cccccccc-0000-0000-0000-000000000003', 'user', 'now add retries to the webhook',
                          '2026-01-03T10:00:00Z'))
            f.write(entry('cccccccc-0000-0000-0000-000000000003', 'assistant', [{'type': 'text', 'text': 'done'}],
                          '2026-01-03T10:00:05Z'))
        # D: unrelated
        with open(os.path.join(pdir, 'dddddddd-0000-0000-0000-000000000004.jsonl'), 'w') as f:
            f.write(entry('dddddddd-0000-0000-0000-000000000004', 'user', 'write the landing page hero copy',
                          '2026-01-04T10:00:00Z'))
            f.write(entry('dddddddd-0000-0000-0000-000000000004', 'assistant', [{'type': 'text', 'text': 'done'}],
                          '2026-01-04T10:00:05Z'))
        os.environ.pop('CLAUDE_CODE_SESSION_ID', None)
        os.environ['CTX_WORDS_ONLY'] = '1'       # most tests must not depend on the optional model
        self.stats = layer.build(sources=('claude',), quiet=True)

    def tearDown(self):
        layer.HOME, layer.LAYER, layer.PROJECTS, layer.INDEX, claude.ROOT = self.old
        os.environ.pop('CTX_WORDS_ONLY', None)
        self.tmp.cleanup()

    def test_chat_without_reply_skipped(self):
        pdir = os.path.join(claude.ROOT, '-tmp-ctxproj')
        with open(os.path.join(pdir, 'eeeeeeee-0000-0000-0000-000000000005.jsonl'), 'w') as f:
            f.write(entry('eeeeeeee-0000-0000-0000-000000000005', 'user', 'hello there', '2026-01-05T10:00:00Z'))
        layer.build(sources=('claude',), quiet=True)
        self.assertNotIn('eeeeeeee-0000-0000-0000-000000000005', layer.load_sessions())

    def test_build_and_incremental(self):
        self.assertEqual(self.stats['new'], 4)
        again = layer.build(sources=('claude',), quiet=True)
        self.assertEqual(again['new'] + again['updated'], 0)
        self.assertEqual(again['unchanged'], 4)

    def test_no_secret_in_layer(self):
        for root, _, files in os.walk(layer.LAYER):
            for name in files:
                if name.endswith(('.txt', '.jsonl')):
                    with open(os.path.join(root, name)) as f:
                        self.assertNotIn(FAKE_KEY, f.read())

    def test_one_folder_per_project_and_no_leftovers(self):
        key = layer.project_key('/tmp/ctxproj')
        self.assertTrue(key.startswith('ctxproj-'))
        self.assertEqual(os.listdir(layer.PROJECTS), [key])
        open(os.path.join(layer.PROJECTS, '.DS_Store'), 'w').close()   # Finder leaves these around
        d = os.path.join(layer.PROJECTS, key)
        self.assertEqual(sorted(os.listdir(d)), ['outline.jsonl', 'project.json', 'sessions.jsonl', 'text'])
        self.assertEqual(len(os.listdir(os.path.join(d, 'text'))), 4)
        # a chat that loses its AI reply is dropped, and its text file goes with it
        sid = 'dddddddd-0000-0000-0000-000000000004'
        with open(os.path.join(claude.ROOT, '-tmp-ctxproj', sid + '.jsonl'), 'w') as f:
            f.write(entry(sid, 'user', 'write the landing page hero copy', '2026-01-04T10:00:00Z'))
        layer.build(sources=('claude',), quiet=True)
        self.assertEqual(len(os.listdir(os.path.join(d, 'text'))), 3)
        self.assertNotIn(sid, layer.load_sessions())

    def test_dup_and_fork(self):
        s = layer.load_sessions()
        a, b, c, d = (s[f'{x * 8}-0000-0000-0000-00000000000{i}'] for i, x in enumerate('abcd', 1))
        self.assertIsNotNone(a['dup_group'])
        self.assertEqual(a['dup_group'], b['dup_group'])
        self.assertIsNone(d['dup_group'])
        self.assertEqual(c['fork_of'], a['sid'])
        self.assertEqual(c['fork_via'], 'fork')

    def test_quote_check(self):
        q = Ctx(project='/tmp/ctxproj')
        sid = 'aaaaaaaa-0000-0000-0000-000000000001'
        self.assertTrue(q.quote(sid, 2, 'moved the signature check into middleware').startswith('ok'))
        self.assertTrue(q.quote('aaaaaaaa', 2, 'moved the signature check').startswith('ok'))  # short id works
        self.assertEqual(q.quote(sid, 2, 'we deleted the whole webhook'), 'not found')
        self.assertIn('too short', q.quote(sid, 2, 'middleware'))

    def test_search_outline_project_and_before(self):
        q = Ctx(project='/tmp/ctxproj')
        self.assertIn('aaaaaaaa:2', q.search('signature middleware'))
        q2 = Ctx(project='/tmp/ctxproj', before='2026-01-02')
        out = q2.outline()
        self.assertIn('aaaaaaaa', out)
        self.assertNotIn('dddddddd', out)
        self.assertEqual(Ctx(project='/tmp/other').outline(), 'no past sessions for /tmp/other')

    def test_exchanges_and_weak_hint(self):
        from ctx.layer import exchanges
        rows = [(1, 't', 'U', 'why does it crash'), (2, 't', 'T', 'cat x.py'), (3, 't', 'A', 'port clash'),
                (4, 't', 'U', 'ok fix it'), (5, 't', 'A', 'done')]
        ex = exchanges(rows)
        self.assertEqual([(a, b) for a, b, _, _ in ex], [(1, 3), (4, 5)])
        self.assertNotIn('cat x.py', ex[0][3])          # tool lines don't count for search
        q = Ctx(project='/tmp/ctxproj')
        out = q.search('signature middleware')
        self.assertIn('## aaaaaaaa:', out)
        self.assertNotIn('weak match', out)
        self.assertIn('weak match', q.search('signature zebra giraffe walrus'))

    def test_brief(self):
        b = Ctx(project='/tmp/ctxproj').brief()
        self.assertTrue(b.startswith('Past AI chats for ctxproj:'))
        self.assertIn('Recent topics:', b)
        self.assertLessEqual(len(b.splitlines()), 3)
        self.assertEqual(Ctx(project='/tmp/other').brief(), '')

    def test_read_only_and_cap(self):
        from ctx import query
        q = Ctx(project='/tmp/ctxproj')
        sid = 'aaaaaaaa-0000-0000-0000-000000000001'
        out = q.read(sid, 1, 3, only='U')
        self.assertIn('format:', out)
        self.assertNotIn('\tA\t', out)
        old = query.READ_CHARS
        query.READ_CHARS = 60
        try:
            self.assertIn('continue with: ctx read aaaaaaaa 2 3', q.read(sid, 1, 3))
        finally:
            query.READ_CHARS = old

    def test_meaning_list(self):
        """Format, filters, copies and the fallback to words, with a stand-in for the model."""
        old = meaning.available, meaning.rank
        asked = []
        meaning.available = lambda: True
        meaning.rank = lambda q, texts: asked.append(texts) or list(range(len(texts)))[::-1]
        try:
            q = Ctx(project='/tmp/ctxproj')
            out = q.search('anything')
            self.assertEqual(out.splitlines()[1], 'dddddddd:1-2 | 2026-01-04 | write the landing page hero copy')
            self.assertNotIn(FAKE_KEY, str(asked))                       # the model only ever sees redacted text
            self.assertEqual(len(q.search('anything', k=2).splitlines()), 3)
            self.assertNotIn('dddddddd', Ctx(project='/tmp/ctxproj', before='2026-01-02').search('anything'))
            self.assertIn('## aaaaaaaa:', q.search('signature middleware', words=True))
            meaning.rank = lambda q, texts: None                         # not prepared yet
            self.assertIn('## aaaaaaaa:', q.search('signature middleware'))
        finally:
            meaning.available, meaning.rank = old

    def test_meaning_real_model(self):
        os.environ.pop('CTX_WORDS_ONLY')
        if not meaning.available():
            self.skipTest('model not installed (engine/model.sh)')
        self.assertGreater(meaning.prepare(), 0)
        self.assertEqual(meaning.prepare(), 0)                           # nothing to redo
        web = Ctx(project='/tmp/ctxproj').search('marketing website headline')
        pay = Ctx(project='/tmp/ctxproj').search('charging customers by card')   # neither query shares a word with the chats
        self.assertLess(web.index('landing page'), web.index('stripe'))
        self.assertLess(pay.index('stripe'), pay.index('landing page'))

    def test_brief_for_tool(self):
        b = Ctx(project='/tmp/ctxproj').brief(tool=True)
        self.assertIn('`ctx_search_past_chats`', b)
        self.assertNotIn('Recent topics', b)

    def test_mcp_sends_note_on_connect(self):
        note = mcp._answer({'method': 'initialize'})['instructions']
        for name in ('search_past_chats', 'list_past_chats'):
            self.assertIn(name, note)

    def test_mcp_lists_tool(self):
        t = mcp._answer({'method': 'tools/list'})['tools'][0]
        self.assertEqual(t['name'], 'search_past_chats')
        self.assertEqual(t['inputSchema']['required'], ['task', 'questions'])

    def test_list_and_read_tools(self):
        sid = 'aaaaaaaa-0000-0000-0000-000000000001'
        q = Ctx(project='/tmp/ctxproj')
        out = q.recent(limit=2)
        heads = [l for l in out.splitlines() if l.startswith('## ')]
        self.assertEqual(len(heads), 2)
        dates = [h.split('last used ')[1][:16] for h in heads]
        self.assertEqual(dates, sorted(dates, reverse=True))           # most recently used first
        self.assertEqual(out.count('How it ended'), 1)
        self.assertIn('the end of the chat', q.tail(sid))
        rows, _ = q._unique(q.visible()[0])
        seen = [(it['ts'], it['text']) for _, items in rows for it in items]
        self.assertEqual(len(seen), len(set(seen)))                    # no message listed twice
        self.assertEqual([t['name'] for t in mcp._answer({'method': 'tools/list'})['tools']],
                         ['search_past_chats', 'list_past_chats', 'read_past_chat'])
        self.assertEqual(mcp._command('read_past_chat', {'chat_id': 'ab'}), ['read', '--only', 'UA', '--', 'ab'])
        self.assertEqual(mcp._command('list_past_chats', {}), ['list', '--limit', '5'])

    def test_ask_merges_questions(self):
        old = meaning.available, meaning.rank_many
        meaning.available = lambda: True
        meaning.rank_many = lambda qs, texts: [list(range(len(texts))), list(range(len(texts)))[::-1]]
        try:
            out = Ctx(project='/tmp/ctxproj').ask(['first question', 'second question'], k=1)
            body = [l for l in out.splitlines() if not l.startswith('#')]
            self.assertEqual(len(body), 2)                                  # best 1 of each, both different
            self.assertTrue(all(' | user: ' in l and ' | AI: ' in l for l in body))
            meaning.rank_many = lambda qs, texts: None                      # not prepared yet: falls back to words
            self.assertIn('# first question', Ctx(project='/tmp/ctxproj').ask(['first question']))
            self.assertEqual(Ctx(project='/tmp/ctxproj').ask(['  ']), 'empty query')
        finally:
            meaning.available, meaning.rank_many = old

    def test_current_chat_hidden(self):
        os.environ['CLAUDE_CODE_SESSION_ID'] = 'dddddddd-0000-0000-0000-000000000004'
        try:
            self.assertNotIn('dddddddd', Ctx(project='/tmp/ctxproj').outline())
        finally:
            os.environ.pop('CLAUDE_CODE_SESSION_ID')


if __name__ == '__main__':
    unittest.main()
