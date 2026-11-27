"""A generated test of the password-assignment rules (pmtool/mask_rules.py):
a small grammar of how a secret is written next to its name, enumerated,
each combination checked against what the rules promise.

Dimensions: :data:`NAMES` (a name holding a secret, one describing it, or
an ordinary word) x :data:`FORMS` (separators, flags, code, shell and
config forms, JSON and escaped JSON, XML) x :data:`QUOTES` (none, quotes,
triple quotes, string-literal prefixes) x :data:`VALUES` (random, base64,
with punctuation, a blank or a quote, hex, UUID, and values that are not
secrets: placeholders, dates, paths, code, words...) x :data:`INSERTS`
(invisible and control characters in the value or the name) x
:data:`CONTEXTS` (text around it).

:func:`expected` is the rule: a value is masked when its name holds a
secret and the value looks like one (a hex or UUID value only when the
name doesn't describe the secret: ``token_sha``, ``secret_id``); the text
is kept byte for byte otherwise. :func:`compatible` leaves out what can't
be written (a value holding punctuation, a blank or a quote unquoted: there
``&`` or a blank ends it; a single quote inside single quotes...).

The product is too large to run whole, so :func:`combinations` takes
every pair of values of every two dimensions at least once (pairwise
coverage, the rest chosen by a seeded random generator), plus a seeded
sample of the whole product: deterministic, a few seconds. A form the
rules miss shows up here as a failing combination (with the text to
reproduce it), not as a QA bug. Fake values are built at run time.
"""
import itertools
import random
import unicodedata
import unittest

from pmtool import mask_rules, text_mask, transcript_mask as tm
from tests.test_mask_gaps import B64, HEX, rand

PW, TOK, SEC = "pass" + "word", "tok" + "en", "sec" + "ret"
SQ, DQ = "'", '"'
TSQ, TDQ = SQ * 3, DQ * 3

# (name, kind): "secret" holds one, "meta" describes one (a hex or UUID
# after it is kept), "plain" is not a secret name
NAMES = [(n, "secret") for n in (
    PW, PW.upper(), PW.capitalize(), "db_" + PW, "db-" + PW,
    "DB_" + PW.upper() + "_2", PW.upper() + "2", "db" + PW.capitalize(),
    PW + "Value", "apiKey", "api_key", "API-KEY", "api.key",
    "stripe.api.key", "client_" + SEC, SEC + "String", "auth_" + TOK,
    TOK + "Value", "pass" + "phrase", "DB_PASS", "smtp_pass", "signing_key",
    "x_api_key", "private-key", "MYSQL_PWD", "pwd", "passwd", "DB_PASSWD",
    "store" + "pass", "spring.datasource." + PW, "PG" + PW.upper(),
    "credentials", "SECRET_KEY", "GITHUB_" + TOK.upper(), "access_" + TOK,
    "refresh_" + TOK, "OAUTH_CLIENT_" + SEC.upper(), "encryption_key",
    "master_key", "app_key", "license_key", "deploy_key", "access_key",
    "api" + SEC.capitalize(), "api_" + SEC + "_key", TOK.upper() + "_2",
    "bot_" + TOK, "webhook_" + SEC, "key" + PW.capitalize(),
    "keystore" + PW.capitalize(), "trustStore" + PW.capitalize(),
    "api-" + TOK, "process.env.DB_" + PW.upper())] + \
    [(n, "meta") for n in (
        TOK + "_sha", SEC + "_id", TOK + "Id", PW + "_hash", SEC + "Digest",
        TOK + "_fingerprint", TOK + "-refresh", SEC + "_version")] + \
    [(n, "plain") for n in (
        "bypass", "compass", TOK + "izer", SEC + "ary", "monkey", "design",
        "passValue", "keypassx", "username", "host", "author", "turkey")]

# (template, quotable, kind): {n} name, {v} value (quoted as QUOTES say
# when quotable); kind "flag" takes no string-literal prefix, "quoted"
# needs a quote (a blank between name and value)
FORMS = [
    ("{n}={v}", True, "assign"), ("{n} = {v}", True, "assign"),
    ("{n}: {v}", True, "assign"), ("{n}:{v}", True, "assign"),
    ("{n} := {v}", True, "assign"), ("{n} => {v}", True, "assign"),
    ("{n}:\t{v}", True, "assign"), ("{n}    =    {v}", True, "assign"),
    ("export {n}={v}", True, "assign"), ("  {n}: {v}", True, "assign"),
    ("'{n}' => {v}", True, "assign"), ('"{n}": {v}', True, "assign"),
    ('"{n}" : {v}', True, "assign"), ("{n}={v} # prod", True, "assign"),
    ("{n}: {v}  # set in CI", True, "assign"), ("set {n}={v}", True, "assign"),
    ("$env:{n} = {v}", True, "assign"), ("{n}={v} ./run.sh", True, "assign"),
    ("ENV {n}={v}", True, "assign"),
    ("docker run -e {n}={v} img", True, "assign"),
    ("--build-arg {n}={v}", True, "assign"),
    ("--from-literal={n}={v}", True, "assign"),
    ('os.environ["{n}"] = {v}', True, "assign"),
    ("$config['{n}'] = {v};", True, "assign"),
    ("let {n} = {v};", True, "assign"), ("String {n} = {v};", True, "assign"),
    ("private static final String {n} = {v};", True, "assign"),
    (":{n} => {v}", True, "assign"), ("[{n}]={v}", True, "assign"),
    ("{n}\t{v}", True, "assign"), ("{n}\t\t{v}", True, "assign"),
    ("--{n}={v}", True, "flag"), ("--{n} {v}", True, "flag"),
    ("-{n} {v}", True, "flag"), ("cmd -x --{n} {v} -y", True, "flag"),
    ("define('{n}', {v});", True, "quoted"),
    ('os.environ.setdefault("{n}", {v})', True, "quoted"),
    ("#define {n} {v}", True, "quoted"), ("ENV {n} {v}", True, "quoted"),
    ("ALTER USER app WITH {n} {v};", True, "quoted"),
    ('{{"{n}": "{v}"}}', False, "json"), ('{{"{n}":"{v}"}}', False, "json"),
    ('{{\\"{n}\\":\\"{v}\\"}}', False, "json"),
    ('{{\\"{n}\\": \\"{v}\\"}}', False, "json"),
    ('{{\\\\\\"{n}\\\\\\":\\\\\\"{v}\\\\\\"}}', False, "json"),
    ("{{'{n}': '{v}'}}", False, "json-sq"),
    ('"Secret": "{{\\"user\\":\\"app\\",\\"{n}\\":\\"{v}\\"}}"', False,
     "json"),
    ("<{n}>{v}</{n}>", False, "xml"),
    ('<add key="{n}" value="{v}"/>', False, "xml"),
]

# (open, close): how a quotable value is quoted
QUOTES = [("", ""), (DQ, DQ), (SQ, SQ), ("`", "`"), (TDQ, TDQ), (TSQ, TSQ),
          ('r"', DQ), ("b'", SQ), ("$'", SQ), ('@"', DQ), ('("', '")'),
          ("( '", "' )")]
_PREFIXED = {TDQ, TSQ, 'r"', "b'", "$'", '@"', '("', "( '"}
_DQ_OPEN = {DQ, TDQ, 'r"', '("'}          # where \" is a quote inside
_SQ_OPEN = {SQ, TSQ, "b'", "$'", "( '"}

_A = rand("grammar-a", 10)
_B = rand("grammar-b", 14)
# (value, shape):
#   random    a secret, any form
#   punct     a secret holding what ends an unquoted value: quoted only
#   punct-dq  a secret holding \" or ': inside double quotes only
#   punct-sq  a secret holding ": inside single quotes only
#   hex/uuid  a secret after a name holding one, kept after one
#             describing it
#   kept      never masked, any form
#   kept-q    never masked: quoted only (it holds a blank)
#   kept-bare never masked: code, unquoted only
VALUES = [
    (rand("grammar-r1", 24), "random"), (rand("grammar-r2", 32), "random"),
    ("Q7" + rand("grammar-b64", 30, B64) + "==", "random"),
    (_A + "!" + _B, "random"), (_A + "@" + _B, "random"),
    (_A + "^*" + _B, "random"), (_A + "-_" + _B, "random"),
    (_A + "#" + _B, "random"), (_A + "%" + _B, "random"),
    (_A + ":" + _B, "random"), (_A + "/" + _B, "random"),
    (_A + "$" + _B, "random"), (_A + "=" + _B, "random"),
    (_A + "~" + _B, "random"), ("9" + rand("grammar-digit", 20), "random"),
    (rand("grammar-low", 20, "abcdefghijklmnopqrstuvwxyz0123456789"),
     "random"), (rand("grammar-12", 12), "random"),
    (rand("grammar-long", 200, B64), "random"),
    (_A + "&" + _B, "punct"), (_A + ";" + _B, "punct"),
    (_A + "," + _B, "punct"), (_A + "|" + _B, "punct"),
    (_A + "(" + _B, "punct"), (_A + "<" + _B, "punct"),
    (_A + "[" + _B, "punct"), (_A + "{" + _B, "punct"),
    (_A + ")" + _B, "punct"), (_A + " " + _B, "punct"),
    (_A + "\\" + DQ + _B, "punct-dq"), (_A + SQ + _B, "punct-dq"),
    (_A + DQ + _B, "punct-sq"),
    (rand("grammar-hex", 40, HEX), "hex"),
    ("3f2a9c1e-7b4d-4e8a-9f10-2c3d4e5f6a7b", "uuid"),
    ("<" + PW + ">", "kept"), ("${DB_PASS}", "kept"), ("$DB_PASS", "kept"),
    ("changeme", "kept"), ("********", "kept"),
    ("correct-horse-battery-staple", "kept"),
    ("2026-11-27T10:37:22Z", "kept"), ("2026-11-27", "kept"),
    ("1234567", "kept"), ("1764239842", "kept"),
    ("/run/" + SEC + "s/db", "kept"), ("settings.SECRET_KEY", "kept"),
    ("abc123", "kept"), ("true", "kept"), ("none", "kept"), ("null", "kept"),
    ("https://example.com/x", "kept"), ("3f2a9c1e7b4d", "kept"),
    ("your-" + PW + "-here", "kept"), ("[masked]", "kept"),
    ("vault:" + SEC + "/data/db#" + PW, "kept"),
    ("projects/123/" + SEC + "s/db-" + PW + "/versions/latest", "kept"),
    ("op://vault/item/" + PW, "kept"), ("%APPDATA%", "kept"),
    ("xxxxxxxxxxxxxxxx", "kept"),
    ("see the vault", "kept-q"), ("Use step 2 first", "kept-q"),
    ("${{ secrets.DB_PASS }}", "kept-q"),
    ("{{ .Values.db." + PW + " }}", "kept-q"),
    ("getpass()", "kept-bare"), ("os.getenv('DB_PASS')", "kept-bare"),
    ('os.environ["DB_PASS"]', "kept-bare"),
    ("secrets.token_hex(16)", "kept-bare"), ("None", "kept-bare"),
]

# (where, text): an invisible or control character in the value (after
# its 5th character) or the name (after its 2nd), or nothing; "\\u200b"
# is the six characters of the escape
INSERTS = [("", ""), ("value", "​"), ("value", "͏"),
           ("value", "\x7f"), ("value", "\x00"), ("value", "\x1b"),
           ("value", "\x85"), ("value", "️"), ("value", "⁠"),
           ("value", "­"), ("value", "‎"), ("value", "‮"),
           ("value", "﻿"), ("value", "\U000e0041"),
           ("value", "\\u200b"), ("value", "\x9b"), ("value", "\x1f"),
           ("name", "​"), ("name", "\x07"), ("name", "͏"),
           ("name", "\x7f")]

CONTEXTS = [("", ""), ("Output:\n", "\nend"), ("see ", " now"),
            ("- ", ";"), ("[2026-11-27 10:00] ", ""), ("`", "`"),
            ("> ", ""), ("| ", " |"), ("# ", ""), ("\t", ""),
            ("$ ", " && echo ok"), ("2026-11-27T10:00:00Z INFO ", "")]

DIMS = (NAMES, FORMS, QUOTES, VALUES, INSERTS, CONTEXTS)


def compatible(name, form, quote, value, insert, context):
    """Can the combination be written (and read one way)?"""
    tmpl, quotable, kind = form
    v, shape = value
    opener = quote[0]
    if not quotable and opener:
        return False
    if kind == "flag" and opener in _PREFIXED:
        return False
    if kind == "quoted" and opener in ("", "`"):
        return False        # a blank or comma, then an unquoted word
    quoted = bool(opener) or not quotable
    if shape in ("punct", "kept-q") and (not quoted or kind == "xml"):
        return False
    if shape == "punct-dq" and not (opener in _DQ_OPEN or
                                    kind == "json" and SQ in v):
        return False
    if shape == "punct-sq" and not (opener in _SQ_OPEN or kind == "json-sq"):
        return False
    if shape == "kept-bare" and (quoted or kind == "flag"):
        return False
    if SQ in v and shape != "punct-dq" and (opener in _SQ_OPEN or
                                            kind == "json-sq"):
        return False
    if "`" in v and opener == "`":
        return False
    if kind == "xml" and not name[0][:1].isalpha():
        return False
    if insert[0] == "name" and len(name[0]) < 4:
        return False
    return True


def expected(name, form, quote, value, insert, context):
    """"masked" or "kept"."""
    nkind, shape = name[1], value[1]
    if nkind == "plain" or shape.startswith("kept"):
        return "kept"
    if shape in ("hex", "uuid") and nkind == "meta":
        return "kept"
    return "masked"


def build(name, form, quote, value, insert, context):
    """(text, value as written)."""
    n, v = name[0], value[0]
    if insert[0] == "value":
        v = v[:5] + insert[1] + v[5:]
    if insert[0] == "name":
        n = n[:2] + insert[1] + n[2:]
    tmpl, quotable, _ = form
    q = quote[0] + v + quote[1] if quotable else v
    return context[0] + tmpl.format(n=n, v=q) + context[1], v


def visible(text):
    """``text`` as a reader sees it: invisible and control characters
    (other than tab and line breaks), combining marks and escapes of them
    removed."""
    text = text.replace("\\u200b", "")
    out = []
    for c in text:
        if c in "\t\n\r":
            out.append(c)
            continue
        if mask_rules.invisible(c, out[-1] if out else "") or \
                unicodedata.category(c) in ("Cc", "Cf", "Mn", "Me"):
            continue
        out.append(c)
    return "".join(out)


def combinations(seed=13, sample=2500):
    """Every pair of values of every two dimensions at least once (the
    other dimensions picked at random, retried until compatible), plus a
    random sample of the product; no repeats, deterministic."""
    rng = random.Random(seed)
    seen, out = set(), []

    def add(combo):
        key = tuple(DIMS[i].index(c) for i, c in enumerate(combo))
        if key not in seen and compatible(*combo):
            seen.add(key)
            out.append(combo)
            return True
        return False

    for i, j in itertools.combinations(range(len(DIMS)), 2):
        for a in DIMS[i]:
            for b in DIMS[j]:
                for _ in range(20):
                    combo = [rng.choice(d) for d in DIMS]
                    combo[i], combo[j] = a, b
                    if compatible(*combo):
                        add(combo)
                        break
    tries = 0
    while sample and tries < sample * 4:
        tries += 1
        if add([rng.choice(d) for d in DIMS]):
            sample -= 1
    return out


def check(combo):
    """None, or why ``combo`` fails (with the text, to reproduce it)."""
    text, v = build(*combo)
    want = expected(*combo)
    got = text_mask.mask_text(text)
    if want == "kept":
        if got != text:
            return "kept expected, got %r from %r" % (got, text)
        return None
    plain = visible(v)
    probes = [plain[:8], plain[-8:]]
    for label, out in (("task text", visible(got)),
                       ("transcript", visible(str(tm.mask(text))))):
        left = [p for p in probes if p in out]
        if left:
            return "%s: masked expected, %r left in %r from %r" % (
                label, left, out, text)
    return None


class Grammar(unittest.TestCase):
    def test_combinations(self):
        combos = combinations()
        self.assertGreater(len(combos), 10000)
        masked = sum(expected(*c) == "masked" for c in combos)
        self.assertGreater(masked, 3000)
        self.assertGreater(len(combos) - masked, 3000)
        bad = [why for why in map(check, combos) if why]
        self.assertEqual(bad[:20], [], "%d of %d combinations fail"
                         % (len(bad), len(combos)))

    def test_pairwise_coverage(self):
        # every value of every dimension is used, in a combination that
        # was checked
        combos = combinations()
        for i, d in enumerate(DIMS):
            used = {DIMS[i].index(c[i]) for c in combos}
            self.assertEqual(used, set(range(len(d))), "dimension %d" % i)


if __name__ == "__main__":
    unittest.main()
