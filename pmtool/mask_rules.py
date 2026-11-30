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
  value="v"``, Dockerfile's ``ENV NAME v``, YAML block scalars, tags and
  anchors, ``name -> v``, prose (``the password is v``), and inside
  escaped JSON) whose value is a secret (:func:`assigned_secret`: a value
  after a secret's name is one unless it is plainly something else,
  :func:`plain`; every value read by one reader, :class:`Values`: a
  quoted value runs to its closing quote, an unquoted one to the next
  blank, any length), ``curl -uUSER:PW``, ``mysql -pPW``, SQL's
  ``IDENTIFIED BY v``, ``gh secret set N --body v``, ``redis-cli -a v``,
  and two private-key body lines alone (``sed -n 4,5p key.pem``).
  ``tests/test_mask_grammar.py`` enumerates the forms.
* :func:`standing` (masking-judge-every-token): every run of key
  characters judged by its value wherever it stands, so a prefix, name,
  separator or line shape no rule lists doesn't keep a generated key;
  hex, UUIDs and base64 data left to context; the one list is of what is
  kept. :func:`prefixed_key_lines` finds a key's body lines whatever
  prefix they have, :func:`continued` the lines a masked secret goes on
  to.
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

import base64
import binascii
import bisect
import unicodedata

from pmtool import lazy_re as re  # re.compile compiles on first use

# A key may be joined to a word by '_', '-', '.' or anything but a letter
# or digit (rotate_AKIA..., OLD_ghp_..., ghp_..._old): no letter or digit
# just before or after it, where ``\b`` would refuse '_'. _B2 goes after
# a key's first two characters (``"sk" + _B2``: no letter or digit before
# the ``sk``), so the regex engine still looks for those first.
_B2 = r"(?<![A-Za-z0-9]..)"
_E = r"(?![A-Za-z0-9])"
TOKEN_KINDS = (
    ("Stripe key", r"(?:sk|rk)" + _B2 + r"_(?:live|test)_[A-Za-z0-9]{24,}"),
    # Stripe's are letters and digits; Svix's (Clerk, Resend...) base64,
    # with + / and = padding (one starting with / needs both cases: not a
    # path)
    ("Stripe webhook secret",
     r"wh" + _B2 + r"sec_(?:[A-Za-z0-9+]|"
     r"/(?=[A-Za-z0-9+/]*[A-Z])(?=[A-Za-z0-9+/]*[a-z]))"
     r"[A-Za-z0-9+/]{23,}={0,2}"),
    # personal, deploy, runner, pipeline trigger, feed, incoming mail,
    # agent, OAuth app, SCIM, CI job and feature flag tokens; an upper-case
    # letter or digit in the first 20 (a lower-case slug such as
    # glrt-runner-for-the-docs is a name, not a token)
    ("GitLab token", r"gl" + _B2 +
                     r"(?:pat|dt|rt|ptt|ft|imt|agent|oas|soat|cbt|ffct)"
                     r"-(?=[a-z_\-]{0,19}[A-Z0-9])[A-Za-z0-9_\-]{20,}"),
    ("Slack token", r"xa" + _B2 + r"pp-\d-[A-Za-z0-9\-]{20,}"
                    r"|https://hooks\.slack\.com/services/T[A-Z0-9]{6,}/"
                    r"B[A-Z0-9]{6,}/[A-Za-z0-9]{20,}"),
    ("Google OAuth token", r"ya" + _B2 + r"29\.[0-9A-Za-z_\-]{20,}"),
    ("npm token", r"np" + _B2 + r"m_[A-Za-z0-9]{36}" + _E),
    ("PyPI token", r"py" + _B2 + r"pi-AgE[A-Za-z0-9_\-]{50,}"),
    ("SendGrid key", r"SG" + _B2 +
                     r"\.[A-Za-z0-9_\-]{22}\.[A-Za-z0-9_\-]{43}" + _E),
    ("Twilio key", r"SK" + _B2 + r"[0-9a-f]{32}" + _E),
    ("DigitalOcean token", r"do" + _B2 + r"[opr]_v1_[a-f0-9]{64}" + _E),
    ("Hugging Face token", r"hf" + _B2 + r"_[A-Za-z0-9]{34,}" + _E),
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


_TEMPLATE = re.compile(r"[$%][A-Za-z_{(]")


def _template(value):
    """Does ``value`` start a template: ``$NAME``, ``${..}``, ``$(..)``,
    ``%NAME%``, ``%(name)s``, ``{`` or ``<`` (``{{ .Values.x }}``, a JSON
    object, ``<token>``), not ``$7`r&|...``?"""
    return value[:1] in "{<" or _TEMPLATE.match(value) is not None


def placeholder(value):
    """``safe``, a ``$``/``%``/``{``/``<`` template (:func:`_template`),
    or an example word
    (``password``, ``changeme``, ``your-token``, ``xxxx``...)."""
    v = value.lower()
    return (safe(value) or _template(value) or v in PLACEHOLDERS or
            any(_written_part(value, v, w) for w in PLACEHOLDER_PARTS) or
            set(v) <= set("x*.-_"))


def _written_part(value, low, w):
    """Is the example word ``w`` in ``value`` (``low``: lower case) as a
    word is written: in one case or in capitalised words (``your-token``,
    ``YOUR_PASSWORD``, ``ChangeMe``), not mixed into generated letters
    (``P2weq!yoUrA$``)?"""
    i = low.find(w)
    while i != -1:
        p = value[i:i + len(w)]
        if p.islower() or p.isupper() or all(
                _wordlike(h) for h in _HUMP.findall(p)):
            return True     # (ChangeMe, PassWord: words run together)
        i = low.find(w, i + 1)
    return False


_PATH_SEG = re.compile(r"[a-z0-9_.\-~]*")
_URL_START = re.compile(r"(?<![A-Za-z0-9+.\-])[A-Za-z][A-Za-z0-9+.\-]{0,31}"
                        r"://[^\s]")


def _url(v):
    """Does ``v`` hold a URL: a scheme, ``://`` and more (not
    ``7v;5ob#QW://``)?"""
    return "://" in v and _URL_START.search(v) is not None
_LETTERS = re.compile(r"[a-z]+")
# ~, ~/x, ~user/x; ./x, ../x, .env, .ssh/config (not ~htf;x or .Ab3#...)
_HOME_OR_DOT = re.compile(r"~(?:/|\Z|[A-Za-z_][\w.\-]*(?:/|\Z))|"
                          r"\.\.?(?:/|\Z)|\.[\w\-]+(?:[./]|\Z)")
_ALNUMS = re.compile(r"[A-Za-z0-9]+")
_SWITCH = re.compile(r"[a-z](?=[0-9])|[0-9](?=[a-z])")
# What Windows refuses in a file name (C:\\x"d>k is no path)
_WIN_REFUSED = frozenset("<>:\"|?*")


def is_path(v):
    """Does ``v`` look like a file path (``/run/x``, ``./x``, ``~/x``,
    ``.env``,
    ``C:\\x``, ``a/b/c`` in lower case, its names words or short:
    not ``vcgtp/n1iazx``)?"""
    if not v or v[0] == "/" or _HOME_OR_DOT.match(v) or (
            v[1:3] == ":\\" and v[0].isalpha() and
                                  _WIN_REFUSED.isdisjoint(v[3:]) and
                                  _win_name_start(v[3:]) and
                                  all(code_name(r) or r.isdigit() for r in
                                      _ALNUMS.findall(v[3:]))):
        return True
    return "/" in v and all(_PATH_SEG.fullmatch(s) and _path_name(s)
                            for s in v.split("/"))


def _win_name_start(rest):
    """Does ``rest`` (after ``C:\\``, a second backslash as JSON escapes
    it) start with a name, or end there?"""
    rest = rest.lstrip("\\")
    return not rest or rest[0].isalnum() or rest[0] in "._$"


def _path_name(s):
    """Is ``s`` (lower case) a name in a path: its letter runs words,
    abbreviations or short (``k8s``, ``usr``, ``x86_64``), letters and
    digits not alternating as generated ones do (``c0p2k``, ``bh9ftj9``)?"""
    if len(_SWITCH.findall(s)) > 3:
        return False
    return all(len(r) <= 2 or r in _ABBREV or
               (len(r) == 3 and _VOWEL.search(r) is not None) or
               (len(r) > 3 and _wordlike(r))
               for r in _LETTERS.findall(s))


# Code and config names, not values: settings.SECRET_KEY, GH_TOKEN_2,
# my-api-token.
_DOTTED = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+"
                     r"(?:\(\))?")
_CONST = re.compile(r"[A-Z]+(?:_[A-Z0-9]+)+")
_WORDS = re.compile(r"[a-z]+(?:[_\-][a-z0-9]+)+")


def _slug(v):
    """Is ``v`` a lower-case slug (``add-login-page``, ``db_primary``)? Not
    a UUID whose first group is hex letters (``ebfabdeb-7e55-47b4-...``):
    a UUID is one whatever its groups hold, judged by its context (a
    secret's name before it, :func:`assigned_secret`), not by the luck of
    its first group."""
    return _WORDS.fullmatch(v) is not None and _UUID.fullmatch(v) is None
_DIGIT = re.compile(r"\d")
_IDENT = re.compile(r"[A-Za-z_$][\w$]*")
_HUMP = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|[0-9]+")
# Short names code writes without a vowel or with rare letter pairs
_ABBREV = frozenset((
    "http", "https", "html", "xml", "sql", "ssh", "tcp", "udp", "dns",
    "rpc", "jwt", "pgp", "gpg", "smtp", "ftp", "cfg", "ctx", "cmd", "pwd",
    "pw", "kv", "std", "str", "src", "dst", "tmp", "msg", "mgr", "svc",
    "db", "js", "ts", "fs", "ns", "pk", "sk", "rx", "re", "os", "usr",
    "lib", "pm", "qa", "npm", "pnpm", "nvm", "gcp", "k8s", "crt", "pem",
    "rsa", "ssl", "tls", "gpg", "cdn", "www", "lst"))


def code_name(p):
    """Is ``p`` a name code uses (``os``, ``environ``, ``getSecret``,
    ``SECRET_KEY``, ``dbPassword``, ``XMLHttpRequest``), not letters a
    generator mixed (``qg4Z66``, ``eMWbyo``, ``NrUk``, ``Jdx``)? An
    identifier of one case whose words are short or pronounceable, or in
    camelCase whose parts are words (:func:`_wordlike`), abbreviations
    (2 to 5 capitals, :data:`_ABBREV`) or numbers; one capital ends it
    (``pointX``)."""
    if not _IDENT.fullmatch(p):
        return False
    words = [w for w in p.replace("$", "_").split("_") if w]
    if p.lower() == p or p.upper() == p:
        # (each run of letters: b64encode is b and encode)
        return all(len(r) <= 3 or r.lower() in _ABBREV or
                   _pronounceable(r.lower())
                   for w in words for r in _LETTER_RUN.findall(w))
    for w in words:
        humps = _HUMP.findall(w)
        if sum(map(len, humps)) != len(w):
            return False
        for i, h in enumerate(humps):
            if h.isdigit() or h.lower() in _ABBREV:
                continue
            if h.isupper() and (2 <= len(h) <= 5 or i == len(humps) - 1):
                continue
            if not _wordlike(h):
                return False
    return True


def _dotted(v):
    """A dotted name of code (``settings.SECRET_KEY``, ``os.environ``,
    ``cfg.dbPassword()``): :data:`_DOTTED`, each part a :func:`code_name`
    (``eMWbyo.NrUk`` is a generated value with a '.' in it)."""
    return _DOTTED.fullmatch(v) is not None and all(
        code_name(p) for p in v[:-2 if v.endswith("()") else None]
        .split("."))


def random_value(v, length=None):
    """Does ``v`` look like a generated secret rather than a word, path,
    number, URL, date or placeholder? 12+ characters, not a placeholder,
    not a path, not an ISO date or time, not a hex string under 16 (an
    abbreviated git SHA), and either three character classes (lower,
    upper, digit, other) or letters with digits. A value holding blanks
    is random when one of its words is (``Fix the login page`` is not).
    ``length``: the length to judge it at, when that is not its own (a
    value read without its closing punctuation)."""
    if (len(v) if length is None else length) < 12:
        return False
    if _WS.search(v):
        return any(random_value(w) for w in v.split())
    if placeholder(v) or _url(v):
        return False
    if is_path(v):
        return False
    if _ISO_TIME.fullmatch(v) or (len(v) < 16 and _HEX.fullmatch(v)):
        return False        # a date or time; an abbreviated git SHA
    if _dotted(v) or _CONST.fullmatch(v) or _slug(v):
        return False
    # string methods, not a loop per character: a value is judged on up
    # to VALUE_JUDGED characters, once per name
    low = v.upper() != v
    up = v.lower() != v
    dig = _DIGIT.search(v) is not None
    other = not v.isalnum()
    return low + up + dig + other >= 3 or ((low or up) and dig)


# What is plainly not a secret, whatever comes before it (the explicit
# list :func:`plain` checks): words, numbers and the punctuation between
# words (``read:org,repo``, ``Sprint 15, Sprint 16``, ``(Home/Docs)``),
# text that is mostly words (code, a regex: ``meta[name="pm-token"]``,
# ``missing|wrong``), an e-mail address, besides what
# :func:`random_value` already refuses (placeholders, paths, URLs, dates,
# short SHAs, dotted and constant names, lower-case slugs).
_OPENERS = "([{<\"'`_$@-"
_CLOSERS = ")]}>\"'`.,;:!?=-_+"
_WORD_SEP = r"(?:[-_./:,;+' ]{1,2})"
_WORDS_VALUE = re.compile(r"[A-Za-z0-9]+(?:" + _WORD_SEP + r"[A-Za-z0-9]+)*")
_ALNUM_RUN = re.compile(r"[A-Za-z0-9]+")
_LETTER_RUN = re.compile(r"[A-Za-z]+")
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9.\-]{1,253}"
                    r"\.[A-Za-z]{2,24}")


def _a_word(p):
    """Is ``p`` (letters or digits) a number or a word: one case or
    capitalised, pronounceable (:func:`_pronounceable`; one letter goes)?
    Words run together in mixed case (``CorrectHorseBattery``) are not
    plain: a secret after a secret's name, kept after one that describes
    it (:func:`assigned_secret`)."""
    if p.isdigit():
        return True
    if not p.isalpha():
        return False
    if not (p.islower() or p.isupper() or (p[0].isupper() and
                                           p[1:].islower())):
        return False        # words run together: see assigned_secret
    return len(p) == 1 or _pronounceable(p.lower())


_NOT_CODE = re.compile(r"[!@#%&~]")


def _wordy(v):
    """Are most of the letters of ``v`` (letters of one case and symbols)
    in words: runs of three letters or more that can be words
    (``meta[name="pm-write-token"]``, ``(?:or)?d|passphrase|secret``): 70%
    of them in runs of four letters or more that can be words, not the
    short runs of a generated value (``[KG#+`#G!P&!``); and none of ``! @
    # % & ~``, which code and regexes seldom hold and generators do?"""
    if _NOT_CODE.search(v):
        return False        # ! @ # % &: a generated value's, not code's
    runs = _LETTER_RUN.findall(v)
    total = sum(map(len, runs))
    # (a word's letter pairs too, :func:`_wordlike`: cojq is no word)
    good = sum(len(r) for r in runs
               if len(r) >= 4 and _pronounceable(r.lower()) and
               _wordlike(r))
    return total > 0 and good * 10 >= total * 7


_CAPS_SEPS = frozenset("_-.:/|,;+= ()[]{}'\"")


def plain(v):
    """Is ``v`` plainly not a secret: a placeholder, path, URL, date,
    number, short SHA, a dotted or constant name, a slug, an e-mail
    address, words and numbers with the punctuation between words
    (:func:`_a_word` for each), or symbols and letters of one case that
    are mostly words (:func:`_wordy`)? Up to two brackets, quotes or
    ``_ $ @ -`` before it and three closing marks after it are read past.
    The explicit list of what a value after a secret's name may be and
    stay."""
    core = v
    n = 0
    while core and core[0] in _OPENERS and n < 2:
        core, n = core[1:], n + 1
    # a path start once brackets or quotes are read past ("./x", (~/x)),
    # not once '-', '_', '$' or '@' are (-.VI`O/Q...)
    path_ok = all(c in "([{<\"'`" for c in v[:len(v) - len(core)])
    n = 0
    while core and core[-1] in _CLOSERS and n < 3:
        core, n = core[:-1], n + 1
    if not core:
        return placeholder(v)
    if _UUID.fullmatch(core):
        return False        # by its context, whatever its groups read as
    if placeholder(core) or placeholder(v) or _url(core) or \
            (is_path(core) if path_ok else is_path(v)) or \
            _ISO_TIME.fullmatch(core) or \
            (len(core) < 16 and _HEX.fullmatch(core)) or \
            _dotted(core) or _CONST.fullmatch(core) or \
            _slug(core) or _EMAIL.fullmatch(core):
        return True
    if _WORDS_VALUE.fullmatch(core) and \
            all(_a_word(p) for p in _ALNUM_RUN.findall(core)):
        return True
    # (in capitals, with the marks between words and code's brackets and
    # quotes only: EFADCRM$(ZEW is generated)
    return not core.isalnum() and (core.lower() == core or (
        core.upper() == core and _CAPS_SEPS.issuperset(
            c for c in core if not c.isalnum()))) and _wordy(core)


def secret_value(v, length=None):
    """Is ``v``, read after a secret's name, the secret? Yes when it looks
    generated (:func:`random_value`) or, 12 characters or more, is not
    plainly something else (:func:`plain`): letters only in mixed case
    (``FtLjnjzXbSZC``), one case with symbols (``[KG#+`#G!P&!``) are
    secrets too. Under 12 characters: kept (``hunter2``, ``required``).
    ``length``: as for :func:`random_value`."""
    if (len(v) if length is None else length) < 12:
        return False
    return random_value(v, length) or not plain(v)


# ------------------------------------------------------------ context rules

_B64_40 = r"[A-Za-z0-9/+]{40}(?![A-Za-z0-9/+=])"
AWS_NAMED = re.compile(r"(?i)(?<![A-Za-z0-9_])aws_?secret_?(?:access_?)?key"
                       r"[\"']?\s{0,4}[:=]\s{0,4}[\"']?(" + _B64_40 + r")")
AWS_ID = re.compile(r"A(?<![A-Z0-9]A)(?:KIA|SIA)[0-9A-Z]{16}(?![A-Z0-9])")
_AWS_NEAR = re.compile(r"(?<![A-Za-z0-9/+=])" + _B64_40)
AWS_WINDOW = 300

# The password runs to the first '@' that is followed by a host (a name,
# or an IPv6 address in brackets), a port and then the end of the
# authority: a pasted password may hold an unencoded '/', '@', '#', '?' or
# ']' (postgres://app:ab/cd@db/x, mongodb://app:ab@cd@h). The user name
# may be empty (redis://:pw@host) or an e-mail address
# (smtp://me@example.com:pw@smtp.example.com).
# The host must end the authority: a path, query or fragment, a blank, a
# quote or bracket that ends the URL in text, the end, or prose
# punctuation or Markdown emphasis before a blank or the end
# (postgres://a:b@db.example.com., **redis://:pw@cache**),
# or a comma and the next host (mongodb://a:b@h1:27017,h2:27017/db); a
# host may hold '_' (a compose service: db_primary);
# so in a:pw@abc!x@db.example.com the '@abc' is part of the password, '!'
# not being an end. User and password: up to 1024 characters (a bound
# for linear time, far past any real one); the password may hold any
# character but a blank (see _url_password).
_URL_HOST = (r"(?:[A-Za-z0-9._\-]{1,253}|"
             r"\[[0-9A-Fa-f:.]{2,45}(?:%[A-Za-z0-9]{1,16})?\])")
# (also a backslash: an escaped quote, \"redis://:pw@cache\" in escaped
# JSON; and '|': a markdown table cell)
_URL_TAIL = r"(?:[\s\"'<>`|]|\\(?=[\"'])|\Z)"
# Markdown emphasis closing right after the host (**url**, ~~url~~,
# *url*): one to three '*' or one or two '~', with prose punctuation
# around them, then a blank, a quote, '|' or the end, as prose
# punctuation alone ends it ('*' and '~' are no host's characters).
_URL_END = (r"(?::[0-9]{1,5})?"
            r"(?:[/?#\s\"'<>`|]|\\(?=[\"'])|\Z|"
            r"[.,;:!?)\]]+" + _URL_TAIL + r"|"
            r"[.,;:!?)\]]*(?:\*{1,3}|~{1,2})[.,;:!?)\]]*" + _URL_TAIL + r"|"
            r"," + _URL_HOST + r")")
URL_CRED = re.compile(r"\b[A-Za-z][A-Za-z0-9+.\-]{1,31}://"
                      r"[^\s:/?#\[\]\"'<>]{0,1024}:"
                      r"(\S{1,1024}?)"
                      r"@(?=" + _URL_HOST + _URL_END + r")")
# A later '@' and host in the same word: the password's end when the host
# first read has a capital letter (hosts are written in lower case: in
# app:g-uun@NEo9MiZV?U@db.example.com the '@NEo9MiZV' is the password's)
_HOST_AT = re.compile(r"(" + _URL_HOST + r")")
_LATER_AT = re.compile(r"@(?=(" + _URL_HOST + r")" + _URL_END + r")")
_UPPER = re.compile(r"[A-Z]")
_BLANK_OR_QUOTE = re.compile(r"[\s\"'<>`]")
_BLANK = re.compile(r"\s")
_QUOTE = re.compile(r"[\"'`]")
# http://localhost:8080/@user is a port and a path, not a password (also
# http://host:8080?next=a@b, http://host:8080#a@b, "http://host:8080",
# "a@b"); a path is in lower case (1#QMeMpPK&%i@db... is a password).
_PORT_PATH = re.compile(r"[0-9]{1,5}[/?#\"'<>`]")
_LOWER_PATH = re.compile(r"[a-z0-9._~\-/?#=&+%:!$*,;]*")
# A password holding a quote, '<', '>' or '`' must look generated: they
# also end a URL in text and HTML ("https://x:y","b":"c@d.com").
_URL_ENDS = re.compile(r"[\"'<>`]")


def _port_path(v):
    m = _PORT_PATH.match(v)
    if m is None:
        return False
    if v[m.end() - 1] in "/?#":
        return _LOWER_PATH.fullmatch(v, m.end()) is not None
    # ("http://host:8080","a@b": what follows judged at the whole's
    # length, without a path start: 6<s@G&>#/@_- is a password)
    rest = v[m.end():]
    return not random_value(rest.lstrip("/.~") or rest, len(v))


def _url_password(v, ported=False):
    """Is ``v``, read as a URL's password, one? ``ported``: it ends at a
    dotted host and a port (``@db.example.com:5432``), so a quote, ``<``,
    ``>`` or backquote in it is the password's, not the end of the URL in
    text: judged as a value after a secret's name (:func:`secret_value`)
    rather than only when it looks generated; and a port and path at its
    start (``8#jlnl...``) are the password's, the port being after the
    host."""
    if placeholder(v) or (not ported and _port_path(v)):
        return False
    if _URL_ENDS.search(v) is None:
        return True
    return secret_value(v) if ported else random_value(v)


def _ported(t, i):
    """Is the host after the '@' at ``i`` dotted, with a port?"""
    h = _HOST_AT.match(t, i + 1)
    return h is not None and "." in h.group(1) and \
        _PORT.match(t, h.end()) is not None


_PORT = re.compile(r":[0-9]{1,5}")


def _odd_next_host(t, i):
    """Is the host read first (ending at ``i``) followed, after its port,
    by ``,`` and a next host holding a capital (hosts are written in lower
    case: not mongodb's ``h1:27017,h2``)?"""
    p = _PORT.match(t, i)
    j = p.end() if p else i
    if not t.startswith(",", j):
        return False
    n = _HOST_AT.match(t, j + 1)
    return n is not None and _UPPER.search(n.group(1)) is not None


def url_passwords(t):
    """``[(start, end)]`` of the URL passwords in ``t``
    (``scheme://user:password@host``): see URL_CRED, _LATER_AT."""
    out = []
    for m in URL_CRED.finditer(t):
        s, e = m.span(1)
        h = _HOST_AT.match(t, e + 1)
        host = h.group(1) if h else "["
        # the host read first can't be one: a capital, a '.' or '-' at an
        # end (@.r\...), or a next host with a capital (@z.0x,FAWmBF@...)
        upper = (_UPPER.search(host) is not None or
                 host[:1] in ".-_" or host[-1:] in ".-_" or
                 (h is not None and _odd_next_host(t, h.end())))
        if host[:1] != "[" and (upper or "." not in host):
            # up to the next blank; past a quote only when the host read
            # first can't be one (not the next JSON string) or a dotted
            # host and a port end the authority (app:ogJ@x?"-2;EQ@
            # db.example.com:5432: the password's quote), unless another
            # URL starts between
            stop = _BLANK.search(t, h.end())
            stop = stop.start() if stop else len(t)
            quote = _QUOTE.search(t, h.end(), stop)
            quote = quote.start() if quote else stop
            first = -1
            for later in _LATER_AT.finditer(t, h.end(), stop):
                lh = later.group(1)
                port = "." in lh and t.startswith(":", later.end(1))
                if later.start() > quote and not upper and not (
                        port and "://" not in t[h.end():later.start()]):
                    continue
                if _UPPER.search(lh) is None and (upper or port):
                    # a dotted host with a port first (UH@O8Qek|V@s?$;N#H
                    # ...@db.example.com:5432), else the first host
                    if port:
                        first = later.start()
                        break
                    if first == -1:
                        first = later.start()
            if first != -1:
                e = first
        elif not _ported(t, e):
            # a dotted host read first without a port, and a later '@' in
            # the same word before a dotted host and a port: that one ends
            # the authority (su2:U'm@k.hnra/r84>~@db.example.com:5432)
            stop = _BLANK.search(t, e)
            stop = stop.start() if stop else len(t)
            for later in _LATER_AT.finditer(t, e + 1, stop):
                if "." in later.group(1) and \
                        _UPPER.search(later.group(1)) is None and \
                        _PORT.match(t, later.end(1)) and \
                        "://" not in t[e:later.start()]:
                    e = later.start()
                    break
        if _url_password(t[s:e], _ported(t, e)):
            out.append((s, e))
    return out


# A name made of a secret word (``password``, ``token``...) and other
# words joined by ``_``, ``-`` or ``.`` (``DB_PASSWORD``, ``aws.token``,
# ``api.key``) or in camelCase (``dbPassword``, ``passwordValue``,
# ``apiKeyProd``), with a number after the secret word (``PASSWORD2``,
# ``db_password1``), but not a longer word that contains one
# (``tokenizer``, ``secretary``, ``design``, ``monkey``, ``bypass``).
# ``pass`` counts only as a word of its own (``DB_PASS``, ``SMTP_PASS``,
# ``PASS2``), and in keytool's ``-storepass``/``-keypass``.
# Up to 8 words of up to 40 characters before the secret word
# (SPRING_DATASOURCE_HIKARI_PRIMARY_DB_PASSWORD), 5 after: bounds for
# linear time, past any real name.
_WORDS_BEFORE = r"(?:[A-Za-z0-9]{1,40}[_.\-]){0,8}[A-Za-z0-9]{0,40}"
_WORDS_AFTER = (r"(?:[0-9]{1,4})?(?:[_.\-][A-Za-z0-9]{1,40}|"
                r"(?-i:[A-Z][a-z0-9]{1,39})){0,5}")
# ``pw``, ``auth`` (docker's config.json, .npmrc's ``_auth``) and ``salt``
# (wp-config's NONCE_SALT) count only as words of their own (``DB_PW``,
# ``--pw``, ``_auth``; not ``oauth``, ``author``, ``saltstack``);
# ``sshpass``'s own variable is SSHPASS; wp-config's keys are AUTH_KEY,
# SECURE_AUTH_KEY, LOGGED_IN_KEY, NONCE_KEY; Azure's AccountKey; HMAC_KEY.
_SECRET_ALTS = (r"passw(?:or)?d|passphrase|pwd|secret|token|apikey|"
                r"credentials?|(?<![A-Za-z0-9])pass(?![A-Za-z])|"
                r"(?<![A-Za-z0-9])(?:src|dest)?(?:store|key)pass"
                r"(?![A-Za-z])|"
                r"(?<![A-Za-z0-9])(?:pw|auth|salt)(?![A-Za-z])|"
                r"sshpass(?![A-Za-z])|"
                r"(?:api|access|private|secret|signing|encryption|master|"
                r"client|app|license|deploy|account|auth|nonce|hmac|"
                r"logged[_.\-]?in)[_.\-]?key")
_SECRET_WORD = r"(?:" + _SECRET_ALTS + r")"
# The name of an assignment, its words after the secret word captured
# (``after``): ``token_expires_at`` names a time, ``secret_id`` an id.
# A name starts only where one of the secret words' stems follows within
# its length: a cheap look first, so ordinary words fail fast.
_NAME = (r"(?=[A-Za-z0-9_.\-]{0,400}?(?:p(?:ass|w)|s(?:ecret|alt)|token|"
         r"key|auth|credential))" + _WORDS_BEFORE + r"(?P<word>" +
         _SECRET_WORD + r")" +
         r"(?P<after>" + _WORDS_AFTER + r")")
# A quote around a name: also escaped, as JSON inside a JSON string shows
# it (\"password\": in a log line, AWS SecretString, kubectl's
# last-applied-configuration), up to four levels (15 backslashes).
_NAME_QUOTE = r"(?:\\{0,15}[\"'`])?"
# The opening quote of a value: a quote (escaped as above, or a triple
# quote), with a string-literal prefix (Python r"", b'', rb"", f"";
# bash $''; C# @"") and an opening parenthesis (password = ("...")).
# Where the value ends is found by :meth:`Values.closing`, honouring escapes:
# a quoted value runs to its closing quote, whatever it holds.
_OPEN = (r"(?P<open>(?:\([ \t]{0,4})?"
         r"(?:[rbuf]{1,2}(?=[\"'])|\$(?=')|@(?=\"))?"
         r"(?P<bs>\\{0,15})(?P<q>\"\"\"|'''|[\"'`]))")
# Every rule below matches a name and what separates it from its value,
# and stops where the value starts (``v``, empty): one reader,
# :class:`Values`, reads every value (quoting, escapes, where an unquoted
# one ends, any length), so a new value shape is handled once.
_ANY_VALUE = _OPEN + r"?(?P<v>)"
# (a flag's value may start with one '-': a generated password can; the
# next flag, --host, is not random)
_FLAG_VALUE = (r"(?:" + _OPEN + r"|(?!(?-i:--[a-z][a-z0-9\-]*)(?:[= \t]|\Z)|"
               r"--[ \t]|--\Z|-[ \t]|-\Z))(?P<v>)")
VALUE_JUDGED = 256   # characters of a value judged; the whole is masked
URL_QUERY = re.compile(r"(?i)[?&]" + _WORDS_BEFORE +
                       r"(?:" + _SECRET_ALTS + r"|key|auth|sig|"
                       r"signature)" + _WORDS_AFTER +
                       r"=([^&\s#\"'<>]{8,})")
# A quoted value just ahead (with a prefix): a comma or a blank separates
# a name from it only then (define('NAME', 'v'), #define NAME "v",
# WITH PASSWORD 'v'), not from an unquoted word.
_QUOTED_AHEAD = (r"(?=(?:\([ \t]{0,4})?(?:[rbuf]{1,2}|\$|@)?\\{0,15}"
                 r"[\"'])")
# name=value, name: value, name := value, 'name' => 'value', name=`value`
# (aligned with any number of blanks), --name=value, a subscript
# (os.environ["NAME"] = v, [NAME]=v), a quoted value after a comma or a
# blank; starts only where a name can start (or at the dashes of a flag).
# A YAML tag or anchor before the value, after ':' (password: !!str v,
# password: &pw v, !Ref, !secret): a lower-case or capitalised word, then
# a blank.
_TAGS = (r"(?:(?-i:!!?[a-z][a-z_]{0,29}|![A-Z][a-z]{1,15}|"
         r"&[a-z][a-z0-9_\-]{0,63})[ \t]+){0,2}")
# A YAML block or folded scalar: the value on the next, indented line
# (password: |, password: >-)
_BLOCK = r"(?:[|>][+\-]?[1-9]?[+\-]?[ \t]*\r?\n[ \t]+)?"
# Prose: the database password is v, the token was v, the secret has been
# set to v
_PROSE = (r"[ \t]+(?:(?:is|was|has[ \t]+been|will[ \t]+be)[ \t]+"
          r"(?:set|changed|reset)[ \t]+to|is|was|will[ \t]+be)[ \t]*:?[ \t]+")
# Separators as a class, not a list: two to four marks holding '=' or ':'
# (?=, +=, ||=, ??=, ::, ==>, :=), R's <- and <<-, or one mark outside
# ASCII (≔, ↦); not a table's '|' alone, & ; , . $ % @ # * or brackets,
# which start an entity, a template or a tag, or end a sentence
_SEP_MARKS = r"[\u2190-\u2bff]"
_SEP_MARKS2 = (r"(?:<<?-|(?=[=:?|+\-~!^/>]{2,4}(?![=:?|+\-~!^/>]))"
               r"[?|+\-~!^/]{0,3}[=:][=:?|+\-~!^/>]{0,3})")
# (``sep``: what separates name and value, for the ``=>`` case in
# :meth:`Values.span`)
ASSIGN = re.compile(r"(?i)(?<![A-Za-z0-9_.\-])(?:--?|_{1,2})?" + _NAME +
                    _NAME_QUOTE + r"\]?(?P<sep>[ \t]*" + _SEP_MARKS2 +
                    r"[ \t]*(?=\S)|[ \t]*(?::=|=>|->|=|"
                    r":[ \t]*" + _TAGS + _BLOCK + r")[ \t]*" +
                    r"|[ \t]*,[ \t]*" + _QUOTED_AHEAD +
                    r"|[ \t]+" + _QUOTED_AHEAD + r"|" + _PROSE +
                    # any other separator: a run of up to four marks
                    # (R's <-, ?=, ||=, ??=, ≔, ::, | in a table)
                    r"|[ \t]*" + _SEP_MARKS + r"[ \t]*(?=\S))" +
                    _ANY_VALUE)
# Dockerfile's legacy ENV NAME value (a blank, not '=')
ENV_SPACE = re.compile(r"(?<![A-Za-z0-9_.\-])ENV[ \t]+(?i:" + _NAME +
                       r")[ \t]+(?!=)" + _ANY_VALUE)
# SQL: CREATE USER u IDENTIFIED BY 'v' (MySQL, Oracle: also unquoted),
# IDENTIFIED WITH plugin BY 'v'
SQL_IDENTIFIED = re.compile(r"(?i)\bidentified[ \t]+(?:with[ \t]+"
                            r"[A-Za-z0-9_]{1,64}[ \t]+)?by[ \t]+" +
                            _ANY_VALUE)
# gh secret set NAME --body v (or -b v): the value of a secret, whatever
# its name
GH_SECRET = re.compile(r"\bgh[ \t]+secret[ \t]+set[ \t][^\n]{0,300}?"
                       r"(?<![A-Za-z0-9_\-])(?:--body|-b)(?:[ \t]+|=)" +
                       _FLAG_VALUE)
# redis-cli -a v (redis-cli's password flag)
REDIS_A = re.compile(r"\bredis-cli[ \t][^\n]{0,300}?(?<![A-Za-z0-9_\-])"
                     r"-a[ \t]+" + _FLAG_VALUE)
# --name value, -name value (a command-line flag and its value: keytool
# -storepass v)
FLAG = re.compile(r"(?i)(?<![A-Za-z0-9_.\-])--?" + _NAME +
                  r"[ \t]+" + _FLAG_VALUE)
# <password>value</password> (Maven settings.xml and other XML): the value
# is read up to the next '<', which must close the element
XML_ELEM = re.compile(r"(?i)<(?P<tag>" + _NAME + r")>[ \t]*(?P<v>)")
# <add key="DbPassword" value="..."/>, <input name="password" value="...">,
# <property name="db.password" value="..."/>
XML_ATTR = re.compile(r"(?i)\b(?:name|key|id|property)[ \t]{0,4}=[ \t]{0,4}"
                      r"[\"']" + _NAME + r"[\"'][^<>]{0,200}?\bvalue"
                      r"[ \t]*=[ \t]*(?P<open>(?P<bs>)(?P<q>[\"']))(?P<v>)")
# name<TAB>value (a tab-separated line: config dumps, spreadsheets)
KV_TAB = re.compile(r"(?i)(?<![A-Za-z0-9_.\-])" + _NAME + _NAME_QUOTE +
                    r" *\t[ \t]*" + _ANY_VALUE)
# curl -u user:password, -uuser:password (curl takes it joined), --user
# user:password (also --proxy-user)
CURL_USER = re.compile(r"(?<![A-Za-z0-9_.\-])(?:-u(?:[ \t]+|=)?|"
                       r"--(?:proxy-)?user(?:[ \t]+|=))[\"']?"
                       r"[^\s:\"'@]{1,256}:(?P<v>)")
# mysql -pPASSWORD (joined, as mysql and sshpass take it), docker login
# -p PASSWORD: '-p' is not a secret's name (pm -p PROJECT, ssh -p PORT),
# so the value also needs upper and lower case and a digit
SHORT_P = re.compile(r"(?<![A-Za-z0-9_.\-])-p[ \t]*(?P<v>)(?=[^\s\-])")
# A ~/.netrc entry: machine h login u password p (on one line or several)
NETRC = re.compile(r"(?i)\blogin[ \t]+\S+\s+"
                   r"(?:account[ \t]+\S+\s+)?"
                   r"passw(?:or)?d[ \t]+(?P<v>)")
# Where an unquoted value ends (see :meth:`Values.unquoted`).
_WS = re.compile(r"\s")
_HEAD_END = re.compile(r"[\s\"'`,;&|<>(){}\[\]]")
# The next setting of a list (a query string, a connection string): '&',
# ';' or ',' and a name that reads as one (sslmode, AccountName, UID,
# application_name), not any run of letters ('&hkL=' inside a generated
# password)
_NEXT_ASSIGN = re.compile(r"[&;,](?:[a-z][a-z0-9_\-]{1,63}|"
                          r"[A-Z][A-Z0-9_]{1,63}|"
                          r"[A-Za-z][a-z]+(?:[A-Z][a-z0-9]+){0,8}|"
                          r"_[a-z][a-z0-9_]{0,63})=")
_LT = re.compile(r"<")
_NL = re.compile(r"\n")
_XML_CLOSE = re.compile(r"[ \t]*</([A-Za-z0-9_.\-]+)[ \t]*>")
# A call or a subscript, closed or left open before a blank (getpass(),
# os.getenv('X'), os.environ["X"], os.environ.get("X", "")): code that
# reads the secret, not the secret. It reads as code: a dotted name, or a
# function name that is a word (getpass, get_secret, getSecret: not 'o'
# or 'tDtQ'), a bracket, then what an argument starts with (a closing
# bracket, a quote, a number or a name and then , ) ] . or a bracket).
_CALL = re.compile(r"(?:(?:[A-Za-z_$][\w$]*\.)+[A-Za-z_$][\w$]*|"
                   r"[a-z_$][a-z_]{1,62}[0-9]{0,3}(?<=...)|"
                   r"[a-z]{2,}(?:[A-Z][a-z0-9]{2,})+|"
                   r"[A-Z][a-z]{2,}(?:[A-Z][a-z0-9]{2,})*|"
                   r"[A-Z][A-Z_]{3,})[(\[]"
                   r"(?:[)\]{\[]|(?:[rbuf]{1,2})?[\"'`]|[0-9]+[,)\]]|"
                   r"[A-Za-z_$][\w$.]*[,)\](\[])")
_OPENS = {"(": ")", "[": "]", "{": "}"}
_CODE_LOOK = 512    # characters of a line a call is read over
_CALL_TAIL = frozenset(",;.)]}>\"'`:")   # closing punctuation after a call


def _code(v, s, raw, nl):
    """Does the value ``v`` (as the second look reads it; at ``s`` in the
    text ``nl`` finds line ends in, its run ending at ``raw``)
    read as code that reads the secret (``getpass()``,
    ``os.environ.get("X", "")``, ``getSecret('db', 'prod')``)? It starts
    like a call (:data:`_CALL`), its names are code's (:func:`code_name`:
    ``Ek.qg4Z66(`` and ``Jdx(`` are not), and the call closes on its line
    and ends the value: brackets and quotes balanced (escapes honoured),
    then only ``.name``, ``(...)``, ``[...]`` or closing punctuation up to
    the end of the run (``Jdx(j)y2VE*#1\\[z`` goes on after its call); a
    call may go on to the next line after an opening bracket or a
    comma."""
    m = _CALL.match(v)
    if m is None:
        return False
    # the rest of its line, as the second look reads it: a call may go on
    # past the blank that ends the run (getSecret('db', 'prod'))
    line = nl.find(s, len(nl.t))
    line = len(nl.t) if line == -1 else line
    t = normalised_text(nl.t[s:min(line, s + _CODE_LOOK)])
    raw = len(v)
    k = 0
    while k < raw and t[k] not in "([":
        k += 1
    if not all(code_name(p) for p in t[:k].split(".")):
        return False
    s = 0
    stack = []
    quote = ""
    i = k
    end = len(t)
    at_raw = None       # in a string where the run ended
    while i < end and t[i] != "\n":
        if at_raw is None and i >= raw:
            at_raw = quote
        c = t[i]
        if quote:
            if c == "\\":
                i += 1
            elif c == quote:
                quote = ""
        elif c in "\"'`":
            quote = c
        elif c in _OPENS:
            stack.append(_OPENS[c])
        elif c in ")]}":
            if not stack or stack.pop() != c:
                return False
            if not stack:
                # closed: .name, (...) or [...] may follow (a chained
                # call, an attribute: uuid.uuid4().hex)
                j = i + 1
                if j < end and t[j] == ".":
                    j += 1
                    while j < end and (t[j] == "_" or t[j].isalnum()):
                        j += 1
                if j < end and t[j] in "([":
                    i = j
                    continue
                return all(ch in _CALL_TAIL for ch in t[j:raw]) and \
                    (j <= raw or _blank_in_code(t, raw, at_raw)) and \
                    _code_names(t[s:j])
        i += 1
    # left open at the line's end, out of a string: a call going on to
    # the next line, when the run ended before the line did (json.dumps({X
    # + "y":) or only parentheses are open after an argument
    # (re.compile(r"..." / % x); Faz(JA2RIL_[ is a generated value
    if quote or not stack or not _code_names(t[s:i]):
        return False
    if raw < i:
        return _blank_in_code(t, raw, at_raw)
    return set(stack) == {")"} and \
        t[s:i].rstrip()[-1:] in ("(", ",", "+", "\"", "'")


def _blank_in_code(t, raw, quote):
    """Is the blank at ``raw`` that ended a run one code writes inside a
    call: in a string (``getpass("Password: ")``), after a comma or an
    operator or before one (``getSecret('db', 'prod')``, ``{X + "y"``),
    not before a flag (``Faz(JA2RIL_[ -h db``)?"""
    if quote:
        return True
    rest = t[raw:].lstrip(" \t")
    return t[raw - 1:raw] in tuple(",+*/%=|&:(") or \
        rest[:1] in tuple("+*/%=|&)]}")


_STRING = re.compile(r"\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'|"
                     r"`(?:[^`\\]|\\.)*`")
_NAME_TOKEN = re.compile(r"(?<![\w$])[A-Za-z_$][\w$]*")


def _code_names(c):
    """Are the names in the code ``c`` outside its strings code's
    (:func:`code_name`: not ``dc_[C9Uyn0I]``)?"""
    return all(code_name(n) for n in _NAME_TOKEN.findall(_STRING.sub("", c)))


# A regex (whsec_[A-Za-z0-9]{24,}, \d+): text about a secret's shape,
# when what is left once its classes, quantifiers and escapes are taken
# out is not itself a secret (_regex).
_REGEX = re.compile(r"\[[^\]\s]*[A-Za-z0-9]-[A-Za-z0-9][^\]\s]*\]|"
                    r"\{[0-9]+,?[0-9]*\}|\\[dwsS]")
_REGEX_PART = re.compile(r"\[[^\]\s]*\]|\{[0-9]+,?[0-9]*\}|\\[dwsSbB.]|"
                         r"\(\?:|[()|^$+*?]")
_TRAILING = ",;.)]}>\"'`"
# What may follow a closing quote: else the value goes on unquoted
# ("ab"cd is one shell word)
_NEXT_ITEM = re.compile(r"[,;:)\]}]+[ \t]*\\{0,15}[\"'`{\[]")
_AFTER_QUOTE = frozenset(" \t\r\n\x0b\x0c,;)]}>/:&|+.?!=#\\\"'`")
# Punctuation alone after a closing quote that ends the value, and code
# after one ("v".encode(), "v"[0], "v".format(a,)
_CLOSE_MARKS = frozenset(",;:)]}>.!?|\\\"'`/{[")
_CODE_AFTER_QUOTE = re.compile(r"(?:\.[A-Za-z_]\w*\([^()\s]*\)?|"
                               r"\[[^\[\]\s]*\])+[,;:)\]}>\"'`]*")


_CLASS = re.compile(r"\[([^\]\s]*)\]")
_RANGE = re.compile(r"(.)-(.)", re.S)


def _class_ok(body):
    """Is ``body`` (inside ``[...]``) a regex's character class: its
    ranges go up (``a-z``, not ``q-b``) and it holds at most 6 other
    characters (``[baprs]``; ``[q-bdthH0za]`` is generated)?"""
    rest = body[1:] if body[:1] == "^" else body
    if any(m.group(1) >= m.group(2) for m in _RANGE.finditer(rest)):
        return False
    return len(_RANGE.sub("", rest)) <= 6


def _regex(run):
    if _REGEX.search(run) is None:
        return False
    if not all(_class_ok(m.group(1)) for m in _CLASS.finditer(run)):
        return False
    rest = _REGEX_PART.sub("", run)
    # what is left judged at the whole's length (9n&\Sy);L$?b is no regex),
    # without the path or template start taking a class out can leave
    # (*.K+{Yik5... is no regex); and each piece between the classes,
    # quantifiers and escapes on its own: joined, a generated value's
    # pieces can read as a dotted name (O(kk$Pi35A5P.\SB1f1...)
    if secret_value(rest.lstrip("/.~$%{<") or rest, len(run)):
        return False
    return not any(len(p) >= 6 and secret_value(p, len(run))
                   for p in _REGEX_PART.split(run))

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


# Words written together (MinLength12Chars, OneHour3600s, FirstPet2Name,
# HTTPServer2Config): 2 to 6 parts, each a word (capitalised or lower
# case, 2+ letters, a vowel, no 5 consonants in a row), a number with a
# short unit (3600s) or one upper-case abbreviation of 2 to 5 letters;
# at most two numbers; it starts with a letter.
_WORD_PART = re.compile(r"[A-Z][a-z]+|[a-z]+|[A-Z]+(?![a-z])|"
                        r"[0-9]+[a-z]{0,2}(?![a-z])")
_VOWEL = re.compile(r"[aeiouy]")


def word_value(v):
    """Is ``v`` ordinary words run together (``MinLength12Chars``) rather
    than a generated value? Letters and digits only, 8 to 40 characters,
    in the parts above. A generated value of letters and digits reads so
    about 1 time in 400 at 16 characters and 1 in 30,000 at 24 (it is
    kept only after a name that describes a secret)."""
    if not 8 <= len(v) <= 40 or not v[0].isalpha():
        return False
    parts = _WORD_PART.findall(v)
    if sum(map(len, parts)) != len(v) or not 2 <= len(parts) <= 6:
        return False
    caps = [p for p in parts if p.isupper()]
    numbers = sum(p[0].isdigit() for p in parts)
    words = [p.lower() for p in parts if p[0].isalpha() and not p.isupper()]
    if len(caps) > 1 or any(len(p) > 5 for p in caps) or numbers > 2 or \
            len(words) < 2:
        return False
    return all((len(w) > 2 or w in _TWO_LETTER) and _pronounceable(w)
               for w in words)


# Two-letter words written in names and phrases run together (TokenId,
# SignedBy, FirstOfMonth); a generated value's two-letter parts are
# mostly not (PbuTiXwoIMue)
_TWO_LETTER = frozenset(
    "id by of to on is at in it or up no ok my we me be do go so an as us "
    "if ip db js ui os io pm am he hi ex re de".split())


# Consonant pairs common inside English words (length, strength,
# passphrase, watchful): a run of three or more consonants in a word has
# at most one pair outside these (jtbd, xvkq have more).
_PAIRS = frozenset((
    "th ch sh ph gh wh ck ng nk nt nd ns nc nf nl ns st sp sc sk sl sm sn "
    "sw ss ll tt rr nn mm pp ff cc dd gg rt rd rs rn rm rl rk rp rb rc rg rv "
    "rf rh rw ld lt lk lm lp ls lv lf lc lb mp mb ms mn ts ps pr pl pt br bl "
    "cr cl ct dr dl fr fl ft gr gl gn tr tw tl wr wn ws wl wd wk xt hr hl hn "
    "hm hs hw kn ks kl ys yl yn ym yr tc dg lch").split())
_CONSONANT_RUN = re.compile(r"[^aeiouy]{3,}")


def _pronounceable(w):
    """Can the lower-case letters ``w`` be a word: a vowel, no run of six
    consonants, and in a run of three or more at most one pair of
    consonants that is rare inside words (:data:`_PAIRS`)?"""
    if _VOWEL.search(w) is None:
        return False
    for m in _CONSONANT_RUN.finditer(w):
        r = m.group(0)
        if len(r) >= 6 or sum(r[i:i + 2] not in _PAIRS
                              for i in range(len(r) - 1)) > 1:
            return False
    return True


def assigned_secret(after, value, length=None):
    """Is ``value``, assigned to a secret-like name whose words after the
    secret word are ``after``, a secret? A value that is not plainly
    something else (:func:`secret_value`), unless the name describes the
    secret (:func:`meta_name`) and the value is a hex string (a SHA, a
    hash), a UUID or words run together (:func:`word_value`): ``password:
    Q7x...`` and ``api_key: <uuid>`` are, ``secret_id: <uuid>``, ``fix
    token-refresh: <sha>`` and ``passwordPolicy: MinLength12Chars`` are
    not. ``length``: as for :func:`random_value`."""
    if not secret_value(value, length):
        return False
    if _HEX.fullmatch(value) or _UUID.fullmatch(value) or word_value(value):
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


class _Next:
    """The first match of ``rx`` in ``t`` at or after a position, before
    an end; remembered, so the queries a rule makes in order (each value
    after the one before) cost linear time together, however long the run
    they share."""

    def __init__(self, t, rx):
        self.t, self.rx = t, rx
        self.lo = self.hi = self.pos = -1

    def find(self, i, end):
        # remembered: from lo, the first match is at pos (-1: none
        # before hi)
        if self.lo != -1 and self.lo <= i:
            if self.pos != -1 and i <= self.pos:
                return self.pos if self.pos < end else -1
            if self.pos == -1 and end <= self.hi:
                return -1
        m = self.rx.search(self.t, i, end)
        self.lo = i
        if m is None:
            self.hi, self.pos = end, -1
            return -1
        self.hi = self.pos = m.start()
        return self.pos


CLOSE_LOOK = 256    # escaped quotes looked past for a closing quote
_VOWELS = frozenset("aeiouAEIOU")
_SHORT_SETTINGS = frozenset(("id", "ip", "os", "tz"))
_NO_VOWEL_SETTINGS = frozenset(("UID", "PWD", "DSN", "SSL", "TLS", "DB",
                                 "pwd", "dsn", "ssl", "tls", "db", "pw"))


# What a value in a list of settings does not hold: the list's own
# separators, brackets, quotes, '#', '|', '^', '?', '!', '*', '~' and a '$'
# past its start (a generated password does: xwa(t[&Sqzd=...,
# 8h6v&f#X,,Ij=..., -pASByN&ILW=nj#F...)
_LIST_VALUE_NOT = frozenset("&;,()[]{}<>\"'`#|^\\?!*~$")
# the value of the next setting, up to the one after it
_LIST_ITEM = re.compile(r"[^\s&;,]{0,256}")
_QUOTE_NEXT = re.compile(r"\\{0,15}[\"'`]")     # (escaped too: \" in source)


def _setting_name(t, cut):
    """Does the name of the setting at ``cut`` (``;AccountName=``) read as
    a name: a vowel in it, or one of the few without (UID, PWD)?"""
    name = t[cut + 1:t.find("=", cut)]
    return (sum(c.isalpha() for c in name) >= 2 and
            not _VOWELS.isdisjoint(name) and code_name(name) and
            not _DIGIT.search(name) and
            (len(name) > 2 or name.lower() in _SHORT_SETTINGS)) or \
        name in _NO_VOWEL_SETTINGS


def _next_setting(t, s, cut):
    """Is ``cut`` (``&name=`` / ``;name=`` / ``,name=`` inside the run of
    a value at ``s``) where the next setting of a list starts, not a piece
    of a generated password? Its name reads as one (:func:`_setting_name`),
    a value follows its ``=`` (``u5ir24;UZ9U=`` ends on it), and the
    values before and after it are what a list holds (none of
    :data:`_LIST_VALUE_NOT`; ``$DB_PW;`` starts a template; ``client_id="
    + x``, a quote after the ``=``, is code)."""
    if not _setting_name(t, cut):
        return False
    eq = t.find("=", cut)
    if eq + 1 >= len(t) or t[eq + 1] in " \t\r\n&;,":
        return False
    before = t[s + 1:cut] if t[s] == "$" else t[s:cut]
    nxt = "" if _QUOTE_NEXT.match(t, eq + 1) else \
        _LIST_ITEM.match(t, eq + 1).group(0)
    return _LIST_VALUE_NOT.isdisjoint(before) and \
        _LIST_VALUE_NOT.isdisjoint(nxt.lstrip("$"))


class Values:
    """The one reader of the value after a secret name, for every rule
    that masks one: :meth:`span` gives the value's span and the part of
    it that is judged. A quoted value runs to its closing quote
    (:meth:`closing`: escapes honoured, on its line, any length); an
    unquoted one to the next blank or line end (:meth:`unquoted`). Only
    the first :data:`VALUE_JUDGED` characters are judged; the whole value
    is masked."""

    def __init__(self, t):
        self.t = t
        self._ws = _Next(t, _WS)
        self._head = _Next(t, _HEAD_END)
        self._assign = _Next(t, _NEXT_ASSIGN)
        self._lt = _Next(t, _LT)
        self._nl = _Next(t, _NL)

    def closing(self, i, q, n):
        """Where the value opened by quote ``q`` (after ``n`` backslashes,
        an escaped quote) at ``i`` ends: the start of its closing quote
        (with its backslashes), or -1 when it is not closed on this line.
        Escapes are honoured: inside ``"..."`` a quote after an odd number
        of backslashes is part of the value; one level of escaping more
        (``\\"...\\"``) doubles that (``\\\\\\"`` is a quote inside,
        ``\\"`` the end)."""
        t = self.t
        end = self._nl.find(i, len(t))
        if end == -1:
            end = len(t)
        period = 2 * (n + 1)
        j = i
        for _ in range(CLOSE_LOOK):
            k = t.find(q, j, end)
            if k == -1:
                return -1
            r = 0
            while r < 64 and k - r - 1 >= i and t[k - r - 1] == "\\":
                r += 1
            if r >= n and (r - n) % period == 0:
                return k - n
            j = k + 1
        return -1

    def closing_below(self, i, q, lines=3):
        """Where the value opened by ``q`` at ``i`` and not closed on its
        line closes on one of the next ``lines`` lines, each piece of it
        one run with no blank (a value pasted with a line break inside), or
        -1."""
        t = self.t
        pos = i
        for _ in range(lines + 1):
            nl = t.find("\n", pos)
            end = nl if nl != -1 else len(t)
            k = t.find(q, pos, end)
            piece = t[pos:k if k != -1 else end].rstrip("\r")
            if not piece or _WS.search(piece) or len(piece) > VALUE_JUDGED:
                return -1
            if k != -1:
                return k if pos != i else -1
            if nl == -1:
                return -1
            pos = nl + 1
        return -1

    def closed(self, after):
        """Does the quoted value whose closing quote ends at ``after`` end
        there? Yes before a blank, the end, or punctuation that closes
        (``"v"),``, ``"v","next":``); no when the word goes on (``"ab"cd``,
        ``"ab"]>cd``: one shell word, the value read unquoted)."""
        t = self.t
        if after >= len(t):
            return True
        if t[after] not in _AFTER_QUOTE:
            return False
        # (a bounded look: minified JSON is one long word)
        e = self._ws.find(after, min(len(t), after + 64))
        rest = t[after:e if e != -1 else min(len(t), after + 64)]
        # what follows must close: punctuation that ends a value ("v"),
        # "v"/>), code ("v".encode(), "v"[0]) or the next item
        # ("v","next":); a generated value goes on ("bIwmI^b#"!<,
        # "5+L3="]{PsTOR...)
        if not rest:
            return True
        if not _ALNUM_RUN.search(rest):
            return _CLOSE_MARKS.issuperset(rest)
        if rest[0] in ".[":
            return _CODE_AFTER_QUOTE.fullmatch(rest) is not None
        m = _NEXT_ITEM.match(rest)
        if m is None:
            return False
        last, nxt = rest[m.end() - 1], rest[m.end():m.end() + 1]
        if last in "{[":
            return nxt == "" or nxt in "\"'`{[]}-" or nxt.isdigit()
        return last in rest[m.end():]

    def unquoted(self, s, xml=False):
        """``(end, head end, run end)`` of an unquoted value at ``s``: it
        runs to the next blank or line end (a ``.env`` line, a YAML plain
        scalar and ``--password=`` take ``& , ; | ( ) < > { } [ ]`` and quotes
        unquoted), before a following ``&name=`` / ``;name=`` (a query
        string, a list of settings), without the closing punctuation it
        ends on (``,`` ``;`` ``.`` ``)`` ``]`` ``}`` ``>`` quotes). ``xml``:
        up to the next ``<``. The head is where the value would end at the
        first such character (``& , ;`` ...), the run end before the
        closing punctuation was taken off."""
        t = self.t
        e = self._ws.find(s, len(t))
        if e == -1:
            e = len(t)
        if xml:
            lt = self._lt.find(s, e)
            if lt != -1:
                e = lt
        cut = self._assign.find(s, e)
        # (not after one or two characters: 6,Sak=o6J5C} is one value)
        if cut > s + 2 and _next_setting(t, s, cut):
            e = cut
        raw, n = e, 0
        while e > s and t[e - 1] in _TRAILING and n < 16:
            e -= 1
            n += 1
        h = self._head.find(s, e)
        return e, (e if h == -1 else h), raw

    def span(self, m, xml=False):
        """``(start, end, head end, judged)`` of the value of an
        assignment match ``m`` (groups ``v`` and, when the value is quoted,
        ``open``/``bs``/``q``), or None: no value. ``judged``: the texts
        judged, one (a quoted value) or the head and the whole of an
        unquoted one (``Q7x&k2...``: the part before ``&`` alone may be
        short) unless it is code (``os.getenv('X')``). A name inside the
        head is not looked at again."""
        t = self.t
        gd = m.groupdict()
        s = m.end("v")
        if gd.get("q"):
            i = m.end("open")
            n = len(gd.get("bs") or "")
            k = self.closing(i, gd["q"], n)
            if k == -1 and len(gd["q"]) == 1 and not n:
                k2 = self.closing_below(i, gd["q"])
                if k2 != -1:
                    # one quoted value over a line break: judged joined
                    v = t[i:min(k2, i + VALUE_JUDGED)].replace(
                        "\r", "").replace("\n", "")
                    return (i, k2, i, (v,))
            after = k + n + len(gd["q"])
            if k == i and (after >= len(t) or (
                    t[after] in " \t\r\n,;)]}" and self.closed(after))):
                return None               # "" (empty; not "",CF%Wb7...)
            if k == i:
                k = -1                    # ''Q2]... : read unquoted
            if k > i and (xml or self.closed(after)):
                v = t[i:min(k, i + VALUE_JUDGED)]
                if not _quoted_ok(v):
                    return None
                # 'name=-"v"' with no blank: the marks after the '=' may
                # be the value's own, and its quotes then too
                # (DB_PASSWORD=-"..." where '-"' starts the password)
                lead = _sep_lead(gd.get("sep"))
                if lead and after - (m.start("open") - lead) <= \
                        VALUE_JUDGED:
                    return (i, k, i, (v, t[m.start("open") - lead:after]))
                return (i, k, i, (v,))
            # not closed on its line, or closed and going on ("ab"cd, one
            # shell word): read unquoted from the quote
            s = m.start("open")
        e, h, raw = self.unquoted(s, xml)
        if e <= s:
            return None
        if xml:
            c = _XML_CLOSE.match(t, e)
            if not c or c.group(1).lower() != gd["tag"].lower():
                return None
        # ODBC and Azure quote a value in braces (PWD={v};): what is inside
        # is judged ({db_pass}, a template's name, stays), when the brace
        # closes the value ({8BUCjf}uvGOX2^... goes on: one value)
        if t[s] == "{" and t[s + 1:s + 2] != "{":
            k = t.find("}", s + 1, raw)
            if k > s + 1 and all(c in _TRAILING for c in t[k + 1:raw]):
                v = normalised_text(t[s + 1:min(k, s + 1 + VALUE_JUDGED)])
                return (s + 1, k, k, (v,))
        head = t[s:min(h, s + VALUE_JUDGED)]
        judged = [head]
        # 'name=>value' with no blank: the '>' may be the value's own
        # (DB_PASSWORD=>>!9Mn...)
        # 'name=>value', 'name=>>!v' with no blank: the marks after the
        # first '=' or ':' may be the value's own (DB_PASSWORD=>>!9Mn...)
        lead = _sep_lead(gd.get("sep"))
        if lead:
            judged.append(t[s - lead:min(raw, s + VALUE_JUDGED)])
        if h >= e and raw == e:
            return (s, e, h, tuple(judged))
        written = t[s:min(e, s + VALUE_JUDGED)]
        run = normalised_text(written)
        # the whole run counts (and the run with the closing punctuation
        # it ends on: a 12-character password is not judged on 11) unless
        # it reads as code or a regex (os.getenv('X'), whsec_[A-Za-z]{24})
        whole = normalised_text(t[s:min(raw, s + VALUE_JUDGED)])
        if _code(whole, s, raw, self._nl) or _regex(whole):
            return (s, e, h, tuple(judged))
        # as written too: a %XX the second look decodes doesn't make a
        # 12-character password 10 (s=dowzQ(P%33; _judged_secret)
        judged.append(written if run != written else run)
        n = len(run) + _decoded(written) + raw - e
        if raw > e and len(run) < 12 <= n:
            # judged at its length with the closing punctuation, on its
            # shape without it (';' after a short SHA doesn't make it
            # random)
            judged.append((run, n))
        return (s, e, h, tuple(judged))


def _sep_lead(sep):
    """How many marks of the separator ``sep`` (``=>>!``, ``=-``) after
    its first ``=`` or ``:`` may be the value's own (no blank between),
    or 0."""
    if not sep or sep[-1:] in " \t":
        return 0
    k = min((sep.find(c) for c in "=:" if c in sep), default=-1)
    return len(sep) - k - 1 if 0 <= k < len(sep) - 1 else 0


# A quoted value holding blanks is a password only when none of its words
# is a plain word (``"Q7x9 k2Lm..."``, not ``"see the vault"``).
_PLAIN_WORD = re.compile(r"[A-Za-z]+[.,:;!?]?")


def _quoted_ok(v):
    if not any(c.isspace() for c in v):
        return True
    words = v.split()
    return (0 < len(words) <= 4 and
            not any(_PLAIN_WORD.fullmatch(w) for w in words))


_BASE64 = re.compile(r"[A-Za-z0-9+/]{16,}={0,2}")
_PRINTABLE = re.compile(r"[\x20-\x7e]*")
_ENTITY = re.compile(r"&(?:quot|apos|#)")


_ESCAPE = re.compile(r"%[0-9A-Fa-f]{2}|\\x[0-9a-fA-F]{2}|\\u[0-9a-fA-F]{4}")


def _decoded(v):
    """The characters the second look takes out of ``v`` by decoding its
    ``%XX``, ``\\xXX`` and ``\\uXXXX`` escapes of key characters and
    quotes (not of an invisible one: ``getSe\\u200bcret(`` reads as 9)."""
    if "%" not in v and "\\" not in v:
        return 0
    n = 0
    for m in _ESCAPE.finditer(v):
        e = m.group(0)
        c = chr(int(e[1:] if e[0] == "%" else e[2:], 16))
        if c in _DECODED:
            n += len(e) - 1
    return n


def _judged_secret(after, v, rx, weak):
    """Is the judged text ``v`` (or ``(text, length)``) of a value read by
    ``rx`` a secret? ``weak``: a bare 'auth' name (base64 only)."""
    v, length = v if isinstance(v, tuple) else (v, None)
    # judged as it reads: an invisible character inside a date or a
    # dotted name doesn't make it random; at its length as written when
    # the second look decoded a %XX (hpn%4Di32dc\\ is 12 characters, not
    # 10); and as written when it only decoded %XX (0%6DZn...: '%6D' is
    # part of the password)
    n = normalised_text(v)
    if length is None and n != v:
        length = len(n) + _decoded(v)
    secret = assigned_secret(after, n, length) or (
        n != v and "%" in v and "\\" not in v and
        _ENTITY.search(v) is None and _PRINTABLE.fullmatch(v) is not None and
        assigned_secret(after, v, length))
    return (secret and
            (rx is not SHORT_P or _mixed(v)) and
            (not weak or (_BASE64.fullmatch(v) is not None and
                          random_value(v))))


def _assigned(rxs, t):
    out = []
    values = Values(t)
    for rx in rxs:
        pos = 0
        while True:
            # from the end of the value just read (a name inside it is not
            # looked at again)
            m = rx.search(t, pos)
            if m is None:
                break
            s = m.start()
            pos = m.end()
            if s and invisible(t[s - 1], t[s - 2:s - 1]):
                continue    # inside a word (by​pass): the second
                #             look reads it whole
            span = values.span(m, xml=rx is XML_ELEM)
            if not span:
                continue
            gd = m.groupdict()
            after = gd.get("after") or ""
            # 'auth' (docker's config.json, .npmrc's _auth) holds base64
            # (user:password); 'auth: scram-sha-256' and 'auth_method:
            # oauth2-github' name a method
            weak = (gd.get("word") or "").lower() == "auth" and \
                "key" not in after.lower()
            if any(_judged_secret(after, v, rx, weak) for v in span[3]):
                out.append(span[:2] + ("password",))
                pos = max(pos, span[1])
            else:
                pos = max(pos, span[2])
    return out


# ------------------------------------------------------------ standing keys

# Every run of key characters, wherever it stands, judged by its value
# (:func:`generated`): a provider key with a prefix nobody listed
# (GOCSPX-..., gsk_..., xai-...), a value after a separator, a header or a
# name nobody listed, a URL's password or path segment, a key on a line of
# its own. No list of prefixes, names or separators decides it. What a
# value alone can't tell apart from a key is left to its context, and the
# one list is of what is kept (KEEP_BEFORE, _ID_PREFIX, _HASH_WORDS,
# _HEX_HOSTS): a hex string (a SHA or hash; 32+ joined to a word that is
# not a hash's name, or a URL's path segment, is a key), a UUID, base64
# holding '+' or '/' (encoded data: a picture, a hash, a certificate; a
# private key's body is found by its lines, KEY_BLOCK and
# :func:`prefixed_key_lines`), base64 of text, ids with a known prefix.
_RUN = re.compile(r"[A-Za-z0-9_\-+/.~]{16,}={0,2}")
_PIECE = re.compile(r"[^/.]+")
_RUN_PART = re.compile(r"[A-Z][a-z]+|[a-z]+|[A-Z]+(?![a-z])|[0-9]+")
_STD_B64 = re.compile(r"[A-Za-z0-9+/]+={0,2}")
_HEXISH = re.compile(r"[0-9a-fA-F_\-]+")
_HEX_TAIL = re.compile(r"(?<![0-9a-fA-F])[0-9a-fA-F]{32,}\Z")
_EXT = re.compile(r"\.[a-z]{1,4}\Z")
_DIGIT_RUN = re.compile(r"[0-9]+")
_JOINERS = re.compile(r"[_.+~]")
# What comes just before encoded data or a hash: a data URI, an SRI or
# go.sum hash, a digest
KEEP_BEFORE = re.compile(r"(?i)(?:base64,|sha(?:1|224|256|384|512)[-:=]|"
                         r"md5[-:=]|h1:|blake2b?[-:=])\Z")
_KEEP_HEAD = re.compile(r"(?i)(?:sha(?:1|224|256|384|512)|md5|blake2b?)-")
# Ids that look generated and are not secrets (a Claude session, an API
# message, request or tool-use id)
_ID_PREFIX = re.compile(r"(?:session|msg|req|toolu)_")
# A word before 32+ hex characters naming a hash, not a key
_HASH_WORDS = re.compile(r"(?i)(?:sha\d*|md5|hash|digest|commit|rev|build|"
                         r"cache|blob|tree|etag|id|uuid|sum|checksum|"
                         r"object|oid|ref)[_\-.:]?\Z")
# URL path segments a hex string after them is a commit or object (and
# code hosts, where it is one: a gist)
_HASH_SEGMENT = re.compile(r"(?i)(?:commits?|tree|blob|compare|raw|"
                           r"objects?|sha\d*|revisions?|builds?|gists?|"
                           r"pull|ipfs|releases?|tags?|actions|runs)\Z")
_HEX_HOSTS = re.compile(r"(?i)(?:^|\.)(?:github\.com|gitlab\.com|"
                        r"bitbucket\.org|githubusercontent\.com)\Z")
# Letter pairs inside English words (from the project's docs and a dictionary): a word
# made of them, with at most one other in five letters or more, reads as
# one; a generated value's letter runs mostly don't.
_COMMON_PAIRS = frozenset((
    "ab ac ad af ag ai ak al am an ap ar as at au av aw ax ay ba bb bc be "
    "bi bj bl bo bp br bs bt bu by ca cc ce ch ci ck cl co cr cs ct cu cy "
    "da db dd de dg di dl dm dn do dr ds dt du dy ea eb ec ed ee ef eg eh "
    "ei el em en eo ep eq er es et eu ev ew ex ey fa fe ff fi fl fo fr fs "
    "ft fu ga ge gg gh gi gl gm gn go gr gs gu ha he hi hm ho hp hr hs ht "
    "hu hy ia ib ic id ie if ig ik il im in io ip ir is it iv ix iz je jo "
    "js ju ka kd ke ki kl kn ks kt ku ky la lb ld le lf li lk ll lo lp ls "
    "lt lu lv ly ma mb me mi ml mm mo mp ms mu na nb nc nd ne nf ng ni nj "
    "nk nl nm nn no np nr ns nt nu nv ny oa ob oc od oe of og oi oj ok ol "
    "om on oo op or os ot ou ov ow ox oz pa pd pe pg ph pi pl pm po pp pr "
    "ps pt pu py ql qu ra rb rc rd re rf rg ri rk rl rm rn ro rp rr rs rt "
    "ru rv rw ry sa sb sc se sh si sk sl sm sn so sp sq sr ss st su sw sy "
    "ta tc td te tf th ti tl to tp tr ts tt tu tw ty ua ub uc ud ue ug ui "
    "ul um un uo up ur us ut va ve vi vo wa wd we wh wi wl wn wo wr ws xa "
    "xc xe xi xp xt yc ye yi yl ym yn yo yp ys yt yw ze zo "
    # and pairs in 500+ words of a dictionary (/usr/share/dict/words)
    "ae ah az dj fy gy hl hn iu ja ko lc lg lm ln mn my nh nw oh oy rh tm "
    "uf xo xy ya yd yg yr za zi").split())
STANDING_NOISE = 8      # letters outside words a generated run holds
STANDING_SHARE = 0.5    # and their share of its letters


def _wordlike(p):
    """Is the letter run ``p`` a word: letter pairs found in words (at
    most one other in five letters or more), pronounceable?"""
    low = p.lower()
    if len(p) < 3:
        return low in _TWO_LETTER
    rare = 0
    for i in range(len(low) - 1):
        if low[i:i + 2] not in _COMMON_PAIRS:
            rare += 1
    return rare <= (1 if len(low) >= 5 else 0) and _pronounceable(low)


def _noise(core):
    """``(letters, letters outside words)`` of ``core``. A capital run of
    2 to 5 (HTML, JSON) counts as a word when the other letters are mostly
    in words (insertAdjacentHTML)."""
    letters = bad = caps = caps_bad = 0
    for p in _RUN_PART.findall(core):
        if p.isdigit():
            continue
        letters += len(p)
        if _wordlike(p):
            continue
        if p.isupper() and 2 <= len(p) <= 5:
            caps += len(p)
        else:
            bad += len(p)
    other = letters - caps
    if caps and other and bad * 4 <= other and core.upper() != core:
        return letters, bad
    return letters, bad + caps


def _sequence(s):
    """An alphabet or a run of counting characters (abcdef..., 0123...)."""
    return sum(ord(b) - ord(a) == 1 for a, b in zip(s, s[1:])) * 2 >= len(s)


def _base64_text(core):
    """Is ``core`` base64 of text (``aGVsbG8gd29ybGQ=``)?"""
    if len(core) % 4 or not _STD_B64.fullmatch(core):
        return False
    try:
        raw = base64.b64decode(core, validate=True).decode("utf-8")
    except (binascii.Error, ValueError):
        return False
    return sum(c.isprintable() or c in "\n\t\r" for c in raw) * 20 >= \
        len(raw) * 19


def generated(tok):
    """Does the run of key characters ``tok``, standing anywhere, look
    generated? 16+ characters, holding 8+ letters of which 10 or more,
    and half, are not in words (digits count for neither); two of lower
    case, upper case and digits; not hex, a UUID, a placeholder, an
    alphabet, plainly something else (:func:`plain`), encoded data (base64
    holding '+' or '/') or base64 of text."""
    core = tok.strip("._-~/")
    if "." in core:
        core = _EXT.sub("", core)
    if len(core) < 16 or _HEXISH.fullmatch(core):
        return False
    low = up = dig = False
    letters = 0
    for c in core:
        if c.isdigit():
            dig = True
        elif c.isalpha():
            letters += 1
            if c.islower():
                low = True
            else:
                up = True
    if letters < 8 or low + up + dig < 2 or len(set(core)) < 8:
        return False        # (aaaa...TAIL: too few characters to be random)
    if _STD_B64.fullmatch(core) and ("+" in core or "/" in core):
        return False
    letters, bad = _noise(core)
    # one case broken by digits in four places or more (ASHYHR52C5QBTTU3...)
    # is how generators write base32 and hex-like ids, not how names are
    broken = not (low and up) and not _JOINERS.search(core) and \
        len(_DIGIT_RUN.findall(core)) >= 4
    if not broken and (bad < STANDING_NOISE or
                       bad < letters * STANDING_SHARE):
        return False
    return not (placeholder(core) or _sequence(core) or is_path(core) or
                _DOTTED.fullmatch(core) or _CONST.fullmatch(core) or
                _WORDS.fullmatch(core) or _ISO_TIME.fullmatch(core) or
                _base64_text(core))


def _hex_key(piece):
    """A word joined to 32+ hex characters (``shpat_<hex>``,
    ``key-<hex>``, ``dapi<hex>``): a key, unless the word names a hash."""
    m = _HEX_TAIL.search(piece)
    if not m or m.start() == 0:
        return False
    head = piece[:m.start()]
    return 1 <= len(head.strip("_-.:")) <= 24 and \
        _HASH_WORDS.search(head) is None


def _url_host(t, s):
    """The host of the URL whose path starts at ``s`` (``//host/...``)."""
    e = t.find("/", s + 2)
    host = t[s + 2:e if e != -1 else len(t)]
    return host.rsplit("@", 1)[-1].split(":", 1)[0]


# A name whose last word says the value is an id or a digest, not a secret
_ID_WORDS = frozenset((
    "id", "ids", "uuid", "guid", "name", "names", "user", "username",
    "login", "email", "sha", "hash", "digest", "commit", "rev", "revision",
    "version", "etag", "checksum", "fingerprint"))
_B64_LINE = re.compile(r"[ \t]*[A-Za-z0-9+/]{16,}={0,2}[ \t]*\r?")
_ESCAPE_HEAD = re.compile(r"u[0-9a-fA-F]{4}|x[0-9a-fA-F]{2}|[nrtbfv0]")


def _lines_of(t):
    """The starts of the lines of ``t``, for :func:`_line`."""
    out = [0]
    i = t.find("\n")
    while i != -1:
        out.append(i + 1)
        i = t.find("\n", i + 1)
    return out


def _line(t, starts, k):
    """Line ``k`` of ``t`` (without its line break), or None."""
    if k < 0 or k >= len(starts):
        return None
    e = starts[k + 1] - 1 if k + 1 < len(starts) else len(t)
    return t[starts[k]:e]


def _encoded_neighbour(line):
    """Is ``line`` a line of a base64 block (holding ``+`` or ``/``) or a
    PEM marker: the run next to it is part of encoded data?"""
    return line is not None and (
        "-----BEGIN " in line or "-----END " in line or
        (_B64_LINE.fullmatch(line) is not None and
         ("+" in line or "/" in line)))


# The last word of a name that holds a key, whatever words come before
# it (Ocp-Apim-Subscription-Key, x-functions-key), and words that say a
# key named so is a lookup key or a hash (cache_key, idempotency-key)
_KEY_WORDS = frozenset(("key", "token", "secret", "password", "passwd",
                        "pwd", "pass", "auth", "credential", "credentials",
                        "signature", "sig", "apikey"))
_LOOKUP_WORDS = frozenset(("cache", "idempotency", "etag", "partition",
                           "sort", "primary", "foreign", "object", "lookup",
                           "dedup", "routing", "public", "row", "map",
                           "dict", "hash", "sha", "digest", "commit"))


_NAME_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
                        "0123456789_.-")


def _name_before(t, s):
    """The name a value at ``s`` is assigned to (``client_id=``,
    ``"requestId": "``, ``Key: ``), or None; read backwards, a bounded
    look."""
    i = s
    n = 0
    while i > 0 and t[i - 1] in " \t\"'" and n < 4:
        i, n = i - 1, n + 1
    if i == 0 or t[i - 1] not in ":=":
        return None
    i -= 1
    n = 0
    while i > 0 and t[i - 1] in " \t\"'" and n < 4:
        i, n = i - 1, n + 1
    j = i
    while j > 0 and t[j - 1] in _NAME_CHARS and i - j < 64:
        j -= 1
    return t[j:i] or None


def _key_name_before(t, s):
    """Is the value at ``s`` (a hex string) assigned to a name whose last
    word holds a key (``Ocp-Apim-Subscription-Key:``), not a lookup key or
    hash (``cache_key:``)?"""
    name = _name_before(t, s)
    if name is None:
        return False
    words = [w.lower() for w in _AFTER_WORD.findall(name)]
    return bool(words) and words[-1] in _KEY_WORDS and \
        not _LOOKUP_WORDS.intersection(words) and \
        not _ID_WORDS.intersection(words[:-1])


def _id_value(t, s):
    """Is the run at ``s`` assigned to a name ending in an id word
    (``client_id=``, ``requestId:``)?"""
    name = _name_before(t, s)
    if name is None:
        return False
    words = _AFTER_WORD.findall(name)
    return bool(words) and words[-1].lower() in _ID_WORDS


def standing(t):
    """``[(start, end)]`` of the runs of key characters in ``t`` that look
    generated (:func:`generated`), wherever they stand; a run holding
    ``/`` or ``.`` is judged whole and by its parts (a URL's segments, a
    dotted token's parts); a local path's segments are names (a temp
    folder's too). A run that is a line of its own next to a base64 line
    or a PEM marker is encoded data; one at a line's end continued by a
    line of one run (a key wrapped at a width) is judged joined. Hex: see
    :func:`_hex_key`; a URL path segment of 32+ hex is a key unless the
    segment before it or the host says it is a commit or an object. A
    value assigned to an id's name (``client_id=``) is an id."""
    out = []
    starts = None
    has_nl = "\n" in t
    for m in _RUN.finditer(t):
        tok = m.group(0)
        s, e = m.span()
        if s and t[s - 1] == "\\":
            # an escape is not part of the run (\u200b, \x2d, \n)
            esc = _ESCAPE_HEAD.match(tok)
            if esc:
                s += esc.end()
                tok = tok[esc.end():]
                if len(tok) < 16:
                    continue
        if tok[:1] == "-" and tok[1:2].isalpha() and (
                s == 0 or t[s - 1] in " \t\n\"'"):
            # a short flag joined to its value (-pVALUE): the value alone
            s += 2
            tok = tok[2:]
            if len(tok) < 16:
                continue
        if KEEP_BEFORE.search(t, max(0, s - 12), s) or \
                _KEEP_HEAD.match(tok):
            continue
        core = tok.rstrip("=")
        if (_STD_B64.fullmatch(core) and ("+" in core or "/" in core)) or \
                _base64_text(tok):
            continue
        if s and t[s - 1] in ":=\"' \t" and _id_value(t, s):
            continue
        if len(tok) >= 32 and _HEX.fullmatch(tok) and s and \
                t[s - 1] in ":=\"' \t" and _key_name_before(t, s):
            out.append((s, e))      # Ocp-Apim-Subscription-Key: <hex>
            continue
        whole = ((s == 0 or t[s - 1] in " \t\n") and
                 (e == len(t) or t[e] in " \t\r\n"))
        if whole and has_nl:
            if starts is None:
                starts = _lines_of(t)
            k = bisect.bisect_right(starts, s) - 1
            line = _line(t, starts, k)
            if line.strip() == tok:
                prev, nxt = _line(t, starts, k - 1), _line(t, starts, k + 1)
                if _encoded_neighbour(prev) or _encoded_neighbour(nxt):
                    continue
                if nxt is not None and _RUN.fullmatch(nxt.strip()) and \
                        "/" not in tok and generated(tok + nxt.strip()):
                    # a key wrapped at a width: this line and the next
                    ns = starts[k + 1] + len(nxt) - len(nxt.lstrip())
                    out.append((s, e))
                    out.append((ns, ns + len(nxt.strip())))
                    continue
        if "/" not in tok:
            if not _ID_PREFIX.match(tok) and (generated(tok) or
                                              _hex_key(tok)):
                # the closing '.', '-' or '~' of a sentence or a word is not
                # the key's
                out.append((s, s + len(tok.rstrip(".-~"))))
                continue
            if "." not in tok:
                continue
        j = -1
        if tok.startswith("//") and t[s - 1:s] == ":":
            j = s - 1
        elif "/" in tok:
            # inside a URL: its '://' before the run, no blank between
            j = t.rfind("://", max(0, s - 2048), s)
            if j != -1 and _WS.search(t, j, s) is not None:
                j = -1
        url = j != -1
        if "/" in tok and tok[0] in "/~." and not url:
            continue
        host = _url_host(t, j + 1) if url else ""
        prev = ""
        for p in _PIECE.finditer(tok):
            piece = p.group(0)
            if not _ID_PREFIX.match(piece) and (
                    generated(piece) or _hex_key(piece) or
                    (url and len(piece) >= 32 and _HEX.fullmatch(piece) and
                     piece != host and _HASH_SEGMENT.search(prev) is None
                     and _HEX_HOSTS.search(host) is None)):
                out.append((s + p.start(), s + p.end()))
            prev = piece
    return out


STANDING_KIND = "random-looking token"


def with_standing(t, found):
    """``found`` (``[(start, end, ...)]`` of the other rules) plus the
    :func:`standing` runs of ``t`` that none of them overlaps (a rule that
    knows the kind masks it more exactly: ``pm/s11-[masked]``)."""
    found = list(found)
    runs = standing(t)
    if not runs:
        return found
    spans = sorted((f[0], f[1]) for f in found)
    starts = [s for s, _ in spans]
    reach = []
    hi = -1
    for _, e in spans:
        hi = max(hi, e)
        reach.append(hi)
    for s, e in runs:
        # any found span starting before e that ends after s
        k = bisect.bisect_left(starts, e) - 1
        if k >= 0 and reach[k] > s:
            # (reach is a running maximum: some span before e ends past s)
            continue
        found.append((s, e, STANDING_KIND))
    return found


# A line of a key's body after any short prefix: cat -n's number and tab,
# '# ', '> ', '+', a quote (the prefix is not read: whatever stands before
# 40 to 70 base64 characters that end the line, but a closing quote,
# comma or escaped line break)
_PREFIXED_LINE = re.compile(r"(?m)^[^\n]{0,16}?(?<![A-Za-z0-9+/])"
                            r"([A-Za-z0-9+/]{40,70}={0,2})"
                            r"[ \t\"',;]*(?:\\n)?[ \t\"',;]*\r?$")
_LINE_PRIVATE = re.compile(r"-----(?:BEGIN|END) [A-Z0-9 ]*PRIVATE KEY")


def prefixed_key_lines(t):
    """``[(start, end)]`` of a private key's body lines whatever prefix
    each line has (``cat -n key.pem``, a commented-out key, a quoted log):
    three or more lines in a row of 40 to 70 base64 characters, two of them
    60+, with upper and lower case, digits and ``+`` or ``/``, not the
    body of a certificate or public key (a BEGIN line other than a private
    key's just before it)."""
    out = []
    group = []

    def flush():
        if len(group) >= 3 and sum(len(g[2]) >= 60 for g in group) >= 2:
            body = "".join(g[2] for g in group)
            if _mixed(body) and ("+" in body or "/" in body):
                a = t.rfind("\n", 0, max(0, group[0][0] - 1))
                before = t[a + 1:group[0][0]]
                if not ("-----BEGIN " in before and
                        not _LINE_PRIVATE.search(before)):
                    out.extend((g[0], g[1]) for g in group)
        group.clear()

    last = -2
    for m in _PREFIXED_LINE.finditer(t):
        line_start = t.rfind("\n", 0, m.start(1)) + 1
        if group and line_start != last + 1:
            flush()
        group.append((m.start(1), m.end(1), m.group(1)))
        last = m.end()
    flush()
    return out


_CONT_LINE = re.compile(r"[ \t]*([A-Za-z0-9_\-+/.~]{4,}={0,2})[\"'`]?[ \t]*"
                        r"\r?")
_LINE_END = re.compile(r"[=\\ \t\"'`]*\r?")


def continued(t, found):
    """Spans of the lines that continue a masked secret (a key or JWT
    wrapped at a width, a quoted-printable soft break): a masked span that
    reaches the end of a line 40 or more wide (but ``=``, ``\\``, a
    quote), then a line of one run of key characters, no wider, that is
    not plainly something else; line after line. ``found``: ``[(start,
    end, ...)]``."""
    out = []
    ends = sorted({f[1] for f in found})
    done = -1
    for e in ends:
        if e <= done:
            continue
        while True:
            nl = t.find("\n", e)
            if nl == -1 or _LINE_END.fullmatch(t, e, nl) is None:
                break
            ls = t.rfind("\n", 0, e) + 1
            width = nl - ls
            if width < 40:
                break
            ne = t.find("\n", nl + 1)
            ne = len(t) if ne == -1 else ne
            m = _CONT_LINE.fullmatch(t, nl + 1, ne)
            if m is None or ne - nl - 1 > width or plain(m.group(1)):
                break
            out.append((m.start(1), m.end(1), "continued secret"))
            e = m.end(1)
            done = e
    return out


def extra(t):
    """``[(start, end, kind)]`` found by the context rules (unsorted)."""
    out = []
    if "\n" in t:
        out += [sp + ("private key",) for sp in prefixed_key_lines(t)]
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
        out += [sp + ("URL password",) for sp in url_passwords(t)]
    if "=" in t:
        out += [m.span(1) + ("URL token",) for m in URL_QUERY.finditer(t)
                if not placeholder(m.group(1)) and
                (random_value(m.group(1)) or len(m.group(1)) >= 16)]
    rxs = (ASSIGN,) + \
        ((ENV_SPACE,) if "ENV" in t else ()) + \
        ((SQL_IDENTIFIED,) if "dentified" in t or "DENTIFIED" in t
         else ()) + \
        ((GH_SECRET,) if "secret set" in t else ()) + \
        ((REDIS_A,) if "redis-cli" in t else ()) + \
        ((FLAG,) if "-" in t else ()) + \
        ((XML_ELEM, XML_ATTR) if "<" in t else ()) + \
        ((KV_TAB,) if "\t" in t else ()) + \
        ((CURL_USER,) if "-u" in t else ()) + \
        ((SHORT_P,) if "-p" in t else ()) + \
        ((NETRC,) if "ogin" in t.lower() else ())
    if rxs:
        out += _assigned(rxs, t)
    out += [m.span() + ("private key",) for m in KEY_PAIR.finditer(t)
            if _key_pair(t, m)]
    return out


# ------------------------------------------------------------ normalising

# Characters (or escapes) the second look rewrites: anything non-ASCII, an
# ASCII control character other than the five that show as a blank or a
# line break (tab, LF, VT, FF, CR), a backslash-newline, a \uXXXX, \xXX or
# %XX escape, an HTML entity of a quote (&quot; &#34; &#x22; &apos; &#39;
# &#x27;: JSON in HTML).
_SPECIAL = re.compile(r"[^\t\n\x0b\x0c\r\x20-\x7e]+|\\\r?\n|"
                      r"\\u[0-9a-fA-F]{4}|\\x[0-9a-fA-F]{2}|%[0-9A-Fa-f]{2}|"
                      r"&(?:quot|apos|#34|#39|#[xX]2[27]);")
_ENTITIES = {"&quot;": '"', "&#34;": '"', "&#x22;": '"', "&#X22;": '"',
             "&apos;": "'", "&#39;": "'", "&#x27;": "'", "&#X27;": "'"}
_ASCII_CONTROL = re.compile(r"[\x00-\x08\x0e-\x1f\x7f]")
# Control characters (Cc) that show as a blank or a line break: they split
# a key the way a space does (and \x1c-\x1f, \x85 are str.split() blanks
# but show as nothing, so they are dropped).
_SHOWN_CONTROLS = frozenset("\t\n\x0b\x0c\r")
_KEY_CHARS = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
                 "0123456789+/=_-.")
# What an escape is decoded to: a key character, or a quote (System.Text.Json
# writes the quotes of JSON nested in a string as \u0022).
_DECODED = _KEY_CHARS | set("\"'")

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
        return c if c in _DECODED else piece
    if piece[0] == "%":
        c = chr(int(piece[1:], 16))
        return c if c in _DECODED else piece
    if piece[0] == "&":
        return _ENTITIES[piece]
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
            "&" not in text and not _ASCII_CONTROL.search(text):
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
