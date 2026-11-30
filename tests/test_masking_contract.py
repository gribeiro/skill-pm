"""The masking contract, executable (docs/masking-contract.md).

One class per promise, per documented limit and for the keep contract,
each named as the document names it. Every case is generated from a seed
chosen fresh on each run; a failure prints the seed, and
``PM_MASK_CONTRACT_SEED=N python3 scripts/run_tests.py
test_masking_contract`` replays it (each class derives its own stream from
the seed and its name, so a class replays alone too).

* A promise: 0 kept. "Kept" is QA's measure (``scripts/qa``'s ``kept15``):
  8 characters of the secret in a row still in the output (all of it when
  it is shorter).
* A limit: the kept rate must stay inside the band the document states
  around its measured rate, so a limit that silently gets much worse and
  one that is silently closed both fail: closing a limit is an edit of the
  contract (move it to the promises, change the band here).
* The keep contract: byte for byte.

``python3 -m tests.test_masking_contract`` prints every rate for one seed
(the numbers the document's tables come from).

No masker internals beyond the public functions (``text_mask.mask_text``,
``transcript_mask.mask``, ``mask_rules.generated``, the judge itself) and
the provider prefixes as data, so a change to how the rules are built
(lazy compiling) does not touch this file. Every fake secret is generated
at run time.
"""

import base64
import os
import random
import string
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from pmtool import mask_rules, text_mask, transcript_mask  # noqa: E402

SEED_ENV = "PM_MASK_CONTRACT_SEED"


def _seed():
    v = os.environ.get(SEED_ENV, "").strip()
    if v:
        return int(v)
    return random.SystemRandom().randrange(1, 2 ** 31)


SEED = _seed()

UPPER = string.ascii_uppercase
LOWER = string.ascii_lowercase
DIGITS = string.digits
ALNUM = UPPER + LOWER + DIGITS
URLSAFE = ALNUM + "-_"
B64 = ALNUM + "+/"
HEX = "0123456789abcdef"
SYMBOLS = ALNUM + "!@#$%^&*"
FULL_ASCII = ALNUM + "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"
INVISIBLE = ("\u200b", "\u200c", "\u200d", "\u2060", "\ufeff", "\u00ad")

PW, TOK, SEC = "pass" + "word", "tok" + "en", "sec" + "ret"


def text(t):
    """What is stored (task text)."""
    return text_mask.mask_text(t)


def transcript(t):
    """What a transcript read, the archive or a log shows."""
    return str(transcript_mask.mask(t))


MASKERS = (("text", text), ("transcript", transcript))


def kept(secret, out, floor=8):
    """QA's measure: ``floor`` characters of ``secret`` in a row in
    ``out`` (all of it when it is shorter)."""
    n = min(floor, len(secret))
    return any(secret[i:i + n] in out for i in range(len(secret) - n + 1))


class Contract(unittest.TestCase):
    """Seeded cases and the seed in every failure message."""

    maxDiff = None      # every kept case printed whole, not "Diff is..."

    def rng(self, tag=""):
        return random.Random("%d/%s/%s" % (SEED, type(self).__name__, tag))

    def where(self):
        return ("seed %d (replay: %s=%d python3 scripts/run_tests.py "
                "test_masking_contract.%s)"
                % (SEED, SEED_ENV, SEED, type(self).__name__))

    def none_kept(self, cases, maskers=MASKERS):
        """``cases``: ``(label, text, probes)``. Fails with the first few
        kept, the seed and the count."""
        bad = []
        n = 0
        for label, t, probes in cases:
            n += 1
            for name, mask in maskers:
                out = mask(t)
                left = [p for p in probes if kept(p, out)]
                if left:
                    bad.append((name, label, t[:160], out[:160]))
        self.assertGreater(n, 0)
        self.assertEqual(bad[:5], [], "%d of %d kept; %s" % (
            len(bad), n * len(maskers), self.where()))
        return n

    def rate_in(self, rate, low, high, n, what):
        self.assertTrue(low <= rate <= high,
                        "%s: kept %.4f of %d, the contract's band is "
                        "%.4f-%.4f; %s" % (what, rate, n, low, high,
                                           self.where()))


def gen(rng, n, alpha=ALNUM, lead=True):
    """``n`` characters of ``alpha``; ``lead``: a letter and a digit first
    and last (as QA's generator does: a generated key mixes classes)."""
    s = "".join(rng.choice(alpha) for _ in range(n))
    if lead and n >= 8:
        cls = [c for c in (UPPER, LOWER, DIGITS) if set(c) & set(alpha)]
        a, b = (cls[0], cls[-1]) if len(cls) > 1 else (cls[0], cls[0])
        s = (rng.choice(a) + rng.choice(b) + s[2:-2] +
             rng.choice(cls[min(1, len(cls) - 1)]) + rng.choice(b))
    return s


def name_of_secret(rng):
    """A name the name rule reads as holding a secret (the rule, not a
    list: a secret word, words before it, a number or words after it that
    don't describe it), written in one of the ways code writes names."""
    word = rng.choice((PW, "passwd", "pwd", "passphrase", SEC, TOK,
                       "credential", "credentials", "api_key", "apikey",
                       "access_key", "private_key", "client_" + SEC,
                       "signing_key", "encryption_key", "master_key",
                       "app_key", "license_key", "deploy_key", "auth_key",
                       "hmac_key", "pass"))
    before = rng.sample(("db", "smtp", "prod", "github", "service", "app",
                         "redis", "my", "spring", "datasource"),
                        rng.randint(0, 2))
    after = rng.choice(("", "", "2", "_value", "_prod", "1"))
    words = before + word.split("_")
    style = rng.choice(("snake", "upper", "kebab", "dotted", "camel"))
    if style == "camel" and word == "pass":
        style = "snake"     # ('pass' is a word of its own: DB_PASS, not
        #                     myPass)
    if style == "upper":
        n = "_".join(words).upper()
    elif style == "kebab":
        n = "-".join(words)
    elif style == "dotted":
        n = ".".join(words)
    elif style == "camel":
        n = words[0] + "".join(w.capitalize() for w in words[1:])
    else:
        n = "_".join(words)
    if after == "_value" and style == "camel":
        after = "Value"
    if after == "_prod" and style in ("upper",):
        after = "_PROD"
    return n + after


# The forms a value follows its name in (the separators, quoting and
# shapes docs/masking-contract.md lists under "By position").
NAME_FORMS = (
    ("env", "{n}={v}"),
    ("env-dq", "{n}=\"{v}\""),
    ("env-sq", "{n}='{v}'"),
    ("yaml", "  {n}: {v}"),
    ("yaml-dq", "  {n}: \"{v}\""),
    ("json", "{{\"{n}\": \"{v}\"}}"),
    ("assign", "{n} = \"{v}\""),
    ("walrus", "{n} := {v}"),
    ("arrow", "'{n}' => '{v}'"),
    ("flag-eq", "mysql --{n}={v} -h db"),
    ("flag-sp", "mysql --{n} {v} -h db"),
    ("xml", "<{n}>{v}</{n}>"),
    ("tab", "{n}\t{v}"),
    ("prose", "the {n} is {v}"),
    ("escaped-json", "{{\\\"{n}\\\":\\\"{v}\\\"}}"),
)
QUOTED_FORMS = {"env-dq": "\"", "yaml-dq": "\"", "json": "\"",
                "assign": "\"", "env-sq": "'", "arrow": "'",
                "escaped-json": "\""}


def exempt(v):
    """QA's documented exemptions: a value starting as a path or template
    does, or a dotted name (both read as what they look like)."""
    return not v or v[0] in "/.~$%{<"


def name_cases(rng, alphas, lengths, per=1):
    """``(label, text, value)`` after a secret's name, every form."""
    for aname, alpha in alphas:
        for n in lengths:
            for _ in range(per):
                for fname, tmpl in NAME_FORMS:
                    v = gen(rng, n, alpha)
                    q = QUOTED_FORMS.get(fname)
                    if exempt(v) or (q and (q in v or "\\" in v)):
                        continue
                    if fname in ("flag-sp", "flag-eq") and \
                            v.startswith("-"):
                        continue
                    if fname == "xml" and "<" in v:
                        continue
                    nm = name_of_secret(rng)
                    if fname == "flag-sp" or fname == "flag-eq":
                        nm = nm.replace(".", "-")
                    yield ("%s/%s/%d" % (fname, aname, n),
                           tmpl.format(n=nm, v=v), v)


# ------------------------------------------------------------ promises

class PromiseAfterName(Contract):
    """By position: a value of 12+ characters after a secret's name is
    masked unless it is plainly something else. Generated values of
    letters and digits, URL-safe base64, base64 and letters, digits and
    ``!@#$%^&*``, every listed form."""

    ALPHAS = (("alnum", ALNUM), ("urlsafe", URLSAFE), ("base64", B64),
              ("symbols", SYMBOLS))

    def test_zero_kept(self):
        cases = [(lab, t, [v]) for lab, t, v in name_cases(
            self.rng(), self.ALPHAS, (12, 13, 16, 20, 28, 40), per=2)]
        self.assertGreater(self.none_kept(cases, MASKERS[:1]), 600)

    def test_transcripts_too(self):
        cases = [(lab, t, [v]) for lab, t, v in name_cases(
            self.rng("tx"), self.ALPHAS, (12, 20, 32))]
        self.none_kept(cases, MASKERS[1:])


def provider_keys(rng):
    """``(kind, key, body)``: one fresh key of every listed provider
    shape (``body``: its generated part, the probe)."""
    out = []

    def add(kind, prefix, body, suffix=""):
        out.append((kind, prefix + body + suffix, body))
    add("Anthropic", "sk-" + "ant-api03-", gen(rng, rng.randint(80, 95),
                                               URLSAFE))
    add("OpenAI", "sk-", gen(rng, rng.randint(32, 48)))
    add("OpenAI project", "sk-" + "proj-", gen(rng, rng.randint(48, 120),
                                               URLSAFE))
    for p in "pousr":
        add("GitHub gh%s_" % p, "gh" + p + "_", gen(rng, 36))
    add("GitHub fine-grained", "github" + "_pat_",
        gen(rng, 82, ALNUM + "_"))
    add("AWS key id", rng.choice(("AK" + "IA", "AS" + "IA")),
        gen(rng, 16, UPPER + DIGITS))
    add("Slack", "xo" + "x" + rng.choice("baprs") + "-",
        "%d-%d-%s" % (rng.randint(10 ** 9, 10 ** 12),
                      rng.randint(10 ** 9, 10 ** 12), gen(rng, 24)))
    add("Slack app", "xa" + "pp-1-", gen(rng, 30, UPPER + DIGITS))
    add("Slack webhook", "https://hooks.slack" + ".com/services/T" +
        gen(rng, 8, UPPER + DIGITS, False) + "/B" +
        gen(rng, 8, UPPER + DIGITS, False) + "/", gen(rng, 24))
    add("Google API key", "AI" + "za", gen(rng, 35, URLSAFE))
    add("Google OAuth", "ya" + "29.", gen(rng, rng.randint(40, 150),
                                          URLSAFE))
    add("JWT", "ey" + "J", gen(rng, 30, URLSAFE) + "." +
        gen(rng, 60, URLSAFE) + "." + gen(rng, 43, URLSAFE))
    for p in ("sk" + "_live_", "rk" + "_live_", "sk" + "_test_"):
        add("Stripe " + p, p, gen(rng, rng.randint(24, 99)))
    add("Stripe webhook", "wh" + "sec_", gen(rng, 32))
    for p in ("pat", "dt", "rt", "ptt", "ft", "imt", "agent", "oas",
              "soat", "cbt", "ffct"):
        add("GitLab gl%s-" % p, "gl" + p + "-", gen(rng, 20, URLSAFE))
    add("npm", "np" + "m_", gen(rng, 36))
    add("PyPI", "py" + "pi-AgE", gen(rng, rng.randint(50, 150), URLSAFE))
    add("SendGrid", "S" + "G.", gen(rng, 22, URLSAFE) + "." +
        gen(rng, 43, URLSAFE))
    add("Twilio", "S" + "K", gen(rng, 32, HEX, False))
    add("DigitalOcean", "do" + rng.choice("opr") + "_v1_",
        gen(rng, 64, HEX, False))
    add("Hugging Face", "h" + "f_", gen(rng, rng.randint(34, 40)))
    return out


KEY_CONTEXTS = (
    "Found in the logs: {k} (rotate it)",
    "export SOME_VAR={k}",
    "{{\"value\": \"{k}\"}}",
    "OLD_{k}",
    "{k}_old",
    "`{k}`",
    "<{k}>",
    "it was {k}.",
    "(see {k})",
)


class PromiseProviderKeys(Contract):
    """Every listed provider shape, in any of the contexts, both maskers:
    0 kept."""

    def test_listed_shapes(self):
        rng = self.rng()
        cases = []
        for _ in range(6):
            for kind, key, body in provider_keys(rng):
                ctx = rng.choice(KEY_CONTEXTS)
                cases.append((kind, ctx.format(k=key), [body]))
        self.assertGreater(self.none_kept(cases), 200)

    def test_aws_secret_access_key(self):
        rng = self.rng("aws")
        cases = []
        for i in range(40):
            s = rng.choice(UPPER) + rng.choice(LOWER) + "/" + \
                rng.choice(DIGITS) + gen(rng, 36, B64, False)
            kid = "AK" + "IA" + gen(rng, 16, UPPER + DIGITS)
            cases.append(("named", "aws_secret_access_key = " + s, [s]))
            cases.append(("near an id", "id " + kid + " and then, a few "
                          "words on, " + s, [s]))
        self.none_kept(cases)

    def test_headers_and_bearer(self):
        rng = self.rng("hdr")
        cases = []
        for i in range(40):
            v = gen(rng, rng.randint(16, 64), URLSAFE + ".~+/")
            h = rng.choice(("Authorization: Bearer ", "authorization: "
                            "Basic ", "x-api-key: ", "X-Auth-Token: ",
                            "curl -H 'Bearer "))
            cases.append((h, h + v, [v]))
        self.none_kept(cases)


# A run of key characters, as the standing judge reads text (the
# contract's definition: letters, digits and - _ + / . ~, '=' padding).
RUN = __import__("re").compile(r"[A-Za-z0-9_\-+/.~]{16,}={0,2}")


def run_around(t, s):
    """The run of key characters in ``t`` that holds ``s``, as written."""
    for m in RUN.finditer(t):
        if s in m.group(0):
            return m.group(0)
    return ""


def unlisted_prefix_cases(rng, n):
    """``(text, run, body)``: a generated key behind a prefix no rule
    lists, in one of the contexts."""
    out = []
    while len(out) < n:
        pre = "".join(rng.choice(LOWER) for _ in range(rng.randint(
            2, 6))) + rng.choice(("_", "-", "_pat_", "-key-"))
        body = gen(rng, rng.randint(20, 64), rng.choice((ALNUM, URLSAFE)))
        t = rng.choice(KEY_CONTEXTS).format(k=pre + body)
        out.append((t, run_around(t, body), body))
    return out


class PromiseUnlistedPrefix(Contract):
    """A key whose prefix is on no list is masked when its run, as written
    (the prefix and any word joined to it included), meets the standing
    judge (``mask_rules.generated``): no prefix is added for a new
    provider. (How often a prefix of words drags a run under the judge:
    LimitUnlistedPrefixReadAsWords.)"""

    def test_new_prefixes(self):
        cases = [("unlisted", t, [body]) for t, run, body in
                 unlisted_prefix_cases(self.rng(), 400)
                 if mask_rules.generated(run)]
        self.assertGreater(self.none_kept(cases), 300)


class PromiseStanding(Contract):
    """A run of 16+ key characters (letters, digits, ``- _ . ~ + /``)
    that the judge (``mask_rules.generated``: 16+ characters once its end
    marks are off, 8+ letters, two of lower, upper, digits, 8+ different
    characters, ``STANDING_NOISE`` letters outside words and
    ``STANDING_SHARE`` of its letters, not hex, base64 with ``+``/``/``,
    base64 of text, a path, a name or a date) reads as generated is masked
    wherever it stands: after a header, a separator or a name on no list,
    in brackets or quotes, in a URL's path, on a line of its own. A run
    holding ``/`` is judged by its pieces between ``/`` and ``.``, so in a
    URL a piece is the run (LimitDottedRunInUrl)."""

    CONTEXTS = (
        "see {r} here", "X-Some-Unlisted-Header: {r}", "value ~> {r}",
        "[{r}]", "'{r}'", "notes:\n{r}\nend", "subscription_code={r}",
        "{r}", "rotated {r}, today",
    )
    URL = "https://api.example.com/v1/hooks/{r}/send"

    def test_zero_kept(self):
        rng = self.rng()
        cases = []
        alphas = (ALNUM, URLSAFE, UPPER + DIGITS, LOWER + DIGITS,
                  ALNUM + "~.")
        while len(cases) < 800:
            r = gen(rng, rng.randint(16, 64), rng.choice(alphas),
                    lead=False)
            if not mask_rules.generated(r):
                continue
            ctx = rng.choice(self.CONTEXTS + (self.URL,))
            if ctx == self.URL and "." in r:
                continue
            cases.append((ctx, ctx.format(r=r), [r]))
        self.none_kept(cases)


def pem_lines(rng, n, width=64):
    out = []
    while len(out) < n:
        s = gen(rng, width, B64, False)
        if any(c in s for c in "+/") and any(c.isupper() for c in s) and \
                any(c.islower() for c in s) and any(c.isdigit() for c in s):
            out.append(s)
    return out


class PromisePrivateKeys(Contract):
    """Private key blocks: from a BEGIN line to its END line (or the end
    of the text), key material ending at an END line, 3+ body lines
    without a BEGIN line, two body lines alone, body lines with a prefix
    (``cat -n``, ``# ``, ``> ``)."""

    TYPES = ("RSA ", "EC ", "OPENSSH ", "ENCRYPTED ", "", "DSA ")

    def test_blocks(self):
        rng = self.rng()
        cases = []
        for i in range(30):
            body = pem_lines(rng, rng.randint(3, 25))
            kind = rng.choice(self.TYPES)
            begin = "-----BEGIN %sPRIVATE KEY-----" % kind
            end = "-----END %sPRIVATE KEY-----" % kind
            probes = [b[6:30] for b in body]
            shape = i % 5
            if shape == 0:
                t = "\n".join([begin] + body + [end])
            elif shape == 1:
                t = "key:\n" + "\n".join([begin] + body)    # cut, no END
            elif shape == 2:
                t = "tail:\n" + "\n".join(body + [end])     # no BEGIN
            elif shape == 3:
                t = "lines:\n" + "\n".join(body[:max(3, len(body))])
            else:
                t = "two lines:\n" + "\n".join(body[:2]) + "\nend"
                probes = probes[:2]
            cases.append(("shape %d" % shape, t, probes))
        self.none_kept(cases)

    def test_prefixed_lines(self):
        rng = self.rng("prefix")
        cases = []
        for fmt in ("%6d\t%s", "# %s", "> %s", "+%s", "    \"%s\","):
            for _ in range(6):
                body = pem_lines(rng, rng.randint(3, 12))
                lines = [fmt % ((i + 2, x) if "%6d" in fmt else (x,))
                         for i, x in enumerate(body)]
                cases.append((fmt, "\n".join(lines),
                              [b[6:30] for b in body]))
        self.none_kept(cases)


URL_SCHEMES = ("postgres", "mysql", "redis", "mongodb", "amqp", "https",
               "smtp", "ftp")
URL_USERS = ("app", "", "me@example.com", "svc_user")
URL_HOSTS = ("db.internal", "db.example.com:5432", "[::1]:6379",
             "localhost", "db_primary")
# What ends the authority after the host (the URL rule's list): a path,
# a query, a fragment, a blank, a quote or bracket, '|', the end, prose
# punctuation before a blank or the end
URL_ENDS = ("/app", "", "?sslmode=require", " and more", "\" }", "#frag",
            "|", ", then", ")")
URL_ALPHA = ALNUM + "!$%^&*()-_=+[]{};,.~|/#?"


def url_cases(rng, n, alpha_with_at=False, hosts=URL_HOSTS, ends=URL_ENDS):
    out = []
    while len(out) < n:
        alpha = rng.choice((ALNUM, URLSAFE, URL_ALPHA))
        if alpha_with_at:
            alpha = URL_ALPHA + "@@"
        v = gen(rng, rng.randint(8, 40), alpha)
        if mask_rules.placeholder(v) or (alpha_with_at and "@" not in v):
            continue
        t = "%s://%s:%s@%s%s" % (rng.choice(URL_SCHEMES),
                                 rng.choice(URL_USERS), v,
                                 rng.choice(hosts), rng.choice(ends))
        out.append((t, v))
    return out


class PromiseUrlPasswords(Contract):
    """The password of ``scheme://user:password@host``: masked whatever
    it holds but a blank, a quote, ``<``, ``>`` or a backquote (it may
    hold ``/ # ? ] ( ) | & ; , =``), 3+ characters, not a placeholder or a
    number; an empty user, an e-mail user, a port, a bracketed IPv6 host;
    the host followed by what ends the authority (a path, query,
    fragment, blank, quote, bracket, ``|``, the end, prose punctuation
    or Markdown emphasis before a blank or the end).
    A password holding ``@`` is read to the last ``@`` before a dotted
    host with a port. Only the password goes."""

    def test_zero_kept(self):
        cases = [("url", t, [v]) for t, v in url_cases(self.rng(), 300)]
        self.none_kept(cases)

    def test_at_inside_before_a_dotted_host_and_port(self):
        cases = [("url@", t, [v]) for t, v in url_cases(
            self.rng("at"), 150, True, ("db.example.com:5432",))]
        self.none_kept(cases)

    def test_markdown_after_the_host(self):
        """Markdown emphasis closing right after the host (``**``,
        ``~~``, ``*``) ends the authority as prose punctuation does."""
        cases = [("markdown", t, [v]) for t, v in
                 markdown_url_cases(self.rng("markdown"), 300)]
        for t in MD_SAMPLES:
            v = t.split("://", 1)[1].split("@")[-2].split(":", 1)[1]
            cases.append(("markdown-sample", t, [v]))
        self.none_kept(cases)

    def test_only_the_password(self):
        rng = self.rng("only")
        for _ in range(20):
            v = gen(rng, 20)
            got = text("postgres://app:%s@db.example.com:5432/app" % v)
            self.assertEqual(got, "postgres://app:[masked]@db.example.com"
                                  ":5432/app", self.where())


# Markdown emphasis right after the host (``**url**``, ``~~url~~``),
# then what ends the authority anyway (the end, a blank, prose punctuation)
MD_MARKS = ("**", "~~", "*", "***", "~")
MD_AFTER = ("", " and more", ".", ", then", ")", "!", ".\n")
# The first samples, kept before the closers ended an authority
# (docs/masking-contract.md's former Gaps row): under 16, symbols, a user
# named like an id
MD_SAMPLES = (
    "**postgres://app:D5YwMo7dHcjn3@localhost**",
    "**redis://svc_user:M8kMnJyimn9Poyp0@localhost**",
    "**mongodb://app:G3pYDWDW(FYN!d=s2@localhost**",
    "~~mysql://:J9r#zocXa4@db.example.com:5432~~",
)


def markdown_url_cases(rng, n):
    """``(text, password)``: a URL in Markdown emphasis, the closing marks
    right after its host (and port)."""
    out = []
    while len(out) < n:
        v = gen(rng, rng.randint(8, 40),
                rng.choice((ALNUM, URLSAFE, URL_ALPHA)))
        if mask_rules.placeholder(v):
            continue
        mark = rng.choice(MD_MARKS)
        t = "%s%s%s://%s:%s@%s%s%s" % (
            rng.choice(("", "see ", "(")), mark, rng.choice(URL_SCHEMES),
            rng.choice(URL_USERS), v, rng.choice(URL_HOSTS), mark,
            rng.choice(MD_AFTER))
        out.append((t, v))
    return out


def markdown_keep_cases(rng, n):
    """``(label, text)``: Markdown emphasis right after an ``@`` and a
    host or name, with no password in it: e-mail addresses, mentions,
    packages, digests, a port and a path, a user with no password, a
    placeholder or a port where a password would be. Stored as written."""
    out = []
    for i in range(n):
        m = MD_MARKS[i % len(MD_MARKS)]
        who = gen(rng, rng.randint(3, 10), LOWER, False)
        host = rng.choice(("example.com", "db.internal", "github.com",
                           "localhost", "db_primary", "cache.example.com"))
        port = str(rng.randint(1000, 65535))
        ver = "%d.%d.%d" % (rng.randint(0, 9), rng.randint(0, 30),
                            rng.randint(0, 99))
        scheme = rng.choice(URL_SCHEMES)
        out += [
            ("email", "%s%s@%s%s can review" % (m, who, host, m)),
            ("mention", "ask %s@%s%s first." % (m, who, m)),
            ("port-path", "%shttp://%s:%s/@%s%s" % (m, host, port, who, m)),
            ("ssh-port", "%sssh://git@%s:%s%s" % (m, host, port, m)),
            ("user-only", "%sgit clone https://%s@%s/%s/app.git%s" % (
                m, who, host, who, m)),
            ("package", "%snpm i %s@%s%s, then %s%s@latest%s" % (
                m, who, ver, m, m, who, m)),
            ("digest", "%sghcr.io/%s/app@sha256:%s%s" % (
                m, who, gen(rng, 64, HEX, False), m)),
            ("placeholder", "%s%s://app:${DB_PASSWORD}@%s%s" % (
                m, scheme, host, m)),
            ("port-not-password", "%s%s://%s:%s@%s%s" % (
                m, scheme, who, port, host, m)),
        ]
    return out


def uuid4(rng, first=None):
    """A version 4 UUID; ``first``: its first group."""
    return "%s-%s-4%s-%s-%s" % (first or gen(rng, 8, HEX, False),
                                gen(rng, 4, HEX, False),
                                gen(rng, 3, HEX, False),
                                rng.choice("89ab") + gen(rng, 3, HEX, False),
                                gen(rng, 12, HEX, False))


class PromiseHexUuidByContext(Contract):
    """Hex strings and UUIDs are masked by their context: after a name
    ending in a secret word (``token: <hex>``, 16+ hex; ``api_key:
    <uuid>``), after a header or name whose last word holds a key
    (``Ocp-Apim-Subscription-Key: <32+ hex>``), joined to a word that
    names no hash (``shpat_<32+ hex>``), a URL path segment of 32+ hex on
    a host that is no code host and after no commit or object segment."""

    def test_zero_kept(self):
        rng = self.rng()
        cases = []
        for _ in range(40):
            hx = gen(rng, rng.choice((16, 24, 32, 40, 64)), HEX, False)
            if not any(c.isdigit() for c in hx) or \
                    not any(c.isalpha() for c in hx):
                continue
            nm = rng.choice((TOK, "api_" + TOK, PW, "client_" + SEC,
                             "DEPLOY_KEY", "x_api_key"))
            cases.append(("name", "%s: %s" % (nm, hx), [hx]))
            u = uuid4(rng)
            cases.append(("uuid", "api_key: " + u, [u]))
            h32 = gen(rng, rng.choice((32, 40, 64)), HEX, False)
            cases.append(("header", rng.choice(
                ("Ocp-Apim-Subscription-Key: ", "x-functions-key: ",
                 "X-Shopify-Access-Token: ")) + h32, [h32]))
            cases.append(("joined", rng.choice(
                ("shpat_", "key-", "dapi", "sbp_", "pul-")) + h32 +
                " was leaked", [h32]))
            cases.append(("url", "https://hooks.example.net/services/" +
                          h32 + "/run", [h32]))
        self.none_kept(cases)

    def test_uuid_whose_groups_read_as_words(self):
        """A UUID is one whatever its groups hold: one whose first group
        is hex letters only (``ebfabdeb-7e55-...``, about 1 in 2,500)
        reads as a lower-case slug, and the slug excuse kept it after
        ``api_key:`` (test_zero_kept kept one
        in 40 of 2,000 seeds).
        Here every case has such a group, so no seed misses it."""
        rng = self.rng("words")
        cases = []
        for _ in range(60):
            first = gen(rng, 8, "abcdef", False)
            u = uuid4(rng, first)
            nm = rng.choice(("api_key", TOK, "client_" + SEC, PW,
                             "DEPLOY_KEY", "x-api-key"))
            cases.append(("uuid-words", "%s: %s" % (nm, u), [u]))
        self.none_kept(cases)


class PromiseMultiLine(Contract):
    """Multi-line and wrapped: a masked secret that reaches the end of a
    line 40 or more wide goes on masking the lines after it that are one
    run of key characters (4+), no wider, not plainly something else; a
    run alone on its line continued by one more run is judged joined; a
    YAML block scalar's first line (a line after it only by the standing
    judge); a double-quoted value across a line break."""

    def test_wrapped_keys(self):
        rng = self.rng()
        cases = []
        for _ in range(40):
            kind, key, body = rng.choice([k for k in provider_keys(rng)
                                          if len(k[1]) >= 80])
            w = rng.randint(40, 76)
            lines = [key[i:i + w] for i in range(0, len(key), w)]
            if len(lines[-1]) < 4:
                lines[-2] += lines.pop()
            t = "key:\n" + "\n".join(lines) + "\nend"
            # a line that is plainly something else (a lower-case slug,
            # a word) ends the continuation
            cont = []
            for x in lines[1:]:
                if mask_rules.plain(x):
                    break
                cont.append(x)
            cases.append((kind, t, cont))
        self.none_kept(cases)

    def test_standing_run_wrapped(self):
        rng = self.rng("run")
        cases = []
        while len(cases) < 40:
            r = gen(rng, rng.randint(40, 90), ALNUM, False)
            if not mask_rules.generated(r):
                continue
            k = rng.randint(16, len(r) - 16)
            cases.append(("run", "dump:\n" + r[:k] + "\n" + r[k:] + "\n",
                          [r[:k], r[k:]]))
        self.none_kept(cases)

    def test_yaml_block_and_quoted_across_lines(self):
        rng = self.rng("yaml")
        cases = []
        for _ in range(30):
            v1, v2 = gen(rng, 16), gen(rng, 16)
            # the block's first line is the value; a line after it only
            # when the standing judge reads it as generated
            cases.append(("block", "  %s: |\n    %s\n    %s\n" % (PW, v1, v2),
                          [v1] + ([v2] if mask_rules.generated(v2) else [])))
            v = gen(rng, 24)
            cases.append(("quoted", "DB_%s=\"%s\n%s\"" % (PW.upper(), v[:12],
                                                         v[12:]),
                          [v[:12], v[12:]]))
        self.none_kept(cases)


class PromiseInvisible(Contract):
    """Seen through invisible characters (zero-width spaces and joiners,
    word joiner, BOM, soft hyphen) and full-width forms: the span is
    masked whole, the invisible characters with it."""

    def test_zero_kept(self):
        rng = self.rng()
        cases = []
        for _ in range(60):
            kind, key, body = rng.choice(provider_keys(rng))
            i = rng.randint(1, len(key) - 1)
            t = "Found: " + key[:i] + rng.choice(INVISIBLE) + key[i:]
            cases.append((kind, t, [body]))
            v = gen(rng, 20)
            j = rng.randint(1, 19)
            cases.append(("after name", "DB_%s=%s%s%s" % (
                PW.upper(), v[:j], rng.choice(INVISIBLE), v[j:]), [v]))
            fw = "".join(chr(ord(c) + 0xFEE0) for c in key)
            cases.append((kind + " full-width", "Found: " + fw,
                          [body]))
        stripped = [(lab, t, p) for lab, t, p in cases]
        bad = []
        for lab, t, probes in stripped:
            out = text(t)
            visible = "".join(c for c in out if c not in INVISIBLE)
            folded = "".join(chr(ord(c) - 0xFEE0) if 0xFF01 <= ord(c) <=
                             0xFF5E else c for c in visible)
            if any(kept(p, folded) for p in probes):
                bad.append((lab, t[:100], out[:100]))
        self.assertEqual(bad[:5], [], "%d kept; %s" % (len(bad),
                                                      self.where()))


class PromiseMaskedSpan(Contract):
    """What a masked span looks like: the secret replaced by
    ``[masked]``, once per span; the name, the separator, the quotes, the
    URL's user and host stay; masking masked text changes nothing."""

    SHAPES = (
        ("DB_%s={v}" % PW.upper(), "DB_%s=[masked]" % PW.upper()),
        ("DB_%s=\"{v}\"" % PW.upper(), "DB_%s=\"[masked]\"" % PW.upper()),
        ("{{\"%s\": \"{v}\"}}" % PW, "{\"%s\": \"[masked]\"}" % PW),
        ("mysql --%s {v} -h db" % PW, "mysql --%s [masked] -h db" % PW),
        ("postgres://app:{v}@db/app", "postgres://app:[masked]@db/app"),
        ("see {v} here", "see [masked] here"),
    )

    def test_shapes(self):
        rng = self.rng()
        for _ in range(20):
            v = gen(rng, rng.randint(20, 40))
            if not mask_rules.generated(v):
                continue
            for tmpl, want in self.SHAPES:
                t = tmpl.format(v=v)
                got = text(t)
                self.assertEqual(got, want, self.where())
                self.assertEqual(text(got), got, self.where())

    def test_key_names_in_event_data(self):
        """A dict key holding a secret is masked too (event data); two
        that clash get a number."""
        rng = self.rng("keys")
        a, b = gen(rng, 30), gen(rng, 30)
        got = text_mask.mask_value({"sk-" + a: 1, "sk-" + b: 2})
        self.assertEqual(sorted(got), ["[masked]", "[masked]2"],
                         self.where())


# ------------------------------------------------------------ limits

def rate(values, judge):
    n = len(values)
    return sum(1 for v in values if judge(v)) / n if n else 0.0, n


class Limits(Contract):
    """A limit's kept rate, on the text masker (what is stored)."""

    def kept_rate(self, cases):
        """``cases``: ``(text, secret)``; the share kept (QA's measure)."""
        k = sum(1 for t, s in cases if kept(s, text(t)))
        return k / len(cases), len(cases)


class LimitUnder12AfterName(Limits):
    """A value after a secret's name under 12 characters is kept in
    stored text (``hunter2``, ``required``): about 100%. (Transcripts
    mask most of them: their ``KEY=VALUE``, JSON and YAML rules take any
    value that is not a number, a boolean or ``$VAR``.)"""

    BAND = (0.97, 1.0)

    def test_rate(self):
        rng = self.rng()
        cases = [(t, v) for _, t, v in name_cases(
            rng, (("alnum", ALNUM), ("symbols", SYMBOLS)),
            (8, 9, 10, 11), per=1)]
        r, n = self.kept_rate(cases)
        self.rate_in(r, *self.BAND, n, "under 12 after a name")


def qa_cases(rng, n=200):
    """QA's generator shape (Sprint 15: 5 alphabets x 9 forms x lengths
    12, 16, 20, 28), from this run's seed: ``(form, value, text)``."""
    forms = {
        "env": "DB_" + PW.upper() + "={v}",
        "env-dq": "DB_" + PW.upper() + "=\"{v}\"",
        "env-sq": "DB_" + PW.upper() + "='{v}'",
        "yaml": "  " + PW + ": {v}",
        "yaml-dq": "  " + PW + ": \"{v}\"",
        "json": "{\"" + PW + "\": \"{v}\"}",
        "flag-eq": "mysql --" + PW + "={v} -h db",
        "flag-sp": "mysql --" + PW + " {v} -h db",
        "url": "postgres://app:{v}@db.example.com:5432/app",
    }
    quote_of = {"env-dq": '"', "yaml-dq": '"', "env-sq": "'"}
    import json
    for length in (12, 16, 20, 28):
        for _ in range(n):
            v = gen(rng, length, FULL_ASCII, lead=False)
            for fname, tmpl in forms.items():
                q = quote_of.get(fname)
                if q and (q in v or "\\" in v):
                    continue
                if exempt(v):
                    continue
                w = json.dumps(v)[1:-1] if fname == "json" else v
                yield fname, v, tmpl.replace("{v}", w)


def quoted_under_12(v):
    """The documented limit, exactly as ``tests/test_mask_generated_causes
    .quoted_under_12`` (and QA's ``s18_security_lib``) define it: ``v``
    opens with a quote after up to two of ``r b u f`` and what the quotes
    hold is under 12 characters."""
    i = 0
    while i < 2 and v[i:i + 1].lower() in ("r", "b", "u", "f"):
        i += 1
    if v[i:i + 1] not in ("\"", "'", "`"):
        return False
    k = v.find(v[i], i + 1)
    return k != -1 and k - i - 1 < 12


class LimitQuotedUnder12(Limits):
    """A generated value that opens and closes with a quote is read as the
    shorter value inside its quotes: under 12 characters it is kept. Over
    QA's generator (full ASCII) it is about 1 value in 14,000; among the
    values it describes (12 characters, a quote at both ends, nothing
    else masks them) most are kept."""

    BAND = (0.0, 0.005)

    def test_rate_over_the_generator(self):
        values = {}
        for fname, v, t in qa_cases(self.rng(), n=250):
            hit = kept(v, text(t))
            values.setdefault(v, False)
            if hit and quoted_under_12(v):
                values[v] = True
        r = sum(values.values()) / len(values)
        self.rate_in(r, *self.BAND, len(values), "quoted under 12, of all "
                     "full-ASCII values")

    def test_the_case_itself(self):
        rng = self.rng("own")
        cases = []
        while len(cases) < 60:
            q = rng.choice("\"'`")
            inner = gen(rng, 10, ALNUM + "!#$%&()*+,-./:;<=>?@[]^_{|}~")
            if q in inner:
                continue
            cases.append(("DB_%s=%s%s%s" % (PW.upper(), q, inner, q),
                          q + inner + q))
        r, n = self.kept_rate(cases)
        self.rate_in(r, 0.9, 1.0, n, "12-character quoted value")


class LimitFullAsciiAfterName(Limits):
    """Full-ASCII generated values after a name, beyond the quoted-under-12
    limit: a value that holds by chance what reads as the next setting
    (``ab12;IKM=x``), the next flag (``--name=``), a URL (``cGxQS6://``)
    or words of one case. 6 of 93,590 (0.006%) in the round 8 fix's
    measurement, 0 of 42,349 in QA's follow-up: only an upper bound can be
    checked at this size."""

    BAND = (0.0, 0.005)

    def test_rate(self):
        values = {}
        for fname, v, t in qa_cases(self.rng(), n=250):
            hit = kept(v, text(t)) and not quoted_under_12(v)
            values[v] = values.get(v, False) or hit
        r = sum(values.values()) / len(values)
        self.rate_in(r, *self.BAND, len(values), "full ASCII after a name")


def standing_cases(rng, n, alpha, lengths, lead=False):
    return [("see %s here" % v, v) for v in
            (gen(rng, rng.choice(lengths), alpha, lead) for _ in range(n))]


class LimitRunUnder16(Limits):
    """A random run under 16 characters with no secret's name before it
    is kept: the judge starts at 16."""

    BAND = (0.98, 1.0)

    def test_rate(self):
        r, n = self.kept_rate(standing_cases(self.rng(), 300, ALNUM,
                                             (10, 12, 13, 14, 15), True))
        self.rate_in(r, *self.BAND, n, "runs under 16")


class LimitJudgeMisses(Limits):
    """Random runs of 16+ that the judge reads as words or names (too
    few letters outside words): kept at these measured rates, standing
    alone in prose. Each band is the measured rate +- about 4 standard
    errors at this sample size."""

    # (alphabet name, alphabet, length, low, high)
    CASES = (
        ("alnum", ALNUM, 16, 0.025, 0.125),
        ("alnum", ALNUM, 24, 0.0, 0.045),
        ("urlsafe", URLSAFE, 24, 0.0, 0.045),
        ("lower+digits", LOWER + DIGITS, 16, 0.06, 0.21),
        ("upper+digits", UPPER + DIGITS, 16, 0.07, 0.23),
        ("upper+digits", UPPER + DIGITS, 32, 0.0, 0.02),
    )

    def test_rates(self):
        for aname, alpha, length, low, high in self.CASES:
            with self.subTest(alphabet=aname, length=length):
                r, n = self.kept_rate(standing_cases(
                    self.rng("%s/%d" % (aname, length)), 400, alpha,
                    (length,)))
                self.rate_in(r, low, high, n, "%s %d" % (aname, length))


class LimitUnlistedPrefixReadAsWords(Limits):
    """A key behind a prefix no rule lists is judged as its whole run,
    prefix and joined words included (``egite_pat_I4xLg...``): words in it
    can drag the run under the judge's share. Kept at about 0.5-1% of
    generated keys of 20-64 characters behind 2-6 letters and ``_``,
    ``-``, ``_pat_`` or ``-key-``."""

    BAND = (0.0, 0.03)

    def test_rate(self):
        cases = [(t, body) for t, run, body in
                 unlisted_prefix_cases(self.rng(), 400)]
        r, n = self.kept_rate(cases)
        self.rate_in(r, *self.BAND, n, "unlisted prefix read as words")


class LimitDottedRunInUrl(Limits):
    """In a run holding ``/`` (a URL, a path) the judge reads the pieces
    between ``/`` and ``.`` one by one: a generated key holding dots in a
    URL's path keeps its pieces under 16. About 70% of 24-64 character
    keys with dots keep 8 characters in a row."""

    BAND = (0.55, 0.85)

    def test_rate(self):
        rng = self.rng()
        runs = []
        while len(runs) < 300:
            r = gen(rng, rng.randint(24, 64), ALNUM + "..", False)
            if "." in r.strip(".") and mask_rules.generated(r):
                runs.append(r)
        r, n = self.kept_rate([("https://api.example.com/v1/hooks/%s/send"
                                % x, x) for x in runs])
        self.rate_in(r, *self.BAND, n, "dotted key in a URL path")


class LimitUrlAtInsidePassword(Limits):
    """A URL password holding ``@`` and, after it, what reads as a host
    and an end (``pw@b|c@host``) is cut at that ``@`` unless a later one
    is followed by a dotted host and a port: the rest is kept. About 3-5%
    of generated passwords holding ``@`` before a host with no port."""

    BAND = (0.01, 0.09)

    def test_rate(self):
        cases = url_cases(self.rng(), 400, True, ("db.internal",
                                                  "localhost", "[::1]:6379",
                                                  "db_primary"))
        r, n = self.kept_rate(cases)
        self.rate_in(r, *self.BAND, n, "'@' inside a URL password")


class LimitOneCaseLetters(Limits):
    """Letters of one case only (no digit): never generated by the
    judge's rule (two of lower, upper and digits): kept standing alone."""

    BAND = (0.98, 1.0)

    def test_rate(self):
        rng = self.rng()
        cases = standing_cases(rng, 150, LOWER, (16, 24, 40)) + \
            standing_cases(rng, 150, UPPER, (16, 24, 40))
        r, n = self.kept_rate(cases)
        self.rate_in(r, *self.BAND, n, "one case, letters only")


class LimitBareHex(Limits):
    """Hex with no context (no secret's name, no key word joined to it,
    not a URL segment): kept, whatever its length (it reads as a SHA or a
    hash)."""

    BAND = (0.98, 1.0)

    def test_rate(self):
        r, n = self.kept_rate(standing_cases(self.rng(), 300, HEX,
                                             (32, 40, 64, 128)))
        self.rate_in(r, *self.BAND, n, "bare hex")


class LimitStdBase64(Limits):
    """Standard base64 holding ``+`` or ``/`` is encoded data to the
    judge (a picture, a hash, a certificate): a random base64 run standing
    alone is kept when it holds one, and masked otherwise if it looks
    generated. At 24 characters about 54% hold one; at 40, 72%."""

    CASES = ((24, 0.40, 0.68), (40, 0.60, 0.84))

    def test_rates(self):
        for length, low, high in self.CASES:
            with self.subTest(length=length):
                r, n = self.kept_rate(standing_cases(
                    self.rng(str(length)), 300, B64, (length,)))
                self.rate_in(r, low, high, n, "std base64 %d" % length)


class LimitBase64OfKey(Limits):
    """A key written in base64 (``echo -n KEY | base64``) is base64 of
    text to the judge: kept standing alone."""

    BAND = (0.95, 1.0)

    def test_rate(self):
        rng = self.rng()
        cases = []
        for _ in range(10):
            for kind, key, body in provider_keys(rng):
                enc = base64.b64encode(key.encode()).decode()
                cases.append(("value: " + enc, enc))
        r, n = self.kept_rate(cases)
        self.rate_in(r, *self.BAND, n, "base64 of a key")


class LimitSymbolPasswordNoName(Limits):
    """A generated password holding symbols, standing with no secret's
    name: the symbols cut it into runs under 16 and the judge sees none.
    Kept at about these rates."""

    CASES = ((16, 0.95, 1.0), (24, 0.95, 1.0))

    def test_rates(self):
        for length, low, high in self.CASES:
            with self.subTest(length=length):
                r, n = self.kept_rate(standing_cases(
                    self.rng(str(length)), 300, FULL_ASCII.replace(" ", ""),
                    (length,)))
                self.rate_in(r, low, high, n, "symbols %d" % length)


class LimitWordsAfterDescribingName(Limits):
    """A name that describes a secret (``passwordPolicy``, ``secret_id``,
    ``token_sha``: META words) keeps a hex string, a UUID or letters and
    digits that read as words run together (``MinLength12Chars``). A
    generated value of letters and digits reads so about 1 time in 400 at
    16 characters (``word_value``); the standing judge then masks most of
    those, so stored text keeps fewer still."""

    BAND = (0.0, 0.02)

    def test_rate(self):
        rng = self.rng()
        cases = []
        for _ in range(400):
            v = gen(rng, 16, ALNUM, lead=False)
            if not v[0].isalpha():
                v = rng.choice(UPPER) + v[1:]
            cases.append(("%s: %s" % (rng.choice((PW + "Policy",
                                                  TOK + "Type",
                                                  SEC + "_version")), v), v))
        r, n = self.kept_rate(cases)
        self.rate_in(r, *self.BAND, n, "after a describing name")


class LimitUnlistedIdsMasked(Limits):
    """The keep contract's other side: ids that look generated and that no
    rule lists (nanoids, Stripe object ids, ULIDs) are masked standing
    alone, as a key would be. The rate here is the share KEPT (a low
    number: most are masked)."""

    def ids(self, rng):
        return {
            "nanoid": [gen(rng, 21, URLSAFE, False) for _ in range(150)],
            "stripe-object": [rng.choice(("cus_", "pi_", "ch_", "sub_")) +
                              gen(rng, 24, ALNUM, False)
                              for _ in range(150)],
            "ulid": ["01" + gen(rng, 24, "0123456789ABCDEFGHJKMNPQRSTVWXYZ",
                                False) for _ in range(150)],
        }

    BANDS = {"nanoid": (0.0, 0.12), "stripe-object": (0.0, 0.08),
             "ulid": (0.0, 0.05)}

    def test_rates(self):
        for kind, vals in self.ids(self.rng()).items():
            with self.subTest(kind=kind):
                cases = [("id %s done" % v, v) for v in vals]
                r, n = self.kept_rate(cases)
                self.rate_in(r, *self.BANDS[kind], n, kind)


# ------------------------------------------------------------ keep

def keep_cases(rng):
    """Ordinary text that must be stored byte for byte, generated fresh
    (every id, hash and body random), plus QA's KeepText and the code
    shapes the value rules exist for."""
    sha = gen(rng, 40, HEX, False)
    uuid = "%s-%s-4%s-%s-%s" % (gen(rng, 8, HEX, False),
                                gen(rng, 4, HEX, False),
                                gen(rng, 3, HEX, False),
                                rng.choice("89ab") + gen(rng, 3, HEX, False),
                                gen(rng, 12, HEX, False))
    b64 = gen(rng, 120, B64, False)
    cert = "\n".join(pem_lines(rng, 5))
    out = {
        "commit": "commit %s (HEAD -> main)" % sha,
        "short-sha": "merged into main at %s" % sha[:7],
        "short-sha-after-name": TOK + "_commit: " + sha[:7],
        "commit-url": "https://github.com/org/repo/commit/" + sha,
        "tree-url": "https://gitlab.com/org/repo/-/tree/" + sha,
        "gist": "https://gist.github.com/someone/" + sha[:32],
        "uuid-session": "session %s ended" % uuid,
        "secret-id-uuid": SEC + "_id: " + uuid,
        "request-uuid": "request %s failed" % uuid,
        "session-id": "Claude-Session: https://claude.ai/code/session_" +
                      gen(rng, 24, ALNUM, False),
        "msg-id": "reply msg_01" + gen(rng, 22, ALNUM, False) + " sent",
        "req-id": "request req_" + gen(rng, 24, ALNUM, False),
        "toolu-id": "tool toolu_01" + gen(rng, 22, ALNUM, False),
        "data-uri": "data:image/png;base64," + b64,
        "sri": '"integrity": "sha512-' + gen(rng, 86, B64, False) + '=="',
        "docker-digest": "ghcr.io/qa/app@sha256:" + gen(rng, 64, HEX,
                                                        False),
        "go-sum": "golang.org/x/text v0.14.0 h1:" + gen(rng, 43, B64,
                                                       False) + "=",
        "certificate": "-----BEGIN CERTIFICATE-----\n" + cert +
                       "\n-----END CERTIFICATE-----",
        "public-key": "-----BEGIN PUBLIC KEY-----\n" + cert +
                      "\n-----END PUBLIC KEY-----",
        "temp-path": "/var/folders/%s/%s/T/pmwork.%s" % (
            gen(rng, 2, LOWER + DIGITS, False),
            gen(rng, 28, LOWER + DIGITS + "_", False),
            gen(rng, 6, ALNUM, False)),
        "repo-path": "/Users/qa/projects/.pm-worktrees/servicepm/"
                     "qa-s20/tests/test_masking_contract.py",
        "client-id": "client_id=" + gen(rng, 20, ALNUM, False),
        "user-name": "username: " + gen(rng, 18, ALNUM, False),
        "cache-key": "cache_key: " + gen(rng, 40, HEX, False),
        "env-settings": "PM_DB=/tmp/qa/pm.db CHECK_JOBS=4 PM_SECRETS=file",
        "placeholders": "api_key: ${API_KEY}, " + PW + ": <from vault>",
        "dates": "2026-11-29T03:11:18Z and 2026-11-28 20:43:24 -0300",
        "identifiers": "insertAdjacentHTML, getElementById, "
                       "test_exit_line_kept_when_tail_starts_inside_a_key",
        "camel-words": PW + "Policy: MinLength12Chars",
    }
    from tests.test_mask_generated_causes import KEEP
    for i, t in enumerate(KEEP):
        out["code-%d" % i] = t
    from tests.test_mask_standing import keep_cases as qa_keep
    for k, t in qa_keep().items():
        out["qa-" + k] = t
    return out


class KeepContract(Contract):
    """What the masker promises not to mask: stored byte for byte."""

    def test_byte_for_byte(self):
        bad = []
        cases = keep_cases(self.rng())
        for cid, t in cases.items():
            got = text(t)
            if got != t:
                bad.append((cid, got[:160]))
        self.assertGreater(len(cases), 80)
        self.assertEqual(bad, [], self.where())

    def test_markdown_after_an_at(self):
        """Emphasis marks after an ``@`` and a host with no password
        before it: nothing masked (what ending an authority at ``*`` and
        ``~`` must not cost)."""
        bad = [(label, t, text(t)) for label, t in
               markdown_keep_cases(self.rng("markdown"), 20)
               if text(t) != t]
        self.assertEqual(bad, [], self.where())


# ------------------------------------------------------------ hand-off

class QaBriefCarriesTheRule(unittest.TestCase):
    """Every QA sprint brief tells QA how to judge a kept secret: inside
    the contract's promises a bug, outside it a proposal labelled
    masking-contract, not a P0."""

    def test_brief(self):
        from pmtool import qa
        brief = qa.build_brief({"name": "Sprint 9", "goal": "ship"},
                               [{"slug": "a", "title": "A",
                                 "done_definition": "x", "merge_sha": "1"}],
                               [], "qa", "main")
        self.assertIn("a secret the masker kept that is inside "
                      "docs/masking-contract.md's promises is a bug, at the "
                      "priority its promise states.", brief)
        self.assertIn("Outside them, file a proposal to change the contract "
                      "instead (a supervisor-level task labelled "
                      "masking-contract", brief)
        self.assertIn("not a P0 bug.", brief)
        self.assertTrue(os.path.isfile(os.path.join(ROOT,
                                                    qa.MASKING_CONTRACT)))

    def test_contract_names_this_test_and_the_label(self):
        with open(os.path.join(ROOT, "docs", "masking-contract.md"),
                  encoding="utf-8") as f:
            doc = f.read()
        self.assertIn("tests/test_masking_contract.py", doc)
        self.assertIn("`masking-contract`", doc)
        for cls in (PromiseAfterName, PromiseProviderKeys, PromiseStanding,
                    PromisePrivateKeys, PromiseUrlPasswords,
                    PromiseHexUuidByContext, PromiseMultiLine,
                    PromiseInvisible, PromiseMaskedSpan, KeepContract):
            self.assertIn(cls.__name__, doc)
        for name, obj in globals().items():
            if name.startswith("Limit") and isinstance(obj, type) and \
                    name != "Limits":
                self.assertIn(name, doc)


class MeasurementScriptsRefuse(unittest.TestCase):
    """scripts/mask/ refuses to run without a temp HOME, PM_HOME and
    PM_DB (as scripts/spike/ does)."""

    def test_refused(self):
        import subprocess
        env = {k: v for k, v in os.environ.items()
               if k not in ("PM_DB", "PM_HOME")}
        for script in ("measure_every_token.py", "measure_after_name.py",
                       "tune_standing.py", "measure_candidate.py"):
            with self.subTest(script=script):
                p = subprocess.run(
                    [sys.executable, os.path.join(ROOT, "scripts", "mask",
                                                  script), "fixture"],
                    capture_output=True, text=True, env=env, timeout=120)
                self.assertNotEqual(p.returncode, 0)
                self.assertIn("refusing to run", p.stderr)


def _print_rates():
    """The numbers the document's tables come from, for this seed."""
    print("seed", SEED)
    for cls in (PromiseAfterName, PromiseProviderKeys, PromiseUnlistedPrefix,
                PromiseStanding, PromisePrivateKeys, PromiseUrlPasswords,
                PromiseHexUuidByContext, PromiseMultiLine):
        t = cls()
        counts = [0, 0]

        def none_kept(cases, maskers=MASKERS, counts=counts):
            for _, t_, probes in cases:
                for _, mask in maskers:
                    out = mask(t_)
                    counts[0] += 1
                    counts[1] += any(kept(p, out) for p in probes)
            return counts[0]
        t.none_kept = none_kept
        t.assertGreater = lambda *a, **k: None
        for name in dir(cls):
            if name.startswith("test_") and name != "test_only_the_password":
                getattr(t, name)()
        print("%-28s kept %d of %d (masker runs)" % (cls.__name__,
                                                     counts[1], counts[0]))
    for cls in (LimitUnder12AfterName, LimitQuotedUnder12,
                LimitFullAsciiAfterName, LimitRunUnder16, LimitJudgeMisses,
                LimitUnlistedPrefixReadAsWords, LimitDottedRunInUrl,
                LimitUrlAtInsidePassword, LimitOneCaseLetters, LimitBareHex,
                LimitStdBase64, LimitBase64OfKey, LimitSymbolPasswordNoName,
                LimitWordsAfterDescribingName, LimitUnlistedIdsMasked):
        t = cls()
        seen = []
        t.rate_in = lambda r, lo, hi, n, what, seen=seen: seen.append(
            "  %-40s kept %.4f of %d (band %.4f-%.4f)%s"
            % (what, r, n, lo, hi, "" if lo <= r <= hi else "  OUT"))
        for name in dir(cls):
            if name.startswith("test_"):
                getattr(t, name)()
        print(cls.__name__)
        print("\n".join(seen))


if __name__ == "__main__":
    if sys.argv[1:] == ["--rates"]:
        _print_rates()
    else:
        unittest.main()
