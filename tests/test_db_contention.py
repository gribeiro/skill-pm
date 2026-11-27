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
import unittest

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


if __name__ == "__main__":
    unittest.main()
