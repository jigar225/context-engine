"""Search by meaning, fully on this Mac. Optional: without the model, `ctx search` uses words as before.

The engine itself stays stdlib-only. A small model (all-MiniLM-L6-v2, ONNX) runs in a short-lived helper process with its
own Python environment, so nothing stays in memory between searches. `engine/model.sh` installs it into CTX_MODEL_DIR.
Vectors are kept in index/vec.db, keyed by a hash of the (redacted) text: local only, never shared, safe to delete."""
import fcntl
import hashlib
import json
import os
import subprocess
import sys

from . import layer

DIR = os.environ.get('CTX_MODEL_DIR', os.path.expanduser('~/.orka-context/model'))
PYTHON = os.path.join(DIR, 'venv', 'bin', 'python')
WORKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'meaning_worker.py')
INLINE = 1000      # a search prepares at most this many new exchanges itself (~10 s); more goes to the background


def available():
    return not os.environ.get('CTX_WORDS_ONLY') and all(
        os.path.exists(p) for p in (PYTHON, os.path.join(DIR, 'model.onnx'), os.path.join(DIR, 'tokenizer.json')))


def _key(text):
    return hashlib.md5(text.encode()).hexdigest()


def _run(query, texts, limit=None, queries=None):
    job = {'dir': DIR, 'db': os.path.join(layer.INDEX, 'vec.db'), 'query': query, 'queries': queries, 'limit': limit,
           'items': [[_key(t), t] for t in texts]}
    r = subprocess.run([PYTHON, '-I', WORKER], input=json.dumps(job), capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError('meaning search failed: ' + (r.stderr.strip().splitlines() or ['?'])[-1])
    return json.loads(r.stdout)


def rank(query, texts):
    """Positions of `texts`, closest in meaning first. None when too many are not prepared yet
    (they are then prepared in the background, and the caller should use words this time)."""
    res = _run(query, texts, limit=INLINE)
    if res['order'] is None:
        subprocess.Popen(['nice', sys.executable, '-m', 'ctx', 'build'], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return res['order']


def rank_many(queries, texts):
    """Like rank, for several queries at once (one model load). A list of orders, or None when not prepared yet."""
    res = _run(queries[0], texts, limit=INLINE, queries=queries)
    if res['order'] is None:
        subprocess.Popen(['nice', sys.executable, '-m', 'ctx', 'build'], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return None
    return res['orders']


def prepare():
    """Prepare every exchange in the layer that has no vector yet, and drop vectors nothing uses.
    Returns how many were new, or None if another process is already doing it."""
    with open(os.path.join(layer.INDEX, 'vec.lock'), 'w') as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return None
        db = layer._db()
        texts = [t for (t,) in db.execute('select text from ex')]
        db.close()
        return _run(None, texts)['new']
