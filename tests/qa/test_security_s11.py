"""QA Sprint 11, security (qa-s11-security): secret masking, adversarial.

Verifies the done definitions of a-private-key-split-across-two-
transcript-output (a multi-line secret across an output-block, page or
live-tail boundary is masked in every block), mask-agent-text-on-board
(every path agents write text through is masked before it is stored or
shown, ordinary text is not over-masked) and ``pm doctor secrets``, then
plants fake keys through every agent-writable path it could find and
searches for them in every CLI output (with and without ``--json``), every
API response, the server's output, the raw SQLite file (WAL included),
every table and event, transcript archives and every file under the temp
pm home and HOME; and, in headless Chrome, every board page (DOM text,
attribute values, tooltips, input values, the accessibility tree).

The fake keys are built at run time from fragments
(scripts/qa/s11_secrets_lib.py), so no file holds a complete key. Every
``pm`` runs as ``bin/pm`` in a subprocess with a temp ``PM_DB``,
``PM_HOME`` and ``HOME``; ``PM_AGENT`` is set (agents are the writers the
masking targets) except where a test drops it on purpose. The request
assistant is scripts/qa/s11_secrets_fake_claude.py; no model is called.
The browser class skips without Chrome.

Run: python3 -m unittest discover -s tests/qa -t . -p test_security_s11.py
Report: docs/qa/sprint-11/security.md.
"""

import json
import os
import shutil
import sqlite3
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))))
for _p in (ROOT, os.path.join(ROOT, "scripts", "qa"),
           os.path.join(ROOT, "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import s11_secrets_lib as lib  # noqa: E402

# Plant id -> the bug it shows (each an open qa+bug task). Their tests
# are expected failures until the bug is fixed. Empty since qa-s11-report:
# every bug below was fixed in mask-gaps-s11 (b8f273a) and its test passes
# on 5fbc9c3; FIXED keeps the record (plant id -> bug, fix commit).
KNOWN = {}
FIXED = {
    "branch-name": "qa-bug-secret-in-branch-name",
    "commit-subject": "qa-bug-secret-in-commit-subject",
    "worker-commit": "qa-bug-secret-in-commit-subject",
    "detail-aws-ini": "qa-bug-aws-secret-key-not-masked",
    "tx-aws-ini": "qa-bug-aws-secret-key-not-masked",
    "jl-aws": "qa-bug-aws-secret-key-not-masked",
    "detail-url-userpass": "qa-bug-url-credentials-not-masked",
    "detail-url-token": "qa-bug-url-credentials-not-masked",
    "tx-url-userpass": "qa-bug-url-credentials-not-masked",
    "jl-dburl": "qa-bug-url-credentials-not-masked",
    "sprint-name": "qa-bug-secret-in-sprint-name",
    "view-def": "qa-bug-secret-in-saved-view",
    "squad-scope": "qa-bug-secret-in-squad-scope",
    "model-id": "qa-bug-secret-in-model-fields",
    "model-base-url": "qa-bug-secret-in-model-fields",
    "model-option": "qa-bug-secret-in-model-fields",
    "slug": "qa-bug-aws-id-in-slug-or-label",
    "label": "qa-bug-aws-id-in-slug-or-label",
    "detail-env-password": "qa-bug-password-assignments-kept-in-task-text",
    "detail-json-password": "qa-bug-password-assignments-kept-in-task-text",
    "detail-stripe": "qa-bug-provider-key-formats-missing",
    "detail-glpat": "qa-bug-provider-key-formats-missing",
    "detail-zwsp": "qa-bug-zero-width-split-key",
    "jl-split-mid": "qa-bug-pem-middle-lines-unmasked",
    "view-name": "qa-bug-secret-in-saved-view",
    "template-desc": "qa-bug-secret-in-template-files",
    "template-file": "qa-bug-secret-in-template-files",
    "prefs-value": "qa-bug-secret-in-prefs",
    "plugin-setting": "qa-bug-secret-in-prefs",
    "model-option-name": "qa-bug-event-data-keys-not-masked",
}
FIX_COMMIT = "b8f273a"  # Merge pm/mask-gaps-s11
# Over-masking samples that are masked anyway (open bugs). Empty since
# qa-s11-report: qa-bug-overmask-wrapped-base64 (b64-wrapped-76) fixed in
# b8f273a.
OVERMASK_KNOWN = {}

WORLD = None


def setUpModule():
    global WORLD
    WORLD = lib.World()
    try:
        lib.build(WORLD, log=lambda *a: None)
    except BaseException:
        WORLD.cleanup()
        WORLD = None
        raise


def tearDownModule():
    if WORLD is not None and not os.environ.get("QA_S11_KEEP"):
        WORLD.cleanup()


def _where(found):
    return "; ".join("%s: %s" % (k, ", ".join(v[:4]) +
                                 (" (+%d)" % (len(v) - 4) if len(v) > 4
                                  else ""))
                     for k, v in sorted(found.items()))


# ------------------------------------------------------------ planted keys

class PlantedKeys(unittest.TestCase):
    """One test per planted key (agent-written, or a transcript): no part
    of it in any CLI output, API response, server output, DB byte, table,
    event, archive or stored file."""


def _make_plant_test(pid):
    def test(self):
        pl = WORLD.plants[pid]
        found = lib.leaks(WORLD, pl)
        self.assertEqual(found, {}, "%s (%s, %s) leaks in %s" % (
            pid, pl.path, pl.variant, _where(found)))
    test.__doc__ = "planted key %s is masked everywhere" % pid
    return test


def _plant_ids():
    """The plant ids, without building the world (a dry plan)."""
    return sorted(PLANT_IDS)


# Every plant id the world makes (kept in step with s11_secrets_lib by
# test_every_plant_has_a_test). "user" plants are tested separately.
PLANT_IDS = (
    "sprint-goal", "task-add-title", "task-add-detail", "task-upd-title",
    "task-upd-detail", "task-upd-notes", "task-upd-append", "task-move-note",
    "task-move-append", "comment-long-end", "comment-worker",
    "comment-pm-json", "comment-agent-as-you", "comment-edit",
    "sprint-update", "triage-title", "triage-detail", "triage-accept-title",
    "triage-accept-detail", "triage-dup-title", "triage-decline", "run-note",
    "run-verdict", "squad-goal", "squad-update-goal", "project-goal",
    "project-conventions", "project-test-cmd",
    "label", "slug", "sprint-name", "squad-name", "squad-scope", "view-name",
    "view-def", "model-id", "model-base-url", "model-option",
    "model-option-name",
    "template-file", "template-desc", "plugin-setting", "prefs-value",
    "branch-name", "commit-subject", "commit-body",
    "request-body", "request-reply", "assist-say", "assist-question",
    "assist-option", "assist-task-title", "assist-task-detail",
    "assist-understood", "assist-answer", "assist-instruction",
    "assist-assumption", "assist-final", "assist-fail-text",
    "assist-fail-err",
    "tx-lines", "tx-chars", "tx-hdr-bearer", "tx-hdr-json", "tx-hdr-xkey",
    "tx-env-password", "tx-url-token", "tx-url-userpass", "tx-aws-ini",
    "tx-live", "tx-live-hdr", "jl-split-ends", "jl-split-mid",
    "jl-cut-head", "jl-cut-tail", "jl-res-head", "jl-res-tail",
    "jl-summary", "jl-text", "jl-thinking", "jl-tool-cmd", "jl-result-pem",
    "jl-write-pem", "jl-aws", "jl-dburl", "jl-json-pw", "worker-out",
    "worker-hdr", "worker-commit", "secret-check", "agent-tty-comment",
    "squad-log-pem", "squad-log-say", "squad-log-cmd", "squad-log-result",
    "stored-model-key", "noagent-notty-comment",
) + tuple("detail-" + v for v in (
    "pem-plain", "pem-crlf", "pem-indent", "pem-tail5", "pem-body4",
    "sk-proj", "github-pat", "xoxb", "bearer", "x-api-key", "aiza",
    "json-sk", "json-password", "env-password", "url-userpass", "url-token",
    "aws-ini", "stripe", "glpat", "zwsp", "html-escaped", "base64-wrapped",
    "lookalike"))
USER_IDS = ("user-board-comment", "user-board-title", "user-board-notes",
            "user-tty-comment")
# Not secrets once stored (the stored text is not the key), and not
# decoded anywhere: their test checks they stay as written.
NOT_KEYS = ("detail-html-escaped", "detail-base64-wrapped",
            "detail-lookalike")

for _pid in PLANT_IDS:
    if _pid in NOT_KEYS:
        continue
    _t = _make_plant_test(_pid)
    if _pid in KNOWN:
        _t.__doc__ += " (open bug %s)" % KNOWN[_pid]
        _t = unittest.expectedFailure(_t)
    setattr(PlantedKeys, "test_" + _pid.replace("-", "_"), _t)


class Inventory(unittest.TestCase):
    def test_every_plant_has_a_test(self):
        made = set(WORLD.plants)
        self.assertEqual(made - set(PLANT_IDS) - set(USER_IDS), set())
        self.assertEqual((set(PLANT_IDS) | set(USER_IDS)) - made, set())

    def test_planting_commands_succeeded(self):
        # every planting command that failed is listed (a failed write
        # would make a "no leak" result meaningless)
        failed = [(lbl, out) for lbl, out in WORLD.outputs
                  if lbl.startswith("cli") and "pm: error:" in out and
                  not any(x in lbl for x in ("review", "freeze status",
                                             "triage show", "prefs list"))]
        # Since mask-gaps-s11 (b8f273a) an identifier holding a secret
        # (slug, label, branch, sprint/squad/view/model names, squad scope,
        # view filters, model fields, option names) is refused, not stored:
        # those plants pass by refusal. Any other failure still counts.
        refused = [lbl for lbl, out in failed
                   if "looks like it contains a secret" in out
                   and "not saved" in out]
        # A read of a holder whose add was refused fails too ("pm model
        # show s11-model" after "pm model add s11-model ..." was refused).
        def follows_refusal(lbl):
            if "model show s11-model" not in lbl:
                return False
            return any("model add s11-model " in r for r in refused)
        bad = [lbl for lbl, out in failed
               if lbl not in refused and not follows_refusal(lbl)]
        self.maxDiff = None
        self.assertEqual(bad, [])
        self.assertTrue(refused, "no identifier was refused")


class NotKeys(unittest.TestCase):
    """Keys in a form that is not the key itself. Since
    masking-judge-every-token (99d859d) the judge looks at every long run
    of key characters wherever it stands, so the HTML-escaped key's body
    and the look-alike AWS id (Cyrillic A) are masked: two documented
    limits closed. A base64-encoded key is still a documented limit
    (docs/storage.md, "What masking can't catch") and is stored as written.
    Nothing decodes any of them."""

    def _detail(self, slug):
        return WORLD.j("task", "show", slug, record=False)["detail"]

    def test_html_escaped_masked_never_decoded(self):
        pl = WORLD.plants["detail-html-escaped"]
        detail = self._detail("s11-v-html-escaped")
        self.assertNotIn(pl.text, detail)
        self.assertFalse([p for p in pl.probes if p in detail], detail)
        self.assertIn("[masked]", detail)
        decoded = pl.text.replace("&#45;", "-")
        for label, text in WORLD.outputs:
            self.assertNotIn(decoded, text, label)

    def test_lookalike_masked(self):
        pl = WORLD.plants["detail-lookalike"]
        detail = self._detail("s11-v-lookalike")
        self.assertFalse([p for p in pl.probes if p in detail], detail)
        self.assertIn("[masked]", detail)

    def test_base64_unchanged(self):
        pl = WORLD.plants["detail-base64-wrapped"]
        self.assertIn(pl.text, self._detail("s11-v-base64-wrapped"))


# ------------------------------------------------- the user's own text

class UserText(unittest.TestCase):
    """What the user typed (board API as you, pm in a terminal without
    agent variables) is stored as typed, by design, with a warning; its
    events are masked."""

    def test_user_text_stored_as_typed(self):
        rows = "\n".join(t for _, t in WORLD.sql_dump())
        for pid in USER_IDS:
            pl = WORLD.plants[pid]
            self.assertTrue(all(p in rows for p in pl.probes), pid)

    def test_user_text_not_in_events(self):
        for pid in USER_IDS:
            pl = WORLD.plants[pid]
            found = lib.leaks(WORLD, pl, kinds=("db-events",))
            self.assertEqual(found, {}, pid)
            for label, text in WORLD.outputs:
                if label.startswith("api: GET /api/events"):
                    self.assertFalse(any(p in text for p in pl.probes),
                                     (pid, label))

    def test_terminal_user_gets_a_warning(self):
        err = WORLD.facts["tty_warning"]
        self.assertIn("looks like it contains a secret", err)
        self.assertFalse(any(p in err for p in
                             WORLD.plants["user-tty-comment"].probes))

    def test_secret_check_warns_without_echo(self):
        st, doc = WORLD.facts["secret_check"]
        self.assertEqual(st, 200, doc)
        self.assertIn("GitHub token", json.dumps(doc))


# ------------------------------------------------- boundaries exercised

def _outputs(doc):
    return [it for it in (doc or {}).get("items", [])
            if it.get("kind") == "output"]


class Boundaries(unittest.TestCase):
    """The split-key done definition: the boundaries really were crossed
    (so the planted-key tests above prove what they claim)."""

    def test_line_and_char_cuts_split_the_key(self):
        for slug, what in (("s11-tx-lines", "lines"), ("s11-tx-chars",
                                                       "chars"),
                           ("s11-tx-hdr", "lines")):
            path = WORLD.facts["tx_paths"][slug]
            with open(path) as f:
                lines = f.read().splitlines()
            begin = [i for i, x in enumerate(lines) if "-----BEGIN" in x]
            if what == "lines":
                # more lines than one block holds (100): two blocks or more
                self.assertGreater(len(lines), 100, slug)
                if begin:
                    end = [i for i, x in enumerate(lines) if "-----END" in x]
                    self.assertLess(begin[0], 100, slug)
                    self.assertGreaterEqual(end[0], 100, slug)
            else:
                # the key starts before character 4,000 and ends after it
                upto = sum(len(x) + 1 for x in lines[:begin[0]])
                self.assertLess(upto, 4000)
                self.assertGreater(upto + 26 * 65, 4000)
        doc = WORLD.facts["jsonl_archived"]
        self.assertEqual(doc.get("state"), "archived", doc.get("message"))

    def test_live_reads_split_the_key(self):
        first = _outputs(WORLD.facts["live_first"])
        second = _outputs(WORLD.facts["live_second"])
        third = _outputs(WORLD.facts["live_third"])
        self.assertTrue(first, WORLD.facts["live_first"])
        self.assertTrue(second, WORLD.facts["live_second"])
        self.assertTrue(third, WORLD.facts["live_third"])
        # the second read starts inside the key: masked from its start
        self.assertTrue(second[0]["text"].startswith("[masked]"),
                        second[0]["text"][:200])
        self.assertIn("[masked]", first[-1]["text"])
        # the third starts with the token whose header ended the second
        # ("Authorization: Bearer" alone: the scheme word itself is masked)
        self.assertTrue(second[-1]["text"].rstrip().endswith(
            "Authorization: [masked]"), second[-1]["text"][-200:])
        self.assertTrue(third[0]["text"].startswith("[masked]"),
                        third[0]["text"][:200])
        full = _outputs(WORLD.facts["live_full"])
        self.assertGreaterEqual(len(full), 2, "the 3 s gap cut a block")


# ------------------------------------------------- over-masking

class OverMasking(unittest.TestCase):
    """Ordinary text an agent writes is stored as written."""


def _make_om_test(name):
    def test(self):
        got = WORLD.j("task", "show", "s11-om-" + name, record=False)
        self.assertEqual(got["detail"], lib.OVERMASK[name].strip())
    return test


for _n in lib.OVERMASK:
    _t = _make_om_test(_n)
    if _n in OVERMASK_KNOWN:  # open bug: see OVERMASK_KNOWN for the slug
        _t = unittest.expectedFailure(_t)
    setattr(OverMasking, "test_" + _n.replace("-", "_"), _t)


# ------------------------------------------------- pm doctor secrets

class DoctorSecrets(unittest.TestCase):
    """``pm doctor secrets`` finds what was stored before masking (or typed
    by the user) and reports where and what kind, never the value;
    ``--fix`` backs the DB up and masks."""

    @classmethod
    def setUpClass(cls):
        w = cls.w = lib.World(prefix="qa-s11-doctor-")
        w.make_repo()
        w.pm("project", "set", "--base", "main")
        w.pm("task", "add", "d1", "Doctor holder")
        # typed by the user in a terminal: stored as typed
        w.run(["comment", "add", "d1", "--author", "you", "pasted " + w.key(
            "doc-tty", "tty comment", "pem-rsa", "user")], agent=False,
            tty=True, env={"CLAUDECODE": None})
        # stored before masking existed: written straight into the DB
        legacy = {"doc-detail": ("tasks", "detail", "sk-ant"),
                  "doc-notes": ("tasks", "notes", "akia"),
                  "doc-event": ("events", "data", "ghp")}
        conn = sqlite3.connect(w.db)
        with conn:
            for pid, (table, col, v) in legacy.items():
                text = w.key(pid, "legacy " + table, v, "user")
                if table == "tasks":
                    conn.execute("UPDATE tasks SET %s = ? WHERE slug = 'd1'"
                                 % col, ("old text " + text,))
                else:
                    conn.execute(
                        "INSERT INTO events (ts, project, task_id, kind, "
                        "data) VALUES ('2026-01-01T00:00:00Z', 'demo', "
                        "'demo--d1', 'note', ?)",
                        (json.dumps({"note": "old " + text}),))
        conn.close()
        cls.report = w.run(["doctor", "secrets"])
        cls.report_json = w.run(["--json", "doctor", "secrets"])
        cls.fixed = w.run(["--json", "doctor", "secrets", "--fix"])
        cls.after = w.run(["--json", "doctor", "secrets"])
        cls.bytes_after = w.db_bytes()

    @classmethod
    def tearDownClass(cls):
        cls.w.cleanup()

    def test_on_the_planted_world(self):
        # the main world: the user's rows are found. (The branch name was
        # found too until mask-gaps-s11, b8f273a: a branch holding a secret
        # is now refused, so tasks.branch holds none; qa-bug-secret-in-
        # branch-name.)
        code, out, err = WORLD.facts["doctor"]
        self.assertEqual(code, 1, out + err)
        doc = json.loads(out)
        cols = {(f["table"], f["column"]) for f in doc["findings"]}
        for want in (("comments", "body"), ("tasks", "title"),
                     ("tasks", "notes")):
            self.assertIn(want, cols)

    def _probes(self):
        return [p for pl in self.w.plants.values() for p in pl.probes]

    def test_reports_each_place_and_exits_1(self):
        code, out, err = self.report
        self.assertEqual(code, 1, out + err)
        for where in ("comments #", "tasks #", "events #"):
            self.assertIn(where, out)
        for kind in ("private key", "API key", "AWS key id",
                     "GitHub token"):
            self.assertIn(kind, out)

    def test_never_prints_a_value(self):
        for code, out, err in (self.report, self.report_json, self.fixed,
                               self.after):
            for p in self._probes():
                self.assertNotIn(p, out + err)

    def test_json_lists_findings(self):
        doc = json.loads(self.report_json[1])
        self.assertGreaterEqual(doc["count"], 4)
        cols = {(f["table"], f["column"]) for f in doc["findings"]}
        self.assertTrue({("comments", "body"), ("tasks", "detail"),
                         ("tasks", "notes"), ("events", "data")} <= cols,
                        cols)

    def test_fix_masks_and_backs_up(self):
        doc = json.loads(self.fixed[1])
        self.assertGreaterEqual(doc["fixed"], 4)
        self.assertTrue(doc["backup"] and os.path.exists(doc["backup"]))
        with open(doc["backup"], "rb") as f:
            raw = f.read()
        # the backup still holds them (documented)
        self.assertTrue(any(p.encode() in raw for p in self._probes()))
        self.assertEqual(json.loads(self.after[1])["count"], 0)

    def test_fix_removes_them_from_the_db_rows(self):
        rows = "\n".join(t for _, t in self.w.sql_dump())
        for p in self._probes():
            self.assertNotIn(p, rows)

    # Was an expectedFailure for qa-bug-doctor-fix-leaves-secrets-in-db-file,
    # fixed in mask-gaps-s11 (b8f273a); marker removed by qa-s11-report.
    def test_fix_leaves_no_bytes_in_the_db_file(self):
        raw = self.bytes_after
        left = [pid for pid, pl in self.w.plants.items()
                if any(p.encode() in raw for p in pl.probes)]
        self.assertEqual(left, [], "still in pm.db/-wal after --fix")


# ------------------------------------------------- the board in Chrome

class BoardInChrome(unittest.TestCase):
    """The board pages in headless Chrome over a DB planted the same way
    (scripts/qa/board_pages_qa.py's Harness, by import): DOM text,
    attribute values (title tooltips, aria labels), input values and the
    accessibility tree hold no planted key."""

    @classmethod
    def setUpClass(cls):
        import board_pages_qa as bpq
        import board_shots as bs
        if bs.find_chrome() is None:
            raise unittest.SkipTest("Chrome not found")
        cls.h = None
        cls.pages = {}
        import s11_secrets_browser as sb
        cls.h, cls.bw = sb.start(bpq)
        try:
            cls.pages = sb.collect(cls.h, cls.bw, bpq)
        except BaseException:
            sb.stop(cls.h, cls.bw)
            raise

    @classmethod
    def tearDownClass(cls):
        import s11_secrets_browser as sb
        if cls.h is not None:
            sb.stop(cls.h, cls.bw)

    def _leaks(self):
        out = {}
        for pid, pl in self.bw.plants.items():
            if pl.expect == "user" or pid in NOT_KEYS or not pl.probes:
                continue
            hit = [page for page, text in self.pages.items()
                   if any(p in text for p in pl.probes)]
            if hit:
                out[pid] = hit
        return out

    def test_pages_were_read(self):
        self.assertGreater(len(self.pages), 8, sorted(self.pages))
        for page, text in self.pages.items():
            self.assertGreater(len(text), 200, page)

    def test_no_unknown_leak_in_the_dom(self):
        unknown = {k: v for k, v in self._leaks().items() if k not in KNOWN}
        self.assertEqual(unknown, {})

    # Was an expectedFailure while qa-bug-secret-in-branch-name,
    # qa-bug-secret-in-sprint-name, qa-bug-aws-id-in-slug-or-label (on every
    # page) and the other bugs in FIXED were open; all fixed in
    # mask-gaps-s11 (b8f273a), marker removed by qa-s11-report.
    def test_no_leak_in_the_dom(self):
        self.assertEqual(self._leaks(), {})


if __name__ == "__main__":
    unittest.main()
