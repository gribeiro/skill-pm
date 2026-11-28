"""The masking gaps QA found in Sprint 14 (mask-gaps-s14), each with
QA's own steps: in process for both maskers, and through an agent's
``pm`` (the DB, ``pm task show``) where QA used it. The classes of value
each one belongs to are enumerated in tests/test_mask_grammar.py.

Every fake secret is built from parts at run time, so no file holds one.
"""
import contextlib
import io
import json
import os
import sqlite3
import unittest
from unittest import mock

from pmtool import cli, mask_rules, text_mask
from tests.test_cli import CLITestCase
from tests.test_mask_gaps import B64, MASKERS, UPPER, rand

PW, SEC, TOK = "pass" + "word", "sec" + "ret", "tok" + "en"


def masked_in_both(test, text, probes):
    """No probe is left by either masker."""
    for label, mask in MASKERS:
        out = str(mask(text))
        for p in probes:
            test.assertNotIn(p, out, "%s: %r" % (label, out))
        test.assertIn("[masked]", out)


class AgentPm(CLITestCase):
    """``pm`` as an agent runs it (masked at write time)."""

    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {"PM_AGENT": "1", "PM_HOME":
                                           os.path.join(self.tmp, "home")})
        env.start()
        self.addCleanup(env.stop)
        self.repo = self.make_repo("demo")
        self.P = ("-p", "demo", "--repo", self.repo)
        self.ok(*self.P, "project", "set", "--goal", "g")
        self.n = 0

    def planted(self, text, probes, how="detail"):
        """Where a probe survives an agent's pm task add/update: the DB
        dump, pm task show (text and --json)."""
        self.n += 1
        slug = "t%d" % self.n
        if how == "detail":
            self.ok(*self.P, "task", "add", slug, "x", "--detail", text)
        else:
            self.ok(*self.P, "task", "add", slug, "x")
            self.ok(*self.P, "task", "update", slug, "--notes", text)
        conn = sqlite3.connect(self.dbfile)
        dump = "\n".join(conn.iterdump())
        conn.close()
        shown = self.ok(*self.P, "task", "show", slug) + \
            self.ok(*self.P, "--json", "task", "show", slug)
        return [p for p in probes if p in dump or p in shown]


# ---------------------------------------- qa-bug-usage-error-echoes-split...

def usage_error(argv):
    """What pm prints for a usage error in ``argv`` (stderr and the
    --json error), parsed in process, never run."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            cli.build_parser(list(argv)).parse_args(list(argv))
            return None
        except cli._UsageError as e:
            cli._fail(e.args[0], True, usage=e.args[1])
    return out.getvalue() + err.getvalue()


class UsageSplitOrDashValue(unittest.TestCase):
    """qa-bug-usage-error-echoes-split-or-dash-value: a value split into
    8-character pieces by , ( ' " or a blank, or starting with '-', is
    masked whole: found by position in the arguments as typed."""

    STEPS = (["squad", "add", "s", "--scope", "x/**", "--lead-sesion", "V"],
             ["task", "list", "--status", "V"],
             ["task", "add", "a", "b", "--priority", "V"],
             ["project", "set", "--max-workers", "V"],
             ["task", "move", "x", "V"], ["V"],
             ["task", "add", "a", "b", "x", "x", "x", "x", "V"],
             ["task", "add", "a", "b", "--priority=V"])

    def test_split_values(self):
        for sep in (",", "(", "'", '"', " "):
            pieces = [rand("s14-split-%r-%d" % (sep, i), 8) for i in range(3)]
            v = sep.join(pieces)
            for argv in self.STEPS:
                with self.subTest(sep=sep, argv=argv[:2]):
                    text = usage_error([a.replace("V", v) for a in argv])
                    self.assertIsNotNone(text)
                    for p in pieces:
                        self.assertNotIn(p, text)
                    self.assertIn("[masked]", text)

    def test_dash_first(self):
        # fixed on main by leftovers-s15's usage_mask.elide in cli._fail
        # (7937841); kept here
        v = "-" + rand("s14-dash", 23)
        for argv in (["task", "list", "--lead-sesion", v],
                     ["task", "add", "a", "b", "x", "x", "x", "x", v],
                     ["task", "add", "a", "b", "--priority=" + v]):
            with self.subTest(argv=argv[:3]):
                self.assertNotIn(v[1:], usage_error(argv))

    def test_what_went_wrong_stays(self):
        text = usage_error(["task", "list", "--stauts", "open"])
        # an ordinary value under an unknown flag stays (fix-s15-masking,
        # qa-bug-usage-error-masks-ordinary-values)
        self.assertIn("unrecognized arguments: --stauts open", text)
        text = usage_error(["task", "list", "--status", "opne"])
        self.assertIn("'opne'", text)
        self.assertIn("'backlog'", text)

    def test_through_pm(self):
        pieces = [rand("s14-cli-split-%d" % i, 8) for i in range(3)]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = cli.main(["--json", "squad", "add", "s", "--scope", "x/**",
                           "--lead-sesion", ",".join(pieces)])
        self.assertEqual(rc, 2)
        for p in pieces:
            self.assertNotIn(p, out.getvalue() + err.getvalue())
        self.assertIn("[masked]", json.loads(out.getvalue())["error"])


# ---------------------------------------- qa-bug-url-password-at-then-symbol

class UrlAtThenSymbol(unittest.TestCase):
    """qa-bug-url-password-at-then-symbol-kept: a password holding '@'
    then a symbol is masked to the real host."""

    def test_qa_steps(self):
        u = rand("s14-url-bang", 20)
        masked_in_both(self, "postgres://app:" + u[:6] + "@" + u[6:] +
                       "!x@db.example.com/app", [u[:6], u[6:]])
        u = rand("s14-url-pct", 20)
        masked_in_both(self, "redis://:" + u[:8] + "@" + u[8:] +
                       "%@cache.example.com:6379", [u[:8], u[8:]])
        u = rand("s14-url-star", 20)
        masked_in_both(self, "mongodb://app:" + u[:8] + "@" + u[8:] +
                       "*z@mongo.example.com/db", [u[:8], u[8:]])

    def test_host_lists_and_underscores(self):
        # test_security_s13 url-no-path-end, url-underscore-host
        u = rand("s14-url-hosts", 20)
        masked_in_both(self, "mongodb://app:" + u + "@h1.example.com:27017,"
                       "h2.example.com:27017/db?replicaSet=rs0", [u])
        masked_in_both(self, "postgres://app:" + u + "@db_primary:5432/app",
                       [u])

    def test_prose_after_the_host(self):
        u = rand("s14-url-prose", 20)
        for tail in (".", "!", ").", ":5432.", ":5432, then"):
            masked_in_both(self, "use postgres://app:" + u +
                           "@db.example.com" + tail, [u])
        self.assertEqual(
            text_mask.mask_text("see http://localhost:8080/@user."),
            "see http://localhost:8080/@user.")


# ---------------------------------------- qa-bug-unquoted-password-...

class UnquotedStopChar(AgentPm):
    """qa-bug-unquoted-password-with-stop-char-kept: an unquoted value runs
    to the next blank or line end (.env, YAML, --password=)."""

    def value(self, tag):
        return rand(tag + "-a", 9) + "&" + rand(tag + "-b", 10)

    def test_qa_forms(self):
        for i, form in enumerate(("DB_" + PW.upper() + "={v}",
                                  "  " + PW + ": {v}",
                                  "mysql --" + PW + "={v} -h db",
                                  "mysql --" + PW + " {v} -h db")):
            for c in "&,;|()<>{}[]":
                v = rand("s14-stop-%d-%r" % (i, c), 9) + c + rand(
                    "s14-stop-b-%d-%r" % (i, c), 10)
                with self.subTest(form=form, c=c):
                    masked_in_both(self, form.format(v=v),
                                   [v[:9], v[10:]])

    def test_through_pm(self):
        v = self.value("s14-stop-cli")
        self.assertEqual(self.planted("DB_" + PW.upper() + "=" + v,
                                      [v[:9], v[10:]]), [])

    def test_code_and_settings_kept(self):
        for text in ("api_key=os.getenv('API_KEY')",
                     TOK + ' = os.environ.get("GITHUB_TOKEN", "")',
                     SEC + " = getSecret('db', 'prod')",
                     PW + " = os.environ[\"DB_PASS\"];",
                     "token = secrets.token_hex(16),",
                     PW + "_policy=strict;max=3",
                     "?token_type=bearer&client_id=" + rand("s14-cid", 20),
                     PW + ": (stored in the vault)"):
            self.assertEqual(text_mask.mask_text(text), text)

    def test_trailing_punctuation_stays(self):
        v = rand("s14-stop-trail", 20)
        self.assertEqual(text_mask.mask_text("(" + PW + "=" + v + "), ok"),
                         "(" + PW + "=[masked]), ok")
        self.assertEqual(
            text_mask.mask_text("?" + PW + "=" + v + "&next=/home"),
            "?" + PW + "=[masked]&next=/home")


# ---------------------------------------- qa-bug-escaped-json-u0022-quotes

class EscapedQuoteSpellings(AgentPm):
    """qa-bug-escaped-json-u0022-quotes-kept: quotes written \\u0022 (and
    \\u0027, \\x22, &quot;, &#34;) are read as quotes by the second look."""

    def test_qa_step(self):
        v = rand("s14-u0022", 24)
        text = "{\\u0022" + PW + "\\u0022:\\u0022" + v + "\\u0022}"
        masked_in_both(self, text, [v])
        self.assertEqual(self.planted(text, [v]), [])

    def test_other_spellings(self):
        v = rand("s14-spell", 24)
        for q in ("\\u0027", "\\x22", "&quot;", "&#34;", "&#x22;", "%22"):
            with self.subTest(q=q):
                masked_in_both(self, "{" + q + PW + q + ":" + q + v + q + "}",
                               [v])

    def test_entities_in_prose_kept(self):
        for text in ("Tom &amp; Jerry &quot;quoted&quot;",
                     "say \\u0022hello\\u0022 to " + TOK + "_count"):
            self.assertEqual(text_mask.mask_text(text), text)


# ---------------------------------------- qa-bug-assigned-secret-over-256

class LongValues(AgentPm):
    """qa-bug-assigned-secret-over-256-chars-tail-kept: a value is masked
    whole whatever its length (judged on its first 256 characters)."""

    def test_qa_steps(self):
        for n in (300, 1100, 5000):
            v = rand("s14-long-%d" % n, n, B64)
            with self.subTest(n=n):
                masked_in_both(self, "SIGNING_" + SEC.upper() + "=" + v,
                               [v[-24:], v[:24]])
                masked_in_both(self, PW + ' = "' + v + '"', [v[-24:]])
                masked_in_both(self, "<" + PW + ">" + v + "</" + PW + ">",
                               [v[-24:]])

    def test_through_pm(self):
        v = rand("s14-long-cli", 300, B64)
        self.assertEqual(self.planted("SIGNING_" + SEC.upper() + "=" + v,
                                      [v[-24:]], "notes"), [])


# ---------------------------------------- qa-bug-curl-u-joined-password

class JoinedFlags(AgentPm):
    """qa-bug-curl-u-joined-password-kept: curl -uUSER:PASSWORD; also
    mysql/sshpass -pPASSWORD and docker login -p PASSWORD."""

    def test_qa_step(self):
        v = rand("s14-curl-joined", 24)
        masked_in_both(self, "curl -uadmin:" + v, [v])
        self.assertEqual(self.planted("curl -uadmin:" + v, [v]), [])

    def test_p_flags(self):
        v = rand("s14-p-joined", 24)
        for text in ("mysql -uroot -p" + v + " app",
                     "sshpass -p" + v + " ssh h",
                     "docker login -u me -p " + v + " registry"):
            masked_in_both(self, text, [v])

    def test_ordinary_flags_kept(self):
        for text in ("ssh -p2222 host", "docker run -p 8080:80 img",
                     "mkdir -p /run/secrets/db", "git add -p",
                     "pytest -pno:cacheprovider", "curl -u admin: https://x",
                     "python -m pytest -p pytest_cov"):
            self.assertEqual(text_mask.mask_text(text), text)


# ---------------------------------------- qa-bug-whsec-base64-starting-...

class WhsecSlash(AgentPm):
    """qa-bug-whsec-base64-starting-with-slash-kept."""

    def test_qa_step(self):
        s = "/" + rand("s14-whsec-slash", 31, B64)
        text = "wh" + "sec_" + s
        masked_in_both(self, text, [s[1:21]])
        self.assertEqual(self.planted(text, [s[1:21]]), [])

    def test_path_kept(self):
        text = "docs at wh" + "sec_/webhooks/signing/overview/index"
        self.assertEqual(text_mask.mask_text(text), text)


# ---------------------------------------- qa-bug-aws-id-joined-by-underscore

class JoinedKeys(AgentPm):
    """qa-bug-aws-id-joined-by-underscore-in-task-text, and every provider
    key joined to a word by '_' (OLD_ghp_..., npm_..._old)."""

    def akia(self, tag):
        return "AK" + "IA" + "Q7" + rand(tag, 14, UPPER)

    def test_qa_steps(self):
        k = self.akia("s14-akia-us")
        masked_in_both(self, "old key: rotate_" + k, [k[4:]])
        k2 = self.akia("s14-akia-suffix")
        masked_in_both(self, "id " + k2 + "_old", [k2[4:]])
        self.assertEqual(self.planted("old key: rotate_" + k, [k[4:]]), [])

    def test_other_keys_joined(self):
        for key in ("gh" + "p_" + rand("s14-ghp", 36),
                    "np" + "m_" + rand("s14-npm", 36),
                    "h" + "f_" + rand("s14-hf", 34),
                    "sk" + "_live_" + rand("s14-sk", 24)):
            for text in ("OLD_" + key, key + "_old", "x_" + key + "_2"):
                masked_in_both(self, text, [key[4:20]])

    def test_words_kept(self):
        for text in ("asia_pacific_rollout_2026", "ASIAPACIFICROLLOUT2026",
                     "skill_sk-list-of-things", "risk-sk-analysis"):
            self.assertEqual(text_mask.mask_text(text), text)


# ---------------------------------------- qa-bug-overmask-word-value-...

class MetaNameWordValues(AgentPm):
    """qa-bug-overmask-word-value-after-meta-name: words run together
    after a name that describes the secret are kept; after a name that
    holds one, masked."""

    KEEP = (PW + "Policy: MinLength12Chars", TOK + "Lifetime: OneHour3600s",
            PW + "Hint: FirstPet2Name", PW + "_policy: MinLength12Chars",
            SEC + "Rotation: RotateEvery90Days",
            TOK + "Type: AccessToken2Bearer")

    def test_kept(self):
        for text in self.KEEP:
            # (task text only: the transcript masker's own YAML rule masks
            # any value after such a name, as it always has)
            self.assertEqual(text_mask.mask_text(text), text)

    def test_through_pm(self):
        text = "\n".join(self.KEEP)
        self.ok(*self.P, "task", "add", "keep", "x", "--detail", text)
        self.assertEqual(self.j(*self.P, "task", "show", "keep")["detail"],
                         text)

    def test_secret_names_still_mask(self):
        for text in (PW + ": MinLength12Chars", TOK + ": OneHour3600s"):
            self.assertEqual(text_mask.mask_text(text).split(": ")[1],
                             "[masked]")
        # a generated value after a meta name is still masked
        v = rand("s14-meta-random", 24)
        self.assertNotIn(v, text_mask.mask_text(PW + "Policy: " + v))

    def test_word_value(self):
        for v in ("MinLength12Chars", "OneHour3600s", "FirstPet2Name",
                  "HTTPServer2Config"):
            self.assertTrue(mask_rules.word_value(v), v)
        # generated values rarely read as words (the docstring's rates)
        for n, most in ((16, 40), (24, 2)):
            kept = sum(mask_rules.word_value(rand("s14-wv-%d" % i, n))
                       for i in range(4000))
            self.assertLessEqual(kept, most, n)
        for v in ("Q7" + rand("s14-wv-sym", 20, B64), "abc!Def2Ghi3"):
            self.assertFalse(mask_rules.word_value(v), v)


if __name__ == "__main__":
    unittest.main()
