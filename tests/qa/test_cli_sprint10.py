"""QA of Sprint 10's CLI and backend tasks (qa-s10-cli), plus re-tests of
the Sprint 9 CLI/server bugs fixed in qa-fixes-s9-b.

Every test runs the worktree's ``bin/pm`` in a subprocess against a
throwaway ``PM_DB``/``PM_HOME``/``HOME`` and throwaway git repos (the
``S9Case`` fixture of test_cli_sprint9.py); nothing touches the real
database (~/.servicepm/pm.db; the old ~/.claude/pm/pm.db is frozen, and
the guards refuse both) or the live board on port 8765 (merges pass
``--no-serve --no-push``; servers are started with ``--port 0``). Squad
leads, workers and the request assistant are fakes (``PM_CLAUDE_BIN`` / a
``command`` model) written into the test's temp dir.

Run from the repo root:
    python3 -m unittest discover -s tests/qa -t . -p 'test_cli*.py'

Report: docs/qa/sprint-10/cli.md (one row per task and re-tested bug; each
class below names the slug it verifies).
"""

import json
import os
import re
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.parse

from tests.qa.test_cli_sprint9 import (PM, ROOT, S9Case, ServerMixin,
                                       proc_guard, read)

NODE = shutil.which("node")
PY = sys.executable


def alive(pid):
    """Whether ``pid`` runs (a zombie counts as gone)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    out = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)],
                         capture_output=True, text=True).stdout.strip()
    return bool(out) and not out.startswith("Z")


def write_exe(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(path, 0o755)
    return path


class S10Case(S9Case):
    """S9Case plus a ``bin`` dir in the temp dir, waits and event reads."""

    def setUp(self):
        super().setUp()
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)
        self.kill = []
        self.addCleanup(self._kill_all)

    def _kill_all(self):
        for pid in self.kill:
            for fn in (os.killpg, os.kill):
                try:
                    fn(pid, signal.SIGKILL)
                except OSError:
                    pass

    def wait_for(self, fn, timeout=60, what="condition"):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            v = fn()
            if v:
                return v
            time.sleep(0.1)
        self.fail("timed out waiting for " + what)

    def events(self, kind=None, project=None):
        rows = self.sql("SELECT id, ts, project, kind, task_id, data FROM "
                        "events ORDER BY id")
        out = []
        for r in rows:
            e = {"id": r[0], "ts": r[1], "project": r[2], "kind": r[3],
                 "task_id": r[4], "data": json.loads(r[5]) if r[5] else {}}
            if (kind is None or e["kind"] == kind) and (
                    project is None or e["project"] == project):
                out.append(e)
        return out

    def popen(self, *argv, env=None):
        e = dict(self.env)
        e.update(env or {})
        p = subprocess.Popen([PY, PM] + [str(a) for a in argv],
                             cwd=self.repo, env=e, text=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE)
        self.addCleanup(self._reap, p)
        return p

    def _reap(self, p):
        if p.poll() is None:
            p.kill()
        p.communicate()


# ================================================= lead-foreground-workers

FAKE_LEAD = r'''#!%s
"""Fake claude for a squad lead: prints stream-json and exits (or sleeps)."""
import json, os, sys, time
rec = os.environ.get("QA_LEAD_RECORD")
if rec:
    with open(rec, "a") as f:
        f.write(json.dumps(sys.argv) + "\n")
sid = None
for flag in ("--session-id", "--resume"):
    if flag in sys.argv:
        sid = sys.argv[sys.argv.index(flag) + 1]
def out(ev):
    sys.stdout.write(json.dumps(ev) + "\n")
    sys.stdout.flush()
out({"type": "system", "subtype": "init", "session_id": sid,
     "model": "fake", "permissionMode": "dontAsk"})
if os.environ.get("QA_LEAD_MODE") == "sleep":
    time.sleep(120)
out({"type": "result", "subtype": "success", "is_error": False,
     "num_turns": 2, "total_cost_usd": 0.01, "session_id": sid,
     "terminal_reason": "completed", "result": "done",
     "permission_denials": []})
sys.exit(int(os.environ.get("QA_LEAD_EXIT", "0")))
''' % PY

FOREGROUND = ("Start your workers with the Agent tool in the foreground")


class LeadCase(S10Case):
    def setUp(self):
        super().setUp()
        self.init_project()
        self.fake = write_exe(os.path.join(self.bin, "claude"), FAKE_LEAD)
        self.record = os.path.join(self.tmp, "lead-argv.jsonl")
        self.env.update({"PM_CLAUDE_BIN": self.fake,
                         "QA_LEAD_RECORD": self.record})
        self.pm("squad", "add", "api", "--goal", "build the api", "--scope",
                "api/**")

    def row(self, name="api", cmd=("squad", "ps")):
        return {r["name"]: r for r in self.j(*cmd)["squads"]}[name]

    def launch_and_exit(self, *extra, name="api", env=None, cmd="launch"):
        d = self.j("squad", cmd, name, *extra, env=env)
        if d.get("pid"):
            self.kill.append(d["pid"])
        self.wait_for(lambda: self.row(name)["alive"] is False
                      and self.row(name)["exit_code"] is not None,
                      what="the fake lead to exit")
        return d

    @staticmethod
    def rules(argv):
        return argv[argv.index("--append-system-prompt") + 1]


class LeadForegroundWorkers(LeadCase):
    def test_prompt_and_both_resume_messages_say_foreground(self):
        argv = self.j("squad", "launch", "api", "--dry-run")["argv"]
        rules = self.rules(argv)
        for needle in (FOREGROUND, "never with run_in_background",
                       "ONE message", "nothing re-invokes you when a "
                       "background agent finishes"):
            self.assertIn(needle, rules)
        # The real launch passes the same rules to claude.
        self.launch_and_exit()
        with open(self.record) as f:
            real = json.loads(f.readline())
        self.assertIn(FOREGROUND, self.rules(real))
        # Default resume message, and a resume with its own --message.
        argv = self.j("squad", "resume", "api", "--dry-run")["argv"]
        self.assertIn(FOREGROUND, argv[argv.index("-p") + 1])
        self.assertIn(FOREGROUND, self.rules(argv))
        argv = self.j("squad", "resume", "api", "--dry-run", "--message",
                      "Fix the tests")["argv"]
        self.assertEqual(argv[argv.index("-p") + 1], "Fix the tests")
        self.assertIn(FOREGROUND, self.rules(argv))
        # The cut-off resume message (in ps's resume_cmd) says it too.
        self.pm("task", "add", "t1", "T1", "--squad", "api")
        self.pm("task", "move", "t1", "in_progress", "--owner", "worker",
                "--branch", "pm/t1")
        cmd = self.row()["resume_cmd"]
        self.assertIn("--message", cmd)
        self.assertIn("worker was probably cut off", cmd)
        self.assertIn(FOREGROUND, cmd)
        self.assertIn("never with run_in_background", cmd)

    def test_skill_states_the_rule_with_the_reason(self):
        text = read("skills", "pm", "SKILL.md")
        lead = text[text.index("### Squad-lead mode"):]
        lead = lead[:lead.index("\n## ")]
        self.assertRegex(lead, r"(?i)foreground")
        self.assertIn("run_in_background", lead)
        self.assertIn("nothing re-invokes it when a background agent "
                      "finishes", lead)
        # The interactive (single-PM) flow keeps background workers.
        self.assertRegex(text, r"interactive PM, only: a headless squad "
                               r"lead starts its workers in the foreground")

    def test_exit_0_with_task_in_progress_is_ended_early(self):
        self.pm("task", "add", "t1", "T1", "--squad", "api")
        self.pm("task", "move", "t1", "in_progress", "--owner", "worker",
                "--branch", "pm/t1")
        self.launch_and_exit()
        r = self.row()
        self.assertEqual((r["exit_code"], r["stop_reason"]),
                         (0, "ended_early"))
        self.assertTrue(r["needs_resume"])
        self.assertTrue(r["resume_reason"].startswith("ended early"),
                        r["resume_reason"])
        self.assertIn("lead: ended early: exited normally while tasks were "
                      "still in progress", self.pm("squad", "ps"))
        self.assertEqual(self.row(cmd=("status", "--squads"))["stop_reason"],
                         "ended_early")
        self.assertIn("ended early", self.pm("status", "--squads"))
        [ev] = self.events("squad_exit")
        self.assertEqual(ev["data"]["stop_reason"], "ended_early")
        # Once nothing is in progress it is a normal exit again.
        self.pm("task", "move", "t1", "done")
        self.assertIsNone(self.row()["stop_reason"])

    def test_not_ended_early_when_nothing_in_progress_or_exit_not_0(self):
        self.pm("task", "add", "t1", "T1", "--squad", "api")
        self.launch_and_exit()
        self.assertIsNone(self.row()["stop_reason"])
        self.assertNotIn("ended early", self.pm("squad", "ps"))
        self.pm("squad", "add", "web", "--goal", "web", "--scope", "web/**")
        self.pm("task", "add", "w1", "W1", "--squad", "web")
        self.pm("task", "move", "w1", "in_progress", "--owner", "worker",
                "--branch", "pm/w1")
        self.launch_and_exit(name="web", env={"QA_LEAD_EXIT": "1"})
        r = self.row("web")
        self.assertEqual(r["exit_code"], 1)
        self.assertNotEqual(r["stop_reason"], "ended_early")
        self.assertTrue(r["needs_resume"])  # still flagged, other reason


# ========================================================= squad-no-budget
# (folded into liveness-ps-failure; re-checked here end to end)

class SquadNoBudget(LeadCase):
    def budget_flag(self, argv):
        if "--max-budget-usd" not in argv:
            return None
        return float(argv[argv.index("--max-budget-usd") + 1])

    def test_inherit_override_clear(self):
        self.launch_and_exit("--budget", "2.5")
        r = self.row()
        self.assertEqual(r["budget"], 2.5)
        self.assertIn("budget: $2.5", self.pm("squad", "ps"))
        # Inherit.
        d = self.j("squad", "resume", "api", "--dry-run")
        self.assertEqual((d["budget"], self.budget_flag(d["argv"])),
                         (2.5, 2.5))
        # Override.
        d = self.j("squad", "resume", "api", "--dry-run", "--budget", "4")
        self.assertEqual((d["budget"], self.budget_flag(d["argv"])), (4, 4))
        self.assertIn("budget: $4", self.pm("squad", "resume", "api",
                                             "--dry-run", "--budget", "4"))
        # --budget 0 is --no-budget, and says so.
        d = self.j("squad", "resume", "api", "--dry-run", "--budget", "0")
        self.assertIsNone(d["budget"])
        self.assertIsNone(self.budget_flag(d["argv"]))
        self.assertIn("same as --no-budget", d["budget_note"])
        # Clear for real: stored, so later resumes stay uncapped.
        self.launch_and_exit("--no-budget", cmd="resume")
        self.assertIsNone(self.row()["budget"])
        self.assertIn("budget: none", self.pm("squad", "ps"))
        d = self.j("squad", "resume", "api", "--dry-run")
        self.assertIsNone(d["budget"])
        self.assertIsNone(self.budget_flag(d["argv"]))
        self.assertIn("budget: none", self.pm("squad", "resume", "api",
                                               "--dry-run"))

    def test_errors(self):
        self.fails("squad", "resume", "api", "--no-budget")  # never launched
        self.fails("squad", "launch", "api", "--dry-run", "--budget", "-2")
        self.fails("squad", "launch", "api", "--dry-run", "--budget", "1",
                   "--no-budget")
        self.launch_and_exit()
        self.fails("squad", "resume", "api", "--dry-run", "--budget", "-1")
        self.fails("squad", "resume", "api", "--dry-run", "--budget", "x")
        self.fails("squad", "resume", "nope", "--no-budget")


# =================================================== merge-lock-per-target

# The project's test command blocks every merge's test run until the file
# $QA_GATE/go exists (60 s at most), and leaves a started.* file per run.
GATE_CMD = ('mktemp "$QA_GATE/started.XXXXXX" >/dev/null; i=0; '
            'while [ ! -e "$QA_GATE/go" ] && [ $i -lt 1200 ]; do sleep 0.05; '
            'i=$((i+1)); done; true')


class MergeLockPerTarget(S10Case):
    def setUp(self):
        super().setUp()
        self.gate = os.path.join(self.tmp, "gate")
        os.makedirs(self.gate)
        self.env["QA_GATE"] = self.gate
        self.init_project(GATE_CMD)
        self.pm("squad", "add", "web", "--goal", "web", "--scope", "web/**")

    def started(self):
        return len([n for n in os.listdir(self.gate)
                    if n.startswith("started.")])

    def go(self):
        open(os.path.join(self.gate, "go"), "w").close()

    def merge(self, slug, *extra):
        return self.popen("--json", "merge", slug, "--no-push", "--no-serve",
                          *extra)

    def done(self, p, rc=0):
        out, err = p.communicate(timeout=120)
        self.assertEqual(p.returncode, rc, out + err)
        return json.loads(out) if out.strip() else None, err

    def first_err_line(self, p, timeout=60):
        """``p``'s first stderr line, waiting up to ``timeout`` s for it.

        The --wait tests used to sleep 1.5 s and then let the first merge
        finish; on a loaded machine the waiting process reached the lock
        only after it was free, so it never said it waited (qa-s14-report:
        stderr ''). Reading this line first proves it is blocked."""
        import threading
        box = []
        t = threading.Thread(target=lambda: box.append(p.stderr.readline()),
                             daemon=True)
        t.start()
        t.join(timeout)
        if not box:
            self.fail("no stderr line from the waiting process in %ds"
                      % timeout)
        return box[0]

    def status(self, slug):
        return self.j("task", "show", slug)["status"]

    def test_two_targets_merge_at_the_same_time(self):
        self.task_branch("a")
        self.task_branch("b")
        pa = self.merge("a")
        pb = self.merge("b", "--into", "squad/web")
        # Both test runs are in progress at once: neither waits on a
        # per-project lock.
        self.wait_for(lambda: self.started() >= 2, 60,
                      "both merges to reach their tests")
        locks = sorted(n for n in os.listdir(self.home)
                       if n.startswith("merge-") and n.endswith(".lock"))
        self.assertIn("merge-demo-main.lock", locks)
        self.assertIn("merge-demo-squad%2Fweb.lock", locks)
        self.go()
        self.done(pa)
        d, _ = self.done(pb)
        self.assertEqual(d["into"], "squad/web")
        self.assertEqual((self.status("a"), self.status("b")),
                         ("done", "done"))

    def test_same_target_excludes(self):
        self.task_branch("a")
        self.task_branch("b")
        # Finishing the worker run hands the task back in Review.
        self.assertEqual(self.status("b"), "review")
        base = self.git(self.repo, "rev-parse", "main")
        pa = self.merge("a")
        self.wait_for(lambda: self.started() == 1, 60, "merge a's tests")
        with open(os.path.join(self.home, "merge-demo-main.lock")) as f:
            self.assertRegex(f.read(), r"pid \d+ since .*: pm .*merge a")
        err = self.fails("merge", "b", "--no-push", "--no-serve")
        self.assertIn("another `pm merge` into main is running", err)
        self.assertIn("pass --wait", err)
        self.assertRegex(err, r"pid \d+ since")
        self.assertEqual(self.started(), 1)
        self.assertEqual(self.git(self.repo, "rev-parse", "main"), base)
        self.assertEqual(self.status("b"), "review")
        self.go()
        self.done(pa)
        self.pm("merge", "b", "--no-push", "--no-serve")
        self.assertEqual(self.status("b"), "done")

    def test_same_squad_target_excludes(self):
        self.task_branch("a")
        self.task_branch("b")
        pa = self.merge("a", "--into", "squad/web")
        self.wait_for(lambda: self.started() == 1, 60, "merge a's tests")
        err = self.fails("merge", "b", "--into", "squad/web", "--no-push",
                         "--no-serve")
        self.assertIn("into squad/web is running", err)
        self.go()
        self.done(pa)

    def test_integrate_and_squad_merge_exclude_each_other(self):
        self.task_branch("c")
        self.pm("merge", "c", "--into", "squad/web", "--no-tests",
                "--no-push", "--no-serve")
        self.task_branch("d")
        pd = self.merge("d", "--into", "squad/web")
        self.wait_for(lambda: self.started() == 1, 60, "merge d's tests")
        err = self.fails("squad", "integrate", "web", "--no-push")
        self.assertIn("squad/web", err)
        self.assertIn("pass --wait", err)
        self.go()
        self.done(pd)
        os.unlink(os.path.join(self.gate, "go"))
        # Now the other way round: an integrate holds squad/web and main.
        pi = self.popen("--json", "squad", "integrate", "web", "--no-push")
        self.wait_for(lambda: self.started() == 2, 60, "integrate's tests")
        self.task_branch("e")
        self.task_branch("f")
        err = self.fails("merge", "e", "--into", "squad/web", "--no-push",
                         "--no-serve")
        self.assertIn("squad/web", err)
        err = self.fails("merge", "f", "--no-push", "--no-serve")
        self.assertIn("into main is running", err)
        self.go()
        d, _ = self.done(pi)
        self.assertEqual(d["squad"], "web")
        self.assertIn("d.txt", self.git(self.repo, "ls-tree", "--name-only",
                                        "main"))

    def test_wait_blocks_then_merges(self):
        self.task_branch("a")
        self.task_branch("b")
        pa = self.merge("a")
        self.wait_for(lambda: self.started() == 1, 60, "merge a's tests")
        pb = self.merge("b", "--wait", "90")
        first = self.first_err_line(pb)
        self.assertIn("waiting for the merge into main to finish", first)
        self.assertIsNone(pb.poll(), "merge --wait did not wait")
        self.assertEqual(self.started(), 1)  # b hasn't reached its tests
        self.go()
        self.done(pa)
        d, err = self.done(pb)
        err = first + err
        self.assertEqual(self.status("b"), "done")
        self.assertEqual(d["slug"], "b")

    def test_wait_gives_up_and_bad_values(self):
        self.task_branch("a")
        self.task_branch("b")
        pa = self.merge("a")
        self.wait_for(lambda: self.started() == 1, 60, "merge a's tests")
        t0 = time.monotonic()
        err = self.fails("merge", "b", "--no-push", "--no-serve", "--wait",
                         "1")
        self.assertIn("gave up after 1s", err)
        self.assertLess(time.monotonic() - t0, 30)
        self.fails("merge", "b", "--no-push", "--no-serve", "--wait", "-1")
        self.fails("squad", "integrate", "web", "--wait", "-3")
        self.go()
        self.done(pa)
        # A bare --wait before the slug: the slug is not eaten as seconds.
        self.pm("merge", "--wait", "b", "--no-push", "--no-serve")
        self.assertEqual(self.status("b"), "done")

    def test_integrate_wait(self):
        self.task_branch("c")
        self.pm("merge", "c", "--into", "squad/web", "--no-tests",
                "--no-push", "--no-serve")
        self.task_branch("a")
        pa = self.merge("a")
        self.wait_for(lambda: self.started() == 1, 60, "merge a's tests")
        pi = self.popen("--json", "squad", "integrate", "web", "--no-push",
                        "--wait", "90")
        first = self.first_err_line(pi)
        self.assertIsNone(pi.poll(), "integrate --wait did not wait")
        self.go()
        self.done(pa)
        d, err = self.done(pi)
        err = first + err
        self.assertIn("waiting for the merge into main", err)
        self.assertEqual(d["base"], "main")


# ========================================================== cli-leftovers-3

RUNNER = r'''
import os, subprocess, sys, time
kid = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(90)"])
path = os.environ["QA_PIDS"]
with open(path + ".tmp", "w") as f:
    f.write("%d %d" % (os.getpid(), kid.pid))
os.replace(path + ".tmp", path)
time.sleep(90)
'''


class CliLeftovers3(S10Case, ServerMixin):
    def seed_parent(self):
        self.pm("task", "add", "feat", "Feature")
        self.pm("task", "add", "a", "Part A", "--parent", "feat")
        self.pm("task", "add", "other", "Other")
        self.pm("task", "move", "a", "done")

    def test_next_does_not_offer_a_finished_parent(self):
        self.seed_parent()
        d = self.j("next")
        self.assertEqual([t["slug"] for t in d["tasks"]], ["other"])
        self.assertEqual(d["ready_to_close"], ["feat"])
        self.assertIn("ready to close (all sub-tasks done): feat",
                      self.pm("next"))
        self.pm("task", "move", "feat", "done")
        self.assertEqual(self.j("next")["ready_to_close"], [])

    def test_status_all_and_squads_list_ready_to_close(self):
        self.seed_parent()
        self.pm("task", "add", "x", "X", "-p", "elsewhere")
        d = self.j("status", "--all")
        rows = {p["name"]: p for p in d["projects"]}
        self.assertEqual(rows["demo"]["ready_to_close"], ["feat"])
        self.assertEqual(rows["elsewhere"]["ready_to_close"], [])
        self.assertIn("ready to close: feat", self.pm("status", "--all"))
        self.pm("squad", "add", "api")
        self.pm("squad", "assign", "feat", "api")
        rows = {r["name"]: r for r in self.j("status", "--squads")["squads"]}
        self.assertEqual(rows["api"]["ready_to_close"], ["feat"])
        self.assertEqual(rows["(supervisor)"]["ready_to_close"], [])
        line = [l for l in self.pm("status", "--squads").splitlines()
                if l.strip().startswith("api")][0]
        self.assertIn("ready to close: feat", line)

    def test_status_all_leaves_archived_out(self):
        for slug in ("old", "new", "open"):
            self.pm("task", "add", slug, slug.title())
        self.pm("task", "move", "old", "done")
        self.pm("task", "move", "new", "done")
        self.sql("UPDATE events SET ts='2026-01-01T00:00:00Z' WHERE "
                 "task_id='demo--old' AND kind='status'")
        plain = self.j("status")
        d = self.j("status", "--all")
        demo = {p["name"]: p for p in d["projects"]}["demo"]
        self.assertEqual(demo["counts"]["done"], plain["counts"]["done"])
        self.assertEqual((demo["counts"]["done"], demo["archived"]), (1, 1))
        self.assertIn("Archived: 1 done task left out",
                      self.pm("status", "--all"))
        self.assertEqual(self.j("status", "--all", "--archived")["totals"][
            "done"], 2)
        self.assertNotIn("Archived:", self.pm("status", "--all",
                                              "--archived"))

    @unittest.skipUnless(NODE, "node is not installed")
    def test_sprint_strip_leaves_duplicates_out(self):
        self.pm("sprint", "add", "S1")
        self.pm("sprint", "start", "S1")
        for slug in ("a", "b", "c"):
            self.pm("task", "add", slug, slug.upper(), "--sprint", "S1")
        self.pm("task", "move", "a", "done")
        self.pm("task", "relate", "b", "duplicate", "a")
        self.pm("task", "move", "c", "review", "--owner", "you")
        self.serve()
        tasks = self.api("GET", "/api/tasks?project=demo")["tasks"]
        tmp = os.path.join(self.tmp, "node")
        os.makedirs(tmp)
        js = read("pmtool", "static", "sprint.js")
        js = js.replace('"/core.js"', '"./core.js"').replace(
            '"/runs.js"', '"./runs.js"')
        files = {
            "sprint.js": js, "package.json": '{"type": "module"}',
            "core.js": 'export var $ = null, ALL = "*", NO_SPRINT = "none", '
                       'SPRINT_PREFIX = "s:", state = {}, ui = {}, el = null;'
                       '\nexport var LANES = [];\nexport function feature() {}'
                       '\n',
            "runs.js": "export function duration() {}\n"
                       "export function statsPayload() {}\n",
            "run.mjs": 'const { countTasks } = await import("./sprint.js");\n'
                       'const t = JSON.parse(process.argv[2]);\n'
                       'console.log(JSON.stringify(countTasks(t)));\n'}
        for name, text in files.items():
            with open(os.path.join(tmp, name), "w") as f:
                f.write(text)
        p = subprocess.run([NODE, os.path.join(tmp, "run.mjs"),
                            json.dumps(tasks)], capture_output=True,
                           text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        c = json.loads(p.stdout)
        self.assertEqual((c["total"], c["done"]), (2, 1), c)

    def ensure(self, *argv, cwd):
        out = self.pm("--json", *argv, "serve", "--ensure", "--port", "0",
                      cwd=cwd)
        self.addCleanup(self.run_pm, "serve", "--stop", cwd=cwd)
        return json.loads(out)

    def gitlinks(self, url):
        self.base_url = url.rstrip("/")
        return self.api("GET", "/api/x/gitlinks/demo/feat")

    def test_serve_ensure_passes_repo_and_keeps_it_on_restart(self):
        self.pm("task", "add", "feat", "Feature")
        plain = os.path.join(self.tmp, "plain")
        os.makedirs(plain)
        d = self.ensure("--repo", self.repo, cwd=plain)
        self.assertNotIn(":8765", d["url"])
        self.assertIs(self.gitlinks(d["url"])["available"], True)
        # A restart with no repo (as after a merge) keeps the recorded one.
        code = ("import json, os; from pmtool import db, server; "
                "st = server.read_state(); "
                "info = server._info(st['host'], st['port']); "
                "new = server._restart(st, info, os.path.abspath(str("
                "db.db_path())), 'qa'); print(json.dumps(new))")
        p = subprocess.run([PY, "-c", code], cwd=ROOT, env=self.env,
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr)
        new = json.loads(p.stdout)
        self.assertNotEqual(new["pid"], d["pid"])
        self.assertEqual(new["repo"], self.repo)
        self.assertIs(self.gitlinks(new["url"])["available"], True)
        st = self.j("serve", "--status", cwd=plain)
        self.assertEqual((st["running"], st["pid"]), (True, new["pid"]))
        self.assertIn("stopped", self.pm("serve", "--stop", cwd=plain))

    def test_serve_ensure_without_repo_uses_the_cwd(self):
        self.pm("task", "add", "feat", "Feature")
        plain = os.path.join(self.tmp, "plain")
        os.makedirs(plain)
        d = self.ensure("-p", "demo", cwd=plain)
        self.assertIs(self.gitlinks(d["url"])["available"], False)
        self.pm("serve", "--stop", cwd=plain)
        d = self.ensure(cwd=self.repo)
        self.assertIs(self.gitlinks(d["url"])["available"], True)

    def test_serve_ensure_errors(self):
        self.fails("serve", "--ensure", "--port", "70000")
        self.fails("serve", "--ensure", "--port", "0", "--host", "0.0.0.0")
        self.fails("serve", "--ensure", "--stop")

    def test_merge_event_records_the_main_checkout(self):
        self.init_project()
        for slug in ("a", "b", "c"):
            self.task_branch(slug)
        self.pm("merge", "a", "--no-push", "--no-serve")
        self.pm("merge", "b", "c", "--no-push", "--no-serve")
        repos = [e["data"].get("repo") for e in self.events("merge")]
        self.assertEqual(repos, [self.repo] * 3)

    def test_sigkilled_worker_wrapper_stops_the_runner(self):
        self.init_project()
        runner = os.path.join(self.tmp, "runner.py")
        with open(runner, "w") as f:
            f.write(RUNNER)
        pids = os.path.join(self.tmp, "pids")
        self.pm("model", "add", "fake", "--provider", "command",
                "--model-id", "fake-1", "--option", "command=" + json.dumps(
                    [PY, runner, "{worktree}"]))
        brief = os.path.join(self.tmp, "brief.md")
        with open(brief, "w") as f:
            f.write("Do it.\n")
        self.pm("task", "add", "w1", "W1")
        self.pm("worker", "launch", "w1", "--model", "fake", "--brief",
                brief, env={"QA_PIDS": pids})
        self.wait_for(lambda: os.path.exists(pids), 60, "the runner")
        with open(pids) as f:
            run_pid, kid = map(int, f.read().split())
        self.kill += [run_pid, kid]
        row = [w for w in self.j("worker", "ps")["workers"]
               if w["slug"] == "w1"][0]
        wrapper = row["pid"]
        self.assertNotIn(wrapper, (run_pid, kid))
        self.assertTrue(alive(run_pid) and alive(kid))
        os.kill(wrapper, signal.SIGKILL)
        self.wait_for(lambda: not alive(run_pid) and not alive(kid), 20,
                      "the runner and its child to stop after the wrapper "
                      "was SIGKILLed")


# ====================================================== board-prefs-server

class BoardPrefsServer(S10Case, ServerMixin):
    BOARD_KEYS = {  # every pref key a board module saves, as it saves it
        "board.show-closed": True, "board.activity-rail": False,
        "board.burnup-open": False, "board.last-project": "demo",
        "board.cmdk-recent": ["go-inbox", "new-task"],
        "board.hint.manual-order": True, "board.theme": "dark",
        "board.display": {"density": "compact"}}

    @staticmethod
    def code_only(js):
        js = re.sub(r"/\*.*?\*/", "", js, flags=re.S)
        return re.sub(r"(^|[^:\\])//[^\n]*", r"\1", js)

    def board_files(self):
        out = {}
        for top in (os.path.join(ROOT, "pmtool", "static"),
                    os.path.join(ROOT, "pmtool", "plugins")):
            for root, _, files in os.walk(top):
                for n in files:
                    if n.endswith((".js", ".html", ".mjs")):
                        with open(os.path.join(root, n), encoding="utf-8") as f:
                            out[os.path.relpath(os.path.join(root, n),
                                                ROOT)] = f.read()
        return out

    def test_only_prefs_and_theme_touch_local_storage(self):
        users = sorted(n for n, js in self.board_files().items()
                       if "localStorage" in self.code_only(js))
        self.assertEqual(users, ["pmtool/static/prefs.js",
                                 "pmtool/static/theme.js"])
        for n, js in self.board_files().items():
            self.assertNotRegex(self.code_only(js),
                                r"""\[\s*["']local["']\s*\+|["']localStorage["']""",
                                n)

    def run_rule_test(self, extra=None):
        code = ("import sys, unittest; sys.path.insert(0, %r); "
                "import tests.test_board_prefs as m; extra = %r\n"
                "if extra:\n"
                "    orig = m.board_scripts\n"
                "    m.board_scripts = lambda: dict(orig(), **extra)\n"
                "s = unittest.defaultTestLoader.loadTestsFromName("
                "'TestStorageRule.test_only_prefs_and_theme_touch_local_storage', m)\n"
                "r = unittest.TextTestRunner(stream=sys.stderr).run(s)\n"
                "sys.exit(0 if r.wasSuccessful() else 1)") % (ROOT, extra)
        return subprocess.run([PY, "-c", code], cwd=ROOT, capture_output=True,
                              text=True, timeout=120)

    def test_the_product_test_enforces_the_rule(self):
        p = self.run_rule_test()
        self.assertEqual(p.returncode, 0, p.stderr)
        # A module that starts using localStorage makes that test fail.
        p = self.run_rule_test({"rogue.js": "window.localStorage.setItem("
                                            "'x', '1');\n"})
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn("rogue.js", p.stderr)

    def test_prefs_api_is_shared_by_every_browser(self):
        self.pm("task", "add", "a", "A")
        self.serve()
        for key, value in self.BOARD_KEYS.items():
            self.api("PUT", "/api/prefs", {"scope": "global", "key": key,
                                           "value": value})
        self.api("PUT", "/api/prefs", {
            "scope": "project", "project": "demo", "key": "board.collapsed",
            "value": {"status": ["done"]}})
        # "Another browser": a fresh GET sees every choice.
        got = self.api("GET", "/api/prefs?project=demo")
        for key, value in self.BOARD_KEYS.items():
            self.assertEqual(got["global"][key], value, key)
            self.assertEqual(got["prefs"][key], value, key)
        self.assertEqual(got["overrides"]["board.collapsed"],
                         {"status": ["done"]})
        # The CLI reads the same store.
        self.assertIn("board.show-closed", self.pm("prefs", "get",
                                                   "--global"))
        # A project's events poll brings global pref writes too, so a
        # board on another project hears about them.
        kinds = [(e["kind"], e["data"].get("key")) for e in self.api(
            "GET", "/api/events?project=demo&limit=200")["events"]]
        self.assertIn(("pref_set", "board.show-closed"), kinds)
        # null deletes; errors are 400/404.
        self.api("PUT", "/api/prefs", {"scope": "global",
                                       "key": "board.show-closed",
                                       "value": None})
        self.assertNotIn("board.show-closed", self.api(
            "GET", "/api/prefs")["global"])
        for body, status in (
                ({"scope": "nope", "key": "board.x", "value": 1}, 400),
                ({"scope": "global", "key": "Bad Key", "value": 1}, 400),
                ({"scope": "global", "key": "plugins.x", "value": True}, 403),
                ({"scope": "project", "project": "ghost", "key": "board.x",
                  "value": 1}, 404)):
            code, raw = self.http("PUT", "/api/prefs", body)
            self.assertEqual(code, status, (body, raw[:200]))
            self.assertIn(b'"error"', raw)
        code, _ = self.http("GET", "/api/prefs?project=ghost")
        self.assertEqual(code, 404)


# ============================================================ settings-gaps

class SettingsGaps(S10Case, ServerMixin):
    def qa_state(self, project):
        s = self.j("project", "show", "-p", project)["qa"]
        sq = self.j("squad", "show", "qa", "-p", project)
        return s, {k: sq.get(k) for k in ("name", "goal", "scope")}

    def kinds_since(self, project, after):
        return [e["kind"] for e in self.events(project=project)
                if e["id"] > after]

    def last_id(self):
        return (self.sql("SELECT max(id) FROM events")[0][0] or 0)

    def test_qa_route_matches_pm_project_set_qa(self):
        for p in ("cli", "web", "cliadopt", "webadopt"):
            self.pm("task", "add", "t", "T", "-p", p)
        for p in ("cliadopt", "webadopt"):
            self.pm("squad", "add", "qa", "--goal", "my own QA", "-p", p)
        self.serve()
        # Create the squad.
        n = self.last_id()
        out = self.j("project", "set", "--qa", "-p", "cli")
        cli_kinds = self.kinds_since("cli", n)
        n = self.last_id()
        d = self.api("PUT", "/api/projects/web/qa", {"enabled": True})
        web_kinds = self.kinds_since("web", n)
        self.assertTrue(d["created_squad"])
        # Same writes; `pm project set` also logs its own project save.
        self.assertEqual([k for k in cli_kinds if k != "project"], web_kinds)
        # The squad, then its prefs: since squad types (5ffe3721) a created
        # QA squad also stores its type (squad_type_use.set_type, a
        # pref_set) besides the QA switch; before, one pref_set. Updated by
        # qa-tests-pin-old-status-and-review-rules.
        self.assertEqual(web_kinds[0], "squad")
        self.assertEqual(set(web_kinds[1:]), {"pref_set"})
        self.assertEqual(len(web_kinds), 3, web_kinds)
        self.assertEqual(self.qa_state("cli"), self.qa_state("web"))
        self.assertEqual(
            self.j("squad", "show", "qa", "-p", "cli").get("type"),
            self.j("squad", "show", "qa", "-p", "web").get("type"))
        self.assertTrue(self.j("squad", "show", "qa", "-p", "web").get("type"))
        self.assertTrue(self.qa_state("web")[0]["enabled"])
        self.assertEqual(self.api("GET", "/api/projects/web/qa"),
                         self.qa_state("web")[0])
        self.assertTrue(out["qa"]["enabled"])
        # Adopt an existing squad (its goal is kept).
        self.pm("project", "set", "--qa", "-p", "cliadopt")
        d = self.api("PUT", "/api/projects/webadopt/qa", {"enabled": True})
        self.assertFalse(d["created_squad"])
        self.assertEqual(self.qa_state("cliadopt"), self.qa_state("webadopt"))
        self.assertEqual(self.qa_state("webadopt")[1]["goal"], "my own QA")
        # Off keeps the squad, as --no-qa.
        self.pm("project", "set", "--no-qa", "-p", "cli")
        d = self.api("PUT", "/api/projects/web/qa", {"enabled": False})
        self.assertEqual(self.qa_state("cli"), self.qa_state("web"))
        self.assertEqual((d["enabled"], d["squad_exists"]), (False, True))

    def test_qa_route_errors(self):
        self.pm("task", "add", "t", "T")
        self.serve()
        for body in ({"enabled": "yes"}, {}, {"enabled": True, "squad": "x"}):
            code, raw = self.http("PUT", "/api/projects/demo/qa", body)
            self.assertEqual(code, 400, (body, raw))
        code, _ = self.http("PUT", "/api/projects/ghost/qa",
                            {"enabled": True})
        self.assertEqual(code, 404)
        code, _ = self.http("GET", "/api/projects/ghost/qa")
        self.assertEqual(code, 404)
        self.assertFalse(self.j("project", "show")["qa"]["enabled"])


# ===================================================== inbox-important-only

class InboxImportantOnly(S10Case, ServerMixin):
    def setUp(self):
        super().setUp()
        self.init_project()
        self.pm("sprint", "add", "Sprint 1")
        self.pm("sprint", "add", "Sprint 2")
        self.pm("sprint", "start", "Sprint 1")

    def merged(self, slug, sprint=""):
        """Merge task ``slug`` in ``sprint`` ("": no sprint)."""
        self.task_branch(slug)
        self.pm("task", "update", slug, "--sprint", sprint)
        self.pm("merge", slug, "--no-push", "--no-serve", "--no-tests")

    def seed(self):
        self.merged("m1", "Sprint 1")
        self.merged("m2", "Sprint 1")
        self.merged("m3", "Sprint 2")
        self.merged("m4")
        self.pm("task", "add", "r1", "Review me")
        # Since needs-you-count-follows-owner-rule (d684d313) a task in
        # review waits on you only when owned by you; before, any review
        # task did. Owner added by qa-tests-pin-old-status-and-review-rules.
        self.pm("task", "move", "r1", "review", "--owner", "you")
        self.pm("task", "add", "b1", "Blocked one")
        self.pm("task", "update", "b1", "--notes", "needs a key")
        # (blocked with owner pm is an escalation for the PM, not you)
        self.pm("task", "move", "b1", "blocked", "--owner", "worker")
        self.pm("task", "add", "y1", "For you", "--owner", "you")
        self.pm("task", "add", "f1", "Fails")
        self.pm("run", "start", "f1")
        self.pm("run", "finish", "f1", "--outcome", "failed")
        self.pm("task", "add", "qb", "A QA bug", "--label", "qa", "--label",
                "bug")

    def inbox(self, query=""):
        return self.api("GET", "/api/inbox?project=demo" + query)

    def by_key(self, d):
        return {i["key"]: i for i in d["items"]}

    def test_sections_rollups_and_summary(self):
        self.seed()
        self.pm("comment", "add", "f1", "from the pm", "--author", "pm")
        self.pm("comment", "add", "m1", "from a worker", "--author", "worker")
        self.serve()
        d = self.inbox()
        self.assertEqual([s["id"] for s in d["sections"]],
                         ["waiting", "problems", "results"])
        self.assertEqual([s["title"] for s in d["sections"]],
                         ["Waiting on you", "Failures and QA bugs", "Results"])
        sec = {s["id"]: {i["key"] for i in s["items"]} for s in d["sections"]}
        self.assertEqual(sec["waiting"], {"task:r1", "task:b1", "task:y1"})
        self.assertEqual(sec["problems"], {"task:f1", "task:qb"})
        self.assertEqual(sec["results"], {"sprint:Sprint_1:merged",
                                          "sprint:Sprint_2:merged",
                                          "nosprint:merged"})
        items = self.by_key(d)
        r1 = items["sprint:Sprint_1:merged"]
        self.assertEqual(r1["title"], "Sprint 1: 2 tasks merged")
        self.assertEqual(sorted(m["task"] for m in r1["members"]),
                         ["m1", "m2"])
        self.assertEqual(items["sprint:Sprint_2:merged"]["count"], 1)
        self.assertEqual(items["nosprint:merged"]["title"],
                         "No sprint: 1 task merged")
        # A merged task lives only in its roll-up.
        for slug in ("m1", "m2", "m3", "m4"):
            self.assertNotIn("task:" + slug, items)
        # Every item says its section; newest first inside a section.
        for s in d["sections"]:
            self.assertTrue(all(i["section"] == s["id"] for i in s["items"]))
            ids = [(i["time"], i["event_id"]) for i in s["items"]]
            self.assertEqual(ids, sorted(ids, reverse=True))
        # Comments only in the summary line, never items or unread.
        self.assertFalse([i for i in d["items"]
                          if i["kind"].startswith("comment")])
        self.assertEqual(d["summary"]["counts"].get("comment_pm"), 1)
        self.assertEqual(d["summary"]["counts"].get("comment_worker"), 1)
        self.assertEqual(d["unread"], sum(1 for i in d["items"]
                                          if i["unread"]))
        self.assertEqual(d["unread"], 8)  # 3 + 2 + 3: a roll-up is one
        # The badge counts only what waits on you (PM decision on
        # qa-bug-inbox-badge-counts-waiting-only, comment #24), not unread.
        self.assertEqual((d["waiting"], d["needs_you"]), (3, 3))
        # The CLI shows the same (both call inbox_feed.inbox).
        cli = self.j("inbox")
        self.assertEqual((cli["waiting"], cli["unread"]), (3, 8))
        self.assertEqual([[i["key"] for i in s["items"]]
                          for s in cli["sections"]],
                         [[i["key"] for i in s["items"]]
                          for s in d["sections"]])
        self.assertEqual(cli["summary"], d["summary"])
        text = self.pm("inbox", "--tasks")
        for needle in ("3 waiting on you, 8 unread",
                       "Waiting on you (3):", "Failures and QA bugs (2):",
                       "Results (3):", "Sprint 1: 2 tasks merged",
                       "      m1 Task m1", "other updates:"):
            self.assertIn(needle, text)
        self.assertLess(text.index("Waiting on you"),
                        text.index("Failures and QA bugs"))
        self.assertLess(text.index("Failures and QA bugs"),
                        text.index("Results"))
        self.assertNotIn("      m1 Task m1", self.pm("inbox"))

    def test_comments_do_not_count_as_unread(self):
        self.seed()
        self.serve()
        self.api("POST", "/api/inbox/read", {"project": "demo", "all": True})
        before = self.inbox()
        self.assertEqual(before["unread"], 3)  # only Waiting on you is left
        time.sleep(1.1)
        for slug, who in (("m1", "worker"), ("f1", "pm"), ("r1", "pm")):
            self.pm("comment", "add", slug, "note", "--author", who)
        after = self.inbox()
        self.assertEqual(after["unread"], before["unread"])
        self.assertEqual(after["new"], before["new"])
        # Badge = what waits on you (PM decision, comment #24): reading
        # everything else and new comments leave it at the 3 Waiting items.
        self.assertEqual((before["waiting"], after["waiting"]), (3, 3))
        self.assertEqual(after["summary"]["total"],
                         before["summary"]["total"] + 3)
        self.assertEqual(sorted(after["summary"]["counts"]),
                         sorted(set(before["summary"]["counts"])
                                | {"comment_pm", "comment_worker"}))

    def test_a_new_merge_makes_a_read_rollup_unread(self):
        self.merged("m1", "Sprint 1")
        self.merged("m2", "Sprint 1")
        self.merged("m3", "Sprint 2")
        self.serve()
        key = "sprint:Sprint_1:merged"
        self.api("POST", "/api/inbox/read", {"project": "demo", "key": key})
        items = self.by_key(self.inbox())
        self.assertFalse(items[key]["unread"])
        self.assertTrue(items["sprint:Sprint_2:merged"]["unread"])
        time.sleep(1.1)
        self.merged("m5", "Sprint 1")
        items = self.by_key(self.inbox())
        self.assertTrue(items[key]["unread"])
        self.assertEqual(items[key]["count"], 3)
        self.assertEqual(items[key]["new_count"], 1)
        # An unread roll-up never shows on the badge (PM decision on
        # qa-bug-inbox-badge-counts-waiting-only): nothing waits on you.
        d = self.inbox()
        self.assertEqual((d["waiting"], d["needs_you"]), (0, 0))
        self.assertGreater(d["unread"], 0)
        self.assertEqual([m["task"] for m in items[key]["members"]
                          if m["unread"]], ["m5"])
        self.assertEqual(self.inbox("&unread=1")["items"][0]["section"],
                         "results")
        # Read again with the CLI; unread with the CLI.
        self.pm("inbox", "read", key)
        self.assertFalse(self.by_key(self.inbox())[key]["unread"])
        self.pm("inbox", "read", key, "--unread")
        self.assertTrue(self.by_key(self.inbox())[key]["unread"])

    def test_snooze_read_all_and_load_more(self):
        self.seed()
        self.serve()
        key = "sprint:Sprint_1:merged"
        self.api("POST", "/api/inbox/snooze", {"project": "demo", "key": key,
                                               "until_change": True})
        self.assertNotIn(key, self.by_key(self.inbox()))
        self.assertIn(key, self.by_key(self.inbox("&snoozed=1")))
        self.assertIn(key, self.pm("inbox", "--snoozed"))
        time.sleep(1.1)
        self.merged("m6", "Sprint 1")  # a newer merge brings it back
        self.assertIn(key, self.by_key(self.inbox()))
        self.pm("inbox", "read", "--all")
        d = self.inbox()
        self.assertEqual({i["section"] for i in d["items"] if i["unread"]},
                         {"waiting"})
        page = self.inbox("&limit=3")
        self.assertTrue(page["more"])
        self.assertEqual(len(page["items"]), 3)
        nxt = self.inbox("&limit=50&before=%d" % page["items"][-1]["event_id"])
        self.assertEqual([i["key"] for i in page["items"] + nxt["items"]],
                         [i["key"] for i in d["items"]])

    def test_empty_sections_are_left_out(self):
        self.merged("m1", "Sprint 1")
        self.serve()
        d = self.inbox()
        self.assertEqual([s["id"] for s in d["sections"]], ["results"])
        self.assertIn("Nothing is waiting on you.", self.pm("inbox"))
        # Zero is the badge's normal state (PM decision, comment #24),
        # even with an unread roll-up.
        self.assertEqual((d["waiting"], d["unread"]), (0, 1))

    def test_errors(self):
        self.merged("m1", "Sprint 1")
        self.fails("inbox", "read")
        self.fails("inbox", "read", "nope:key")
        self.fails("inbox", "read", "sprint:Sprint_1:merged", "--all")
        self.fails("inbox", "snooze", "sprint:Sprint_1:merged")
        self.fails("inbox", "snooze", "sprint:Sprint_1:merged", "--clear",
                   "--until-change")
        self.fails("inbox", "-p", "ghost")
        self.serve()
        for path, body in (("/api/inbox/read", {"project": "demo",
                                                "key": "bad key"}),
                           ("/api/inbox/read", {"project": "demo",
                                                "key": "x", "all": True}),
                           ("/api/inbox/snooze", {"project": "demo",
                                                  "key": "nosprint:merged"})):
            code, _ = self.http("POST", path, body)
            self.assertEqual(code, 400, (path, body))
        code, _ = self.http("POST", "/api/inbox/read",
                            {"project": "demo", "key": "task:ghost"})
        self.assertEqual(code, 404)
        code, _ = self.http("GET", "/api/inbox?project=demo&limit=x")
        self.assertEqual(code, 400)

    # Was expectedFailure for qa-bug-inbox-limit-not-validated (P2: --limit
    # 0/-1 accepted, -1 dropped the last item); fixed in qa-fixes-s10-a
    # (5361db8, merged 973c47a), re-tested by qa-s10-report.
    def test_limit_must_be_positive(self):
        self.pm("task", "add", "r1", "R1")
        self.pm("task", "move", "r1", "review", "--owner", "you")
        self.fails("inbox", "--limit", "0")
        self.fails("inbox", "--limit", "-1")

    # qa-bug-inbox-badge-counts-waiting-only (P0) was closed by PM decision
    # (comment #24): the badge counts only what waits on you, not the
    # unread items of the three sections; the unread count stays in the
    # page subtitle and the JSON. The test now checks that design.
    def test_badge_counts_what_waits_on_you(self):
        self.seed()
        self.serve()
        d = self.inbox()
        waiting = [s for s in d["sections"] if s["id"] == "waiting"][0]
        self.assertEqual(d["waiting"], len(waiting["items"]))
        self.assertEqual(d["waiting"], 3)
        self.assertEqual(d["unread"], 8)  # unread stays a separate count
        # Reading a Waiting item does not lower the badge (it needs an
        # action, not a read); taking it off you does (qa-s11-cli).
        self.pm("inbox", "read", "task:r1")
        d = self.inbox()
        self.assertEqual((d["waiting"], d["unread"]), (3, 7))
        # The owner rule (d684d313): the same review task owned by a worker
        # is theirs to merge and leaves the badge; back to you, it returns.
        self.pm("task", "update", "r1", "--owner", "worker")
        self.assertEqual(self.inbox()["waiting"], 2)
        self.assertNotIn("task:r1", {i["key"] for s in self.inbox()["sections"]
                                     if s["id"] == "waiting"
                                     for i in s["items"]})
        self.pm("task", "update", "r1", "--owner", "you")
        self.assertEqual(self.inbox()["waiting"], 3)
        self.pm("task", "move", "r1", "done")
        self.assertEqual(self.inbox()["waiting"], 2)
        self.assertEqual(self.j("inbox")["waiting"], 2)


# ============================================================= feed-noise-2

FEED_RUN = r"""
globalThis.document = { getElementById() { return null; } };
const fs = await import("fs");
const st = await import("./state.mjs");
await import("./feed-quiet.mjs");
await import("./feed-rows.mjs");
await import("./requests.mjs");
const feed = await import("./feed.mjs");
const events = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const rows = events.filter(feed.inFeed);
console.log(JSON.stringify({ quiet: st.quietKinds(),
  rows: rows.map(e => ({ id: e.id, kind: e.kind,
                         text: String(feed.describeEvent(e)) })) }));
"""


def feed_rewrite(text):
    for mod in ("core", "state", "keys", "cmdk", "header-icons", "feed-rows",
                "runs"):
        text = text.replace('from "/%s.js"' % mod, 'from "./%s.mjs"' % mod)
    return text


@unittest.skipUnless(NODE, "node is not installed")
class FeedNoise2(S10Case, ServerMixin):
    """Real events from the API, through the board's own inFeed()."""

    def setUp(self):
        super().setUp()
        self.node = os.path.join(self.tmp, "node")
        os.makedirs(self.node)
        static = lambda n: read("pmtool", "static", n)  # noqa: E731
        files = {
            "state.mjs": static("state.js"),
            "core.mjs": 'export * from "./state.mjs";\n'
                        "export function api() { return new Promise("
                        "function () {}); }\nexport function showNotice() {}"
                        "\n",
            "keys.mjs": "export function announce() {}\n",
            "cmdk.mjs": "export function registerCommand() {}\n",
            "header-icons.mjs": "export function headerIcon() { return null; "
                                "}\n",
            "runs.mjs": "export function duration(s) { return s + 's'; }\n",
            "feed-quiet.mjs": feed_rewrite(static("feed-quiet.js")),
            "feed-rows.mjs": feed_rewrite(static("feed-rows.js")),
            "requests.mjs": feed_rewrite(static("requests.js")),
            "feed.mjs": feed_rewrite(static("feed.js")),
            "run.mjs": FEED_RUN}
        for name, text in files.items():
            with open(os.path.join(self.node, name), "w") as f:
                f.write(text)

    def feed(self, events):
        path = os.path.join(self.node, "events.json")
        with open(path, "w") as f:
            json.dump(events, f)
        p = subprocess.run([NODE, os.path.join(self.node, "run.mjs"), path],
                           capture_output=True, text=True, timeout=60,
                           cwd=self.node)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def api_events(self, skip=""):
        q = "/api/events?project=demo&limit=500"
        if skip:
            q += "&skip=" + urllib.parse.quote(skip, safe="")
        return self.api("GET", q)["events"]

    def test_one_relation_is_one_feed_row(self):
        for slug in ("orig", "copy", "alpha", "zeta"):
            self.pm("task", "add", slug, slug.title())
        self.pm("task", "relate", "copy", "duplicate", "orig")
        self.pm("task", "relate", "zeta", "related", "alpha")
        self.pm("task", "unrelate", "zeta", "alpha")
        self.serve()
        evs = self.api_events()
        adds = [e for e in evs if e["kind"] == "relation_add"]
        removes = [e for e in evs if e["kind"] == "relation_remove"]
        self.assertEqual((len(adds), len(removes)), (4, 2))  # both tasks
        rows = self.feed(evs)["rows"]
        self.assertEqual(len([r for r in rows if r["kind"] == "relation_add"]),
                         2)
        self.assertEqual(len([r for r in rows
                              if r["kind"] == "relation_remove"]), 1)

    def test_view_and_favourite_saves_add_no_rows(self):
        self.pm("task", "add", "a", "A")
        self.serve()
        n = max(e["id"] for e in self.api_events())
        v = self.api("POST", "/api/views/demo", {
            "name": "Mine", "definition": {"owner": ["you"]}}, status=201)
        vid = (v.get("view") or v)["id"]
        self.api("PUT", "/api/views/demo/%s" % vid, {"name": "Me"})
        self.api("POST", "/api/favourites/demo", {"kind": "task", "ref": "a"},
                 status=201)
        self.api("POST", "/api/favourites/demo", {"kind": "view",
                                                  "ref": vid}, status=201)
        self.api("PUT", "/api/favourites/demo/order", {"items": [
            {"kind": "view", "ref": vid}, {"kind": "task", "ref": "a"}]})
        self.api("DELETE", "/api/favourites/demo/task/a")
        self.api("DELETE", "/api/views/demo/%s" % vid)
        evs = self.api_events()
        new = [e for e in evs if e["id"] > n]
        kinds = sorted(e["kind"] for e in new)
        # One event per save, no doubles.
        self.assertEqual(kinds.count("view_add"), 1, kinds)
        self.assertEqual(kinds.count("view_update"), 1, kinds)
        self.assertEqual(kinds.count("favourite_add"), 2, kinds)
        out = self.feed(new)
        self.assertEqual(out["rows"], [])
        quiet = out["quiet"]
        for k in set(kinds):
            self.assertIn(k, quiet)
        # The board asks the server to skip them: none come back.
        left = self.api_events(",".join(quiet))
        self.assertFalse([e for e in left if e["kind"] in set(kinds)])

    def test_task_sheet_skips_inbox_kinds(self):
        self.pm("task", "add", "x", "X")
        # --owner you: since d684d313 only a review task owned by you is an
        # inbox item (qa-tests-pin-old-status-and-review-rules).
        self.pm("task", "move", "x", "review", "--owner", "you")
        self.pm("inbox", "read", "task:x")
        self.pm("inbox", "snooze", "task:x", "--until", "1h")
        self.serve()
        quiet = self.feed([])["quiet"]
        raw = self.api("GET", "/api/tasks/demo/x?events=50")["events"]
        self.assertTrue([e for e in raw if e["kind"].startswith("inbox_")])
        sheet = self.api("GET", "/api/tasks/demo/x?events=50&skip=" +
                         urllib.parse.quote(",".join(quiet), safe=""))
        kinds = [e["kind"] for e in sheet["events"]]
        self.assertFalse([k for k in kinds if k.startswith("inbox_")], kinds)
        self.assertIn("status", kinds)

    def test_a_request_run_shows_each_step_once(self):
        self.init_project()
        fake = os.path.join(self.bin, "claude")
        with open(os.path.join(ROOT, "tests", "fake_assistant.py")) as f:
            write_exe(fake, "#!%s\n" % PY + f.read().split("\n", 1)[1])
        write_exe(os.path.join(self.bin, "pm"),
                  '#!/bin/sh\nexec "%s" "%s" "$@"\n' % (PY, PM))
        self.env.update({"PM_CLAUDE_BIN": fake, "FAKE_ASSISTANT_MODE": "",
                         "PATH": self.bin + os.pathsep +
                         os.environ.get("PATH", "")})
        rid = self.j("request", "add", "Rename the Done lane")["request"][
            "id"]

        def settled():
            v = self.j("request", "show", str(rid))
            return v if v["phase"] != "running" and not v["request"][
                "pid"] else None
        v = self.wait_for(settled, 90, "the fake assistant")
        self.assertTrue(v["request"]["task_slugs"], v)
        self.serve()
        evs = self.api_events()
        req = [e for e in evs if e["kind"].startswith("request_")]
        self.assertGreater(len(req), 3)
        rows = [r["text"] for r in self.feed(evs)["rows"]
                if r["kind"].startswith("request_")]
        self.assertTrue(rows)
        self.assertFalse([r for r in rows if re.search(
            r"(?i)assistant run updated|run updated", r)], rows)
        self.assertEqual(len(rows), len(set(rows)), rows)
        self.assertTrue([r for r in rows if "You asked the PM" in r], rows)
        self.assertTrue([r for r in rows if "filed 1 task" in r], rows)
        self.assertLess(len(rows), len(req))


# ======================== Sprint 9 re-tests: qa-bug-relate-reverse-duplicate-
# message and marking-a-parent-with-open-sub-tasks-a-duplicate

class S9RelationBugs(S10Case):
    def test_reverse_duplicate_message(self):
        # qa-bug-relate-reverse-duplicate-message, fixed in 63d91ba.
        self.pm("task", "add", "d1", "D1")
        self.pm("task", "add", "d2", "D2")
        self.pm("task", "relate", "d1", "duplicate", "d2")
        err = self.fails("task", "relate", "d2", "duplicate", "d1")
        self.assertNotIn("a duplicate of d2 instead", err)
        self.assertIn("d1 is already a duplicate of d2", err)
        self.assertIn("cycle", err)
        # The other suggestion still makes sense when it names a third task.
        self.pm("task", "add", "d3", "D3")
        err = self.fails("task", "relate", "d3", "duplicate", "d1")
        self.assertIn("mark d3 a duplicate of d2 instead", err)

    def test_parent_with_open_subtasks_needs_force(self):
        # marking-a-parent-with-open-sub-tasks-a-duplicate, fixed in c042044.
        self.pm("task", "add", "p", "P")
        self.pm("task", "add", "c1", "C1", "--parent", "p")
        self.pm("task", "add", "c2", "C2", "--parent", "p")
        self.pm("task", "move", "c2", "done")
        self.pm("task", "add", "o", "O")
        err = self.fails("task", "relate", "p", "duplicate", "o")
        self.assertIn("open sub-task", err)
        self.assertIn("c1", err)
        self.assertIn("--force", err)
        self.assertEqual(self.j("task", "show", "p")["status"], "backlog")
        self.assertEqual(self.j("task", "show", "c1")["parent"], "p")
        self.pm("task", "relate", "p", "duplicate", "o", "--force")
        p = self.j("task", "show", "p")
        self.assertEqual((p["status"], p["duplicate_of"]), ("done", "o"))
        # The open child is top level again (and offered by pm next); the
        # done one stays under p as history.
        self.assertIsNone(self.j("task", "show", "c1")["parent"])
        self.assertEqual(self.j("task", "show", "c2")["parent"], "p")
        self.assertIn("c1", [t["slug"] for t in self.j("next")["tasks"]])
        ev = [e for e in self.events("parent_set")
              if e["task_id"] == "demo--c1"][-1]
        self.assertEqual(ev["data"]["reason"], "parent marked duplicate")


# =========== Sprint 9 re-test: board-server-prints-full-tracebacks-when-a-brows

CONTROL_SERVER = r'''
import http.server, sys, time
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        time.sleep(0.2)
        body = b"x" * 200000
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *a):
        pass
s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
print("port", s.server_address[1], flush=True)
s.serve_forever()
'''


class BoardServerDroppedConnections(S10Case):
    """board-server-prints-full-tracebacks-when-a-brows, fixed in 0bce89f."""

    def start(self, argv, log):
        f = open(log, "w")
        self.addCleanup(f.close)
        p = proc_guard.popen(argv, cwd=self.repo, env=self.env, stdout=f,
                             stderr=subprocess.STDOUT, text=True)
        self.addCleanup(self._stop, p)

        def port():
            with open(log) as fh:
                m = re.search(r"(?:127\.0\.0\.1:|port )(\d+)", fh.read())
            return int(m.group(1)) if m else None
        n = self.wait_for(port, 60, "the server to start")
        self.assertNotEqual(n, 8765)
        return n

    def _stop(self, p):
        p.terminate()
        try:
            p.wait(10)
        except subprocess.TimeoutExpired:
            p.kill()

    @staticmethod
    def rst(sock):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER,
                        struct.pack("ii", 1, 0))
        sock.close()

    def drop(self, port, paths):
        for path in paths:
            for how in ("half", "full", "read1"):
                s = socket.create_connection(("127.0.0.1", port), timeout=10)
                req = ("GET %s HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n"
                       % (path, port))
                if how == "half":
                    s.sendall(req.encode())
                else:
                    s.sendall((req + "\r\n").encode())
                if how == "read1":
                    s.recv(1)
                elif how == "full":
                    time.sleep(0.01)
                self.rst(s)
        time.sleep(1.0)

    def assert_clean(self, port, log):
        import urllib.request
        with urllib.request.urlopen("http://127.0.0.1:%d/api/projects"
                                    % port, timeout=20) as r:
            self.assertEqual(r.status, 200)
        with open(log) as f:
            text = f.read()
        self.assertNotIn("Traceback", text)
        self.assertNotRegex(text, r"BrokenPipe|ConnectionReset|Errno 32|"
                                  r"Errno 54|Exception occurred")
        return text

    def test_control_the_drops_do_break_a_plain_server(self):
        log = os.path.join(self.tmp, "control.log")
        script = os.path.join(self.tmp, "control.py")
        with open(script, "w") as f:
            f.write(CONTROL_SERVER)
        port = self.start([PY, script], log)
        self.drop(port, ["/big"] * 3)
        with open(log) as f:
            text = f.read()
        self.assertRegex(text, r"BrokenPipe|ConnectionReset|Errno 32|"
                               r"Errno 54")

    def seed(self):
        self.init_project()
        for i in range(3):
            self.pm("task", "add", "t%d" % i, "Task %d" % i, "--detail",
                    "d" * 4000)
        for _ in range(5):  # bigger answers: more for a dropped write to hit
            self.sql("INSERT INTO events (ts, project, kind, task_id, data) "
                     "SELECT ts, project, kind, task_id, data FROM events")

    PATHS = ("/", "/app.css", "/app.js", "/api/tasks?project=demo",
             "/api/events?project=demo&limit=500", "/api/inbox?project=demo")

    def test_quiet_server_prints_no_traceback(self):
        self.seed()
        log = os.path.join(self.tmp, "serve-json.log")
        port = self.start([PY, PM, "--json", "serve", "--port", "0"], log)
        self.drop(port, self.PATHS)
        self.assert_clean(port, log)

    def test_verbose_server_prints_no_traceback(self):
        self.seed()
        log = os.path.join(self.tmp, "serve.log")
        port = self.start([PY, PM, "serve", "--port", "0"], log)
        self.drop(port, self.PATHS)
        self.assert_clean(port, log)


# ===================== Sprint 9 bug still open: qa-bug-serial-tests-run-qa-suite

class SerialRunQaSuite(unittest.TestCase):
    """The --serial plan of scripts/run_tests.py, read without running it:
    child_main() with no names is what --serial runs; its suite is caught
    before any test runs."""

    CODE = r'''
import importlib.util, json, sys, unittest
spec = importlib.util.spec_from_file_location("run_tests", sys.argv[1])
rt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rt)
ids = []
def walk(s):
    for t in s:
        if isinstance(t, unittest.TestSuite):
            walk(t)
        else:
            ids.append(t.id())
class Stop(Exception):
    pass
def run(self, suite):
    walk(suite)
    raise Stop()
unittest.TextTestRunner.run = run
try:
    rt.child_main(sys.argv[2], [], 0)
except Stop:
    pass
print(json.dumps(ids))
'''

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp(prefix="qa-s10-serial-")
        cls.addClassCleanup(shutil.rmtree, tmp, True)
        p = subprocess.run([PY, "-c", cls.CODE,
                            os.path.join(ROOT, "scripts", "run_tests.py"),
                            os.path.join(tmp, "out.json")], cwd=ROOT,
                           capture_output=True, text=True, timeout=300,
                           env=dict(os.environ, PM_DB=os.path.join(
                               tmp, "unused.db")))
        if p.returncode:
            raise AssertionError(p.stderr[-3000:])
        cls.ids = json.loads(p.stdout.strip().splitlines()[-1])

    def test_serial_plan_finds_the_normal_tests(self):
        self.assertGreater(len([i for i in self.ids
                                if i.startswith("test_")]), 500)

    # Was expectedFailure for qa-bug-serial-tests-run-qa-suite (P2: the
    # serial plan recursed into tests/qa); fixed in repo-leftovers-4
    # (13789ef), re-tested by qa-s10-report on 973c47a.
    def test_serial_plan_leaves_the_qa_suites_out(self):
        self.assertEqual([i for i in self.ids if i.startswith("qa.")], [])


if __name__ == "__main__":
    unittest.main()
