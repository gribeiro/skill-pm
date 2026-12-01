"""Fixes for the bugs QA found in Sprint 14 (task fixes-s14; QA's write-ups
in docs/qa/sprint-14/, its tests in tests/qa/). One class per bug, named
after it."""
import glob
import json
import multiprocessing
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

from pmtool import assistant, db, request_goal, requests_store as rs
from tests import board_files
from tests import request_state_procs as procs
from tests.test_board_leftovers_3 import BROWSER, prepare as demo_extras
from tests import test_board_leftovers_4 as leftovers_4
from tests.test_request_assistant import CLICase


class GoalCase(CLICase):
    def setUp(self):
        super().setUp()
        self.ok(*self.P, "sprint", "add", "Now")
        self.ok(*self.P, "sprint", "start", "Now")

    def conn(self):
        c = db.connect()
        self.addCleanup(c.close)
        return c

    def goal(self, title):
        rid = self.add(title, "--no-assistant")
        self.pj("request", "result", str(rid), "--data",
                json.dumps({"goal": {"title": title}}))
        return rid

    def file(self, sprint, slugs, *extra):
        for slug in slugs:
            self.ok(*self.P, "task", "add", slug, "Do " + slug, "--sprint",
                    sprint, "--label", "from-user", *extra)

    def close(self, rid, sprint, *extra):
        return self.run_pm("--json", *self.P, "request", "close", str(rid),
                           "--status", "planned", "--sprint", sprint, *extra)

    def goals(self):
        return [g["id"] for g in self.pj("status")["goals_to_plan"]]


class GoalPlanTakesOtherRequestsTasks(GoalCase):
    """qa-bug-goal-plan-takes-other-requests-tasks: the default links only
    the tasks tied to the request, never the sprint's other tasks."""

    def test_two_goals_in_one_sprint(self):
        a, b = self.goal("a"), self.goal("b")
        self.ok(*self.P, "sprint", "add", "X")
        self.file("X", ["a1", "a2"], "--request", str(a))
        code, out, err = self.close(a, "X")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["plan"]["task_slugs"], ["a1", "a2"])
        self.file("X", ["b1"], "--request", str(b))
        # Filed after both requests, tied to neither: in no plan.
        self.file("X", ["loose"])
        code, out, err = self.close(b, "X")
        self.assertEqual(code, 0, err)
        v = json.loads(out)
        self.assertEqual(v["plan"]["task_slugs"], ["b1"])
        self.assertEqual(v["request"]["task_slugs"], ["b1"])
        out = assistant.undo(self.conn(), "demo", b)
        self.assertEqual([x["slug"] for x in out["removed"]], ["b1"])
        left = sorted(t["slug"] for t in self.pj("task", "list")["tasks"])
        self.assertEqual(left, ["a1", "a2", "loose", "old"])
        va = self.pj("request", "show", str(a))
        self.assertTrue(all(t["exists"] for t in va["plan"]["tasks"]))

    def test_untied_tasks_refused_without_task(self):
        rid = self.goal("g")
        self.ok(*self.P, "sprint", "add", "X")
        self.file("X", ["x1"])  # filed after the request, but not for it
        code, out, err = self.close(rid, "X")
        self.assertEqual(code, 2, out)
        self.assertIn("no task in sprint X is tied to request #%d" % rid, err)
        self.assertIn("--request %d" % rid, err)
        self.assertIn("--task SLUG", err)
        v = self.pj("request", "show", str(rid))
        self.assertIsNone(v["plan"])
        self.assertEqual(v["request"]["status"], "new")
        self.assertIn(rid, self.goals())
        # Named with --task: linked.
        code, out, err = self.close(rid, "X", "--task", "x1")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["plan"]["task_slugs"], ["x1"])

    def test_request_option_is_recorded_like_the_assistants(self):
        rid = self.goal("g")
        self.ok(*self.P, "task", "add", "t1", "T1", "--request", "#%d" % rid)
        ev = [e for e in self.pj("task", "show", "t1")["events"]
              if e["kind"] == "task_add"]
        self.assertEqual(ev[0]["data"]["source"], "request:%d" % rid)
        self.assertEqual(request_goal.filed_for(self.conn(), "demo", rid),
                         ["t1"])
        # An unknown or malformed request: refused, no task filed.
        for bad, text in (("99", "no request 99"), ("x", "invalid request")):
            code, out, err = self.run_pm(*self.P, "task", "add", "t2", "T2",
                                         "--request", bad)
            self.assertEqual(code, 2, out)
            self.assertIn(text, err)
        self.assertNotIn("t2", [t["slug"] for t in
                                self.pj("task", "list")["tasks"]])

    def test_assistant_filed_tasks_still_count(self):
        rid = self.goal("g")
        self.ok(*self.P, "sprint", "add", "X")
        with mock.patch.dict(os.environ, {request_goal.ENV: "demo:%d" % rid}):
            self.ok(*self.P, "task", "add", "f1", "F1", "--sprint", "X")
        self.assertEqual(request_goal.default_tasks(
            self.conn(), "demo", rs.get_request(self.conn(), "demo", rid),
            "X"), ["f1"])

    def test_plans_already_in_the_data_keep_loading(self):
        # A plan recorded by the old default (the sprint's tasks filed since
        # the request) keeps its stored task list.
        rid = self.goal("g")
        self.ok(*self.P, "sprint", "add", "X")
        self.file("X", ["o1", "o2"])
        c = self.conn()
        rs.add_message(c, "demo", rid, json.dumps(
            {"kind": "plan", "sprint": "X", "tasks": ["o1", "o2"],
             "new_sprint": True, "status": "planned"}), author="pm",
            via="close")
        rs.update_request(c, "demo", rid, status="planned",
                          task_slugs=["o1", "o2"], via="close")
        v = self.pj("request", "show", str(rid))
        self.assertEqual(v["plan"]["task_slugs"], ["o1", "o2"])
        self.assertEqual(v["label"], "Planned as sprint X")
        self.assertNotIn(rid, self.goals())


class GoalCloseSprintNoTasks(GoalCase):
    """qa-bug-goal-close-sprint-no-tasks: closing as planned into a sprint
    with none of the goal's tasks is refused; the goal stays to plan."""

    def unchanged(self, rid):
        v = self.pj("request", "show", str(rid))
        self.assertIsNone(v["plan"])
        self.assertEqual(v["request"]["status"], "new")
        self.assertIsNotNone(v["pm_waiting"])
        self.assertIn(rid, self.goals())

    def test_empty_sprint_and_sprint_of_older_tasks(self):
        self.ok(*self.P, "sprint", "add", "Before")
        self.file("Before", ["b1"])
        rid = self.goal("g")
        self.ok(*self.P, "sprint", "add", "Empty")
        n = len(self.pj("request", "show", str(rid))["messages"])
        for sprint in ("Empty", "Before"):
            code, out, err = self.close(rid, sprint)
            self.assertEqual(code, 2, out)
            self.assertIn("no task in sprint %s is tied to request #%d"
                          % (sprint, rid), err)
            self.unchanged(rid)
        # Nothing was written for the refused closes.
        self.assertEqual(len(self.pj("request", "show", str(rid))[
            "messages"]), n)

    def test_tasks_filed_into_another_sprint_say_where(self):
        rid = self.goal("g")
        self.ok(*self.P, "sprint", "add", "Offline")
        self.ok(*self.P, "sprint", "add", "Ofline")  # the typo
        self.file("Ofline", ["c1"], "--request", str(rid))
        code, out, err = self.close(rid, "Offline")
        self.assertEqual(code, 2, out)
        self.assertIn("(c1, tied to it, is in another sprint)", err)
        self.unchanged(rid)


class GoalWithdrawWording(GoalCase):
    """qa-bug-goal-withdraw-wording: a goal withdrawn before the PM said
    anything says it was withdrawn, and the feed words it so."""

    def feed(self, rid):
        evs = self.conn().execute(
            "SELECT id, kind, data FROM events WHERE kind LIKE 'request_%'"
            " AND json_extract(data, '$.request') = ? ORDER BY id",
            (rid,)).fetchall()
        rows = leftovers_4.run_feed([
            leftovers_4.ev(i, k, json.loads(d)) for i, k, d in evs])
        return [r[2] for r in rows if r[1]]

    def test_withdrawn_before_the_pm_replied(self):
        rid = self.goal("G")
        assistant.undo(self.conn(), "demo", rid)
        v = self.pj("request", "show", str(rid))
        self.assertEqual((v["request"]["status"], v["label"], v["pm_waiting"]),
                         ("declined", "Withdrawn", None))
        self.assertEqual(v["next"], request_goal.WITHDRAWN_CLOSED)
        self.assertNotIn("next check", v["next"])
        if leftovers_4.NODE:
            said = self.feed(rid)
            self.assertIn("You withdrew the goal of request %d" % rid, said)
            self.assertFalse([s for s in said if "undid the tasks" in s
                              or "closed" in s], said)

    def test_withdrawn_after_an_ack_still_tells_the_pm(self):
        rid = self.goal("G")
        self.ok(*self.P, "request", "ack", str(rid))
        assistant.undo(self.conn(), "demo", rid)
        v = self.pj("request", "show", str(rid))
        self.assertEqual(v["next"], request_goal.WITHDRAWN_NEXT)
        self.assertIsNotNone(v["pm_waiting"])

    def test_an_old_withdrawal_reads_as_one_too(self):
        # Written before "withdrawn" came first in the message.
        rows = leftovers_4.run_feed([leftovers_4.ev(
            1, "request_message", {"request": 3, "author": "you",
                                   "message": 1, "preview":
                                   '{"kind": "undo", "removed": [], "kept": '
                                   '[], "withdrawn": "G"}'})]) \
            if leftovers_4.NODE else []
        if rows:
            self.assertEqual(rows[0][2], "You withdrew the goal of request 3")


class RequestStateTmpFileRace(unittest.TestCase):
    """qa-bug-request-state-tmp-file-race: several processes write and read
    one request's state file at once; no writer fails (each has its own
    temp file), no reader sees a missing or torn file, no temp file is
    left behind."""

    WRITERS, READERS, ROUNDS = 4, 2, 300

    def test_writers_and_readers_race(self):
        home = tempfile.mkdtemp(prefix="pm-state-race-")
        self.addCleanup(shutil.rmtree, home, True)
        with mock.patch.dict(os.environ, {"PM_HOME": home}):
            assistant.write_state(procs.PROJECT, procs.RID, {"seed": True})
            folder = assistant._dir(procs.PROJECT)
        ctx = multiprocessing.get_context("spawn")
        n = self.WRITERS + self.READERS
        barrier = ctx.Barrier(n)
        outs = [os.path.join(home, "out-%d.json" % i) for i in range(n)]
        ps = [ctx.Process(target=procs.writer if i < self.WRITERS
                          else procs.reader,
                          args=(i, home, self.ROUNDS, barrier, outs[i]))
              for i in range(n)]
        for p in ps:
            p.start()
        for p in ps:
            p.join(procs.BARRIER_TIMEOUT + 60)
            self.assertEqual(p.exitcode, 0)
        res = []
        for o in outs:
            with open(o) as f:
                res.append(json.load(f))
        self.assertEqual([r["errors"] for r in res], [[]] * n)
        self.assertEqual([r["empty"] for r in res[self.WRITERS:]],
                         [0] * self.READERS)
        self.assertEqual(glob.glob(os.path.join(folder, "*.tmp")), [])
        with mock.patch.dict(os.environ, {"PM_HOME": home}):
            self.assertIn("writer", assistant.read_state(procs.PROJECT,
                                                         procs.RID))

    def test_a_failed_write_leaves_no_temp_file(self):
        home = tempfile.mkdtemp(prefix="pm-state-race-")
        self.addCleanup(shutil.rmtree, home, True)
        with mock.patch.dict(os.environ, {"PM_HOME": home}):
            with self.assertRaises(TypeError):
                assistant.write_state("p", 2, {"x": object()})
            self.assertEqual(os.listdir(assistant._dir("p")), [])
            self.assertEqual(assistant.read_state("p", 2), {})
            self.assertEqual(assistant.read_state("nowhere", 3), {})


class SimpleViewKeepsOwnerStripe(unittest.TestCase):
    """qa-bug-simple-view-keeps-owner-stripe: the 3 px edge is the needs-you
    edge (.card.you: owner you, in Review, or blocked on you), which the PM
    decided Simple view keeps; the docs and help text say so plainly."""

    def test_decision_written_down(self):
        with open(os.path.join(os.path.dirname(os.path.dirname(
                os.path.abspath(__file__))), "docs", "design",
                "direction.md")) as f:
            self.assertIn("It is not an\nowner stripe", f.read())
        self.assertIn("keeps its purple left edge",
                      board_files.read("settings-board.js"))
        self.assertIn("a card that needs you keeps its purple edge",
                      board_files.read("shortcuts/231-simple-view.html"))
        # Owned by you, in review too (needs-you-count-follows-owner-rule).
        self.assertIn('if (t.owner === "you") return true;',
                      board_files.read("state.js"))


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class BoardBugsInChrome(unittest.TestCase):
    """The board bugs, with real key and mouse events at 1440x900."""

    @classmethod
    def setUpClass(cls):
        from tests.test_board_leftovers_4 import Browser
        cls.b = Browser(cls, n_tasks=30, prepare=demo_extras)

    def setUp(self):
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo")
        b.js("import('/simple-view.js').then(m => m.setSimpleView(false, true))")
        b.wait("!document.documentElement.hasAttribute('data-simple')")

    def simple(self, on):
        self.b.js("import('/simple-view.js').then(m => m.setSimpleView(%s, true))"
                  % ("true" if on else "false"))
        self.b.wait("%sdocument.documentElement.hasAttribute('data-simple')"
                    % ("" if on else "!"))

    # ------------------------------------------------ the combobox

    def combo(self):
        return self.b.js("(function () { var i = document.getElementById('sprint-combo');"
                         " return [i.getAttribute('aria-expanded'), i.selectionStart, i.selectionEnd,"
                         " i.value.length, document.activeElement === i]; })()")

    def test_combobox_reclick_same_point_selects_text(self):
        # qa-bug-combobox-reclick-same-point-no-select
        b = self.b
        b.wait("document.getElementById('sprint').options.length > 1")
        for frac in (0.3, 0.5):
            with self.subTest(frac=frac):
                r = b.js("(function () { var r = document.getElementById('sprint-combo')"
                         ".getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; })()")
                x, y = r[0] + r[2] * frac, r[1] + r[3] / 2
                b.click(x, y)
                b.wait("document.getElementById('sprint-combo').getAttribute('aria-expanded') === 'true'")
                time.sleep(0.2)
                b.key("Escape")
                b.wait("document.getElementById('sprint-combo').getAttribute('aria-expanded') === 'false'")
                time.sleep(0.3)
                b.click(x, y)  # the same point, the pointer not moved
                b.wait("document.getElementById('sprint-combo').getAttribute('aria-expanded') === 'true'")
                time.sleep(0.3)
                st = self.combo()
                self.assertTrue(st[4], st)
                self.assertEqual((st[1], st[2]), (0, st[3]), st)
                b.key("Escape")
                b.wait("document.getElementById('sprint-combo').getAttribute('aria-expanded') === 'false'")
                b.js("document.activeElement.blur(), 1")

    # ------------------------------------------------ the command menu

    def cmdk(self, text):
        b = self.b
        b.js("document.activeElement && document.activeElement.blur(), 1")
        b.js("document.getElementById('cmdk-open').click(), 1")
        b.wait("document.getElementById('cmdk').open")
        b.cdp.call("Input.insertText", text=text)
        time.sleep(0.3)
        return b.js("[...document.querySelectorAll('#cmdk .cmdk-item')].map(n =>"
                    " [n.querySelector('.cmdk-label').textContent, n.getAttribute('aria-selected') === 'true'])")

    def test_cmdk_enter_runs_the_top_match(self):
        # qa-bug-cmdk-enter-runs-recent-not-top-match
        b = self.b
        b.js("import('/display.js').then(m => m.setDisplay({density: 'comfortable', order: 'priority'}))")
        b.wait("import('/display.js').then(m => m.getDisplay().density === 'comfortable')")
        try:
            rows = self.cmdk("Use compact cards")
            self.assertEqual(rows[0], ["Use compact cards", True], rows[:3])
            b.key("Enter")
            b.wait("!document.getElementById('cmdk').open")
            rows = self.cmdk("Order by title")
            self.assertEqual(rows[0], ["Order by title", True], rows[:3])
            self.assertEqual([r for r in rows if r[1]], [rows[0]])
            b.key("Enter")
            b.wait("!document.getElementById('cmdk').open")
            time.sleep(0.3)
            d = b.js("import('/display.js').then(m => m.getDisplay())")
            self.assertEqual((d["density"], d["order"]), ("compact", "title"))
            # With nothing typed, the Recent group leads, highlighted.
            rows = self.cmdk("")
            self.assertTrue(rows[0][1], rows[:3])
            self.assertEqual(b.js("document.querySelector('#cmdk .cmdk-head').textContent"), "Recent")
            b.key("Escape")
        finally:
            b.js("import('/display.js').then(m => m.setDisplay(null))")
            time.sleep(0.5)

    # ------------------------------------------------ the needs-you edge

    def test_needs_you_edge_kept_in_simple_view(self):
        # qa-bug-simple-view-keeps-owner-stripe: the PM's decision.
        b = self.b
        edges = ("[...document.querySelectorAll('#board .card')].map(c =>"
                 " [c.classList.contains('you'), parseFloat(getComputedStyle(c).borderLeftWidth)])")
        for on in (False, True):
            self.simple(on)
            got = b.js(edges)
            self.assertTrue(any(y for y, _ in got), got)
            for you, w in got:
                self.assertEqual(w > 2, you, (on, got))
        self.simple(False)


# Something a command opened that does not show: a control whose
# aria-controls target is open (expanded, or not hidden) but not rendered,
# or an open dialog or popover that is not rendered; and where focus is
# when it is not on a control that shows.
INVISIBLE = """(() => {
  const shown = n => !!n && n.getClientRects().length > 0;
  const bad = [];
  document.querySelectorAll('[aria-expanded="true"][aria-controls]').forEach(b => {
    if (b.closest('dialog:not([open])')) return;  // a closed dialog's own box
    const t = document.getElementById(b.getAttribute('aria-controls'));
    if (t && !t.hidden && !shown(t)) bad.push('#' + t.id + ' (from #' + b.id + ')');
  });
  document.querySelectorAll('dialog[open], [popover]').forEach(d => {
    if ((d.matches('dialog[open]') || d.matches(':popover-open')) && !shown(d)) bad.push(d.id || d.className);
  });
  const a = document.activeElement;
  return [bad, a === document.body ? 'body' : shown(a) ? '' : (a.id || a.className || a.tagName)];
})()"""


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class SimpleViewCommandsInChrome(unittest.TestCase):
    """qa-bug-simple-view-commands-open-hidden-panels and
    qa-bug-simple-view-popovers-lose-focus (fixed by 4b57b33,
    leftovers-s15): with Simple view on, every command the menu offers
    opens something that shows, and focus never lands on <body> or a
    hidden control."""

    @classmethod
    def setUpClass(cls):
        from tests.test_board_leftovers_4 import Browser
        cls.b = Browser(cls, n_tasks=30, prepare=demo_extras)

    def fresh(self, w=1440):
        b = self.b
        b.size(w, 900)
        b.open("/?project=demo")
        b.js("import('/simple-view.js').then(m => m.setSimpleView(true, true))")
        b.wait("document.documentElement.hasAttribute('data-simple')")
        b.js("document.activeElement && document.activeElement.blur(), 1")
        time.sleep(0.2)

    def labels(self):
        return self.b.js("import('/cmdk.js').then(m => m.collect({task: null})"
                         ".filter(i => i.group !== 'Open task').map(i => i.label))")

    def test_every_command(self):
        b = self.b
        self.fresh()
        labels = self.labels()
        self.assertIn("Show requests to the PM", labels)
        self.assertNotIn("Show Activity", labels)
        bad = []
        for label in labels:
            self.fresh()
            b.js("import('/cmdk.js').then(m => m.openCmdk())")
            b.wait("document.getElementById('cmdk').open")
            b.cdp.call("Input.insertText", text=label)
            time.sleep(0.15)
            rows = b.js("[...document.querySelectorAll('#cmdk .cmdk-label')].map(n => n.textContent)")
            if label not in rows:
                bad.append((label, "not listed for its own title"))
                continue
            for _ in range(rows.index(label)):  # a title another matches too
                b.cdp.call("Input.dispatchKeyEvent", type="keyDown", key="ArrowDown",
                           code="ArrowDown", windowsVirtualKeyCode=40)
                b.cdp.call("Input.dispatchKeyEvent", type="keyUp", key="ArrowDown",
                           code="ArrowDown", windowsVirtualKeyCode=40)
            url, before = b.js("location.href"), b.js(INVISIBLE)[0]
            b.key("Enter")
            time.sleep(0.6)
            if b.js("location.href") != url:
                continue  # another page: nothing of the board to check
            got, focus = b.js(INVISIBLE)
            got = [g for g in got if g not in before]  # what the command opened
            if got or focus:
                bad.append((label, got, focus))
        self.assertEqual(bad, [], "\n".join(map(repr, bad)))

    # Shift+V and V with Simple view on (qa-bug-simple-view-popovers-lose-
    # focus): pinned by test_leftovers_s15.TestSimpleViewHiddenControlsInChrome
    # (under the Simple view button, Escape back to it).


if __name__ == "__main__":
    unittest.main()
