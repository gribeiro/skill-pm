"""QA Sprint 13, security (qa-s13-security): re-test of the 7 Sprint 12
security bugs (fixed by mask-gaps-s12, merge a699f72) through the CLI, an
over-masking sweep of ordinary agent text, and an adversarial pass on the
rules the fix added:

1. the password-assignment rule (quoting, string-literal forms, escaped
   JSON, values with punctuation, name suffixes, single-dash flags,
   ``curl -u``, ``.netrc``, Unicode separators and names, line breaks);
2. the URL password rule (``/``, ``@``, ``#``, ``?``, ``]``, ``:`` in the
   password, an empty user, an e-mail as user, IPv6 hosts, ``%``
   encodings, schemes such as ``redis``, ``amqps``, ``jdbc:``);
3. the second look's invisible characters (control characters, more
   default-ignorables, visible look-alike blanks) and provider formats
   (``whsec_`` as base64, routable GitLab tokens);
4. the identifier checks: ``pm project rename`` and session ids (squad lead,
   request) with variants (an AWS key id lowercased and joined to other
   words, keys with spaces around, ordinary names accepted).

Over-masking: ordinary agent text (SHAs, UUIDs, ISO times,
``token_expires_at:``, prose, code, CLI help, URLs without credentials,
e-mails, paths) and every paragraph of this repo's QA reports and change
notes (docs/qa sprints 9-12, changes/*.md) must come back unchanged, in
process and through an agent's ``pm task add --detail``.

Fake keys are built at run time from fragments (scripts/qa/s11_secrets_lib.py,
scripts/qa/s13_security_lib.py), so no file holds a complete key. Every
``pm`` runs as ``bin/pm`` with a temp ``PM_DB``, ``PM_HOME`` and ``HOME``
and ``PM_AGENT`` set; the live board and the real DB are never touched.

Tests of the 7 bugs this module filed were expected failures naming the bug
(``xfail``); mask-gaps-s13 (merge 09c7b8d) fixed all 7 and qa-s14-tidy
removed the 101 markers, so they are plain tests now (``TEXT_BUGS`` and the
``BUG_*`` names stay as the record of which case was which bug). Cases the
product documents as out of reach (or QA judged not a bug, or the PM
decided are limits) are skipped with the reason (``LIMITS``), listed in the
report.

Run: python3 -m unittest discover -s tests/qa -t . -p test_security_s13.py
Report: docs/qa/sprint-13/security.md.
"""

import json
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))))
for _p in (ROOT, os.path.join(ROOT, "scripts", "qa"),
           os.path.join(ROOT, "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import s11_secrets_lib as s11  # noqa: E402
import s13_security_lib as lib  # noqa: E402
from pmtool import text_mask  # noqa: E402

# ------------------------------------------------------------ bug records
# All 7 fixed in mask-gaps-s13 (merge 09c7b8d); their tests pass on main
# 8606b5e and are no longer expected failures (qa-s14-tidy).

BUG_ESCAPED_JSON = "qa-bug-escaped-json-password-kept"
BUG_QUOTED_VALUE = "qa-bug-quoted-password-cut-at-punctuation"
BUG_NAME_FORMS = "qa-bug-password-name-suffix-and-flag-forms"
BUG_URL_FORMS = "qa-bug-url-password-hash-empty-user-ipv6"
BUG_CONTROL = "qa-bug-control-chars-split-key"
BUG_WHSEC_B64 = "qa-bug-whsec-base64-secret-partly-kept"
BUG_AKIA_JOINED = "qa-bug-aws-id-joined-in-identifier"

def _ids(bug, *cids):
    return {c: bug for c in cids}


# text case id -> bug it was (task text, pmtool.text_mask); record only
TEXT_BUGS = {}
TEXT_BUGS.update(_ids(BUG_ESCAPED_JSON, "quote-escaped-json",
                      "quote-escaped-json-spaced",
                      "quote-double-escaped-json", "quote-aws-secretstring"))
TEXT_BUGS.update(_ids(BUG_QUOTED_VALUE, "quote-triple-dq", "quote-triple-sq",
                      "quote-py-raw-prefix", "quote-py-bytes-prefix",
                      "quote-bash-ansi-c", "quote-paren-value",
                      "quote-csharp-verbatim", "punct-quoted-amp",
                      "punct-quoted-semicolon", "punct-quoted-comma",
                      "punct-quoted-pipe", "punct-quoted-paren",
                      "punct-quoted-lt", "punct-quoted-bracket",
                      "punct-quoted-brace", "punct-quoted-dquote-inside-sq",
                      "punct-quoted-space"))
TEXT_BUGS.update(_ids(BUG_NAME_FORMS, "name-password2",
                      "name-db-password-digit", "name-camel-suffix-value",
                      "name-camel-suffix-prod", "name-secret-string",
                      "name-token-value", "name-apikey-prod",
                      "name-api-dot-key", "name-storepass-flag",
                      "name-keypass-flag", "name-single-dash-password",
                      "flag-curl-user", "quote-kv-tab", "netrc"))
TEXT_BUGS.update(_ids(BUG_URL_FORMS, "url-pass-with-hash",
                      "url-pass-with-question", "url-pass-with-bracket",
                      "url-empty-user-redis", "url-empty-user-rediss",
                      "url-user-holds-at", "url-ipv6-host",
                      "url-ipv6-loopback"))
TEXT_BUGS.update(_ids(BUG_CONTROL, "invis-del", "invis-bel", "invis-esc",
                      "invis-c1-nel", "invis-c1-csi", "invis-c1-pad",
                      "invis-nul"))
TEXT_BUGS.update(_ids(BUG_WHSEC_B64, "whsec-base64"))

# The transcript masker's generic KEY=VALUE / JSON rules caught these even
# before the fix (it reads a value up to its closing quote); the rest failed
# there too until mask-gaps-s13. Record only.
TX_PASSES = {
    "quote-aws-secretstring", "punct-quoted-amp", "punct-quoted-semicolon",
    "punct-quoted-comma", "punct-quoted-pipe", "punct-quoted-paren",
    "punct-quoted-lt", "punct-quoted-bracket", "punct-quoted-brace",
    "name-password2", "name-db-password-digit", "name-camel-suffix-value",
    "name-camel-suffix-prod", "name-secret-string", "name-token-value",
    "name-apikey-prod", "name-api-dot-key"}
TX_BUGS = {k: v for k, v in TEXT_BUGS.items() if k not in TX_PASSES}

# case id -> why it is not a bug (documented limit or QA's judgement)
_DOC = "documented in docs/storage.md: "
LIMITS = {
    "quote-yaml-tag": "a YAML tag before the value (!!str): rare",
    "quote-go-struct": "a type between the name and '=' (Go, C#): code, "
                       "not config; rare for a literal secret",
    "punct-bare-amp-short-head": "an unquoted '&' ends a shell word; a real "
                                 ".env or shell line quotes such a value",
    "value-dotted": _DOC + "'not ... a dotted name' (noted in the report: "
                    "a random value with one '.' reads as a dotted name)",
    "value-starts-with-slash": _DOC + "'not a path' (a value starting "
                               "with '/', '.' or '~'); noted in the report",
    "value-starts-with-dot": _DOC + "'not a path'",
    "value-starts-with-tilde": _DOC + "'not a path'",
    "value-starts-with-percent": "mask_rules.placeholder: a '%'/'{' "
                                 "template (%APPDATA%, {name})",
    "value-starts-with-brace": "as value-starts-with-percent",
    "value-holds-example": _DOC + "'an example word such as changeme'",
    "value-holds-your": _DOC + "'an example word' (your-...)",
    "value-11-chars": _DOC + "'Random-looking: 12+ characters'",
    "value-diceware": _DOC + "'not ... a word' (lower-case words joined "
                      "by '-')",
    "name-dbpass-joined": _DOC + "'pass as a word of its own (DB_PASS, not "
                          "bypass)'",
    "name-auth-key": _DOC + "the '+ key' names are a fixed list; auth_key "
                     "is generic like auth= (noted in the report)",
    "name-session-key": "as name-auth-key",
    "name-bearer-name": "a 'bearer=' name: generic, like auth=",
    "name-line-sep-u2028": "a line separator between name and value: a "
                           "line break, as 'a YAML value on the next line'",
    "flag-sshpass": _DOC + "'mysql -pVALUE' (a bare -p flag)",
    "gh-secret-set": "--body: the flag's name holds no secret word",
    "crlf-between-name-and-sep": "a line break between the name and its "
                                 "separator: rare",
    "url-scheme-17-chars": "a scheme of 17+ letters with no '+': contrived",
    "invis-line-sep": "U+2028 is a line break: as key-split-newline",
    "invis-hair-space": _DOC + "'a key split by a visible blank'",
    "invis-object-replacement": "U+FFFC shows as a box: a visible split",
    "invis-replacement-char": "U+FFFD shows as a box: a visible split",
    "gldt-all-lower": "mask_rules TOKEN_KINDS: a lower-case-only gl*- "
                      "string is a slug by design (an upper-case letter or "
                      "digit in the first 20)",
}

CASES = {c["id"]: c for c in lib.text_cases()}

# Open bugs (expected failures), case id -> bug slug. keep-code-hash-call
# (``password_hash = bcrypt.hashpw(password.encode(), salt)``) is masked
# since round 8's "fix the causes" (edcc3c9); docs/masking-contract.md
# promises code that reads a secret kept. Found by qa-s19-tidy.
OPEN_TEXT_BUGS = {
    "keep-code-hash-call": "qa-bug-overmask-path-dotted-code-after-name",
}


def K(variant, tag):
    return s11.make(variant, "s13/" + tag)


# ------------------------------------------------------------ text masking

class TextMasking(unittest.TestCase):
    """Task text (pmtool.text_mask.mask_text): each attack case is masked
    (no probe left, also as a reader sees it: invisible marks and control
    characters removed, NFKC), each ordinary text is kept byte for byte."""


class TranscriptMasking(unittest.TestCase):
    """The transcript masker (pmtool.transcript_mask.mask) on the same
    attack cases (ordinary-text cases are not run: transcripts are masked
    on read and documented to over-mask more)."""


def _text_test(cid, masker):
    def test(self):
        c = CASES[cid]
        got, leaked, changed = lib.run_text_case(c, masker)
        if c["expect"] == "masked":
            self.assertEqual(leaked, [], "%s: secret left in %r" % (cid,
                                                                    got))
        else:
            self.assertFalse(changed, "%s: ordinary text changed to %r"
                             % (cid, got))
    test.__doc__ = "%s (%s)" % (cid, CASES[cid]["note"] or CASES[cid][
        "expect"])
    return test


for _cid in CASES:
    _name = "test_" + re.sub(r"[^a-z0-9]+", "_", _cid.lower())
    for _cls, _masker in ((TextMasking, "text"),
                          (TranscriptMasking, "transcript")):
        if _masker == "transcript" and CASES[_cid]["expect"] != "masked":
            continue
        _t = _text_test(_cid, _masker)
        _t.__name__ = _name
        if _cid in LIMITS:
            _t = unittest.skip("not a bug: " + LIMITS[_cid])(_t)
        elif _masker == "text" and _cid in OPEN_TEXT_BUGS:
            # expected failure: OPEN_TEXT_BUGS names the bug
            _t = unittest.expectedFailure(_t)
        setattr(_cls, _name, _t)
del _cls   # else the loader finds the class a second time under this name


class RepoSamples(unittest.TestCase):
    """Real agent-written text from this repo (QA reports of Sprints 9-12,
    change notes): no paragraph is changed by the task-text masker."""

    def test_samples_unchanged(self):
        chunks = lib.sample_chunks()
        self.assertGreater(len(chunks), 500, "too few samples read")
        changed = lib.changed_chunks()
        self.assertEqual([(lbl, after[:300]) for lbl, _, after in changed],
                         [])


# ------------------------------------------------------------ identifiers

class IdentifierChecks(unittest.TestCase):
    """text_mask.check_identifier and check_session_id (the checks behind
    pm project rename, squads.lead_session and requests.session_id) on
    variants, in process."""

    def check(self, fn, value, expect):
        try:
            fn("x", value)
            got = "accepted"
        except ValueError as e:
            got = "refused"
            self.assertNotIn(value.strip()[6:20], str(e), "echoed")
        self.assertEqual(got, expect, repr(value)[:60])

    def test_cases(self):
        for cid, value, expect in lib.identifier_cases():
            if cid in JOINED:
                continue
            for fn in (text_mask.check_identifier,
                       text_mask.check_session_id):
                with self.subTest(cid, fn=fn.__name__):
                    self.check(fn, value, expect)

    def test_aws_id_joined_to_other_words(self):
        # BUG_AKIA_JOINED (fixed, 09c7b8d): identifier_kinds uppercased a
        # lowercased id, but AWS_ID needed a word boundary on both sides:
        # '_', a letter or a digit next to it hid it (rotate_akia...,
        # xakia..., akia...2)
        bad = []
        for cid, value, expect in lib.identifier_cases():
            if cid not in JOINED:
                continue
            for fn in (text_mask.check_identifier,
                       text_mask.check_session_id):
                try:
                    fn("x", value)
                    bad.append((cid, fn.__name__))
                except ValueError:
                    pass
        self.assertEqual(bad, [])

    def test_session_id_shape(self):
        k, _ = K("sk-ant", "sess-shape")
        for v, ok in (("3f2a9c1e-7b4d-4e8a-9f10-2c3d4e5f6a7b", True),
                      ("s11sid", True), ("lead.1_a-b", True),
                      ("  " + k + "  ", False), (k + "\n", False),
                      ("a b", False), ("x" * 129, False), ("-x", False),
                      ("sess/../../etc", False), ("", True)):
            with self.subTest(v[:20]):
                try:
                    text_mask.check_session_id("lead_session", v)
                    got = True
                except ValueError as e:
                    got = False
                    self.assertNotIn(k[10:30], str(e))
                self.assertEqual(got, ok)


JOINED = {"akia-lower-underscore-prefix", "akia-lower-digit-suffix",
          "akia-lower-letter-prefix"}


# ------------------------------------------------------------ CLI world

W = None


def setUpModule():
    global W
    W = s11.World(prefix="qa-s13-sec-")
    try:
        W.make_repo()
        W.pm("project", "set", "--base", "main", "--test-cmd", "true")
        W.pm("squad", "add", "s13ls", "--scope", "ls/**")
        W.pm("-p", "s13-other", "task", "add", "o1", "Other")
    except BaseException:
        W.cleanup()
        W = None
        raise


def tearDownModule():
    if W is not None and not os.environ.get("QA_S13_KEEP"):
        W.cleanup()


def _dump_has(probes):
    """Where in the DB (rows, raw bytes) a probe is."""
    out = [lbl for lbl, t in W.sql_dump() if any(p in t for p in probes)]
    raw = W.db_bytes().decode("latin-1")
    if any(p in raw for p in probes):
        out.append("db-file")
    return out


_N = [0]


def plant(text, probes, how="detail"):
    """An agent's pm writes ``text``; where a probe survives (DB rows, the
    DB file, pm task show / comment list as a reader sees them)."""
    _N[0] += 1
    slug = "s13-p%d" % _N[0]
    if how == "detail":
        W.pm("task", "add", slug, "Plant %d" % _N[0], "--detail",
             "Output:\n" + text + "\nend")
        shown = W.pm("--json", "task", "show", slug)
    elif how == "notes":
        W.pm("task", "add", slug, "Plant %d" % _N[0])
        W.pm("task", "update", slug, "--notes", text)
        shown = W.pm("--json", "task", "show", slug)
    elif how == "comment-stdin":
        W.pm("task", "add", slug, "Plant %d" % _N[0])
        W.pm("comment", "add", slug, "-", "--author", "worker", stdin=text)
        shown = W.pm("--json", "comment", "list", slug)
    else:
        raise ValueError(how)
    found = _dump_has(probes)
    if lib.leaks(probes, shown):
        found.append("pm output")
    return found


class S12RetestCli(unittest.TestCase):
    """The 7 Sprint 12 bugs through the real path (an agent's pm, temp DB):
    each now passes."""

    def test_password_forms(self):
        # qa-bug-password-forms-not-masked: its own forms, three CLI paths
        P = lib.PASSWORD
        for i, tmpl in enumerate((
                "mysql --" + P + "=%s -h db", "mysql --" + P + " %s -h db",
                "DB_PASS=%s", "<" + P + ">%s</" + P + ">",
                "'" + P + "' => '%s'", P + " := \"%s\"", P + "=`%s`",
                P + ":     %s", "pass" + "phrase=%s", "signing_key=%s",
                "private-key=%s", "DB_" + P.upper() + "=%s",
                json.dumps({P: "%s"}))):
            v = lib.pw("cli-forms-%d" % i)
            how = ("detail", "notes", "comment-stdin")[i % 3]
            with self.subTest(tmpl[:30], how=how):
                self.assertEqual(plant(tmpl % v, [v], how), [])

    def test_password_forms_keep_guard(self):
        # the same bug's over-masking guard: kept as written
        P = lib.PASSWORD
        text = ("PM_DB=/tmp/x CHECK_JOBS=4\nReset the " + P + " flow.\n"
                "DB_" + P.upper() + "=${DB_" + P.upper() + "}")
        W.pm("task", "add", "s13-keep-guard", "Guard", "--detail", text)
        got = W.j("task", "show", "s13-keep-guard", record=False)["detail"]
        self.assertEqual(got, text)

    def test_invisible_marks(self):
        # qa-bug-invisible-marks-split-key: U+034F every 6th character,
        # one U+FE0F / U+3164 / U+0301 inside, in text, a branch, a sprint
        k, _ = K("sk-ant", "cli-cgj6")
        many = "".join(c + ("͏" if i % 6 == 5 else "")
                       for i, c in enumerate(k))
        self.assertEqual(plant(many, [k[40:56]]), [])
        for ch in ("️", "ㅤ", "́", "︀", "ﾠ"):
            k2, _ = K("sk-ant", "cli-invis-%04x" % ord(ch))
            with self.subTest("U+%04X" % ord(ch)):
                self.assertEqual(plant(lib.insert(k2, 20, ch),
                                       [k2[21:37]]), [])
        W.pm("task", "add", "s13-br-cgj", "Branch holder")
        g, _ = K("ghp", "cli-br-cgj")
        code, out, err = W.run(["task", "update", "s13-br-cgj", "--branch",
                                "pm/" + lib.insert(g, 10, "͏")])
        self.assertNotEqual(code, 0)
        self.assertEqual(_dump_has([g[10:24]]), [])
        p, _ = K("sk-proj", "cli-sp-vs16")
        code, _, _ = W.run(["sprint", "add", "Sprint " + lib.insert(
            p, 12, "️")])
        self.assertNotEqual(code, 0)
        self.assertEqual(_dump_has([p[12:28]]), [])

    def test_url_password_slash_and_at(self):
        # qa-bug-url-password-with-slash-or-at
        u = lib.pw("cli-url-slash", 20)
        self.assertEqual(plant("postgres://app:" + u[:10] + "/" + u[10:] +
                               "@db.example.com/app", [u[:10], u[10:]]), [])
        a = lib.pw("cli-url-at", 20)
        self.assertEqual(plant("mongodb+srv://app:" + a[:10] + "@" + a[10:] +
                               "@cluster.example.net/db", [a[:10], a[10:]],
                               "notes"), [])

    def test_provider_formats(self):
        # qa-bug-provider-formats-whsec-gldt
        for pre, n, alpha in (("wh" + "sec_", 32, s11.ALNUM),
                              ("gl" + "dt-", 20, s11.URLSAFE),
                              ("glr" + "t-", 20, s11.URLSAFE)):
            s = s11.rand("s13/cli-" + pre, n, alpha)
            with self.subTest(pre):
                self.assertEqual(plant(pre + s, [s]), [])

    def test_overmask_values_kept(self):
        # qa-bug-overmask-values-after-secret-names: kept as written
        sha = s11.rand("s13/cli-sha", 40, lib.HEX)[:12]
        T, S = lib.TOKEN, lib.SECRET
        text = (T + "_expires_at: 2026-11-27T10:37:22Z\nfix " + T +
                "-refresh: " + sha + "\n" + S +
                "_id: 3f2a9c1e-7b4d-4e8a-9f10-2c3d4e5f6a7b")
        W.pm("task", "add", "s13-overmask", "Overmask", "--detail", text)
        got = W.j("task", "show", "s13-overmask", record=False)["detail"]
        self.assertEqual(got, text)
        code, _, err = W.run(["sprint", "add",
                              "Sprint " + T + ": 2026-11-27T10:00Z"])
        self.assertEqual(code, 0, err[-300:])

    def _rename_refused(self, new, extra):
        code, out, err = W.run(["project", "rename", "s13-other", new] +
                               extra)
        self.assertNotEqual(code, 0, out[-300:])
        self.assertIn("looks like it contains a secret", err)
        self.assertNotIn(new[4:], out + err, "the refusal echoed the name")
        self.assertEqual(_dump_has([new[4:]]), [])
        names = [p["name"] for p in W.j("project", "list",
                                        record=False)["projects"]]
        self.assertIn("s13-other", names)

    def test_project_rename_refused(self):
        # qa-bug-project-rename-skips-secret-check
        k = K("akia", "cli-rename")[0].lower()
        self._rename_refused(k, ["--db-only", "--force"])
        self._rename_refused(k, ["--force"])
        self._rename_refused(k, ["--dry-run"])

    def test_lead_session(self):
        # qa-bug-squad-lead-session-unchecked
        k, pr = K("sk-ant", "cli-lead")
        code, out, err = W.run(["squad", "update", "s13ls",
                                "--lead-session", k])
        self.assertNotEqual(code, 0)
        self.assertEqual(_dump_has(pr), [])
        self.assertFalse(lib.leaks(pr, out + err), "echoed")
        uuid = "3f2a9c1e-7b4d-4e8a-9f10-2c3d4e5f6a7b"
        W.pm("squad", "update", "s13ls", "--lead-session", uuid)
        self.assertIn(uuid, W.pm("--json", "squad", "show", "s13ls"))
        W.pm("squad", "update", "s13ls", "--clear-lead")


class IdentifierVariantsCli(unittest.TestCase):
    """The new identifier checks through pm, with variants."""

    def test_rename_variants_refused(self):
        for tag, new in (
                ("ghp-lower", K("ghp", "cli-rn-ghp")[0].lower()),
                ("akia-dash", "team-" + K("akia", "cli-rn-dash")[0].lower()),
                ("akia-dot", "team." + K("akia", "cli-rn-dot")[0].lower()),
                ("sk-proj-lower", K("sk-proj", "cli-rn-proj")[0].lower())):
            with self.subTest(tag):
                code, out, err = W.run(["project", "rename", "s13-other",
                                        new, "--db-only", "--force"])
                self.assertNotEqual(code, 0, out[-200:])
                self.assertEqual(_dump_has([new[-14:]]), [])

    def test_lead_session_variants_refused(self):
        a = K("akia", "cli-ls-akia")[0].lower()
        g = K("ghp", "cli-ls-ghp")[0]
        w = "wh" + "sec_" + s11.rand("s13/cli-ls-whsec", 32)
        for tag, v in (("akia-lower", a), ("spaces", "  " + g + "  "),
                       ("whsec", w), ("dot-at-the-end", g + ".")):
            with self.subTest(tag):
                code, out, err = W.run(["squad", "update", "s13ls",
                                        "--lead-session", v])
                self.assertNotEqual(code, 0)
                self.assertEqual(_dump_has([v.strip()[-14:]]), [])

    def test_ordinary_names_accepted(self):
        for argv in (
                ["squad", "update", "s13ls", "--lead-session",
                 "3f2a9c1e-7b4d-4e8a-9f10-2c3d4e5f6a7b"],
                ["squad", "update", "s13ls", "--lead-session",
                 "lead-2026-11-27.1"],
                ["squad", "update", "s13ls", "--clear-lead"],
                ["task", "add", "fix-" + lib.TOKEN + "-expires-at-2026", "x"],
                ["task", "add", "s13-ok", "x", "--label",
                 lib.SECRET + "-scanning"],
                ["sprint", "add", "Sprint 13 (" + lib.PASSWORD + " reset)"]):
            with self.subTest(argv[:3]):
                code, _, err = W.run(argv)
                self.assertEqual(code, 0, err[-300:])
        W.pm("-p", "s13-ok-src", "task", "add", "o2", "Other 2")
        code, _, err = W.run(["project", "rename", "s13-ok-src",
                              lib.SECRET + "-scanning-2026", "--db-only",
                              "--force"])
        self.assertEqual(code, 0, err[-300:])

    # BUG_AKIA_JOINED (fixed, 09c7b8d) in the next three tests.
    def test_rename_to_joined_aws_id(self):
        # its own project: once accepted, the rename really happens
        W.pm("-p", "s13-joined-src", "task", "add", "o3", "Other 3")
        new = "team_" + K("akia", "cli-rn-joined")[0].lower()
        W.run(["project", "rename", "s13-joined-src", new, "--db-only",
               "--force"])
        self.assertEqual(_dump_has([new[9:]]), [])

    def test_slug_and_label_joined_aws_id(self):
        k = K("akia", "cli-sl-joined")[0].lower()
        W.run(["task", "add", "x" + k, "Joined slug"])
        W.run(["task", "add", "s13-jl", "Joined label", "--label",
               "key_" + k])
        self.assertEqual(_dump_has([k[4:]]), [])

    def test_lead_session_joined_aws_id(self):
        v = "sess_" + K("akia", "cli-ls-joined")[0].lower()
        W.run(["squad", "update", "s13ls", "--lead-session", v])
        try:
            self.assertEqual(_dump_has([v[9:]]), [])
        finally:
            W.run(["squad", "update", "s13ls", "--clear-lead"])


class NewBugsCli(unittest.TestCase):
    """One case per Sprint 13 bug (all fixed, 09c7b8d) through an agent's pm
    (the DB and pm output)."""

    def _case(self, cid, how="detail"):
        c = lib.CASES_BY_ID()[cid]
        self.assertEqual(plant(c["text"], c["probes"], how), [], cid)


for _cid, _bug, _how in (
        ("quote-aws-secretstring", BUG_ESCAPED_JSON, "detail"),
        ("quote-escaped-json", BUG_ESCAPED_JSON, "comment-stdin"),
        ("punct-quoted-amp", BUG_QUOTED_VALUE, "detail"),
        ("quote-triple-dq", BUG_QUOTED_VALUE, "notes"),
        ("name-password2", BUG_NAME_FORMS, "detail"),
        ("netrc", BUG_NAME_FORMS, "comment-stdin"),
        ("url-empty-user-redis", BUG_URL_FORMS, "detail"),
        ("url-pass-with-hash", BUG_URL_FORMS, "notes"),
        ("url-ipv6-host", BUG_URL_FORMS, "detail"),
        ("invis-del", BUG_CONTROL, "detail"),
        ("invis-esc", BUG_CONTROL, "notes"),
        ("whsec-base64", BUG_WHSEC_B64, "detail"),
        # controls: forms that pass
        ("url-pass-slash-and-at", None, "detail"),
        ("url-jdbc-query", None, "notes"),
        ("name-pass-phrase", None, "detail"),
        ("heredoc-yaml", None, "comment-stdin"),
        ("invis-tag-a", None, "detail")):
    def _t(self, _c=_cid, _h=_how):
        self._case(_c, _h)
    _t.__name__ = "test_" + re.sub(r"[^a-z0-9]+", "_", _cid) + "_" + \
        _how.replace("-", "_")
    setattr(NewBugsCli, _t.__name__, _t)   # _bug: the record only


class ControlCharsComment(unittest.TestCase):
    """pm comment add refuses a body holding control characters (so the
    control-character split only reaches task text, not comments)."""

    def test_comment_refuses_control_chars(self):
        W.pm("task", "add", "s13-cc", "Control holder")
        for name in ("invis-del", "invis-nul", "invis-esc"):
            c = lib.CASES_BY_ID()[name]
            with self.subTest(name):
                code, _, err = W.run(["comment", "add", "s13-cc", "-",
                                      "--author", "worker"], stdin=c["text"])
                self.assertNotEqual(code, 0)
                self.assertIn("control characters", err)
                self.assertEqual(_dump_has(c["probes"]), [])


class OverMaskCli(unittest.TestCase):
    """Ordinary agent text through pm task add --detail comes back as
    written (masking is at write time: an over-mask loses the text)."""

    def _roundtrip(self, slug, text):
        W.pm("task", "add", slug, "Keep " + slug, "--detail", text)
        return W.j("task", "show", slug, record=False)["detail"]

    def test_keep_cases(self):
        # The open over-mask bugs are their own expected failures
        # (TextMasking, OPEN_TEXT_BUGS); the rest must come back whole.
        keeps = [c for c in lib.text_cases() if c["expect"] == "kept"
                 and c["id"] not in OPEN_TEXT_BUGS]
        self.assertGreater(len(keeps), 70)
        text = "\n\n".join(c["text"] for c in keeps)
        got = self._roundtrip("s13-keep-all", text)
        if got != text:
            bad = [c["id"] for c in keeps if c["text"] not in got]
            self.fail("changed: %s" % bad)

    def test_change_notes_and_reports(self):
        chunks = lib.sample_chunks()
        batch, n, bad = [], 0, []
        for i, (label, t) in enumerate(chunks + [("", "")]):
            if t:
                batch.append(t)
            if sum(len(b) for b in batch) > 12000 or (not t and batch):
                n += 1
                text = "\n\n".join(batch)
                got = self._roundtrip("s13-docs-%d" % n, text)
                if got != text:
                    bad += [b[:200] for b in batch if b not in got]
                batch = []
        self.assertGreater(n, 20)
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
