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
from tests.test_mask_gaps import ALNUM, B64, HEX, rand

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
    "api-" + TOK, "process.env.DB_" + PW.upper(),
    # Sprint 15: pw, auth (base64 values only: see VALUES' "b64auth"),
    # salt, SSHPASS, AccountKey, wp-config's and HMAC keys
    "DB_PW", "SSH" + "PASS", "AccountKey", "AUTH_KEY", "NONCE_SALT",
    "HMAC_KEY", "LOGGED_IN_KEY", "SECURE_AUTH_SALT",
    # past the name rule's word caps (8 words before, 40 characters each)
    "SPRING_DATASOURCE_HIKARI_PRIMARY_DB_" + PW.upper(),
    "averyveryverylongservicenameprefix_" + PW)] + \
    [(n, "meta") for n in (
        TOK + "_sha", SEC + "_id", TOK + "Id", PW + "_hash", SEC + "Digest",
        TOK + "_fingerprint", TOK + "-refresh", SEC + "_version",
        PW + "Policy", TOK + "Lifetime", PW + "Hint", PW + "_policy",
        SEC + "Rotation", TOK + "Type")] + \
    [(n, "plain") for n in (
        "bypass", "compass", TOK + "izer", SEC + "ary", "monkey", "design",
        "passValue", "keypassx", "username", "host", "author", "turkey",
        "oauth", "authority", "saltstack", "pwned", "pword")]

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
    ("#define {n} {v}", True, "quoted"),
    # Dockerfile's legacy ENV NAME value: unquoted too (Sprint 15)
    ("ENV {n} {v}", True, "assign"),
    # Sprint 15: YAML tags and anchors, '->', prose, YAML block scalars
    ("  {n}: !!str {v}", True, "assign"), ("  {n}: &anchor {v}", True,
                                            "assign"),
    ("{n} -> {v}", True, "assign"), ("The {n} is {v} for now", True,
                                      "assign"),
    ("the {n} has been set to {v}", True, "assign"),
    ("  {n}: |\n    {v}\n", False, "assign"),
    ("  {n}: >-\n    {v}", False, "assign"),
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
    # quote spellings: JSON nested in a string by System.Text.Json
    # (\u0022), C and Python escapes (\x22), JSON in HTML (&quot;)
    ('{{\\u0022{n}\\u0022:\\u0022{v}\\u0022}}', False, "spelled"),
    ('{{\\u0022{n}\\u0022: \\u0022{v}\\u0022}}', False, "spelled"),
    ("{{\\u0027{n}\\u0027: \\u0027{v}\\u0027}}", False, "spelled"),
    ('{{\\x22{n}\\x22:\\x22{v}\\x22}}', False, "spelled"),
    ('{{&quot;{n}&quot;:&quot;{v}&quot;}}', False, "spelled"),
    ('{{&#34;{n}&#34;: &#34;{v}&#34;}}', False, "spelled"),
    ('data-config="{{&quot;{n}&quot;:&quot;{v}&quot;}}"', False, "spelled"),
    # flags with the value joined or no name of a secret: the value alone
    # says it is one ({n} unused)
    ("curl -u admin:{v} https://x", False, "noname"),
    ("curl -uadmin:{v} https://x", False, "noname"),
    ("curl --user=admin:{v}", False, "noname"),
    ("curl --proxy-user px:{v} https://x", False, "noname"),
    ('curl -u "admin:{v}" https://x', False, "noname"),
    ("mysql -uroot -p{v} app", False, "noname"),
    ("sshpass -p{v} ssh host", False, "noname"),
    ("docker login -u me -p {v} registry", False, "noname"),
    # Sprint 15: no name, a telling place
    ("CREATE USER app IDENTIFIED BY {v};", False, "noname"),
    ("gh secret set DB_" + PW.upper() + " --body {v}", False, "noname"),
    ("redis-cli -h cache -a {v} ping", False, "noname"),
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
#   punct     a secret holding what ends a shell word (& , ; | ( ) < >
#             { } [ ]): any form (.env, YAML and --password= take it
#             unquoted), but a blank: quoted only
#   punct-dq  a secret holding \" or ': inside double quotes only
#   punct-sq  a secret holding ": inside single quotes only
#   hex/uuid  a secret after a name holding one, kept after one
#   word      describing it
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
    # past every length cap the rules had (256 judged, 1024 in a URL)
    (rand("grammar-300", 300, B64), "random"),
    (rand("grammar-1100", 1100, B64), "random"),
    # generated with a symbol first ('/' first is a path: a PM decision)
    ("+" + rand("grammar-plus", 23), "random"),
    ("-" + rand("grammar-dash", 23), "random"),
    ("!" + rand("grammar-bang", 23), "random"),
    ("*" + rand("grammar-star", 23), "random"),
    ("^" + rand("grammar-caret", 23), "random"),
    # a generated password with several stop characters
    (_A[:6] + "&" + _B[:5] + ",(" + _A[6:] + ")" + _B[5:] + "}", "punct"),
    # words run together: a secret after a name holding one, kept after a
    # name describing one (passwordPolicy: MinLength12Chars)
    ("MinLength12Chars", "word"), ("OneHour3600s", "word"),
    ("FirstPet2Name", "word"), ("RotateEvery90Days", "word"),
    (_A + "&" + _B, "punct"), (_A + ";" + _B, "punct"),
    (_A + "," + _B, "punct"), (_A + "|" + _B, "punct"),
    (_A + "(" + _B, "punct"), (_A + "<" + _B, "punct"),
    (_A + "[" + _B, "punct"), (_A + "{" + _B, "punct"),
    (_A + ")" + _B, "punct"), (_A + " " + _B, "punct"),
    (_A + "\\" + DQ + _B, "punct-dq"), (_A + SQ + _B, "punct-dq"),
    (_A + DQ + _B, "punct-sq"),
    # Sprint 15: letters only (both cases), one case with symbols, the
    # shapes judged on a cut part or read as code (a word head then ( or
    # [, a regex escape inside, a quote first, a setting name inside,
    # trailing punctuation, '=>' first)
    (rand("grammar-letters", 16, ALNUM[:52]), "random"),
    (rand("grammar-letters12", 12, ALNUM[:52]), "random"),
    ("Q" + rand("grammar-upper-sym", 13, "ABCDEFGHIJKLMNOPQRSTUVWXYZ#+!*"),
     "random"),
    ("q" + rand("grammar-lower-sym", 13, "abcdefghijklmnopqrstuvwxyz#+!*%"),
     "random"),
    ("o(" + _A + "#L/n[!-" + _B[:4], "punct"),
    ("tDtQ[" + _A + _B[:4], "punct"),
    (_A[:5] + ".Z\\w" + _B, "punct-dq"),
    (_A[:5] + "&hk" + "L=" + _B, "punct"),
    (_A + ";|)", "punct"),
    (">>!" + _A, "punct"),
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
    # Sprint 15: plainly not a secret, after any name (mask_rules.plain)
    ("notavailable", "kept"), ("CorrectHorseBattery", "word"),
    ("read:org,repo,workflow", "kept"), ("ops@example.com", "kept"),
    ("SEE_THE_VAULT", "kept"), ("Fix the login page", "kept-q"),
    ("see the vault", "kept-q"), ("Use step 2 first", "kept-q"),
    ("${{ secrets.DB_PASS }}", "kept-q"),
    ("{{ .Values.db." + PW + " }}", "kept-q"),
    ("getpass()", "kept-bare"), ("os.getenv('DB_PASS')", "kept-bare"),
    ('os.environ["DB_PASS"]', "kept-bare"),
    ("secrets.token_hex(16)", "kept-bare"), ("None", "kept-bare"),
    ('os.environ.get("DB_PASS", "")', "kept-bare"),
    ("getSecret('db', 'prod')", "kept-bare"),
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
    quoted = bool(opener) or kind in ("json", "json-sq", "xml", "spelled")
    if shape == "kept-q" and (not quoted or kind == "xml"):
        return False
    if " " in v and not quoted and shape != "kept-bare":
        return False        # a blank ends an unquoted value (code with a
        #                     blank, os.getenv("X", ""), is written so)
    if shape == "punct" and kind == "xml":
        return False
    if kind == "noname" and (shape in ("punct-dq", "punct-sq") or
                             ("-p" in form[0] and v[:1] == "-")):
        return False
    if kind == "spelled" and shape in ("punct-dq", "punct-sq"):
        return False
    if shape == "punct-dq" and not (opener in _DQ_OPEN or not quoted or
                                    kind == "json" and SQ in v):
        return False
    if shape == "punct-sq" and not (opener in _SQ_OPEN or not quoted or
                                    kind == "json-sq"):
        return False
    if not quoted and (DQ in v or SQ in v) and kind == "flag" and \
            "{n} {v}" in tmpl:
        return False        # --name ab"cd: the shell's quote
    if shape == "kept-bare" and (quoted or kind == "flag"):
        return False
    if SQ in v and shape != "punct-dq" and (opener in _SQ_OPEN or
                                            kind == "json-sq"):
        return False
    if "`" in v and opener == "`":
        return False
    if kind == "xml" and not name[0][:1].isalpha():
        return False
    if kind == "noname" and (name, insert[0]) != (NAMES[0], insert[0]):
        return False        # the name is unused: one per value
    if insert[0] == "name" and len(name[0]) < 4:
        return False
    return True


def expected(name, form, quote, value, insert, context):
    """"masked" or "kept"."""
    nkind, shape = name[1], value[1]
    if form[2] == "noname":
        nkind = "secret"
        v = value[0]
        if " -p" in form[0] and not (any(c.isupper() for c in v) and
                                     any(c.islower() for c in v) and
                                     any(c.isdigit() for c in v)):
            # -p is no secret's name (pm -p PROJECT): a value there needs
            # both cases and a digit, or to look generated wherever it
            # stands (masking-judge-every-token: not promised either way)
            return "kept" if value[1] in ("hex", "uuid", "word") or \
                value[1].startswith("kept") else "either"
    if shape.startswith("kept"):
        return "kept"
    if nkind == "plain":
        # masking-judge-every-token: no name list decides; a value of 24+
        # letters and digits (or '-' '_') in one run is masked wherever it
        # stands (mask_rules.standing), a shorter or split one is not
        # promised either way after a name that holds no secret word
        v = value[0]
        if shape == "random" and len(v) >= 24 and \
                all(c.isalnum() or c in "-_" for c in v):
            return "masked"
        return "kept" if shape in ("hex", "uuid", "word") else "either"
    if shape in ("hex", "uuid", "word") and nkind == "meta":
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
    # the forms with no name, whole: every value, with and without an
    # insertion, in a context picked at random
    for form in (f for f in FORMS if f[2] == "noname"):
        for value in VALUES:
            for insert in (INSERTS[0], rng.choice(INSERTS[1:17])):
                add([NAMES[0], form, QUOTES[0], value, insert,
                     rng.choice(CONTEXTS)])
    return out


def check(combo):
    """None, or why ``combo`` fails (with the text, to reproduce it)."""
    text, v = build(*combo)
    want = expected(*combo)
    if want == "either":
        return None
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

    def test_size(self):
        # the dimensions QA's Sprint 14 bugs fell outside are in
        combos = combinations()
        kinds = {c[1][2] for c in combos}
        self.assertTrue({"spelled", "noname"} <= kinds)
        self.assertGreater(len(combos), 25000)
        self.assertGreater(max(len(c[3][0]) for c in combos), 1024)

    def test_pairwise_coverage(self):
        # every value of every dimension is used, in a combination that
        # was checked
        combos = combinations()
        for i, d in enumerate(DIMS):
            used = {DIMS[i].index(c[i]) for c in combos}
            self.assertEqual(used, set(range(len(d))), "dimension %d" % i)


# ------------------------------------------------------------ URLs

URL_SYMBOLS = "!#$%^&*()=+[]{}|;:,.?/~@-_\"'<>`"


def url_passwords():
    """(tag, password) of 20 characters: letters and digits with each
    symbol first, in the middle and last, and '@' followed by each
    symbol (postgres://app:ab@!x@db...); one of 1000. A password starting
    with $ % { < reads as a template (redis://:${PW}@h) and is kept: a
    limit (docs/storage.md)."""
    out = []
    for i, c in enumerate(URL_SYMBOLS):
        base = rand("url-%d" % i, 19)
        if c not in "$%{<":     # a template start (${PW}): a limit
            out.append(("first %r" % c, c + base))
        out += [("mid %r" % c, base[:9] + c + base[9:]),
                ("last %r" % c, base + c),
                ("at then %r" % c, base[:7] + "@" + c + base[7:-1])]
    # Sprint 15: '@', a word, then an end of a URL (/ ? #); 1 to 5 digits
    # then one (not a port)
    for i, c in enumerate("/?#"):
        base = rand("url-s15-%d" % i, 19)
        out += [("at word then %r" % c, base[:5] + "@" + base[5:13] + c +
                 base[13:]),
                ("digits then %r" % c, "1" + c + base),
                ("5 digits then %r" % c, "40404" + c + base[:12])]
    out.append(("long", rand("url-long", 1000, B64)))
    return out


URL_USERS = ("app", "", "me@example.com", "a.b-c")
URL_HOSTS = ("db.example.com", "10.0.0.12", "[fe80::1]", "[fe80::1%25en0]",
             "localhost", "db.example.com:5432", "[::1]:6379",
             "db_primary:5432", "h1.example.com:27017,h2.example.com:27017")
URL_TAILS = ("", "/app", "/app?sslmode=require", "#frag", ". Next", ")",
             ", then", "!")
URL_CONTEXTS = (("", ""), ("DATABASE_URL=", ""), ('"url": "', '"'),
                ("<", ">"), ("see ", " now"), ("[db](", ")"),
                # Sprint 15: escaped JSON, a markdown table cell
                ('{\\"url\\":\\"', '\\"}'), ("|", "|ok|"))
URL_KEEP = ("http://localhost:8080/@user", "https://github.com/org/repo@main",
            "git+ssh://git@github.com:org/repo.git",
            "http://host:8080?next=a@b", "http://host:8080#a@b",
            '{"url":"https://host:443","email":"ops@example.com"}',
            '{"a":"https://x:y","b":"c@d.com"}',
            '<a href="http://localhost:8080">x</a> me@example.com',
            "ssh://deploy@host:22/srv", "https://user@example.com/x",
            "redis://:changeme@cache:6379", "smtp://user:${SMTP_PASS}@mx",
            "http://localhost:3000/users/me@example.com",
            "| http://localhost:8080 | ok |", "https://u@x.com/a@b.com")


def url_cases(seed=14):
    """(text, password): every password with every user, a host, tail and
    context picked at random (a password holding the context's own quote
    or bracket is left out: it ends the URL there)."""
    rng = random.Random(seed)
    out = []
    for tag, pw in url_passwords():
        for user in URL_USERS:
            for _ in range(3):
                ctx = rng.choice(URL_CONTEXTS)
                if ctx[1] and ctx[1] in pw or "(" in ctx[0] and ")" in pw:
                    ctx = ("", "")
                host, tail = rng.choice(URL_HOSTS), rng.choice(URL_TAILS)
                scheme = rng.choice(("postgres", "redis", "mongodb+srv",
                                     "amqp", "mysql"))
                out.append((ctx[0] + scheme + "://" + user + ":" + pw + "@" +
                            host + tail + ctx[1], pw))
    return out


class UrlGrammar(unittest.TestCase):
    """URL passwords: every symbol first, inside, last and after an '@';
    users, hosts (IPv4, IPv6, a zone, a port), tails, contexts. The whole
    password goes (no 8 characters of it left); URLs with no password are
    kept byte for byte."""

    def test_passwords_masked(self):
        bad = []
        cases = url_cases()
        self.assertGreater(len(cases), 1400)
        for text, pw in cases:
            for label, fn in (("task text", text_mask.mask_text),
                              ("transcript", lambda x: str(tm.mask(x)))):
                got = fn(text)
                left = [pw[i:i + 8] for i in range(0, len(pw) - 7)
                        if pw[i:i + 8] in got]
                if left:
                    bad.append("%s: %r left in %r" % (label, left[0], got))
        self.assertEqual(bad[:10], [], "%d of %d" % (len(bad), len(cases)))

    def test_kept(self):
        for text in URL_KEEP:
            self.assertEqual(text_mask.mask_text(text), text)


# ------------------------------------------------------------ tokens

URLSAFE = B64[:-2] + "-_"
UPPER_DIGITS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"

# (kind, prefix, body alphabet, body length, suffix): built at run time
TOKEN_SHAPES = (
    ("whsec", "wh" + "sec_", B64, 32, ""),
    ("glpat", "gl" + "pat-", URLSAFE, 20, ""),
    ("ya29", "ya" + "29.", URLSAFE, 40, ""),
    ("npm", "np" + "m_", B64[:-2], 36, ""),
    ("pypi", "py" + "pi-AgEIcHlwaS5vcmc", URLSAFE, 60, ""),
    ("sendgrid", "S" + "G.", URLSAFE, 22, "." + rand("sg-tail", 43)),
    ("twilio", "S" + "K", HEX, 32, ""),
    ("digitalocean", "do" + "p_v1_", HEX, 64, ""),
    ("huggingface", "h" + "f_", B64[:-2], 34, ""),
    ("ghp", "gh" + "p_", B64[:-2], 36, ""),
    ("github_pat", "github" + "_pat_", B64[:-2] + "_", 82, ""),
    ("anthropic", "sk-" + "ant-api03-", URLSAFE, 80, ""),
    ("openai", "sk-", B64[:-2], 48, ""),
    ("openai proj", "sk-" + "proj-", URLSAFE, 60, ""),
    ("aws id", "AK" + "IA", UPPER_DIGITS, 16, ""),
    ("slack", "xo" + "xb-", B64[:-2] + "-", 30, ""),
    ("google", "AI" + "za", URLSAFE, 35, ""),
    ("stripe", "sk" + "_live_", B64[:-2], 24, ""),
    ("jwt", "ey" + "JhbGciOiJIUzI1NiJ9.", URLSAFE, 30,
     "." + rand("jwt-sig", 43, URLSAFE)),
)
# (before, after) a key: joined by '_', '-', '.', '/', ':', '=', a quote, a
# bracket, a blank, or a word
TOKEN_JOINS = (("", ""), (" ", " "), ("rotate_", ""), ("", "_old"),
               ("OLD_", "_2"), ("x-", "-prod"), ("a.", ".b"), ("/", "/"),
               ("key:", ","), ("K=", ";"), ('"', '"'), ("(", ")"),
               ("aws_", "_id"), ("`", "`"))
TOKEN_KEEP = ("the asia_pacific_rollout_2026 plan",
              "ASIAPACIFICROLLOUT2026 milestone",
              "see docs/wh" + "sec_/webhooks/overview/signing/index",
              "skill_sk-list-of-things",
              "mask_rules.py:44 (Stripe webhook secret)", "risk-sk-analysis")


# An ``sk-`` inside a hyphenated lower-case slug of ordinary words is not
# a key (the sk- rule, transcript_mask._SK_SLUG): the words, the slug's
# start before ``sk-`` and the text around it
SLUG_WORDS = ("something", "long", "name", "fix", "the", "login", "page",
              "move", "old", "notes", "a", "cleanup", "runs", "branch")
SLUG_STARTS = ("task-", "risk-", "pm/task-", "desk-", "qa-", "")
SLUG_AROUND = (("", ""), ("see ", " today"), ("`", "`"), ("(", ")"),
               ("branch ", "."), ('"', '",'))


def slug_keeps(seed=16):
    """Texts holding an ``sk-`` slug of 2 to 6 ordinary words: kept."""
    rng = random.Random(seed)
    out = []
    for start in SLUG_STARTS:
        for before, after in SLUG_AROUND:
            for n in range(2, 7):
                words = [rng.choice(SLUG_WORDS) for _ in range(n)]
                out.append(before + start + "sk-" + "-".join(words) + after)
    return out


def slug_masks(seed=17):
    """(text, probe): what looks like a slug but isn't one of words (a
    digit, a capital, '_', a word longer than a word, no hyphen): masked
    as a key."""
    rng = random.Random(seed)
    out = []
    for start in SLUG_STARTS:
        for tail in ("something-long-name9", "Something-long-name",
                     "something_long-name", "something-" + "q" * 20,
                     "abcdefghijklmnopqrstuv", "proj-" + rand(
                         "slug-proj-" + start, 24, URLSAFE)):
            before, after = rng.choice(SLUG_AROUND)
            out.append((before + start + "sk-" + tail + after,
                        tail[-12:-1]))
    return out


def token_cases(seed=15):
    """(text, probe): each key shape with every character of its alphabet
    first and last, each join, at random otherwise."""
    rng = random.Random(seed)
    out = []
    for kind, prefix, alpha, n, suffix in TOKEN_SHAPES:
        for i, c in enumerate(alpha):
            for at in ("first", "last"):
                body = rand("tok-%s-%d" % (kind, i), n - 1, alpha)
                body = c + body if at == "first" else body + c
                if kind == "glpat" and not any(
                        x.isupper() or x.isdigit() for x in body[:20]):
                    body = "Q7" + body[2:]
                j = rng.choice(TOKEN_JOINS)
                out.append((j[0] + prefix + body + suffix + j[1],
                            body[1:13] if at == "first" else body[-13:-1]))
        for j in TOKEN_JOINS:
            body = rand("tok-%s-join" % kind, n, alpha)
            out.append((j[0] + prefix + body + suffix + j[1], body[2:14]))
    return out


class TokenGrammar(unittest.TestCase):
    """Provider keys: every character of the key's alphabet in its first
    and last place, joined to words by every joiner (rotate_AKIA...,
    ghp_..._old). Both maskers; ordinary text next to a prefix is kept."""

    def test_keys_masked(self):
        cases = token_cases()
        self.assertGreater(len(cases), 1500)
        bad = []
        for text, probe in cases:
            for label, fn in (("task text", text_mask.mask_text),
                              ("transcript", lambda x: str(tm.mask(x)))):
                got = fn(text)
                if probe in got:
                    bad.append("%s: %r" % (label, got))
        self.assertEqual(bad[:10], [], "%d of %d" % (len(bad), len(cases)))

    def test_kept(self):
        for text in TOKEN_KEEP:
            self.assertEqual(text_mask.mask_text(text), text)

    def test_sk_slugs_kept(self):
        cases = slug_keeps()
        self.assertGreater(len(cases), 150)
        bad = [t for t in cases if text_mask.mask_text(t) != t
               or str(tm.mask(t)) != t]
        self.assertEqual(bad[:10], [], "%d of %d" % (len(bad), len(cases)))

    def test_sk_not_slugs_masked(self):
        bad = []
        for text, probe in slug_masks():
            for fn in (text_mask.mask_text, lambda x: str(tm.mask(x))):
                if probe in fn(text):
                    bad.append(fn(text))
        self.assertEqual(bad, [])


# ------------------------------------------------------------ usage errors

# a value split into short pieces by each character, starting with '-',
# long, quoted by argparse with both quotes
USAGE_SEPS = ", ( ) ' \" ; | & [ ] { } < > = : @ / \\".split(" ") + [" "]


def usage_values():
    """(tag, value, pieces that must not be printed)."""
    out = []
    for i, sep in enumerate(USAGE_SEPS):
        pieces = [rand("usage-%d-%d" % (i, k), 8) for k in range(3)]
        out.append(("split %r" % sep, sep.join(pieces), pieces))
    v = "-" + rand("usage-dash", 23)
    out.append(("dash first", v, [v[1:]]))
    v = rand("usage-long", 400, B64)
    out.append(("long", v, [v[:12], v[-12:]]))
    a, b = rand("usage-q1", 8), rand("usage-q2", 8)
    out.append(("both quotes", a + "'\"" + b, [a, b]))
    return out


# (where, argv with V for the value)
USAGE_POSITIONS = (
    ("unknown --flag v", ["squad", "add", "s", "--scope", "x/**",
                          "--lead-sesion", "V"]),
    ("unknown --flag=v", ["task", "list", "--lead-sesion=V"]),
    ("secret flag", ["task", "add", "a", "b", "--db-pasword", "V"]),
    ("extra positional", ["task", "add", "a", "b", "x", "x", "x", "x", "V"]),
    ("bad choice", ["task", "list", "--status", "V"]),
    ("bad choice=", ["task", "add", "a", "b", "--priority=V"]),
    ("bad int", ["project", "set", "--max-workers", "V"]),
    ("unknown command", ["V"]),
    ("unknown subcommand", ["task", "V"]),
    ("bad positional choice", ["task", "move", "x", "V"]),
)


class UsageGrammar(unittest.TestCase):
    """Usage errors: every value shape in every position argparse echoes
    (stderr and the --json error); the flag names and ordinary words that
    say what went wrong stay."""

    @classmethod
    def setUpClass(cls):
        from pmtool import cli
        cls.cli = cli

    def error(self, argv):
        import contextlib
        import io
        cli = self.cli
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                cli.build_parser(list(argv)).parse_args(list(argv))
                return None
            except cli._UsageError as e:
                cli._fail(e.args[0], True, usage=e.args[1])
        return out.getvalue() + err.getvalue()

    def test_values_masked(self):
        bad, n = [], 0
        for tag, v, pieces in usage_values():
            for where, argv in USAGE_POSITIONS:
                text = self.error([a.replace("V", v) for a in argv])
                if text is None:
                    continue
                n += 1
                left = [p for p in pieces if p in text or
                        json_escaped(p) in text]
                if left:
                    bad.append("%s, %s: %r" % (tag, where, text[:200]))
        self.assertGreater(n, 150)
        self.assertEqual(bad[:10], [], "%d of %d" % (len(bad), n))

    def test_what_went_wrong_stays(self):
        text = self.error(["task", "list", "--stauts", "open"])
        self.assertIn("--stauts", text)
        text = self.error(["task", "list", "--status", "opne"])
        self.assertIn("opne", text)
        self.assertIn("backlog", text)
        text = self.error(["task", "add", "a", "b", "--priority", "P9"])
        self.assertIn("P9", text)
        text = self.error(["task", "add", "a", "b", "extra", "words",
                           "here", "now"])
        self.assertIn("unrecognized arguments", text)
        # an ordinary value under an unknown flag stays (Sprint 15)
        for v in ("Sprint 15", "worker", "qa-s15-cli-security",
                  "Fix the login page", "2026-11-28", "pm/x-y"):
            text = self.error(["task", "list", "--sprint", v])
            self.assertIn("--sprint " + v, text)


def json_escaped(s):
    import json
    return json.dumps(s)[1:-1]


if __name__ == "__main__":
    unittest.main()
