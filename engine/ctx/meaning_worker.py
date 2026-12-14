"""Runs in the model's own Python (onnxruntime, tokenizers, numpy), started by meaning.py. One JSON job in, one JSON answer out.
Texts go through the model one at a time: about 150 MB of memory instead of 700, and no slower."""
import json
import os
import sqlite3
import sys

import numpy as np

job = json.load(sys.stdin)
items, query = job['items'], job['query']
queries = job.get('queries') or ([query] if query is not None else None)
db = sqlite3.connect(job['db'], timeout=60)
db.execute('create table if not exists vec(h text primary key, v blob)')
need, have = dict(items), {}
keys = list(need)
for i in range(0, len(keys), 500):
    part = keys[i:i + 500]
    have.update(db.execute(f'select h, v from vec where h in ({",".join("?" * len(part))})', part))
todo = {h: t for h, t in need.items() if h not in have}


def model():
    import onnxruntime as ort
    from tokenizers import Tokenizer
    tok = Tokenizer.from_file(os.path.join(job['dir'], 'tokenizer.json'))
    tok.no_padding()
    tok.enable_truncation(256)
    opt = ort.SessionOptions()
    opt.enable_cpu_mem_arena = False
    net = ort.InferenceSession(os.path.join(job['dir'], 'model.onnx'), opt, providers=['CPUExecutionProvider'])

    def encode(text):
        ids = np.array([tok.encode(text).ids], np.int64)
        out = net.run(None, {'input_ids': ids, 'attention_mask': np.ones_like(ids), 'token_type_ids': np.zeros_like(ids)})[0][0]
        v = out.mean(0)
        return (v / np.linalg.norm(v)).astype(np.float32)
    return encode


if query is not None and job['limit'] and len(todo) > job['limit']:
    print(json.dumps({'order': None, 'new': 0, 'missing': len(todo)}))
    sys.exit()
encode = model() if todo or query is not None else None
for n, (h, t) in enumerate(todo.items(), 1):
    have[h] = encode(t).tobytes()
    db.execute('insert or ignore into vec values (?, ?)', (h, have[h]))
    if n % 200 == 0:
        db.commit()
order = None
if query is None:
    old = [(h,) for (h,) in db.execute('select h from vec') if h not in need]
    db.executemany('delete from vec where h = ?', old)
elif items:
    M = np.frombuffer(b''.join(have[h] for h, _ in items), np.float32).reshape(len(items), -1)
    orders = [[int(i) for i in np.argsort(-(M @ encode(q)), kind='stable')] for q in queries]
    order = orders[0]
else:
    orders = [[] for _ in queries]; order = []
db.commit()
print(json.dumps({'order': order, 'orders': orders if query is not None else None, 'new': len(todo), 'missing': 0}))
