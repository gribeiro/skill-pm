"""What waits on the PM, and the PM noticing it soon (``pmtool/needs_pm.py``,
``pmtool/request_wait.py``): ``pm request wait`` (returns at once, on
arrival, at the timeout, when its parent is gone, at its maximum
lifetime; several waiting oldest first; one that arrives while another is
handled), ``needs_pm`` leading ``pm status``, ``pm next``, ``pm review``,
``pm merge`` and ``pm run finish`` for the PM and the user only, the
skill's text on when the PM checks, and the board texts on when it reads
a request. No real claude session is started."""

import json
import os
import subprocess
import sys
import threading
import unittest
import uuid
from unittest import mock

from pmtool import (assistant, db, needs_pm, plugin_trust, request_goal,
                    request_wait, requests_store as rs)
from tests.test_cli import commit, git
from tests.test_request_assistant import CLICase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GOAL = {"title": "Offline mode", "outcome": "Works with no network.",
        "outline": ["Cache data"], "constraints": []}


class FakeClock:
    """A clock and a sleep for :func:`request_wait.wait`; ``on_sleep`` runs
    at each sleep (to file a request while the wait sleeps)."""

    def __init__(self, on_sleep=None):
        self.t, self.sleeps, self.on_sleep = 0.0, 0, on_sleep

    def clock(self):
        return self.t

    def sleep(self, s):
        self.sleeps += 1
        self.t += s
        if self.on_sleep:
            self.on_sleep(self.sleeps)


class Base(CLICase):
    def no_user_markers(self):
        """Run as the user at a terminal: no agent marker at all."""
        env = {k: v for k, v in os.environ.items()
               if k not in plugin_trust.AGENT_ENVS and k != "PM_PARENT_SESSION"}
        p = mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)

    def setUp(self):
        super().setUp()
        self.no_user_markers()

    def conn(self):
        c = db.connect()
        self.addCleanup(c.close)
        return c

    def wait(self, timeout=60, interval=1, watch=None, max_lifetime=None,
             on_sleep=None, conn=None):
        fc = FakeClock(on_sleep)
        kw = {} if max_lifetime is None else {"max_lifetime": max_lifetime}
        out = request_wait.wait(conn or self.conn(), "demo", timeout=timeout,
                                interval=interval, watch=watch,
                                clock=fc.clock, sleep=fc.sleep, **kw)
        return out, fc

    def rc(self, *argv):
        return self.run_pm(*self.P, *argv)


class WaitTest(Base):
    def test_nothing_waiting_times_out(self):
        out, fc = self.wait(timeout=60, interval=20)
        self.assertEqual((out["result"], out["code"], out["capped"]),
                         ("timeout", 1, False))
        self.assertNotIn("needs_pm", out)
        self.assertEqual(fc.t, 60)
        self.assertEqual(fc.sleeps, 3)
        # One full check: nothing was committed after it.
        self.assertEqual(out["checks"], 1)

    def test_returns_at_once_when_something_waits(self):
        rid = self.add("Look at the export", "--no-assistant")
        out, fc = self.wait()
        self.assertEqual((out["result"], out["code"], fc.sleeps),
                         ("waiting", 0, 0))
        n = out["needs_pm"]
        self.assertEqual(n["count"], 1)
        self.assertEqual([r["id"] for r in n["requests"]], [rid])
        r = n["requests"][0]
        self.assertEqual((r["reason"], r["goal"], r["body"], r["minutes"]),
                         ("sent straight to the PM (no assistant)", None,
                          "Look at the export", 0))

    def test_returns_when_a_request_arrives(self):
        other = self.conn()

        def file_one(n):
            if n == 3:
                rs.add_request(other, "demo", "Arrived while waiting")
        out, fc = self.wait(timeout=600, interval=20, on_sleep=file_one)
        self.assertEqual(out["code"], 0)
        self.assertEqual(fc.t, 60)  # noticed on the check after it came
        self.assertEqual([r["body"] for r in out["needs_pm"]["requests"]],
                         ["Arrived while waiting"])
        self.assertEqual(out["checks"], 2)  # data_version said when

    def test_several_waiting_oldest_first_and_one_arriving_meanwhile(self):
        a = self.add("First", "--no-assistant")
        b = self.add("Second", "--no-assistant")
        out, _ = self.wait()
        self.assertEqual([r["id"] for r in out["needs_pm"]["requests"]],
                         [a, b])
        # The PM acks the first; a third arrives while it does.
        c = self.add("Third", "--no-assistant")
        self.ok(*self.P, "request", "ack", str(a), "Seen: after the merge.")
        out, _ = self.wait()
        self.assertEqual([r["id"] for r in out["needs_pm"]["requests"]],
                         [b, c])
        self.ok(*self.P, "request", "reply", str(b), "Done.")
        self.ok(*self.P, "request", "ack", str(c))
        out, _ = self.wait(timeout=5)
        self.assertEqual(out["code"], 1)

    def test_a_goal_to_plan(self):
        rid = self.add("Make it work offline", "--no-assistant")
        self.ok(*self.P, "request", "result", str(rid), "--data",
                json.dumps({"understood": "A big goal.", "goal": GOAL}))
        out, _ = self.wait()
        r = out["needs_pm"]["requests"][0]
        self.assertEqual((r["id"], r["goal"]), (rid, "Offline mode"))
        self.assertTrue(r["reason"].startswith("goal to plan as a sprint"))
        # Acknowledged ("I'll plan it after the merge"): no longer wakes
        # the PM, though it is still a goal to plan in pm status.
        self.ok(*self.P, "request", "ack", str(rid),
                "Planning this as a sprint after the merge in progress.")
        out, _ = self.wait(timeout=5)
        self.assertEqual(out["code"], 1)
        self.assertEqual([g["id"] for g in self.pj("status")["goals_to_plan"]],
                         [rid])

    def test_from_user_tasks_count_until_planned_into_a_sprint(self):
        self.ok(*self.P, "task", "add", "filed", "Filed for the user",
                "--label", "from-user", "--detail", "Done when: it works.")
        out, _ = self.wait()
        self.assertEqual([t["slug"] for t in out["needs_pm"]["from_user"]],
                         ["filed"])
        self.ok(*self.P, "sprint", "add", "Later")
        self.ok(*self.P, "task", "update", "filed", "--sprint", "Later")
        out, _ = self.wait(timeout=5)
        self.assertEqual(out["code"], 1)

    def test_parent_gone(self):
        class Gone:
            calls = 0

            def gone(self):
                Gone.calls += 1
                return "process 4242 ended" if Gone.calls >= 2 else None
        out, fc = self.wait(timeout=600, interval=20, watch=Gone())
        self.assertEqual((out["result"], out["code"], out["why"]),
                         ("parent_gone", 3, "process 4242 ended"))
        self.assertEqual(fc.t, 20)

    def test_watch_sees_a_dead_process_and_a_new_parent(self):
        p = subprocess.Popen([sys.executable, "-c", "pass"])
        p.wait()
        w = request_wait.Watch([p.pid])
        self.assertEqual(w.gone(), "process %d ended" % p.pid)
        self.assertIsNone(request_wait.Watch([os.getpid()]).gone())
        # Re-parented (the shell that started it died): gone too.
        w = request_wait.Watch([], ppid=os.getppid() + 1)
        self.assertIn("parent process", w.gone())
        pids = request_wait.watched_pids(parent_pid=os.getpid())
        self.assertEqual(pids[0], os.getppid())
        self.assertIn(os.getpid(), pids)
        self.assertNotIn(1, pids)

    def test_max_lifetime_caps_any_timeout(self):
        out, fc = self.wait(timeout=10 ** 9, interval=1000, max_lifetime=300)
        self.assertEqual((out["code"], out["capped"], out["timeout"], fc.t),
                         (1, True, 300.0, 300.0))
        self.assertEqual(request_wait.MAX_LIFETIME, 3600)
        out, fc = self.wait(timeout=10 ** 9, interval=10 ** 6)
        self.assertEqual((out["timeout"], fc.t), (3600.0, 3600.0))
        # And it never checks less often than every 2 minutes.
        self.assertEqual(fc.sleeps, 30)

    def test_full_check_at_least_every_five_minutes(self):
        out, _ = self.wait(timeout=900, interval=20)
        self.assertEqual(out["checks"], 4)  # 0, 300, 600, 900


class WaitCLITest(Base):
    def test_check_once(self):
        rc, out, err = self.rc("request", "wait", "--timeout", "0")
        self.assertEqual((rc, out, err), (1, "", ""))
        d = json.loads(self.rc("--json", "request", "wait", "--timeout",
                               "0")[1])
        self.assertEqual((d["result"], d["code"], d["project"]),
                         ("timeout", 1, "demo"))
        self.assertNotIn("needs_pm", d)
        rid = self.add("Why is the export slow?", "--no-assistant")
        rc, out, _ = self.rc("request", "wait", "--timeout", "0")
        self.assertEqual(rc, 0)
        self.assertEqual(out.splitlines()[0], "request #%d waiting 0 min: "
                         "sent straight to the PM (no assistant)" % rid)
        self.assertIn("Why is the export slow?", out)
        self.assertIn("then run pm request wait again", out)
        rc, out, _ = self.rc("--json", "request", "wait")
        d = json.loads(out)
        self.assertEqual((rc, d["result"], d["needs_pm"]["count"]),
                         (0, "waiting", 1))
        self.assertEqual(set(d), {"project", "result", "code", "needs_pm",
                                  "waited_seconds", "checks", "timeout",
                                  "capped", "why"})
        self.assertEqual(set(d["needs_pm"]), {"count", "answers", "requests",
                                              "from_user", "roadmap_to_plan",
                                              "roadmap_order", "squads",
                                              "idle_slots", "workers_ended"})

    def test_waits_then_times_out_in_text(self):
        rc, out, _ = self.rc("request", "wait", "--timeout", "0.3",
                             "--interval", "0.05")
        self.assertEqual(rc, 1)
        self.assertEqual(out.strip(),
                         "nothing waiting on the PM in demo after 0s")

    def test_stops_when_the_parent_pid_ends(self):
        p = subprocess.Popen([sys.executable, "-c",
                              "import time; time.sleep(0.4)"])
        threading.Thread(target=p.wait, daemon=True).start()  # reap it
        rc, out, _ = self.rc("--json", "request", "wait", "--timeout", "30",
                             "--interval", "0.05", "--parent-pid",
                             str(p.pid))
        d = json.loads(out)
        self.assertEqual((rc, d["result"], d["why"]),
                         (3, "parent_gone", "process %d ended" % p.pid))
        self.assertLess(d["waited_seconds"], 10)

    def test_bad_arguments(self):
        _, err = self.pm_fail(*self.P, "request", "wait", "--timeout", "-1")
        self.assertIn("--timeout must be 0 or more", err)
        p = subprocess.Popen([sys.executable, "-c", "pass"])
        p.wait()
        _, err = self.pm_fail(*self.P, "request", "wait", "--parent-pid",
                              str(p.pid))
        self.assertIn("names no process", err)

    def test_reads_only(self):
        self.add("Look", "--no-assistant")
        c = self.conn()
        before = c.execute("SELECT MAX(id) FROM events").fetchone()[0]
        self.rc("request", "wait", "--timeout", "0")
        self.rc("--json", "status")
        self.assertEqual(c.execute("SELECT MAX(id) FROM events")
                         .fetchone()[0], before)


class NeedsPmOnCommands(Base):
    def setUp(self):
        super().setUp()
        self.ok(*self.P, "project", "set", "--base", "main", "--test-cmd",
                "true")
        self.ok(*self.P, "task", "add", "feat", "Add feature", "--detail",
                "Done when: feat.txt exists.")
        self.ok(*self.P, "task", "move", "feat", "in_progress", "--branch",
                "pm/feat", "--owner", "worker")
        self.wt = os.path.join(self.tmp, "wt-feat")
        git(self.repo, "worktree", "add", "-q", self.wt, "-b", "pm/feat",
            "main")
        commit(self.wt, "feat.txt", "f\n")
        self.ok(*self.P, "run", "start", "feat")

    COMMANDS = (("status",), ("next",), ("review", "feat", "--no-tests"),
                ("run", "finish", "feat", "--outcome", "ok"),
                ("merge", "feat", "--no-tests"))

    def test_absent_when_nothing_waits(self):
        for argv in self.COMMANDS:
            with self.subTest(argv=argv):
                self.assertNotIn("needs_pm", self.pj(*argv))

    def lead(self, rid):
        return ("Waiting on the PM, handle first: request #%d (sent straight "
                "to the PM (no assistant); 0 min). Reply or ack each request "
                "now (pm request reply|ack ID), then go on." % rid)

    def test_each_command_leads_with_it(self):
        rid = self.add("Ship the export first", "--no-assistant")
        for argv in self.COMMANDS:
            with self.subTest(argv=argv):
                d = self.pj(*argv)
                n = d["needs_pm"]  # top level (--json sorts the keys)
                self.assertEqual((n["count"], [r["id"] for r in
                                               n["requests"]]), (1, [rid]))
        # Acked: gone from every output.
        self.ok(*self.P, "request", "ack", str(rid))
        for argv in (("status",), ("next",)):
            self.assertNotIn("needs_pm", self.pj(*argv))
        self.assertFalse(self.ok(*self.P, "status").startswith("Waiting"))

    def test_text_leads_with_it(self):
        rid = self.add("Ship the export first", "--no-assistant")
        for argv in (("status",), ("next",), ("review", "feat",
                                              "--no-tests")):
            with self.subTest(argv=argv):
                rc, out, err = self.rc(*argv)
                self.assertEqual(rc, 0, err)
                self.assertEqual(out.splitlines()[0], self.lead(rid))
        status = self.ok(*self.P, "status").splitlines()
        self.assertTrue(status[1].startswith("demo: "), status)

    def test_text_first_line_on_run_finish_and_merge(self):
        rid = self.add("Ship the export first", "--no-assistant")
        rc, out, err = self.rc("run", "finish", "feat", "--outcome", "ok")
        self.assertEqual(rc, 0, err)
        self.assertEqual(out.splitlines()[0], self.lead(rid))
        self.assertIn("finished run", out.splitlines()[1])
        rc, out, err = self.rc("merge", "feat", "--no-tests")
        self.assertEqual(rc, 0, err)
        self.assertEqual(out.splitlines()[0], self.lead(rid))

    def test_not_for_leads_workers_or_the_assistant(self):
        self.add("Ship the export first", "--no-assistant")
        for env in ({plugin_trust.AGENT_ENV: "1", "PM_SQUAD": "api"},
                    {plugin_trust.AGENT_ENV: "1", "PM_WORKER_TASK": "feat"},
                    {plugin_trust.AGENT_ENV: "1", "PM_REQUEST": "demo:1"}):
            with self.subTest(env=env), mock.patch.dict(os.environ, env):
                self.assertNotIn("needs_pm", self.pj("status"))
                self.assertNotIn("needs_pm", self.pj("next"))

    def test_only_the_pm_session_when_hosts_are_on(self):
        self.add("Ship the export first", "--no-assistant")
        a, b = str(uuid.uuid4()), str(uuid.uuid4())
        base = {"PM_HOSTS": "1", "CLAUDECODE": "1"}
        with mock.patch.dict(os.environ, dict(base,
                                              CLAUDE_CODE_SESSION_ID=a)):
            self.ok(*self.P, "pm", "claim")
            self.assertIn("needs_pm", self.pj("status"))
        with mock.patch.dict(os.environ, dict(base,
                                              CLAUDE_CODE_SESSION_ID=b)):
            self.assertNotIn("needs_pm", self.pj("status"))
            self.assertNotIn("needs_pm", self.pj("next"))
        # The user at a terminal sees it too.
        self.assertIn("needs_pm", self.pj("status"))

    def test_summary_line(self):
        self.assertEqual(needs_pm.summary_line({"count": 0}), "")
        line = needs_pm.summary_line({
            "count": 3,
            "requests": [{"id": 4, "reason": "x", "goal": "Offline",
                          "minutes": 12}],
            "from_user": [{"slug": "a"}],
            "roadmap_to_plan": [{"id": 2, "title": "Phones"}]})
        self.assertEqual(line, "Waiting on the PM, handle first: request #4 "
                         "(goal to plan: Offline; 12 min); task a filed for "
                         "the user, in no sprint; roadmap goal #2 Phones "
                         "approved by the user, to plan. Reply or ack each "
                         "request now (pm request reply|ack ID); plan each "
                         "task into a sprint; ack each roadmap goal now (pm "
                         "roadmap ack ID --note \"when you'll plan it\"), "
                         "then go on.")

    def test_one_place_for_the_pm_checked_record(self):
        seen = []
        with mock.patch.object(needs_pm, "pm_checked",
                               lambda conn, project, n: seen.append(project)):
            self.pj("status")
            self.run_pm("--json", *self.P, "request", "wait", "--timeout",
                        "0")
        # The user at a terminal is not the PM checking.
        self.assertEqual(seen, [])
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1"}), \
                mock.patch.object(needs_pm, "pm_checked",
                                  lambda conn, project, n:
                                  seen.append(project)):
            self.pj("status")
            self.run_pm("--json", *self.P, "request", "wait", "--timeout",
                        "0")
        self.assertEqual(seen, ["demo", "demo"])


class SkillAndTexts(unittest.TestCase):
    def skill(self):
        with open(os.path.join(ROOT, "skills", "pm", "SKILL.md"),
                  encoding="utf-8") as f:
            return f.read()

    def test_skill_says_when_and_how_the_pm_checks(self):
        s = self.skill()
        rules = s[s.index("## Autonomy rules"):s.index("## The `pm` CLI")]
        self.assertIn("**Requests don't wait for workers**", rules)
        self.assertIn("leave `pm request wait` running", rules)
        part = s[s.index("### Requests while you work"):
                 s.index("### Plan a goal request")]
        for text in (
                "start `pm request wait --json` so its exit wakes you",
                "`run_in_background: true`",
                "**Codex and Antigravity:**",
                "rounds of at most 2 minutes",
                "`pm request wait --timeout 0 --json`",
                "handle what it reports before anything else",
                "oldest first",
                "Then start the wait again.",
                "before each review, each merge and each worker start, "
                "look at `needs_pm`",
                "Ack each waiting request at once with a short reply before "
                "you continue",
                "A goal to plan: ack at once saying when you'll plan it",
                "is not lost",
                "when no PM session is running, nothing reads a request",
                "`request-wait-causes`"):
            self.assertIn(text, part)
        delegate = s[s.index("## 3. Delegate"):s.index("## 4. Review")]
        self.assertIn("start `pm request wait --json` in the background",
                      delegate)
        table = s[s.index("## The `pm` CLI"):s.index("## 0. Orient first")]
        self.assertIn("| `pm request wait [--timeout SECONDS]", table)

    def test_readme_says_when_the_pm_reads_a_request(self):
        with open(os.path.join(ROOT, "README_AGENTS.md"),
                  encoding="utf-8") as f:
            r = f.read()
        self.assertIn("**When the PM reads a request**", r)
        self.assertIn("| `pm request wait [--timeout SECONDS]", r)
        self.assertIn("when no PM session is running, nothing reads a "
                      "request", r)

    def test_board_texts_say_when(self):
        soon = request_goal.SOON
        self.assertEqual(soon, "within a few minutes while a PM session is "
                               "running")
        for key in ("tasks", "instructions", "answer", "sent"):
            self.assertIn(soon, assistant.NEXT[key])
            self.assertNotIn("next check", assistant.NEXT[key])
        for text in (assistant.SAVED, request_goal.NEXT,
                     request_goal.WITHDRAWN_NEXT):
            self.assertIn(soon, text)
            self.assertNotIn("next check", text)


if __name__ == "__main__":
    unittest.main()
