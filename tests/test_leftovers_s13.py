"""Sprint 13 leftovers (leftovers-s13): small fixes, one test class each."""

import json
import os
import re
import subprocess
import time
import unittest

from pmtool import db, inbox_feed
from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import NODE, Browser, ev, run_feed
from tests.test_qa import P, QATestCase
from tests.test_request_assistant import CLICase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class QADeliveredUsesDuplicateRule(QATestCase):
    """qa.py's delivered list leaves out only a done duplicate
    (db.done_duplicate), so a reopened duplicate is listed."""

    def close_then_mark_duplicate(self):
        self.sprint_with_work()
        self.ok(*P, "sprint", "close")
        self.ok(*P, "project", "set", "--qa")
        self.ok(*P, "task", "relate", "logout", "duplicate", "login")

    def test_done_duplicate_left_out(self):
        self.close_then_mark_duplicate()
        q = self.pm_j("qa", "plan", "Sprint 1")
        self.assertEqual(q["delivered"], ["login"])

    def test_reopened_duplicate_listed(self):
        self.close_then_mark_duplicate()
        self.ok(*P, "task", "move", "logout", "backlog")
        q = self.pm_j("qa", "plan", "Sprint 1")
        self.assertEqual(sorted(q["delivered"]), ["login", "logout"])


# pm request result's request_update (via: "result") on a request nobody
# was working on, and on one the assistant was working on.
RESULT_SAMPLES = [
    ev(1, "request_update", {"request": 4, "via": "result", "status": "planned",
                             "changes": {"status": {"new": "planned", "old": "new"},
                                         "task_slugs": {"new": ["a", "b"], "old": []}}}),
    ev(2, "request_update", {"request": 4, "via": "result", "status": "answered",
                             "changes": {"status": {"new": "answered", "old": "new"}}}),
    ev(3, "request_update", {"request": 4, "via": "result", "status": "answered",
                             "changes": {}}),
    ev(4, "request_update", {"request": 4, "via": "result", "status": "planned",
                             "changes": {"status": {"new": "planned", "old": "working"},
                                         "task_slugs": {"new": ["a"], "old": []}}}),
]
for _e in RESULT_SAMPLES:
    _e["title"] = None


class ResultWithoutAssistantIsNotAClose(CLICase):
    """pm request result on a request no assistant is working on (the
    --no-assistant path) reads "Result filed for request N", not "closed"."""

    def test_feed_sentence(self):
        rid = self.add("Make the export faster", "--no-assistant")
        self.ok(*self.P, "task", "add", "faster-export", "Faster export",
                "--label", "from-user")
        self.pj("request", "result", str(rid), "--data", json.dumps(
            {"understood": "You want a faster export.",
             "tasks": ["faster-export"]}))
        conn = db.connect()
        try:
            e = [e for e in db.list_events(conn, "demo")
                 if e["kind"] == "request_update"][-1]
        finally:
            conn.close()
        self.assertEqual(inbox_feed.sentence(e, None),
                         "Result filed for request %d: 1 task" % rid)

    def test_python_words(self):
        said = [inbox_feed.request_update_text(e["data"])
                for e in RESULT_SAMPLES]
        self.assertEqual(said, [
            "Result filed for request 4: 2 tasks",
            "Result filed for request 4",
            "Result filed for request 4",
            "The PM assistant filed 1 task for request 4"])


@unittest.skipUnless(NODE, "node is not installed")
class ResultWordsAgreeWithTheFeed(unittest.TestCase):
    """The Inbox (inbox_feed.py) and the feed (feed-rows.js) agree."""

    def test_same_sentences(self):
        feed = {r[0]: r[2] for r in run_feed(RESULT_SAMPLES)}
        for e in RESULT_SAMPLES:
            with self.subTest(id=e["id"]):
                self.assertEqual(inbox_feed.sentence(e, None), feed[e["id"]])


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestComboboxClickAfterEscapeInChrome(unittest.TestCase):
    """After Escape closes a combobox, clicking the focused box reopens it
    with its text selected, as the first focus does (typing replaces it)."""

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=10)

    def selected(self):
        return self.b.js("(function () { var i = document.getElementById('sprint-combo');"
                         " return [i.getAttribute('aria-expanded'), i.selectionStart, i.selectionEnd,"
                         " i.value.length, document.activeElement === i]; })()")

    def test_click_after_escape_selects_all(self):
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo")
        b.wait("!!document.getElementById('sprint-combo')")
        b.wait("document.getElementById('sprint').options.length > 1")
        x, y = b.center("#sprint-combo")
        b.click(x, y)
        b.wait("document.getElementById('sprint-combo').getAttribute('aria-expanded') === 'true'")
        time.sleep(0.2)
        st = self.selected()
        self.assertEqual((st[1], st[2]), (0, st[3]))
        self.assertGreater(st[3], 0)
        b.key("Escape")
        b.wait("document.getElementById('sprint-combo').getAttribute('aria-expanded') === 'false'")
        for i in range(2):  # twice: the second click closes, then reopens
            with self.subTest(round=i):
                b.click(x + 10, y)
                b.wait("document.getElementById('sprint-combo').getAttribute('aria-expanded') === 'true'")
                time.sleep(0.2)
                st = self.selected()
                self.assertTrue(st[4])
                self.assertEqual((st[1], st[2]), (0, st[3]))
                b.key("Escape")
                b.wait("document.getElementById('sprint-combo').getAttribute('aria-expanded') === 'false'")


# "<text>" + err.message (or + (e && e.message)), and err.message + "<text>":
# a caller wording an API error by hand, which says "Couldn't X: Couldn't
# reach the board server. ..." when no answer came.
PREFIXED = re.compile(r'''["'”]\s*\+\s*\(*\s*(?:[A-Za-z_$][\w$]*\s*&&\s*)?'''
                      r'''[A-Za-z_$][\w$]*\.message\b''')
SUFFIXED = re.compile(r'''\b(?:err|e|x|error|ex)\.message\s*\+\s*["']''')
GUARD = re.compile(r"\b(\w+)\.network \? ")
# Not API errors: a plugin's own exception (plugins.js reportPluginError).
NOT_API = {("plugins.js", 'failures[name] = what + ": " + ((e && e.message) || String(e));')}


class NetworkErrorsSayOneSentence(unittest.TestCase):
    """An error marked err.network (api.js) reads as its own sentence alone:
    every caller words API errors with errorText()."""

    def test_no_caller_prefixes_an_error_by_hand(self):
        root = os.path.join(ROOT, "pmtool", "static")
        found = []
        for dirpath, _, names in os.walk(root):
            for n in sorted(names):
                if not n.endswith(".js"):
                    continue
                with open(os.path.join(dirpath, n), encoding="utf-8") as f:
                    lines = f.read().split("\n")
                for i, line in enumerate(lines):
                    if not (PREFIXED.search(line) or SUFFIXED.search(line)):
                        continue
                    # errorText()'s rule written out, in a module a Node test
                    # loads with stubs that don't have it (feed.js, route.js,
                    # prefs.js, display.js, settings-board.js).
                    if GUARD.search(line) or GUARD.search(lines[i - 1] if i else ""):
                        continue
                    if (n, line.strip()) not in NOT_API:
                        found.append("%s:%d: %s" % (n, i + 1, line.strip()))
        self.assertEqual(found, [], "word these with errorText() from /core.js")

    def test_callers_use_it(self):
        src = board_files.served("api.js")
        self.assertIn("export function errorText(prefix, err, suffix)", src)
        self.assertIn("errorText", board_files.served("core.js"))
        for name, call in (("detail.js", 'errorText("Couldn\'t update " + what'),
                           ("create.js", 'errorText("Couldn\'t create the task: ", err)'),
                           ("views-menu.js", 'errorText("Couldn\'t update the view: ", x)')):
            self.assertIn(call, board_files.served(name))

    @unittest.skipUnless(NODE, "node is not installed")
    def test_wording(self):
        src = board_files.served("api.js")
        fn = src[src.index("export function errorText"):]
        fn = fn[:fn.index("\n}\n") + 3].replace("export ", "")
        js = fn + """
var net = new Error("Couldn't reach the board server."); net.network = true;
var http = new Error("no task 'x'"); http.status = 404;
console.log(JSON.stringify([errorText("Couldn't update x: ", net), errorText("Not saved: ", http),
  errorText("Couldn't save (", http, ")."), errorText("Couldn't save (", net, ").")]));
"""
        out = subprocess.run([NODE, "-e", js], capture_output=True, text=True, check=True).stdout
        self.assertEqual(json.loads(out), [
            "Couldn't reach the board server.", "Not saved: no task 'x'",
            "Couldn't save (no task 'x').", "Couldn't reach the board server."])

    def test_bulk_bar_says_it_once(self):
        src = board_files.served("bulk-write.js")
        self.assertIn("if (err.network) network = err.message;", src)
        self.assertIn("if (r.network && !r.ok.length && !r.refused.length) { say(r.network); return r; }", src)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestNetworkErrorInChrome(unittest.TestCase):
    """With the server unreachable (fetch rejects), a task edit and a bulk
    move say the network sentence alone, with no "Couldn't update ..: "."""

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=10)

    def test_edit_and_bulk_move(self):
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo")
        b.wait("document.querySelectorAll('.card').length > 2")
        b.js("window.__fetch = window.fetch; window.fetch = function () {"
             " return Promise.reject(new TypeError('Failed to fetch')); }; 1")
        b.js("import('/detail.js').then(function (m) { var t = document.querySelector('.card');"
             " return m.edit(t.dataset.id, {priority: 'P0'}); }), 1")
        b.wait("/reach the board server/.test(document.getElementById('notice').textContent)")
        notice = b.js("document.getElementById('notice-text').textContent").strip()
        self.assertTrue(notice.startswith("Couldn't reach the board server. Your change wasn't saved"), notice)
        self.assertNotIn("Couldn't update", notice)
        b.js("import('/bulk-write.js').then(function (m) {"
             " var ids = [...document.querySelectorAll('.card')].slice(0, 2).map(function (c) { return c.dataset.id; });"
             " return m.batchEdit(ids, {priority: 'P2'}, {confirmed: true}); }), 1")
        b.wait("/reach the board server/.test(document.getElementById('announcer').textContent)")
        said = b.js("document.getElementById('announcer').textContent")
        self.assertTrue(said.startswith("Couldn't reach the board server. Your change wasn't saved"), said)
        self.assertNotIn("refused", said)
        self.assertNotIn("Couldn't change", said)
        b.shot("network-error-1440")
        b.js("window.fetch = window.__fetch; 1")


class Python39(unittest.TestCase):
    """pm runs on Python 3.9 (macOS's /usr/bin/python3, which
    tests/test_install.py runs the installed pm with)."""

    def test_pmtool_parses_as_python_3_9(self):
        import ast
        bad = []
        for top in ("pmtool", "bin", "scripts"):
            for dirpath, _, names in os.walk(os.path.join(ROOT, top)):
                for n in sorted(names):
                    path = os.path.join(dirpath, n)
                    if not (n.endswith(".py") or (top == "bin" and n == "pm")):
                        continue
                    with open(path, encoding="utf-8") as f:
                        src = f.read()
                    try:
                        ast.parse(src, path, feature_version=(3, 9))
                    except SyntaxError as e:
                        bad.append("%s:%s: %s" % (os.path.relpath(path, ROOT), e.lineno, e.msg))
        self.assertEqual(bad, [])

    def test_optional_positional_after_an_option(self):
        # Before 3.12 argparse left TEXT "unrecognized" here (bpo-15112);
        # cli._Parser gives it to the optional positional.
        from pmtool import cli
        p = cli._Parser(prog="x")
        p.add_argument("slug")
        p.add_argument("text", nargs="?")
        p.add_argument("--author")
        a = p.parse_args(["leak", "--author", "worker", "the text"])
        self.assertEqual((a.slug, a.author, a.text), ("leak", "worker", "the text"))
        a = p.parse_args(["leak", "--author", "worker", "-"])
        self.assertEqual(a.text, "-")
        a = p.parse_args(["leak", "--author", "worker"])
        self.assertIsNone(a.text)
        with self.assertRaises(cli._UsageError):
            p.parse_args(["leak", "one", "--author", "worker", "two"])
        q = cli._Parser(prog="y")
        q.add_argument("ids", nargs="*", type=int)
        q.add_argument("--n")
        self.assertEqual(q.parse_args(["--n", "1", "2", "3"]).ids, [2, 3])


class CommentAddWithAuthorFirst(QATestCase):
    def test_text_after_the_author(self):
        self.ok(*P, "task", "add", "leak", "Leak")
        c = self.pm_j("comment", "add", "leak", "--author", "worker", "Found it")
        self.assertEqual((c["author"], c["body"]), ("worker", "Found it"))


BULK_MENU = r"""(() => { const m = document.getElementById('bulk-menu');
  return {hidden: m.hidden, top: [...m.children].map(n => n.getAttribute('role') === 'group'
            ? ['group', n.getAttribute('aria-label'), n.querySelector('.bulk-group-head').textContent,
               n.querySelector('.bulk-group-head').getAttribute('aria-hidden'),
               [...n.querySelectorAll('[role^=menuitem]')].map(b => b.textContent.replace('✓', ''))]
            : [n.getAttribute('role') || n.className, n.textContent.replace('✓', '')]),
          items: [...m.querySelectorAll('[role^=menuitem]')].length,
          headsAreItems: [...m.querySelectorAll('.bulk-group-head')].some(h => h.closest('[role^=menuitem]'))}; })()"""


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestBulkSprintMenuGroupsInChrome(unittest.TestCase):
    """The bulk bar's Sprint… menu groups by milestone like the Sprint
    pickers; headings aren't menu items; flat with no milestones."""

    @classmethod
    def setUpClass(cls):
        from tests.test_board_fixes_s12 import prepare_milestones
        cls.b = Browser(cls, n_tasks=10, prepare=prepare_milestones)

    def open_menu(self):
        b = self.b
        b.js("import('/bulk-edit.js').then(m => m.selectLane([...document.querySelectorAll('.lane')].find(l => l.querySelector('.card')))), 1")
        b.wait("!!document.querySelector('.bulk-bar:not([hidden])')")
        b.js("[...document.querySelectorAll('.bulk-bar button')].find(x => x.textContent === 'Sprint…').click(), 1")
        b.wait("!document.getElementById('bulk-menu').hidden")
        return b.js(BULK_MENU)

    def test_grouped(self):
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo")
        b.wait("document.getElementById('sprint').options.length > 2")
        time.sleep(0.5)  # milestones load
        m = self.open_menu()
        time.sleep(0.3)  # the menu fades in
        b.shot("bulk-sprint-menu-1440")
        self.assertEqual(m["top"][0][0], "move-head")
        self.assertEqual(m["top"][1], ["menuitemradio", "No sprint"])
        groups = [g[1:4] for g in m["top"][2:]]
        self.assertEqual(groups, [["Milestone Pages beta", "Pages beta", "true"],
                                  ["Milestone Q1 platform", "Q1 platform", "true"],
                                  ["No milestone", "No milestone", "true"]])
        self.assertEqual(m["top"][2][4], ["Board polish (active)"])
        self.assertEqual(m["top"][3][4], ["Later"])
        self.assertIn("Loose", m["top"][4][4])
        self.assertFalse(m["headsAreItems"])
        # The arrows move over items only: from No sprint, down is Board polish.
        b.js("document.querySelector('#bulk-menu [role^=menuitem]').focus(), 1")
        b.cdp.call("Input.dispatchKeyEvent", type="keyDown", key="ArrowDown", code="ArrowDown",
                   windowsVirtualKeyCode=40)
        b.cdp.call("Input.dispatchKeyEvent", type="keyUp", key="ArrowDown", code="ArrowDown",
                   windowsVirtualKeyCode=40)
        self.assertEqual(b.js("document.activeElement.textContent.replace('✓', '')"), "Board polish (active)")
        b.key("Escape")

    def test_flat_without_milestones(self):
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo")
        b.wait("document.getElementById('sprint').options.length > 2")
        time.sleep(0.5)
        b.js("import('/sprint-picker.js').then(m => m.sprintMilestone(null)), 1")
        m = self.open_menu()
        kinds = [t[0] for t in m["top"]]
        self.assertNotIn("group", kinds)
        self.assertEqual(kinds[1:], ["menuitemradio"] * (len(kinds) - 1))
        b.key("Escape")
