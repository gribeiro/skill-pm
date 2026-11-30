"""Mask secret-looking strings in agent transcripts before they leave the
process (the board's transcript API, ``pm run transcript``, the archive,
``pm worker logs`` and ``pm squad logs``).

``mask(text, keys=())`` replaces, with ``[masked]``:

* API-key-looking tokens: ``sk-...`` (Anthropic, OpenAI), GitHub tokens
  (``ghp_``, ``gho_``, ``ghu_``, ``ghs_``, ``ghr_``, ``github_pat_``), AWS
  access key ids (``AKIA...``, ``ASIA...``), Slack tokens (``xox?-``),
  Google API keys (``AIza...``), JWTs (``eyJ...``.``...``) and private
  key blocks (PEM of any key type, OpenSSH, PGP), from the BEGIN line to
  the END line or the end of the text;
* key material with no BEGIN line: base64-only lines that end with an END
  line, or three or more of them shaped like a key body (see
  :data:`KEY_BLOCK`);
* the credentials of ``Bearer ...``, ``Authorization:``, ``x-api-key:`` and
  similar headers;
* the value of ``KEY=VALUE`` (env style, no spaces around ``=``),
  ``"key": "value"`` (JSON) and ``key: value`` (YAML, at a line start)
  where the key name contains key, token, secret, password, passwd or
  credential, unless the value is a number, a boolean or a ``$VARIABLE``;
* every run of 8+ characters of the ``keys`` passed in (the board passes
  the models' resolvable API keys, see :func:`model_keys`);
* the rules shared with task text (:mod:`pmtool.mask_rules`): more
  provider keys, AWS secret keys, URL passwords, assignments with spaces
  around ``=``, two lone private-key lines; every rule also looks at the
  text with invisible characters removed and escapes decoded.

Text is never cut before it is masked. :func:`mask_cut` is the one way
to shorten a text: it masks first (for a very long text, the two windows
it keeps, widened so a secret across a cut is seen whole) and every
secret that crosses a cut is masked whole, so no recognisable head or
tail of it is left. The cutter takes only :class:`Masked` strings.

A text that is part of a stream (plain log lines grouped into output
blocks, a page of a transcript, a live-tail read) is masked with what it
inherits from the lines before it: ``inside`` (it starts inside a private
key block) and ``before`` (the end of the previous line, when that line
ends with a header or key name whose value is on the next one).
:class:`LineState` records both by byte offset while a file is indexed,
so a read that starts at any line knows them.

It errs on the side of masking; it never logs what it found. Standard
library only.
"""

import bisect
import os
import threading
import time

from pmtool import lazy_re as re  # re.compile compiles on first use
from pmtool import mask_rules

MASK = "[masked]"
MARGIN = 512           # characters of context kept around a cut
RUN_MAX = 64 << 10     # a run of non-space characters longer than this,
#                        cut by a window, is masked whole
CARRY_BYTES = 64 << 10  # a key block with no END line ends after this
CUT_TEXT = "\n[... %d characters cut ...]\n"

_PEM_NAME = r"[A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----"
PEM_BEGIN = re.compile(r"-----BEGIN " + _PEM_NAME)
PEM_END = re.compile(r"-----END " + _PEM_NAME)

# (kind, pattern) of the token rules; :mod:`pmtool.text_mask` names the
# kind of what it finds. A key may be joined to a word by '_' (see
# mask_rules._B2); an AWS key id also to a lower-case letter (camelCase).
# An ``sk-`` followed only by short lower-case words joined by hyphens is a
# slug (``task-sk-something-long-name``), not a key: keys mix in digits,
# capitals or ``_``, or run longer than a word (``_SK_SLUG``).
_SK_SLUG = r"(?![a-z]{1,12}(?:-[a-z]{1,12})+(?![A-Za-z0-9_\-]))"
TOKEN_KINDS = (
    ("API key", r"sk" + mask_rules._B2 +
     r"-" + _SK_SLUG + r"[A-Za-z0-9][A-Za-z0-9_\-]{15,}"),
    ("GitHub token", r"gh" + mask_rules._B2 + r"[pousr]_[A-Za-z0-9]{20,}"
                     r"|gi(?<![A-Za-z0-9]gi)thub_pat_[A-Za-z0-9_]{20,}"),
    ("AWS key id", r"A(?<![A-Z0-9]A)(?:KIA|SIA)[0-9A-Z]{16}"
                   r"(?![A-Z0-9])"),
    ("Slack token", r"xo" + mask_rules._B2 +
     r"x[abposr]-[A-Za-z0-9-]{10,}"),
    ("Google API key", r"AI" + mask_rules._B2 + r"za[0-9A-Za-z_\-]{35}"),
    ("JWT", r"ey" + mask_rules._B2 +
            r"J[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"
            r"(?:\.[A-Za-z0-9_\-]*)?"),
    ("private key", r"-----BEGIN " + _PEM_NAME + r".*?(?:-----END " +
                    _PEM_NAME + r"|\Z)"),
) + mask_rules.TOKEN_KINDS
_TOKENS = re.compile("|".join(p for _, p in TOKEN_KINDS), re.S)

# Key material with no BEGIN line in the same text (``tail -5 key.pem``):
# three or more runs of nothing but base64, 40-70 characters each and
# two of them 60+ long (PEM, OpenSSH and PGP bodies are 64-70 per line),
# one per line or joined by spaces, with upper and lower case, digits and
# ``+`` or ``/`` (see :func:`key_block`); or base64-only lines that end
# with an END line.
_B64_WORD = r"[A-Za-z0-9+/]{40,70}={0,2}"
_B64_TAIL = r"[ \t]*[A-Za-z0-9+/]{1,100}={0,2}[ \t]*"
KEY_BLOCK = re.compile(
    r"(?m)(?<!\S)(?:" + _B64_WORD + r"\s+){2,}"
    r"(?:[A-Za-z0-9+/]{16,100}={0,2}|[A-Za-z0-9+/]{1,15}={1,2})(?!\S)"
    r"|^(?:[ \t]*[A-Za-z0-9+/]{16,100}={0,2}[ \t]*\r?\n)*"
    r"(?:" + _B64_TAIL + r"\r?\n)?[ \t]*-----END " + _PEM_NAME)
_LONG_B64 = re.compile(r"(?<!\S)[A-Za-z0-9+/]{60,}")


def key_block(m):
    """Is the :data:`KEY_BLOCK` match ``m`` key material?"""
    s = m.group(0)
    if "-----END " in s:
        return True
    # The body of a certificate or public key, between its own BEGIN and
    # END lines, is not a secret.
    t = m.string
    after = t[m.end():m.end() + 80].lstrip("\r\n \t")
    if after.startswith("-----END ") and not PEM_END.match(after):
        return False
    head = t[max(0, m.start() - 200):m.start()].rstrip("\r\n \t")
    begin = head.rfind("-----BEGIN ")
    if begin != -1 and "\n" not in head[begin:] and \
            not PEM_BEGIN.match(head, begin):
        return False
    return bool(len(_LONG_B64.findall(s)) >= 2 and re.search(r"[A-Z]", s)
                and re.search(r"[a-z]", s) and re.search(r"[0-9]", s)
                and re.search(r"[+/]", s))


# A header name, then ':' or '=', then its value (a scheme word such as
# Basic plus a credential, or one token).
_HEADER_NAMES = (r"authorization|proxy-authorization|x-api-key|api-key|"
                 r"x-auth-token|x-goog-api-key|cookie|set-cookie")
_HEADER = re.compile(
    r"(?i)\b(" + _HEADER_NAMES + r")"
    r"(\"?\s*[:=]\s*\"?)"
    r"((?:(?:bearer|basic|token|digest)\s+)?[^\s\"',;]+)")
_BEARER = re.compile(r"(?i)\b(bearer\s+)([A-Za-z0-9._~+/=\-]{8,})")

_NAME = r"[A-Za-z0-9_.\-]*(?:key|token|secret|passw(?:or)?d|credential)[A-Za-z0-9_.\-]*"
# Starts only where a name can start: ``\b`` would also try every ``-``
# inside a long url-safe token, each try scanning to its end (quadratic).
_ENV = re.compile(r"(?i)(?<![A-Za-z0-9_.\-])(" + _NAME +
                  r")=([\"']?)([^\s\"'&;|]+)")
_JSON = re.compile(r"(?i)(\"" + _NAME + r"\"\s*:\s*\")((?:[^\"\\]|\\.)+)(\")")
_YAML = re.compile(r"(?im)^(\s*-?\s*" + _NAME + r"\s*:[ \t]+)([\"']?)([^\s\"'#]+)")

# The end of a line whose value may be on the next line (the patterns
# above allow a line break there: a header, "Bearer", a JSON key).
_TRAIL = re.compile(
    r"(?i)(?:\b(?:" + _HEADER_NAMES + r")\"?\s*[:=]\s*\"?"
    r"(?:(?:bearer|basic|token|digest)\s*)?|\bbearer\s*|\"" + _NAME +
    r"\"\s*:\s*\"?)\Z")
_TRAIL_WORDS = ("bearer", "basic", "token", "digest")

_SAFE_VALUE = re.compile(r"(?i)^(?:[-+]?\d+(?:\.\d+)?|true|false|null|none|"
                         r"yes|no|\$\{?[A-Za-z_][A-Za-z0-9_]*\}?|\[masked\]|"
                         r"\*+|x+|\.\.\.|<[^>]*>)$")
_SPACE = re.compile(r"\s")


class Masked(str):
    """A text that went through :func:`mask` (the only kind the cutter
    takes)."""
    __slots__ = ()


def _safe(value):
    return len(value) < 3 or bool(_SAFE_VALUE.match(value))


def _found(t, keys):
    """Spans of ``t`` to mask (unsorted, may overlap)."""
    out = _key_spans(t, keys) if keys else []
    out += [m.span() for m in _TOKENS.finditer(t)]
    out += [m.span() for m in KEY_BLOCK.finditer(t) if key_block(m)]
    out += [m.span(3) for m in _HEADER.finditer(t) if not _safe(m.group(3))]
    out += [m.span(2) for m in _BEARER.finditer(t)]
    out += [(m.start(2), m.end(3)) for m in _ENV.finditer(t)
            if not _safe(m.group(3))]
    out += [m.span(2) for m in _JSON.finditer(t) if not _safe(m.group(2))]
    out += [(m.start(2), m.end(3)) for m in _YAML.finditer(t)
            if not _safe(m.group(3))]
    out += [f[:2] for f in mask_rules.extra(t)]
    return [f[:2] for f in mask_rules.with_standing(t, out)]


def spans(text, keys=(), inside=False, before=""):
    """The parts of ``text`` to mask: sorted, merged ``(start, end)``.

    ``inside``: ``text`` starts inside a private key block (masked up to
    the first END line); None: unknown (a fragment, e.g. the tail of a
    log), inside when an END line comes before any BEGIN line.
    ``before``: the text just before it (context only, never masked or
    returned), so a value whose name ends the previous line is found."""
    if not text:
        return []
    keys = [k for k in keys if k and len(k) >= 8]
    off = len(before) + 1 if before else 0
    t = before + "\n" + text if before else text
    found = mask_rules.through(t, lambda x: _found(x, keys))
    inside_unknown = inside is None
    if inside or inside is None:
        e = PEM_END.search(t, off)
        if inside is None and e is not None:
            b = PEM_BEGIN.search(t, off, e.start())
            inside = b is None
        if inside:
            found.append((_key_start(t, off, e.start()) if
                          inside_unknown and e else off,
                          e.end() if e else len(t)))
    if found and "\n" in t:
        found += [f[:2] for f in mask_rules.continued(t, found)]
    out = []
    for s, e in sorted(found):
        s, e = max(s - off, 0), e - off
        if e <= s:
            continue
        if out and s <= out[-1][1]:
            if e > out[-1][1]:
                out[-1][1] = e
        else:
            out.append([s, e])
    return [tuple(x) for x in out]


_KEY_BODY_LINE = re.compile(r"[ \t]*(?:[A-Za-z0-9+/]+={0,2}|"
                            r"[A-Z][A-Za-z]*-[A-Za-z-]+: [^\n]*|=[A-Za-z0-9+/]{4})?[ \t]*\r?")


def _key_start(t, off, end):
    """Where the key material that ends at the END line starting at
    ``end`` starts, in a text that starts inside it (the tail of a log
    with no BEGIN line): the first of the base64, header (``DEK-Info:``)
    and blank lines just before it; what comes before them (pm's own
    first line, a traceback) is not the key's."""
    pos = end
    while pos > off:
        ls = t.rfind("\n", off, pos - 1)
        ls = off if ls == -1 else ls + 1
        if _KEY_BODY_LINE.fullmatch(t, ls, pos - 1 if pos - 1 >= ls
                                     else ls) is None:
            return pos
        pos = ls
    return off


def apply(text, found, lo=0, hi=None):
    """``text[lo:hi]`` with the ``found`` spans (of ``text``) masked; a
    span across ``lo`` or ``hi`` is masked whole on the kept side."""
    hi = len(text) if hi is None else hi
    out, pos = [], lo
    for s, e in found:
        s, e = max(s, lo), min(e, hi)
        if e <= s:
            continue
        out.append(text[pos:s])
        out.append(MASK)
        pos = e
    out.append(text[pos:hi])
    return Masked("".join(out))


def mask(text, keys=(), inside=False, before=""):
    """``text`` with secret-looking strings replaced by ``[masked]`` (see
    :func:`spans` for ``inside`` and ``before``)."""
    if not text:
        return text
    text = str(text)
    return apply(text, spans(text, keys, inside, before))


def _cut(masked, cap):
    """(text, truncated): the head and tail of a masked text around a
    marker. Raw text is refused: cutting first would leave half a secret
    that no pattern recognises."""
    if not isinstance(masked, Masked):
        raise TypeError("only masked text is cut")
    if len(masked) <= cap:
        return masked, False
    tail = cap // 4
    head = cap - tail
    cut = len(masked) - head - tail
    return Masked(masked[:head] + CUT_TEXT % cut + masked[-tail:]), True


def _run_end(text, i):
    """The end of the run of non-space characters at ``i`` (at most
    RUN_MAX on), and whether it was found."""
    m = _SPACE.search(text, i, i + RUN_MAX)
    if m:
        return m.start(), True
    return min(len(text), i + RUN_MAX), i + RUN_MAX >= len(text)


def _run_start(text, i):
    """The start of the run of non-space characters ending at ``i`` (at
    most RUN_MAX back), and whether it was found."""
    lo = max(0, i - RUN_MAX)
    seg = text[lo:i]
    k = max(seg.rfind(" "), seg.rfind("\n"), seg.rfind("\t"),
            seg.rfind("\r"), seg.rfind("\f"), seg.rfind("\v"))
    if k != -1:
        return lo + k + 1, True
    return lo, lo == 0


def _last(regex, text, end):
    """The start of the last ``regex`` marker that starts before ``end``."""
    i = text.rfind("-----", 0, end)
    while i != -1:
        if regex.match(text, i):
            return i
        i = text.rfind("-----", 0, i)
    return -1


def _inside_at(text, i, inside):
    """Is position ``i`` of ``text`` inside a private key block?"""
    b, e = _last(PEM_BEGIN, text, i), _last(PEM_END, text, i)
    if b == -1 and e == -1:
        return inside
    return b > e


def mask_cut(text, cap, keys=(), inside=False, before=""):
    """``(masked, truncated)``: ``text`` masked, then cut to about ``cap``
    characters (its head and tail around a marker).

    A short text is masked whole. A very long one is masked in the two
    windows that are kept, each widened past its cut to the whole run of
    non-space characters there plus :data:`MARGIN` characters, with the
    key-block state at the tail window's start worked out from the text
    before it. The cut is made in the original text and a secret that
    crosses it is masked on the kept side, so neither its head nor its
    tail is left."""
    text = "" if text is None else str(text)
    if len(text) <= cap * 2 + 4096:
        return _cut(mask(text, keys, inside, before) if text
                    else Masked(text), cap)
    tail = cap // 4
    h = cap - tail
    t = len(text) - tail
    e, _ = _run_end(text, h)
    e, _ = _run_end(text, min(len(text), e + MARGIN))
    head = apply(text, spans(text[:e], keys, inside, before), 0, h)
    r, found = _run_start(text, t)
    w, _ = _run_start(text, max(0, r - MARGIN))
    win = spans(text[w:], keys, _inside_at(text, w, inside))
    win = [(s + w, x + w) for s, x in win]
    if not found:     # a huge run across the cut: its kept part goes
        win.append((t, _run_end(text, t)[0]))
        win.sort()
    end = apply(text, win, t)
    return Masked(head + CUT_TEXT % (t - h) + end), True


def mask_lines(lines, keys=(), inside=None):
    """Consecutive log lines masked as one text, so a key block across
    lines is masked whole (it becomes one ``[masked]`` line). ``inside``
    None: the lines may start inside a key block (the tail of a log)."""
    if not lines:
        return list(lines)
    return mask("\n".join(lines), keys, inside).split("\n")


def _key_spans(text, keys, n=8):
    """Every run of ``n``+ characters of any of ``keys`` in ``text``
    (as ``secrets_store.redact``, for several keys at once)."""
    out = []
    for key in keys:
        for i in range(len(key) - n + 1):
            piece = key[i:i + n]
            start = text.find(piece)
            while start != -1:
                out.append((start, start + n))
                start = text.find(piece, start + 1)
    return out


# ---------------------------------------------------------------- streams

class LineState:
    """What each plain line of a file inherits from the lines before it,
    by byte offset: the key blocks (``[lo, hi)``: the lines starting there
    are inside one; ``lo`` is the end of its BEGIN line, ``hi`` the end of
    its END line, None while open; at most :data:`CARRY_BYTES` long) and
    the lines that follow a line ending with a header or key name
    (``before``). Recorded by :meth:`tracker` while the file is indexed,
    read by :meth:`at` wherever a read or an output block starts, so the
    state is the same whatever offset a read starts from."""

    def __init__(self):
        self.los = []
        self.his = {}
        self.before = {}

    def at(self, offset):
        """``(inside, before)`` for the line starting at ``offset``."""
        return self.region(offset) is not None, self.before.get(offset, "")

    def region(self, offset):
        k = bisect.bisect_right(self.los, offset) - 1
        if k < 0:
            return None
        lo = self.los[k]
        hi = self.his[lo]
        if offset < lo + CARRY_BYTES and (hi is None or offset < hi):
            return lo
        return None

    def tracker(self, offset):
        return _Tracker(self, offset)

    def _open(self, lo):
        if lo not in self.his:
            bisect.insort(self.los, lo)
        self.his[lo] = None


class _Tracker:
    """Feeds a file's lines, in order from ``offset``, into a
    :class:`LineState`."""

    def __init__(self, state, offset):
        self.state = state
        self.lo = state.region(offset)

    def _expire(self, start):
        if self.lo is not None and start >= self.lo + CARRY_BYTES:
            self.state.his[self.lo] = self.lo + CARRY_BYTES
            self.lo = None

    def line(self, start, end, text):
        """A plain output line ``text`` at ``start``..``end``."""
        self._expire(start)
        if "-----" in text:
            b = [m.start() for m in PEM_BEGIN.finditer(text)]
            e = [m.start() for m in PEM_END.finditer(text)]
            last_b, last_e = (b[-1] if b else -1), (e[-1] if e else -1)
            if self.lo is not None and e:
                self.state.his[self.lo] = end
                self.lo = None
                if last_b > last_e:        # another key starts after it
                    self.lo = end
                    self.state._open(end)
            elif self.lo is None and last_b > last_e:
                self.lo = end
                self.state._open(end)
        if text and (text[-1] in ":=\"'" or
                     text[-6:].lower().endswith(_TRAIL_WORDS)):
            m = _TRAIL.search(text[-200:])
            if m:
                self.state.before[end] = m.group(0)

    def other(self, start, end):
        """Any other line (blank, JSON, skipped): no ``before`` follows."""
        self._expire(start)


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
