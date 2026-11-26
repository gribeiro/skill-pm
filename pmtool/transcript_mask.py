"""Mask secret-looking strings in agent transcripts before they leave the
process (the board's transcript API, ``pm run transcript``, the archive).

``mask(text, keys=())`` replaces, with ``[masked]``:

* API-key-looking tokens: ``sk-...`` (Anthropic, OpenAI), GitHub tokens
  (``ghp_``, ``gho_``, ``ghu_``, ``ghs_``, ``ghr_``, ``github_pat_``), AWS
  access key ids (``AKIA...``, ``ASIA...``), Slack tokens (``xox?-``),
  Google API keys (``AIza...``) and private key blocks;
* the credentials of ``Bearer ...``, ``Authorization:``, ``x-api-key:`` and
  similar headers;
* the value of ``KEY=VALUE`` (env style, no spaces around ``=``),
  ``"key": "value"`` (JSON) and ``key: value`` (YAML, at a line start)
  where the key name contains key, token, secret, password, passwd or
  credential, unless the value is a number, a boolean or a ``$VARIABLE``;
* every run of 8+ characters of the ``keys`` passed in (the board passes
  the models' resolvable API keys, see :func:`model_keys`).

It errs on the side of masking; it never logs what it found. Standard
library only.
"""

import os
import re
import threading
import time

MASK = "[masked]"

_TOKENS = re.compile(
    r"\bsk-[A-Za-z0-9][A-Za-z0-9_\-]{15,}"
    r"|\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}"
    r"|\bgithub_pat_[A-Za-z0-9_]{20,}"
    r"|\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"
    r"|\bxox[abposr]-[A-Za-z0-9-]{10,}"
    r"|\bAIza[0-9A-Za-z_\-]{35}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)",
    re.S)

# A header name, then ':' or '=', then its value (a scheme word such as
# Basic plus a credential, or one token).
_HEADER = re.compile(
    r"(?i)\b(authorization|proxy-authorization|x-api-key|api-key|"
    r"x-auth-token|x-goog-api-key|cookie|set-cookie)"
    r"(\"?\s*[:=]\s*\"?)"
    r"((?:(?:bearer|basic|token|digest)\s+)?[^\s\"',;]+)")
_BEARER = re.compile(r"(?i)\b(bearer\s+)([A-Za-z0-9._~+/=\-]{8,})")

_NAME = r"[A-Za-z0-9_.\-]*(?:key|token|secret|passw(?:or)?d|credential)[A-Za-z0-9_.\-]*"
_ENV = re.compile(r"(?i)\b(" + _NAME + r")=([\"']?)([^\s\"'&;|]+)")
_JSON = re.compile(r"(?i)(\"" + _NAME + r"\"\s*:\s*\")((?:[^\"\\]|\\.)+)(\")")
_YAML = re.compile(r"(?im)^(\s*-?\s*" + _NAME + r"\s*:[ \t]+)([\"']?)([^\s\"'#]+)")

_SAFE_VALUE = re.compile(r"(?i)^(?:[-+]?\d+(?:\.\d+)?|true|false|null|none|"
                         r"yes|no|\$\{?[A-Za-z_][A-Za-z0-9_]*\}?|\[masked\]|"
                         r"\*+|x+|\.\.\.|<[^>]*>)$")


def _safe(value):
    return len(value) < 3 or bool(_SAFE_VALUE.match(value))


def _env(m):
    return m.group(0) if _safe(m.group(3)) else m.group(1) + "=" + MASK


def _json(m):
    return m.group(0) if _safe(m.group(2)) else m.group(1) + MASK + m.group(3)


def _yaml(m):
    return m.group(0) if _safe(m.group(3)) else m.group(1) + MASK


def _header(m):
    return m.group(0) if _safe(m.group(3)) else m.group(1) + m.group(2) + MASK


def mask(text, keys=()):
    """``text`` with secret-looking strings replaced by ``[masked]``."""
    if not text:
        return text
    text = str(text)
    keys = [k for k in keys if k and len(k) >= 8]
    if keys:
        text = _redact(text, keys)
    text = _TOKENS.sub(MASK, text)
    text = _HEADER.sub(_header, text)
    text = _BEARER.sub(lambda m: m.group(1) + MASK, text)
    text = _ENV.sub(_env, text)
    text = _JSON.sub(_json, text)
    text = _YAML.sub(_yaml, text)
    return text


def _redact(text, keys, n=8):
    """Every run of ``n``+ characters of any of ``keys`` in ``text`` masked
    (as ``secrets_store.redact``, for several keys at once)."""
    marks = bytearray(len(text))
    for key in keys:
        for i in range(len(key) - n + 1):
            piece = key[i:i + n]
            start = text.find(piece)
            while start != -1:
                marks[start:start + n] = b"\x01" * n
                start = text.find(piece, start + 1)
    if not any(marks):
        return text
    out, i = [], 0
    while i < len(text):
        if marks[i]:
            while i < len(text) and marks[i]:
                i += 1
            out.append(MASK)
        else:
            j = i
            while j < len(text) and not marks[j]:
                j += 1
            out.append(text[i:j])
            i = j
    return "".join(out)


# ---------------------------------------------------------------- model keys

_KEYS_TTL = 30.0
_keys_cache = {}
_keys_lock = threading.Lock()


def model_keys(conn):
    """The API keys of the registered models that can be read without a
    prompt: a set, non-empty ``api_key_env`` variable, or a key in the file
    secret store. Keychain keys are not read (that may show an access
    prompt in the middle of a web request); the pattern rules still apply.
    Cached for 30 s per database. Never logged."""
    from pmtool import model_registry, models, secrets_store
    try:
        path = model_registry.db_file(conn) or ""
    except Exception:  # noqa: BLE001 - masking must not fail a read
        return ()
    now = time.monotonic()
    with _keys_lock:
        hit = _keys_cache.get(path)
        if hit and now - hit[0] < _KEYS_TTL:
            return hit[1]
    found = []
    try:
        rows = models.list_models(conn)
        store = None
        for m in rows:
            env = m.get("api_key_env") or ""
            if env and os.environ.get(env, "").strip():
                found.append(os.environ[env].strip())
            if m.get("has_key"):
                if store is None:
                    store = secrets_store.get_backend(path or None)
                if isinstance(store, secrets_store.FileBackend):
                    k = store.get_key(m["name"])
                    if k:
                        found.append(k)
    except Exception:  # noqa: BLE001 - no models table, unreadable store...
        pass
    keys = tuple(sorted(set(found), key=len, reverse=True))
    with _keys_lock:
        _keys_cache[path] = (now, keys)
    return keys
