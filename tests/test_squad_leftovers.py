"""Squad paths the live dogfood run didn't reach (docs/squad-live-dogfood.md,
"Not covered"): a lead stopped by its turn or budget cap, ``pm squad
integrate`` refusals (conflict, dirty or switched main checkout), a dirty
integration worktree, the totals in exit events, the board's liveness cache,
and ``pm status --squads`` vs ``pm squad ps`` on a dead lead.

Leads are the fake ``claude`` from :mod:`tests.test_squad_runtime`; git work
happens under the test's temp dir (HOME is a temp dir, so worktrees too).
"""

import os
import signal
import subprocess
import time
import unittest
from unittest import mock

from pmtool import squad_runtime, squads
from pmtool.squad_cli import STALE_RUNNING
from tests.test_cli import commit, git
from tests.test_squad_merge import SquadMergeTestCase
from tests.test_squad_runtime import SquadRuntimeCase


class CapRuntimeCase(SquadRuntimeCase):
    def run_until_exit(self, mode):
        with mock.patch.dict(os.environ, {"FAKE_CLAUDE_MODE": mode}):
            d = self.launch()
        self.wait_for(lambda: not squad_runtime.pid_exists(d["pid"]))
        return d

    def row(self, *argv):
        return {r["name"]: r for r in self.pj(*argv)["squads"]}["api"]


# ---------------------------------------------------------------- 1a caps

class StopReasonTest(unittest.TestCase):
    def test_mapping(self):
        f = squad_runtime.stop_reason
        cases = [
            (None, None),
            ({"subtype": "success", "is_error": False,
              "terminal_reason": "completed"}, None),
            ({"subtype": "success", "is_error": False}, None),
            ({"subtype": "error_max_turns", "is_error": True,
              "terminal_reason": "max_turns"}, "max_turns"),
            ({"subtype": "error_max_turns"}, "max_turns"),
            ({"subtype": "success", "terminal_reason": "max_turns"},
             "max_turns"),
            ({"subtype": "error_max_budget_usd", "is_error": True,
              "terminal_reason": "budget_exhausted"}, "budget"),
            ({"subtype": "error_max_budget_usd"}, "budget"),
            ({"subtype": "error_during_execution", "is_error": True,
              "terminal_reason": "aborted_tools"}, "interrupted"),
            ({"subtype": "error_during_execution",
              "terminal_reason": "aborted_streaming"}, "interrupted"),
            ({"subtype": "error_during_execution", "is_error": True,
              "terminal_reason": "turn_setup_failed"}, "error"),
            ({"subtype": "error_max_structured_output_retries"}, "error"),
            ({"subtype": "success", "is_error": True}, "error"),
        ]
        for summary, want in cases:
            self.assertEqual(f(summary), want, summary)
        self.assertEqual(set(squad_runtime.STOP_TEXT),
                         set(squad_runtime.STOP_REASONS))


class CapTest(CapRuntimeCase):
    def test_turn_cap_in_ps_and_resume_reason(self):
        self.run_until_exit("max_turns")
        self.pm("task", "add", "t1", "T1", "--squad", "api")
        ps = self.row("squad", "ps")
        self.assertEqual((ps["status"], ps["stop_reason"]),
                         ("stopped", "max_turns"))
        self.assertEqual(ps["last"]["subtype"], "error_max_turns")
        self.assertTrue(ps["needs_resume"])
        self.assertTrue(ps["resume_reason"].startswith(
            "stopped at the turn cap"), ps["resume_reason"])
        self.assertIn("--max-turns", ps["resume_reason"])
        self.assertTrue(ps["resume_reason"].endswith("; 1 ready: t1"))
        text = self.pm("squad", "ps")
        self.assertIn("last result: error_max_turns, 3 turns", text)
        self.assertIn("last segment: stopped at the turn cap", text)
        self.assertIn("resume: pm squad resume api (stopped at the turn cap",
                      text)
        # pm status --squads says the same.
        st = self.row("status", "--squads")
        self.assertEqual(
            {k: st[k] for k in ("needs_resume", "resume_reason",
                                "resume_cmd", "stop_reason")},
            {k: ps[k] for k in ("needs_resume", "resume_reason",
                                "resume_cmd", "stop_reason")})
        self.assertIn("resume: pm squad resume api (stopped at the turn cap",
                      self.pm("status", "--squads"))

    def test_budget_cap(self):
        self.run_until_exit("budget")
        self.pm("task", "add", "t1", "T1", "--squad", "api")
        ps = self.row("squad", "ps")
        self.assertEqual(ps["stop_reason"], "budget")
        self.assertTrue(ps["resume_reason"].startswith(
            "stopped at the budget cap"))
        self.assertIn("--budget", ps["resume_reason"])
        self.assertIn("last segment: stopped at the budget cap",
                      self.pm("squad", "ps"))
        self.assertEqual(self.row("status", "--squads")["resume_reason"],
                         ps["resume_reason"])

    def test_cap_without_work_needs_no_resume(self):
        self.run_until_exit("max_turns")
        ps = self.row("squad", "ps")
        self.assertEqual(ps["stop_reason"], "max_turns")
        self.assertFalse(ps["needs_resume"])
        self.assertIsNone(ps["resume_reason"])

    def test_normal_exit_has_no_stop_reason(self):
        self.run_until_exit("exit")
        self.pm("task", "add", "t1", "T1", "--squad", "api")
        ps = self.row("squad", "ps")
        self.assertIsNone(ps["stop_reason"])
        self.assertEqual(ps["resume_reason"], "1 ready: t1")
        self.assertNotIn("last segment:", self.pm("squad", "ps"))

    def test_resume_after_cap_clears_it(self):
        self.run_until_exit("max_turns")
        self.pm("task", "add", "t1", "T1", "--squad", "api")
        self.assertEqual(self.row("squad", "ps")["stop_reason"], "max_turns")
        with mock.patch.dict(os.environ, {"FAKE_CLAUDE_MODE": "exit"}):
            d = self.pj("squad", "resume", "api", "--max-turns", "800")
        self.pids.append(d["pid"])
        self.wait_for(lambda: not squad_runtime.pid_exists(d["pid"]))
        self.assertEqual(self.opt(self.records()[-1]["argv"], "--max-turns"),
                         "800")
        ps = self.row("squad", "ps")
        self.assertIsNone(ps["stop_reason"])
        self.assertEqual(ps["resume_reason"], "1 ready: t1")

    def test_interrupted_is_reported_but_not_in_resume_reason(self):
        d = self.launch()
        self.wait_log(d["log"], '"tool_use"')
        self.pj("squad", "stop", "api")
        self.pm("task", "add", "t1", "T1", "--squad", "api")
        ps = self.row("squad", "ps")
        self.assertEqual(ps["stop_reason"], "interrupted")
        self.assertIn("last segment: interrupted", self.pm("squad", "ps"))
        self.assertEqual(ps["resume_reason"], "1 ready: t1")


# ---------------------------------------------------------------- 2 events

class ExitEventTotalsTest(CapRuntimeCase):
    TOTALS = ("turns", "denials", "cost_usd", "segments", "stop_reason")

    def test_squad_exit_has_session_totals(self):
        self.run_until_exit("max_turns")
        ps = self.row("squad", "ps")
        ev = self.events("squad_exit")
        self.assertEqual(len(ev), 1)
        data = ev[0]["data"]
        for k in ("squad", "session", "pid", "result"):
            self.assertIn(k, data)
        self.assertEqual(data["result"]["subtype"], "error_max_turns")
        self.assertEqual({k: data[k] for k in self.TOTALS},
                         {k: ps[k] for k in self.TOTALS})
        self.assertEqual((data["turns"], data["denials"], data["cost_usd"],
                          data["segments"], data["stop_reason"]),
                         (3, 1, 0.0123, 1, "max_turns"))

    def test_squad_stop_has_session_totals(self):
        d = self.launch()
        self.wait_log(d["log"], '"tool_use"')
        self.pj("squad", "stop", "api")
        data = self.events("squad_stop")[0]["data"]
        self.assertEqual(data["result"]["subtype"], "error_during_execution")
        self.assertEqual((data["turns"], data["denials"], data["cost_usd"],
                          data["segments"], data["stop_reason"]),
                         (3, 1, 0.0123, 1, "interrupted"))

    def test_totals_sum_over_resumes(self):
        self.run_until_exit("exit")
        self.pj("squad", "ps")                       # squad_exit #1
        with mock.patch.dict(os.environ, {"FAKE_CLAUDE_MODE": "exit"}):
            d = self.pj("squad", "resume", "api")
        self.pids.append(d["pid"])
        self.wait_for(lambda: not squad_runtime.pid_exists(d["pid"]))
        self.pj("squad", "ps")                       # squad_exit #2
        ev = self.events("squad_exit")
        self.assertEqual(len(ev), 2)
        latest = max(ev, key=lambda e: e["id"])["data"]
        self.assertEqual((latest["turns"], latest["segments"],
                          latest["denials"]), (6, 2, 2))

    def test_stop_not_running_without_log(self):
        out = self.pj("squad", "stop", "api")
        self.assertFalse(out["was_running"])
        data = self.events("squad_stop")[0]["data"]
        self.assertEqual((data["turns"], data["segments"], data["cost_usd"],
                          data["result"], data["stop_reason"]),
                         (0, 0, None, None, None))


# ---------------------------------------------------------------- 3 cache

class LivenessCacheTest(SquadRuntimeCase):
    def setUp(self):
        super().setUp()
        squads.clear_liveness_cache()
        self.addCleanup(squads.clear_liveness_cache)
        self.now = [1000.0]
        clock = mock.patch.object(squads, "clock", lambda: self.now[0])
        clock.start()
        self.addCleanup(clock.stop)
        self.calls = []

        def fake_alive(pid, exit_file=None):
            self.calls.append(pid)
            return True
        p = mock.patch.object(squad_runtime, "lead_check", fake_alive)
        p.start()
        self.addCleanup(p.stop)
        self.pm("squad", "update", "api", "--status", "running",
                "--lead-pid", "4242", "--lead-session", "s1")

    def board(self):
        from pmtool import db
        conn = db.connect()
        try:
            return {r["name"]: r for r in squads.board_rows(conn, "demo")}
        finally:
            conn.close()

    def test_hit_within_ttl_miss_after(self):
        self.assertTrue(self.board()["api"]["alive"])
        self.assertEqual(self.calls, [4242])
        self.now[0] += squads.LIVENESS_TTL - 0.1
        self.board()
        self.board()
        self.assertEqual(self.calls, [4242])           # cached
        self.now[0] += 0.2                              # past the TTL
        self.board()
        self.assertEqual(self.calls, [4242, 4242])
        self.board()
        self.assertEqual(len(self.calls), 2)

    def test_cached_answer_is_reused_even_if_it_changed(self):
        self.board()
        p = mock.patch.object(squad_runtime, "lead_check",
                              lambda pid, exit_file=None:
                              self.calls.append(pid) or False)
        p.start()
        self.addCleanup(p.stop)
        self.assertTrue(self.board()["api"]["alive"])   # still cached
        self.now[0] += squads.LIVENESS_TTL
        self.assertFalse(self.board()["api"]["alive"])  # expired

    def test_cli_bypasses_cache(self):
        self.board()
        self.assertEqual(len(self.calls), 1)
        self.pj("status", "--squads")
        self.pj("squad", "show", "api")
        self.pj("squad", "ps")
        self.assertEqual(len(self.calls), 4)            # each one checked
        self.pj("status", "--squads")
        self.assertEqual(len(self.calls), 5)

    def test_cli_check_refreshes_the_board(self):
        self.board()
        p = mock.patch.object(squad_runtime, "lead_check",
                              lambda pid, exit_file=None:
                              self.calls.append(pid) or False)
        p.start()
        self.addCleanup(p.stop)
        self.assertFalse(squads.lead_running({"lead_pid": 4242}))  # ttl 0
        self.assertFalse(self.board()["api"]["alive"])

    def test_no_pid_no_check(self):
        self.assertFalse(squads.lead_running({"lead_pid": None}, ttl=60))
        self.assertEqual(self.calls, [])


# ---------------------------------------------------------------- 4 wording

class DeadLeadWordingTest(CapRuntimeCase):
    KEYS = ("needs_resume", "resume_reason", "resume_cmd")

    def test_status_squads_read_only_but_truthful(self):
        self.pm("task", "add", "t1", "T1", "--squad", "api")
        d = self.launch()
        self.wait_log(d["log"], '"tool_use"')
        st = self.row("status", "--squads")
        self.assertEqual((st["status"], st["alive"]), ("running", True))
        self.assertFalse(st["needs_resume"])
        self.assertIn("api [running]", self.pm("status", "--squads"))

        os.killpg(d["pid"], signal.SIGKILL)             # behind pm's back
        self.wait_for(lambda: not squad_runtime.pid_exists(d["pid"]))
        st = self.row("status", "--squads")
        self.assertEqual((st["status"], st["alive"]), ("running", False))
        self.assertTrue(st["needs_resume"])
        text = self.pm("status", "--squads")
        self.assertIn("api [%s]" % STALE_RUNNING, text)
        self.assertNotIn("api [running]", text)
        self.assertIn("pm squad ps to update", text)
        # Read-only: nothing was written.
        self.assertEqual(self.pj("squad", "show", "api")["status"], "running")
        self.assertEqual(self.events("squad_exit"), [])
        self.assertIn(STALE_RUNNING, self.pm("squad", "show", "api"))

        # pm squad ps agrees on needs_resume, then marks it stopped.
        ps = self.row("squad", "ps")
        self.assertEqual({k: ps[k] for k in self.KEYS},
                         {k: st[k] for k in self.KEYS})
        self.assertEqual(ps["status"], "stopped")
        self.assertEqual(len(self.events("squad_exit")), 1)
        st2 = self.row("status", "--squads")
        self.assertEqual((st2["status"], st2["alive"]), ("stopped", False))
        self.assertEqual({k: st2[k] for k in self.KEYS},
                         {k: st[k] for k in self.KEYS})
        self.assertIn("api [stopped]", self.pm("status", "--squads"))

    def test_consistent_across_states(self):
        # Never launched, in progress without a lead, ready + capped.
        self.pm("task", "add", "t1", "T1", "--squad", "api")
        self.pm("task", "add", "t2", "T2", "--squad", "api")
        self.pm("task", "move", "t2", "in_progress")
        for step in ("never", "capped"):
            if step == "capped":
                self.run_until_exit("max_turns")
            st = self.row("status", "--squads")
            ps = self.row("squad", "ps")
            self.assertEqual({k: st[k] for k in self.KEYS},
                             {k: ps[k] for k in self.KEYS}, step)
            self.assertTrue(st["needs_resume"], step)
        self.assertTrue(st["resume_reason"].startswith(
            "stopped at the turn cap"))
        self.assertIn("in progress with no live lead: t2",
                      st["resume_reason"])


# ---------------------------------------------------------------- 1b-1d git

class IntegrateRefusalTest(SquadMergeTestCase):
    def snapshot(self):
        """Everything integrate must leave alone on a refusal."""
        return {
            "main": git(self.repo, "rev-parse", "main"),
            "squad": git(self.repo, "rev-parse", "squad/api"),
            "head": git(self.repo, "rev-parse", "--abbrev-ref", "HEAD"),
            "status": git(self.repo, "status", "--porcelain"),
            "events": [e["id"] for e in
                       self.j(*self.G, "log", "--limit", "500")["events"]],
            "tasks": self.j(*self.G, "task", "list"),
            "squads": self.j(*self.G, "squad", "list"),
        }

    def squad_with(self, slug, files):
        self.task(slug, files)
        self.ok(*self.G, "merge", slug, "--into", "squad/api")

    def test_conflict_changes_nothing_and_says_how(self):
        self.squad_with("a", ["README"])
        commit(self.repo, "README", "base change\n")
        before = self.snapshot()
        out, err = self.pm_fail(*self.G, "squad", "integrate", "api")
        self.assertEqual(self.snapshot(), before)
        iwt = os.path.realpath(self.integration_wt())
        self.assertIn("would conflict in: README", err)
        self.assertIn("git merge main", err)
        self.assertIn(iwt, err)
        self.assertIn("pm squad integrate api", err)
        self.assertNotIn("created integration worktree", err)
        # --json: same message as {"error": ...}, exit 2.
        out, _ = self.pm_fail(*self.G, "--json", "squad", "integrate", "api")
        self.assertIn("git merge main", out)
        self.assertEqual(self.snapshot(), before)

    def test_conflict_recreates_retired_worktree_then_resolves(self):
        self.squad_with("a", ["README"])
        iwt = self.integration_wt()
        # As `pm gc --apply --squads` does once it is merged: worktree gone.
        git(self.repo, "worktree", "remove", iwt)
        self.assertFalse(os.path.exists(iwt))
        commit(self.repo, "README", "base change\n")
        before = self.snapshot()
        _, err = self.pm_fail(*self.G, "squad", "integrate", "api")
        self.assertEqual(self.snapshot(), before)
        self.assertIn("created integration worktree", err)
        self.assertTrue(os.path.isdir(iwt))
        self.assertEqual(git(iwt, "rev-parse", "--abbrev-ref", "HEAD"),
                         "squad/api")
        # Following the message resolves it.
        r = subprocess.run(["git", "merge", "main"], cwd=iwt,
                           capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        with open(os.path.join(iwt, "README"), "w") as f:
            f.write("both\n")
        git(iwt, "add", "README")
        git(iwt, "commit", "-q", "--no-edit")
        d = self.j(*self.G, "squad", "integrate", "api")
        self.assertEqual(git(self.repo, "rev-parse", "main"), d["merge_sha"])
        with open(os.path.join(self.repo, "README")) as f:
            self.assertEqual(f.read(), "both\n")

    def test_dirty_main_checkout_refused(self):
        self.squad_with("a", ["src/api/a.py"])
        with open(os.path.join(self.repo, "README"), "w") as f:
            f.write("local edit\n")
        before = self.snapshot()
        _, err = self.pm_fail(*self.G, "squad", "integrate", "api")
        self.assertEqual(self.snapshot(), before)
        self.assertIn("main checkout", err)
        self.assertIn("uncommitted changes (README)", err)
        self.assertIn("commit or stash", err)
        with open(os.path.join(self.repo, "README")) as f:
            self.assertEqual(f.read(), "local edit\n")
        self.assertNotIn("squad_integrate", self.kinds())

    def test_main_checkout_on_other_branch_refused(self):
        self.squad_with("a", ["src/api/a.py"])
        git(self.repo, "checkout", "-q", "-b", "elsewhere")
        before = self.snapshot()
        _, err = self.pm_fail(*self.G, "squad", "integrate", "api")
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(before["head"], "elsewhere")
        self.assertIn("is on elsewhere, not main", err)
        self.assertIn("check out main", err)
        self.assertNotIn("squad_integrate", self.kinds())


class MergeIntoDirtyWorktreeTest(SquadMergeTestCase):
    def test_dirty_integration_worktree_changes_nothing(self):
        self.task("a", ["src/api/a.py"])
        self.ok(*self.G, "merge", "a", "--into", "squad/api")
        iwt = self.integration_wt()
        with open(os.path.join(iwt, "README"), "w") as f:
            f.write("dirty\n")
        wt_b = self.task("b", ["src/api/b.py"])
        before = {
            "squad": git(self.repo, "rev-parse", "squad/api"),
            "main": git(self.repo, "rev-parse", "main"),
            "b": git(self.repo, "rev-parse", "pm/b"),
            "events": len(self.j(*self.G, "log", "--limit", "500")["events"]),
            "task": self.j(*self.G, "task", "show", "b"),
        }
        _, err = self.pm_fail(*self.G, "merge", "b", "--into", "squad/api")
        self.assertIn("squad/api worktree", err)
        self.assertIn("uncommitted changes (README)", err)
        after = {
            "squad": git(self.repo, "rev-parse", "squad/api"),
            "main": git(self.repo, "rev-parse", "main"),
            "b": git(self.repo, "rev-parse", "pm/b"),
            "events": len(self.j(*self.G, "log", "--limit", "500")["events"]),
            "task": self.j(*self.G, "task", "show", "b"),
        }
        self.assertEqual(after, before)
        self.assertTrue(os.path.isdir(wt_b))
        with open(os.path.join(iwt, "README")) as f:
            self.assertEqual(f.read(), "dirty\n")


if __name__ == "__main__":
    unittest.main()
