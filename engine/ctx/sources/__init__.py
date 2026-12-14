"""One reader per tool. Each has:
  scan()        -> {source_key: signature}  (cheap: file stats or one DB query)
  load(key)     -> list[Session]
Adding a tool = adding one module here and to READERS.
"""
from . import claude, codex, opencode

READERS = {'claude': claude, 'codex': codex, 'opencode': opencode}
