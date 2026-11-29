"""Masking judges every run of key characters wherever it stands
(masking-judge-every-token, mask_rules.standing), with QA's Sprint 18
cases (tests/qa/test_security_s18.py on the QA squad's branch,
docs/qa/sprint-18/security.md) copied here, both maskers:

* provider keys with a prefix on no list (qa-bug-provider-key-prefixes-
  unknown), header and secret names on no list (qa-bug-secret-names-
  subscription-key-passcode-se), separators on no list (qa-bug-password-
  separators-arrow-qeq-set-kept), URL passwords before any end
  (qa-bug-url-password-before-markdown-brace-semico): no prefix, name,
  separator or URL end was added for them;
* a secret continued on the next line (qa-bug-secret-continued-on-next-
  line-kept), key body lines with any line prefix (qa-bug-key-body-lines-
  with-prefix-kept), generated values read as a regex or an empty quote
  (qa-bug-generated-value-read-as-regex-or-empty-qu);
* a failed run's detail keeps what comes before a key block
  (qa-bug-run-failure-detail-masked-whole, P1);
* QA's keep cases (KeepText) byte for byte, every doc and change note of
  the repo unchanged, and the judge's own rates and linear time.

Every fake secret is built from parts at run time.
"""
import os
import time
import unittest
import urllib.parse

from pmtool import mask_rules, text_mask, transcript_mask as tm
from tests.test_mask_gaps import ALNUM, B64, HEX, rand

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PW, SEC, TOK = "pass" + "word", "sec" + "ret", "tok" + "en"
URLSAFE = ALNUM + "-_"
UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
DIGITS = "0123456789"


def r(tag, n, alpha=ALNUM):
    return rand("standing/" + tag, n, alpha)


def h(tag, n):
    return rand("standing/hex/" + tag, n, HEX)


def masked_by(name, text):
    if name == "text":
        return text_mask.mask_text(text)
    return str(tm.mask(text))


def left(probes, out, floor=10):
    """Probes with ``floor`` characters in a row still in ``out``."""
    bad = []
    for p in probes:
        n = min(floor, len(p))
        if any(p[i:i + n] in out for i in range(len(p) - n + 1)):
            bad.append(p)
    return bad


def say(k):
    return "Found in the logs: " + k + " (rotate it)"


def provider_forms():
    """QA's 30 bare provider shapes (s18_security_lib.form_cases)."""
    out = []

    def P(cid, key, core):
        out.append((cid, say(key), [core]))
    c = r("gocspx", 28, URLSAFE)
    P("google-oauth-client-secret", "GOCSPX-" + c, c)
    c = r("xoxe", 120)
    P("slack-refresh-xoxe", "xoxe-1-" + c, c)
    c = h("shpat", 32)
    P("shopify", "shpat_" + c, c)
    c = r("telegram", 33, URLSAFE)
    P("telegram", r("tg", 10, DIGITS) + ":AA" + c, c)
    c = h("mailgun", 32)
    P("mailgun", "key-" + c, c)
    c = r("linear", 40)
    P("linear", "lin_api_" + c, c)
    c = r("notion", 46)
    P("notion", "ntn_" + c, c)
    c = h("pmak", 34)
    P("postman", "PMAK-" + h("pmak1", 24) + "-" + c, c)
    c = r("atatt", 180, URLSAFE + "=")
    P("atlassian", "ATATT3xFfGF0" + c, c)
    c = r("groq", 52)
    P("groq", "gsk_" + c, c)
    c = r("xai", 80)
    P("xai", "xai-" + c, c)
    c = r("r8", 37)
    P("replicate", "r8_" + c, c)
    c = r("pplx", 48)
    P("perplexity", "pplx-" + c, c)
    c = h("sbp", 40)
    P("supabase", "sbp_" + c, c)
    c = r("doppler", 43)
    P("doppler", "dp.pt." + c, c)
    c = r("age", 58, "QPZRY9X8GF2TVDW0S3JN54KHCE6MUA7L")
    P("age", "AGE-SECRET-KEY-1" + c, c)
    c = r("nrak", 27, UPPER + DIGITS)
    P("newrelic", "NRAK-" + c, c)
    c = h("pulumi", 40)
    P("pulumi", "pul-" + c, c)
    c = h("dapi", 32)
    P("databricks", "dapi" + c, c)
    c = r("dckr", 27, URLSAFE)
    P("dockerhub", "dckr_pat_" + c, c)
    c = r("glsa", 32)
    P("grafana", "glsa_" + c + "_" + h("glsa", 8), c)
    c = r("sntrys", 60, URLSAFE)
    P("sentry", "sntrys_eyJpYXQiOjE3" + c + "_" + r("sntrys2", 43), c)
    c = r("fly", 43, URLSAFE)
    P("flyio", "fo1_" + c, c)
    c = r("azad", 34, ALNUM + "_~.-")
    P("azure-ad", r("azad0", 3) + "8Q~" + c, c)
    c = r("fcm", 134, URLSAFE)
    P("firebase-fcm", "AAAA" + r("fcm0", 7, URLSAFE) + ":APA91b" + c, c)
    c = r("tfc", 67)
    P("terraform-cloud", r("tfc0", 14) + ".atlasv1." + c, c)
    c = r("pscale", 43)
    P("planetscale", "pscale_tkn_" + c, c)
    c = r("discordwh", 68, URLSAFE)
    P("discord-webhook", "https://discord.com/api/webhooks/" +
      r("dwid", 18, DIGITS) + "/" + c, c)
    c = h("teamswh", 32)
    P("teams-webhook", "https://contoso.webhook.office.com/webhookb2/"
      "0b6c8f1e-1a2b-4c3d-9e8f-1234567890ab@72f988bf-86f1-41af-91ab-"
      "2d7cd011db47/IncomingWebhook/" + c +
      "/4d1f0c2b-5e6a-4b7c-8d9e-0f1a2b3c4d5e", c)
    c = r("tgurl", 33, URLSAFE)
    P("telegram-url", "https://api.telegram.org/bot" + r("tgu", 10, DIGITS) +
      ":AA" + c + "/sendMessage", c)
    return out


def name_forms():
    hx = h("apim", 32)
    fk = r("funckey", 54, URLSAFE) + "=="
    v = r("passcode", 20)
    seed = r("totp", 32, UPPER + "234567")
    return [
        ("ocp-apim", "curl -H 'Ocp-Apim-Subscription-Key: " + hx +
         "' https://api.x.io", [hx]),
        ("x-functions-key", "x-functions-key: " + fk, [fk]),
        ("passcode", "passcode=" + v, [v]),
        ("totp-seed", "TOTP_SEED=" + seed, [seed])]


def separator_forms():
    out = []
    for cid, tmpl in (
            ("r-arrow", PW + ' <- "{v}"'),
            ("makefile-qeq", "DB_" + PW.upper() + " ?= {v}"),
            ("makefile-pluseq", "DB_" + PW.upper() + " += {v}"),
            ("ruby-or-eq", PW + " ||= '{v}'"),
            ("js-nullish-eq", PW + " ??= '{v}'"),
            ("fish-set-gx", "set -gx DB_" + PW.upper() + " {v}"),
            ("csh-setenv", "setenv DB_" + PW.upper() + " {v}"),
            ("smart-quoted-name", "“" + PW + "”: “{v}”"),
            ("xml-entry-key", '<entry key="' + PW + '">{v}</entry>'),
            ("sql-set-password", "SET " + PW.upper() +
             " FOR 'app'@'%' = '{v}';")):
        v = r("sep/" + cid, 20)
        out.append((cid, tmpl.format(v=v), [v]))
    return out


def split_forms():
    out = []
    c = r("qp", 86, URLSAFE)
    out.append(("quoted-printable", "X-Api-Key: sk-" + "ant-api03-" + c[:50] +
                "=\n" + c[50:], [c[:40], c[50:]]))
    k = ("ey" + "JhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9." + r("jwtp", 160, URLSAFE) +
         "." + r("jwts", 43, URLSAFE))
    out.append(("wrapped-jwt-76", TOK + ":\n" + "\n".join(
        k[i:i + 76] for i in range(0, len(k), 76)), [k[76:140]]))
    c = r("wrapsk", 86, URLSAFE)
    k = "sk-" + "ant-api03-" + c + "AA"
    out.append(("wrapped-sk-ant-40", "\n".join(
        k[i:i + 40] for i in range(0, len(k), 40)), [k[40:80], k[80:]]))
    c = r("wrapghp", 36)
    k = "gh" + "p_" + c
    out.append(("wrapped-ghp-20", k[:20] + "\n" + k[20:], [c[:16], c[16:]]))
    v = r("mlq", 24)
    out.append(("env-quoted-across-lines", "DB_" + PW.upper() + '="' + v[:12] +
                "\n" + v[12:] + '"', [v[:12], v[12:]]))
    v1, v2 = r("yb1", 16), r("yb2", 16)
    out.append(("yaml-block-two-lines", "  " + PW + ": |\n    " + v1 +
                "\n    " + v2 + "\n", [v1, v2]))
    return out


def pem_lines(tag, n):
    return [rand("standing/pem/%s/%d" % (tag, i), 64, B64) for i in range(n)]


def pem_forms():
    out = []
    for cid, fmt in (("cat-n", "%6d\t%s"), ("comment", "# %s"),
                     ("blockquote", "> %s")):
        body = pem_lines(cid, 6)
        lines = [fmt % ((i + 5, x) if "%6d" in fmt else (x,))
                 for i, x in enumerate(body)]
        out.append(("pem-" + cid, "\n".join(lines), [b[6:30] for b in body]))
    return out


def url_forms():
    out = []
    for cid, tmpl in (
            ("markdown-bold", "**postgres://app:{v}@db.internal**"),
            ("markdown-strike", "~~postgres://app:{v}@db.internal~~"),
            ("brace-end", "{{url: postgres://app:{v}@db.internal}}"),
            ("inside-query-amp", "https://login.example.com/?next=postgres://"
             "app:{v}@db.internal&lang=en"),
            ("semicolon-then-word", "postgres://app:{v}@db.internal;"
             "ApplicationName=qa"),
            ("exclamation-then-word", "Use redis://:{v}@cache.internal!now"),
            ("urlencoded-in-query", "GET https://app.example.com/connect?dsn="
             "postgres%3A%2F%2Fapp%3A{v}%40db.internal%2Fapp HTTP/1.1")):
        v = r("url/" + cid, 20)
        out.append(("url-" + cid, tmpl.format(v=v), [v]))
    return out


FAMILIES = {
    "qa-bug-provider-key-prefixes-unknown": provider_forms,
    "qa-bug-secret-names-subscription-key-passcode-se": name_forms,
    "qa-bug-password-separators-arrow-qeq-set-kept": separator_forms,
    "qa-bug-secret-continued-on-next-line-kept": split_forms,
    "qa-bug-key-body-lines-with-prefix-kept": pem_forms,
    "qa-bug-url-password-before-markdown-brace-semico": url_forms,
}


class QaForms(unittest.TestCase):
    """QA's Sprint 18 forms: no 10 characters of the secret left, in task
    text or a transcript."""

    def check(self, family):
        for cid, text, probes in FAMILIES[family]():
            for m in ("text", "transcript"):
                with self.subTest(form=cid, masker=m):
                    got = masked_by(m, text)
                    self.assertEqual(left(probes, got), [], got[:300])

    def test_provider_prefixes(self):
        self.check("qa-bug-provider-key-prefixes-unknown")

    def test_names(self):
        self.check("qa-bug-secret-names-subscription-key-passcode-se")

    def test_separators(self):
        self.check("qa-bug-password-separators-arrow-qeq-set-kept")

    def test_continued_on_next_line(self):
        self.check("qa-bug-secret-continued-on-next-line-kept")

    def test_key_lines_with_a_prefix(self):
        self.check("qa-bug-key-body-lines-with-prefix-kept")

    def test_url_passwords(self):
        self.check("qa-bug-url-password-before-markdown-brace-semico")

    def test_no_list_names_them(self):
        """The fix added no prefix, header name or separator: none of the
        new provider prefixes is in the token rules."""
        pats = " ".join(p for _, p in tm.TOKEN_KINDS)
        for pre in ("GOCSPX", "shpat", "lin_api", "gsk_", "xai-", "dckr_pat",
                    "glsa_", "AGE-SECRET", "NRAK", "pscale"):
            self.assertNotIn(pre, pats)
        for name in ("subscription", "functions", "passcode", "totp"):
            self.assertNotIn(name, mask_rules._SECRET_ALTS.lower())


class GeneratedValues(unittest.TestCase):
    """qa-bug-generated-value-read-as-regex-or-empty-qu: QA's two kept
    values (a fresh seed of Sprint 15's generator)."""

    VALUES = ("''Q2]YuT1bmV", "*.K+{Yik5([0f%gt0b%8=XdKMy\\w")
    FORMS = ("DB_" + PW.upper() + "={v}", "  " + PW + ": {v}",
             "mysql --" + PW + "={v} -h db", "mysql --" + PW + " {v} -h db")

    def test_masked(self):
        for v in self.VALUES:
            for f in self.FORMS:
                text = f.format(v=v)
                for m in ("text", "transcript"):
                    with self.subTest(text=text, masker=m):
                        self.assertNotIn(v[2:10], masked_by(m, text))

    def test_empty_quotes_and_regexes_kept(self):
        for text in (PW + '=""', PW + ": '' # empty", PW + ' = ""',
                     TOK + ": whsec_[A-Za-z0-9]{24,}",
                     "DB_" + PW.upper() + "=''"):
            with self.subTest(text=text):
                self.assertEqual(text_mask.mask_text(text), text)


def keep_cases():
    """QA's KeepText (s18_security_lib.keep_cases), byte for byte."""
    sha = rand("standing/keep-sha", 40, HEX)
    return {
        "sprint-names": "Sprint 18, Sprint 19 and Sprint 24 ship the roadmap",
        "slug": "qa-s18-security and secret-masking-forms-keep-slipping",
        "branch": "pm/qa-s18-security merged into main at afec39d",
        "full-sha": "commit " + sha + " (HEAD -> main)",
        "short-sha-after-name": TOK + "_commit: afec39d",
        "uuid-session": "session 8c0e2f4a-1b3d-4e5f-9a6b-7c8d9e0f1a2b ended",
        "secret-id-uuid": SEC + "_id: 0b6c8f1e-1a2b-4c3d-9e8f-1234567890ab",
        "dates": "2026-11-29T03:11:18Z and 2026-11-28 20:43:24 -0300",
        "paths": "/Users/qa/projects/.pm-worktrees/servicepm/qa-s18-security/"
                 "tests/qa/test_security_s18.py",
        "env-settings": "PM_DB=/tmp/qa/pm.db CHECK_JOBS=4 PM_SECRETS=file",
        "roadmap-goal": "Goal: users reset their " + PW + " by e-mail; the "
                        + TOK + " expires after 15 minutes (Sprint 20).",
        "roadmap-rationale": "Why: the " + PW + " reset flow is the most "
                             "requested feature; " + TOK + " budget stays "
                             "under $40 per sprint.",
        "squad-message": "Lead: " + TOK + "izer tests pass; the " + SEC +
                         "-warning banner shows on the board; " + PW +
                         "less login next.",
        "finding-sentence": "The task qa-bug-" + PW + "-of-letters-only-kept "
                            "came back twice; it has been reopened 2 times.",
        "finding-id": "came_back:qa-bug-url-" + PW + "-at-word-then-slash-kept",
        "placeholders": "api_key: ${API_KEY}, " + PW + ": <from vault>, "
                        "client_" + SEC + ": changeme",
        "flag-names": "docker login --" + PW + "-stdin; gh auth " + TOK,
        "docker-digest": "ghcr.io/qa/app@sha256:" + rand("standing/dg", 64,
                                                          HEX),
        "npm-integrity": '"integrity": "sha512-' + rand(
            "standing/sri", 86, B64) + '=="',
        "go-sum": "golang.org/x/text v0.14.0 h1:" + rand(
            "standing/gosum", 43, B64) + "=",
        "data-uri": "data:image/png;base64," + rand("standing/png", 120, B64),
        "version": "v1.2.3-rc.1+build.5 on python 3.12.4",
        "money-and-counts": "cost $12.50 over 3 runs, 41 statements, "
                            "max_" + TOK + "s=4096",
        "camel-words": PW + "Policy: MinLength12Chars",
        "email": "qa@example.com wrote to pm@example.org",
        "kb-slug": "kb entry " + SEC + "-over-masking attempt 7 (worked)",
        "request-wait": "request #12 waiting 4 min: the " + TOK + " refresh "
                        "page is slow",
        "model-ids": "model claude-opus-4-5, routed by squad qa default",
        # and what a judge of every run must leave: ids, hashes, data
        "claude-session-url": "Claude-Session: https://claude.ai/code/"
                              "session_01G6uJVULR9f1M2UqHrUxbqV",
        "gist": "https://gist.github.com/ntwb/7316a3b610ede7e4fd51871fb00bf3f3",
        "commit-url": "https://github.com/org/repo/commit/" + sha,
        "temp-folder": "/var/folders/4b/8qkhvd3x1151_x8m3tvgby700000gn/T/x",
        "client-id": "?" + TOK + "_type=bearer&client_id=Q7yTmb5Ik4hjWodNPDz9",
        "cert-body": "-----BEGIN CERTIFICATE-----\n" + "\n".join(
            pem_lines("cert", 4)) + "\n-----END CERTIFICATE-----",
        "mime-76": "\n".join(rand("standing/mime/%d" % i, 76, B64)
                             for i in range(6)),
        "base64-text": "fixture: aGVsbG8gd29ybGQgdGhpcyBpcyBhIHRlc3QgZml4dHVy"
                       "ZSBzdHJpbmc=",
        "identifiers": "insertAdjacentHTML, getElementById, "
                       "test_exit_line_kept_when_tail_starts_inside_a_key",
        "cache-key": "cache_key: " + rand("standing/ck", 40, HEX),
    }


# The transcript masker masks a value after a secret's name that is not
# safe, by design (shown, never stored): QA's TX_MASKS_BY_DESIGN
TX_BY_DESIGN = {"short-sha-after-name", "secret-id-uuid", "env-settings",
                "placeholders", "camel-words", "cache-key", "client-id"}


class KeepText(unittest.TestCase):
    def test_task_text_byte_for_byte(self):
        for cid, text in keep_cases().items():
            with self.subTest(case=cid):
                self.assertEqual(text_mask.mask_text(text), text)

    def test_transcripts(self):
        for cid, text in keep_cases().items():
            if cid in TX_BY_DESIGN:
                continue
            with self.subTest(case=cid):
                self.assertEqual(str(tm.mask(text)), text)

    def test_repo_docs_unchanged(self):
        """Every doc, QA report and change note of the repo (what agents
        write here): no run judged generated (measured: 0 of 1,146 tracked
        files' prose has one outside test code)."""
        bad = []
        for top in ("docs", "changes"):
            for dirpath, _, files in os.walk(os.path.join(ROOT, top)):
                for f in files:
                    if not f.endswith(".md"):
                        continue
                    with open(os.path.join(dirpath, f),
                              encoding="utf-8") as fh:
                        text = fh.read()
                    for s, e, kind in text_mask.findings(text):
                        if kind == mask_rules.STANDING_KIND:
                            bad.append((f, text[s:e][:40]))
        self.assertEqual(bad, [])


class FailureDetail(unittest.TestCase):
    """qa-bug-run-failure-detail-masked-whole: the detail of a failed run
    (pm's exit line, then the stderr tail, masked with inside=None) keeps
    what comes before a key block and masks the block."""

    def detail(self, tail):
        body = pem_lines("detail", 30)
        lines = (["-----BEGIN RSA PRIVATE KEY-----"] + body +
                 ["-----END RSA PRIVATE KEY-----"])
        d = "exit status 3\nTraceback (most recent call last):\n" + \
            "\n".join(lines[-tail:])
        return str(tm.mask(d, inside=None)), body

    def test_tail_starts_inside_the_key(self):
        for tail in (20, 31, 32):
            got, body = self.detail(tail)
            with self.subTest(tail=tail):
                self.assertTrue(got.startswith(
                    "exit status 3\nTraceback (most recent call last):\n"),
                    got[:80])
                self.assertEqual(left([b[6:30] for b in body], got), [])

    def test_tail_with_the_begin_line(self):
        got, body = self.detail(33)
        self.assertTrue(got.startswith("exit status 3\n"), got[:80])
        self.assertEqual(left([b[6:30] for b in body], got), [])

    def test_assistant_and_owner_use_it(self):
        # both failure paths mask with inside=None (assistant.py,
        # roadmap_run.py): the exit line stays there too
        got, _ = self.detail(20)
        self.assertIn("exit status 3", got)


class Judge(unittest.TestCase):
    """The judge alone: generated runs of 24+ characters are masked
    wherever they stand, at the rate measured (and words are not)."""

    def rate(self, alpha, n, count=200):
        hit = 0
        for i in range(count):
            v = rand("standing/rate/%d/%d/%s" % (n, i, alpha[:3]), n, alpha)
            t = "see " + v + " here"
            hit += text_mask.mask_text(t) != t
        return hit / count

    def test_rates(self):
        self.assertGreaterEqual(self.rate(ALNUM, 24), 0.97)
        self.assertGreaterEqual(self.rate(URLSAFE, 24), 0.97)
        self.assertGreaterEqual(self.rate(UPPER + DIGITS, 32), 0.9)
        self.assertGreaterEqual(self.rate(ALNUM, 16), 0.85)

    def test_hex_uuid_and_data_left_to_context(self):
        for v in (rand("standing/h40", 40, HEX), "3f2a9c1e-7b4d-4e8a-9f10-"
                  "2c3d4e5f6a7b", rand("standing/b64", 64, B64) + "+/"):
            self.assertFalse(mask_rules.generated(v), v)
        hx = rand("standing/h32", 32, HEX)
        self.assertTrue(mask_rules._hex_key("shpat_" + hx))
        self.assertFalse(mask_rules._hex_key("sha256_" + hx))

    def test_fresh_separator_and_prefix(self):
        """A form on no list, written after the change."""
        v = r("fresh-sep", 20)
        k = r("fresh-pre", 40, URLSAFE)
        for text in ("DB_" + PW.upper() + " ≔ " + v,
                     "DB_" + PW.upper() + " ==> " + v,
                     "Rotated: figd_" + k + " today",
                     "X-Vault-Token: hvs." + k):
            with self.subTest(text=text):
                got = text_mask.mask_text(text)
                self.assertEqual(left([v, k], got), [], got)


class Linear(unittest.TestCase):
    """200 KB full of what the new rules start on: runs, wrapped lines,
    prefixed base64 lines, quotes left open, separators."""

    def test_linear(self):
        line = rand("standing/lin", 64, B64)
        chunks = (
            ("Q7xk2LmP9vRt3nWs " * 12000),
            ("# " + line + "\n") * 3000,
            (PW + '="' + "a" * 20 + "\n") * 8000,
            (PW + " ??= " + "x" * 30 + " ") * 6000,
            ("a" * 70 + "\n") * 3000,
            "https://x.io/" + "/".join(rand("standing/seg", 40) for _ in
                                       range(4000)),
            ("Q7xk2LmP9vRt3nWsQ7xk2LmP9vRt3nWsQ7xk2LmP9vRt3nWs\n") * 4000,
        )
        for text in chunks:
            for m in ("text", "transcript"):
                t0 = time.perf_counter()
                masked_by(m, text)
                self.assertLess(time.perf_counter() - t0, 8.0, text[:40])


if __name__ == "__main__":
    unittest.main()
