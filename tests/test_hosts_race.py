"""The PM-role claim races and the heartbeat's cost (docs/hosts.md).

``Racing``: 12 processes, round after round, all claim a project nobody
holds (all of them fallbacks: exactly one wins), then all claim a project
whose PM went quiet (exactly one takes it over); one ``pm_claim`` per
project and one ``pm_demote`` per takeover, nothing logged by a loser.
``PM_RACE_ROUNDS`` sets the rounds (default 50).

``HeartbeatCost``: 12 processes run pm-like commands (a new connection, the
heartbeat, a read of every task) with the heartbeat written on every
command, the worst case, beside 4 real writers: no sqlite error and a
p95 under the contention test's 500 ms bound. ``PM_CONTENTION_REPORT=1``
prints the numbers."""

import json
import multiprocessing
import os
import tempfile
import unittest

from pmtool import db
from tests import host_procs

RACERS = 12
ROUNDS = int(os.environ.get("PM_RACE_ROUNDS") or 50)
LIMIT_MS = 500.0


class Racing(unittest.TestCase):
    def test_one_winner_per_round(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "pm.db")
        host_procs.seed(path, ROUNDS)
        ctx = multiprocessing.get_context("spawn")
        barrier = ctx.Barrier(RACERS)
        outs = [os.path.join(tmp.name, "racer-%d.json" % i)
                for i in range(RACERS)]
        procs = [ctx.Process(target=host_procs.racer,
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
        for what in ("fresh", "stale"):
            wins = [0] * ROUNDS
            for r in results:
                for n in r[what]:
                    wins[n] += 1
            with self.subTest(what=what):
                self.assertEqual({i: w for i, w in enumerate(wins) if w != 1},
                                 {}, "rounds without exactly one winner")
        conn = db.connect(path)
        self.addCleanup(conn.close)
        counts = {(k, p): n for k, p, n in conn.execute(
            "SELECT kind, project, COUNT(*) FROM events WHERE kind LIKE"
            " 'pm_%' GROUP BY kind, project")}
        for r in range(ROUNDS):
            self.assertEqual(counts.get(("pm_claim", host_procs.fresh(r))), 1)
            self.assertEqual(counts.get(("pm_claim", host_procs.stale(r))), 1)
            self.assertEqual(counts.get(("pm_demote", host_procs.stale(r))),
                             1)
            self.assertIsNone(counts.get(("pm_demote",
                                          host_procs.fresh(r))))
        holders = {p: s for p, s in conn.execute(
            "SELECT project, session_id FROM pm_roles")}
        self.assertEqual(len(holders), 2 * ROUNDS)
        self.assertNotIn("old-holder", holders.values())


class HeartbeatCost(unittest.TestCase):
    def test_every_command_writing_its_heartbeat(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        r = host_procs.run_commanders(tmp.name, 12, 40, every_s=0,
                                      writer_procs=4)
        if os.environ.get("PM_CONTENTION_REPORT"):
            print("\nheartbeat cost: %r" % (r,))
        self.assertEqual(r["problems"], [], r)
        self.assertEqual(r["commands"], 12 * 40)
        self.assertLess(r["p95"], LIMIT_MS, r)
        # Busy writes are skipped, never waited on past 200 ms; most land.
        self.assertGreater(r["wrote"], 12 * 40 // 2, r)


if __name__ == "__main__":
    unittest.main()
