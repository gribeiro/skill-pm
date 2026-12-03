"""The knowledge base on the board (kb-board-page): the built-in plugin
``kb``'s write routes, its board page (/kb), the task sheet's Knowledge
section and the Activity feed's kb rows.

The API tests run a real BoardServer on the real built-in plugins. The
Chrome checks need PM_BROWSER_TESTS=1 (and Chrome); each sets its window
size first, and PM_SHOTS_DIR=<dir> keeps their screenshots."""

import json
import os
import re
import time
import unittest
from unittest import mock

from pmtool import db, kb, runs, text_mask
from pmtool.plugins import kernel as kernel_mod
from pmtool.plugins import state as state_mod
from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser
from tests.test_plugin_board import BoardPluginTestCase
from tests.test_plugin_support import REAL_BUILTIN_DIR

KB_DIR = os.path.join(REAL_BUILTIN_DIR, "kb")
STATIC = os.path.join(KB_DIR, "static")

# One string with every way agent text could try to become markup.
EVIL = ('<script>window.__kbPwned = 1</script> <img src=x onerror="window.__kbPwned = 2"> '
        '<a href="javascript:window.__kbPwned = 3">click</a> [md](javascript:window.__kbPwned=4) '
        '<b onmouseover="window.__kbPwned = 5">bold</b> ![img](http://127.0.0.1:9/x.png)')
# A table whose cells try the same, a wide table, and bold over a break.
EVIL_TABLE = ('| Option | <b onmouseover="window.__kbPwned = 5">Risk</b> |\n'
              '|---|:--:|\n'
              '| <script>window.__kbPwned = 6</script> | <img src=x onerror="window.__kbPwned = 7"> |\n'
              '| [md](javascript:window.__kbPwned=8) | a \\| b |\n\n'
              '| ' + ' | '.join('column%d' % i for i in range(14)) + ' |\n'
              '|' + '---|' * 14 + '\n'
              '| ' + ' | '.join('a-long-cell-value-%d' % i for i in range(14)) + ' |\n\n'
              '**bold over\na line break** and more.')
# The same within a title's 200 characters.
EVIL_TITLE = ('<script>window.__kbPwned=1</script><img src=x onerror="window.__kbPwned=2">'
              '<a href="javascript:window.__kbPwned=3">x</a>')


def plugin_file(name):
    with open(os.path.join(STATIC, name), encoding="utf-8") as f:
        return f.read()


def seed_kb(conn, project="demo", n=0, long_attempts=0, evil=False):
    """Knowledge base entries for the demo project: a few realistic ones,
    `n` more, one with `long_attempts` attempts and, with `evil`, one whose
    every text field is EVIL."""
    tasks = [t["slug"] for t in db.list_tasks(conn, project)]
    task = tasks[6] if len(tasks) > 6 else None
    worker = {"writer": text_mask.AGENT, "author": "worker", "host": "claude-code", "task": task,
              "model": "claude-opus-5-5", "commit_sha": "4f2a9c1d7e"}
    pm = {"writer": text_mask.AGENT, "author": "pm", "host": "claude-code"}
    if task:
        r = runs.start_run(conn, project, task, model="claude-opus-5-5", extra={"transcript": "/tmp/none.jsonl"})
        worker["run"] = r["run"] if isinstance(r, dict) else 1
    kb.add_entry(conn, project, "merge-lock-timeout", "Merge times out on a stale index.lock",
                 summary="A crashed git process leaves .git/index.lock behind; the next merge waits on it "
                         "and times out after 60 s.",
                 body="Seen on busy days when three workers merge at once.\n\n```\nfatal: Unable to create "
                      "'.git/index.lock': File exists.\n```", tags=["git", "merge"],
                 tasks=[task] if task else (), writer=text_mask.AGENT, prov=worker)
    kb.add_attempt(conn, project, "merge-lock-timeout", "Retry the merge three times with a 2 s pause.",
                   rationale="The lock is usually released within a second.",
                   predicted="test_merge passes 20 of 20 runs.", files=["pmtool/gitops.py"],
                   outcome="failed", observed="test_merge passed 14 of 20; the lock outlived the retries.",
                   writer=text_mask.AGENT, prov=worker)
    kb.add_attempt(conn, project, "merge-lock-timeout",
                   "Remove index.lock when no git process holds it (checked with `lsof`).",
                   rationale="The lock is stale only when nothing holds it.",
                   predicted="test_merge passes 20 of 20 and no lock survives a crash.",
                   files=["pmtool/gitops.py", "tests/test_merge.py"], writer=text_mask.AGENT, prov=worker)
    kb.record_outcome(conn, project, "merge-lock-timeout", 2, "worked",
                      observed="20 of 20 runs passed (python3 scripts/run_tests.py test_merge).",
                      writer=text_mask.AGENT, prov=pm)
    kb.record_outcome(conn, project, "merge-lock-timeout", 2, "mixed", correct=True,
                      observed="Passed locally, but one CI run still hit the lock.", writer=text_mask.AGENT, prov=pm)
    kb.add_attempt(conn, project, "merge-lock-timeout", "Serialise merges with a file lock in ~/.claude/pm.",
                   rationale="Only one merge at a time means no competing git processes.",
                   predicted="No lock errors in a week of merges.", writer=text_mask.AGENT, prov=worker)
    kb.add_entry(conn, project, "conventions", "How this project is built",
                 kind="page", summary="Conventions every worker follows.",
                 body="# Files\n\nA feature is new files:\n- JS in `pmtool/static/<feature>.js`\n- CSS in "
                      "`pmtool/static/css/NNN-<feature>.css`\n\nSee https://example.com/docs for more.",
                 tags=["conventions"], writer=text_mask.AGENT, prov=pm)
    for i in range(n):
        kb.add_entry(conn, project, "entry-%03d" % i, "Recurring problem number %d" % i,
                     summary="Diagnosis %d: something keeps happening." % i, tags=["tag%d" % (i % 7)],
                     writer=text_mask.AGENT, prov=pm)
    if long_attempts:
        kb.add_entry(conn, project, "flaky-browser-test", "A browser test that fails one run in ten",
                     summary="Timing: the poll races the render.", tags=["tests", "flaky"],
                     writer=text_mask.AGENT, prov=pm)
        for i in range(long_attempts):
            st = ("failed", "worked", "mixed", "unknown", None)[i % 5]
            kb.add_attempt(conn, project, "flaky-browser-test", "Change number %d to the wait." % (i + 1),
                           rationale="Reason %d." % (i + 1), predicted="Passes %d of 10." % (i % 10 + 1),
                           outcome=st, observed="Saw %d of 10." % (i % 10) if st else "",
                           writer=text_mask.AGENT, prov=worker)
    if evil:
        kb.add_entry(conn, project, "evil-entry", EVIL_TITLE, summary=EVIL, body=EVIL + "\n\n" + EVIL_TABLE,
                     tags=["scripts"],
                     writer=text_mask.USER, prov={"writer": text_mask.USER})
        kb.add_attempt(conn, project, "evil-entry", EVIL, rationale=EVIL, predicted=EVIL, outcome="failed",
                       observed=EVIL, writer=text_mask.USER, prov={"writer": text_mask.USER})


# ---------------------------------------------------------------- API

class KBBoardCase(BoardPluginTestCase):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(kernel_mod, "BUILTIN_DIR", REAL_BUILTIN_DIR)
        p.start()
        self.addCleanup(p.stop)
        self.conn = db.connect()
        self.addCleanup(self.conn.close)
        kb.add_entry(self.conn, "alpha", "merge-lock", "Merge lock", summary="stale index.lock",
                     tags=["git"], writer=text_mask.AGENT, prov={"writer": text_mask.AGENT, "author": "worker"})

    def post(self, path, body, status=200):
        return self.json("POST", "/api/x/kb/alpha" + path, status=status, body=body)


class TestWriteRoutes(KBBoardCase):
    def test_status_says_where_it_is_on(self):
        db.upsert_project(self.conn, "beta", base="main")
        state_mod.disable(self.conn, "kb", "beta")
        self.assertEqual(self.json("GET", "/api/x/kb"), {"projects": {"alpha": True, "beta": False}})

    def test_add_edit_and_the_users_provenance(self):
        e = self.json("POST", "/api/x/kb/alpha", status=201, body={
            "slug": "how-we-test", "title": "How we test", "kind": "page", "body": "Run check.sh.",
            "tags": ["tests", "Conventions"], "tasks": ["api"]})
        self.assertEqual((e["slug"], e["kind"], e["tags"], e["tasks"]),
                         ("how-we-test", "page", ["conventions", "tests"], ["api"]))
        self.assertEqual((e["created_by"]["writer"], e["created_by"]["author"], e["created_by"]["host"]),
                         ("user", "you", "board"))
        out = self.json("PUT", "/api/x/kb/alpha/how-we-test", body={"title": "How we test it", "tags": ["tests"]})
        self.assertEqual(out["changed"], ["tags", "title"])
        self.assertEqual(out["tags"], ["tests"])
        ev = db.list_events(self.conn, "alpha", limit=5)[0]
        self.assertEqual((ev["kind"], ev["data"]["writer"], ev["data"]["author"]), ("kb_edit", "user", "you"))
        # Text is stored as typed for the user (no masking of the board's writes).
        self.assertEqual(kb.get_entry(self.conn, "alpha", "how-we-test")["body"], "Run check.sh.")

    def test_attempts_and_outcomes_are_append_only(self):
        a = self.json("POST", "/api/x/kb/alpha/merge-lock/attempts", status=201, body={
            "change": "Retry", "rationale": "Usually short", "predicted": "20 of 20", "files": ["a.py"],
            "task": "api", "commit": "abcdef1"})
        self.assertEqual((a["seq"], a["outcome"]), (1, None))
        self.assertEqual((a["provenance"]["task"], a["provenance"]["commit"], a["provenance"]["host"]),
                         ("api", "abcdef1", "board"))
        a = self.post("/merge-lock/attempts/1/outcome", {"status": "failed", "observed": "14 of 20"})
        self.assertEqual(a["outcome"]["status"], "failed")
        # Once only; a correction adds a second outcome and keeps the first.
        r, body = self.request("POST", "/api/x/kb/alpha/merge-lock/attempts/1/outcome",
                               body={"status": "worked"})
        self.assertEqual(r.status, 400, body)
        self.assertIn(b"already has an outcome", body)
        a = self.post("/merge-lock/attempts/1/outcome", {"status": "worked", "observed": "20", "correct": True})
        self.assertEqual([o["status"] for o in a["outcomes"]], ["failed", "worked"])
        self.assertEqual(a["outcomes"][1]["corrects"], a["outcomes"][0]["id"])
        # There is no route that changes an attempt.
        for method in ("PUT", "POST"):
            r, _ = self.request(method, "/api/x/kb/alpha/merge-lock/attempts/1", body={"change": "x"})
            self.assertIn(r.status, (404, 405), method)
        # An attempt with its outcome at once.
        a = self.json("POST", "/api/x/kb/alpha/merge-lock/attempts", status=201,
                      body={"change": "Lock file", "outcome": "worked", "observed": "fine"})
        self.assertEqual((a["seq"], a["outcome"]["status"]), (2, "worked"))

    def test_remove_restore_link_unlink(self):
        e = self.post("/merge-lock/remove", {})
        self.assertTrue(e["removed"])
        self.assertEqual(self.json("GET", "/api/x/kb/alpha")["entries"], [])
        self.assertEqual([x["slug"] for x in self.json("GET", "/api/x/kb/alpha?removed=1")["entries"]],
                         ["merge-lock"])
        r, body = self.request("POST", "/api/x/kb/alpha/merge-lock/attempts", body={"change": "x"})
        self.assertEqual(r.status, 400, body)
        self.assertFalse(self.post("/merge-lock/restore", {})["removed"])
        self.assertEqual(self.post("/merge-lock/link", {"task": "api"}),
                         {"entry": "merge-lock", "task": "api", "linked": True})
        self.assertEqual([x["slug"] for x in self.json("GET", "/api/x/kb/alpha?task=api")["entries"]],
                         ["merge-lock"])
        self.assertEqual(self.post("/merge-lock/unlink", {"task": "api"})["linked"], True)
        self.assertEqual(self.json("GET", "/api/x/kb/alpha?task=api")["entries"], [])
        r, _ = self.request("POST", "/api/x/kb/alpha/merge-lock/link", body={"task": "nope"})
        self.assertEqual(r.status, 404)

    def test_bad_input_is_400(self):
        for path, body in (("", {"slug": "x", "title": "X", "nope": 1}),
                           ("", {"slug": "merge-lock", "title": "Again"}),
                           ("/merge-lock/attempts", {"change": ""}),
                           ("/merge-lock/remove", {"x": 1}),
                           ("/merge-lock/attempts", {"change": "c", "commit": "not-a-sha"})):
            with self.subTest(path=path, body=body):
                r, data = self.request("POST", "/api/x/kb/alpha" + path, body=body)
                self.assertEqual(r.status, 400, data)

    def test_writes_need_the_page_token(self):
        r, _ = self.request("POST", "/api/x/kb/alpha/merge-lock/remove", body={},
                            headers={"X-PM-Token": "wrong"})
        self.assertEqual(r.status, 403)
        self.assertIsNone(kb.get_entry(self.conn, "alpha", "merge-lock")["removed"])

    def test_off_for_the_project_is_404(self):
        state_mod.disable(self.conn, "kb", "alpha")
        for method, path, body in (("GET", "", None), ("POST", "", {"slug": "a", "title": "A"}),
                                   ("PUT", "/merge-lock", {"title": "B"}),
                                   ("POST", "/merge-lock/remove", {}),
                                   ("POST", "/merge-lock/attempts", {"change": "c"})):
            with self.subTest(method=method, path=path):
                r, _ = self.request(method, "/api/x/kb/alpha" + path, body=body)
                self.assertEqual(r.status, 404)
        self.assertEqual(self.json("GET", "/api/x/kb"), {"projects": {"alpha": False}})

    def test_entry_names_runs_with_a_transcript(self):
        r = runs.start_run(self.conn, "alpha", "api", extra={"transcript": "/tmp/t.jsonl"})
        n = r["run"] if isinstance(r, dict) else 1
        kb.add_attempt(self.conn, "alpha", "merge-lock", "x", writer=text_mask.AGENT,
                       prov={"writer": text_mask.AGENT, "author": "worker", "task": "api", "run": n})
        self.assertEqual(self.json("GET", "/api/x/kb/alpha/merge-lock")["transcripts"], {"api": [n]})


# ---------------------------------------------------------------- files

class TestBoardFiles(unittest.TestCase):
    def test_manifest_declares_the_page_and_files(self):
        with open(os.path.join(KB_DIR, "pm-plugin.json"), encoding="utf-8") as f:
            m = json.load(f)
        self.assertEqual(m["provides"]["pages"], ["/kb"])
        self.assertEqual(sorted(m["provides"]["static"]),
                         sorted(n for n in os.listdir(STATIC) if n.endswith(".js")))
        self.assertEqual(m["provides"]["css"], ["kb.css"])

    def test_modules_are_small_and_build_dom_safely(self):
        for name in os.listdir(STATIC):
            text = plugin_file(name)
            with self.subTest(file=name):
                self.assertLessEqual(len(text.splitlines()), 400)
                if name.endswith(".js"):
                    for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(",
                                "feature(", '"/api/'):
                        self.assertNotIn(bad, text)
        self.assertIn("export function mount(", plugin_file("kb.js"))

    def test_css_uses_tokens_only(self):
        css = re.sub(r"/\*.*?\*/", "", plugin_file("kb.css") + board_files.read("css/700-kb-feed.css"), flags=re.S)
        self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b")
        self.assertNotRegex(css, r"\b(rgba?|hsla?)\(")
        self.assertNotIn("font-family: ", css.replace("font-family: var(", ""))
        self.assertNotRegex(css, r"border-radius:\s*\d")
        self.assertNotRegex(css, r"box-shadow:\s*\d")

    def test_feed_kinds(self):
        js = board_files.read("kb-events.js")
        for k in ("kb_add", "kb_attempt", "kb_outcome"):
            self.assertRegex(js, r'eventKind\("%s", \{ board: false, sentence:' % k)
        for k in ("kb_edit", "kb_link", "kb_unlink", "kb_remove", "kb_restore", "kb_purge"):
            self.assertIn('eventKind("%s", { quiet: true });' % k, js)

    def test_g_k_is_listed(self):
        from pmtool.plugins import keys
        go = {r["key"] for r in keys.reserved_keys()["go_keys"]}
        self.assertIn("k", go)
        # The plugin's modules don't claim the key themselves (the core
        # module turns it on with the page), so pm plugin doctor sees no clash.
        from pmtool.plugins import manifest as manifest_mod
        self.assertEqual(keys.clashes(manifest_mod.load(KB_DIR, "builtin"), KB_DIR), [])


# ---------------------------------------------------------------- Chrome

SHOWN = "(s => { const n = document.querySelector(s); return !!n && n.getClientRects().length > 0; })(%s)"
NO_MARKUP = ("document.querySelectorAll('.kb script, .kb img, .kb iframe, .kb object, .kb [onerror],"
             " .kb [onmouseover], .kb a[href^=\"javascript\"], .kb-dialog script').length")


def scheme(b, value):
    b.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": value}])


def open_kb(b, hash_="", project="demo"):
    b.open("/kb?project=%s%s" % (project, "#" + hash_ if hash_ else ""))
    if hash_:
        b.wait("document.querySelectorAll('.kb-entry-head, .kb-entry .kb-entry-title').length > 0", 10)
    else:
        b.wait("document.querySelectorAll('.kb-row, .kb-empty').length > 0", 10)


def kb_db(b):
    return db.connect(b.db_path)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class UnreviewedKnowledgeInChrome(unittest.TestCase):
    def test_board_shows_the_tag_from_a_finished_run(self):
        from pmtool import kb_run_report

        def prepare(conn):
            db.add_task(conn, "demo", "reported", "Report a cause")
            runs.start_run(conn, "demo", "reported")
            runs.finish_run(conn, "demo", "reported", "ok", report="\n".join((
                kb_run_report.START, "NEW Reported recurring problem",
                "Diagnosis: A child can outlive its test.",
                "Change: Add a deadline.", "Result: held", kb_run_report.END)))

        b = Browser(self, n_tasks=10, prepare=prepare)
        for width, height in ((390, 844), (1024, 768), (1440, 900)):
            for mode in ("light", "dark"):
                with self.subTest(width=width, mode=mode):
                    b.size(width, height)
                    scheme(b, mode)
                    open_kb(b)
                    self.assertTrue(b.js(
                        "[...document.querySelectorAll('.kb-row .tag')]"
                        ".some(tag => tag.innerText === 'unreviewed')"))
                    self.assertLessEqual(b.js(
                        "document.documentElement.scrollWidth - innerWidth"), 0)
        b.shot("kb-unreviewed-list")
        open_kb(b, "entry=kb-reported-1-1")
        self.assertIn("unreviewed", b.js(
            "document.querySelector('.kb-entry .kb-tags').innerText"))
        b.shot("kb-unreviewed-entry")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestKBPageInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=20, prepare=lambda c: seed_kb(c, n=12, long_attempts=6, evil=True))

    def setUp(self):
        self.b.size(1440, 900)
        scheme(self.b, "light")

    def test_agent_text_renders_as_text(self):
        b = self.b
        open_kb(b)
        b.wait("document.querySelector('.kb-row-title') !== null")
        open_kb(b, "entry=evil-entry")
        b.wait("document.querySelectorAll('.kb-attempt').length === 1")
        self.assertIsNone(b.js("window.__kbPwned"))
        self.assertEqual(b.js(NO_MARKUP), 0)
        from tests.test_kb_board import EVIL_TITLE
        self.assertEqual(b.js("document.getElementById('kb-entry-title').textContent"), EVIL_TITLE)
        text = b.js("document.querySelector('.kb-entry').innerText")
        for part in ("<script>window.__kbPwned = 1</script>", 'onerror="window.__kbPwned = 2"',
                     'href="javascript:window.__kbPwned = 3"', "[md](javascript:window.__kbPwned=4)"):
            self.assertGreaterEqual(text.count(part), 6, part)  # summary, body, change, why, predicted, observed
        # Tables are real tables of text cells: markup in a cell is text.
        cells = b.js("[...document.querySelectorAll('.kb-entry .kb-table')[0].querySelectorAll('th, td')]"
                     ".map(n => [n.tagName, n.textContent])")
        self.assertEqual(cells, [
            ["TH", "Option"], ["TH", '<b onmouseover="window.__kbPwned = 5">Risk</b>'],
            ["TD", "<script>window.__kbPwned = 6</script>"], ["TD", '<img src=x onerror="window.__kbPwned = 7">'],
            ["TD", "[md](javascript:window.__kbPwned=8)"], ["TD", "a | b"]])
        self.assertEqual(b.js("getComputedStyle(document.querySelectorAll('.kb-entry .kb-table td')[1])"
                              ".textAlign"), "center")
        self.assertEqual(b.js("[...document.querySelectorAll('.kb-entry strong')].map(n => n.textContent)"
                              ".filter(t => t.startsWith('bold over'))"), ["bold over\na line break"])
        # Hovering the would-be bold and the list row change nothing either.
        b.js("document.querySelectorAll('.kb b, .kb strong').forEach(n => n.dispatchEvent(new MouseEvent('mouseover')))")
        open_kb(b)
        self.assertIsNone(b.js("window.__kbPwned"))
        self.assertEqual(b.js(NO_MARKUP), 0)
        # A tag can't hold markup at all: the store refuses it.
        status = b.js("fetch('/api/x/kb/demo/evil-entry', {method: 'PUT', headers: {'Content-Type': 'application/json',"
                      " 'X-PM-Token': document.querySelector('meta[name=pm-token]') ?"
                      " document.querySelector('meta[name=pm-token]').content : ''},"
                      " body: JSON.stringify({tags: ['<script>']})}).then(r => r.status)")
        self.assertIn(status, (400, 403))

    def test_wide_table_scrolls_inside_on_a_phone(self):
        b = self.b
        b.size(390, 844)
        open_kb(b, "entry=evil-entry")
        b.wait("document.querySelectorAll('.kb-entry .kb-table').length === 2")
        wide = "document.querySelectorAll('.kb-entry .kb-table')[1]"
        self.assertGreater(b.js(wide + ".scrollWidth"), b.js(wide + ".clientWidth"))
        self.assertLessEqual(b.js("document.documentElement.scrollWidth"), 390)
        self.assertEqual(b.js(wide + ".tabIndex"), 0)
        self.assertEqual(b.js(wide + ".getAttribute('role')"), "region")
        self.assertIsNone(b.js("window.__kbPwned"))
        scheme(b, "dark")
        b.js(wide + ".scrollIntoView({block: 'center'})")
        b.shot("kb-table-390-dark")
        b.size(1440, 900)
        scheme(b, "light")
        b.js("document.querySelector('.kb-entry .kb-table').scrollIntoView({block: 'center'})")
        b.shot("kb-table-1440-light")

    def test_keyboard_only(self):
        b = self.b
        b.open("/?project=demo")
        b.key("g")
        b.key("k")
        b.wait("location.pathname === '/kb' && document.querySelectorAll('.kb-row').length > 0")
        self.assertEqual(b.js("document.activeElement.id"), "plugin-page-kb")
        b.key("Tab")  # the search box
        self.assertEqual(b.js("document.activeElement.id"), "kb-q")
        # All, Problems, Pages, Tag, Claimed (the seed has claims waiting),
        # Removed, New entry, the first row
        for _ in range(8):
            b.key("Tab")
        first = b.js("document.activeElement.dataset.k")
        self.assertTrue(first.startswith("row:"), first)
        b.key("Enter")
        b.wait("document.activeElement.id === 'kb-entry-title'")
        self.assertEqual(b.js("location.hash"), "#entry=" + first[4:])
        # Tab to Edit and open the form: focus goes in, Esc brings it back.
        b.key("Tab")
        self.assertEqual(b.js("document.activeElement.dataset.k"), "edit")
        b.key("Enter")
        b.wait("document.getElementById('kb-dialog').open")
        self.assertTrue(b.js("document.getElementById('kb-dialog').contains(document.activeElement)"))
        # Wait for the dialog's close event, not just !open: open drops at
        # once, but the page's close handler (which focuses the opener) runs
        # a task later and would take focus back from the next step's link.
        # This listener is added after the page's, so it runs after it.
        b.js("window.__kbClosed = 0; document.getElementById('kb-dialog')"
             ".addEventListener('close', function () { window.__kbClosed = 1; }, {once: true}); 1")
        b.key("Escape")
        b.wait("window.__kbClosed === 1 && !document.getElementById('kb-dialog').open")
        self.assertEqual(b.js("document.activeElement.dataset.k"), "edit")
        # Back to the list: the entry's row has focus again.
        b.js("document.querySelector('.kb-back').focus()")
        b.key("Enter")
        b.wait("document.activeElement.dataset.k === %s" % json.dumps(first))
        # Back from the browser's history returns to the entry.
        b.js("history.back()")
        b.wait("location.hash === '#entry=%s' && !!document.getElementById('kb-entry-title')" % first[4:])

    def test_record_and_correct_an_outcome(self):
        b = self.b
        open_kb(b, "entry=merge-lock-timeout")
        b.wait("document.querySelectorAll('.kb-attempt').length === 3")
        self.assertEqual(b.js("document.getElementById('kb-attempt-3').dataset.status"), "pending")
        self.assertIn("Awaiting outcome", b.js("document.getElementById('kb-attempt-3').innerText"))
        b.js("document.querySelector('[data-k=\"outcome:3\"]').focus()")
        b.key("Enter")
        b.wait("document.getElementById('kb-dialog').open")
        self.assertEqual(b.js("document.getElementById('kb-dialog-h').textContent"), "Record the outcome of attempt 3")
        b.js("document.querySelector('#kb-dialog input[value=failed]').click();"
             "document.querySelector('#kb-dialog textarea').value = 'Two lock errors on Monday.'")
        b.js("document.querySelector('#kb-dialog button.primary').click()")
        b.wait("document.getElementById('kb-attempt-3') && document.getElementById('kb-attempt-3').dataset.status === 'failed'")
        b.wait("document.activeElement.dataset.k === 'outcome:3'")
        self.assertEqual(b.js("document.activeElement.textContent"), "Correct outcome")
        # Your outcome on the board is an observation.
        self.assertIn("Observed by you", b.js("document.getElementById('kb-attempt-3').innerText"))
        # A correction is shown under the first outcome, which stays.
        b.key("Enter")
        b.wait("document.getElementById('kb-dialog').open")
        b.js("document.querySelector('#kb-dialog input[value=worked]').click()")
        b.js("document.querySelector('#kb-dialog button.primary').click()")
        b.wait("document.getElementById('kb-attempt-3').dataset.status === 'worked'")
        text = b.js("document.getElementById('kb-attempt-3').innerText")
        self.assertIn("Two lock errors on Monday.", text)
        self.assertIn("Corrected outcome:", text)
        self.assertIn("Worked (corrected)", text)
        # No way to edit an attempt's text.
        self.assertEqual(b.js("document.querySelectorAll('.kb-attempt [contenteditable], .kb-attempt textarea,"
                              " .kb-attempt input').length"), 0)

    def test_self_reported_and_pm_recorded_are_told_apart(self):
        b = self.b
        open_kb(b, "entry=merge-lock-timeout")
        b.wait("document.querySelectorAll('.kb-attempt').length === 3")
        origins = b.js("[...document.querySelectorAll('.kb-origin')].map(n => n.dataset.origin + ':' + n.textContent)")
        # The worker's own outcome and the PM's at review are both claims.
        # (Attempt 3's outcomes, if an earlier test recorded them on the
        # board, are the user's: observed.)
        self.assertEqual(origins[:3], ["claimed:Claimed"] * 3)
        prov = b.js("document.querySelector('#kb-attempt-1 .kb-attempt-prov').textContent.replace(/\\s+/g, ' ')")
        for part in ("By a worker in Claude Code", "task ", "run ", "Transcript", "model claude-opus-5-5",
                     "commit 4f2a9c1"):
            self.assertIn(part, prov)
        # The task opens its sheet; the run's transcript opens the viewer.
        b.js("document.querySelector('#kb-attempt-1 .kb-task').click()")
        b.wait("document.getElementById('detail').open")
        b.js("import('/detail.js').then(m => m.closeDetail())")
        b.js("document.querySelector('#kb-attempt-1 .kb-transcript').click()")
        b.wait("!!document.querySelector('dialog[open]')")
        b.key("Escape")

    def test_remove_undo_and_restore(self):
        b = self.b
        open_kb(b, "entry=conventions")
        b.js("document.querySelector('[data-k=remove]').click()")
        b.wait("location.hash === '' && !document.getElementById('undo-toast').hidden")
        self.assertIn("Removed How this project is built", b.js("document.getElementById('undo-text').textContent"))
        b.wait("![...document.querySelectorAll('.kb-row-title')].some(a => a.textContent === 'How this project is built')")
        b.js("document.getElementById('undo-btn').click()")
        b.wait("document.getElementById('undo-text').textContent.indexOf('Restored') === 0")
        conn = kb_db(b)
        try:
            self.assertIsNone(kb.get_entry(conn, "demo", "conventions")["removed"])
            kb.remove_entry(conn, "demo", "conventions", writer=text_mask.USER)
        finally:
            conn.close()
        open_kb(b)
        b.js("document.querySelector('[data-k=removed]').click()")
        b.wait("document.querySelector('[data-k=\"restore:conventions\"]') !== null")
        self.assertEqual(b.js("document.querySelector('[data-k=removed]').getAttribute('aria-pressed')"), "true")
        b.js("document.querySelector('[data-k=\"restore:conventions\"]').click()")
        b.wait("document.querySelectorAll('[data-k^=\"restore:\"]').length === 0")
        b.js("document.querySelector('[data-k=removed]').click()")

    def test_polls_refresh_and_keep_focus(self):
        b = self.b
        open_kb(b, "entry=flaky-browser-test")
        n = b.js("document.querySelectorAll('.kb-attempt').length")
        b.js("document.querySelector('[data-k=\"outcome:2\"]').focus()")
        conn = kb_db(b)
        try:
            kb.add_attempt(conn, "demo", "flaky-browser-test", "A new idea from a worker.",
                           writer=text_mask.AGENT, prov={"writer": text_mask.AGENT, "author": "worker"})
        finally:
            conn.close()
        b.wait("document.querySelectorAll('.kb-attempt').length === %d" % (n + 1), 15)
        self.assertEqual(b.js("document.activeElement.dataset.k"), "outcome:2")

    def test_feed_row_opens_the_entry(self):
        b = self.b
        b.open("/?project=demo")
        b.wait("document.querySelectorAll('#activity-list a.kb-feed-link').length > 0", 10)
        texts = b.js("[...document.querySelectorAll('#activity-list .feed-text')].map(n => n.textContent)")
        self.assertTrue(any(t.startswith("Attempt ") for t in texts), texts)
        self.assertFalse(any(t.startswith("Edited knowledge") or t.startswith("Linked knowledge") for t in texts))
        href = b.js("document.querySelector('#activity-list a.kb-feed-link').getAttribute('href')")
        self.assertRegex(href, r"^/kb\?project=demo#entry=")
        b.js("document.querySelector('#activity-list a.kb-feed-link').click()")
        b.wait("location.pathname === '/kb' && document.activeElement.id === 'kb-entry-title'")
        self.assertEqual("#" + href.split("#")[1], b.js("location.hash"))

    def test_task_sheet_section(self):
        b = self.b
        b.open("/?project=demo")
        conn = kb_db(b)
        try:
            task = kb.get_entry(conn, "demo", "merge-lock-timeout")["tasks"][0]
        finally:
            conn.close()
        b.js("import('/detail.js').then(m => m.openDetail('demo--%s'))" % task)
        b.wait("!!document.querySelector('.plugin-detail[data-plugin=kb] .kb-sheet-entry')")
        sec = "document.querySelector('.plugin-detail[data-plugin=kb]')"
        self.assertEqual(b.js(sec + ".querySelector('h3').textContent"), "Knowledge")
        self.assertIn("Merge times out on a stale index.lock", b.js(sec + ".innerText"))
        b.js("document.getElementById('kb-sheet-pick').value = 'conventions'")
        b.js(sec + ".querySelector('[data-k=link]').click()")
        b.wait(sec + ".querySelectorAll('.kb-sheet-entry').length === 2")
        self.assertEqual(b.js("document.activeElement.dataset.k"), "unlink:conventions")
        b.key("Enter")
        b.wait(sec + ".querySelectorAll('.kb-sheet-entry').length === 1")
        # The entry link closes the sheet and opens the entry.
        b.js(sec + ".querySelector('.kb-sheet-entry').click()")
        b.wait("location.hash === '#entry=merge-lock-timeout' && !document.getElementById('detail').open")
        b.wait("document.activeElement.id === 'kb-entry-title'")

    def test_layouts_and_screenshots(self):
        b = self.b
        for w, h in ((390, 844), (1024, 768), (1440, 900)):
            for sch in ("light", "dark"):
                with self.subTest(width=w, scheme=sch):
                    b.size(w, h)
                    scheme(b, sch)
                    open_kb(b)
                    self.assertLessEqual(b.js("document.documentElement.scrollWidth - innerWidth"), 0)
                    # Titles read as text (design pass 2): the --fg colour, not the accent.
                    b.wait("document.querySelector('.kb-row-title') !== null")
                    self.assertTrue(b.js(
                        "(() => { const p = document.createElement('span'); p.style.color = 'var(--fg)';"
                        " document.querySelector('.kb').append(p); const fg = getComputedStyle(p).color; p.remove();"
                        " return [...document.querySelectorAll('.kb-row-title')]"
                        ".every(a => getComputedStyle(a).color === fg); })()"))
                    b.shot("kb-list-%d-%s" % (w, sch))
                    open_kb(b, "entry=merge-lock-timeout")
                    b.wait("document.querySelectorAll('.kb-attempt').length === 3")
                    self.assertLessEqual(b.js("document.documentElement.scrollWidth - innerWidth"), 0)
                    # Kind, slug, tags and who added it: one meta line, no dots.
                    facts = b.js("document.querySelector('.kb-meta .kb-facts').textContent")
                    self.assertIn("merge-lock-timeout", facts)
                    self.assertIn("Added by ", facts)
                    self.assertNotIn(" · ", b.js("document.querySelector('.kb-meta').textContent"))
                    side = b.js("(() => { const f = document.querySelectorAll('#kb-attempt-1 .kb-pvo > .kb-field');"
                                " return Math.abs(f[0].getBoundingClientRect().top - f[1].getBoundingClientRect().top) < 2; })()")
                    self.assertEqual(side, w >= 1024)
                    b.shot("kb-entry-%d-%s" % (w, sch))
                    b.js("document.getElementById('kb-attempt-2').scrollIntoView()")
                    b.shot("kb-timeline-%d-%s" % (w, sch))
                    if w == 390:
                        small = b.js("[...document.querySelectorAll('.kb button, .kb a, .kb select, .kb input')]"
                                     ".filter(n => n.getClientRects().length && n.getBoundingClientRect().height < 43.5)"
                                     ".map(n => n.className + ':' + n.textContent.slice(0, 20))")
                        self.assertEqual(small, [])
        scheme(b, "light")

    def test_phone_filters_row_and_simple_view(self):
        b = self.b
        b.size(390, 844)
        b.open("/?project=demo")
        b.js("document.getElementById('filters-toggle').click()")
        self.assertTrue(b.wait(SHOWN % json.dumps(".plugin-nav-row[data-plugin=kb]")))
        b.js("import('/simple-view.js').then(m => m.setSimpleView(true, true))")
        b.wait("document.documentElement.hasAttribute('data-simple')")
        self.assertTrue(b.js(SHOWN % json.dumps(".plugin-nav-row[data-plugin=kb]")))
        b.shot("kb-phone-simple-filters")
        b.js("document.querySelector('.plugin-nav-row[data-plugin=kb]').click()")
        b.wait("location.pathname === '/kb' && document.querySelectorAll('.kb-row').length > 0")
        b.shot("kb-phone-simple-page")
        b.js("import('/simple-view.js').then(m => m.setSimpleView(false, true))")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestKBEmptyInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=10)

    def test_empty_state_explains(self):
        b = self.b
        for w, h, sch in ((1440, 900, "light"), (390, 844, "dark")):
            b.size(w, h)
            scheme(b, sch)
            open_kb(b)
            text = b.js("document.querySelector('.kb-empty').innerText")
            self.assertIn("No knowledge yet", text)
            self.assertIn("Agents fill it as they work", text)
            b.shot("kb-empty-%d-%s" % (w, sch))
        scheme(b, "light")
        b.size(1440, 900)
        # Adding the first entry from the empty state.
        b.js("document.querySelector('[data-k=empty-new]').click()")
        b.wait("document.getElementById('kb-dialog').open")
        b.js("const t = document.querySelector('#kb-dialog input[type=text]'); t.value = 'Where the logs are';"
             " t.dispatchEvent(new Event('input'))")
        self.assertEqual(b.js("document.querySelectorAll('#kb-dialog input[type=text]')[1].value"), "where-the-logs-are")
        b.shot("kb-new-entry-dialog")
        b.js("document.querySelector('#kb-dialog button.primary').click()")
        b.wait("location.hash === '#entry=where-the-logs-are' && !!document.getElementById('kb-entry-title')")
        conn = kb_db(b)
        try:
            e = kb.get_entry(conn, "demo", "where-the-logs-are")
        finally:
            conn.close()
        self.assertEqual((e["created_by"]["writer"], e["created_by"]["host"]), ("user", "board"))


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestKBLargeInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=10, prepare=lambda c: seed_kb(c, n=300, long_attempts=40))

    def test_300_entries_and_40_attempts(self):
        b = self.b
        b.size(1440, 900)
        open_kb(b)
        b.wait("document.querySelectorAll('.kb-row').length === 50")
        self.assertIn("303 entries", b.js("document.querySelector('.kb-count').textContent"))
        b.js("document.querySelector('.kb-more').click()")
        self.assertEqual(b.js("document.querySelectorAll('.kb-row').length"), 100)
        b.js("const q = document.getElementById('kb-q'); q.value = 'recurring 299'; q.dispatchEvent(new Event('input'))")
        b.wait("document.querySelectorAll('.kb-row').length === 1")
        open_kb(b, "entry=flaky-browser-test")
        b.wait("document.querySelectorAll('.kb-attempt').length === 40", 10)
        self.assertEqual(b.js("document.querySelectorAll('.kb-attempt[data-status=pending]').length"), 8)
        self.assertLessEqual(b.js("document.documentElement.scrollWidth - innerWidth"), 0)
        b.shot("kb-entry-40-attempts")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestKBOffInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        def prepare(conn):
            seed_kb(conn)
            state_mod.disable(conn, "kb", "demo")
        cls.b = Browser(cls, n_tasks=10, prepare=prepare)

    def test_absent_when_off(self):
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo")
        b.wait("!!window.fetch && document.querySelectorAll('.card').length > 0")
        time.sleep(1)
        self.assertEqual(b.js("document.querySelectorAll('[data-plugin=kb].plugin-nav, [data-plugin=kb].plugin-nav-row').length"), 0)
        self.assertEqual(b.js("fetch('/api/x/kb/demo').then(r => r.status)"), 404)
        b.key("g")
        b.key("k")
        time.sleep(0.3)
        self.assertEqual(b.js("location.pathname"), "/")
        b.js("document.querySelector('#board .card').click()")
        b.wait("document.getElementById('detail').open")
        time.sleep(0.5)
        self.assertFalse(b.js(SHOWN % json.dumps(".plugin-detail[data-plugin=kb]")))
        b.open("/kb?project=demo")
        b.wait("document.querySelector('main').innerText.indexOf('Page not available') >= 0", 10)
