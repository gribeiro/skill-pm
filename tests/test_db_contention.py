"""Write contention in the shipped configuration (docs/db-spike.md,
follow-up 1): 12 writer processes, each making 50 real writes through
``pmtool.db`` (notes, status moves, events, new tasks) on its own
connection, as ``pm`` commands do, while another process polls the events
and tasks as the board does, all on a temp database.

It fails on any ``database is locked`` (or other ``sqlite3`` error), on a
write whose event isn't there exactly once (or a failed write that left
one), and on a p95 write latency over 500 ms, the decision line's
threshold for looking at Postgres again. The spike measured p95 of 16 to
70 ms with 6 to 12 such writers on a machine at load average 20 to 31, so
the bound has room for a loaded machine running the suite 4 jobs wide; a
CPU-starved run makes the writers slower in turn, not more of them
collide.

``test_fails_with_no_busy_timeout`` is the test of the test: with the busy
timeout at 0 the same run must report locked writes."""

import os
import tempfile
import time
import unittest

from pmtool import db
from tests import db_procs

WRITERS = 12
WRITES = 50
LIMIT_MS = 500.0


class Contention(unittest.TestCase):
    def run_once(self, busy_ms=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return db_procs.contend(tmp.name, WRITERS, WRITES, busy_ms=busy_ms,
                                limit_ms=LIMIT_MS)

    def test_shipped_configuration_has_no_busy_errors(self):
        r = self.run_once()
        self.assertEqual(r["problems"], [], r)
        self.assertEqual(r["writes"], WRITERS * WRITES)
        self.assertGreater(r["polls"], 0)
        if os.environ.get("PM_CONTENTION_REPORT"):
            print("\ncontention: %r" % (r,))

    def test_fails_with_no_busy_timeout(self):
        r = self.run_once(busy_ms=0)
        if os.environ.get("PM_CONTENTION_REPORT"):
            print("\ncontention, busy timeout 0: %r" % (r,))
        self.assertTrue(any("database is locked" in p for p in r["problems"]),
                        r)
        # A write that failed left nothing behind: no wrong event counts.
        self.assertFalse(any("wrong event count" in p
                             for p in r["problems"]), r)


class ConnectionSettings(unittest.TestCase):
    """What ``db.connect`` sets (docs/storage.md, "Connection settings")."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "pm.db")
        self.conn = db.connect(self.path)
        self.addCleanup(self.conn.close)

    def pragma(self, name, conn=None):
        return (conn or self.conn).execute("PRAGMA %s" % name).fetchone()[0]

    def test_pragmas(self):
        self.assertEqual(self.pragma("journal_mode"), "wal")
        self.assertEqual(self.pragma("synchronous"), 1)  # NORMAL
        self.assertEqual(self.pragma("foreign_keys"), 1)
        self.assertEqual(self.pragma("busy_timeout"),
                         int(db.BUSY_TIMEOUT_S * 1000))
        self.assertEqual(db.BUSY_TIMEOUT_S, 10)
        self.assertIsInstance(self.conn, db.Connection)

    def test_optimize_analyzes_and_restores_the_timeout(self):
        db.upsert_project(self.conn, "p", goal="g")
        for i in range(20):
            db.add_task(self.conn, "p", "t%d" % i, "T")
        db.list_tasks(self.conn, "p")
        self.assertTrue(db.optimize(self.conn))
        names = {r[0] for r in self.conn.execute(
            "SELECT name FROM sqlite_master")}
        self.assertIn("sqlite_stat1", names)
        self.assertEqual(self.pragma("busy_timeout"), 10000)

    def test_optimize_never_waits_long_for_the_lock(self):
        other = db.connect(self.path)
        self.addCleanup(other.close)
        db.upsert_project(self.conn, "p", goal="g")
        db.list_tasks(self.conn, "p")
        other.execute("BEGIN IMMEDIATE")
        self.addCleanup(other.rollback)
        t = time.monotonic()
        db.optimize(self.conn)  # ran (nothing to do) or gave up: no raise
        self.assertLess(time.monotonic() - t, 5.0)
        self.assertEqual(self.pragma("busy_timeout"), 10000)

    def test_optimize_every(self):
        saved = dict(db._optimized)
        self.addCleanup(db._optimized.update, saved)
        db._optimized["at"] = None
        # The first ask only starts the clock; a short-lived server never
        # runs it.
        self.assertFalse(db.optimize(self.conn, every=3600))
        self.assertFalse(db.optimize(self.conn, every=3600))
        db._optimized["at"] -= 3601
        self.assertTrue(db.optimize(self.conn, every=3600))
        self.assertFalse(db.optimize(self.conn, every=3600))

    def test_optimize_skips_an_open_transaction(self):
        with db.write_tx(self.conn):
            self.assertFalse(db.optimize(self.conn))

    def test_no_wal_keeps_synchronous_full(self):
        # A database that can't be WAL (here: in memory) keeps FULL.
        conn = db.connect(":memory:")
        self.addCleanup(conn.close)
        self.assertNotEqual(self.pragma("journal_mode", conn), "wal")
        self.assertEqual(self.pragma("synchronous", conn), 2)  # FULL


if __name__ == "__main__":
    unittest.main()
