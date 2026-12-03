"""Worker slots per model (pmtool/model_slots.py, task model-slots; design
docs/spikes/mixed-model-routing.md, 6.1): ``pm project slots``, the
refusal of ``pm run start`` and ``pm worker launch`` at a model's limit,
the per-pool idle-slots line and ``pm request wait``'s wake-up per pool,
``pm next``'s ``slots`` and ``pool``, the board's route and Settings row.
A project with no per-model slots is left as it was (tests/test_idle_
slots.py and tests/test_request_wait.py, unchanged, prove it). Fake runner
binaries only: no real claude or codex is started."""

import json
import os
import time
import unittest
from unittest import mock

from pmtool import db, idle_slots, model_slots, prefs
from tests import board_files
from tests.test_request_wait import Base
from tests.test_server import ServerTestCase

SOL = "gpt-6.2-sol"
LATER = idle_slots.GRACE_S + 60
TODO = ("Start a worker on each free slot now (pm next; move ready tasks of "
        "planned sprints into the active sprint first), or state why you "
        "hold them (pm pm hold --reason TEXT), then go on.")


def refusal(slug, running, project="demo"):
    return ("pm did not start %s: model gpt-6.2-sol has 4 of 4 worker slots "
            "in use in project %s (running: %s). Wait for one to end, or "
            "change it with `pm project slots gpt-6.2-sol N`."
            % (slug, project, running))


class Pools(Base):
    """max_workers 3; gpt-6.2-sol registered with 4 slots of its own;
    sprint s1 active with Opus tasks o1..o4 and sol tasks s1..s5."""

    SOL_TASKS = ("s1", "s2", "s3", "s4", "s5")

    def setUp(self):
        super().setUp()
        self.ok(*self.P, "project", "set", "--max-workers", "3")
        self.ok(*self.P, "model", "add", SOL, "--provider", "openai",
                "--model-id", SOL, "--runner", "codex")
        self.ok(*self.P, "sprint", "add", "s1")
        self.ok(*self.P, "sprint", "start", "s1")
        for s in ("o1", "o2", "o3", "o4"):
            self.ok(*self.P, "task", "add", s, "Opus " + s, "--sprint", "s1")
        for s in self.SOL_TASKS:
            self.ok(*self.P, "task", "add", s, "Sol " + s, "--sprint", "s1",
                    "--model", SOL)
        self.ok(*self.P, "project", "slots", SOL, "4")

    def start(self, slug):
        self.ok(*self.P, "task", "move", slug, "in_progress", "--owner",
                "worker")
        return self.ok(*self.P, "run", "start", slug)

    def later(self, seconds):
        t = time.time() + seconds
        p = mock.patch.object(idle_slots, "_now", lambda: t)
        p.start()
        self.addCleanup(p.stop)

    def wait_rc(self):
        rc, out, _ = self.rc("--json", "request", "wait", "--timeout", "0")
        return rc, json.loads(out)

    def runs(self, kind="run_start"):
        return self.conn().execute("SELECT COUNT(*) FROM events WHERE kind ="
                                   " ?", (kind,)).fetchone()[0]


class ProjectSlots(Pools):
    def test_list_set_and_back_to_shared(self):
        self.assertEqual(self.ok(*self.P, "project", "slots").strip(),
                         "shared (every other model): 3 slots, 0 running | "
                         "gpt-6.2-sol: 4 slots, 0 running")
        d = self.pj("project", "slots")
        self.assertEqual(d, {"project": "demo", "max_workers": 3, "pools": [
            {"model": None, "slots": 3, "running": 0, "free": 3,
             "ready": ["o1", "o2", "o3", "o4"], "ready_count": 4},
            {"model": SOL, "slots": 4, "running": 0, "free": 4,
             "ready": ["s1", "s2", "s3", "s4", "s5"], "ready_count": 5}]})
        self.start("s1")
        out = self.ok(*self.P, "project", "slots", SOL, "-")
        self.assertEqual(out.splitlines(), [
            "gpt-6.2-sol: shares max_workers (3) again",
            "shared (every other model): 3 slots, 1 running"])
        self.assertEqual(model_slots.load(self.conn(), "demo"), {})
        self.assertIsNone(prefs.get_pref(self.conn(), model_slots.KEY,
                                         project="demo"))
        # Unchanged twice: said, no event.
        n = self.runs("pref_unset")
        self.assertIn("(unchanged)", self.ok(*self.P, "project", "slots",
                                              SOL, "-"))
        self.assertEqual(self.runs("pref_unset"), n)
        d = self.pj("project", "slots", SOL, "2")
        self.assertEqual(d["changed"], {"model": SOL, "slots": 2,
                                        "changed": True})

    def test_bad_values_are_refused_and_change_nothing(self):
        for argv, words in ((("nope", "2"), "is not registered"),
                            ((SOL, "33"), "from 0 to 32"),
                            ((SOL, "-1"), "from 0 to 32"),
                            ((SOL, "two"), "from 0 to 32"),
                            ((SOL,), "give the model's slots too")):
            with self.subTest(argv=argv):
                _, err = self.pm_fail(*self.P, "project", "slots", *argv)
                self.assertIn(words, err)
        self.assertEqual(model_slots.load(self.conn(), "demo"), {SOL: 4})

    def test_pm_prefs_never_writes_it(self):
        for argv in (("set", model_slots.KEY, '{"opus": 9}'),
                     ("set", model_slots.KEY, '{"opus": 9}', "--global"),
                     ("unset", model_slots.KEY)):
            with self.subTest(argv=argv):
                _, err = self.pm_fail(*self.P, "prefs", *argv)
                self.assertIn("pm project slots MODEL N|-", err)
        self.assertEqual(model_slots.load(self.conn(), "demo"), {SOL: 4})


class TheLimit(Pools):
    def test_a_fifth_sol_run_is_refused_and_opus_goes_on(self):
        for s in ("o1", "o2", "o3", "s1", "s2", "s3", "s4"):
            self.start(s)
        before = self.runs()
        self.ok(*self.P, "task", "move", "s5", "in_progress")
        _, err = self.pm_fail(*self.P, "run", "start", "s5")
        self.assertEqual(err.strip(), "pm: error: " + refusal(
            "s5", "s1, s2, s3, s4"))
        self.assertEqual(self.runs(), before)  # no run recorded
        # --model on another pool is not refused; the shared pool never is.
        out = self.start("o4")
        self.assertTrue(out.startswith("started run #1 on o4 (model opus"),
                        out)
        self.assertEqual(self.ok(*self.P, "project", "slots").strip(),
                         "shared (every other model): 3 slots, 4 running | "
                         "gpt-6.2-sol: 4 slots, 4 running")
        # A run on the task itself doesn't count (a forced restart).
        out = self.ok(*self.P, "run", "start", "s1", "--force")
        self.assertIn("started run #2 on s1", out)
        # One ends: a slot is free again.
        self.ok(*self.P, "run", "finish", "s2", "--outcome", "ok")
        self.assertIn("started run #1 on s5", self.ok(*self.P, "run",
                                                      "start", "s5"))

    def test_zero_slots_means_no_runs_on_that_model(self):
        self.ok(*self.P, "project", "slots", SOL, "0")
        _, err = self.pm_fail(*self.P, "run", "start", "s1")
        self.assertIn("has 0 of 0 worker slots in use in project demo "
                      "(running: none)", err)
        # Another model named with --model is its pool's business.
        self.ok(*self.P, "run", "start", "s1", "--model", "opus")

    def test_back_in_the_shared_pool_nothing_is_refused(self):
        for s in ("s1", "s2", "s3", "s4"):
            self.start(s)
        self.ok(*self.P, "project", "slots", SOL, "-")
        self.assertIn("started run #1 on s5", self.start("s5"))
        self.assertEqual(self.ok(*self.P, "project", "slots").strip(),
                         "shared (every other model): 3 slots, 5 running")

    def test_a_squads_sol_runs_count_in_the_projects_sol_pool(self):
        self.ok(*self.P, "squad", "add", "web", "--goal", "g", "--scope",
                "web/")
        for s in ("w1", "w2"):
            self.ok(*self.P, "task", "add", s, "Web", "--sprint", "s1",
                    "--squad", "web", "--model", SOL)
            self.start(s)
        for s in ("s1", "s2"):
            self.start(s)
        _, err = self.pm_fail(*self.P, "run", "start", "s3")
        self.assertIn("(running: w1, w2, s1, s2)", err)


class TheLine(Pools):
    """Opus full (o1..o3 running), two sol runs open, three sol tasks
    ready."""

    LINE = ("Waiting on the PM, handle first: 2 of 4 gpt-6.2-sol slots free, "
            "3 tasks ready for it (s3, s4, s5). " + TODO)

    def setUp(self):
        super().setUp()
        for s in ("o1", "o2", "o3", "s1", "s2"):
            self.start(s)

    def test_status_says_it_per_pool(self):
        out = self.ok(*self.P, "status")
        self.assertEqual(out.splitlines()[0], self.LINE)
        e = self.pj("status")["needs_pm"]["idle_slots"]
        self.assertEqual(len(e), 1)
        self.assertEqual(e[0], {
            "scope": "project", "squad": None, "model": SOL,
            "max_workers": 4, "running": 2, "free": 2, "ready": 3,
            "ready_here": ["s3", "s4", "s5"], "ready_here_count": 3,
            "ready_in_planned_sprints": [], "ready_in_planned_count": 0,
            "stale_runs": [], "hold": None, "full_pools": []})
        # Opus frees a slot: two pools, two lines' worth.
        self.ok(*self.P, "run", "finish", "o1", "--outcome", "ok")
        self.ok(*self.P, "task", "move", "o1", "done")
        out = self.ok(*self.P, "status").splitlines()[0]
        self.assertTrue(out.startswith(
            "Waiting on the PM, handle first: 1 of 3 shared slots free, 1 "
            "task ready (in the active sprint: o4); 2 of 4 gpt-6.2-sol "
            "slots free, 3 tasks ready for it (s3, s4, s5). "), out)

    def test_a_full_pool_lends_nothing_and_says_so(self):
        for s in ("s3", "s4"):
            self.start(s)
        self.ok(*self.P, "run", "finish", "o1", "--outcome", "ok")
        self.ok(*self.P, "task", "move", "o1", "done")
        out = self.ok(*self.P, "status").splitlines()[0]
        self.assertEqual(out, (
            "Waiting on the PM, handle first: 1 of 3 shared slots free, 1 "
            "task ready (in the active sprint: o4); gpt-6.2-sol: 4 of 4 "
            "slots in use; 1 task waits for it. " + TODO))

    def test_request_wait_wakes_once_per_situation(self):
        self.later(LATER)
        rc, d = self.wait_rc()
        self.assertEqual((rc, d["result"]), (0, "waiting"))
        e = d["needs_pm"]["idle_slots"]
        self.assertEqual([(x["model"], x["free"]) for x in e], [(SOL, 2)])
        self.assertNotIn("_runs", e[0])
        rc, out, _ = self.rc("request", "wait", "--timeout", "0")
        self.assertEqual(rc, 1, out)  # told: not again for the same one
        for _ in range(3):
            self.assertEqual(self.wait_rc()[0], 1)
        rec = idle_slots._pref(self.conn(), "demo", idle_slots.TOLD_KEY)
        self.assertEqual(sorted(rec["pools"][SOL]["ready"]),
                         ["s3", "s4", "s5"])
        # A new sol task: a new situation for that pool, after the grace.
        self.ok(*self.P, "task", "add", "s6", "Sol", "--sprint", "s1",
                "--model", SOL)
        self.later(0)
        self.assertEqual(self.wait_rc()[0], 1)
        self.later(LATER)
        rc, d = self.wait_rc()
        self.assertEqual(rc, 0)
        self.assertEqual(d["needs_pm"]["idle_slots"][0]["ready"], 4)
        self.assertEqual(self.wait_rc()[0], 1)
        # A long time later the same situation wakes it once more.
        self.later(LATER + idle_slots.REPEAT_S)
        self.assertEqual(self.wait_rc()[0], 0)
        self.assertEqual(self.wait_rc()[0], 1)

    def test_request_wait_text_is_per_pool(self):
        self.later(LATER)
        rc, out, _ = self.rc("request", "wait", "--timeout", "0")
        self.assertEqual(rc, 0)
        self.assertEqual(out.splitlines()[0], "2 of 4 gpt-6.2-sol slots "
                         "free, 3 tasks ready for it (s3, s4, s5)")

    def test_one_hold_names_every_pool(self):
        self.ok(*self.P, "run", "finish", "o1", "--outcome", "ok")
        self.ok(*self.P, "task", "move", "o1", "done")
        self.ok(*self.P, "pm", "hold", "--reason", "Release first")
        d = self.pj("status")["needs_pm"]
        self.assertEqual(d["count"], 0)
        self.assertEqual(len(d["idle_slots"]), 1)
        e = d["idle_slots"][0]
        self.assertEqual((e["model"], [x["model"] for x in e["held_pools"]]),
                         (None, [SOL]))
        line = self.ok(*self.P, "status").splitlines()[0]
        self.assertIn("Release first", line)
        self.assertIn("1 of 3 shared slots free, 1 task ready (in the active "
                      "sprint: o4); 2 of 4 gpt-6.2-sol slots free, 3 tasks "
                      "ready for it (s3, s4, s5); pm pm hold --clear ends "
                      "the hold.", line)
        self.later(LATER)
        self.assertEqual(self.wait_rc()[0], 1)  # a hold: no wake-up

    def test_back_in_the_shared_pool_the_line_is_as_before(self):
        self.ok(*self.P, "project", "slots", SOL, "-")
        # 5 runs on 3 shared slots: full, nothing to say.
        self.assertNotIn("needs_pm", self.pj("status"))
        for s in ("o1", "s1", "s2"):
            self.ok(*self.P, "run", "finish", s, "--outcome", "ok")
            self.ok(*self.P, "task", "move", s, "done")
        e = self.pj("status")["needs_pm"]["idle_slots"]
        self.assertEqual(len(e), 1)
        self.assertNotIn("model", e[0])
        self.assertEqual(self.ok(*self.P, "status").splitlines()[0],
                         "Waiting on the PM, handle first: 1 of 3 worker "
                         "slots free, 4 tasks ready (in the active sprint: "
                         "o4, s3, s4, s5). " + TODO)

    def test_pm_next_gives_slots_and_pool(self):
        d = self.pj("next")
        self.assertEqual([p["model"] for p in d["slots"]], [None, SOL])
        pools = {t["slug"]: t["pool"] for t in d["tasks"]}
        self.assertEqual(pools["o4"], None)
        self.assertEqual(pools["s3"], SOL)
        self.ok(*self.P, "project", "slots", SOL, "-")
        d = self.pj("next")
        self.assertNotIn("slots", d)
        self.assertTrue(all("pool" not in t for t in d["tasks"]))


class Routes(ServerTestCase):
    def setUp(self):
        super().setUp()
        conn = db.connect()
        try:
            from pmtool import models
            models.add_model(conn, SOL, "openai", SOL, runner="codex")
        finally:
            conn.close()

    def post(self, body, project="alpha", status=200, **kw):
        resp, data = self.request("POST", "/api/model-slots/%s" % project,
                                  body=body, **kw)
        self.assertEqual(resp.status, status, data)
        return json.loads(data)

    def test_get_and_post(self):
        d = self.get("/api/model-slots/alpha")
        self.assertEqual([p["model"] for p in d["pools"]], [None])
        self.get("/api/model-slots/nope", status=404)
        d = self.post({"model": SOL, "slots": 4})
        self.assertEqual(d["pools"][1], {
            "model": SOL, "slots": 4, "running": 0, "free": 4, "ready": [],
            "ready_count": 0})
        self.assertEqual(d["changed"], {"model": SOL, "slots": 4,
                                        "changed": True})
        d = self.post({"model": SOL, "slots": None})
        self.assertEqual([p["model"] for p in d["pools"]], [None])
        for body, field in (({"model": SOL, "slots": 33}, "slots"),
                            ({"model": SOL, "slots": "4"}, "slots"),
                            ({"model": SOL, "slots": True}, "slots"),
                            ({"model": SOL, "slots": 2.5}, "slots"),
                            ({"model": SOL}, "slots"),
                            ({"model": "nope", "slots": 2}, "model"),
                            ({"slots": 2}, "model")):
            with self.subTest(body=body):
                self.assertEqual(self.post(body, status=400).get("field"),
                                 field)
        self.assertIn("unknown field", self.post(
            {"model": SOL, "slots": 1, "x": 1}, status=400)["error"])
        self.post({"model": SOL, "slots": 1}, project="nope", status=404)
        self.post({"model": SOL, "slots": 1}, status=403,
                  headers={"X-PM-Token": None})

    def test_put_api_prefs_refuses_the_key(self):
        resp, data = self.request("PUT", "/api/prefs", body={
            "scope": "project", "project": "alpha",
            "key": model_slots.KEY, "value": {SOL: 9}})
        self.assertEqual(resp.status, 403, data)


class WhoMaySetIt(unittest.TestCase):
    """Setting is PM-only (pmtool/pm_gate.py); tests/test_hosts.py's table
    has the row for every actor."""

    def test_gate_rule(self):
        from pmtool import cli, pm_gate
        parser = cli.build_parser([], plugins=False)
        self.assertIsNone(pm_gate.rule_for(parser.parse_args(
            ["project", "slots"])))
        self.assertEqual(pm_gate.rule_for(parser.parse_args(
            ["project", "slots", SOL, "-"])),
            (pm_gate.PM, "pm project slots MODEL N|-"))


class BoardFiles(unittest.TestCase):
    def test_the_settings_row(self):
        self.assertEqual(board_files.features()["settings-model-slots"][0],
                         "settings-model-slots.js")
        js = board_files.read("settings-model-slots.js")
        self.assertIn('projectRow({ after: "max_workers"', js)
        self.assertIn('"/api/model-slots/"', js)
        self.assertNotIn('"/api/prefs', js)
        self.assertLessEqual(len(js.splitlines()), 400)


# ---------------------------------------------------------------- launch

try:
    from tests.test_worker_runtime import WorkerCase
except ImportError:  # pragma: no cover
    WorkerCase = None


@unittest.skipIf(WorkerCase is None, "no worker test harness")
class LaunchAtTheLimit(WorkerCase if WorkerCase else unittest.TestCase):
    """``pm worker launch`` refuses a run on a full model before any
    claim, worktree or run (the fake runner never starts)."""

    def test_refused_before_anything(self):
        self.ok(*self.P, "task", "add", "t2", "Task two")
        self.ok(*self.P, "project", "slots", "local", "1")
        self.launch()
        before = self.events("run_start")
        out, err = self.pfail("worker", "launch", "t2", "--brief", self.brief)
        self.assertIn("pm did not start t2: model local has 1 of 1 worker "
                      "slots in use in project demo (running: t1). Wait for "
                      "one to end, or change it with `pm project slots local "
                      "N`.", err)
        self.assertEqual(self.events("run_start"), before)
        self.assertFalse(os.path.exists(os.path.join(
            os.path.dirname(self.repo), ".pm-worktrees", "demo", "t2")))
        self.assertIsNone(db.get_task(db.connect(), "demo", "t2")["branch"]
                          or None)
        recs = [r for r in self.records() if "t2" in json.dumps(r)]
        self.assertEqual(recs, [])
        # The dry run still describes the launch.
        d = self.pj("worker", "launch", "t2", "--brief", self.brief,
                    "--dry-run")
        self.assertTrue(d["dry_run"])


if __name__ == "__main__":
    unittest.main()


# ---------------------------------------------------------------- Chrome

BROWSER = os.environ.get("PM_BROWSER_TESTS") == "1"
ROW = ".model-slots"


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class SlotsRowInChrome(unittest.TestCase):
    """Settings > Project > Slots per model with the keyboard only: add a
    model, set its count, Esc, remove it; then the layout at 390, 1024 and
    1440 px, light and dark (PM_SHOTS_DIR keeps the screenshots)."""

    @classmethod
    def setUpClass(cls):
        from tests.test_board_leftovers_4 import Browser

        def prepare(conn):
            from pmtool import models
            models.add_model(conn, SOL, "openai", SOL, runner="codex")
            db.upsert_project(conn, "demo", max_workers=3)
        cls.b = Browser(cls, n_tasks=10, prepare=prepare)

    def conn(self):
        c = db.connect(str(self.b.db_path))
        self.addCleanup(c.close)
        return c

    def own(self):
        return model_slots.load(self.conn(), "demo")

    def visit(self, w, scheme="light"):
        b = self.b
        b.cdp.call("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": scheme}])
        if w == 390:
            b.cdp.call("Emulation.setDeviceMetricsOverride", width=390,
                       height=844, deviceScaleFactor=1, mobile=True)
        else:
            b.size(w, 900)
        b.open("/settings/project?project=demo")
        b.wait("(() => { const n = document.getElementById("
               "'set-model-slots-add'); return n && n.options.length &&"
               " n.options[0].value; })()", 15)

    def active(self):
        return self.b.js("(() => { const a = document.activeElement;"
                         " return a.id || a.getAttribute('aria-label') ||"
                         " a.textContent; })()")

    def state_is(self, text):
        self.b.wait("document.querySelector('%s .settings-state')"
                    ".textContent === %s" % (ROW, json.dumps(text)), 10)

    def test_add_set_escape_and_remove_with_the_keyboard(self):
        b = self.b
        self.visit(1440)
        # Right under "Workers at once"; Tab goes from it to the select.
        self.assertIn("set-max-workers", b.js(
            "document.querySelector('%s').previousElementSibling"
            ".querySelector('input').id" % ROW))
        b.js("document.getElementById('set-max-workers').focus()")
        b.key("Tab")
        self.assertEqual(self.active(), "set-model-slots-add")
        b.key("g")  # type-ahead: the first enabled model starting with g
        self.assertEqual(b.js("document.getElementById("
                              "'set-model-slots-add').value"), SOL)
        b.key("Tab")
        self.assertEqual(self.active(),
                         "Add the chosen model with slots of its own")
        b.key("Enter")
        self.state_is("Saved")
        self.assertEqual(self.own(), {SOL: 1})
        # Focus is on the new row's number, its text selected: type 4.
        b.wait("document.activeElement.type === 'number'", 5)
        self.assertEqual(b.js("document.activeElement.labels[0]"
                              ".textContent"), SOL)
        b.cdp.call("Input.insertText", text="4")
        b.key("Enter")
        deadline = time.monotonic() + 10
        while self.own() != {SOL: 4} and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertEqual(self.own(), {SOL: 4})
        # Out of range: refused here, nothing sent; Esc puts it back.
        b.js("document.activeElement.select()")
        b.cdp.call("Input.insertText", text="40")
        b.key("Enter")
        b.wait("!document.querySelector('%s .field-error').hidden" % ROW, 5)
        self.assertEqual(b.js("document.activeElement"
                              ".getAttribute('aria-invalid')"), "true")
        b.key("Escape")
        self.assertEqual(b.js("document.activeElement.value"), "4")
        self.assertIsNone(b.js("document.activeElement"
                               ".getAttribute('aria-invalid')"))
        self.assertEqual(self.own(), {SOL: 4})
        # Tab to Remove, Enter: back to sharing; focus on the select.
        b.key("Tab")
        self.assertEqual(self.active(), "Remove gpt-6.2-sol (back to "
                         "sharing Workers at once)")
        b.js("document.activeElement.scrollIntoView({block: 'center'})")
        b.shot("model-slots-focus-remove")  # PM_SHOTS_DIR: the focus ring
        b.key("Enter")
        b.wait("document.activeElement.id === 'set-model-slots-add'", 10)
        self.assertEqual(self.own(), {})
        self.assertTrue(b.js("document.querySelector('.model-slots-list')"
                             ".hidden"))
        # The CLI sets one: a poll brings it in.
        model_slots.set_count(self.conn(), "demo", SOL, 3)
        b.wait("(() => { const n = document.querySelector("
               "'.model-slots-row input'); return n && n.value === '3';"
               " })()", 20)

    def test_layout_at_widths_and_schemes(self):
        b = self.b
        model_slots.set_count(self.conn(), "demo", SOL, 4)
        shots = os.environ.get("PM_SHOTS_DIR")
        for w in (390, 1024, 1440):
            for scheme in ("light", "dark"):
                with self.subTest(w=w, scheme=scheme):
                    self.visit(w, scheme)
                    b.wait("!!document.querySelector('.model-slots-row "
                           "input')", 10)
                    b.js("document.querySelector('%s').scrollIntoView("
                         "{block: 'center'})" % ROW)
                    time.sleep(0.3)
                    over = b.js("document.documentElement.scrollWidth -"
                                " document.documentElement.clientWidth")
                    self.assertLessEqual(over, 0)
                    boxes = b.js("""[...document.querySelectorAll(
                        '.model-slots input, .model-slots select, .model-slots button')].map(n => {
                        const r = n.getBoundingClientRect();
                        return [r.left, r.right, r.height, innerWidth]; })""")
                    self.assertEqual(len(boxes), 4)
                    for left, right, height, width in boxes:
                        self.assertGreaterEqual(left, 0)
                        self.assertLessEqual(right, width)
                        self.assertGreaterEqual(height, 44 if w == 390
                                                else 24)
                    if shots:
                        b.shot("model-slots-%d-%s" % (w, scheme))
