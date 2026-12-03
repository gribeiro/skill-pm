"""Every worker-slot pool is shown (task idle-slots-show-every-pool; design
docs/spikes/mixed-model-routing.md, 6.1). With per-model slots (pm project
slots) the board's idle-slots line (GET /api/projects/<p>/slots,
pmtool/static/idle-slots.js) has a line per pool with free slots, the
shared pool first, then each full pool tasks wait for; ``pm pm hold``
shows every pool; and the text the PM reads says "Start a worker on each
free slot now ..." once however many pools are idle. A project with no
per-model slots is unchanged: tests/test_idle_slots.py, untouched, proves
it. Fake runners only: no real claude or codex is started."""

import json
import os
import threading
import time
import unittest
import urllib.request

from pmtool import db, idle_slots, model_slots
from tests.board_files import served
from tests.test_model_slots import LATER, SOL, TODO, Pools

SENTENCE = "start a worker on each free slot now"
SHARED = ("1 of 3 shared slots free, 1 task ready (in the active sprint: "
          "o4)")
SOLS = "2 of 4 gpt-6.2-sol slots free, 3 tasks ready for it (s3, s4, s5)"


class TwoIdlePoolsBase(Pools):
    """o2, o3, s1, s2 running: one shared slot free with o4 ready, two sol
    slots free with s3..s5 ready."""

    def setUp(self):
        super().setUp()
        for s in ("o1", "o2", "o3", "s1", "s2"):
            self.start(s)
        self.ok(*self.P, "run", "finish", "o1", "--outcome", "ok")
        self.ok(*self.P, "task", "move", "o1", "done")


class TwoIdlePools(TwoIdlePoolsBase):

    def test_status_says_the_sentence_once(self):
        line = self.ok(*self.P, "status").splitlines()[0]
        self.assertEqual(line, "Waiting on the PM, handle first: %s; %s. %s"
                         % (SHARED, SOLS, TODO))
        self.assertEqual(line.lower().count(SENTENCE), 1)

    def test_request_wait_says_it_once(self):
        self.later(LATER)
        rc, out, _ = self.rc("request", "wait", "--timeout", "0")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out.lower().count(SENTENCE), 1, out)
        self.assertIn(SHARED + "\n" + SOLS + "\n", out)

    def test_hold_show_prints_every_pool(self):
        out = self.ok(*self.P, "pm", "hold").splitlines()
        self.assertEqual(out[1:], [SHARED[0].upper() + SHARED[1:],
                                   SOLS[0].upper() + SOLS[1:]])
        d = self.pj("pm", "hold")
        self.assertEqual([p["model"] for p in d["pools"]], [None, SOL])
        self.assertEqual(d["idle_slots"], d["pools"][0])
        self.assertNotIn("_runs", d["pools"][1])
        # A hold: one entry for every pool, still a line per pool.
        out = self.ok(*self.P, "pm", "hold", "--reason",
                      "Release first").splitlines()
        self.assertTrue(out[0].startswith("holding worker slots since"),
                        out)
        self.assertEqual(out[1:], [SHARED[0].upper() + SHARED[1:],
                                   SOLS[0].upper() + SOLS[1:]])
        out = self.ok(*self.P, "pm", "hold").splitlines()
        self.assertEqual(len(out), 3, out)
        d = self.pj("pm", "hold")
        self.assertEqual(len(d["pools"]), 1)
        self.assertEqual([x["model"] for x in d["pools"][0]["held_pools"]],
                         [SOL])

    def test_a_full_pool_is_said_once_after_the_pools(self):
        for s in ("s3", "s4"):
            self.start(s)
        out = self.ok(*self.P, "pm", "hold").splitlines()
        self.assertEqual(out[1:], [SHARED[0].upper() + SHARED[1:],
                                   "gpt-6.2-sol: 4 of 4 slots in use; 1 task "
                                   "waits for it"])

    def test_back_in_the_shared_pool_hold_shows_as_before(self):
        self.ok(*self.P, "project", "slots", SOL, "-")
        for s in ("s1", "s2"):
            self.ok(*self.P, "run", "finish", s, "--outcome", "ok")
            self.ok(*self.P, "task", "move", s, "done")
        out = self.ok(*self.P, "pm", "hold").splitlines()
        self.assertEqual(out[1:], ["1 of 3 worker slots free, 4 tasks ready "
                                   "(in the active sprint: o4, s3, s4, s5)"])
        self.assertNotIn("pools", self.pj("pm", "hold"))


class PoolLinesHelper(unittest.TestCase):
    """idle_slots.pool_lines and idle_slots.todos on their own."""

    def entry(self, model=False, free=1, **kw):
        e = {"scope": "project", "squad": None, "max_workers": 3,
             "running": 3 - free, "free": free, "ready": 1,
             "ready_here": ["a"], "ready_here_count": 1,
             "ready_in_planned_sprints": [], "ready_in_planned_count": 0,
             "stale_runs": [], "hold": None}
        if model is not False:
            e["model"] = model
        e.update(kw)
        return e

    def test_one_pool_is_facts(self):
        e = self.entry()
        self.assertEqual(idle_slots.pool_lines([e]),
                         ["1 of 3 worker slots free, 1 task ready (in the "
                          "active sprint: a)"])

    def test_todos_once_each(self):
        es = [self.entry(None), self.entry(SOL), self.entry("x", free=0)]
        self.assertEqual(idle_slots.todos(es),
                         [idle_slots.TODO, idle_slots.TODO_STALE])
        self.assertEqual(idle_slots.todos([]), [])


class SlotsRouteEveryPool(TwoIdlePoolsBase):
    def serve(self):
        from pmtool import server
        srv = server.BoardServer("127.0.0.1", 0, db_path=self.dbfile)
        srv.quiet = True
        th = threading.Thread(target=srv.serve_forever, args=(0.05,),
                              daemon=True)
        th.start()

        def stop():
            srv.shutdown()
            srv.server_close()
            th.join(5)
        self.addCleanup(stop)
        return "http://127.0.0.1:%d/api/projects/demo/slots" % srv.port

    def get(self, url):
        with urllib.request.urlopen(url, timeout=30) as r:
            return json.loads(r.read())

    def test_pools_shared_first(self):
        url = self.serve()
        d = self.get(url)
        self.assertEqual([(p["model"], p["free"], p["ready"])
                          for p in d["pools"]], [(None, 1, 1), (SOL, 2, 3)])
        self.assertEqual(d["idle_slots"], d["pools"][0])
        self.assertNotIn("_ready", d["pools"][0])
        self.ok(*self.P, "project", "slots", SOL, "-")
        self.assertNotIn("pools", self.get(url))

    def test_the_module_reads_pools(self):
        js = served("idle-slots.js")
        self.assertIn("d.pools", js)
        self.assertIn('"shared "', js)
        self.assertIn('" for it"', js)
        self.assertIn("full_pools", js)
        self.assertLessEqual(len(js.splitlines()), 400)


BROWSER = os.environ.get("PM_BROWSER_TESTS") == "1"


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class EveryPoolLineInChrome(unittest.TestCase):
    """The board line on a seeded board with two pools: a line per pool,
    shared first; the words for a payload with no pools exactly as before;
    no overflow at 390 and 1440, light and dark (PM_SHOTS_DIR keeps the
    screenshots)."""

    @classmethod
    def setUpClass(cls):
        from tests.test_board_leftovers_4 import Browser

        def prepare(conn):
            from pmtool import models, runs
            models.add_model(conn, SOL, "openai", SOL, runner="codex")
            db.upsert_project(conn, "demo", max_workers=6)
            sprint = conn.execute(
                "SELECT name FROM sprints WHERE project = 'demo' AND"
                " status = 'active'").fetchone()[0]
            db.add_task(conn, "demo", "shared-ready", "Shared ready",
                        sprint=sprint)
            for i in range(1, 6):
                db.add_task(conn, "demo", "sol-%d" % i, "Sol %d" % i,
                            sprint=sprint, model=SOL)
            for s in ("sol-1", "sol-2"):
                db.update_task(conn, "demo", s, status="in_progress")
                runs.start_run(conn, "demo", s, model=SOL)
            model_slots.set_count(conn, "demo", SOL, 4)
        cls.b = Browser(cls, n_tasks=10, prepare=prepare)

    def visit(self, w, scheme):
        b = self.b
        b.cdp.call("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": scheme}])
        if w == 390:
            b.cdp.call("Emulation.setDeviceMetricsOverride", width=390,
                       height=844, deviceScaleFactor=1, mobile=True)
        else:
            b.size(w, 900)
        b.open("/?project=demo")
        b.wait("document.querySelectorAll('#idle-slots:not([hidden]) "
               ".idle-slots-count').length === 2", 20)

    def lines(self):
        return self.b.js("[...document.querySelectorAll('#idle-slots p')]"
                         ".map(p => p.className + '|' + p.textContent)")

    def test_a_line_per_pool_shared_first(self):
        self.visit(1440, "light")
        got = self.lines()
        self.assertRegex(got[0], r"^idle-slots-count\|\d of 6 shared worker "
                         r"slots free, \d+ tasks? ready \(")
        self.assertEqual(got[1], "idle-slots-count|2 of 4 gpt-6.2-sol worker "
                         "slots free, 3 tasks ready for it (3 in the active "
                         "sprint).")

    def test_the_words_for_each_payload(self):
        self.visit(1440, "light")
        e = {"max_workers": 6, "running": 1, "free": 5, "ready": 4,
             "ready_here_count": 2, "ready_in_planned_count": 2,
             "stale_runs": [], "hold": None}
        full = {"model": SOL, "slots": 4, "running": 4, "waiting": 1}
        got = self.b.js("""import('/idle-slots.js').then(m => {
            const e = %s, full = %s;
            const one = m.slotLines({project: 'demo', idle_slots: e, hold: null});
            const sh = Object.assign({}, e, {model: null, full_pools: [full]});
            const two = m.slotLines({project: 'demo', idle_slots: sh, hold: null,
                pools: [sh]});
            return [one, two].map(ls => ls.map(l => l.cls + '|' + l.text));
        })""" % (json.dumps(e), json.dumps(full)))
        self.assertEqual(got[0], [
            "idle-slots-count|5 of 6 worker slots free, 4 tasks ready (2 in "
            "the active sprint, 2 in planned sprints)."])
        self.assertEqual(got[1], [
            "idle-slots-count|5 of 6 shared worker slots free, 4 tasks ready "
            "(2 in the active sprint, 2 in planned sprints).",
            "idle-slots-full|gpt-6.2-sol: 4 of 4 worker slots in use; 1 task "
            "waits for it."])

    def test_layout_at_widths_and_schemes(self):
        b = self.b
        for w in (390, 1440):
            for scheme in ("light", "dark"):
                with self.subTest(w=w, scheme=scheme):
                    self.visit(w, scheme)
                    b.js("document.getElementById('idle-slots')"
                         ".scrollIntoView({block: 'center'})")
                    time.sleep(0.3)
                    self.assertLessEqual(b.js(
                        "document.documentElement.scrollWidth -"
                        " document.documentElement.clientWidth"), 0)
                    boxes = b.js("""[...document.querySelectorAll(
                        '#idle-slots p')].map(n => {
                        const r = n.getBoundingClientRect();
                        return [r.left, r.right, innerWidth]; })""")
                    self.assertEqual(len(boxes), 2)
                    for left, right, width in boxes:
                        self.assertGreaterEqual(left, 0)
                        self.assertLessEqual(right, width)
                    b.shot("idle-slots-pools-%d-%s" % (w, scheme))


if __name__ == "__main__":
    unittest.main()
