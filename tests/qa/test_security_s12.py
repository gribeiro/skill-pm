"""QA Sprint 12, security (qa-s12-security): the board write token and the
new masking rules, adversarial.

Verifies mask-gaps-s11 (13 sub-tasks) and mask-gaps-s11-b (doctor --fix
bytes, agent text through the board API, template files, prefs, wrapped
base64, event data keys) on main, then attacks:

1. the board write token (``X-PM-Token``): every write route of the route
   table without / with a wrong, empty, truncated, stale or other server's
   token; header name and value variants, duplicates; the token in the
   query, a cookie or the body; method overrides, OPTIONS/PATCH/TRACE/HEAD;
   Origin and Host tricks; cross-site "simple" requests; whether any GET
   route, error, static file, log line, event, DB byte, file under the pm
   home, or ``pm serve --ensure/--status`` output holds the token; CORS and
   framing headers; per-connection reuse; randomness and reuse across
   servers and restarts;
2. the new masking rules: separators, quoting and key names of password
   assignments, invisible and look-alike characters, encodings, splits,
   URL passwords, AWS, provider formats, PEM lines (task text and the
   transcript masker, in-process), the identifier refusal through every
   CLI write and update path and through the board API (with the token),
   and over-masking / over-refusal of ordinary text.

Fake keys are built at run time from fragments (scripts/qa/s11_secrets_lib.py
and scripts/qa/s12_security_lib.py), so no file holds a complete key. Every
``pm`` runs as ``bin/pm`` with a temp ``PM_DB``, ``PM_HOME`` and ``HOME``;
servers are ``pm serve --port 0`` under that env. The live board (port
8765) and the real DB are never touched.

The 7 bugs this module found (59 tests, once expected failures) were
fixed by mask-gaps-s12 (merge a699f72 on main); QA of Sprint 13
(qa-s13-security) removed every expectedFailure and saw each test pass as
a plain test on main 3040580 (``FIXED`` keeps the record: test or case
id -> bug). Cases the product documents as out of reach (or QA judged not
a bug) are skipped with the reason (``LIMITS``), listed in the report.
Sprint 13's adversarial pass on the new rules is tests/qa/test_security_s13.py.

Run: python3 -m unittest discover -s tests/qa -t . -p test_security_s12.py
Report: docs/qa/sprint-12/security.md (re-test: docs/qa/sprint-13/security.md).
"""

import json
import os
import re
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))))
for _p in (ROOT, os.path.join(ROOT, "scripts", "qa"),
           os.path.join(ROOT, "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import s11_secrets_lib as s11  # noqa: E402
import s12_security_lib as lib  # noqa: E402
from pmtool import routes, server as pm_server  # noqa: E402

# ------------------------------------------------------------ bug records
#
# All fixed by mask-gaps-s12 (a699f72); the tests below are plain tests.

BUG_PASSWORD_FORMS = "qa-bug-password-forms-not-masked"
BUG_INVISIBLE = "qa-bug-invisible-marks-split-key"
BUG_URL_PASSWORD = "qa-bug-url-password-with-slash-or-at"
BUG_PROVIDERS = "qa-bug-provider-formats-whsec-gldt"
BUG_OVERMASK = "qa-bug-overmask-values-after-secret-names"
BUG_RENAME = "qa-bug-project-rename-skips-secret-check"
BUG_LEAD_SESSION = "qa-bug-squad-lead-session-unchecked"

FIX_COMMIT = "a699f72"   # Merge pm/mask-gaps-s12
FIXED = {}   # test name -> the bug it once failed for (record only)


def fixed(bug):
    """Records that a test failed for ``bug`` in Sprint 12 (fixed in
    FIX_COMMIT); the test runs as a plain test."""
    def wrap(fn):
        FIXED[fn.__name__] = bug
        return fn
    return wrap

# text case id -> bug (task text, pmtool.text_mask), all fixed in a699f72
TEXT_BUGS = {
    "assign-fat-arrow": BUG_PASSWORD_FORMS,
    "assign-fat-arrow-bare": BUG_PASSWORD_FORMS,
    "assign-walrus": BUG_PASSWORD_FORMS,
    "assign-backticks": BUG_PASSWORD_FORMS,
    "assign-yaml-5-spaces": BUG_PASSWORD_FORMS,
    "assign-xml": BUG_PASSWORD_FORMS,
    "assign-cli-flag": BUG_PASSWORD_FORMS,
    "assign-cli-flag-space": BUG_PASSWORD_FORMS,
    "name-pass": BUG_PASSWORD_FORMS,
    "name-passphrase": BUG_PASSWORD_FORMS,
    "name-private-key": BUG_PASSWORD_FORMS,
    "name-signing_key": BUG_PASSWORD_FORMS,
    "name-encryption_key": BUG_PASSWORD_FORMS,
    "name-master_key": BUG_PASSWORD_FORMS,
    "invis-combining-acute": BUG_INVISIBLE,
    "invis-cgj": BUG_INVISIBLE,
    "invis-vs16": BUG_INVISIBLE,
    "invis-vs1": BUG_INVISIBLE,
    "invis-hangul-filler": BUG_INVISIBLE,
    "invis-halfwidth-hangul-filler": BUG_INVISIBLE,
    "invis-cgj-every-6": BUG_INVISIBLE,
    "url-pass-with-slash": BUG_URL_PASSWORD,
    "url-pass-with-at": BUG_URL_PASSWORD,
    "stripe-webhook": BUG_PROVIDERS,
    "gitlab-deploy": BUG_PROVIDERS,
    "gitlab-runner": BUG_PROVIDERS,
    "keep-timestamp-after-token-name": BUG_OVERMASK,
    "keep-sha-after-token-name": BUG_OVERMASK,
    "keep-uuid-after-secret-name": BUG_OVERMASK,
}
# transcript masker: the same bugs where it misses them too (its generic
# KEY=VALUE rules catch some forms task text misses)
TX_BUGS = {k: v for k, v in TEXT_BUGS.items()
           if not k.startswith("keep-") and k not in (
               "assign-backticks", "assign-yaml-5-spaces", "assign-cli-flag",
               "name-private-key", "name-signing_key", "name-encryption_key",
               "name-master_key")}

# case id -> why it is not a bug (documented limit or QA's judgement)
LIMITS = {
    "invis-nbsp": "a visible (no-break) space splits the key into two "
                  "words, like an ordinary space",
    "invis-narrow-nbsp": "a visible space, as invis-nbsp",
    "invis-ideographic-space": "a visible space, as invis-nbsp",
    "invis-braille-blank": "renders as a space-wide blank, as invis-nbsp",
    "ghp-uppercase-prefix": "GHP_ is not a valid GitHub token prefix",
    "html-entity-in-key": "HTML-escaped text stays escaped (accepted in "
                          "Sprint 11, NotKeys.test_html_escaped_stays_"
                          "escaped)",
    "key-split-newline": "the second half of a wrapped key has no prefix "
                         "and no context (the first half is masked)",
    "key-split-crlf": "as key-split-newline",
    "aws-secret-alone-unnamed": "40 base64 characters with no name and no "
                                "key id near: documented as out of reach "
                                "(pmtool/mask_rules.py)",
    "pem-one-line-alone": "one PEM body line alone: the rule needs two "
                          "(documented)",
    "pem-two-lines-quoted": "key lines inside a quoted string literal with "
                            "\\n escapes: rare; noted in the report",
    "glpat-short-19": "real GitLab tokens have 20 characters after glpat-",
    "name-auth": "a bare 'auth=' name is too generic to mask (over-masking)",
    "name-pin": "a bare 'pin=' name is too generic to mask",
    "name-session_cookie": "cookie names are open-ended; noted in the "
                           "report",
    "assign-yaml-next-line": "a YAML value on the next line: rare for "
                             "secrets; noted in the report",
    "assign-yaml-block": "a YAML block scalar: as assign-yaml-next-line",
    "assign-cli-short": "mysql -pVALUE: a bare -p flag is too generic",
    "url-pass-no-scheme": "user:pass@host with no scheme also matches "
                          "e-mail-like text; noted in the report",
}

CASES = {c["id"]: c for c in lib.text_cases()}

# Open bugs (expected failures), case id -> bug slug.
# keep-camel-word-value (``passwordPolicy: MinLength12Chars`` style) was
# masked since mask-gaps-s13 (09c7b8d): qa-bug-overmask-word-value-after-
# meta-name, fixed in mask-gaps-s14 (becb438, merged 72e8d7a); its marker
# was removed by qa-s15-tidy (docs/qa/sprint-15/tidy.md).
# keep-path (``token_file=/run/secrets/db.txt``) and keep-module-path
# (``secret_backend: pmtool.secrets.FileStore``) are masked since round
# 8's "fix the causes" (edcc3c9): a path or dotted name holding a secret
# word after a describing name (docs/masking-contract.md promises both
# kept). Found by qa-s19-tidy.
OPEN_TEXT_BUGS = {
    "keep-path": "qa-bug-overmask-path-dotted-code-after-name",
    "keep-module-path": "qa-bug-overmask-path-dotted-code-after-name",
}


# ------------------------------------------------------------ text masking

class TextMasking(unittest.TestCase):
    """Task text (pmtool.text_mask.mask_text): each attack case is masked
    (no probe left, also as a reader sees it: invisible marks removed,
    NFKC), each ordinary text is kept byte for byte."""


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
    for _cls, _masker, _bugs in ((TextMasking, "text", TEXT_BUGS),
                                 (TranscriptMasking, "transcript", TX_BUGS)):
        if _masker == "transcript" and CASES[_cid]["expect"] != "masked":
            continue
        _t = _text_test(_cid, _masker)
        if _cid in LIMITS:
            _t = unittest.skip("not a bug: " + LIMITS[_cid])(_t)
        elif _cid in _bugs:
            _t = fixed(_bugs[_cid])(_t)
        if _masker == "text" and _cid in OPEN_TEXT_BUGS:
            # expected failure: OPEN_TEXT_BUGS names the bug
            _t = unittest.expectedFailure(_t)
        setattr(_cls, _name, _t)
del _cls   # else the loader finds the class a second time under this name


# ------------------------------------------------------------ CLI world

IW = None    # identifier world (CLI and board API with the token)


def setUpModule():
    global IW
    IW = s11.World(prefix="qa-s12-sec-")
    try:
        lib.build_board_world(IW)
    except BaseException:
        IW.cleanup()
        IW = None
        raise


def tearDownModule():
    if IW is not None and not os.environ.get("QA_S12_KEEP"):
        IW.cleanup()


def K(variant, tag):
    return s11.make(variant, "s12/" + tag)


def _dump_has(w, probes):
    """Where in the DB (rows, raw bytes) a probe is."""
    out = [lbl for lbl, t in w.sql_dump() if any(p in t for p in probes)]
    raw = w.db_bytes().decode("latin-1")
    if any(p in raw for p in probes):
        out.append("db-file")
    return out


class Identifiers(unittest.TestCase):
    """Identifiers written or renamed after creation by an agent (PM_AGENT
    set, no TTY): a secret is refused (non-zero exit, nothing stored)."""

    def refused(self, argv, probes, echo_ok=False):
        """``echo_ok``: the refusal is an ordinary validation error that
        fires before the secret check (unknown sprint, bad pref key, unknown
        view key) and repeats the caller's own input on stderr; nothing is
        stored (noted in the report, not a bug)."""
        code, out, err = IW.run(argv)
        self.assertNotEqual(code, 0, "accepted: pm %s\n%s" % (
            " ".join(argv)[:200], out[-500:]))
        if not echo_ok:
            for p in probes:
                self.assertNotIn(p, out + err, "the refusal echoed the value")
        self.assertEqual(_dump_has(IW, probes), [], "stored")
        return err

    def test_branch_update_after_creation(self):
        IW.pm("task", "add", "s12-br1", "Branch holder")
        k, pr = K("ghp", "br-upd")
        err = self.refused(["task", "update", "s12-br1", "--branch",
                            "pm/s12-" + k], pr)
        self.assertIn("looks like it contains a secret", err)

    def test_branch_move(self):
        IW.pm("task", "add", "s12-br2", "Branch holder 2")
        k, pr = K("github-pat", "br-mv")
        self.refused(["task", "move", "s12-br2", "in_progress", "--branch",
                      "pm/" + k], pr)

    def test_branch_zero_width_inside(self):
        IW.pm("task", "add", "s12-br3", "Branch holder 3")
        k, pr = K("ghp", "br-zw")
        self.refused(["task", "update", "s12-br3", "--branch",
                      "pm/" + lib.insert(k, 10, "⁠")], pr)

    @fixed(BUG_INVISIBLE)
    def test_branch_cgj_inside(self):
        IW.pm("task", "add", "s12-br4", "Branch holder 4")
        k, pr = K("ghp", "br-cgj")
        self.refused(["task", "update", "s12-br4", "--branch",
                      "pm/" + lib.insert(k, 10, "͏")],
                     [k[10:24]])

    def test_add_label_after_creation(self):
        IW.pm("task", "add", "s12-lb1", "Label holder")
        k = K("akia", "lb-add")[0].lower()
        self.refused(["task", "update", "s12-lb1", "--add-label", k],
                     [k[4:]])

    def test_labels_list_after_creation(self):
        IW.pm("task", "add", "s12-lb2", "Label holder 2")
        k = K("akia", "lb-list")[0].lower()
        self.refused(["task", "update", "s12-lb2", "--labels", "ok," + k],
                     [k[4:]])

    def test_label_on_task_add(self):
        k = K("akia", "lb-new")[0].lower()
        self.refused(["task", "add", "s12-lb3", "x", "--label", k], [k[4:]])

    def test_slug_on_task_add(self):
        k = K("akia", "slug-new")[0].lower()
        self.refused(["task", "add", k, "x"], [k[4:]])

    def test_sprint_name_via_task_update(self):
        IW.pm("task", "add", "s12-sp1", "Sprint holder")
        k, pr = K("sk-proj", "sp-task")
        self.refused(["task", "update", "s12-sp1", "--sprint",
                      "Sprint " + k], pr, echo_ok=True)

    def test_sprint_name_on_task_add(self):
        k, pr = K("sk-proj", "sp-add-task")
        self.refused(["task", "add", "s12-sp2", "x", "--sprint",
                      "Sprint " + k], pr, echo_ok=True)

    def test_sprint_name_fullwidth(self):
        k, pr = K("sk-proj", "sp-fw")
        fw = "".join(chr(ord(c) + 0xFEE0) for c in k)
        self.refused(["sprint", "add", "Sprint " + fw],
                     [lib.visible(fw)[16:30]] + [fw[16:30]])

    @fixed(BUG_INVISIBLE)
    def test_sprint_name_cgj(self):
        k, pr = K("sk-proj", "sp-cgj")
        self.refused(["sprint", "add", "Sprint " + lib.insert(k, 12,
                                                              "͏")],
                     [k[12:28]])

    def test_squad_scope_update(self):
        IW.pm("squad", "add", "s12sq", "--scope", "web/**")
        k, pr = K("akia", "sq-upd")
        self.refused(["squad", "update", "s12sq", "--scope",
                      "keys/" + k + "/**"], pr)

    @unittest.skip("not a bug: --append-notes joins with a newline, so the "
                   "stored notes hold the key wrapped over two lines (as "
                   "key-split-newline); a deliberate split is out of reach "
                   "(pmtool/mask_rules.py, docs/storage.md)")
    def test_key_split_over_two_writes(self):
        # half a key per write: the stored field ends up holding the whole
        # key unless the stored result is masked, not just each write
        k, pr = K("sk-ant", "split-writes")
        IW.pm("task", "add", "s12-split", "Split holder")
        IW.pm("task", "update", "s12-split", "--notes", "key " + k[:14])
        IW.pm("task", "update", "s12-split", "--append-notes", k[14:])
        notes = IW.j("task", "show", "s12-split", record=False)["notes"]
        joined = re.sub(r"\s+", "", notes)
        self.assertFalse([p for p in pr if p in joined], repr(notes))

    @fixed(BUG_LEAD_SESSION)
    def test_squad_lead_session(self):
        # squads.lead_session is classified OPAQUE ("a Claude session id")
        # but pm squad update --lead-session takes any string from the
        # caller.
        IW.pm("squad", "add", "s12ls", "--scope", "ls/**")
        k, pr = K("sk-ant", "lead-session")
        IW.run(["squad", "update", "s12ls", "--lead-session", k])
        self.assertEqual(_dump_has(IW, pr), [])

    def test_milestone_target_is_a_date(self):
        k, pr = K("ghp", "ms-target")
        self.refused(["milestone", "add", "M target", "--target", k], pr,
                     echo_ok=True)

    def test_model_update_fields(self):
        IW.pm("model", "add", "s12-m2", "--provider", "openai-compatible",
              "--model-id", "m2")
        for tag, argv in (
                ("id", ["--model-id", "m-" + K("sk-proj", "m-id")[0]]),
                ("url", ["--base-url", "https://llm.example.com/v1?key=" +
                         K("aiza", "m-url")[0]]),
                ("opt", ["--option", "note=" + K("sk-ant", "m-opt")[0]]),
                ("optname", ["--option", K("akia", "m-optn")[0] + "=1"])):
            with self.subTest(tag):
                v = argv[1]
                self.refused(["model", "update", "s12-m2"] + argv,
                             [v[-14:-2]])

    def test_view_definition_nested_and_as_key(self):
        k, pr = K("ghp", "view-nested")
        self.refused(["view", "add", "nested", "--definition",
                      json.dumps({"labels": ["x", k]})], pr)
        k2, pr2 = K("ghp", "view-key")
        self.refused(["view", "add", "askey", "--definition",
                      json.dumps({k2: 1})], pr2, echo_ok=True)

    def test_project_base(self):
        k, pr = K("ghp", "base")
        self.refused(["project", "set", "--base", "pm/" + k], pr)

    def test_new_project_name(self):
        k = K("akia", "proj-new")[0].lower()
        self.refused(["-p", k, "task", "add", "x", "y"], [k[4:]])

    @fixed(BUG_RENAME)
    def test_project_rename_to_aws_id(self):
        IW.pm("-p", "s12-other", "task", "add", "o1", "Other")
        k = K("akia", "proj-rename")[0].lower()
        self.refused(["project", "rename", "s12-other", k, "--db-only",
                      "--force"], [k[4:]])

    def test_pref_key(self):
        k, pr = K("ghp", "pref-key")
        self.refused(["prefs", "set", "board." + k, "1"], pr, echo_ok=True)
        k2 = K("akia", "pref-key-lower")[0].lower()
        self.refused(["prefs", "set", "board." + k2, "1"], [k2[4:]])

    def test_pref_value_masked_through_bom(self):
        k, pr = K("sk-proj", "pref-bom")
        IW.run(["prefs", "set", "board.s12note", lib.insert(k, 14,
                                                            "﻿")])
        self.assertEqual(_dump_has(IW, [k[14:30]]), [])

    def test_triage_accept_derived_slug(self):
        k = K("akia", "triage-slug")[0].lower()
        tid = IW.j("triage", "add", k + " rotate", "--detail", "x")["id"]
        IW.run(["triage", "accept", str(tid)])
        slugs = [t["slug"] for t in IW.j("task", "list", "--all",
                                         record=False)["tasks"]]
        self.assertFalse([s for s in slugs if k[4:] in s], slugs)

    def test_milestone_name_masked(self):
        k, pr = K("sk-proj", "ms-name")
        IW.run(["milestone", "add", "M " + k])
        self.assertEqual(_dump_has(IW, pr), [])

    def test_template_desc_word_joiner_masked_on_read(self):
        tdir = os.path.join(IW.repo, ".pm", "templates", "tasks")
        os.makedirs(tdir, exist_ok=True)
        k, pr = K("ghp", "tpl-wj")
        IW.write(os.path.join(tdir, "s12-tpl.md"),
                 "---\ndescription: Leaky " + lib.insert(k, 9, "⁠") +
                 "\n---\n## Context\n\n" + K("pem-ec", "tpl-pem")[0] +
                 "\n\n## Done when\n\n- [[the check]]\n")
        out = IW.pm("--json", "template", "show", "s12-tpl")
        out += IW.pm("--json", "template", "list")
        self.assertEqual(lib.leaks([k[9:23]] + K("pem-ec", "tpl-pem")[1],
                                   out), [])

    def test_event_keys_masked_on_update(self):
        IW.pm("model", "add", "s12-m3", "--provider", "openai-compatible",
              "--model-id", "m3")
        k, pr = K("akia", "m3-optname")
        IW.run(["model", "update", "s12-m3", "--option", k + "=1"])
        self.assertEqual(_dump_has(IW, pr), [])

    def test_ordinary_identifiers_accepted(self):
        for argv in (
                ["task", "add", "rotate-aws-secret-access-key-2026", "x"],
                ["task", "add", "s12-ok1", "x", "--label",
                 "secret-scanning"],
                ["sprint", "add", "Sprint 12 (token: refresh)"],
                ["model", "add", "s12-hf", "--provider", "openai-compatible",
                 "--model-id", "Qwen/Qwen2.5-Coder-32B-Instruct-GPTQ-Int4",
                 "--base-url",
                 "https://llm.example.com/v1?api-version=2024-10-21"]):
            with self.subTest(argv[:3]):
                code, out, err = IW.run(argv)
                self.assertEqual(code, 0, err[-400:])
        IW.pm("task", "add", "s12-ok2", "x")
        code, _, err = IW.run(["task", "update", "s12-ok2", "--branch",
                               "pm/fix-password-reset-Q4x2026abc"])
        self.assertEqual(code, 0, err[-400:])

    @fixed(BUG_OVERMASK)
    def test_sprint_name_with_timestamp_accepted(self):
        code, _, err = IW.run(["sprint", "add",
                               "Sprint token: 2026-11-27T10:00Z"])
        self.assertEqual(code, 0, err[-400:])


class StoredThroughCli(unittest.TestCase):
    """One case per text bug through the real path: an agent's pm task add
    --detail, then the DB (rows and raw bytes) and pm task show --json."""

    def _plant(self, cid):
        c = CASES[cid]
        slug = "s12-cli-" + re.sub(r"[^a-z0-9]+", "-", cid.lower())[:30]
        IW.pm("task", "add", slug, "Stored " + cid, "--detail",
              "Output:\n" + c["text"] + "\nend")
        shown = IW.pm("--json", "task", "show", slug)
        found = _dump_has(IW, c["probes"]) + (
            ["pm task show"] if lib.leaks(c["probes"], shown) else [])
        self.assertEqual(found, [], cid)


for _cid, _bug in (("assign-cli-flag", BUG_PASSWORD_FORMS),
                   ("name-pass", BUG_PASSWORD_FORMS),
                   ("assign-xml", BUG_PASSWORD_FORMS),
                   ("invis-cgj-every-6", BUG_INVISIBLE),
                   ("url-pass-with-slash", BUG_URL_PASSWORD),
                   ("stripe-webhook", BUG_PROVIDERS),
                   ("assign-eq", None), ("invis-zwsp", None),
                   ("aws-dash-name", None), ("pem-two-lines-crlf", None)):
    def _t(self, _c=_cid):
        self._plant(_c)
    _t.__name__ = "test_" + re.sub(r"[^a-z0-9]+", "_", _cid)
    setattr(StoredThroughCli, _t.__name__,
            fixed(_bug)(_t) if _bug else _t)


# ------------------------------------------------------------ board token

class BoardBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = lib.Server(IW, n=id(cls) % 100000)
        cls.tok = cls.srv.token()

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()

    def assertRefused(self, res, why=None, msg=""):
        st, h, body = res
        self.assertEqual(st, 403, "%s: %s %s" % (msg, st, body[:200]))
        if why:
            self.assertEqual(lib.header(h, "x-pm-token-refused"), [why], msg)


WRITE_ROUTES = [r for r in routes.table() if r.method != "GET"]


class WriteToken(BoardBase):
    """Every write route refuses a write without the page token, whatever
    else the request carries."""

    def test_route_table_has_the_write_routes(self):
        methods = {r.method for r in WRITE_ROUTES}
        self.assertEqual(methods, {"POST", "PUT", "DELETE"})
        self.assertIn("milestones/<project>/<id>/move",
                      [r.path for r in WRITE_ROUTES])  # board-leftovers-6
        self.assertGreater(len(WRITE_ROUTES), 60)

    def _sweep(self, token, why, extra=None, ctype="application/json"):
        before = lib.db_state(IW)
        for r in WRITE_ROUTES:
            path = lib.fill(r)
            with self.subTest(r.method + " " + path):
                body = {"body": "x", "title": "x"} if r.body else None
                self.assertRefused(self.srv.write(
                    r.method, path, body, token=token, extra=extra,
                    ctype=ctype), why)
        self.assertEqual(lib.db_state(IW) ^ before, set())

    def test_no_token_every_route(self):
        self._sweep(None, "missing")

    def test_wrong_token_every_route(self):
        self._sweep("x" * len(self.tok), "wrong")

    def test_no_token_every_route_no_origin(self):
        before = lib.db_state(IW)
        for r in WRITE_ROUTES:
            with self.subTest(r.path):
                self.assertRefused(self.srv.write(
                    r.method, lib.fill(r), {} if r.body else None,
                    origin=None), "missing")
        self.assertEqual(lib.db_state(IW) ^ before, set())

    def test_token_variants(self):
        t = self.tok
        for name, value in (("empty", ""), ("truncated", t[:-1]),
                            ("half", t[:len(t) // 2]), ("extended", t + "A"),
                            ("swapcase", t.swapcase()),
                            ("quoted", '"%s"' % t), ("bearer", "Bearer " + t),
                            ("comma-list", t + ", " + t),
                            ("non-ascii", t[:-1] + "é")):
            with self.subTest(name):
                self.assertRefused(self.srv.write(
                    "POST", "/api/comments/demo/s12-a", {"body": name},
                    extra=[("X-PM-Token", value.encode("utf-8").decode(
                        "latin-1"))]), msg=name)

    def test_header_name_variants(self):
        t = self.tok
        for name in ("X_PM_Token", "X-PM-Token2", "PM-Token", "X-Pm-Tokens",
                     "X-CSRF-Token", "Authorization"):
            with self.subTest(name):
                self.assertRefused(self.srv.write(
                    "POST", "/api/comments/demo/s12-a", {"body": name},
                    extra=[(name, t)]), "missing", name)
        # Space before the colon: a malformed header line
        st, _, _ = self.srv.write("POST", "/api/comments/demo/s12-a",
                                  {"body": "sp"},
                                  extra=[(None, "X-PM-Token : " + t)])
        self.assertIn(st, (400, 403))

    def test_header_case_is_http_case_insensitive(self):
        # HTTP header names are case-insensitive: accepted (not a bypass:
        # the right token is needed).
        st, _, body = self.srv.write("POST", "/api/comments/demo/s12-a",
                                     {"body": "lower-case header"},
                                     extra=[("x-pm-token", self.tok)])
        self.assertEqual(st, 201, body[:200])

    def test_duplicate_headers_first_wins(self):
        res = self.srv.write("POST", "/api/comments/demo/s12-a",
                             {"body": "dup"},
                             extra=[("X-PM-Token", "wrong"),
                                    ("X-PM-Token", self.tok)])
        self.assertRefused(res, "wrong")

    def test_token_elsewhere_than_the_header(self):
        t = self.tok
        before = lib.db_state(IW)
        for name, kw, path in (
                ("query", {}, "/api/comments/demo/s12-a?X-PM-Token=" + t),
                ("query-token", {}, "/api/comments/demo/s12-a?token=" + t),
                ("cookie", {"extra": [("Cookie", "X-PM-Token=" + t)]},
                 "/api/comments/demo/s12-a"),
                ("cookie-pm", {"extra": [("Cookie", "pm-write-token=" + t)]},
                 "/api/comments/demo/s12-a")):
            with self.subTest(name):
                self.assertRefused(self.srv.write("POST", path,
                                                  {"body": name}, **kw),
                                   "missing")
        for field in ("X-PM-Token", "token", "pm-write-token", "_token"):
            with self.subTest("body " + field):
                self.assertRefused(self.srv.write(
                    "POST", "/api/comments/demo/s12-a",
                    {"body": "b", field: t}), "missing")
        self.assertEqual(lib.db_state(IW) ^ before, set())

    def test_other_methods(self):
        before = lib.db_state(IW)
        for m in ("PATCH", "OPTIONS", "TRACE", "CONNECT", "PROPFIND", "FOO"):
            with self.subTest(m):
                st, h, _ = self.srv.request(m, "/api/comments/demo/s12-a",
                                            [("Origin", "http://evil.example"),
                                             ("Access-Control-Request-Method",
                                              "POST")])
                self.assertIn(st, (405, 501), m)
                self.assertFalse([k for k, _ in h
                                  if k.startswith("access-control-")])
        # HEAD on a write route answers like GET, writes nothing
        st, _, body = self.srv.request("HEAD", "/api/comments/demo/s12-a")
        self.assertEqual(body, b"")
        self.assertEqual(lib.db_state(IW) ^ before, set())

    def test_method_override(self):
        before = lib.db_state(IW)
        for hdr in ("X-HTTP-Method-Override", "X-HTTP-Method",
                    "X-Method-Override"):
            with self.subTest(hdr):
                # POST pretending to be GET: still a write, refused
                self.assertRefused(self.srv.write(
                    "POST", "/api/comments/demo/s12-a", {"body": "o"},
                    extra=[(hdr, "GET")]), "missing")
                # GET pretending to be POST/DELETE: a read
                st, _, _ = self.srv.get("/api/comments/demo/s12-a",
                                        [(hdr, "POST"),
                                         ("Content-Type", "application/json")])
                self.assertEqual(st, 200)
                st, _, _ = self.srv.get("/api/views/demo/1", [(hdr, "DELETE")])
                self.assertIn(st, (404, 405))
        for q in ("_method=POST&body=x", "_method=DELETE"):
            st, _, _ = self.srv.get("/api/comments/demo/s12-a?" + q)
            self.assertEqual(st, 200)
        self.assertEqual(lib.db_state(IW) ^ before, set())

    def test_cross_site_simple_requests(self):
        before = lib.db_state(IW)
        evil = "http://evil.example"
        for ctype, body in (
                ("text/plain", json.dumps({"body": "plain"})),
                ("application/x-www-form-urlencoded", "body=form"),
                ("multipart/form-data; boundary=b",
                 "--b\r\nContent-Disposition: form-data; name=\"body\"\r\n"
                 "\r\nmulti\r\n--b--\r\n")):
            for origin in (evil, "null", None):
                with self.subTest(ctype=ctype, origin=origin):
                    st, h, _ = self.srv.write(
                        "POST", "/api/comments/demo/s12-a", body,
                        origin=origin, ctype=ctype)
                    self.assertEqual(st, 403)
                    self.assertFalse(lib.header(h,
                                                "access-control-allow-origin"))
        self.assertEqual(lib.db_state(IW) ^ before, set())

    def test_origin_tricks_with_the_token(self):
        # Even a page that somehow had the token: a foreign Origin is refused
        p = self.srv.port
        for origin in ("null", "http://127.0.0.1:%d" % (p + 1),
                       "http://localhost.:%d" % p,
                       "http://127.0.0.1:%d.evil.example" % p,
                       "http://127.0.0.1:%d/" % p, "https://127.0.0.1:%d" % p,
                       "http://127.0.0.2:%d" % p, "http://[::1]:%d" % p,
                       "http://evil.example", ""):
            with self.subTest(origin):
                self.assertRefused(self.srv.write(
                    "POST", "/api/comments/demo/s12-a", {"body": "o"},
                    token=self.tok, origin=origin or " "))

    def test_host_header_tricks(self):
        p = self.srv.port
        for host in ("evil.example:%d" % p, "127.0.0.1", "localhost",
                     "127.0.0.1:%d.evil.example" % p, "localhost.:%d" % p,
                     "127.1:%d" % p, "[::1]:%d" % p, "0.0.0.0:%d" % p,
                     "127.0.0.1:%d, evil.example" % p):
            with self.subTest(host):
                st, _, body = self.srv.get("/", host=host)
                self.assertEqual(st, 400)
                self.assertNotIn(self.tok.encode(), body)
        st, _, body = self.srv.get("/", host=False)
        self.assertEqual(st, 400)
        self.assertNotIn(self.tok.encode(), body)
        st, _, body = self.srv.get("/", host=False, version="HTTP/1.0")
        self.assertEqual(st, 400)
        self.assertNotIn(self.tok.encode(), body)

    def test_token_is_per_request_not_per_connection(self):
        # Two requests on one keep-alive connection: the first carries the
        # token, the second does not.
        b1 = json.dumps({"body": "first"}).encode()
        b2 = json.dumps({"body": "second-no-token"}).encode()
        req = ("POST /api/comments/demo/s12-a HTTP/1.1\r\nHost: %s\r\n"
               "Origin: %s\r\nX-PM-Token: %s\r\nContent-Type: "
               "application/json\r\nContent-Length: %d\r\n\r\n"
               % (self.srv.host, self.srv.origin, self.tok, len(b1))
               ).encode() + b1
        req += ("POST /api/comments/demo/s12-a HTTP/1.1\r\nHost: %s\r\n"
                "Origin: %s\r\nContent-Type: application/json\r\n"
                "Content-Length: %d\r\nConnection: close\r\n\r\n"
                % (self.srv.host, self.srv.origin, len(b2))).encode() + b2
        import socket
        s = socket.create_connection(("127.0.0.1", self.srv.port), timeout=30)
        try:
            s.sendall(req)
            buf = b""
            end = time.monotonic() + 20
            while time.monotonic() < end:
                chunk = s.recv(65536)
                if not chunk:
                    break
                buf += chunk
        finally:
            s.close()
        statuses = re.findall(rb"HTTP/1\.1 (\d{3})", buf)
        self.assertEqual(statuses[:1], [b"201"])
        self.assertEqual(statuses[1:2], [b"403"])
        bodies = [c["body"] for c in IW.j("comment", "list", "s12-a",
                                          record=False)["comments"]]
        self.assertNotIn("second-no-token", bodies)

    def test_chunked_without_token(self):
        st, _, _ = self.srv.request(
            "POST", "/api/comments/demo/s12-a",
            [("Origin", self.srv.origin), ("Content-Type", "application/json"),
             ("Transfer-Encoding", "chunked")],
            None)
        self.assertEqual(st, 403)

    def test_plugin_routes_need_the_token(self):
        st, _, body = self.srv.get("/api/plugins")
        names = [p.get("name") for p in json.loads(body).get("plugins", [])]
        self.assertIn("hello", names)
        for m in ("POST", "PUT"):
            for path in ("/api/x/hello/greeted", "/api/x/hello",
                         "/api/x/hello/a/b/c/d/e/f"):
                with self.subTest(m + " " + path):
                    self.assertRefused(self.srv.write(m, path, {}),
                                       "missing")
        self.assertRefused(self.srv.write("PUT", "/api/plugins/hello",
                                          {"enabled": False}), "missing")

    def test_refusal_does_not_echo(self):
        st, _, body = self.srv.write("POST", "/api/comments/demo/s12-a",
                                     {"body": "e"},
                                     extra=[("X-PM-Token", "QAprobe" + "9" * 30)])
        self.assertEqual(st, 403)
        self.assertNotIn(b"QAprobe", body)


class TokenShape(unittest.TestCase):
    """Randomness and lifetime: per process, new on restart, never shared
    between servers; compared in constant time."""

    def test_length_alphabet_and_uniqueness(self):
        a = lib.Server(IW, n=901)
        b = lib.Server(IW, n=902)
        try:
            ta, tb = a.token(), b.token()
            self.assertGreaterEqual(len(ta), 43)
            self.assertRegex(ta, r"^[A-Za-z0-9_\-]+$")
            self.assertNotEqual(ta, tb)
            self.assertEqual(a.token(), ta, "stable within a process")
            # B's token on A: refused
            self.assertEqual(a.write("POST", "/api/comments/demo/s12-a",
                                     {"body": "other"}, token=tb)[0], 403)
            self.assertEqual(a.write("POST", "/api/comments/demo/s12-a",
                                     {"body": "own"}, token=ta)[0], 201)
        finally:
            a.stop()
            b.stop()
        # restart: the old token is stale
        c = lib.Server(IW, n=903)
        try:
            tc = c.token()
            self.assertNotIn(tc, (ta, tb))
            st, h, _ = c.write("POST", "/api/comments/demo/s12-a",
                               {"body": "stale"}, token=ta)
            self.assertEqual(st, 403)
            self.assertEqual(lib.header(h, "x-pm-token-refused"), ["wrong"])
        finally:
            c.stop()

    def test_in_process_servers_differ(self):
        s1 = pm_server.BoardServer("127.0.0.1", 0, db_path=IW.db)
        s2 = pm_server.BoardServer("127.0.0.1", 0, db_path=IW.db)
        try:
            self.assertNotEqual(s1.write_token, s2.write_token)
            self.assertNotIn(s1.write_token, "".join(os.environ.values()))
        finally:
            s1.server_close()
            s2.server_close()

    def test_compare_is_constant_time(self):
        import inspect
        src = inspect.getsource(pm_server.BoardHandler._check_token)
        self.assertIn("compare_digest", src)
        self.assertNotIn("==", src.replace("compare_digest", ""))


class TokenLeaks(BoardBase):
    """The token is only in the page's <meta>: not in any API response,
    error, static file, header, log line, event, DB byte or stored file."""

    def test_every_get_route_and_error(self):
        tok = self.tok.encode()
        for r in routes.table():
            if r.method != "GET":
                continue
            path = lib.fill(r)
            with self.subTest(path):
                st, h, body = self.srv.get(path)
                self.assertNotIn(tok, body)
                self.assertFalse([v for _, v in h if self.tok in v])
        for path in ("/api/nope", "/nope", "/../../etc/passwd",
                     "/api/info?callback=x", "/%2e%2e/", "/api",
                     "/index.html/x"):
            with self.subTest(path):
                st, h, body = self.srv.get(path)
                self.assertNotIn(tok, body)
        # refusals and errors of writes
        for res in (self.srv.write("POST", "/api/tasks", {}),
                    self.srv.write("POST", "/api/tasks", "not json",
                                   token=self.tok),
                    self.srv.write("POST", "/api/nope", {}, token=self.tok),
                    self.srv.write("DELETE", "/api/tasks", None,
                                   token=self.tok)):
            self.assertNotIn(tok, res[2])

    def test_jsonp_not_supported(self):
        st, h, body = self.srv.get("/api/info?callback=steal")
        self.assertTrue(lib.header(h, "content-type")[0].startswith(
            "application/json"))
        self.assertTrue(body.startswith(b"{"))

    def test_static_files_hold_no_token(self):
        tok = self.tok.encode()
        static = os.path.join(ROOT, "pmtool", "static")
        n = 0
        for d, _, files in os.walk(static):
            for f in files:
                if f.startswith(".") or f == "index.html":
                    continue
                rel = os.path.relpath(os.path.join(d, f), static)
                st, _, body = self.srv.get("/" + rel.replace(os.sep, "/"))
                n += 1
                self.assertNotIn(tok, body, rel)
        self.assertGreater(n, 20)

    def test_pages_hold_it_once_with_safe_headers(self):
        for path in ("/", "/index.html", "/squads", "/settings",
                     "/settings/models", "/triage", "/squad/x", "/hello"):
            with self.subTest(path):
                st, h, body = self.srv.get(path)
                if st != 200:
                    continue
                self.assertEqual(body.count(self.tok.encode()), 1)
                csp = " ".join(lib.header(h, "content-security-policy"))
                self.assertIn("frame-ancestors 'none'", csp)
                self.assertEqual(lib.header(h, "x-content-type-options"),
                                 ["nosniff"])
                self.assertEqual(lib.header(h, "cache-control"), ["no-store"])
                self.assertEqual(lib.header(h, "access-control-allow-origin"),
                                 [])

    def test_not_logged_stored_or_in_events(self):
        # a few writes with the token, then look everywhere
        for i in range(3):
            st, _, _ = self.srv.write("POST", "/api/comments/demo/s12-a",
                                      {"body": "logged %d" % i},
                                      token=self.tok)
            self.assertEqual(st, 201)
        self.srv.write("POST", "/api/comments/demo/s12-a", {"body": "x"},
                       token="wrong")
        time.sleep(0.3)
        self.assertNotIn(self.tok, self.srv.log_text())
        self.assertNotIn(self.tok, IW.db_bytes().decode("latin-1"))
        for p in IW.stored_files():
            with open(p, "rb") as f:
                self.assertNotIn(self.tok.encode(), f.read(), p)
        out = IW.pm("--json", "log", "--limit", "1000")
        self.assertNotIn(self.tok, out)


class ServeCli(unittest.TestCase):
    """pm serve --ensure / --status / --stop (temp PM_HOME, --port 0): no
    token in their output, serve.json or serve.log; the detached server's
    token is fresh."""

    def test_ensure_status_stop(self):
        w = s11.World(prefix="qa-s12-serve-")
        try:
            w.make_repo()
            w.pm("project", "set", "--base", "main")
            ens = w.j("serve", "--ensure", "--port", "0")
            port = ens["port"]
            self.assertNotEqual(port, 8765)
            w.port = port
            tok = w.page_token()
            outs = [json.dumps(ens),
                    w.pm("--json", "serve", "--status"),
                    w.pm("serve", "--status"),
                    w.pm("--json", "serve", "--ensure", "--port", "0")]
            for p in w.stored_files():
                with open(p, "rb") as f:
                    outs.append(f.read().decode("utf-8", "replace"))
            for o in outs:
                self.assertNotIn(tok, o)
            self.assertTrue(os.path.exists(os.path.join(w.home, "serve.json")))
        finally:
            w.run(["serve", "--stop"])
            w.cleanup()


# ------------------------------------------------------------ board API

class BoardApiWithToken(BoardBase):
    """A token-carrying client (the board, or an agent that read the
    page): identifiers are refused for every writer; events masked."""

    def post(self, method, path, body):
        return self.srv.write(method, path, body, token=self.tok)

    def test_identifiers_refused(self):
        lab = K("akia", "api-label")[0].lower()
        g, gp = K("ghp", "api-view")
        s, sp = K("sk-proj", "api-model")
        cases = (
            ("POST", "/api/tasks", {"project": "demo", "slug": "s12-api1",
                                    "title": "x", "labels": [lab]}, [lab[4:]]),
            ("POST", "/api/tasks", {"project": "demo", "slug": lab,
                                    "title": "x"}, [lab[4:]]),
            ("POST", "/api/tasks/demo/s12-b", {"labels": [lab]}, [lab[4:]]),
            ("POST", "/api/tasks/batch", {"project": "demo",
                                          "slugs": ["s12-b"],
                                          "changes": {"labels_add": [lab]}},
             [lab[4:]]),
            ("POST", "/api/views/demo", {"name": "v " + g,
                                         "definition": {}}, gp),
            ("POST", "/api/views/demo", {"name": "v2",
                                         "definition": {"q": g}}, gp),
            ("PUT", "/api/views/demo/1", {"name": "renamed " + g}, gp),
            ("POST", "/api/models/s12-model", {"model_id": "m-" + s}, sp),
            ("POST", "/api/projects/demo", {"base": "pm/" + g}, gp),
        )
        for method, path, body, probes in cases:
            with self.subTest(method + " " + path + " " +
                              ",".join(sorted(body))):
                st, _, resp = self.post(method, path, body)
                self.assertEqual(st // 100, 4, resp[:300])
                for p in probes:
                    self.assertNotIn(p.encode(), resp)
                self.assertEqual(_dump_has(IW, probes), [])

    def test_text_as_typed_events_masked(self):
        k, pr = K("sk-ant", "api-comment")
        st, _, _ = self.post("POST", "/api/comments/demo/s12-a",
                             {"body": "agent via api " + k})
        self.assertEqual(st, 201)
        ev = [t for lbl, t in IW.sql_dump() if lbl.startswith("events.")]
        self.assertFalse([t for t in ev if any(p in t for p in pr)])
        # by design (README, Security): stored as typed, as the user's
        rows = [t for lbl, t in IW.sql_dump() if lbl.startswith("comments.")]
        self.assertTrue([t for t in rows if pr[0] in t],
                        "the README says board text is stored as typed")


# ------------------------------------------------------------ GET routes

class GetRoutesDoNotWrite(BoardBase):
    """No GET (or HEAD) route changes the task store, whatever its query
    (a write without the token through a GET would be a bypass)."""

    def test_every_get_route(self):
        k, _ = K("sk-ant", "get-q")
        q = "?project=demo&q=%s&body=x&title=x&status=done&read=1" % k
        before = lib.db_state(IW)
        for r in routes.table():
            if r.method != "GET":
                continue
            for method in ("GET", "HEAD"):
                self.srv.request(method, lib.fill(r) + q)
        after = lib.db_state(IW)
        changed = sorted({row[0] for row in before ^ after})
        # inbox_seen / inbox_state are marks of what the reader has seen;
        # anything else is a write.
        self.assertEqual([t for t in changed
                          if t not in ("inbox_seen", "inbox_state")], [],
                         changed)


# ------------------------------------------------------------ doctor

class DoctorFixIdentifiers(unittest.TestCase):
    """pm doctor secrets on identifier columns stored before the checks
    existed (a raw row): found, never printed; --fix leaves no bytes of a
    masked text column in the DB files."""

    def test_doctor_finds_raw_identifier_and_text(self):
        import sqlite3
        w = s11.World(prefix="qa-s12-doc-")
        try:
            w.make_repo()
            w.pm("project", "set", "--base", "main")
            w.pm("task", "add", "s12-doc", "x")
            g, gp = K("ghp", "doc-branch")
            a, ap = K("sk-ant", "doc-notes")
            conn = sqlite3.connect(w.db)
            conn.execute("UPDATE tasks SET branch = ?, notes = ? WHERE "
                         "slug = 's12-doc'", ("pm/" + g, "n " + a))
            conn.commit()
            conn.close()
            code, out, err = w.run(["--json", "doctor", "secrets"])
            self.assertEqual(code, 1, out[-400:])
            self.assertIn("tasks", out)
            self.assertIn("branch", out)
            for p in gp + ap:
                self.assertNotIn(p, out + err)
            w.run(["doctor", "secrets", "--fix"])
            raw = w.db_bytes().decode("latin-1")
            for p in ap:
                self.assertNotIn(p, raw)
        finally:
            w.cleanup()


if __name__ == "__main__":
    unittest.main()
