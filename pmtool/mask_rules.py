"""Secret rules shared by both maskers (:mod:`pmtool.transcript_mask` for
transcripts and logs, :mod:`pmtool.text_mask` for task text), added after
QA's Sprint 11 attack on the masking:

* :data:`TOKEN_KINDS`: more prefixed provider keys (Stripe, GitLab, Slack
  app tokens and webhooks, Google OAuth, npm, PyPI, SendGrid, Twilio,
  DigitalOcean, Hugging Face). Each is a prefix, a minimum length and the
  provider's character set, so ordinary words don't match.
* :func:`extra`: rules that need context: an AWS secret access key (40
  base64 characters named ``aws_secret_access_key`` or next to an AWS key
  id), the password of a URL (``scheme://user:password@host``: only the
  password, which may hold an unencoded ``/``, ``@``, ``#``, ``?`` or
  ``]``; an empty or e-mail user, an IPv6 host), a URL query value named
  like a secret (``?token=...``), ``curl -u user:password``, a ``.netrc``
  entry, a ``password=``/``secret:``/``"token": "..."`` assignment (also
  ``--password v``, ``-storepass v``, ``:=``, ``=>``, ``name<TAB>v``,
  ``os.environ["NAME"] = v``, ``define('NAME', 'v')``,
  ``#define NAME "v"``, ``<password>v</password>``, ``key="..."
  value="v"``, and inside escaped JSON) whose value is a secret
  (:func:`assigned_secret`; a quoted value runs to its closing quote,
  :func:`value_span`), and two private-key body lines alone (``sed -n
  4,5p key.pem``). ``tests/test_mask_grammar.py`` enumerates the forms.
* :func:`normalised`: the text as the rules see it a second time, with
  invisible characters (:func:`invisible`: format characters, Unicode's
  default-ignorable code points, control characters other than tab and
  line breaks, combining marks on a key character)
  removed, compatibility forms folded (NFKC: full-width
  letters), ``\\uXXXX`` escapes and ``%XX`` escapes of key characters
  decoded and backslash-newline line continuations joined; a span found
  there maps back to the original text, which is what gets masked.

This is a safety net against accidents (an agent pasting what it read),
not a barrier against an agent hiding a secret on purpose: see
``docs/storage.md`` ("What masking can't catch"). Every regex here is
linear: names and values have bounded lengths and rules start only where
a name can start. Standard library only.
"""

import bisect
import re
import unicodedata

TOKEN_KINDS = (
    ("Stripe key", r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{24,}"),
    # Stripe's are letters and digits; Svix's (Clerk, Resend...) base64,
    # with + / and = padding
    ("Stripe webhook secret", r"\bwhsec_[A-Za-z0-9+][A-Za-z0-9+/]{23,}={0,2}"),
    # personal, deploy, runner, pipeline trigger, feed, incoming mail,
    # agent, OAuth app, SCIM, CI job and feature flag tokens; an upper-case
    # letter or digit in the first 20 (a lower-case slug such as
    # glrt-runner-for-the-docs is a name, not a token)
    ("GitLab token", r"\bgl(?:pat|dt|rt|ptt|ft|imt|agent|oas|soat|cbt|ffct)"
                     r"-(?=[a-z_\-]{0,19}[A-Z0-9])[A-Za-z0-9_\-]{20,}"),
    ("Slack token", r"\bxapp-\d-[A-Za-z0-9\-]{20,}"
                    r"|https://hooks\.slack\.com/services/T[A-Z0-9]{6,}/"
                    r"B[A-Z0-9]{6,}/[A-Za-z0-9]{20,}"),
    ("Google OAuth token", r"\bya29\.[0-9A-Za-z_\-]{20,}"),
    ("npm token", r"\bnpm_[A-Za-z0-9]{36}\b"),
    ("PyPI token", r"\bpypi-AgE[A-Za-z0-9_\-]{50,}"),
    ("SendGrid key", r"\bSG\.[A-Za-z0-9_\-]{22}\.[A-Za-z0-9_\-]{43}\b"),
    ("Twilio key", r"\bSK[0-9a-f]{32}\b"),
    ("DigitalOcean token", r"\bdo[opr]_v1_[a-f0-9]{64}\b"),
    ("Hugging Face token", r"\bhf_[A-Za-z0-9]{34,}\b"),
)

SAFE_VALUE = re.compile(r"(?i)^(?:[-+]?\d+(?:\.\d+)?|true|false|null|none|"
                        r"yes|no|\$\{?[A-Za-z_][A-Za-z0-9_]*\}?|\[masked\]|"
                        r"\*+|x+|\.\.\.|<[^>]*>)$")
# Words people write where a value goes in an example: the whole value,
# or a part of it.
PLACEHOLDERS = ("pass", "pwd", "secret", "token", "value", "here", "dummy",
                "test", "admin", "root", "user", "foo", "bar", "abc123")
PLACEHOLDER_PARTS = ("password", "passwd", "changeme", "example",
                     "placeholder", "redacted", "masked", "your")


def safe(value):
    """A value no rule masks: short, a number, a boolean, ``$VAR``,
    ``<placeholder>``, ``***``, ``[masked]``."""
    return len(value) < 3 or bool(SAFE_VALUE.match(value))


def placeholder(value):
    """``safe``, a ``$``/``%``/``{``/``<`` template, or an example word
    (``password``, ``changeme``, ``your-token``, ``xxxx``...)."""
    v = value.lower()
    return (safe(value) or value[:1] in "$%{<" or v in PLACEHOLDERS or
            any(w in v for w in PLACEHOLDER_PARTS) or
            set(v) <= set("x*.-_"))


_PATH_SEG = re.compile(r"[a-z0-9_.\-~]*")


def is_path(v):
    """Does ``v`` look like a file path (``/run/x``, ``./x``, ``~/x``,
    ``C:\\x``, ``a/b/c`` in lower case)?"""
    if not v or v[0] in "/.~" or v[1:3] == ":\\":
        return True
    return "/" in v and all(_PATH_SEG.fullmatch(s) for s in v.split("/"))


# Code and config names, not values: settings.SECRET_KEY, GH_TOKEN_2,
# my-api-token.
_DOTTED = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+"
                     r"(?:\(\))?")
_CONST = re.compile(r"[A-Z]+(?:_[A-Z0-9]+)+")
_WORDS = re.compile(r"[a-z]+(?:[_\-][a-z0-9]+)+")


def random_value(v):
    """Does ``v`` look like a generated secret rather than a word, path,
    number, URL, date or placeholder? 12+ characters, not a placeholder,
    not a path, not an ISO date or time, not a hex string under 16 (an
    abbreviated git SHA), and either three character classes (lower,
    upper, digit, other) or letters with digits."""
    if len(v) < 12 or placeholder(v) or "://" in v:
        return False
    if is_path(v):
        return False
    if _ISO_TIME.fullmatch(v) or (len(v) < 16 and _HEX.fullmatch(v)):
        return False        # a date or time; an abbreviated git SHA
    if _DOTTED.fullmatch(v) or _CONST.fullmatch(v) or _WORDS.fullmatch(v):
        return False
    low = any(c.islower() for c in v)
    up = any(c.isupper() for c in v)
    dig = any(c.isdigit() for c in v)
    other = any(not c.isalnum() for c in v)
    return low + up + dig + other >= 3 or ((low or up) and dig)


# ------------------------------------------------------------ context rules

_B64_40 = r"[A-Za-z0-9/+]{40}(?![A-Za-z0-9/+=])"
AWS_NAMED = re.compile(r"(?i)(?<![A-Za-z0-9_])aws_?secret_?(?:access_?)?key"
                       r"[\"']?\s{0,4}[:=]\s{0,4}[\"']?(" + _B64_40 + r")")
AWS_ID = re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")
_AWS_NEAR = re.compile(r"(?<![A-Za-z0-9/+=])" + _B64_40)
AWS_WINDOW = 300

# The password runs to the first '@' that is followed by a host (a name,
# or an IPv6 address in brackets), a port and then the end of the
# authority: a pasted password may hold an unencoded '/', '@', '#', '?' or
# ']' (postgres://app:ab/cd@db/x, mongodb://app:ab@cd@h). The user name
# may be empty (redis://:pw@host) or an e-mail address
# (smtp://me@example.com:pw@smtp.example.com).
URL_CRED = re.compile(r"\b[A-Za-z][A-Za-z0-9+.\-]{1,31}://"
                      r"[^\s:/?#\[\]\"'<>]{0,256}:"
                      r"([^\s\"'<>]{1,256}?)"
                      r"@(?=(?:[A-Za-z0-9.\-]{1,253}|"
                      r"\[[0-9A-Fa-f:.]{2,45}(?:%[A-Za-z0-9]{1,16})?\])"
                      r"(?::[0-9]{1,5})?(?![A-Za-z0-9.\-:@\[\]]))")
# http://localhost:8080/@user is a port and a path, not a password (also
# http://host:8080?next=a@b, http://host:8080#a@b).
_PORT_PATH = re.compile(r"[0-9]{1,5}[/?#]")
# A name made of a secret word (``password``, ``token``...) and other
# words joined by ``_``, ``-`` or ``.`` (``DB_PASSWORD``, ``aws.token``,
# ``api.key``) or in camelCase (``dbPassword``, ``passwordValue``,
# ``apiKeyProd``), with a number after the secret word (``PASSWORD2``,
# ``db_password1``), but not a longer word that contains one
# (``tokenizer``, ``secretary``, ``design``, ``monkey``, ``bypass``).
# ``pass`` counts only as a word of its own (``DB_PASS``, ``SMTP_PASS``,
# ``PASS2``), and in keytool's ``-storepass``/``-keypass``.
_WORDS_BEFORE = r"(?:[A-Za-z0-9]{1,20}[_.\-]){0,4}[A-Za-z0-9]{0,20}"
_WORDS_AFTER = (r"(?:[0-9]{1,4})?(?:[_.\-][A-Za-z0-9]{1,20}|"
                r"(?-i:[A-Z][a-z0-9]{1,19})){0,3}")
_SECRET_ALTS = (r"passw(?:or)?d|passphrase|pwd|secret|token|apikey|"
                r"credentials?|(?<![A-Za-z0-9])pass(?![A-Za-z])|"
                r"(?<![A-Za-z0-9])(?:src|dest)?(?:store|key)pass"
                r"(?![A-Za-z])|"
                r"(?:api|access|private|secret|signing|encryption|master|"
                r"client|app|license|deploy)[_.\-]?key")
_SECRET_WORD = r"(?:" + _SECRET_ALTS + r")"
# The name of an assignment, its words after the secret word captured
# (``after``): ``token_expires_at`` names a time, ``secret_id`` an id.
# A name starts only where one of the secret words' stems follows within
# its length: a cheap look first, so ordinary words fail fast.
_NAME = (r"(?=[A-Za-z0-9_.\-]{0,110}?(?:pass|pwd|secret|token|key|"
         r"credential))" + _WORDS_BEFORE + _SECRET_WORD +
         r"(?P<after>" + _WORDS_AFTER + r")")
_VALUE_CHARS = r"[^\s\"'`,;&|<>(){}\[\]]"
_VALUE = r"(?P<v>" + _VALUE_CHARS + r"{1,256})"
# A quote around a name: also escaped, as JSON inside a JSON string shows
# it (\"password\": in a log line, AWS SecretString, kubectl's
# last-applied-configuration), up to three levels (\\\").
_NAME_QUOTE = r"(?:\\{0,7}[\"'`])?"
# The opening quote of a value: a quote (escaped as above, or a triple
# quote), with a string-literal prefix (Python r"", b'', rb"", f"";
# bash $''; C# @"") and an opening parenthesis (password = ("...")).
# Where the value ends is found by :func:`_closing`, honouring escapes:
# a quoted value runs to its closing quote, whatever it holds.
_OPEN = (r"(?P<open>(?:\([ \t]{0,4})?"
         r"(?:[rbuf]{1,2}(?=[\"'])|\$(?=')|@(?=\"))?"
         r"(?P<bs>\\{0,7})(?P<q>\"\"\"|'''|[\"'`]))")
# A value after a separator: quoted (``open``; its end found in code) or
# not (``v``, which may be empty after a quote: the value is then read to
# its closing quote, or not at all).
_ANY_VALUE = _OPEN + r"?(?P<v>" + _VALUE_CHARS + r"{0,256})"
_FLAG_VALUE = r"(?:" + _OPEN + r"|(?!-))(?P<v>" + _VALUE_CHARS + r"{0,256})"
QUOTED_MAX = 256    # characters of a quoted value looked at
URL_QUERY = re.compile(r"(?i)[?&]" + _WORDS_BEFORE +
                       r"(?:" + _SECRET_ALTS + r"|key|auth|sig|"
                       r"signature)" + _WORDS_AFTER +
                       r"=([^&\s#\"'<>]{8,512})")
# A quoted value just ahead (with a prefix): a comma or a blank separates
# a name from it only then (define('NAME', 'v'), #define NAME "v",
# WITH PASSWORD 'v'), not from an unquoted word.
_QUOTED_AHEAD = (r"(?=(?:\([ \t]{0,4})?(?:[rbuf]{1,2}|\$|@)?\\{0,7}"
                 r"[\"'])")
# name=value, name: value, name := value, 'name' => 'value', name=`value`
# (aligned with up to 32 spaces), --name=value, a subscript
# (os.environ["NAME"] = v, [NAME]=v), a quoted value after a comma or a
# blank; starts only where a name can start (or at the dashes of a flag).
ASSIGN = re.compile(r"(?i)(?<![A-Za-z0-9_.\-])(?:--?)?" + _NAME +
                    _NAME_QUOTE + r"\]?(?:[ \t]{0,32}(?::=|=>|[:=])"
                    r"[ \t]{0,32}|[ \t]{0,4},[ \t]{0,4}" + _QUOTED_AHEAD +
                    r"|[ \t]{1,4}" + _QUOTED_AHEAD + r")" + _ANY_VALUE)
# --name value, -name value (a command-line flag and its value: keytool
# -storepass v)
FLAG = re.compile(r"(?i)(?<![A-Za-z0-9_.\-])--?" + _NAME +
                  r"[ \t]{1,4}" + _FLAG_VALUE)
# <password>value</password> (Maven settings.xml and other XML)
XML_ELEM = re.compile(r"(?i)<(?P<tag>" + _NAME + r")>[ \t]{0,8}" + _VALUE +
                      r"[ \t]{0,8}</(?P=tag)[ \t]{0,4}>")
# <add key="DbPassword" value="..."/>, <input name="password" value="...">,
# <property name="db.password" value="..."/>
XML_ATTR = re.compile(r"(?i)\b(?:name|key|id|property)[ \t]{0,4}=[ \t]{0,4}"
                      r"[\"']" + _NAME + r"[\"'][^<>]{0,200}?\bvalue"
                      r"[ \t]{0,4}=[ \t]{0,4}[\"']" + _VALUE + r"[\"']")
# name<TAB>value (a tab-separated line: config dumps, spreadsheets)
KV_TAB = re.compile(r"(?i)(?<![A-Za-z0-9_.\-])" + _NAME + _NAME_QUOTE +
                    r" {0,8}\t[ \t]{0,32}" + _ANY_VALUE)
# curl -u user:password, --user user:password (also --proxy-user)
CURL_USER = re.compile(r"(?<![A-Za-z0-9_.\-])(?:-u|--user|--proxy-user)"
                       r"(?:[ \t]{1,4}|=)[\"']?"
                       r"[^\s:\"'@]{1,64}:(?P<v>[^\s\"']{1,256})")
# A ~/.netrc entry: machine h login u password p (on one line or several)
NETRC = re.compile(r"(?i)\blogin[ \t]{1,8}[^\s]{1,256}\s{1,16}"
                   r"(?:account[ \t]{1,8}[^\s]{1,256}\s{1,16})?"
                   r"passw(?:or)?d[ \t]{1,8}(?P<v>[^\s]{1,256})")

# Words after a secret word that make the name describe the secret rather
# than hold it: token_expires_at, secret_id, token-refresh, password_hash.
META_WORDS = frozenset((
    "id", "ids", "at", "on", "ts", "time", "date", "timestamp", "expires",
    "expiry", "exp", "expiration", "issued", "ttl", "age", "lifetime",
    "count", "len", "length", "size", "max", "min", "limit", "name",
    "names", "type", "kind", "url", "uri", "endpoint", "host", "file",
    "path", "dir", "env", "var", "ref", "refresh", "rotation", "rotated",
    "reset", "sha", "hash", "digest", "fingerprint", "checksum", "prefix",
    "suffix", "hint", "format", "policy", "version", "rev", "commit",
    "header", "field", "param", "scope", "scopes", "issuer", "label",
    "changed", "created", "updated", "last", "mode", "rule", "rules",
    "flow", "store", "backend", "provider", "source", "status", "state",
    "error", "fix", "test", "tests", "doc", "docs", "uuid", "index"))
_HEX = re.compile(r"[0-9a-fA-F]+")
_UUID = re.compile(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}")
# ISO 8601 dates and times: 2026-11-27, 2026-11-27T10:37:22Z,
# 2026-11-27T10:00+01:00, 20261127T103722Z
_ISO_TIME = re.compile(r"\d{4}-?\d{2}-?\d{2}(?:[T_ ]\d{2}(?::?\d{2}){0,2}"
                       r"(?:[.,]\d{1,9})?(?:Z|[+-]\d{2}(?::?\d{2})?)?)?",
                       re.I)


def is_time(v):
    """Is ``v`` an ISO 8601 date or time (``2026-11-27T10:37:22Z``)?"""
    return _ISO_TIME.fullmatch(v) is not None


# The words of ``after``: split at _ . - and camelCase (``ExpiresAt``).
_AFTER_WORD = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|[0-9]+")


def meta_name(after):
    """Do the words after the secret word (``_expires_at``, ``-refresh``)
    say the name is about the secret rather than the secret itself?"""
    return any(w.lower() in META_WORDS for w in _AFTER_WORD.findall(after))


def assigned_secret(after, value):
    """Is ``value``, assigned to a secret-like name whose words after the
    secret word are ``after``, a secret? A random-looking value
    (:func:`random_value`), unless it is a hex string (a SHA, a hash) or a
    UUID and the name describes the secret (:func:`meta_name`):
    ``password: Q7x...`` and ``api_key: <uuid>`` are, ``secret_id: <uuid>``
    and ``fix token-refresh: <sha>`` are not."""
    if not random_value(value):
        return False
    if _HEX.fullmatch(value) or _UUID.fullmatch(value):
        return not meta_name(after)
    return True


# Two body lines of a PEM (64 per line) or OpenSSH (70) key, alone.
_KEY_LINE = r"[ \t]*(?:[A-Za-z0-9+/]{70}|[A-Za-z0-9+/]{64})[ \t]*"
KEY_PAIR = re.compile(r"(?m)^" + _KEY_LINE + r"\r?\n" + _KEY_LINE + r"$")
_B64_LINE = re.compile(r"[ \t]*[A-Za-z0-9+/=]{16,}[ \t]*\r?")


def _mixed(s):
    return (re.search(r"[A-Z]", s) is not None and
            re.search(r"[a-z]", s) is not None and
            re.search(r"[0-9]", s) is not None)


def _line_around(t, start, end):
    """The line before ``start`` and the line after ``end`` (no ends)."""
    a = t.rfind("\n", 0, max(0, start - 1))
    before = t[a + 1:max(0, start - 1)] if start > 0 else ""
    b = t.find("\n", end + 1)
    after = t[end + 1:b if b != -1 else len(t)] if end < len(t) else ""
    return before, after


def _key_pair(t, m):
    s = m.group(0)
    lines = s.split("\n")
    if not all(_mixed(x) for x in lines) or not re.search(r"[+/]", s):
        return False
    before, after = _line_around(t, m.start(), m.end())
    if _B64_LINE.fullmatch(before) or _B64_LINE.fullmatch(after):
        return False        # part of a longer block (KEY_BLOCK's case)
    if "-----BEGIN " in before or "-----END " in after:
        return False        # a certificate's or public key's whole body
    return True


def _closing(t, i, q, n):
    """Where the value opened by quote ``q`` (after ``n`` backslashes, an
    escaped quote) at ``i`` ends: the start of its closing quote (with
    its backslashes), or -1 when it is not closed on this line within
    :data:`QUOTED_MAX` characters. Escapes are honoured: inside ``"..."``
    a quote after an odd number of backslashes is part of the value; one
    level of escaping more (``\\"...\\"``) doubles that (``\\\\\\"`` is
    a quote inside, ``\\"`` the end)."""
    end = min(len(t), i + QUOTED_MAX + n + len(q))
    nl = t.find("\n", i, end)
    if nl != -1:
        end = nl
    period = 2 * (n + 1)
    j = i
    while True:
        k = t.find(q, j, end)
        if k == -1:
            return -1
        r = 0
        while r < 16 and k - r - 1 >= i and t[k - r - 1] == "\\":
            r += 1
        if r >= n and (r - n) % period == 0:
            return k - n
        j = k + 1


# A quoted value holding blanks is a password only when none of its words
# is a plain word (``"Q7x9 k2Lm..."``, not ``"see the vault"``).
_PLAIN_WORD = re.compile(r"[A-Za-z]+[.,:;!?]?")


def _quoted_ok(v):
    if not any(c.isspace() for c in v):
        return True
    words = v.split()
    return (0 < len(words) <= 4 and
            not any(_PLAIN_WORD.fullmatch(w) for w in words))


def value_span(t, m):
    """The span of the value of an assignment match ``m`` (groups ``v``
    and, when the value is quoted, ``open``/``bs``/``q``): a quoted value
    runs to its closing quote (:func:`_closing`); one that isn't closed is
    read as an unquoted one. None: no value."""
    gd = m.groupdict()
    if gd.get("q"):
        i = m.end("open")
        k = _closing(t, i, gd["q"], len(gd.get("bs") or ""))
        if k == i:
            return None               # "" (empty)
        if k > i:
            return (i, k) if _quoted_ok(t[i:k]) else None
    s, e = m.span("v")
    return (s, e) if e > s else None


def _assigned(rxs, t):
    out = []
    for rx in rxs:
        for m in rx.finditer(t):
            s = m.start()
            if s and invisible(t[s - 1], t[s - 2:s - 1]):
                continue    # inside a word (by​pass): the second
                #             look reads it whole
            span = value_span(t, m)
            # judged as it reads: an invisible character inside a date or
            # a dotted name doesn't make it random
            if span and assigned_secret(
                    m.groupdict().get("after") or "",
                    normalised_text(t[span[0]:span[1]])):
                out.append(span + ("password",))
    return out


def extra(t):
    """``[(start, end, kind)]`` found by the context rules (unsorted)."""
    out = []
    if "aws" in t.lower() or "AKIA" in t or "ASIA" in t:
        out += [m.span(1) + ("AWS secret key",) for m in AWS_NAMED.finditer(t)
                if _mixed(m.group(1))]
        for m in AWS_ID.finditer(t):
            lo = max(0, m.start() - AWS_WINDOW)
            for n in _AWS_NEAR.finditer(t, lo, m.end() + AWS_WINDOW):
                if _mixed(n.group(0)) and not (m.start() <= n.start() <
                                                m.end()):
                    out.append(n.span() + ("AWS secret key",))
    if "://" in t:
        out += [m.span(1) + ("URL password",) for m in URL_CRED.finditer(t)
                if not placeholder(m.group(1)) and
                not _PORT_PATH.match(m.group(1))]
    if "=" in t:
        out += [m.span(1) + ("URL token",) for m in URL_QUERY.finditer(t)
                if not placeholder(m.group(1)) and
                (random_value(m.group(1)) or len(m.group(1)) >= 16)]
    rxs = ((ASSIGN,) if "=" in t or ":" in t or '"' in t or "'" in t
           else ()) + \
        ((FLAG,) if "-" in t else ()) + \
        ((XML_ELEM, XML_ATTR) if "<" in t else ()) + \
        ((KV_TAB,) if "\t" in t else ()) + \
        ((CURL_USER,) if "-u" in t else ()) + \
        ((NETRC,) if "ogin" in t.lower() else ())
    if rxs:
        out += _assigned(rxs, t)
    out += [m.span() + ("private key",) for m in KEY_PAIR.finditer(t)
            if _key_pair(t, m)]
    return out


# ------------------------------------------------------------ normalising

# Characters (or escapes) the second look rewrites: anything non-ASCII, an
# ASCII control character other than the five that show as a blank or a
# line break (tab, LF, VT, FF, CR), a backslash-newline, a \uXXXX escape,
# a %XX escape.
_SPECIAL = re.compile(r"[^\t\n\x0b\x0c\r\x20-\x7e]+|\\\r?\n|"
                      r"\\u[0-9a-fA-F]{4}|%[0-9A-Fa-f]{2}")
_ASCII_CONTROL = re.compile(r"[\x00-\x08\x0e-\x1f\x7f]")
# Control characters (Cc) that show as a blank or a line break: they split
# a key the way a space does (and \x1c-\x1f, \x85 are str.split() blanks
# but show as nothing, so they are dropped).
_SHOWN_CONTROLS = frozenset("\t\n\x0b\x0c\r")
_KEY_CHARS = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
                 "0123456789+/=_-.")

# Unicode's Default_Ignorable_Code_Point (DerivedCoreProperties.txt):
# what a renderer shows as nothing, whatever the font. The Cf ones are
# also caught by category; the rest are the combining grapheme joiner,
# Hangul fillers, Khmer inherent vowels, Mongolian and other variation
# selectors, musical-symbol format marks, tags and the unassigned rest of
# those blocks.
_IGNORABLE_RANGES = (
    (0x00AD, 0x00AD), (0x034F, 0x034F), (0x061C, 0x061C),
    (0x115F, 0x1160), (0x17B4, 0x17B5), (0x180B, 0x180F),
    (0x200B, 0x200F), (0x202A, 0x202E), (0x2060, 0x206F),
    (0x3164, 0x3164), (0xFE00, 0xFE0F), (0xFEFF, 0xFEFF),
    (0xFFA0, 0xFFA0), (0xFFF0, 0xFFF8), (0x1BCA0, 0x1BCA3),
    (0x1D173, 0x1D17A), (0xE0000, 0xE0FFF))
_IGNORABLE = frozenset(chr(c) for lo, hi in _IGNORABLE_RANGES
                       for c in range(lo, hi + 1))
_MARKS = ("Mn", "Me")


def invisible(c, prev=""):
    """Is ``c`` dropped by the second look: a default-ignorable code point,
    any format character (Cf), a control character (Cc: C0, DEL and C1)
    other than tab, LF, VT, FF and CR, or a combining mark (Mn, Me) on a
    key character or another such mark (``prev``: the character before it
    as kept)? A terminal and the board show these as nothing, so a key
    split by one reads whole. A mark on a letter of a key is read past
    (``a\\u0301`` reads as ``a``); elsewhere (``é`` decomposed) it is
    kept."""
    if c in _IGNORABLE:
        return True
    cat = unicodedata.category(c)
    return (cat == "Cf" or (cat == "Cc" and c not in _SHOWN_CONTROLS) or
            (cat in _MARKS and prev in _KEY_CHARS))


def _rewrite(piece, prev=""):
    if piece[0] == "\\":
        if piece[1] in "\r\n":
            return ""
        c = chr(int(piece[2:], 16))
        if invisible(c, prev):
            return ""
        return c if c in _KEY_CHARS else piece
    if piece[0] == "%":
        c = chr(int(piece[1:], 16))
        return c if c in _KEY_CHARS else piece
    out = []
    for c in piece:
        if invisible(c, prev):
            continue
        n = unicodedata.normalize("NFKC", c)
        prev = n[-1:] or prev
        out.append(n)
    return "".join(out)


class Normalised:
    """``text`` as :func:`normalised` rewrites it, and the way back."""

    def __init__(self, text, pieces):
        # pieces: (orig start, orig end, replacement) in order
        self.text = text
        out, self._n, self._o, self._oe, self._rep = [], [], [], [], []
        pos = n = 0
        for s, e, rep in pieces:
            if s > pos:
                self._seg(n, pos, s, False)
                out.append(text[pos:s])
                n += s - pos
            self._seg(n, s, e, True)
            out.append(rep)
            n += len(rep)
            pos = e
        if pos < len(text):
            self._seg(n, pos, len(text), False)
            out.append(text[pos:])
        self.norm = "".join(out)

    def _seg(self, n, s, e, rep):
        self._n.append(n)
        self._o.append(s)
        self._oe.append(e)
        self._rep.append(rep)

    def _find(self, n):
        return max(0, bisect.bisect_right(self._n, n) - 1)

    def start(self, n):
        k = self._find(n)
        if self._rep[k]:
            return self._o[k]
        return self._o[k] + (n - self._n[k])

    def end(self, n):
        if n <= 0:
            return 0
        k = self._find(n - 1)
        if self._rep[k]:
            return self._oe[k]
        return self._o[k] + (n - self._n[k])

    def span(self, s, e):
        """The original span of the normalised span ``s:e``."""
        return self.start(s), self.end(e)


def normalised(text):
    """A :class:`Normalised` of ``text``, or None when the second look
    would see the same text (plain ASCII with no escapes and no control
    characters)."""
    if text.isascii() and "\\" not in text and "%" not in text and \
            not _ASCII_CONTROL.search(text):
        return None
    pieces = []
    for m in _SPECIAL.finditer(text):
        prev = text[m.start() - 1] if m.start() else ""
        rep = _rewrite(m.group(0), prev)
        if rep != m.group(0):
            pieces.append((m.start(), m.end(), rep))
    if not pieces:
        return None
    return Normalised(text, pieces)


def normalised_text(text):
    """``text`` as the second look sees it (:func:`normalised`)."""
    nz = normalised(text)
    return text if nz is None else nz.norm


def through(text, find):
    """``find(text)`` (``[(start, end, ...)]``) plus what ``find`` sees in
    the normalised text, mapped back to ``text``."""
    out = list(find(text))
    nz = normalised(text)
    if nz is not None:
        for f in find(nz.norm):
            s, e = nz.span(f[0], f[1])
            if e > s:
                out.append((s, e) + tuple(f[2:]))
    return out
