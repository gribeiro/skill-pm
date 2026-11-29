"""Generated passwords after a secret's name: the causes that kept them
(qa-bug-generated-full-ascii-values-kept-round-8).

QA's round 8 (tests/qa/test_security_s18.py GeneratedRound8, on branch
pm/qa-s18-report) kept 12 of 14,103 generated full-ASCII passwords after a
known name by six causes; the fix is per cause, in ``mask_rules``. Three
guards:

* ``GeneratedLeaks``: QA's generator (Sprint 15's forms x alphabets, copied
  here) with QA's round 8 seeds and six fresh ones the fix was never tuned
  on: nothing kept but the documented limit (a quoted value under 12
  characters inside its quotes, docs/storage.md).
* ``CauseCases``: one generated value per cause, as found (masked).
* ``KeepShapes``: ordinary code, settings and prose each cause's rule
  exists for (kept byte for byte), with the shapes the over-masking
  measurement found.

Every value here is generated (no real key); each is built at run time or
is the generated string a cause was found with.
"""

import hashlib
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pmtool import mask_rules, text_mask, transcript_mask  # noqa: E402

UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
ALNUM = UPPER + UPPER.lower() + "0123456789"
B64 = ALNUM + "+/"
URLSAFE = ALNUM + "-_"
ALPHABETS = {
    "alnum": ALNUM,
    "symbols": ALNUM + "!@#$%^&*",
    "full-ascii": ALNUM + "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~",
    "base64": B64 + "=",
    "urlsafe": URLSAFE,
}
PW = "pass" + "word"
FORMS = {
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
QUOTE_OF = {"env-dq": '"', "yaml-dq": '"', "env-sq": "'"}
QA_ROUND8 = ("s18r8/a", "s18r8/b", "s18r8/c", "s18r8/d", "s18r8/e", "s18r8/f")
# never looked at while the fix was made (its measurement's own seeds)
FRESH = ("r9final/a", "r9final/b", "r9final/c", "r9final/d", "r9final/e",
         "r9final/f")


def rand(tag, n, alphabet=ALNUM):
    """QA's generator (scripts/qa/s11_secrets_lib.rand)."""
    out, i = [], 0
    while len(out) < n:
        for b in hashlib.sha256(("%s/%d" % (tag, i)).encode()).digest():
            if len(out) < n:
                out.append(alphabet[b % len(alphabet)])
        i += 1
    s = "".join(out)
    if alphabet in (ALNUM, B64, URLSAFE) and n >= 8:
        s = "Q7" + s[2:-2] + "z9"
    return s


def cases(seed, n=120, lengths=(12, 16, 20, 28)):
    """QA's gen_cases18: ``(form, value, text)``."""
    for length in lengths:
        for aname, alpha in ALPHABETS.items():
            for i in range(n):
                v = rand("%s/%d/%s/%d" % (seed, length, aname, i), length,
                         alpha)
                for fname, tmpl in FORMS.items():
                    q = QUOTE_OF.get(fname)
                    if q and (q in v or "\\" in v):
                        continue
                    w = json.dumps(v)[1:-1] if fname == "json" else v
                    yield fname, v, tmpl.replace("{v}", w)


def exempt(v):
    """QA's documented exemptions (s14_hosts_lib.exempt): a path or
    template start, a dotted name."""
    return not v or v[0] in "/.~$%{<" or \
        mask_rules._DOTTED.fullmatch(v) is not None


def kept(v, got, floor=8):
    """QA's kept15: 8 characters of ``v`` in a row still in ``got``."""
    if v in got or json.dumps(v)[1:-1] in got:
        return True
    return any(v[i:i + floor] in got for i in range(len(v) - floor + 1))


def quoted_under_12(v):
    """The documented limit: ``v`` opens with a quote (after a string
    prefix: r, b, u, f) and what the quotes hold is under 12 characters;
    the masker reads a short quoted value (``"XTv9kCBhGd"`` is the
    10-character password XTv9kCBhGd)."""
    i = 0
    while i < 2 and v[i:i + 1].lower() in ("r", "b", "u", "f"):
        i += 1
    if v[i:i + 1] not in ("\"", "'", "`"):
        return False
    k = v.find(v[i], i + 1)
    return k != -1 and k - i - 1 < 12


def leaks(seeds, mask):
    out = {}
    values = set()
    for seed in seeds:
        for fname, v, text in cases(seed):
            if exempt(v):
                continue
            values.add(v)
            if kept(v, mask(text)):
                out.setdefault(v, fname)
    return values, out


class GeneratedLeaks(unittest.TestCase):

    def check(self, seeds, mask):
        values, left = leaks(seeds, mask)
        self.assertGreater(len(values), 14000)
        bugs = sorted((f, v) for v, f in left.items()
                      if not quoted_under_12(v))
        self.assertEqual(bugs, [])
        return values, left

    def test_qa_round8_seeds_text(self):
        values, left = self.check(QA_ROUND8, text_mask.mask_text)
        # round 8: 12 kept by six causes; one left, the limit
        self.assertLessEqual(len(left), 1)

    def test_fresh_seeds_text(self):
        self.check(FRESH, text_mask.mask_text)

    def test_fresh_seeds_transcript(self):
        self.check(FRESH, lambda t: str(transcript_mask.mask(t)))

    def test_limit_is_what_the_quotes_hold(self):
        self.assertTrue(quoted_under_12('"XTv9kCBhGd"'))
        self.assertTrue(quoted_under_12("Br\"D*fVZ:51\""))
        self.assertFalse(quoted_under_12("'!6l-c%4F*Yv"))
        self.assertFalse(quoted_under_12('"' + rand("q12", 14) + '"'))


def masked(test, text, v):
    for name, got in (("text", text_mask.mask_text(text)),
                      ("transcript", str(transcript_mask.mask(text)))):
        test.assertFalse(kept(v, got), "%s kept %r: %r" % (name, v, got))


# (cause, generated value as found): QA's round 8 values, then those the
# fix's own samples found for the same causes
CAUSE_VALUES = (
    # a ';name=' / '&name=' / ',name=' inside the value read as the next
    # setting: the piece before judged alone
    ("next-setting", "u5ir24;UZ9U="), ("next-setting", "xwa(t[&Sqzd="),
    ("next-setting", "lP8pa(D;Oop="),
    ("next-setting", "8h6v&f#X,,Ij=w[@/Zr@"),
    ("next-setting", "AIvTl~@&Et=8XIr!YEU2"),
    ("next-setting", "-pASByN&ILW=nj#FtFKzI1w?Fv76"),
    # read as code: a call's shape at the start
    ("code", "Ek.qg4Z66(g['%ys3Q~#"), ("code", "Jdx(j)y2VE*#1\\[z"),
    ("code", "cET.V(ZLcR5SHYIr)^]dxV];Mvkf"), ("code", "dc_[C9Uyn0I]"),
    ("code", "Faz(JA2RIL_["), ("code", "wlwu[B[h\\P#E.84P1wnG"),
    # read as a regex
    ("regex", "O(kk$Pi35A5P.\\SB1f1ltj6HH5dX"), ("regex", "[q-bdthH0za]"),
    ("regex", "9c$['?>diU4B>JY3z-x]"),
    # a closing quote, brace or empty "" inside the value
    ("quote", "'!6l-c%4F*Yv"), ("quote", '"bIwmI^b#"!<'),
    ("quote", '"5+L3="]{PsTOR%Wk\\Sw'), ("quote", '"",CF%Wb7kX-QQn`qneC7m'),
    ("quote", "!{8BUCjf}uvGOX2^yJaV.'6Wo;aw"),
    ("quote", ">{kB;%R<Z&N1(PX,}zgxJlCcK[va"),
    ("quote", "r\"/Nf\".P_MWl"), ("quote", '-"S:k=8yhi;"'),
    # shortened or excused once trimmed or decoded: a %XX or \xXX escape,
    # a dotted name, a path, a template, a URL, an example word
    ("trimmed", "eMWbyo.NrUk}"), ("trimmed", "s=dowzQ(P%33"),
    ("trimmed", "e]u)7%2bkC)u"), ("trimmed", "hpn%4Di32dc\\"),
    ("trimmed", "Ma~\\x4b;VAaP"), ("trimmed", "vcgtp/n1iazx"),
    ("trimmed", "D:\\9D\"d_obzx>k$z"), ("trimmed", "[~htf;xovw:k"),
    ("trimmed", "-.VI`O/Q|JMP(VU(<%B#"), ("trimmed", "7v;5ob#QW://"),
    ("trimmed", "P2weq!yoUrA$!X7J"), ("trimmed", "EFADCRM$(ZEW"),
    ("trimmed", ",t:cojq><^[}"), ("trimmed", "\"$7`r&|/r]5cY7(wFg0JUmB-`RA\""),
    # the next flag
    ("flag", "--iepJ=o\"4JC"),
)
URL_VALUES = (
    "ogJ@x?\"-2;EQ", ")@jv#Id@RIz6'SjY8E)w", "RG01{u@s96#&`{E5b_XK",
    "IB3|j@qa21/JG>1a`w7bF}#o|{IJ", "UH@O8Qek|V@s?$;N#HEc+8Rd0Fuj",
    "JQdNFJ45@.r\\lBrc", "(Ezd42a~{d!H@z.0xahl8,FAWmBF",
    "HWn5D44z@dh.8\\EKeaMD", "6<s@G&>#/@_-", "8\"rL@WWtSGmG",
    "X@i#e5yO\\u`+6f`dP3|@1S#w:nDe", "eQCbt@c._?2?ab?KX$YL",
    "su2:U'm@k.hnra/r84>~", "8#jlnl2ph-a1", "y&m;mh@k#!`=",
)


class CauseCases(unittest.TestCase):

    def test_each_cause_masked_in_every_form(self):
        for cause, v in CAUSE_VALUES:
            for fname in ("env", "yaml", "flag-eq", "flag-sp"):
                if fname == "flag-sp" and v.startswith("-") and \
                        cause != "flag":
                    continue
                with self.subTest(cause=cause, value=v, form=fname):
                    masked(self, FORMS[fname].replace("{v}", v), v)

    def test_url_passwords_masked(self):
        for v in URL_VALUES:
            with self.subTest(value=v):
                masked(self, FORMS["url"].replace("{v}", v), v)


# Ordinary text each rule above exists for, and the shapes the over-masking
# measurement found (kept byte for byte in task text)
KEEP = (
    "password = getpass.getpass(\"Password: \")",
    "token = os.environ.pop(TOKEN_ENV, None)",
    "rec = {\"token\": uuid.uuid4().hex, \"t\": time.time()}",
    "self.write_token = secrets.token_urlsafe(32)",
    "TOKEN_RE = re.compile(r\"--([\\w-]+)\\s*:\\s*(?:(%s)|x)\\s*;\"",
    "    \"token-issued-at-json\": json.dumps({TOKEN + \"_issued_at\":",
    "GH_SECRET = re.compile(r\"\\bgh[ \\t]+secret[ \\t]+set[ \\t][^\\n]{0,3}?\"",
    "secret = base64.b64encode(raw).decode()",
    "password = keyring.get_password('svc', user)",
    "api_key = config.get('api', 'key')",
    "password = cfg.dbPassword",
    "token: Optional[str] = None",
    "password = \"{}\".format(user, host)",
    "password=\"x\".encode()",
    "x = \"?token_type=bearer&client_id=\" + rand(\"cid\", 20)",
    "x = \"\\\"?token_type=bearer&client_id=\\\" + rand(cid)\"",
    "x = '\"v1\",\"kind\":\"Secret\",\"stringData\":{\"' + P",
    "  \"--option\", \"token=\" + PLANTED), \"\"),",
    "host=db;password=hunter2;sslmode=require;AccountName=qa",
    "jdbc:sqlserver://db:1433;user=sa;password=$DB_PW;encrypt=true",
    "Driver={ODBC Driver 18};Server=db;PWD={db_pass};",
    "token_pattern: xox[baprs]-[0-9]{10,13}",
    "the webhook secret: whsec_[A-Za-z0-9]{24,}",
    "PASSWORD_RE = /[A-Za-z0-9]{12,}/",
    "password_file: C:\\Users\\me\\.ssh\\id_rsa",
    "token_path: kv/data/prod/api",
    "secret: ~/.config/app/secret",
    "password: .env.local",
    "password: ${{ secrets.DB_PASS }}",
    "password: %(db_pass)s",
    "token: YOUR_TOKEN_HERE",
    "password: ChangeMe123",
    "password: PassWord2024!",
    "password: \"required\"",
    "password: hunter2",
    "postgres://app:${DB_PASSWORD}@db.example.com:5432/app",
    "mongodb://h1:27017,h2:27017/db",
    "\"url\": \"https://example.com/a@b\",\"b\":\"c@d.com\"",
    "--token-file /run/secrets/token",
    "the password is stored in the vault",
    "export GITHUB_TOKEN=$(gh auth token)",
    "token = request.headers.get('X-PM-Token', '')",
)


class KeepShapes(unittest.TestCase):

    def test_kept_in_task_text(self):
        for text in KEEP:
            with self.subTest(text=text):
                self.assertEqual(text_mask.mask_text(text), text)

    def test_code_names(self):
        for p in ("os", "environ", "getSecret", "SECRET_KEY", "dbPassword",
                  "XMLHttpRequest", "b64encode", "uuid4", "pointX"):
            self.assertTrue(mask_rules.code_name(p), p)
        for p in ("qg4Z66", "eMWbyo", "NrUk", "Jdx", "Ek"):
            self.assertFalse(mask_rules.code_name(p), p)


if __name__ == "__main__":
    unittest.main()
