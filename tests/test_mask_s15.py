"""The masking gaps QA found in Sprint 15 (fix-s15-masking), each with
QA's own steps (docs/qa/sprint-15/cli-security.md), in process for both
maskers and through an agent's ``pm``:

* a value after a secret's name is masked unless it is plainly something
  else (mask_rules.secret_value / plain): letters only, one case with
  symbols;
* an unquoted value is judged whole: not cut at an inner ``&x=``, not
  exempted as code unless it reads as code, not judged without its last
  character, a quote inside it doesn't end it;
* URL passwords: ``@word`` then ``/ ? #``, leading digits, an escaped
  quote or ``|`` after the host;
* more secret names (``pw``, ``auth``, ``salt``, SSHPASS, AccountKey,
  HMAC_KEY, wp-config's keys, ``redis-cli -a``) and forms (Dockerfile
  ``ENV NAME v``, YAML block scalars, tags and anchors, ``->``,
  ``IDENTIFIED BY``, ``gh secret set --body``, prose, ODBC braces);
* usage errors keep an ordinary value under an unknown flag.

Each family is also in tests/test_mask_grammar.py's enumeration. Every
fake secret is built from parts at run time, so no file holds one.
"""
import base64
import contextlib
import io
import time
import unittest

from pmtool import cli, mask_rules, text_mask, usage_mask
from tests.test_mask_gaps import ALNUM, B64, MASKERS, rand
from tests.test_mask_gaps_s14 import AgentPm, masked_in_both, usage_error

PW, SEC, TOK = "pass" + "word", "sec" + "ret", "tok" + "en"
LETTERS = ALNUM[:52]
FULL = ALNUM + "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"
UNQUOTED_FORMS = ("DB_" + PW.upper() + "={v}", "  " + PW + ": {v}",
                  "mysql --" + PW + "={v} -h db",
                  "mysql --" + PW + " {v} -h db")
ALL_FORMS = UNQUOTED_FORMS + ('DB_' + PW.upper() + '="{v}"',
                              "DB_" + PW.upper() + "='{v}'",
                              '  ' + PW + ': "{v}"',
                              '{{"' + PW + '": "{v}"}}')


def kept(test, text):
    """Kept byte for byte in task text (the transcript masker masks any
    value after a secret's name but a placeholder: by design)."""
    test.assertEqual(text_mask.mask_text(text), text)


def letters(tag, n):
    """``n`` letters of both cases (no digit): QA's letters-only shape."""
    v = rand(tag, n, LETTERS)
    return v if v.lower() != v and v.upper() != v else "Q" + v[1:-1] + "z"


# ------------------------------------ qa-bug-password-of-letters-only-kept

class LettersOnly(unittest.TestCase):
    """A generated value of letters only, or of one case with symbols,
    after a secret's name: masked in every form."""

    def test_qa_forms(self):
        for n in (12, 16, 24):
            v = letters("s15-letters-%d" % n, n)
            for form in ALL_FORMS:
                with self.subTest(n=n, form=form):
                    masked_in_both(self, form.format(v=v), [v[:8], v[-8:]])

    def test_one_case_with_symbols(self):
        for i, alpha in enumerate(("ABCDEFGHIJKLMNOPQRSTUVWXYZ#+!&*",
                                   "abcdefghijklmnopqrstuvwxyz#+!&*%")):
            v = rand("s15-onecase-%d" % i, 14, alpha)
            for form in UNQUOTED_FORMS:
                with self.subTest(v=v[:3], form=form):
                    masked_in_both(self, form.format(v=v), [v[:8], v[-8:]])

    def test_words_stay(self):
        # ordinary words after a secret's name: kept (the explicit list)
        for v in ("required", "notavailable", "Administrator",
                  "read:org,repo,workflow",
                  "(Home/Docs)", "ops@example.com", "Sprint 15, Sprint 16",
                  "SEE_THE_VAULT"):
            for form in UNQUOTED_FORMS[:2] + ('{{"' + PW + '": "{v}"}}',):
                if " " in v and "{v}" in form and '"' not in form:
                    continue
                with self.subTest(v=v, form=form):
                    kept(self, form.format(v=v))
        # after a name that describes the secret: words run together stay
        # (masked after one holding it, as MinLength12Chars always was)
        kept(self, PW + "Policy: MinLength12Chars")
        kept(self, PW + "Hint: CorrectHorseBattery")
        masked_in_both(self, PW + ": CorrectHorseBattery", ["Horse"])

    def test_judge(self):
        self.assertTrue(mask_rules.secret_value(letters("s15-judge", 12)))
        for v in ("Fix the login page", "Sprint 15, Sprint 16",
                  "qa-s15-cli-security", "pm/qa-s15-cli-security",
                  "2026-11-28", "user@example.com"):
            with self.subTest(v=v):
                self.assertFalse(mask_rules.random_value(v))
                self.assertTrue(mask_rules.plain(v))



# ------------------------------------ qa-bug-unquoted-password-judged-...

def shapes():
    """(tag, value): QA's shapes, built from random parts: a setting name
    inside (``&hkL=``), a word head then ( or [, a regex escape inside, a
    quote or bracket first, trailing punctuation, '=>' read first."""
    a, b = rand("s15-cut-a", 9), rand("s15-cut-b", 10)
    return (("next-assign", a[:5] + "&hk" + b[:1].upper() + "=" + b),
            ("next-assign-comma", "," + a + "==9#o^"),
            ("call-head", "o(" + a + "#L/n[!-" + b),
            ("camel-head", "tDtQ[" + a + b),
            ("regex", a[:5] + ".Z\\w" + b),
            ("quote-first", '"' + a[:6] + '"1]' + b),
            ("backtick-first", "`" + a[:5] + "`]>" + b[:3]),
            ("unclosed-quote", '"' + a + "!z"),
            ("trailing", a + ";|)"),
            ("arrow", ">>!" + a))


class UnquotedJudgedWhole(unittest.TestCase):

    def test_qa_shapes(self):
        for tag, v in shapes():
            probes = [p for p in (v[1:9], v[-8:]) if len(p.strip()) == 8]
            for form in UNQUOTED_FORMS:
                if form.startswith("mysql --" + PW + " ") and tag == "arrow":
                    continue
                with self.subTest(tag=tag, form=form):
                    masked_in_both(self, form.format(v=v), probes)

    def test_code_settings_and_regex_kept(self):
        for text in (PW + " = os.environ.get(\"DB_PASS\", \"\")",
                     SEC + " = getSecret('db', 'prod')",
                     TOK + "=secrets.token_hex(16)",
                     PW + '="x".encode()',
                     "jdbc:sqlserver://db:1433;user=sa;" + PW +
                     "=$DB_PW;encrypt=true",
                     "the webhook " + SEC + ": whsec_[A-Za-z0-9]{24,}",
                     PW + ": \\d+ digits",
                     '{"' + PW + '":"abc","user":"bob"}'):
            with self.subTest(text=text):
                kept(self, text)

    def test_settings_list_cut_at_a_name(self):
        v = rand("s15-cut-list", 20)
        out = text_mask.mask_text("host=db;" + PW + "=" + v +
                                  ";sslmode=require;AccountName=qa")
        self.assertNotIn(v[:8], out)
        self.assertIn(";sslmode=require;AccountName=qa", out)



# ------------------------------------ qa-bug-url-password-at-word-then...

class UrlPasswords(unittest.TestCase):

    def test_at_word_then_end(self):
        for i, c in enumerate("/?#"):
            p = rand("s15-url-at-%d" % i, 5) + "@" + rand(
                "s15-url-w-%d" % i, 8) + c + rand("s15-url-t-%d" % i, 6)
            masked_in_both(self, "postgres://app:%s@db.example.com:5432/app"
                           % p, [p[:5], p[6:14], p[-6:]])
        p = rand("s15-url-at-low", 2) + "@d#" + rand("s15-url-at-low2", 9)
        masked_in_both(self, "postgres://app:%s@db.example.com:5432/app" % p,
                       [p[-8:]])

    def test_digits_then_end(self):
        for i, c in enumerate("/?#"):
            p = "1" + c + rand("s15-url-d-%d" % i, 12)
            masked_in_both(self, "postgres://app:%s@db.example.com:5432/app"
                           % p, [p[2:10]])

    def test_escaped_quote_and_pipe_ends(self):
        v = rand("s15-url-ends", 20)
        masked_in_both(self, '{\\"url\\":\\"redis://:' + v +
                       '@cache.internal\\"}', [v])
        masked_in_both(self, "|postgres://app:" + v + "@db.internal|ok|", [v])

    def test_ports_and_paths_kept(self):
        for text in ("http://localhost:8080/@user",
                     "http://localhost:3000/users/me@example.com",
                     "http://host:8080?next=a@b",
                     "https://github.com/org/repo@main",
                     "https://user@example.com/x@y",
                     '{"a":"https://x:y","b":"c@d.com"}',
                     "| http://localhost:8080 | ok |"):
            with self.subTest(text=text):
                kept(self, text)


# ------------------------------------ qa-bug-secret-names-pw-auth-...

def name_cases():
    v = rand("s15-names", 20)
    auth = base64.b64encode(("admin:" + v).encode()).decode()
    acct = rand("s15-names-az", 86, B64) + "=="
    wp = rand("s15-names-wp", 64, ALNUM + "!@#$%^&*()-_[]{}<>~+=,.;:/?|")
    K = "KEY"
    return [("DB_PW=" + v, [v]),
            ("tool --pw " + v + " -h db", [v]),
            ("SSH" + "PASS=" + v + " sshpass -e ssh host", [v]),
            ('{"auths": {"https://index.docker.io/v1/": {"auth": "%s"}}}'
             % auth, [auth]),
            ("_auth=" + auth, [auth]),
            ("DefaultEndpointsProtocol=https;AccountName=qa;Account" +
             K.title() + "=" + acct + ";EndpointSuffix=core.windows.net",
             [acct[4:30]]),
            ("define('AUTH_" + K + "', '" + wp + "');", [wp[:20], wp[-20:]]),
            ("define('NONCE_SALT', '" + wp + "');", [wp[:20], wp[-20:]]),
            ("define('LOGGED_IN_" + K + "', '" + wp + "');", [wp[:20]]),
            ("HMAC_" + K + "=" + v, [v]),
            ("redis-cli -h cache -a " + v + " ping", [v])]


class SecretNames(unittest.TestCase):

    def test_qa_names(self):
        for text, probes in name_cases():
            with self.subTest(text=text[:24]):
                masked_in_both(self, text, probes)

    def test_ordinary_names_and_values_kept(self):
        for text in ("auth: required", "auth: scram-sha-256",
                     "auth_method: oauth2-github", "author=jane",
                     "oauth: enabled", "salt-master: salt.example.com",
                     "pwd: /home/app", "DB_PW=changeme",
                     "redis-cli -h cache -a $REDIS_" + PW.upper() + " ping",
                     '"auths": {}', "AccountName=qa;EndpointSuffix=x"):
            with self.subTest(text=text):
                kept(self, text)


# ------------------------------------ qa-bug-password-forms-space-yaml...

def form_cases():
    v = rand("s15-forms", 20)
    sym = rand("s15-forms-sym", 24, ALNUM + "!@#$%^&*") + "9"
    U = PW.upper()
    return [("ENV DB_" + U + " " + v, [v]),
            ("  " + PW + ": |\n    " + v + "\n", [v]),
            ("  " + PW + ": >-\n    " + v + "\n", [v]),
            ("  " + PW + ": !!str " + v, [v]),
            ("  " + PW + ": &pw " + v, [v]),
            (PW + " -> " + v, [v]),
            ("CREATE USER app IDENTIFIED BY '" + v + "';", [v]),
            ("CREATE USER app IDENTIFIED BY " + v + ";", [v]),
            ("ALTER USER app IDENTIFIED WITH mysql_native_" + PW +
             " BY '" + v + "';", [v]),
            ("gh secret set DB_" + U + " --body " + v, [v]),
            ("The database " + PW + " is " + v + " for now", [v]),
            ("the api " + TOK + " has been set to " + v, [v]),
            ("Driver={ODBC Driver 18};Server=db;UID=sa;PWD={" + sym + "};",
             [sym])]


class SecretForms(unittest.TestCase):

    def test_qa_forms(self):
        for text, probes in form_cases():
            with self.subTest(text=text[:30]):
                masked_in_both(self, text, probes)

    def test_ordinary_text_kept(self):
        for text in ("The " + PW + " is required for login",
                     "the " + TOK + " is valid for 1 hour",
                     "the " + SEC + " was stored in the vault",
                     PW + " -> see vault",
                     "  " + PW + ": |\n    see the vault\n",
                     "ENV DB_" + PW.upper() + "_FILE /run/" + SEC + "s/db",
                     "ENV PATH /usr/local/bin",
                     "IDENTIFIED BY $DB_" + PW.upper() + ";",
                     "gh secret set X --body \"$(cat f)\"",
                     "Driver={ODBC Driver 18};Server=db;PWD={db_pass};",
                     PW + ": !" + SEC + " wifi_" + PW,
                     "  " + PW + ": &default\n"):
            with self.subTest(text=text):
                kept(self, text)



# ------------------------------------ qa-bug-usage-error-masks-ordinary-...

ORDINARY = ("Sprint 15", "worker", "frontend", "qa-s15-cli-security",
            "Fix the login page", "2026-11-28", "main", "P1", "in progress",
            "pm/qa-s15-cli-security", "Sprint 15, Sprint 16", "done",
            "/Users/x/file.py")


class UsageOrdinaryValues(unittest.TestCase):

    def test_kept_under_unknown_flag(self):
        for v in ORDINARY:
            for argv in (["task", "list", "--sprint", v],
                         ["task", "list", "--sprint=" + v],
                         ["task", "add", "a", "b", "--lable", v],
                         ["task", "add", "a", "b", "--detial", v]):
                with self.subTest(v=v, argv=argv[2]):
                    self.assertIn(v, usage_error(argv))

    def test_generated_and_short_mixed_masked(self):
        for v in ("hunter" + "22x", rand("s15-usage-24", 24),
                  letters("s15-usage-letters", 14),
                  "Q7" + rand("s15-usage-sym", 20, ALNUM + "!@#$%^&*")):
            for argv in (["task", "list", "--sprint", v],
                         ["task", "list", "--sprint=" + v],
                         ["task", "add", "a", "b", "--lable", v],
                         ["task", "add", "a", "b", "x", "x", "x", "x", v]):
                if v.startswith("hunter") and argv[2] == "a":
                    continue    # under 12, no flag: judged, and kept
                with self.subTest(v=v[:4], argv=argv[2]):
                    text = usage_error(argv)
                    self.assertNotIn(v, text)
                    self.assertIn("[masked]", text)

    def test_ordinary_helper(self):
        self.assertTrue(usage_mask._ordinary("Sprint 15"))
        self.assertFalse(usage_mask._ordinary("hunter" + "22x"))

    def test_lead_example_through_pm(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = cli.main(["task", "list", "--sprint", "Sprint 15"])
        self.assertEqual(rc, 2)
        self.assertIn("--sprint Sprint 15", err.getvalue())


# ------------------------------------ through an agent's pm

class ThroughPm(AgentPm):
    """A sample of each family through an agent's ``pm task add
    --detail``: no probe in the DB or pm's output."""

    def test_letters_only(self):
        v = letters("s15-letters-cli", 16)
        w = letters("s15-letters-cli-2", 14)
        self.assertEqual(self.planted("DB_" + PW.upper() + "=" + v + "\n" +
                                      "mysql --" + PW + " " + w + " -h db",
                                      [v[:8], v[-8:], w[:8]]), [])

    def test_unquoted_shapes(self):
        cases = shapes()[:4]
        text = "\n".join("DB_" + PW.upper() + "=" + v for _, v in cases)
        self.assertEqual(self.planted(text, [v[-8:] for _, v in cases]), [])

    def test_names_and_forms(self):
        for text, probes in form_cases() + name_cases():
            with self.subTest(text=text[:24]):
                self.assertEqual(self.planted(text, probes), [])

    def test_url_ends(self):
        v = rand("s15-url-cli", 20)
        p = rand("s15-url-cli-at", 5) + "@" + rand("s15-url-cli-w", 8) + \
            "?" + rand("s15-url-cli-t", 6)
        self.assertEqual(self.planted(
            "|postgres://app:" + v + "@db.internal|ok|\n"
            "postgres://app:" + p + "@db.example.com:5432/app",
            [v, p[6:14], p[-6:]]), [])


# ------------------------------------ speed

class Linear(unittest.TestCase):
    """The new rules stay linear: 200 KB of text full of their starts."""

    def test_new_rule_starts(self):
        chunk = ("ENV DB_" + PW.upper() + " x the " + PW + " is a  " + PW +
                 ": |\n gh secret set X --body redis-cli -a IDENTIFIED BY "
                 "postgres://a:b@C@d/ " + PW + "=\"a\"b,c=d&e=f ")
        for text in (chunk * (200000 // len(chunk)),
                     "a" * 200000, ("\"" + PW + "\":\"x\",") * 10000):
            t0 = time.perf_counter()
            text_mask.mask_text(text)
            self.assertLess(time.perf_counter() - t0, 8.0)


if __name__ == "__main__":
    unittest.main()
