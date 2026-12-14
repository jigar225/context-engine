"""Secret redaction. Ported from Orka's session_redaction.rs so both hide the same things.

Runs on raw text BEFORE whitespace is collapsed, because some rules work per line
(`API_KEY=...`) or across lines (private key blocks).
"""
import json
import re

R = '[REDACTED]'

SECRET_NAME = re.compile(
    r'(?i)(?:^|[^a-z0-9])(?:api[_ -]?key|token|secret|password|passwd|private[_ -]?key|access[_ -]?key|client[_ -]?secret)(?:$|[^a-z0-9])')
CREDENTIAL = re.compile(
    r'\b(?:sk-[A-Za-z0-9_-]{20,}|sk-ant-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|'
    r'AKIA[A-Z0-9]{16}|AIza[A-Za-z0-9_-]{35}|xox[baprs]-[A-Za-z0-9-]{10,}|'
    r'[sr]k_live_[A-Za-z0-9]{16,}|glpat-[A-Za-z0-9_-]{20,}|npm_[A-Za-z0-9]{36}|'
    r'eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})')
BROWSER_HANDOFF = re.compile(r'/handoff/([A-Fa-f0-9]{64,})')
BEARER = re.compile(r'(?i)\b(Bearer[ \t]+)[A-Za-z0-9._~+/-]+=*')
PRIVATE_KEY = re.compile(
    r'(?s)-----BEGIN (?:[A-Z0-9]+ )?PRIVATE KEY-----.*?(?:-----END (?:[A-Z0-9]+ )?PRIVATE KEY-----|$)')
ASSIGNMENT = re.compile(r'(?m)^([ \t]*(?:export[ \t]+)?([A-Za-z_][A-Za-z0-9_]*)[ \t]*[=:][ \t]*)[^\r\n]+')
# also catch inline KEY=value / --password value inside one-line shell commands
INLINE_ASSIGN = re.compile(r'(?i)\b([A-Za-z0-9_]*(?:api[_-]?key|token|secret|password|passwd)[A-Za-z0-9_]*)(=|:\s*|\s+)(["\']?)([^\s"\'&;|]{6,})\3')
JSON_PAIR = re.compile(r'("(?:\\.|[^"\\\n])*")\s*:\s*"((?:\\.|[^"\\\n])*)"')
URL_CREDS = re.compile(r'(\b[a-z][a-z0-9+.-]*://[^/\s:@]+:)([^@\s/]+)(@)')


def _json_pair(m):
    try:
        key = json.loads(m.group(1))
    except Exception:
        return m.group(0)
    if SECRET_NAME.search(key) and m.group(2):
        return f'{m.group(1)}: "{R}"'
    return m.group(0)


def _assignment(m):
    return m.group(1) + R if SECRET_NAME.search(m.group(2)) else m.group(0)


def _inline(m):
    name, sep, q, val = m.groups()
    # don't eat plain prose like "token budget" or "password reset"
    if sep.strip() == '' and not name.isupper() and '_' not in name:
        return m.group(0)
    if val.lower() in ('true', 'false', 'none', 'null', 'required', 'optional', 'string'):
        return m.group(0)
    return f'{name}{sep}{q}{R}{q}'


def redact(text):
    if not text:
        return text
    t = JSON_PAIR.sub(_json_pair, text)
    t = PRIVATE_KEY.sub(R, t)
    t = ASSIGNMENT.sub(_assignment, t)
    t = INLINE_ASSIGN.sub(_inline, t)
    t = BROWSER_HANDOFF.sub(lambda m: '/handoff/' + R if len(m.group(1)) == 64 else m.group(0), t)
    t = URL_CREDS.sub(lambda m: m.group(1) + R + m.group(3), t)
    t = CREDENTIAL.sub(R, t)
    t = BEARER.sub(lambda m: m.group(1) + R, t)
    return t
