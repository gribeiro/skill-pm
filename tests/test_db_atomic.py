"""Atomic writes: ``db.write_tx``, ``update_task(expect_status=)`` and the
read-then-write paths built on them (docs/storage.md, "Making a claim
atomic").

The racing test starts 12 processes that, round after round, all start a
run on the same task at once and then all claim it at once: each round
has exactly one winner of each, and no losing racer logged an event.
``PM_RACE_ROUNDS`` sets the number of rounds (default 100)."""

import json
import multiprocessing
import os
import sqlite3
import tempfile
import types
import unittest

from pmtool import db, runs, squad_runtime, squads, triage
from tests import db_procs

RACERS = 12
ROUNDS = int(os.environ.get("PM_RACE_ROUNDS") or 100)


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "pm.db")
        self.conn = db.connect(self.path)
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "p", goal="g")
        db.add_task(self.conn, "p", "a", "A")

    def other(self):
        c = db.connect(self.path)
        self.addCleanup(c.close)
        return c

    def events(self, kind=None):
        rows = self.conn.execute("SELECT kind FROM events ORDER BY id")
        return [r[0] for r in rows if kind is None or r[0] == kind]


class WriteTx(Tmp):
    def test_commits_and_holds_the_write_lock(self):
        c2 = self.other()
        c2.execute("PRAGMA busy_timeout = 0")
        with db.write_tx(self.conn):
            self.assertTrue(self.conn.in_transaction)
            # Taken at BEGIN, before any write: another writer can't start.
            with self.assertRaises(sqlite3.OperationalError):
                c2.execute("BEGIN IMMEDIATE")
            self.conn.execute("UPDATE tasks SET notes = 'x'")
        self.assertFalse(self.conn.in_transaction)
        self.assertEqual(c2.execute("SELECT notes FROM tasks").fetchone()[0],
                         "x")

    def test_rolls_back_on_error(self):
        with self.assertRaises(RuntimeError):
            with db.write_tx(self.conn):
                db.log_event(self.conn, "p", "note", None, {"n": 1})
                raise RuntimeError("boom")
        self.assertFalse(self.conn.in_transaction)
        self.assertEqual(self.events("note"), [])

    def test_with_conn_inside_is_part_of_it(self):
        # db.log_event commits in `with conn:`; inside write_tx it doesn't.
        with self.assertRaises(RuntimeError):
            with db.write_tx(self.conn):
                db.log_event(self.conn, "p", "note", None, {"n": 1})
                self.assertTrue(self.conn.in_transaction)
                raise RuntimeError("boom")
        self.assertEqual(self.events("note"), [])

    def test_nested_write_tx_is_a_savepoint(self):
        with db.write_tx(self.conn):
            db.log_event(self.conn, "p", "note", None, {"n": 1})
            with self.assertRaises(ValueError):
                with db.write_tx(self.conn):
                    db.log_event(self.conn, "p", "note", None, {"n": 2})
                    raise ValueError("inner only")
            self.assertTrue(self.conn.in_transaction)
            with db.write_tx(self.conn):
                db.log_event(self.conn, "p", "note", None, {"n": 3})
        rows = self.conn.execute("SELECT data FROM events WHERE kind = "
                                 "'note' ORDER BY id").fetchall()
        self.assertEqual([json.loads(r[0])["n"] for r in rows], [1, 3])

    def test_inside_a_transaction_the_caller_began(self):
        self.conn.execute("UPDATE tasks SET notes = 'outer'")
        self.assertTrue(self.conn.in_transaction)
        with db.write_tx(self.conn):
            self.conn.execute("UPDATE tasks SET title = 'inner'")
        # Joined, not committed: the caller's transaction owns the commit.
        self.assertTrue(self.conn.in_transaction)
        self.conn.rollback()
        row = self.conn.execute("SELECT notes, title FROM tasks").fetchone()
        self.assertEqual((row[0], row[1]), ("", "A"))

    def test_plain_with_conn_outside_still_commits(self):
        with self.conn:
            self.conn.execute("UPDATE tasks SET notes = 'y'")
        self.assertFalse(self.conn.in_transaction)

    def test_atomic_decorator(self):
        seen = []

        @db.atomic
        def f(conn, x):
            seen.append(conn.in_transaction)
            return x * 2

        self.assertEqual(f(self.conn, 21), 42)
        self.assertEqual(seen, [True])
        self.assertEqual(f.__name__, "f")


class ExpectStatus(Tmp):
    def test_wins_when_the_status_matches(self):
        t = db.update_task(self.conn, "p", "a", status="in_progress",
                           expect_status="backlog")
        self.assertEqual(t["status"], "in_progress")
        self.assertEqual(self.events("status"), ["status"])

    def test_conflict_writes_nothing(self):
        db.update_task(self.other(), "p", "a", status="review")
        with self.assertRaises(db.Conflict) as cm:
            db.update_task(self.conn, "p", "a", status="in_progress",
                           notes="mine", expect_status="backlog")
        self.assertIn("review", str(cm.exception))
        self.assertIsInstance(cm.exception, ValueError)  # CLI exit 2, 400
        t = db.get_task(self.conn, "p", "a")
        self.assertEqual((t["status"], t["notes"]), ("review", ""))
        self.assertEqual(len(self.events("status")), 1)
        self.assertFalse(self.conn.in_transaction)

    def test_bad_expected_status(self):
        with self.assertRaises(ValueError):
            db.update_task(self.conn, "p", "a", status="done",
                           expect_status="nope")

    def test_event_from_is_the_row_as_replaced(self):
        # A stale read before the lock no longer leaks into the event.
        c2 = self.other()
        db.update_task(c2, "p", "a", status="review")
        db.update_task(self.conn, "p", "a", status="done")
        rows = self.conn.execute("SELECT data FROM events WHERE kind = "
                                 "'status' ORDER BY id").fetchall()
        self.assertEqual(json.loads(rows[-1][0])["from"], "review")


class Paths(Tmp):
    def test_run_start_refuses_while_another_is_open(self):
        runs.start_run(self.conn, "p", "a")
        with self.assertRaises(ValueError):
            runs.start_run(self.other(), "p", "a")
        self.assertEqual(len(self.events("run_start")), 1)
        out = runs.start_run(self.conn, "p", "a", force=True)
        self.assertEqual((out["run"], out["abandoned"]["run"]), (2, 1))

    def test_forced_start_is_one_transaction(self):
        runs.start_run(self.conn, "p", "a")
        real = db.log_event
        calls = []

        def failing(conn, project, kind, *a, **k):
            calls.append(kind)
            if kind == runs.START:
                raise RuntimeError("crash after the abandon")
            return real(conn, project, kind, *a, **k)

        db.log_event = failing
        try:
            with self.assertRaises(RuntimeError):
                runs.start_run(self.conn, "p", "a", force=True)
        finally:
            db.log_event = real
        self.assertEqual(calls, [runs.FINISH, runs.START])
        # The abandon went with the failed start: run 1 is still open.
        self.assertEqual(self.events("run_finish"), [])
        self.assertTrue(runs.summary(self.conn, "p", "a")["open"])

    def test_triage_accept_twice_makes_one_task(self):
        item = triage.add_item(self.conn, "p", "Found", "detail")
        triage.accept(self.conn, "p", item["id"])
        with self.assertRaises(ValueError):
            triage.accept(self.other(), "p", item["id"])
        self.assertEqual(len(self.events("task_add")), 2)  # a, and found

    def test_squad_exit_is_logged_once_and_spares_a_new_lead(self):
        squads.add_squad(self.conn, "p", "api")
        squads.update_squad(self.conn, "p", "api", status="running",
                            lead_pid=999991, lead_session="s1")
        seen = squads.get_squad(self.conn, "p", "api")  # both saw this
        ctx = types.SimpleNamespace(conn=self.conn, project="p")
        ctx2 = types.SimpleNamespace(conn=self.other(), project="p")
        squad_runtime._mark_exited(ctx, seen, {})
        squad_runtime._mark_exited(ctx2, seen, {})  # settled already
        self.assertEqual(len(self.events("squad_exit")), 1)
        # A new lead started after the dead one was seen: left running.
        squads.update_squad(self.conn, "p", "api", status="running",
                            lead_pid=999992, lead_session="s2")
        squad_runtime._mark_exited(ctx2, seen, {})
        self.assertEqual(squads.get_squad(self.conn, "p", "api")["status"],
                         "running")
        self.assertEqual(len(self.events("squad_exit")), 1)

    def test_second_sprint_start_is_refused(self):
        db.add_sprint(self.conn, "p", "S1")
        db.add_sprint(self.conn, "p", "S2")
        db.start_sprint(self.conn, "p", "S1")
        with self.assertRaises(ValueError):
            db.start_sprint(self.other(), "p", "S2")
        self.assertEqual([s["name"] for s in db.list_sprints(self.conn, "p")
                          if s["status"] == "active"], ["S1"])


class Racing(unittest.TestCase):
    """12 processes x ROUNDS rounds: one winner per round, for a run start
    and for a status claim, and one event of each per task."""

    def test_one_winner_per_round(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "pm.db")
        db_procs.seed(path, ROUNDS)
        ctx = multiprocessing.get_context("spawn")
        barrier = ctx.Barrier(RACERS)
        outs = [os.path.join(tmp.name, "racer-%d.json" % i)
                for i in range(RACERS)]
        procs = [ctx.Process(target=db_procs.racer,
                             args=(i, path, ROUNDS, barrier, outs[i]))
                 for i in range(RACERS)]
        for p in procs:
            p.start()
        for p in procs:
            p.join(600)
        for p in procs:
            if p.is_alive():
                p.kill()
        self.assertEqual([p.exitcode for p in procs], [0] * RACERS)
        results = []
        for o in outs:
            with open(o) as f:
                results.append(json.load(f))
        self.assertEqual([e for r in results for e in r["errors"]], [])
        for what in ("runs", "claims"):
            wins = [0] * ROUNDS
            for r in results:
                for n in r[what]:
                    wins[n] += 1
            with self.subTest(what=what):
                self.assertEqual(
                    {i: w for i, w in enumerate(wins) if w != 1}, {},
                    "rounds without exactly one winner")
        conn = db.connect(path)
        self.addCleanup(conn.close)
        counts = {(k, t): n for k, t, n in conn.execute(
            "SELECT kind, task_id, COUNT(*) FROM events WHERE kind IN"
            " ('run_start', 'status') GROUP BY kind, task_id")}
        for i in range(ROUNDS):
            tid = db.task_id(db_procs.PROJECT, "r%03d" % i)
            for kind in ("run_start", "status"):
                with self.subTest(task=tid, kind=kind):
                    self.assertEqual(counts.get((kind, tid)), 1)
        self.assertEqual(len(counts), 2 * ROUNDS)


if __name__ == "__main__":
    unittest.main()
