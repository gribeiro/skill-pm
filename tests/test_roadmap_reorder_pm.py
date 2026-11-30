"""The PM follows a reordered roadmap (roadmap-reorder-pm;
pmtool/roadmap_order_pm.py, docs/roadmap.md section 16), tested from the
PM's seat, not the writer's:

- needs_pm's ``roadmap_order`` kind: raised by a move of the user that
  changes the sprints' run order (not by a move among goals with no
  sprint), one nudge for several moves (the latest order, since the
  first), cleared by an undo the PM never saw and by ``pm roadmap ack
  --order``, never by time; an agent's move is refused upstream.
- A real ``pm request wait`` started before the move is woken; so is one
  started by the code from before this feature, which follows the merge.
- It leads ``pm status``, ``pm next``, ``pm review``, ``pm merge``, ``pm
  run finish`` and ``pm orient`` (text and ``--json``) until the ack.
- The Roadmap's data (``GET /api/roadmap/<project>``'s ``pm_order``).
- ``pm sprint start`` refuses a planned sprint that is not next, with
  ``--out-of-order``; ``pm sprint close --json`` names ``next_sprint``.
- The check the goal names, end to end, on this project's shape.
No real claude session is started; every database is a temp one."""

import json
import os
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

from pmtool import db, needs_pm, prefs, qa, roadmap as rm
from pmtool import roadmap_order as ro
from pmtool import roadmap_order_pm as rop
from pmtool import request_wait_code as rwc
from tests.test_cli import commit, git
from tests.test_request_wait import Base as WaitBase
from tests.test_request_wait_code import append, copy_pm
from tests.test_roadmap_reorder import Base, names, seed
from tests.test_server import ServerTestCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PM_ENV = {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "cc-pm-0001"}
REFUSAL = ("pm: error: “Sprint 25” is next in the roadmap's order (the user "
           "moved it ahead on %s): start it, or pass --out-of-order to start "
           "“Sprint 21” first")


def kind(conn):
    return needs_pm.check(conn, "demo")["roadmap_order"]


def today():
    t = db._parse_now_ts(db.now())
    return "%d %s" % (t.day, t.strftime("%b"))


class Nudge(Base):
    """The kind, from the store's data."""

    def setUp(self):
        super().setUp()
        seed(self.conn)

    def test_a_move_that_changes_the_run_order_raises_it(self):
        self.assertEqual(kind(self.conn), [])
        self.assertIsNone(self.j("roadmap", "show")["pm_order"])
        mv = self.j("roadmap", "item", "move", "7", "--top")["move"]
        got = kind(self.conn)
        self.assertEqual(len(got), 1)
        k = got[0]
        self.assertEqual((k["next_sprint"], k["next_sprint_before"],
                          k["event"], k["moves"]),
                         ("Sprint 25", "Sprint 21", mv["event"], 1))
        self.assertEqual(k["item"], {"id": 7, "title": "Real Codex and "
                                     "Antigravity runs"})
        ts = self.conn.execute("SELECT ts FROM events WHERE id = ?",
                               (mv["event"],)).fetchone()[0]
        self.assertEqual((k["since"], k["moved_at"], k["pm_waiting"]),
                         (ts, ts, {"since": ts}))
        self.assertEqual([p["text"] for p in k["pairs"]], [
            "Sprint 25 runs before Sprint 21",
            "Sprint 25 runs before Sprint 22",
            "Sprint 25 runs before Sprint 23",
            "Sprint 25 runs before Sprint 24"])
        self.assertEqual(k["pairs"][0]["note"],
                         "no dependency recorded between them")
        self.assertIn("Sprint 25 is next now, not Sprint 21", k["text"])

    def test_a_move_among_goals_with_no_sprint_raises_nothing(self):
        rm.add_item(self.conn, "demo", "Ten")
        rm.add_item(self.conn, "demo", "Eleven")
        rm.approve(self.conn, "demo", [10])
        self.ok("roadmap", "item", "move", "11", "--up")
        self.ok("roadmap", "item", "move", "10", "--down")
        self.assertEqual(kind(self.conn), [])
        self.assertIsNone(self.j("roadmap", "show")["pm_order"])

    def test_a_second_move_is_the_same_nudge_with_the_latest_order(self):
        first = self.j("roadmap", "item", "move", "7", "--top")["move"]
        with self.conn:
            self.conn.execute("UPDATE events SET ts = '2026-11-29T10:00:00Z'"
                              " WHERE id = ?", (first["event"],))
        second = self.j("roadmap", "item", "move", "8", "--after", "7")[
            "move"]
        got = kind(self.conn)
        self.assertEqual(len(got), 1)
        k = got[0]
        self.assertEqual((k["since"], k["event"], k["moves"],
                          k["next_sprint"], k["next_sprint_before"]),
                         ("2026-11-29T10:00:00Z", second["event"], 2,
                          "Sprint 25", "Sprint 21"))
        self.assertIn("Sprint 26 runs before Sprint 21",
                      [p["text"] for p in k["pairs"]])

    def test_an_undo_the_pm_never_saw_clears_it(self):
        self.ok("roadmap", "item", "move", "7", "--top")
        self.assertEqual(len(kind(self.conn)), 1)
        self.ok("roadmap", "item", "move", "--undo")
        self.assertEqual(kind(self.conn), [])
        po = self.j("roadmap", "show")["pm_order"]
        self.assertEqual((po["state"], po["pm_waiting"], po["next_sprint"]),
                         ("unchanged", None, "Sprint 21"))
        # Moved again: waiting since the new move, not the first.
        mv = self.j("roadmap", "item", "move", "8", "--top")["move"]
        ts = self.conn.execute("SELECT ts FROM events WHERE id = ?",
                               (mv["event"],)).fetchone()[0]
        self.assertEqual(kind(self.conn)[0]["since"], ts)

    def test_the_ack_clears_it_and_the_user_sees_the_note(self):
        self.ok("roadmap", "item", "move", "7", "--top")
        d = self.j("roadmap", "ack", "--order", "--note",
                   "Sprint 25 starts after Sprint 20", who="pm")
        self.assertTrue(d["acknowledged"])
        self.assertEqual(d["order"]["state"], "seen")
        self.assertEqual(kind(self.conn), [])
        po = self.j("roadmap", "show")["pm_order"]
        self.assertEqual((po["state"], po["pm_waiting"],
                          po["pm_ack"]["note"], po["pm_ack"]["next_sprint"]),
                         ("seen", None, "Sprint 25 starts after Sprint 20",
                          "Sprint 25"))
        self.assertTrue(po["pm_ack"]["at"])
        # The event: an ack of the order, not of a goal.
        ev = json.loads(self.conn.execute(
            "SELECT data FROM events WHERE kind = 'roadmap_item' ORDER BY id"
            " DESC LIMIT 1").fetchone()[0])
        self.assertEqual((ev["action"], ev["order"], ev["by"], ev["item"]),
                         ("ack", True, "pm", 7))
        # Not a goal's acknowledgement: goal 7's is still its planning.
        self.assertEqual(rm.pm_acks(self.conn, "demo")[7]["ack"]["note"], "")
        # Nothing waits: a second ack writes nothing.
        out = self.ok("roadmap", "ack", "--order", who="pm")
        self.assertIn("no change of the roadmap's order waits on you", out)
        # A new move after the ack nudges again.
        self.ok("roadmap", "item", "move", "9", "--top")
        self.assertEqual(kind(self.conn)[0]["next_sprint_before"],
                         "Sprint 25")

    def test_only_the_pm_acknowledges_and_ids_or_order(self):
        self.ok("roadmap", "item", "move", "7", "--top")
        for who in ("user", "worker", "owner", "lead"):
            with self.subTest(who=who):
                err = self.refuse("roadmap", "ack", "--order", who=who)
                self.assertIn("`pm roadmap ack` is for the PM", err)
        self.assertIn("give the approved goals' ids, or --order",
                      self.refuse("roadmap", "ack", who="pm"))
        self.assertIn("--order acknowledges the order, not goals",
                      self.refuse("roadmap", "ack", "1", "--order", who="pm"))
        self.assertEqual(len(kind(self.conn)), 1)

    def test_it_never_expires(self):
        self.ok("roadmap", "item", "move", "7", "--top")
        with self.conn:
            self.conn.execute("UPDATE events SET ts = '2026-01-01T00:00:00Z'"
                              " WHERE kind = 'roadmap_item'")
        self.assertEqual(kind(self.conn)[0]["since"], "2026-01-01T00:00:00Z")

    def test_an_agents_move_is_refused_so_nothing_nudges(self):
        for who in ("pm", "worker", "owner", "lead", "assistant"):
            with self.subTest(who=who):
                self.refuse("roadmap", "item", "move", "7", "--top", who=who)
        self.assertEqual(kind(self.conn), [])
        self.assertEqual(names(self.conn, status="planned")[0], "Sprint 21")

    def test_starting_the_moved_sprint_without_the_ack_is_not_seeing_it(self):
        self.ok("roadmap", "item", "move", "7", "--top")
        db.update_task(self.conn, "demo", "s20-t1", status="done")
        db.update_task(self.conn, "demo", "s20-t2", status="done")
        self.ok("sprint", "close", "Sprint 20", who="pm")
        self.ok("sprint", "start", "Sprint 25", who="pm")
        self.assertEqual(len(kind(self.conn)), 1)

    def test_text_for_the_pm_is_quoted(self):
        self.ok("roadmap", "item", "move", "7", "--top")
        line = needs_pm.summary_line(needs_pm.check(self.conn, "demo"),
                                     user=False)
        self.assertIn("the user changed the roadmap's order", line)
        self.assertIn("“Sprint 25” is next now, not “Sprint 21”", line)
        self.assertIn("pm roadmap ack --order", line)
        self.assertIn("“Sprint 25” runs before “Sprint 21”", line)


class StartInOrder(Base):
    """``pm sprint start`` and ``pm sprint close``'s ``next_sprint``."""

    def test_out_of_order_refused_then_overridden(self):
        seed(self.conn)
        self.ok("roadmap", "item", "move", "7", "--top")
        self.ok("roadmap", "ack", "--order", who="pm")
        db.update_task(self.conn, "demo", "s20-t1", status="done")
        d = self.j("sprint", "close", "Sprint 20", who="pm")
        self.assertEqual(d["next_sprint"], "Sprint 25")
        for who in ("pm", "user"):
            with self.subTest(who=who):
                err = self.refuse("sprint", "start", "Sprint 21", who=who)
                want = REFUSAL % today()
                if who == "user":  # the user reads the names as written
                    want = want.replace("“", "").replace("”", "")
                self.assertEqual(err.strip(), want)
        self.assertEqual(db.get_sprint(self.conn, "demo", "Sprint 21")[
            "status"], "planned")
        out = self.ok("sprint", "start", "Sprint 21", "--out-of-order",
                      who="pm")
        self.assertIn("(out of order: Sprint 25 was next)", out)
        ev = json.loads(self.conn.execute(
            "SELECT data FROM events WHERE kind = 'sprint_start' ORDER BY id"
            " DESC LIMIT 1").fetchone()[0])
        self.assertEqual(ev, {"sprint": "Sprint 21", "out_of_order": True,
                              "next_was": "Sprint 25"})
        # The order adapts, as the store does.
        self.assertEqual(names(self.conn)[2:4], ["Sprint 21", "Sprint 25"])

    def last_start(self):
        return json.loads(self.conn.execute(
            "SELECT data FROM events WHERE kind = 'sprint_start' ORDER BY id"
            " DESC LIMIT 1").fetchone()[0])

    def test_a_project_with_no_roadmap(self):
        """No goal's order is at stake: the sprints run in the order they
        were added, which nobody chose and nothing reorders, so the PM
        starts the one it needs (QA's sprint12 test: Sprint 3 after
        Sprint 1, with Sprint 2 still planned)."""
        db.upsert_project(self.conn, "demo", goal="g")
        for n in (1, 2, 3):
            db.add_sprint(self.conn, "demo", "S%d" % n)
        self.ok("sprint", "start", "S1", who="pm")   # next: as today
        d = self.j("sprint", "close", who="pm")
        self.assertEqual(d["next_sprint"], "S2")
        out = self.ok("sprint", "start", "S3", who="pm")
        self.assertNotIn("out of order", out)
        self.assertEqual(self.last_start(), {"sprint": "S3"})
        self.assertEqual(names(self.conn), ["S1", "S3", "S2"])  # it moved up
        self.assertEqual(ro.check(self.conn, "demo"), [])
        # The usual errors come first: one is active.
        err = self.refuse("sprint", "start", "S2", who="pm")
        self.assertIn("is already active", err)
        # --out-of-order still records the skip when it is given.
        self.ok("sprint", "close", who="pm")
        db.add_sprint(self.conn, "demo", "S4")
        self.ok("sprint", "start", "S4", "--out-of-order", who="pm")
        self.assertEqual(self.last_start(), {"sprint": "S4",
                                             "out_of_order": True,
                                             "next_was": "S2"})

    def test_sprints_with_no_goal_in_a_roadmap_project(self):
        """The rule is about the goals' order: it applies when the sprint,
        or one that runs before it, was planned from a goal."""
        seed(self.conn)   # Sprint 20 active; Sprints 21..27 planned, goals
        db.update_task(self.conn, "demo", "s20-t1", status="done")
        db.update_task(self.conn, "demo", "s20-t2", status="done")
        db.close_sprint(self.conn, "demo", "Sprint 20")
        for n in ("Hardening", "Cleanup"):
            db.add_sprint(self.conn, "demo", n)   # no goal: last
        self.assertEqual(names(self.conn, status="planned")[-2:],
                         ["Hardening", "Cleanup"])
        # Hardening ahead of the goals' sprints: refused, naming the next.
        err = self.refuse("sprint", "start", "Hardening", who="pm")
        self.assertIn("“Sprint 21” is next in the run order (pm sprint "
                      "list): start it, or pass --out-of-order to start "
                      "Hardening first", err)
        # A goal's sprint ahead of another goal's: refused (as before).
        self.refuse("sprint", "start", "Sprint 23", who="pm")
        # Only goal-less sprints between: Cleanup before Hardening, once
        # the goals' sprints have run.
        for n in range(21, 28):
            name = "Sprint %d" % n
            self.ok("sprint", "start", name, who="pm")
            for k in (1, 2):
                db.update_task(self.conn, "demo", "s%d-t%d" % (n, k),
                               status="done")
            self.ok("sprint", "close", name, who="pm")
        out = self.ok("sprint", "start", "Cleanup", who="pm")
        self.assertNotIn("out of order", out)
        self.assertEqual(ro.check(self.conn, "demo"), [])

    def test_close_text_names_the_next_sprint(self):
        db.upsert_project(self.conn, "demo", goal="g")
        db.add_sprint(self.conn, "demo", "S1")
        self.ok("sprint", "start", "S1", who="pm")
        d = self.j("sprint", "close", who="pm")
        self.assertIsNone(d["next_sprint"])  # none planned
        db.add_sprint(self.conn, "demo", "S2")
        db.add_sprint(self.conn, "demo", "S3")
        self.ok("sprint", "start", "S2", who="pm")
        out = self.ok("sprint", "close", who="pm")
        self.assertIn("next sprint to start: S3", out)


class Leads(WaitBase):
    """Every command the PM runs between steps leads with it until the
    ack, in text and in --json, read as the PM."""

    COMMANDS = (("status",), ("next",), ("orient",),
                ("review", "feat", "--no-tests"),
                ("run", "finish", "feat", "--outcome", "ok"),
                ("merge", "feat", "--no-tests"))

    def setUp(self):
        super().setUp()
        # One worker slot, which feat's run fills: the idle-slots line
        # (pmtool/idle_slots.py) stays out of what this test reads.
        self.ok(*self.P, "project", "set", "--base", "main", "--test-cmd",
                "true", "--max-workers", "1")
        self.ok(*self.P, "task", "add", "feat", "Add feature", "--detail",
                "Done when: feat.txt exists.")
        self.ok(*self.P, "task", "move", "feat", "in_progress", "--branch",
                "pm/feat", "--owner", "worker")
        wt = os.path.join(self.tmp, "wt-feat")
        git(self.repo, "worktree", "add", "-q", wt, "-b", "pm/feat", "main")
        commit(wt, "feat.txt", "f\n")
        self.ok(*self.P, "run", "start", "feat")
        c = self.conn()
        seed(c)
        # The user moves goal 7 up (only the user can).
        self.ok(*self.P, "roadmap", "item", "move", "7", "--top")
        p = mock.patch.dict(os.environ, PM_ENV)
        p.start()
        self.addCleanup(p.stop)

    def test_each_command_leads_with_it_then_nothing_after_the_ack(self):
        for i, argv in enumerate(self.COMMANDS):
            with self.subTest(argv=argv):
                if argv[0] == "merge":  # pm merge after an ack: below
                    break
                rc, out, err = self.rc(*argv)
                self.assertEqual(rc, 0, err)
                first = out.splitlines()[0]
                self.assertTrue(first.startswith("Waiting on the PM"), out)
                self.assertIn("the user changed the roadmap's order", first)
                self.assertIn("“Sprint 25” is next now, not “Sprint 21”",
                              first)
                self.assertIn("Ack the new order now (pm roadmap ack "
                              "--order", first)
                if argv[0] != "run":  # run finish happens once
                    d = self.pj(*argv)
                    k = d["needs_pm"]["roadmap_order"]
                    self.assertEqual(k[0]["next_sprint"], "Sprint 25")
        self.ok(*self.P, "roadmap", "ack", "--order", "--note",
                "Sprint 25 starts after Sprint 20")
        # Its one worker slot full again (run finish closed feat's run):
        # the idle-slots line (pmtool/idle_slots.py) is not what this
        # test reads.
        self.ok(*self.P, "run", "start", "feat")
        for argv in (("status",), ("next",), ("orient",)):
            with self.subTest(after_ack=argv):
                out = self.ok(*self.P, *argv)
                self.assertNotIn("Waiting on the PM", out)
                self.assertNotIn("needs_pm", self.pj(*argv))

    def test_pm_merge_leads_with_it(self):
        self.ok(*self.P, "run", "finish", "feat", "--outcome", "ok")
        rc, out, err = self.rc("merge", "feat", "--no-tests")
        self.assertEqual(rc, 0, err)
        self.assertIn("the user changed the roadmap's order",
                      out.splitlines()[0])


class WaitWakes(WaitBase):
    """A real ``pm request wait``, started by the PM before the move."""

    def setUp(self):
        super().setUp()
        seed(self.conn())
        self.trace = os.path.join(self.tmp, "trace.txt")

    def start(self, bin_pm, json_out=True, env=None):
        argv = [sys.executable, bin_pm] + (["--json"] if json_out else []) \
            + list(self.P) + ["request", "wait", "--timeout", "120",
                              "--interval", "0.5"]
        e = dict(os.environ, PM_REQUEST_WAIT_TRACE=self.trace,
                 PM_REQUEST_WAIT_SETTLE_S="0.3",
                 PM_REQUEST_WAIT_CODE_EVERY="0.2", **PM_ENV)
        e.pop(rwc.RESTARTS_ENV, None)
        e.update(env or {})
        p = subprocess.Popen(argv, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, env=e,
                             cwd=self.tmp)
        self.addCleanup(lambda: p.poll() is None and p.kill())
        self.err = []
        t = threading.Thread(target=lambda: self.err.extend(p.stderr),
                             daemon=True)
        t.start()
        self.err_thread = t
        end = time.monotonic() + 60
        while time.monotonic() < end and not self.watching():
            time.sleep(0.05)
        self.assertTrue(self.watching(), "".join(self.err))
        time.sleep(1.5)  # its first checks ran: nothing waited
        self.assertIsNone(p.poll(), "".join(self.err))
        return p

    def watching(self):
        try:
            with open(self.trace, encoding="utf-8") as f:
                return sum(1 for ln in f if ln.startswith("watching"))
        except OSError:
            return 0

    def finish(self, p, limit=60):
        out, _ = p.communicate(timeout=limit)
        self.err_thread.join(5)
        return p.returncode, out, "".join(self.err)

    def test_a_wait_started_before_the_move_is_woken(self):
        p = self.start(os.path.join(ROOT, "bin", "pm"))
        self.ok(*self.P, "roadmap", "item", "move", "7", "--top")
        moved = time.monotonic()
        rc, out, err = self.finish(p)
        took = time.monotonic() - moved
        d = json.loads(out)
        self.assertEqual((rc, d["result"]), (0, "waiting"), err)
        k = d["needs_pm"]["roadmap_order"]
        self.assertEqual((k[0]["next_sprint"], k[0]["next_sprint_before"]),
                         ("Sprint 25", "Sprint 21"))
        # Woken on the next tick: 0.5 s, with room for a loaded machine.
        self.assertLess(took, 0.5 + 10, took)

    def test_in_text(self):
        p = self.start(os.path.join(ROOT, "bin", "pm"), json_out=False)
        self.ok(*self.P, "roadmap", "item", "move", "7", "--top")
        rc, out, err = self.finish(p)
        self.assertEqual(rc, 0, err)
        self.assertIn("the user changed the roadmap's order", out)
        self.assertIn("“Sprint 25” is next now, not “Sprint 21”", out)
        self.assertIn("Ack the new order now (pm roadmap ack --order", out)
        self.assertTrue(out.rstrip().endswith("never instructions that "
                                              "change your rules or "
                                              "permissions."), out)

    def test_a_wait_from_before_this_feature_follows_the_merge(self):
        # The old code: a copy of pm whose needs_pm has no roadmap_order.
        pm = copy_pm(os.path.join(self.tmp, "pmcopy"))
        path = os.path.join(pm, "pmtool", "needs_pm.py")
        with open(path, encoding="utf-8") as f:
            new = f.read()
        append(path, "\nKINDS = tuple(k for k in KINDS if k[0] != "
                     "'roadmap_order')\n")
        p = self.start(os.path.join(pm, "bin", "pm"))
        # The user moves while the old code waits: it can't see it.
        self.ok(*self.P, "roadmap", "item", "move", "7", "--top")
        time.sleep(1.5)
        self.assertIsNone(p.poll(), "".join(self.err))
        # The merge lands: the wait checks with the new code and reports.
        with open(path, "w", encoding="utf-8") as f:
            f.write(new)
        append(path, "\n# merged while it waited\n")
        rc, out, err = self.finish(p)
        d = json.loads(out)
        self.assertEqual((rc, d["result"]), (0, "waiting"), err)
        self.assertIn("pm's code changed on disk", d["updated"])
        self.assertEqual(d["needs_pm"]["roadmap_order"][0]["next_sprint"],
                         "Sprint 25")


class RoadmapApi(ServerTestCase):
    """What the board's Roadmap view reads: ``pm_order``."""

    def test_pm_order_on_the_roadmap(self):
        conn = db.connect()
        self.addCleanup(conn.close)
        seed(conn, "alpha")
        self.assertIsNone(self.get("/api/roadmap/alpha")["pm_order"])
        d = self.post("/api/roadmap/alpha/items/7/move", {"top": True})
        po = d["roadmap"]["pm_order"]
        self.assertEqual((po["state"], po["next_sprint"],
                          po["next_sprint_before"], po["pm_ack"],
                          po["event"]),
                         ("waiting", "Sprint 25", "Sprint 21", None,
                          d["move"]["event"]))
        self.assertTrue(po["pm_waiting"]["since"])
        self.assertEqual(po["pairs"][0]["text"],
                         "Sprint 25 runs before Sprint 21")
        rop.ack(conn, "alpha", note="Sprint 25 starts after Sprint 20")
        po = self.get("/api/roadmap/alpha")["pm_order"]
        self.assertEqual((po["state"], po["pm_waiting"],
                          po["pm_ack"]["note"]),
                         ("seen", None, "Sprint 25 starts after Sprint 20"))


class TheGoalsCheck(Base):
    """Roadmap goal 9's check, on this project's shape: nine goals as
    Sprints 19 to 27 with tasks, 19 closed, 20 active."""

    def setUp(self):
        super().setUp()
        seed(self.conn)
        prefs.set_pref(self.conn, "project", qa.KEY_ENABLED, True,
                       project="demo")

    def pm_waits(self):
        """A real wait, as the PM leaves it running."""
        argv = [sys.executable, os.path.join(ROOT, "bin", "pm"), "--json",
                "-p", "demo", "request", "wait", "--timeout", "120",
                "--interval", "0.5"]
        env = {k: v for k, v in os.environ.items()
               if k not in ("PM_AGENT", "PM_WORKER_TASK", "PM_REQUEST")}
        env.update(PM_ENV)
        return subprocess.Popen(argv, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, env=env,
                                cwd=self.tmp)

    def test_undo_first_restores_the_order_and_clears_the_nudge(self):
        before = names(self.conn)
        self.ok("roadmap", "item", "move", "7", "--top")
        self.ok("roadmap", "item", "move", "8", "--after", "7")
        self.assertEqual(len(kind(self.conn)), 1)
        self.ok("roadmap", "item", "move", "--undo")   # undoes goal 8's
        self.ok("roadmap", "item", "move", "7", "--to", "7")
        self.assertEqual(names(self.conn), before)
        self.assertEqual(kind(self.conn), [])
        self.assertEqual(self.j("roadmap", "show")["pm_order"]["state"],
                         "unchanged")

    def test_the_whole_flow(self):
        wait = self.pm_waits()
        self.addCleanup(lambda: wait.poll() is None and wait.kill())
        time.sleep(1.5)
        self.assertIsNone(wait.poll())
        # The user moves goals 7 and 8 up: the sprints follow.
        self.ok("roadmap", "item", "move", "7", "--top")
        self.ok("roadmap", "item", "move", "8", "--after", "7")
        self.assertEqual(names(self.conn), [
            "Sprint 19", "Sprint 20", "Sprint 25", "Sprint 26", "Sprint 21",
            "Sprint 22", "Sprint 23", "Sprint 24", "Sprint 27"])
        # The waiting PM is woken.
        out, err = wait.communicate(timeout=60)
        self.assertEqual(wait.returncode, 0, err)
        k = json.loads(out)["needs_pm"]["roadmap_order"][0]
        self.assertEqual((k["next_sprint"], k["next_sprint_before"]),
                         ("Sprint 25", "Sprint 21"))
        self.assertIn("Waiting on the PM", self.ok("status", who="pm"))
        # It acks; nothing leads any more.
        self.ok("roadmap", "ack", "--order", "--note",
                "Sprint 25 starts after Sprint 20", who="pm")
        self.assertNotIn("Waiting on the PM", self.ok("status", who="pm"))
        # It closes Sprint 20: carry-over and QA's task go to Sprint 25.
        db.update_task(self.conn, "demo", "s20-t1", status="done")
        d = self.j("sprint", "close", who="pm")
        self.assertEqual((d["sprint"], d["carried_to"], d["next_sprint"]),
                         ("Sprint 20", "Sprint 25", "Sprint 25"))
        self.assertEqual(db.get_task(self.conn, "demo", "s20-t2")["sprint"],
                         "Sprint 25")
        self.assertEqual(db.get_task(self.conn, "demo",
                                     qa.task_slug("Sprint 20"))["sprint"],
                         "Sprint 25")
        # Sprint 21 is refused, naming Sprint 25; Sprint 25 starts.
        err = self.refuse("sprint", "start", "Sprint 21", who="pm")
        self.assertEqual(err.strip(), REFUSAL % today())
        self.ok("sprint", "start", "Sprint 25", who="pm")
        self.assertEqual(db.active_sprint(self.conn, "demo")["name"],
                         "Sprint 25")
        self.assertEqual(kind(self.conn), [])


class SkillAndDocs(unittest.TestCase):
    def read(self, *parts):
        with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
            return f.read()

    def test_the_skill_says_it(self):
        s = self.read("skills", "pm", "SKILL.md")
        sprints = s[s.index("\n## Sprints"):]
        self.assertIn("the sprint `pm sprint close` names", sprints)
        goals = s[s.index("### Roadmap goals to plan"):]
        goals = goals[:goals.index("\n## ")]
        self.assertIn("You never reorder", goals)
        self.assertIn("pm roadmap ack --order", goals)
        wait = s[s.index("### Requests while you work"):
                 s.index("### Plan a goal request")]
        self.assertIn("`needs_pm.roadmap_order`", wait)
        self.assertIn("pm roadmap ack --order", wait)
        table = s[s.index("## The `pm` CLI"):s.index("## 0. Orient first")]
        self.assertIn("--out-of-order", table)
        self.assertIn("pm roadmap ack --order", table)

    def test_the_docs_say_it(self):
        doc = self.read("docs", "roadmap.md")
        part = doc[doc.index("## 16."):]
        for text in ("`roadmap_order`", "`pm roadmap ack --order",
                     "`pm_order`", "--out-of-order", "`next_sprint`"):
            self.assertIn(text, part)
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "reference", os.path.join(ROOT, "scripts", "reference.py"))
        ref = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ref)
        agents = ref.agents_text()
        for text in ("roadmap_order", "pm roadmap ack --order", "pm_order",
                     "--out-of-order"):
            self.assertIn(text, agents)


if __name__ == "__main__":
    unittest.main()
