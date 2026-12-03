from pmtool import db, runs
from tests.test_cli import CLITestCase


class RunsTest(CLITestCase):
    def setUp(self):
        super().setUp()
        self.P = ["-p", "demo"]
        self.ok(*self.P, "task", "add", "a", "Task A")
        self.ok(*self.P, "task", "add", "b", "Task B")

    def conn(self):
        c = db.connect()
        self.addCleanup(c.close)
        return c

    def set_ts(self, kind, run, ts):
        c = self.conn()
        with c:
            rows = c.execute("SELECT id, data FROM events WHERE kind = ?",
                             (kind,)).fetchall()
            for r in rows:
                if ('"run": %d' % run) in r["data"]:
                    c.execute("UPDATE events SET ts = ? WHERE id = ?",
                              (ts, r["id"]))

    def test_numbering_per_task(self):
        self.assertEqual(self.j(*self.P, "run", "start", "a",
                                "--model", "opus")["run"], 1)
        self.ok(*self.P, "run", "finish", "a", "--outcome", "failed")
        self.assertEqual(self.j(*self.P, "run", "start", "a")["run"], 2)
        self.assertEqual(self.j(*self.P, "run", "start", "b")["run"], 1)

    def test_pairing_and_fields(self):
        self.ok(*self.P, "run", "start", "a", "--model", "opus",
                "--note", "first")
        self.ok(*self.P, "run", "finish", "a", "--outcome", "failed",
                "--verdict", "tests fail")
        self.ok(*self.P, "run", "start", "a", "--model", "sonnet")
        rs = self.j(*self.P, "run", "list", "a")["runs"]
        self.assertEqual([r["run"] for r in rs], [1, 2])
        self.assertEqual(rs[0]["outcome"], "failed")
        self.assertEqual(rs[0]["verdict"], "tests fail")
        self.assertEqual(rs[0]["model"], "opus")
        self.assertEqual(rs[0]["note"], "first")
        self.assertIsNotNone(rs[0]["finished"])
        self.assertEqual(rs[1]["model"], "sonnet")
        self.assertIsNone(rs[1]["finished"])
        self.assertIsNone(rs[1]["outcome"])
        self.assertIsNone(rs[1]["seconds"])
        self.assertEqual(set(rs[0]), {"run", "started", "finished",
                                      "outcome", "seconds", "model",
                                      "verdict", "note", "transcript",
                                      "archive", "routed_model",
                                      "routed_by", "runner", "host",
                                      "model_used"})

    def test_open_run_refused(self):
        self.ok(*self.P, "run", "start", "a")
        out, err = self.pm_fail(*self.P, "run", "start", "a")
        self.assertIn("unfinished run #1", err)
        starts = [e for e in db.list_events(self.conn(), "demo", limit=None)
                  if e["kind"] == "run_start"]
        self.assertEqual(len(starts), 1)

    def test_force_abandons_open_run(self):
        self.ok(*self.P, "run", "start", "a")
        out = self.j(*self.P, "run", "start", "a", "--force")
        self.assertEqual(out["run"], 2)
        self.assertEqual(out["abandoned"]["run"], 1)
        self.assertEqual(out["abandoned"]["outcome"], "abandoned")
        rs = runs.list_runs(self.conn(), "demo", "a")
        self.assertEqual([(r["run"], r["outcome"]) for r in rs],
                         [(1, "abandoned"), (2, None)])

    def test_finish_without_start(self):
        out, err = self.pm_fail(*self.P, "run", "finish", "a",
                                "--outcome", "ok")
        self.assertIn("no open run", err)
        self.ok(*self.P, "run", "start", "a")
        self.ok(*self.P, "run", "finish", "a", "--outcome", "ok")
        self.pm_fail(*self.P, "run", "finish", "a", "--outcome", "ok")

    def test_finish_ok_hands_an_in_progress_task_to_the_pm(self):
        self.ok(*self.P, "task", "move", "a", "in_progress", "--owner",
                "worker", "--note", "existing note")
        self.ok(*self.P, "run", "start", "a")
        self.ok(*self.P, "run", "finish", "a", "--outcome", "ok",
                "--verdict", "tests pass")
        conn = self.conn()
        task = db.get_task(conn, "demo", "a")
        self.assertEqual((task["status"], task["owner"], task["notes"]),
                         ("review", "pm", "existing note"))
        move, = [e for e in db.list_events(conn, task_id=task["id"])
                 if e["kind"] == "status" and e["data"]["to"] == "review"]
        self.assertEqual(move["data"]["run"], 1)
        self.assertEqual(runs.list_runs(conn, "demo", "a")[0]["verdict"],
                         "tests pass")
        self.pm_fail(*self.P, "run", "finish", "a", "--outcome", "ok")
        self.assertEqual(db.list_events(conn, task_id=task["id"])[0], move)

    def test_finish_respects_status_owner_and_no_move(self):
        for status, owner, outcome, flags in (
                ("in_progress", "worker", "ok", ("--no-move",)),
                ("in_progress", "you", "ok", ()),
                ("blocked", "worker", "ok", ()),
                ("in_progress", "worker", "failed", ())):
            with self.subTest(status=status, owner=owner, outcome=outcome,
                              flags=flags):
                self.ok(*self.P, "task", "move", "a", status,
                        "--owner", owner, "--note", "leave this alone")
                self.ok(*self.P, "run", "start", "a")
                self.ok(*self.P, "run", "finish", "a", "--outcome", outcome,
                        *flags)
                task = db.get_task(self.conn(), "demo", "a")
                self.assertEqual((task["status"], task["owner"], task["notes"]),
                                 (status, owner, "leave this alone"))

    def test_bad_outcome_and_unknown_task(self):
        self.pm_fail(*self.P, "run", "finish", "a", "--outcome", "meh")
        self.pm_fail(*self.P, "run", "start", "nope")
        with self.assertRaises(ValueError):
            runs.finish_run(self.conn(), "demo", "a", "meh")

    def test_replace_latest_verdict(self):
        for outcome in ("ok", "failed"):
            self.ok(*self.P, "run", "start", "a")
            self.ok(*self.P, "run", "finish", "a", "--outcome", outcome,
                    "--verdict", "original")
        c = self.conn()
        before = runs.list_runs(c, "demo", "a")
        latest = db.latest_event_id(c)

        args = (*self.P, "run", "finish", "a", "--replace-verdict", "--verdict")
        self.assertEqual(self.j(*args, "corrected"),
                         {"slug": "a", "run": 2, "verdict": "corrected"})
        [event] = db.list_events(c, "demo", since=latest)
        self.assertEqual(event["kind"], "run_verdict")
        self.assertEqual(event["data"], {"run": 2, "verdict": "corrected"})
        expected = [before[0], dict(before[1], verdict="corrected")]
        self.assertEqual(runs.list_runs(c, "demo", "a"), expected)
        self.assertEqual(runs.runs_by_task(c, "demo")[db.task_id("demo", "a")],
                         expected)
        self.assertEqual(self.ok(*args, "corrected again").strip(),
                         "replaced verdict of run #2 on a")

    def test_replace_verdict_requires_a_closed_run_and_no_open_run(self):
        finish = (*self.P, "run", "finish", "a", "--replace-verdict")
        self.assertIn("requires --verdict", self.pm_fail(*finish)[1])
        self.assertIn("has no closed run",
                      self.pm_fail(*finish, "--verdict", "why")[1])
        self.ok(*self.P, "run", "start", "a")
        self.ok(*self.P, "run", "finish", "a", "--outcome", "ok")
        self.ok(*self.P, "run", "start", "a")
        self.assertIn("has an open run",
                      self.pm_fail(*finish, "--verdict", "why")[1])

    def test_rework_and_summary(self):
        s = runs.summary(self.conn(), "demo", "a")
        self.assertEqual(s, {"runs": 0, "rework": 0, "open": False,
                             "total_seconds": 0})
        self.ok(*self.P, "run", "start", "a")
        s = runs.summary(self.conn(), "demo", "a")
        self.assertEqual((s["runs"], s["rework"], s["open"]), (1, 0, True))
        self.ok(*self.P, "run", "finish", "a", "--outcome", "failed")
        self.ok(*self.P, "run", "start", "a")
        self.ok(*self.P, "run", "finish", "a", "--outcome", "failed")
        self.ok(*self.P, "run", "start", "a")
        self.ok(*self.P, "run", "finish", "a", "--outcome", "ok")
        s = runs.summary(self.conn(), "demo", "a")
        self.assertEqual((s["runs"], s["rework"], s["open"]), (3, 2, False))

    def test_seconds_from_event_timestamps(self):
        self.ok(*self.P, "run", "start", "a")
        self.set_ts("run_start", 1, "2000-01-01T00:00:00Z")
        out = self.j(*self.P, "run", "finish", "a", "--outcome", "ok")
        self.assertGreater(out["seconds"], 10 ** 8)
        # Pairing falls back to timestamps when a finish has no seconds.
        c = self.conn()
        with c:
            c.execute("UPDATE events SET ts = ?, data = ? WHERE kind = ?",
                      ("2000-01-01T00:01:30Z",
                       '{"outcome": "ok", "run": 1}', "run_finish"))
        rs = runs.list_runs(c, "demo", "a")
        self.assertEqual(rs[0]["seconds"], 90)
        self.assertEqual(runs.summary(c, "demo", "a")["total_seconds"], 90)

    def test_task_show_json_shape(self):
        t = self.j(*self.P, "task", "show", "a")
        self.assertEqual(t["runs"], [])
        self.assertEqual(t["run_summary"], {"runs": 0, "rework": 0,
                                            "open": False,
                                            "total_seconds": 0})
        self.ok(*self.P, "run", "start", "a", "--model", "opus")
        self.ok(*self.P, "run", "finish", "a", "--outcome", "failed",
                "--verdict", "missing tests")
        self.ok(*self.P, "run", "start", "a")
        t = self.j(*self.P, "task", "show", "a")
        self.assertEqual(len(t["runs"]), 2)
        self.assertEqual(t["runs"][0]["verdict"], "missing tests")
        self.assertEqual(t["run_summary"]["runs"], 2)
        self.assertEqual(t["run_summary"]["rework"], 1)
        self.assertTrue(t["run_summary"]["open"])
        self.assertIn("events", t)
        text = self.ok(*self.P, "task", "show", "a")
        self.assertIn("runs: 2  rework: 1  open: yes", text)
        self.assertIn("#1", text)
        self.assertIn("verdict: missing tests", text)

    def test_run_list_text(self):
        self.ok(*self.P, "run", "start", "a", "--model", "opus")
        text = self.ok(*self.P, "run", "list", "a")
        self.assertIn("runs: 1", text)
        self.assertIn("#1", text)
        self.assertIn("open", text)
