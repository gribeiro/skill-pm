"""Small board fixes (board-leftovers-4), one class per item; see
changes/board-leftovers-4.md. Static checks always run; the Chrome checks
need PM_BROWSER_TESTS=1 (and Chrome)."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest

from tests import board_files, width_bands
from tests.test_cli import CLITestCase
from tests.test_board_leftovers_3 import BROWSER, Browser as _Browser

read = board_files.read


class Browser(_Browser):
    """The board_leftovers_3 page driver plus touch emulation."""

    def size(self, w, h, touch=False):
        self.cdp.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1,
                      mobile=False)
        self.cdp.call("Emulation.setTouchEmulationEnabled", enabled=touch, maxTouchPoints=5 if touch else 1)

    def shown_order(self, selector):
        return self.js("[...document.querySelectorAll(%s)].filter(n => n.offsetParent && !n.hidden)"
                       ".map(n => n.textContent.trim())" % json.dumps(selector))


class TestModelFormButtonOrder(unittest.TestCase):
    """Settings > Models: the primary button comes last in the form's actions
    and in the API key row."""

    def test_source_order(self):
        js = read("settings-model-build.js")
        self.assertIn('acts.append(test, btn("Close", h.close), save);', js)
        self.assertIn('.after(cancelK, saveK);', js)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestModelFormInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        def prepare(conn):
            from pmtool import models
            models.add_model(conn, "local", "openai-compatible", "gpt-x", base_url="http://127.0.0.1:9/v1")
            models.set_key_state(conn, "local", True, "abcd")
        cls.b = Browser(cls, n_tasks=10, prepare=prepare)

    def test_primary_last(self):
        b = self.b
        b.size(1440, 900)
        b.open("/settings/models?project=demo")
        b.wait("!!document.getElementById('model-add')")
        b.js("document.getElementById('model-add').click()")
        b.wait("!!document.querySelector('.mf-actions .primary')")
        self.assertEqual(b.shown_order(".mf-actions button"), ["Close", "Add model"])
        b.js("[...document.querySelectorAll('.mf-actions button')].filter(n => n.textContent === 'Close')[0].click()")
        b.js("document.querySelector('[data-k=\"edit:local\"]').click()")
        b.wait("document.querySelector('.mf-actions .primary').textContent === 'Save changes'")
        self.assertEqual(b.shown_order(".mf-actions button"), ["Test", "Close", "Save changes"])
        # The API key row: Replace opens it with Cancel, then Save key.
        b.js("[...document.querySelectorAll('.mf-key-hint button')].filter(n => n.textContent === 'Replace')[0].click()")
        b.wait("!document.querySelector('#mf-key').closest('.settings-field').hidden")
        self.assertEqual(b.shown_order(".mf-keybox .settings-field button"), ["Cancel", "Save key"])
        b.shot("model-form-buttons")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestAskTabInChrome(unittest.TestCase):
    """Tab from Send in Ask the PM: focus never reaches the page behind. The
    one stop outside the dialog is the browser's own UI (its address bar in
    a windowed Chrome; the document itself in headless Chrome), as for
    every modal <dialog>; the next Tab is back in the dialog."""

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=10)

    def test_tab_cycles_in_the_dialog(self):
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo")
        b.js("import('/ask.js').then(m => m.openAsk({}))")
        b.wait("document.getElementById('ask').open && !!document.getElementById('ask-send')")
        b.js("document.getElementById('ask-send').focus()")
        where = ("(() => { const a = document.activeElement;"
                 " return a === document.body ? 'browser' : a.closest('#ask') ? 'dialog' : 'page:' + a.id; })()")
        seen = []
        for _ in range(8):
            b.key("Tab")
            seen.append(b.js(where))
        self.assertEqual([w for w in seen if w.startswith("page")], [], seen)
        self.assertLessEqual(seen.count("browser"), 2, seen)
        for i, w in enumerate(seen[:-1]):
            if w == "browser":
                self.assertEqual(seen[i + 1], "dialog", seen)
        b.key("Escape")


class TestPluginTestsStartWithoutAKernel(unittest.TestCase):
    """test_plugin_builtin.TestCliCost failed when it ran in the same
    process after a test that started a board server (test_board_settings):
    the server's plugin kernel stayed, so boot.wanted() was True.
    PluginTestCase now starts from no kernel."""

    def test_after_a_leftover_kernel(self):
        import io
        from unittest import mock
        from pmtool.plugins import kernel
        from tests import test_plugin_builtin
        import tempfile
        tmp = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, tmp, True)
        with mock.patch.dict("os.environ", {"PM_HOME": tmp, "PM_DB": tmp + "/pm.db"}):
            kernel.current("server")
        self.addCleanup(kernel.reset)
        self.assertIsNotNone(kernel.peek())
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(test_plugin_builtin.TestCliCost)
        result = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)
        self.assertTrue(result.wasSuccessful(), result.failures + result.errors)


# ---------------------------------------------------------------- the feed

def run_feed(events):
    """[[id, inFeed, sentence], ...] for `events`, from the real feed.js,
    feed-rows.js and requests.js in node (as tests/test_feed_noise.py)."""
    def rewrite(text):
        for mod in ("core", "state", "keys", "cmdk", "header-icons", "feed-rows", "runs", "feed"):
            text = text.replace('from "/%s.js"' % mod, 'from "./%s.mjs"' % mod)
        return text
    tmp = tempfile.mkdtemp()
    try:
        files = {
            "state.mjs": read("state.js"),
            "core.mjs": 'export * from "./state.mjs";\n'
                        "export function api() { return new Promise(function () {}); }\n"
                        "export function showNotice() {}\nexport function syncUrl() {}\n",
            "keys.mjs": "export function announce() {}\n",
            "cmdk.mjs": "export function registerCommand() {}\n",
            "header-icons.mjs": "export function headerIcon() { return null; }\n",
            "runs.mjs": "export function duration(s) { return s + 's'; }\n",
            "feed-quiet.mjs": rewrite(read("feed-quiet.js")),
            "feed-rows.mjs": rewrite(read("feed-rows.js")),
            "requests.mjs": rewrite(read("requests.js")),
            "feed.mjs": rewrite(read("feed.js")),
            "plugin-events.mjs": rewrite(read("plugin-events.js")),
            "project-rename.mjs": rewrite(read("project-rename.js")),
            "squad-actions-feed.mjs": rewrite(read("squad-actions-feed.js")),
            "lan-actions-feed.mjs": rewrite(read("lan-actions-feed.js")),
            "run.mjs": "globalThis.document = { getElementById() { return null; } };\n"
                       'await import("./feed-quiet.mjs"); await import("./feed-rows.mjs");\n'
                       'await import("./requests.mjs");\n'
                       'await import("./plugin-events.mjs"); await import("./project-rename.mjs");\n'
                       'await import("./squad-actions-feed.mjs"); await import("./lan-actions-feed.mjs");\n'
                       'const feed = await import("./feed.mjs");\n'
                       "const evs = JSON.parse(process.argv[2]);\n"
                       "console.log(JSON.stringify(evs.map(e => [e.id, feed.inFeed(e), feed.describeEvent(e, e.title)])));\n",
        }
        for name, text in files.items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs"), json.dumps(events)],
                             capture_output=True, text=True, timeout=30, cwd=tmp)
        if res.returncode:
            raise AssertionError(res.stderr)
        return json.loads(res.stdout)
    finally:
        shutil.rmtree(tmp, True)


NODE = shutil.which("node")


def ev(i, kind, data=None, slug=None):
    return {"id": i, "ts": "2026-11-26T22:13:%02dZ" % (i % 60), "project": "demo", "kind": kind,
            "task_id": "demo--" + slug if slug else None, "data": data or {}}


def shown(events):
    return [r[0] for r in run_feed(events) if r[1]]


@unittest.skipUnless(NODE, "node is not installed")
class TestFeedTwins(unittest.TestCase):
    """One Activity feed row per thing that happened: a bookkeeping twin of
    the row next to it gets none (feed-rows.js)."""

    def test_a_triage_accept_is_one_row(self):
        from pmtool import db, triage
        conn = db.connect(":memory:")
        self.addCleanup(conn.close)
        db.upsert_project(conn, "demo")
        it = triage.add_item(conn, "demo", "Found a bug", "Detail.", source="worker")
        triage.accept(conn, "demo", it["id"])
        events = [e for e in db.list_events(conn, "demo", limit=10) if e["kind"] in ("task_add", "triage_accept")]
        self.assertEqual(sorted(e["kind"] for e in events), ["task_add", "triage_accept"])
        add = [e for e in events if e["kind"] == "task_add"][0]
        self.assertEqual(add["data"]["via"], "triage_accept")
        self.assertEqual(shown([ev(1, "task_add", add["data"], "found-a-bug"),
                                ev(2, "task_add", {"priority": "P1", "owner": "pm"}, "other")]), [2])


    def test_a_triage_duplicate_is_one_row(self):
        from pmtool import comments, db, triage
        conn = db.connect(":memory:")
        self.addCleanup(conn.close)
        db.upsert_project(conn, "demo")
        db.add_task(conn, "demo", "orig", "Original")
        it = triage.add_item(conn, "demo", "Same bug", "Detail.", source="worker")
        triage.duplicate(conn, "demo", it["id"], "orig")
        (c,) = [e for e in db.list_events(conn, "demo", limit=10) if e["kind"] == "comment_add"]
        self.assertEqual(c["data"]["via"], "triage_duplicate")
        mine = comments.add_comment(conn, "demo", "orig", "A real comment", author="pm")
        (c2,) = [e for e in db.list_events(conn, "demo", limit=10)
                 if e["kind"] == "comment_add" and e["data"]["comment"] == mine["id"]]
        self.assertNotIn("via", c2["data"])
        self.assertEqual(shown([ev(1, "comment_add", c["data"], "orig"), ev(2, "comment_add", c2["data"], "orig")]),
                         [2])


    def test_a_merge_and_its_push_are_one_row(self):
        rows = run_feed([ev(1, "merge", {"into": "main", "merge_sha": "abc1234"}, "alpha"),
                         ev(2, "push", {"branch": "main", "remote": "origin", "merge_sha": "abc1234"}, "alpha"),
                         ev(3, "push_failed", {"branch": "main", "remote": "origin", "error": "rejected"}, "alpha"),
                         ev(4, "push_resumed", {})])
        self.assertEqual([r[0] for r in rows if r[1]], [1, 3, 4])
        self.assertTrue(rows[2][2].startswith("Push of main to origin failed"), rows[2][2])


    def test_gc_gets_no_row(self):
        rows = run_feed([ev(1, "gc", {"removed": ["/w/a"], "kept": 2, "branches_deleted": ["pm/a"]}),
                         ev(2, "merge", {"into": "main"}, "a")])
        self.assertEqual([r[0] for r in rows if r[1]], [2])
        self.assertTrue(rows[0][2].startswith("Cleaned up worktrees: 1 removed"), rows[0][2])  # pm log's words


class TestSheetLeavesRunEventsOut(unittest.TestCase):
    def test_source(self):
        self.assertIn('ev.kind === "run_transcript"', read("runs.js"))
        self.assertIn("return !isRunEvent(ev); });", read("detail.js"))


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestSheetLeavesRunEventsOutInChrome(unittest.TestCase):
    """The task sheet's event list has no run_transcript rows (the Runs table
    and the Transcript section tell them), as it had no run_start/finish."""

    @classmethod
    def setUpClass(cls):
        def prepare(conn):
            from pmtool import db
            t = db.list_tasks(conn, "demo")[0]
            cls.slug = t["slug"]
            db.log_event(conn, "demo", "note", t["id"], {"text": "A note"})
            db.log_event(conn, "demo", "run_transcript", t["id"], {"run": 1, "transcript": "/x.jsonl"})
        cls.b = Browser(cls, n_tasks=10, prepare=prepare)

    def test_no_transcript_rows(self):
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo")
        b.js("import('/detail.js').then(m => m.openDetail('demo--%s'))" % self.slug)
        b.wait("document.querySelectorAll('#detail-events li').length > 0 && "
               "/A note/.test(document.getElementById('detail-events').textContent)")
        text = b.js("document.getElementById('detail-events').textContent")
        self.assertNotIn("ranscript", text)


def req_update(i, changes):
    return ev(i, "request_update", {"request": 4, "changes": changes})


def req_message(i, author, kind=None, text=""):
    return ev(i, "request_message", {"request": 4, "author": author, "message": i,
                                     "preview": '{"kind": "%s", "x": 1}' % kind if kind else text})


# One or more events of every kind the Inbox words (inbox_feed.sentence).
SAMPLES = [
    ev(1, "merge", {"into": "main", "merge_sha": "abcdef1234", "tests": {"returncode": 0}, "warnings": ["w"]}, "a"),
    ev(2, "merge", {"base": "main", "tests": {"returncode": 2}}, "a"),
    ev(3, "status", {"from": "in_progress", "to": "review", "changes": {"owner": {"old": "pm", "new": "you"}}}, "a"),
    ev(4, "status", {"from": "review", "to": "blocked"}, "a"),
    ev(5, "update", {"changes": {"priority": {"old": "P1", "new": "P0"}, "notes": {"old": "", "new": "x"}}}, "a"),
    ev(6, "update", {}, "a"),
    ev(7, "run_finish", {"run": 2, "outcome": "failed", "verdict": "tests broke"}, "a"),
    ev(8, "comment_add", {"author": "pm", "preview": "Please look at this " * 12}, "a"),
    ev(9, "comment_add", {"author": "worker"}, "a"),
    ev(10, "task_add", {"priority": "P1", "owner": "pm", "sprint": "Sprint 3", "squad": "qa",
                        "labels": ["qa", "bug"]}, "a"),
    ev(11, "push_failed", {"branch": "main", "remote": "origin", "error": "rejected"}),
    ev(12, "plugin_veto", {"plugin": "gate", "action": "merge", "reason": "no"}, "a"),
    ev(13, "plugin_veto", {"plugin": "gate", "action": "integrate", "squad": "qa", "target": "main"}),
    ev(14, "plugin_veto", {"plugin": "gate", "action": "run_start"}, "a"),
    ev(17, "sprint_close", {"sprint": "Sprint 3", "done": ["a", "b"], "carried": ["c"], "carried_to": "Sprint 4",
                            "blocked": ["d"]}),
    ev(18, "sprint_start", {"sprint": "Sprint 4"}),
    ev(15, "squad_exit", {"squad": "qa", "result": {"subtype": "error_max_turns", "is_error": True}}),
    ev(16, "squad_stop", {"squad": "qa"}),
    ev(19, "project_rename", {"from": "old", "to": "new"}),
    req_update(20, {"status": {"new": "new", "old": "working"}, "task_slugs": {"new": ["a", "b"], "old": []}}),
    req_update(21, {"status": {"new": "answered", "old": "working"}}),
    req_update(22, {"status": {"new": "new", "old": "working"}}),
    req_update(23, {"status": {"new": "planned", "old": "new"}, "task_slugs": {"new": ["a"], "old": []}}),
    req_update(24, {"status": {"new": "declined", "old": "new"}}),
    req_update(25, {"status": {"new": "new", "old": "answered"}}),
    req_update(26, {"task_slugs": {"new": ["a", "b"], "old": ["a"]}}),
    req_update(27, {"reply": {"preview": "ok"}}),
    req_update(28, {"cost_usd": {"new": 1, "old": None}}),
    req_message(29, "assistant", "questions"),
    req_message(30, "assistant", "result"),
    req_message(31, "assistant", "failed"),
    req_message(32, "pm", text="Picked up."),
    req_message(33, "you", text="More detail."),
    # Sprint changes: names that say "sprint" already lose the key, others keep it.
    ev(34, "update", {"changes": {"owner": {"old": "pm", "new": "you"},
                                  "sprint": {"old": "Sprint 1", "new": "Sprint 2"}}}, "a"),
    ev(35, "status", {"from": "backlog", "to": "in_progress",
                      "changes": {"sprint": {"old": None, "new": "Sprint 2"}}}, "a"),
    ev(36, "update", {"changes": {"sprint": {"old": "Sprint 2", "new": None}}}, "a"),
    ev(37, "update", {"changes": {"sprint": {"old": "S2", "new": "S3"}}}, "a"),
    # pm request close (via: "close"): its row even when the status stays
    # the same, the note it writes, a close of a request the assistant had.
    ev(38, "request_update", {"request": 4, "changes": {}, "via": "close", "status": "planned"}),
    ev(39, "request_update", {"request": 4, "via": "close", "status": "declined",
                              "changes": {"status": {"new": "declined", "old": "planned"}}}),
    ev(40, "request_update", {"request": 4, "via": "close", "status": "answered",
                              "changes": {"task_slugs": {"new": ["a"], "old": []}}}),
    ev(41, "request_update", {"request": 4, "via": "close", "status": "planned",
                              "changes": {"status": {"new": "planned", "old": "working"}}}),
    ev(42, "request_message", {"request": 4, "author": "pm", "message": 42, "via": "close",
                               "preview": "Closed as planned (tasks: a)."}),
    # A goal request (request_goal.py): handed to the PM, then planned as
    # a sprint (pm request close --sprint), with or without its tasks.
    ev(43, "request_update", {"request": 4, "via": "result", "status": "new", "goal": "Offline mode",
                              "changes": {"status": {"new": "new", "old": "working"}}}),
    ev(44, "request_update", {"request": 4, "via": "result", "status": "new", "goal": "Offline mode",
                              "changes": {}}),
    ev(45, "request_update", {"request": 4, "via": "close", "status": "planned", "sprint": "Offline mode",
                              "tasks": ["a", "b"], "changes": {"status": {"new": "planned", "old": "new"},
                                                               "task_slugs": {"new": ["a", "b"], "old": []}}}),
    ev(46, "request_update", {"request": 4, "via": "close", "status": "planned", "sprint": "Sprint 9",
                              "tasks": ["a"], "changes": {}}),
    ev(47, "request_update", {"request": 4, "via": "close", "status": "planned", "sprint": "S2",
                              "tasks": [], "changes": {}}),
    ev(48, "request_message", {"request": 4, "author": "pm", "message": 48, "via": "close",
                               "preview": '{"kind": "plan", "sprint": "S2", "tasks": []}'}),
    # Squad leads started, stopped or resumed from the board (squad_board),
    # from a device on the network too, and that device's lan_action.
    ev(49, "squad_board", {"squad": "api", "action": "start", "ok": True, "pid": 4242}),
    ev(50, "squad_board", {"squad": "api", "action": "stop", "ok": True, "was_running": False}),
    ev(51, "squad_board", {"squad": "api", "action": "resume", "ok": False, "text": "No session.",
                           "device": {"addr": "192.168.1.30"}}),
    ev(52, "squad_board", {"squad": "api", "action": "stop", "ok": True, "pid": 7,
                           "device": {"addr": "192.168.1.30"}}),
    ev(53, "lan_action", {"action": "squad_start", "what": "started the lead of squad api",
                          "device": {"addr": "192.168.1.30", "browser": "Phone"}}),
]
for _e in SAMPLES:
    _e["title"] = "Fix the login page" if _e["task_id"] else None


@unittest.skipUnless(NODE, "node is not installed")
class TestInboxWordsAgreeWithTheFeed(unittest.TestCase):
    """The Inbox (pmtool/inbox_feed.py, sentence()) says an event in the
    Activity feed's words (static/feed.js describeEvent() and the feature
    modules' eventKind sentences): one sample of each kind it words."""

    def test_same_sentences(self):
        from pmtool import inbox_feed
        feed = {r[0]: r[2] for r in run_feed(SAMPLES)}
        for e in SAMPLES:
            with self.subTest(id=e["id"], kind=e["kind"]):
                self.assertEqual(inbox_feed.sentence(e, e["title"]), feed[e["id"]])

    def test_every_kind_is_sampled(self):
        import inspect
        from pmtool import inbox_feed
        src = inspect.getsource(inbox_feed.sentence)
        kinds = set(re.findall(r'k == "(\w+)"', src)) | set(inbox_feed.SQUAD_VERB)
        sampled = {e["kind"] for e in SAMPLES}
        self.assertEqual(kinds - sampled, set())


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestSprintChangeRendersEveryFeature(unittest.TestCase):
    """Changing the Sprint picker (or Needs you) runs every feature's render
    hook, not only the board's: cards selected right after it stay
    selected at the next full render (bulk-edit.js keyed its selection to
    the sprint it last rendered)."""

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=30)

    def test_selection_survives_the_next_render(self):
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo")
        picked = b.js("""(() => { const s = document.getElementById('sprint');
          const o = [...s.options].find(o => o.value === '');  // All sprints
          s.value = o.value; s.dispatchEvent(new Event('change')); return o.value; })()""")
        self.assertEqual(picked, "")
        ids = b.js("""(async () => { const be = await import('/bulk-edit.js');
          const ids = [...document.querySelectorAll('#board .card')].slice(0, 2).map(n => n.dataset.id);
          ids.forEach(id => be.toggleCard(id)); return ids; })()""")
        self.assertEqual(len(ids), 2)
        b.wait("document.querySelectorAll('#board .card.bulk-selected').length === 2")
        b.js("import('/core.js').then(c => c.ui.render())")
        time.sleep(0.2)
        self.assertEqual(b.js("import('/bulk-edit.js').then(be => be.selectedIds().length)"), 2)
        self.assertEqual(b.js("document.querySelectorAll('#board .card.bulk-selected').length"), 2)
        b.js("import('/bulk-edit.js').then(be => be.clearSelection(true))")


RECTS = """JSON.stringify(Object.fromEntries(%s.map(i => { const n = document.getElementById(i);
  const r = n.getBoundingClientRect(); const shown = !n.hidden && getComputedStyle(n).display !== 'none' && r.width > 0;
  return [i, shown ? [r.top, r.bottom, r.left, r.right] : null]; })))"""


def apart(a, b):
    return a[1] <= b[0] or b[1] <= a[0] or a[3] <= b[2] or b[3] <= a[2]


def phone(b):
    b.cdp.call("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=2, mobile=True)
    b.cdp.call("Emulation.setTouchEmulationEnabled", enabled=True, maxTouchPoints=5)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestPhoneBottomInChrome(unittest.TestCase):
    """On a phone the undo toast, shown without the selection bar, sits
    above the floating Ask the PM button, not over it; the bulk confirm
    row reads Cancel, then Move, on one line."""

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=20)

    def test_toast_above_the_button(self):
        b = self.b
        phone(b)
        b.open("/?project=demo")
        b.js("import('/undo.js').then(u => u.say('Moved a task to Review'))")
        b.wait("!document.getElementById('undo-toast').hidden")
        # Its entry animation settles (it rises 8 px).
        b.wait("document.getElementById('undo-toast').getAnimations().length === 0")
        g = json.loads(b.js(RECTS % '["undo-toast", "new-task-fab"]'))
        self.assertIsNotNone(g["new-task-fab"])
        self.assertTrue(apart(g["undo-toast"], g["new-task-fab"]), g)
        self.assertLessEqual(g["undo-toast"][1], g["new-task-fab"][0] - 8, g)
        b.shot("phone-toast")
        # Where the button is hidden (the Inbox), the toast keeps the bottom.
        b.open("/inbox?project=demo")
        b.js("import('/undo.js').then(u => u.say('Read'))")
        b.wait("!document.getElementById('undo-toast').hidden")
        time.sleep(0.3)
        g = json.loads(b.js(RECTS % '["undo-toast", "new-task-fab"]'))
        self.assertIsNone(g["new-task-fab"])
        self.assertGreater(g["undo-toast"][1], 844 - 40, g)


    def test_bulk_confirm_cancel_then_move(self):
        b = self.b
        phone(b)
        b.open("/?project=demo")
        b.js("""(async () => { const be = await import('/bulk-edit.js'), bw = await import('/bulk-write.js');
          be.clearSelection(true);
          [...document.querySelectorAll('#board .card')].slice(0, 13).forEach(n => be.toggleCard(n.dataset.id));
          bw.batchEdit(be.selectedIds(), {status: 'review'}); })()""")
        b.wait("!document.querySelector('.bulk-confirm').hidden")
        time.sleep(0.3)
        r = b.js("JSON.stringify([...document.querySelectorAll('.bulk-confirm button')].map(n => {"
                 " const r = n.getBoundingClientRect(); return [n.className, r.top, r.left, r.height,"
                 " parseFloat(getComputedStyle(n).lineHeight) || 20]; }))")
        (no, no_top, no_left, no_h, _), (ok, ok_top, ok_left, ok_h, _) = json.loads(r)
        self.assertEqual((no, ok), ("bulk-no", "bulk-ok"))
        self.assertAlmostEqual(no_top, ok_top, delta=1)   # one row
        self.assertLess(no_left, ok_left)                 # Cancel, then Move
        self.assertLessEqual(max(no_h, ok_h), 48)         # neither wraps
        b.shot("phone-bulk-confirm")
        b.js("document.querySelector('.bulk-confirm .bulk-no').click()")
        b.js("import('/bulk-edit.js').then(be => be.clearSelection(true))")


class TestSprintAddSaysItOnce(CLITestCase):
    def test_no_doubled_word(self):
        self.assertEqual(self.ok("-p", "demo", "sprint", "add", "Sprint 9").strip(), "added Sprint 9 (planned)")
        self.assertEqual(self.ok("-p", "demo", "sprint", "add", "S2", "--goal", "g").strip(),
                         "added sprint S2 (planned): g")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestTagsEllipsizeInChrome(unittest.TestCase):
    """The shared tag rule (css/002-chips.css): a long project, sprint or
    squad name is cut with an ellipsis, which needs a block box, not the
    chip family's inline-flex."""

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=10)

    def test_block_box_and_clipped(self):
        b = self.b
        b.size(1024, 768)
        b.open("/?project=demo")
        got = b.js("""(() => { const meta = document.querySelector('#board .card .meta');
          const out = {};
          for (const cls of ['tag', 'proj', 'squad-tag', 'sprint-tag']) {
            const n = document.createElement('span'); n.className = cls; n.style.maxWidth = '80px';
            n.textContent = 'A very long name that cannot fit in a card ' + cls; meta.append(n);
            const st = getComputedStyle(n);
            out[cls] = [st.display, st.textOverflow, n.scrollWidth > n.clientWidth];
          }
          return JSON.stringify(out); })()""")
        b.shot("tags-ellipsis")
        for cls, (display, overflow, clipped) in json.loads(got).items():
            with self.subTest(cls=cls):
                self.assertIn(display, ("inline-block", "block"))
                self.assertEqual(overflow, "ellipsis")
                self.assertTrue(clipped)


class TestBurnupCountsAReopenedDuplicate(unittest.TestCase):
    """A task marked a duplicate (done) is out of the burn-up's scope, as it
    is out of the sprint strip's; reopened, both count it again
    (static/sprint.js leaves out only duplicates that are done)."""

    def test_reopened(self):
        from pmtool import burnup, db, relations
        conn = db.connect(":memory:")
        self.addCleanup(conn.close)
        db.upsert_project(conn, "demo")
        db.add_sprint(conn, "demo", "Sprint 1")
        for slug in ("orig", "copy", "other"):
            db.add_task(conn, "demo", slug, slug.title(), sprint="Sprint 1")
        db.start_sprint(conn, "demo", "Sprint 1")
        relations.relate(conn, "demo", "copy", "duplicate", "orig", force=True)
        self.assertEqual(burnup.burnup(conn, "demo")["totals"]["scope"], 2)
        db.update_task(conn, "demo", "copy", status="backlog")  # reopened, still a duplicate_of
        self.assertEqual(db.get_task(conn, "demo", "copy")["duplicate_of"], "orig")
        self.assertEqual(burnup.burnup(conn, "demo")["totals"]["scope"], 3)


class TestInboxQABugIsALeaf(unittest.TestCase):
    """A parent labelled qa + bug that groups QA bugs is not "QA bug
    filed" in the Inbox; its sub-tasks (the bugs) are."""

    def test_parent_is_not_a_bug(self):
        from pmtool import db, inbox_feed, relations
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        from unittest import mock
        with mock.patch.dict(os.environ, {"PM_DB": os.path.join(tmp, "pm.db")}):
            conn = db.connect(os.path.join(tmp, "pm.db"))
            self.addCleanup(conn.close)
            db.upsert_project(conn, "demo", base="main")
            db.add_task(conn, "demo", "qa-fixes", "Fix the QA bugs", labels=["qa", "bug"])
            db.add_task(conn, "demo", "logo", "Logo overlaps", labels=["qa", "bug"])
            db.add_task(conn, "demo", "menu", "Menu cut off", labels=["qa", "bug"])
            relations.set_parent(conn, "demo", "logo", "qa-fixes")
            relations.set_parent(conn, "demo", "menu", "qa-fixes")
            items = {i["key"]: i for i in inbox_feed.build(conn, "demo")[0]}
        self.assertNotIn("task:qa-fixes", items)
        self.assertEqual(items["task:logo"]["title"], "QA bug filed: Logo overlaps")
        self.assertEqual(items["task:menu"]["kind"], "qa_bug")


HEADER_ROWS = """(() => { const bar = document.querySelector('header.top .bar'), tops = [];
  for (const c of bar.children) {
    if (c.hidden || getComputedStyle(c).display === 'none') continue;
    const r = c.getBoundingClientRect(); if (r.width < 2) continue;
    const m = (r.top + r.bottom) / 2; if (!tops.some(t => Math.abs(t - m) < 12)) tops.push(m);
  }
  return { rows: tops.length, overflow: document.documentElement.scrollWidth > innerWidth }; })()"""

# Three-digit Needs you and Inbox counts, Triage's new count and a Requests
# count, all at once (the widest the row gets).
BIG_COUNTS = """(() => { document.querySelectorAll('#needs .count, #inbox-open .count').forEach(n => { n.textContent = '999'; n.hidden = false; });
  const t = document.querySelector('.triage-open'); t.hidden = false; t.classList.add('has-new');
  t.querySelector('.count').textContent = '99'; t.querySelector('.count').hidden = false;
  const r = document.querySelector('#requests-toggle .count'); if (r) { r.textContent = '3'; r.hidden = false; }
  return true; })()"""


# Two-digit counts on Needs you, Inbox, Triage (new items) and Requests:
# the most ordinary content puts in the row.
TWO_DIGIT_COUNTS = BIG_COUNTS.replace("'999'", "'99'").replace("'3'", "'99'")

WORDS = """(() => { const bar = document.querySelector('header.top .bar');
  const shown = s => { const n = document.querySelector(s);
    return !!n && getComputedStyle(n).position === 'static' && n.getBoundingClientRect().width > 20; };
  return { words: [shown('.inbox-label'), shown('.triage-open-text'), shown('.requests-label')],
           room: bar.getAttribute('data-room') || '' }; })()"""


class TestHeaderOneRowStatic(unittest.TestCase):
    def test_rules(self):
        css = read("css/490-touch-header.css")
        self.assertIn("(pointer: coarse) and (min-width: 1440px) and (max-width: 1599px)", css)
        self.assertIn("(pointer: coarse) and (min-width: 641px) and (max-width: 1279px)", css)
        self.assertIn("/css/490-touch-header.css", board_files.board_assets.stylesheets())


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestHeaderOneRowInChrome(unittest.TestCase):
    """One header row at every width from 1024 px, with a mouse and on a
    touch screen, with the widest counts (the touch header wrapped at
    1440 px, and at 1024 px with three-digit counts)."""

    @classmethod
    def setUpClass(cls):
        def prepare(conn):
            # Ordinary names (s20-header-and-phone): a second project of 14
            # characters ("All projects" in the picker, which is as wide as
            # its longest name) and an active sprint of 22.
            from pmtool import db
            db.upsert_project(conn, "clinic-booking", goal="g")
            db.add_sprint(conn, "demo", "Reminders and waitlist")
            db.close_sprint(conn, "demo", db.active_sprint(conn, "demo")["name"], carry_to="Reminders and waitlist")
            db.start_sprint(conn, "demo", "Reminders and waitlist")
        cls.b = Browser(cls, n_tasks=30, prepare=prepare)

    def test_one_row(self):
        # A fresh load at the first width of each JavaScript band, a resize
        # for the others (tests/width_bands.py; from 1024 px it is one
        # band): 6 loads instead of 30. The counts are set again after each
        # resize, as after each load.
        b = self.b
        for touch in (False, True):
            for path in ("/", "/squads", "/inbox"):
                for w, fresh in width_bands.steps((1024, 1280, 1366, 1440, 1600)):
                    with self.subTest(touch=touch, width=w, path=path):
                        if fresh:
                            b.size(w, 900, touch=touch)
                            b.open(path + "?project=demo")
                        else:
                            width_bands.resize(b, w)
                        b.js(BIG_COUNTS)
                        got = b.js(HEADER_ROWS)
                        if path == "/" and w in (1024, 1440):
                            b.shot("header-%s-%d" % ("touch" if touch else "mouse", w))
                        self.assertEqual(got, {"rows": 1, "overflow": False})
                        if touch:
                            small = b.js("[...document.querySelectorAll('header.top .bar :is(button, a, select)')]"
                                         ".filter(n => n.offsetParent && n.getBoundingClientRect().width > 2"
                                         " && !n.closest('h1') && n.getBoundingClientRect().height < 43.5).map(n => n.id)")
                            self.assertEqual(small, [])
    def test_words_rule(self):
        """Inbox, Triage and Requests show their words all three or none.
        With ordinary content (a project name of 14 characters, a sprint
        name of 22, counts up to two digits, the default view links, no
        plugin links) they show at 1440 px and wider with a mouse, 1600 px
        and wider on touch (s20-header-and-phone: the PM's decision;
        nav-room.js takes Show closed and the pickers' names, down to 8rem,
        before them). With unusual content (three-digit
        counts) they may give way, but only in the header's order: every
        step before "words" in nav-room.js's STEPS is taken first."""
        b = self.b
        steps = re.search(r"export var STEPS = (\[.*?\]);", read("nav-room.js")).group(1)
        steps = json.loads(steps)
        before = steps[:steps.index("words")]
        # One load per JavaScript band (tests/width_bands.py), a resize for
        # the other widths: 2 loads instead of 20. Both contents set the
        # same counts (TWO_DIGIT_COUNTS is BIG_COUNTS with other numbers),
        # so the one set before never shows through.
        for touch in (False, True):
            pointer = "touch" if touch else "mouse"
            for w, fresh in width_bands.steps((1280, 1366, 1440, 1600, 1920)):
                for content, counts in (("ordinary", TWO_DIGIT_COUNTS), ("three-digit counts", BIG_COUNTS)):
                    where = "%d px, %s, %s" % (w, pointer, content)
                    with self.subTest(width=w, pointer=pointer, content=content):
                        if fresh:
                            b.size(w, 900, touch=touch)
                            b.open("/?project=demo")
                            fresh = False
                        else:
                            width_bands.resize(b, w)
                        b.js(counts)
                        time.sleep(0.15)  # the fit runs on the next frame after a header change
                        got = b.js(WORDS)
                        self.assertIn(got["words"], ([True] * 3, [False] * 3),
                                      "%s: Inbox, Triage and Requests words all or none, got %s" % (where, got))
                        room = got["room"].split()
                        self.assertEqual(room, steps[:len(room)], "%s: the steps are taken in order" % where)
                        wide = 1600 if touch else 1440
                        if w >= wide and content == "ordinary":
                            self.assertEqual(got["words"], [True] * 3,
                                             "%s: the words show from %d px with ordinary content (room: %s)"
                                             % (where, wide, got["room"]))
                        if w < wide:
                            self.assertEqual(got["words"], [False] * 3, "%s: no words below %d px" % (where, wide))
                        elif not got["words"][0]:
                            self.assertIn("words", room, "%s: the words go only as a step" % where)
                            for step in before:
                                self.assertIn(step, room, "%s: %r gives way before the words" % (where, step))
                        self.assertEqual(b.js(HEADER_ROWS), {"rows": 1, "overflow": False}, where)
                        if not touch and w in (1280, 1440) and content == "ordinary":
                            b.shot("header-words-%s-%d" % (pointer, w))
    def test_names_stay(self):
        # The names stay when the words go.
        b = self.b
        b.size(1024, 900, touch=True)
        b.open("/?project=demo")
        self.assertIn("Needs you", b.js("document.getElementById('needs').textContent"))
        self.assertIn("Inbox", b.js("document.getElementById('inbox-open').textContent"))


if __name__ == "__main__":
    unittest.main()
