"""Launch claims (``pmtool.launch_claim``): two ``pm squad launch`` /
``resume`` or ``pm worker launch`` at once start one process.

The claim itself is raced by 12 processes for ``PM_RACE_ROUNDS`` rounds
(default 50), as ``tests/test_db_atomic.py`` does; then real ``pm``
processes race to launch the same squad and the same task's worker
against the fake runners of ``tests/test_squad_runtime.py`` and
``tests/test_worker_runtime.py`` (no real claude is ever started)."""

import json
import multiprocessing
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from pmtool import db, launch_claim, squad_runtime, squads
from tests.test_squad_runtime import SquadRuntimeCase
from tests.test_worker_runtime import WorkerCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PM = os.path.join(ROOT, "bin", "pm")
RACERS = 12
ROUNDS = int(os.environ.get("PM_RACE_ROUNDS") or 50)
BARRIER_TIMEOUT = 120


def claim_racer(rid, path, rounds, barrier, out):
    """Each round all racers claim squad ``s<round>`` at once; a winner
    records a lead (as a launch does after its spawn), then releases."""
    os.environ["PM_DB"] = path
    # Every holder here is a live process on this host that releases its
    # claim within the round, so only the pid check may judge a claim. The
    # TTL is wall-clock time: a machine sleep between a winner's claim and
    # its record (15 minutes on 2026-12-01) made that live claim "stale"
    # on wake and let a second racer win the round. A live holder now keeps
    # its claim past the TTL (ClaimAcrossASleepTest), but only while ps
    # answers; on a loaded machine it may not, and then the TTL decides.
    # Expiry is test_stale_claims_expire's.
    launch_claim.TTL_S = float("inf")
    conn = db.connect(path)
    won, errors = [], []
    try:
        for r in range(rounds):
            name = "s%03d" % r
            barrier.wait(BARRIER_TIMEOUT)
            seen = squads.get_squad(conn, "race", name)
            if seen["status"] == "running":
                continue  # the launch's own "already running" check

            def still_free(c, seen=seen, name=name):
                now = squads.get_squad(c, "race", name)
                return None if now["lead_pid"] == seen["lead_pid"] else \
                    "launched meanwhile"
            try:
                with launch_claim.held(conn, "race", "squad", name,
                                       still_free):
                    squads.update_squad(conn, "race", name, status="running",
                                        lead_session="r%d" % rid,
                                        lead_pid=10000 + rid)
                    db.log_event(conn, "race", "squad_launch", None,
                                 {"squad": name, "racer": rid})
                won.append(r)
            except db.Conflict:
                pass
            except Exception as e:  # noqa: BLE001 - reported to the parent
                errors.append("%d: %s: %s" % (r, type(e).__name__, e))
    finally:
        conn.close()
        with open(out, "w") as f:
            json.dump({"won": won, "errors": errors}, f)


class ClaimTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.path = os.path.join(tmp.name, "pm.db")
        self.conn = db.connect(self.path)
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "p", goal="g")

    def rows(self):
        return self.conn.execute("SELECT key, value FROM prefs").fetchall()

    def test_second_claim_is_refused_naming_the_holder(self):
        c = launch_claim.claim(self.conn, "p", "squad", "api")
        with self.assertRaises(db.Conflict) as cm:
            launch_claim.claim(self.conn, "p", "squad", "api")
        msg = str(cm.exception)
        self.assertIn("squad 'api' is being launched by another pm process "
                      "(pid %d, claimed at %s, " % (
                          os.getpid(), time.strftime(
                              "%H:%M", time.localtime(c["t"]))), msg)
        self.assertIn("nothing was started", msg)
        # Another squad, or a worker of the same name, is independent.
        launch_claim.claim(self.conn, "p", "squad", "web")
        launch_claim.claim(self.conn, "p", "worker", "api")
        launch_claim.release(self.conn, c)
        launch_claim.claim(self.conn, "p", "squad", "api")

    def test_release_drops_only_its_own_claim_and_logs_nothing(self):
        before = self.conn.execute("SELECT COUNT(*) FROM events").fetchone()
        with launch_claim.held(self.conn, "p", "worker", "t1") as c:
            self.assertEqual([k for k, _ in self.rows()],
                             ["launch.worker.t1"])
            # Taken over as stale by someone else: our release leaves theirs.
            other = dict(json.loads(self.rows()[0][1]), token="theirs")
            self.conn.execute("UPDATE prefs SET value = ?",
                              (json.dumps(other),))
            self.conn.commit()
        self.assertEqual(len(self.rows()), 1)
        self.conn.execute("DELETE FROM prefs")
        self.conn.commit()
        with self.assertRaises(RuntimeError):
            with launch_claim.held(self.conn, "p", "worker", "t1"):
                raise RuntimeError("spawn failed")
        self.assertEqual(self.rows(), [])  # released on failure
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM events").fetchone(), before)
        self.assertEqual(c["key"], "launch.worker.t1")

    def test_refusal_from_still_free_writes_nothing(self):
        with self.assertRaises(db.Conflict) as cm:
            launch_claim.claim(self.conn, "p", "squad", "api",
                               lambda conn: "launched meanwhile (pid 9)")
        self.assertEqual(str(cm.exception), "launched meanwhile (pid 9)")
        self.assertEqual(self.rows(), [])

    def test_stale_claims_expire(self):
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        c = launch_claim.claim(self.conn, "p", "squad", "api")
        # Its process died between claiming and recording.
        self.conn.execute("UPDATE prefs SET value = json_set(value, '$.pid',"
                          " ?)", (dead.pid,))
        self.conn.commit()
        c2 = launch_claim.claim(self.conn, "p", "squad", "api")
        self.assertNotEqual(c2["token"], c["token"])
        # Too old, even with a live process (or on another host).
        old = time.time() - launch_claim.TTL_S - 1
        self.conn.execute("UPDATE prefs SET value = json_set(value, '$.t', ?,"
                          " '$.host', 'elsewhere')", (old,))
        self.conn.commit()
        launch_claim.claim(self.conn, "p", "squad", "api")
        # A fresh claim from another host counts (its pid can't be checked).
        self.conn.execute("UPDATE prefs SET value = json_set(value, '$.host',"
                          " 'elsewhere', '$.pid', ?)", (dead.pid,))
        self.conn.commit()
        with self.assertRaises(db.Conflict):
            launch_claim.claim(self.conn, "p", "squad", "api")

    def test_a_live_holder_keeps_its_claim_past_the_ttl(self):
        # Past TTL_S of wall clock (a machine sleep): the claim still
        # counts while its holder is the same live process on this host.
        c = launch_claim.claim(self.conn, "p", "squad", "api")
        self.assertIsInstance(c.get("pstart"), (int, float))
        holder = json.loads(self.rows()[0][1])
        later = time.time() + 900
        self.assertTrue(launch_claim.fresh(holder, now=later))
        self.assertTrue(launch_claim.fresh(holder, now=time.time() - 900))
        # Otherwise the TTL decides, as it did before the start time.
        sr = "pmtool.squad_runtime.ps_started"
        start = holder["pstart"]
        for why, answer in (("ps gave no answer", ("unknown", None)),
                            ("ps lists no such process", ("gone", None)),
                            ("another process has its pid",
                             ("ok", start + 60))):
            with mock.patch(sr, return_value=answer):
                self.assertFalse(launch_claim.fresh(holder, now=later), why)
                self.assertTrue(launch_claim.fresh(holder), why)
        with mock.patch(sr, return_value=("ok", start + 1)):
            self.assertTrue(launch_claim.fresh(holder, now=later))
        for why, h in (("no start time recorded",
                        {k: v for k, v in holder.items() if k != "pstart"}),
                       ("another host", dict(holder, host="elsewhere")),
                       ("an unreadable start time", dict(holder, pstart="x"))):
            self.assertFalse(launch_claim.fresh(h, now=later), why)
            self.assertTrue(launch_claim.fresh(h), why)
        launch_claim.release(self.conn, c)

    def test_ps_is_asked_before_the_write_lock(self):
        launch_claim.claim(self.conn, "p", "squad", "api")
        self.conn.execute("UPDATE prefs SET value = json_set(value, '$.t', ?)",
                          (time.time() - 900,))
        self.conn.commit()
        locked = []
        real = squad_runtime.ps_started

        def spy(pid):
            locked.append(self.conn.in_transaction)
            return real(pid)
        with mock.patch("pmtool.squad_runtime.ps_started", spy), \
                self.assertRaises(db.Conflict):
            launch_claim.claim(self.conn, "p", "squad", "api")
        self.assertIn(False, locked)
        self.assertNotIn(True, locked)

    def test_no_start_time_when_ps_gives_no_answer(self):
        launch_claim._OWN_START.clear()
        self.addCleanup(launch_claim._OWN_START.clear)
        with mock.patch("pmtool.squad_runtime.ps_started",
                        return_value=("unknown", None)):
            c = launch_claim.claim(self.conn, "p", "squad", "api")
        self.assertNotIn("pstart", c)
        holder = json.loads(self.rows()[0][1])
        self.assertFalse(launch_claim.fresh(holder, now=time.time() + 900))

    def test_long_or_odd_names_get_a_valid_key(self):
        k = launch_claim.key("worker", "x" * 80)
        self.assertLessEqual(len(k), 64)
        self.assertTrue(k.startswith("launch.worker."))

    def test_racing_processes_have_one_winner_per_round(self):
        conn = self.conn
        db.upsert_project(conn, "race", goal="race")
        for r in range(ROUNDS):
            squads.add_squad(conn, "race", "s%03d" % r)
        ctx = multiprocessing.get_context("spawn")
        barrier = ctx.Barrier(RACERS)
        outs = [os.path.join(self.tmp, "racer%d.json" % i)
                for i in range(RACERS)]
        procs = [ctx.Process(target=claim_racer,
                             args=(i, self.path, ROUNDS, barrier, outs[i]))
                 for i in range(RACERS)]
        for p in procs:
            p.start()
        for p in procs:
            p.join(BARRIER_TIMEOUT * 2)
        results = []
        for p, out in zip(procs, outs):
            self.assertEqual(p.exitcode, 0)
            with open(out) as f:
                results.append(json.load(f))
        self.assertEqual([e for r in results for e in r["errors"]], [])
        wins = sorted(r for res in results for r in res["won"])
        self.assertEqual(wins, list(range(ROUNDS)))  # one per round
        launches = conn.execute("SELECT COUNT(*) FROM events WHERE kind = "
                                "'squad_launch'").fetchone()[0]
        self.assertEqual(launches, ROUNDS)
        self.assertEqual(self.rows(), [])  # every winner released


# A launch as test_racing_processes_have_one_winner_per_round's racers do
# it, in its own process: claim squad "api" of project "race" (refused when
# a lead was recorded since it looked), then, with WAIT_FILE given, wait
# for that file before recording its lead (a launch frozen between claim
# and record), record, release. Prints "won" or "refused: <why>".
LAUNCH = r'''
import os, sys, time
sys.path.insert(0, %r)
from pmtool import db, launch_claim, squads
path, who, claimed, wait_file = sys.argv[1:5]
conn = db.connect(path)
seen = squads.get_squad(conn, "race", "api")
def still_free(c):
    now = squads.get_squad(c, "race", "api")
    return None if now["lead_pid"] == seen["lead_pid"] else "launched meanwhile"
try:
    with launch_claim.held(conn, "race", "squad", "api", still_free):
        open(claimed, "w").close()
        end = time.monotonic() + 60
        while wait_file != "-" and not os.path.exists(wait_file) and \
                time.monotonic() < end:
            time.sleep(0.02)
        squads.update_squad(conn, "race", "api", status="running",
                            lead_session=who, lead_pid=os.getpid())
        db.log_event(conn, "race", "squad_launch", None,
                     {"squad": "api", "who": who})
    print("won")
except db.Conflict as e:
    print("refused: %%s" %% e)
''' % ROOT


class ClaimAcrossASleepTest(unittest.TestCase):
    """A machine sleep between a launch's claim and its record: on wake
    the wall clock has jumped 900 s (tests/clock_jump.py), past TTL_S. A
    second launch must not take the claim of a holder that is still
    alive, or two leads start (kb machine-sleep-jumps-the-wall-clock)."""

    def setUp(self):
        from tests.clock_jump import ClockJump
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.path = os.path.join(self.tmp, "pm.db")
        conn = db.connect(self.path)
        db.upsert_project(conn, "race", goal="race")
        squads.add_squad(conn, "race", "api")
        conn.close()
        self.clock = ClockJump(self.tmp)
        self.procs = []
        self.addCleanup(self.stop_all)

    def stop_all(self):
        for p in self.procs:
            if p.poll() is None:
                p.kill()
            p.communicate()

    def start(self, who, wait=True):
        claimed = os.path.join(self.tmp, who + ".claimed")
        go = os.path.join(self.tmp, who + ".go") if wait else "-"
        p = subprocess.Popen(
            [sys.executable, "-c", LAUNCH, self.path, who, claimed, go],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            cwd=self.tmp, env=self.clock.env())
        self.procs.append(p)
        return p, claimed, go

    def wait_file(self, path, p):
        end = time.monotonic() + 60
        while not os.path.exists(path) and p.poll() is None and \
                time.monotonic() < end:
            time.sleep(0.02)
        if not os.path.exists(path):
            self.fail("%s never claimed: %s" % (path, p.communicate()))

    def launches(self):
        conn = db.connect(self.path)
        try:
            return [json.loads(r[0])["who"] for r in conn.execute(
                "SELECT data FROM events WHERE kind = 'squad_launch'")]
        finally:
            conn.close()

    def test_a_live_holder_frozen_by_a_sleep_keeps_its_claim(self):
        first, claimed, go = self.start("first")
        self.wait_file(claimed, first)
        self.clock.jump(900)          # the machine slept 15 minutes
        seen = float(subprocess.run(
            [sys.executable, "-c", "import time; print(time.time())"],
            env=self.clock.env(), stdout=subprocess.PIPE, text=True,
            timeout=60).stdout)
        self.assertGreater(seen, time.time() + 800)  # the jump took
        second = self.start("second", wait=False)[0]
        out, err = second.communicate(timeout=120)
        self.assertIn("refused: squad 'api' is being launched by another "
                      "pm process (pid %d" % first.pid, out + err)
        open(go, "w").close()         # the first launch goes on and records
        out, err = first.communicate(timeout=120)
        self.assertEqual(out.strip(), "won", err)
        self.assertEqual(self.launches(), ["first"])  # one winner

    def test_a_holder_gone_during_the_sleep_frees_the_claim(self):
        first, claimed, _ = self.start("first")
        self.wait_file(claimed, first)
        first.kill()
        first.communicate()
        self.clock.jump(900)
        out, err = self.start("second", wait=False)[0].communicate(
            timeout=120)
        self.assertEqual(out.strip(), "won", err)
        self.assertEqual(self.launches(), ["second"])


def race(argvs, env=None):
    """Start one ``bin/pm`` per argv at once; ``[(rc, out, err)]``."""
    procs = [subprocess.Popen([sys.executable, PM] + list(a),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True, env=env)
             for a in argvs]
    outs = [p.communicate(timeout=120) for p in procs]
    return [(p.returncode,) + o for p, o in zip(procs, outs)]


LOSER_TEXTS = ("is already running", "is being launched by another pm "
               "process", "was launched by another pm process meanwhile",
               # ps timed out on a busy machine: refused, nothing started
               "nothing was started, try again")


class _Race:
    N = 6

    def check_one_winner(self, results):
        won = [json.loads(out) for rc, out, err in results if rc == 0]
        rcs = [rc for rc, out, err in results]
        for rc, out, err in results:
            if rc != 0:
                self.assertTrue(any(t in err for t in LOSER_TEXTS), err)
                self.assertNotIn("Traceback", err)
        self.assertEqual(len(won), 1, results)
        self.assertEqual(sorted(rcs), [0] + [2] * (self.N - 1), results)
        return won[0]

    def reap(self, pid):
        """Kill a lead started by another process and wait until it is
        gone (its parent, the racing pm, has exited, so init reaps it)."""
        try:
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            return
        except PermissionError:
            pass  # macOS: the group holds only a zombie; wait for init to reap it
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and squad_runtime.pid_exists(pid):
            time.sleep(0.05)


class SquadLaunchRaceTest(_Race, SquadRuntimeCase):
    def test_concurrent_launches_and_resumes_start_one_lead(self):
        args = ["--json", "-p", "demo", "--repo", self.repo, "squad"]
        counts = {}
        for verb in ("launch", "resume", "launch"):
            counts[verb] = counts.get(verb, 0) + 1
            res = race([args + [verb, "api"]] * self.N)
            d = self.check_one_winner(res)
            self.addCleanup(self.reap, d["pid"])
            self.wait_for(lambda: len(self.records()) >= 1)
            time.sleep(0.3)  # a second lead, if any, would record by now
            self.assertEqual(len(self.records()), 1, self.records())
            self.assertEqual(len(self.events("squad_" + verb)),
                             counts[verb])
            self.assertEqual(self.prefs(), [])
            self.reap(d["pid"])
            self.pm("squad", "stop", "api")
            os.remove(self.record)

    def test_a_failed_spawn_releases_the_claim(self):
        with mock.patch.dict(os.environ,
                             {"PM_CLAUDE_BIN": "/nonexistent/claude"}):
            self.pfail("squad", "launch", "api")
        self.assertEqual(self.prefs(), [])
        self.launch()  # nothing left behind blocks the next launch

    def prefs(self):
        conn = db.connect()
        try:
            return conn.execute("SELECT key FROM prefs WHERE key LIKE "
                                "'launch.%'").fetchall()
        finally:
            conn.close()


class SquadLaunchSnapshotTest(SquadRuntimeCase):
    """The claim's "nothing launched meanwhile" check compares with the row
    the running check read, not one read again just before claiming: a
    launch that recorded its lead and released its claim between the two
    reads was in the second snapshot, and the late launch started a second
    lead (SquadLaunchRaceTest: 2 winners in 6 of 80 runs under load)."""

    def test_a_lead_recorded_after_the_running_check_refuses(self):
        real = squad_runtime._refuse_if_running

        def check_then_another_launch_lands(ctx, sq):
            real(ctx, sq)
            # Another pm launched, recorded its lead and released its
            # claim: right after this one's running check.
            squads.update_squad(ctx.conn, ctx.project, sq["name"],
                                status="running", lead_pid=os.getpid(),
                                lead_session="theirs")
        with mock.patch.object(squad_runtime, "_refuse_if_running",
                               check_then_another_launch_lands):
            _, err = self.pfail("squad", "launch", "api")
        self.assertIn("was launched by another pm process meanwhile", err)
        self.assertEqual(self.records(), [])
        self.assertEqual(self.events("squad_launch"), [])

    def test_marking_a_dead_lead_stopped_is_not_a_launch(self):
        d = self.launch()
        self.reap(d["pid"])
        squad_runtime._CHILDREN.pop(d["pid"], None)
        os.remove(self.record)
        # The running check finds the lead dead and marks it stopped.
        d2 = self.pj("squad", "launch", "api")
        self.pids.append(d2["pid"])
        self.wait_for(lambda: self.records())
        self.assertEqual(len(self.records()), 1)

    reap = _Race.reap


class WorkerLaunchRaceTest(_Race, WorkerCase):
    def test_concurrent_launches_start_one_worker(self):
        os.environ["FAKE_MODE"] = "wait"
        res = race([["--json", "-p", "demo", "--repo", self.repo, "worker",
                     "launch", "t1", "--brief", self.brief]] * self.N)
        d = self.check_one_winner(res)
        self.addCleanup(self.reap, d["pid"])
        self.wait_for(lambda: len(self.records()) >= 1)
        time.sleep(0.3)
        self.assertEqual(len(self.records()), 1, self.records())
        self.assertEqual(len(self.events("run_start")), 1)


if __name__ == "__main__":
    unittest.main()
