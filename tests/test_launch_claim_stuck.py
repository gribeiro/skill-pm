"""A launch that hangs while its process stays alive keeps its claim
(``pmtool.launch_claim``): the refusal says who holds it, for how long
(awake time when it can be told, else the wall clock, said as such) and
what to do; held longer than ``LONG_S``, the exact command that stops
that process. ``pm recover`` lists such a claim and changes nothing.

The holder is a helper process of this test that claims and then waits:
it ends by itself when this test process is gone or after
``HOLD_S`` seconds by the monotonic clock, and every test stops it. No
real claude is started (the squad tests use the fake lead of
tests/test_squad_reach.py)."""

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from pmtool import (db, launch_claim, ref_fence, squad_actions as sa,
                    squad_runtime, squads)
from pmtool.squad_messages import fence
from tests.test_squad_messages import MARKERS
from tests.test_squad_actions import BoardActionCase
from tests.test_squad_wake_never_silent import WakeCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PM = os.path.join(ROOT, "bin", "pm")
HOLD_S = 300

HOLDER = r"""
import json, os, sys, time
with open(sys.argv[1]) as f:
    cfg = json.load(f)
sys.path.insert(0, cfg["root"])
from pmtool import db, launch_claim
parent = os.getppid()
conn = db.connect(cfg["path"])
launch_claim.claim(conn, cfg["project"], cfg["kind"], cfg["name"])
open(cfg["flag"], "w").close()
end = time.monotonic() + %d
while time.monotonic() < end and os.getppid() == parent:
    time.sleep(0.2)
""" % HOLD_S

# A Linux ``ps -o lstart= -p PID`` line (procps-ng, LC_ALL=C): the same
# shape as macOS's, two spaces before a one-digit day.
LINUX_LSTART = "Tue Dec  1 12:27:44 2026\n"


def ps_run(stdout, returncode=0):
    return subprocess.CompletedProcess(["ps"], returncode, stdout, "")


class Holders:
    """Start and stop claim holders; age their claims."""

    def hold(self, path, project, kind, name):
        d = tempfile.mkdtemp(dir=self.tmp)
        flag, script = os.path.join(d, "claimed"), os.path.join(d, "h.py")
        with open(script, "w") as f:
            f.write(HOLDER)
        with open(os.path.join(d, "h.json"), "w") as f:
            json.dump({"root": ROOT, "path": str(path), "project": project,
                       "kind": kind, "name": name, "flag": flag}, f)
        p = subprocess.Popen(
            [sys.executable, script, os.path.join(d, "h.json")],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(self._stop, p)
        end = time.monotonic() + 60
        while not os.path.exists(flag) and p.poll() is None and \
                time.monotonic() < end:
            time.sleep(0.02)
        if not os.path.exists(flag):
            self.fail("the holder never claimed: %s" % (p.communicate(),))
        return p

    @staticmethod
    def _stop(p):
        if p.poll() is None:
            p.kill()
        p.communicate()

    def age(self, conn, k, wall, awake=None, drop_awake=False):
        """Move claim ``k``'s times ``wall`` (and ``awake``) seconds back."""
        v = json.loads(conn.execute("SELECT value FROM prefs WHERE key = ?",
                                    (k,)).fetchone()[0])
        v["t"] -= wall
        if drop_awake:
            v.pop("awake", None)
        elif awake is not None and "awake" in v:
            v["awake"] -= awake
        conn.execute("UPDATE prefs SET value = ? WHERE key = ?",
                     (json.dumps(v), k))
        conn.commit()
        return v


class RefusalTextTest(Holders, unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.path = os.path.join(self.tmp, "pm.db")
        self.conn = db.connect(self.path)
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "p", goal="g")
        self.k = launch_claim.key("squad", "api")

    def refusal(self, user=True):
        with mock.patch("pmtool.ref_fence.for_user", return_value=user), \
                self.assertRaises(launch_claim.Held) as cm:
            launch_claim.claim(self.conn, "p", "squad", "api")
        self.assertIsInstance(cm.exception, db.Conflict)
        return str(cm.exception), cm.exception.info

    def test_a_young_claim_says_who_and_since_when_and_to_wait(self):
        p = self.hold(self.path, "p", "squad", "api")
        text, info = self.refusal()
        at = re.search(r"claimed at (\d\d:\d\d), (\d+) seconds? ago\)",
                       text)
        self.assertIsNotNone(at, text)
        self.assertTrue(text.startswith(
            "squad 'api' is being launched by another pm process (pid %d, "
            "claimed at " % p.pid), text)
        self.assertIn("; nothing was started. Wait for it to finish, then "
                      "check `pm squad ps`", text)
        self.assertFalse(info["long"])
        self.assertIsNone(info["stop"])
        for word in ("kill", "pm prefs", "stuck"):
            self.assertNotIn(word, text)

    def test_an_old_claim_says_how_to_stop_its_process(self):
        p = self.hold(self.path, "p", "squad", "api")
        self.age(self.conn, self.k, 18 * 60, awake=18 * 60)
        text, info = self.refusal()
        self.assertTrue(info["long"] and info["same"], info)
        self.assertIn("(pid %d, claimed at " % p.pid, text)
        self.assertRegex(text, r"claimed at \d\d:\d\d, 18 minutes ago\)")
        self.assertIn("A launch takes seconds, so that process looks stuck.",
                      text)
        # What the process is: its command line as ps shows it, fenced.
        state, cmd = squad_runtime.ps_command(p.pid)
        self.assertEqual(state, "ok")
        self.assertIn("looks stuck. It is this process (its command line, "
                      "as ps shows it): “%s”. To free" % cmd, text)
        self.assertTrue(text.endswith(
            "To free the claim, stop it with `kill %d`, then run your "
            "command again." % p.pid), text)
        self.assertNotIn("\n", text)  # pm: error: is one line
        self.assertEqual(info["stop"], "kill %d" % p.pid)
        self.assertNotIn("pm prefs", text)
        # Nothing was written: the holder's claim is as it was.
        self.assertEqual(json.loads(self.conn.execute(
            "SELECT value FROM prefs").fetchone()[0])["pid"], p.pid)

    def test_an_agent_reads_the_command_line_as_reference_data(self):
        p = self.hold(self.path, "p", "squad", "api")
        self.age(self.conn, self.k, 900, awake=900)
        text, _ = self.refusal(user=False)
        _, cmd = squad_runtime.ps_command(p.pid)
        self.assertIn("It is this process (its command line, as ps shows "
                      "it): %s. To free" % ref_fence.quote(cmd, 300,
                                                           user=False), text)
        self.assertIn("stop it with `kill %d`" % p.pid, text)
        self.assertTrue(text.endswith("\n" + ref_fence.QUOTED), text)
        self.assertNotIn("pm prefs", text)

    def test_the_error_printer_keeps_the_command_line_readable(self):
        p = self.hold(self.path, "p", "squad", "api")
        self.age(self.conn, self.k, 900, awake=900)
        env = {k: v for k, v in os.environ.items() if k not in MARKERS}
        env["PM_DB"] = self.path
        r = subprocess.run(
            [sys.executable, "-c", "import sys; sys.path.insert(0, %r); "
             "from pmtool import cli, db, launch_claim; "
             "c = db.connect(%r)\ntry:\n    launch_claim.claim(c, 'p', "
             "'squad', 'api')\nexcept launch_claim.Held as e:\n"
             "    cli._fail(str(e), False)" % (ROOT, self.path)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            env=env, timeout=120)
        _, cmd = squad_runtime.ps_command(p.pid)
        self.assertIn("as ps shows it): “%s”." % cmd, r.stderr)
        self.assertNotIn("[masked]", r.stderr)

    def test_a_machine_sleep_counts_by_awake_time(self):
        # 18 minutes by the clock, 1 minute awake: a launch frozen by a
        # sleep is not stuck, and the text says both.
        self.hold(self.path, "p", "squad", "api")
        self.age(self.conn, self.k, 18 * 60, awake=60)
        text, info = self.refusal()
        if info["awake_s"] is None:
            self.skipTest("no awake clock on this platform")
        self.assertFalse(info["long"])
        self.assertRegex(text, r"claimed at \d\d:\d\d, 18 minutes ago by the "
                         r"clock, of which the machine was awake for "
                         r"(1 minute|6\d seconds)\); nothing")
        self.assertIn("Wait for it to finish", text)
        self.assertNotIn("kill", text)

    def test_no_awake_time_is_said_as_the_wall_clock(self):
        p = self.hold(self.path, "p", "squad", "api")
        self.age(self.conn, self.k, 18 * 60, drop_awake=True)
        text, info = self.refusal()
        self.assertIsNone(info["awake_s"])
        self.assertRegex(text, r"claimed at \d\d:\d\d, 18 minutes ago by the "
                         r"clock, which counts time the machine slept\); "
                         r"nothing")
        self.assertIn("`kill %d`" % p.pid, text)

    def test_ps_with_no_command_line_still_names_the_stop(self):
        p = self.hold(self.path, "p", "squad", "api")
        self.age(self.conn, self.k, 900, awake=900)
        with mock.patch("pmtool.squad_runtime.ps_command",
                        return_value=("unknown", None)):
            text, info = self.refusal()
        self.assertIn("(ps did not show its command line just now.)", text)
        self.assertEqual(info["stop"], "kill %d" % p.pid)

    def test_a_board_server_holder_is_said(self):
        info = {"pid": 7, "here": True, "host": "h", "long": True,
                "same": True, "claimed": "14:02", "wall_s": 1000.0,
                "awake_s": 1000.0, "board": True, "command": "pm serve",
                "stop": "kill 7", "started": None}
        text = launch_claim.busy_text("squad", "api", {"pid": 7}, info)
        self.assertIn(launch_claim.BOARD_NOTE, text)
        page, fix = launch_claim.page_text(info)
        self.assertIn("That process is the board's own server", page)
        self.assertEqual(fix, "kill 7")

    def test_the_awake_clock_is_shared_and_skips_sleep(self):
        a = launch_claim._awake()
        if a is None:
            self.skipTest("no awake clock on this platform")
        out = subprocess.run(
            [sys.executable, "-c", "import sys; sys.path.insert(0, %r); "
             "from pmtool import launch_claim; print(launch_claim._awake())"
             % ROOT], stdout=subprocess.PIPE, text=True, timeout=60).stdout
        # Another process reads the same clock (not one of its own).
        self.assertLess(abs(float(out) - a), 60)


class LinuxStartTimeTest(unittest.TestCase):
    """The start-time comparison of a live holder (``_holder_here``) with
    Linux ``ps`` output: procps computes ``lstart`` from the boot time, so
    two reads can differ by a second (``START_SLACK_S``)."""

    def setUp(self):
        p = mock.patch("pmtool.launch_claim._pid_alive", return_value=True)
        p.start()
        self.addCleanup(p.stop)

    def started(self, stdout=LINUX_LSTART, rc=0):
        with mock.patch("pmtool.squad_runtime.subprocess.run",
                        return_value=ps_run(stdout, rc)):
            return squad_runtime.ps_started(4242)

    def here(self, pstart, stdout=LINUX_LSTART, rc=0):
        with mock.patch("pmtool.squad_runtime.subprocess.run",
                        return_value=ps_run(stdout, rc)):
            return launch_claim._holder_here({"pid": 4242,
                                              "pstart": pstart})

    def test_linux_lstart_parses(self):
        state, t = self.started()
        self.assertEqual(state, "ok")
        self.assertEqual(time.localtime(t)[:6], (2026, 12, 1, 12, 27, 44))

    def test_a_one_second_difference_is_the_same_process(self):
        _, t = self.started()
        for d in (0, 1, -1, 2, -2):
            self.assertTrue(self.here(t + d), d)
        # One second either way from a read that itself was one off.
        _, later = self.started("Tue Dec  1 12:27:45 2026\n")
        self.assertEqual(later - t, 1)
        self.assertTrue(self.here(later - 1))

    def test_a_bigger_difference_is_another_process(self):
        _, t = self.started()
        for d in (3, -3, 60):
            self.assertFalse(self.here(t + d), d)

    def test_no_answer_or_no_process_is_not_the_holder(self):
        _, t = self.started()
        self.assertFalse(self.here(t, "", 1))          # ps: no such pid
        self.assertFalse(self.here(t, "garbage\n", 0))  # unreadable
        self.assertEqual(self.started("", 1), ("gone", None))
        self.assertEqual(self.started("", 0), ("unknown", None))


class RecoverListsStuckClaimsTest(Holders, unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.path = os.path.join(self.tmp, "pm.db")
        self.conn = db.connect(self.path)
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "p", goal="g")

    def recover(self, *extra):
        env = {k: v for k, v in os.environ.items() if k not in MARKERS}
        env["PM_DB"] = self.path
        r = subprocess.run([sys.executable, PM, "-p", "p", "--repo", self.tmp,
                            "recover"] + list(extra), stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, text=True, env=env,
                           cwd=self.tmp, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_only_a_stuck_claim_is_listed_and_nothing_changes(self):
        young = self.hold(self.path, "p", "worker", "t1")
        old = self.hold(self.path, "p", "squad", "api")
        self.age(self.conn, launch_claim.key("squad", "api"), 900, awake=900)
        before = self.conn.execute(
            "SELECT key, value FROM prefs ORDER BY key").fetchall()
        out = self.recover()
        self.assertIn("stuck launch: squad 'api' is being launched by another "
                      "pm process (pid %d, claimed at " % old.pid, out)
        _, cmd = squad_runtime.ps_command(old.pid)
        f = fence(cmd)
        self.assertIn("looks stuck.\nIt is this process (its command line, "
                      "as ps shows it):\n%stext\n%s\n%s\nTo free the claim, "
                      "stop it with `kill %d`, then run your command again."
                      % (f, cmd, f, old.pid), out)
        self.assertNotIn(str(young.pid), out)
        data = json.loads(self.recover("--json"))
        self.assertEqual([(c["kind"], c["name"], c["pid"], c["stop"])
                          for c in data["stuck_launches"]],
                         [("squad", "api", old.pid, "kill %d" % old.pid)])
        self.assertEqual(self.conn.execute(
            "SELECT key, value FROM prefs ORDER BY key").fetchall(), before)
        # Its process gone: the claim no longer counts, nothing is listed.
        old.kill()
        old.communicate()
        self.assertNotIn("stuck launch", self.recover())


class BoardStuckClaimTest(Holders, BoardActionCase):
    """The Squads row's start and resume answer (409 ``busy``)."""

    def test_a_young_claim_names_the_process_and_says_wait(self):
        p = self.hold(db.db_path(), "demo", "squad", "api")
        status, out = self.call("start")
        self.assertEqual((status, out["reason"]), (409, "busy"), out)
        self.assertRegex(out["error"], r"^Another start of this lead is under "
                         r"way \(by the PM, a message to the squad or another "
                         r"tab: pm process %d, claimed at \d\d:\d\d, \d+ "
                         r"seconds? ago\), so nothing new was started\. Wait "
                         r"a moment, then look again\.$" % p.pid)
        self.assertIsNone(out["fix"])

    def test_an_old_claim_gives_the_stop_command(self):
        p = self.hold(db.db_path(), "demo", "squad", "api")
        conn = self.conn()
        self.age(conn, launch_claim.key("squad", "api"), 900, awake=900)
        for verb in ("start", "resume"):
            status, out = self.call(verb)
            self.assertEqual((status, out["reason"]), (409, "busy"), out)
            self.assertIn("Another start of this lead has held its claim for "
                          "too long (pm process %d, claimed at " % p.pid,
                          out["error"])
            self.assertIn("A start takes seconds, so that process looks "
                          "stuck. Its command line: ", out["error"])
            self.assertTrue(out["error"].endswith(
                "Stop it with the command below, then start the lead "
                "again."), out["error"])
            self.assertEqual(out["fix"], "kill %d" % p.pid)
            self.assertIn("`kill %d`" % p.pid, out["why"])
        self.assertEqual(self.records(), [])
        # The row doesn't say a start is under way: none is.
        self.assertNotEqual(self.row()["lead"]["state"], "starting")

    def test_failed_words_without_a_holder_are_as_before(self):
        self.assertTrue(sa.failed("busy", "x", "api", "start")["text"]
                        .startswith("Another start of this lead was already "
                                    "under way"))


class ThreadStuckClaimTest(Holders, WakeCase):
    """A message to a stopped lead whose squad's claim is stuck: the wake
    is refused and the thread says why, with the command (Copy)."""

    def test_the_thread_names_the_stop_command(self):
        self.stopped_lead()
        p = self.hold(db.db_path(), "demo", "squad", "api")
        conn = self.conn()
        self.age(conn, launch_claim.key("squad", "api"), 900, awake=900)
        self.user("squad", "say", "api", "hello")
        self.wait_for(self.failed, timeout=60, what="the failure notice")
        n = self.failed()[-1]
        self.assertEqual(n["command"], "kill %d" % p.pid)
        self.assertIn("The lead could not be woken: another start of this "
                      "lead has held its claim for too long (claimed at ",
                      n["text"])
        self.assertIn("in pm process %d (" % p.pid, n["text"])
        self.assertIn("so that process looks stuck: stop it with kill %d."
                      % p.pid, n["text"])
        self.assertNotIn("pm prefs", n["text"])
        self.assertEqual(self.view()["lead"], "unreachable")
        # Another message alone won't wake it while that process holds the
        # claim: the notice, the thread's top line (retry) and the Squads
        # row say what will, from one function.
        retry = launch_claim.retry_text({"pid": p.pid,
                                         "stop": "kill %d" % p.pid}, "api")
        self.assertEqual(retry, "once pm process %d has stopped (kill %d), "
                         "your next message or Start tries again (or pm "
                         "squad wake api)" % (p.pid, p.pid))
        self.assertEqual((n["cause"], n["retry"]), ("stuck", retry))
        self.assertTrue(n["text"].endswith("still unread for it; %s."
                                           % retry), n["text"])
        self.assertNotIn("the next message tries again", n["text"])
        row = [r for r in squads.board_rows(conn, "demo")
               if r["name"] == "api"][0]
        self.assertEqual(row["wake_failed"]["cause"], "stuck")
        self.assertEqual(row["wake_failed"]["why"],
                         "another start of this lead looks stuck; " + retry)

    def test_a_young_claim_is_still_waking(self):
        self.stopped_lead()
        self.hold(db.db_path(), "demo", "squad", "api")
        self.assertEqual(self.view()["lead"], "waking")
        # Under way, not stuck: no failure is said, and the row isn't
        # "can't be woken".
        self.assertEqual(self.failed(), [])
        row = [r for r in squads.board_rows(self.conn(), "demo")
               if r["name"] == "api"][0]
        self.assertIsNone(row["wake_failed"])
        self.assertNotEqual(row["lead"]["state"], "unreachable")


if __name__ == "__main__":
    unittest.main()
