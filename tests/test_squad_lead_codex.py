"""A squad's lead on Codex (task squad-lead-on-codex;
pmtool/squad_lead_codex.py, docs/hosts.md "Squad leads on Codex"), end
to end with a scripted fake ``codex``.

Checked: launch, stop and resume of a ``codex exec`` lead; a thread
message to a running and to a stopped lead; a failed wake; the after-run
check (a resume that never takes a turn, a message that comes in while it
ends its turn); a lead starting one worker inside its squad's slots and
being refused the next; the lead's own checks on ``pm worker launch|stop``
(who may run what). ``PM_CLAUDE_BIN`` points nowhere throughout: a squad
whose lead model is a Codex one never starts ``claude``. No real codex or
claude session is started.
"""

import json
import os
import signal
import subprocess
import sys
import unittest
from unittest import mock

from pmtool import hosts, pm_gate, squad_lead_codex as lc, squad_runtime
from tests.test_squad_actions import BoardActionCase
from tests.test_squad_reach import Base

FAKE_CODEX = r'''#!%(python)s
"""Scripted fake codex: a lead (records argv, stdin and env, runs the pm
commands of its plan, prints codex exec --json events) or a pm worker."""
import json, os, signal, subprocess, sys, time, uuid

if sys.argv[1:3] == ["login", "status"]:
    sys.exit(0)
stdin = sys.stdin.read()

def out(ev):
    sys.stdout.write(json.dumps(ev) + "\n")
    sys.stdout.flush()

if os.environ.get("PM_WORKER_TASK"):
    with open(os.environ["FAKE_WORKER_RECORD"], "a") as f:
        f.write(json.dumps({"argv": sys.argv,
                            "task": os.environ["PM_WORKER_TASK"],
                            "lead_model": os.environ.get("PM_LEAD_MODEL"),
                            "squad": os.environ.get("PM_SQUAD")}) + "\n")
    release = os.environ.get("FAKE_WORKER_RELEASE")
    deadline = time.monotonic() + 60
    while release and not os.path.exists(release) and \
            time.monotonic() < deadline:
        time.sleep(0.05)
    out({"type": "thread.started", "thread_id": str(uuid.uuid4())})
    out({"type": "turn.completed", "usage": {"input_tokens": 10,
                                             "output_tokens": 1}})
    sys.exit(0)

rec = os.environ["FAKE_LEAD_RECORD"]
with open(rec, "a") as f:
    f.write(json.dumps({"argv": sys.argv, "stdin": stdin, "pid": os.getpid(),
                        "env": {k: os.environ.get(k) for k in (
                            "PM_SQUAD", "PM_AGENT", "PM_LEAD_MODEL",
                            "PM_DB")}}) + "\n")
with open(rec) as f:
    n = sum(1 for x in f if x.strip()) - 1
with open(os.environ["FAKE_LEAD_PLAN"]) as f:
    runs = json.load(f)
steps = runs[n] if n < len(runs) else []
if steps[:1] == ["fail_now"]:
    sys.stderr.write("Error: thread not found\n")
    sys.exit(1)
signal.signal(signal.SIGINT, lambda s, f: sys.exit(130))
thread = sys.argv[sys.argv.index("resume") + 1] if "resume" in sys.argv \
    else str(uuid.uuid4())
out({"type": "thread.started", "thread_id": thread})
out({"type": "turn.started"})
out({"type": "item.completed", "item": {"id": "i0", "type": "agent_message",
                                        "text": "Lead run %%d." %% n}})
i = 0
for step in steps:
    i += 1
    if "wait_file" in step:
        deadline = time.monotonic() + 60
        while not os.path.exists(step["wait_file"]) and \
                time.monotonic() < deadline:
            time.sleep(0.05)
    elif "touch" in step:
        open(step["touch"], "w").close()
    elif "pm" in step:
        r = subprocess.run([sys.executable, os.environ["FAKE_PM_BIN"], "-p",
                            "demo"] + step["pm"], stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, text=True)
        out({"type": "item.completed", "item": {
            "id": "c%%d" %% i, "type": "command_execution",
            "command": " ".join(step["pm"]), "exit_code": r.returncode,
            "aggregated_output": r.stdout + r.stderr}})
    elif "exit" in step:
        sys.exit(step["exit"])
    elif "sleep" in step:
        time.sleep(step["sleep"])
    elif "usage" in step:
        out({"type": "turn.completed", "usage": step["usage"]})
out({"type": "turn.completed", "usage": {"input_tokens": 1000,
                                         "cached_input_tokens": 200,
                                         "output_tokens": 50}})
'''

NOWHERE = "/nonexistent/claude-for-codex-lead-tests"


class CodexBase(Base):
    def setUp(self):
        super().setUp()
        self.codex = os.path.join(self.tmp, "bin", "codex")
        with open(self.codex, "w") as f:
            f.write(FAKE_CODEX % {"python": sys.executable})
        os.chmod(self.codex, 0o755)
        self.worker_record = os.path.join(self.tmp, "workers.jsonl")
        home = os.path.join(self.tmp, "userhome")
        os.makedirs(home)
        # Claude points nowhere: any claude start would fail.
        self.base_env.update({"PM_CLAUDE_BIN": NOWHERE,
                              "PM_CODEX_BIN": self.codex, "HOME": home,
                              "FAKE_WORKER_RECORD": self.worker_record})
        env = mock.patch.dict(os.environ, self.base_env, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(self._stop_workers)
        self.ok(*self.P, "model", "add", "sol", "--preset", "codex",
                "--model-id", "gpt-6.2-sol")
        self.user("squad", "update", "api", "--lead-model", "sol")

    def _stop_workers(self):
        """Every pm worker a lead started ends by itself (its release or a
        deadline); one still there is stopped by its own group."""
        from pmtool import worker_runtime as wr
        for slug in wr._slugs("demo"):
            pid = wr.read_state("demo", slug).get("pid")
            if pid and pid != os.getpgrp() and wr.wrapper_alive(pid, unknown=False):
                try:
                    os.killpg(pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass

    def prompt(self, i):
        return self.records()[i]["stdin"]

    def items(self):
        out = []
        for line in self.log_text().splitlines():
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("type") == "item.completed" and \
                    ev["item"].get("type") == "command_execution":
                out.append(ev["item"]["aggregated_output"])
        return out

    tool_results = items


# ---------------------------------------------------------------- launch

class CodexLeadLaunchTest(CodexBase):
    def test_launch_runs_codex_exec_and_never_claude(self):
        self.plan([[]])
        d = self.launch()
        self.wait_settled()
        self.assertEqual(d["host"], "codex")
        rec = self.records()[0]
        self.assertEqual(rec["argv"], [
            self.codex, "exec", "--model", "gpt-6.2-sol", "--cd", self.repo,
            "--sandbox", "danger-full-access", "--json",
            "--skip-git-repo-check", "-"])
        p = rec["stdin"]
        self.assertTrue(p.startswith("$pm squad-lead api: HTTP API\n\n"), p)
        self.assertIn("Your rules as a headless squad lead (squad api)", p)
        self.assertIn("pm worker launch SLUG", p)
        self.assertIn("pm worker wait --squad api", p)
        self.assertNotIn("Agent tool in the foreground", p)
        self.assertEqual(rec["env"]["PM_SQUAD"], "api")
        self.assertEqual(rec["env"]["PM_AGENT"], "1")
        self.assertEqual(rec["env"]["PM_LEAD_MODEL"], "sol")
        st = self.state()
        self.assertEqual((st["host"], st["model"], st["model_id"],
                          st["max_minutes"]),
                         ("codex", "sol", "gpt-6.2-sol", 90))
        self.assertNotIn("_m", st)
        self.assertTrue(os.path.exists(st["runs"][0]["prompt_file"]))
        # The squad's row: host, model, transcript and cost (tokens).
        rows = json.loads(self.user("--json", "squad", "ps"))["squads"]
        h = rows[0]["lead_host"]
        self.assertEqual((h["host"], h["model"], h["log"]),
                         ("codex", "sol", st["log"]))
        self.assertEqual(h["usage"]["tokens"]["input_tokens"], 1000)
        self.assertIsNone(h["usage"]["cost_usd"])  # no price registered
        self.assertIn("with no cost cap: pm stops it only at its time limit",
                      h["limits"])
        self.assertNotIn("spend", h)  # no cap: nothing counted
        text = self.user("squad", "ps")
        self.assertIn("host: Codex, model sol (gpt-6.2-sol), thread ", text)
        self.assertIn("Used 1,000 input tokens", text)
        # Nothing was unread: the after-run wake started nothing.
        self.assertEqual(len(self.records()), 1)
        launch = self.events("squad_launch")[0]["data"]
        self.assertEqual((launch["host"], launch["model"]), ("codex", "sol"))

    def test_dry_run_shows_the_codex_line_and_prompt(self):
        d = json.loads(self.user("--json", "squad", "launch", "api",
                                 "--dry-run"))
        self.assertEqual(d["argv"][:2], [self.codex, "exec"])
        self.assertIn("pm worker wait --squad api", d["prompt"])
        self.assertIn("PM_LEAD_MODEL", d["env_set"])
        text = self.user("squad", "launch", "api", "--dry-run")
        self.assertIn("stdin: the prompt", text)
        self.assertIn("pm stops it only at its time limit (90 minutes)",
                      text)
        self.assertEqual(self.records(), [])

    def test_stop_then_resume_continues_its_thread(self):
        self.plan([[{"wait_file": self.flag("never")}], []])
        self.launch()
        self.wait_for(lambda: "Lead run 0" in self.log_text(), what="run")
        thread = lc.thread_id(self.state()["log"])
        self.assertTrue(thread)
        rc, out, err = self.pm("squad", "stop", "api")
        self.assertEqual(rc, 0, err)
        self.assertIn("stopped squad api", out)
        self.wait_settled()
        stop = self.events("squad_stop")[0]["data"]
        self.assertEqual(stop["host"], "codex")
        self.assertEqual(len(self.records()), 1)  # stopped: not woken
        rc, out, err = self.pm("--json", "squad", "resume", "api")
        self.assertEqual(rc, 0, err)
        self.wait_for(lambda: len(self.records()) == 2, what="the resume")
        self.wait_settled()
        argv = self.records()[1]["argv"]
        self.assertEqual(argv[-3:], ["resume", thread, "-"])
        self.assertTrue(self.prompt(1).startswith("Continue: run pm recover "
                                                  "--squad api"))
        self.assertIn("Your rules as a headless squad lead", self.prompt(1))
        self.assertEqual(self.state()["thread"], thread)

    def test_launch_without_codex_says_so(self):
        self.base_env["PM_CODEX_BIN"] = os.path.join(self.tmp, "no-codex")
        rc, out, err = self.run_as({}, "squad", "launch", "api")
        self.assertEqual(rc, 2, out)
        self.assertIn("codex executable", err)
        self.assertEqual(self.records(), [])

    def test_lead_model_setting_and_host_rules(self):
        d = json.loads(self.user("--json", "squad", "update", "api",
                                 "--lead-model", "-"))
        self.assertIsNone(d["lead_model"])
        self.assertIsNone(lc.stored(self.conn(), "demo", "api"))
        rc, out, err = self.run_as({}, "squad", "update", "api",
                                   "--lead-model", "no-such-model")
        self.assertEqual(rc, 2)
        self.assertIn("lead model", err)
        # --max-minutes is a Codex lead's: refused for a Claude one.
        rc, out, err = self.run_as({}, "squad", "launch", "api",
                                   "--dry-run", "--max-minutes", "5")
        self.assertEqual(rc, 2)
        self.assertIn("--max-minutes is a Codex lead's time limit", err)
        # --model picks the host for one launch.
        d = json.loads(self.user("--json", "squad", "launch", "api",
                                 "--dry-run", "--model", "sol",
                                 "--max-minutes", "5"))
        self.assertEqual((d["host"], d["max_minutes"]), ("codex", 5))


# ---------------------------------------------------------------- reach

class CodexLeadReachTest(CodexBase):
    def stopped_lead(self, runs):
        self.plan([[]] + runs)
        self.launch()
        self.wait_settled()
        self.user("squad", "ps")  # marks it stopped

    def test_message_reaches_a_running_lead(self):
        self.plan([[{"wait_file": self.flag("a")},
                    {"pm": ["next", "--squad", "api"]},
                    {"pm": ["squad", "say", "api", "OK: nav first"]}]])
        self.launch()
        out = self.user("squad", "say", "api", "Do the nav first")
        self.assertIn("its lead is running and reads it between tasks", out)
        self.touch("a")
        self.wait_for(lambda: self.lead_said("OK: nav first"),
                      what="the lead's answer")
        self.wait_settled()
        self.assert_fenced(self.items()[0], "Do the nav first", only=True)
        self.assertEqual(self.thread()["unread"]["lead"], 0)
        self.assertEqual(len(self.records()), 1)

    def test_message_wakes_a_stopped_lead(self):
        self.stopped_lead([[{"pm": ["squad", "say", "api", "Woke up"]}]])
        thread = lc.thread_id(self.state()["log"])
        out = self.user("squad", "say", "api", "Footer: drop the old links")
        self.assertIn("its lead had stopped: waking it up", out)
        self.wait_for(lambda: self.lead_said("Woke up"), what="the wake")
        self.wait_settled()
        rec = self.records()[1]
        self.assertEqual(rec["argv"][-3:], ["resume", thread, "-"])
        self.assertTrue(rec["stdin"].startswith(
            "New messages in your squad's thread woke you up"))
        self.assert_fenced(rec["stdin"], "Footer: drop the old links")
        wake = self.events("squad_wake")
        self.assertEqual((wake[0]["data"]["ok"], wake[0]["data"]["by"]),
                         (True, "you"))

    def test_a_failed_wake_says_so(self):
        self.stopped_lead([[]])
        self.base_env["PM_CODEX_BIN"] = os.path.join(self.tmp, "no-codex")
        self.user("squad", "say", "api", "Are you there?")
        self.wait_for(lambda: self.events("squad_wake"), what="the wake")
        self.wait_settled()
        v = json.loads(self.user("--json", "squad", "thread", "api",
                                 "--no-mark"))
        self.assertEqual(v["lead"], "unreachable")
        self.assertEqual(v["unread"]["lead"], 1)
        self.assertTrue(v["notices"][0]["text"].startswith(
            "The lead could not be woken: codex executable"), v["notices"])
        self.assertEqual(len(self.records()), 1)

    def test_after_run_a_resume_with_no_turn_gives_them_back(self):
        self.stopped_lead([["fail_now"]])
        self.user("squad", "say", "api", "Hello?")
        self.wait_for(lambda: len(self.records()) == 2, what="the resume")
        self.wait_for(lambda: len(self.events("squad_wake")) == 2,
                      what="the after-run notice")
        self.wait_settled()
        from pmtool import squad_reach
        v = squad_reach.extend(self.conn(), "demo", self.thread())
        self.assertEqual(v["unread"]["lead"], 1)
        self.assertEqual([n["kind"] for n in v["notices"]],
                         ["woken", "wake_failed"])
        self.assertIn("its session ended before it took a turn (exit "
                      "status 1", v["notices"][1]["text"])

    def test_after_run_wakes_it_for_a_late_message(self):
        self.plan([[{"pm": ["next", "--squad", "api"]},
                    {"wait_file": self.flag("end")}],
                   [{"pm": ["squad", "say", "api", "Saw it after all"]}]])
        self.launch()
        self.wait_for(lambda: self.items(), what="pm next")
        self.user("squad", "say", "api", "Late word")
        self.touch("end")
        self.wait_for(lambda: self.lead_said("Saw it after all"),
                      what="the after-run wake")
        self.wait_settled()
        self.assert_fenced(self.prompt(1), "Late word")
        self.assertEqual(self.events("squad_wake")[0]["data"]["by"],
                         "after-run")


# ---------------------------------------------------------------- workers

class CodexLeadWorkersTest(CodexBase):
    def setUp(self):
        super().setUp()
        self.user("squad", "update", "api", "--max-workers", "1")
        for slug in ("t1", "t2"):
            self.user("task", "add", slug, "Task " + slug, "--squad", "api")
        self.user("task", "add", "other", "Not the squad's")
        self.brief = os.path.join(self.tmp, "brief.md")
        with open(self.brief, "w") as f:
            f.write("Do the task.\n")
        self.base_env["FAKE_WORKER_RELEASE"] = self.flag("release")

    def worker_records(self):
        try:
            with open(self.worker_record) as f:
                return [json.loads(x) for x in f if x.strip()]
        except OSError:
            return []

    def test_lead_starts_one_worker_inside_its_slots(self):
        launch = ["worker", "launch", "{}", "--brief", self.brief]
        self.plan([[{"pm": [x.replace("{}", "t1") for x in launch]},
                    {"pm": [x.replace("{}", "t2") for x in launch]}]])
        self.launch()
        self.wait_for(lambda: len(self.items()) >= 2, 90, "the lead's steps")
        self.wait_settled()
        first, second = self.items()[:2]
        self.assertIn("launched worker t1 on sol", first)
        # opus runs only through a host's sub-agent tool: the lead's model.
        self.assertIn("on your own model sol", first)
        self.assertIn("squad api already runs 1 of its 1 workers (t1)",
                      second)
        self.wait_for(self.worker_records, what="the worker")
        recs = self.worker_records()
        self.assertEqual([r["task"] for r in recs], ["t1"])
        self.assertIsNone(recs[0]["lead_model"])  # not passed on
        self.assertEqual(recs[0]["argv"][:4], [self.codex, "exec",
                                               "--model", "gpt-6.2-sol"])
        # pm worker wait returns once it ends: the worker is released at
        # the wait's first pause, after it found t1 running.
        from pmtool import worker_wait
        real = worker_wait.time.sleep

        def pause(s):
            self.touch("release")
            real(min(s, 0.2))
        with mock.patch.object(worker_wait.time, "sleep", pause):
            rc, out, err = self.run_as(self.as_lead(), "worker", "wait",
                                       "--squad", "api", "--timeout", "60")
        self.assertEqual(rc, 0, err)
        self.assertIn("worker t1 ended", out)
        rc, out, err = self.run_as(self.as_lead(), "worker", "wait",
                                   "--squad", "api", "--timeout", "1")
        self.assertIn("no worker of squad api is running", out)

    def test_two_launches_share_the_squads_last_slot(self):
        # Hold the first command between its claim and worktree creation
        # so the second sees a reservation before there's an open run.
        shim = """import os, sys, time
from pmtool import cli, gitops
reserved, release = sys.argv[1:3]
original = gitops.ensure_worktree
def pause(*args, **kwargs):
    open(reserved, "w").close()
    deadline = time.monotonic() + 30
    while not os.path.exists(release):
        if time.monotonic() >= deadline:
            raise RuntimeError("test did not release the launch")
        time.sleep(0.02)
    return original(*args, **kwargs)
gitops.ensure_worktree = pause
raise SystemExit(cli.main(sys.argv[3:]))
"""
        env = dict(self.base_env, **self.as_lead())
        args = ["worker", "launch", "t1", "--brief", self.brief,
                "--model", "sol"]
        proc = subprocess.Popen(
            [sys.executable, "-c", shim, self.flag("reserved"),
             self.flag("spawn"), *self.P, *args], env=env,
            cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            self.wait_for(lambda: os.path.exists(self.flag("reserved"))
                          or proc.poll() is not None, 20,
                          "the first command to reserve its slot")
            if proc.poll() is not None:
                self.fail("first launch exited before reserving its slot: "
                          + proc.communicate()[1])
            rc, _, err = self.run_as(self.as_lead(), "worker", "launch", "t2",
                                     "--brief", self.brief, "--model", "sol")
            self.assertEqual(rc, 2, err)
            self.assertIn(pm_gate.LEAD_SLOTS_FULL.format(
                slug="t2", mine="api", count=1, max=1, busy="t1"), err)
        finally:
            self.touch("spawn")
            try:
                out, err = proc.communicate(timeout=45)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate(timeout=10)
                raise
        self.assertEqual(proc.returncode, 0, err)
        self.assertIn("launched worker t1 on sol", out)
        self.wait_for(self.worker_records, what="the worker")
        self.assertEqual([r["task"] for r in self.worker_records()], ["t1"])
        self.touch("release")

    def test_a_lead_runs_only_its_own_squads_workers(self):
        lead = self.as_lead()
        rc, out, err = self.run_as(lead, "worker", "launch", "other",
                                   "--brief", self.brief)
        self.assertEqual(rc, 2)
        self.assertIn("task other belongs to the supervisor (no squad), and "
                      "this squad lead runs workers only for squad api's "
                      "tasks", err)
        # A lead with no PM_SQUAD: refused just before the claim, after
        # the agent guard has spoken (a model it could otherwise start).
        rc, out, err = self.run_as({"PM_AGENT": "1"}, "worker", "launch",
                                   "t1", "--brief", self.brief, "--model",
                                   "sol")
        self.assertEqual(rc, 2)
        self.assertIn("this squad lead has no PM_SQUAD", err)
        # A dry run is refused up front.
        rc, out, err = self.run_as({"PM_AGENT": "1"}, "worker", "launch",
                                   "t1", "--brief", self.brief, "--dry-run")
        self.assertEqual(rc, 2)
        self.assertIn("this squad lead has no PM_SQUAD", err)
        self.assertEqual(self.worker_records(), [])

    def test_who_may_run_what(self):
        lead = {"role": "lead", "squad": "api"}
        self.assertIsNone(pm_gate.lead_worker_refusal(lead, "t1", "api"))
        self.assertIsNone(pm_gate.lead_worker_refusal(
            lead, "t1", "api", busy=[], max_workers=1))
        self.assertIn("already runs 1 of its 1", pm_gate.lead_worker_refusal(
            lead, "t2", "api", busy=["t1"], max_workers=1))
        self.assertIn("belongs to squad web", pm_gate.lead_worker_refusal(
            lead, "w1", "web", command="pm worker stop"))
        for role in ("user", "host", "worker"):
            self.assertIsNone(pm_gate.lead_worker_refusal(
                {"role": role}, "w1", "web", busy=["a", "b"], max_workers=1))
        # pm worker launch, stop and wait stay what the gate's table says.
        self.assertEqual(pm_gate.PM_ONLY[
            "pmtool.worker_runtime.cmd_launch"][0], pm_gate.PM_OR_LEAD)
        self.assertNotIn("pmtool.worker_wait.cmd_wait", pm_gate.PM_ONLY)
        self.assertEqual(hosts.role_of(dict(self.as_lead())), "lead")

    def test_worker_wait_returns_at_once_with_nothing_running(self):
        rc, out, err = self.run_as({}, "worker", "wait", "--squad", "api",
                                   "--timeout", "5")
        self.assertEqual(rc, 0, err)
        self.assertIn("no worker of squad api is running", out)


class CodexLeadBoardTest(CodexBase, BoardActionCase):
    def setUp(self):
        super().setUp()
        self.user("task", "add", "ready", "Ready work", "--squad", "api")

    def test_missing_codex_has_its_own_start_failure(self):
        os.environ["PM_CODEX_BIN"] = self.flag("missing-codex")
        status, body = self.call("start")
        a = self.outcome()
        self.assertEqual((a["state"], a["reason"], a["fix"]),
                         ("failed", "no_codex", None))
        self.assertEqual(a["text"], "The codex command is not installed on "
                         "this computer (or the board can't find it), so "
                         "the lead can't run. Install Codex, restart the "
                         "board, then try again.")
        self.assertIn("not found (set PM_CODEX_BIN)", a["why"])
        if status != 202:
            self.assertEqual((status, body["reason"]), (409, "no_codex"))
        self.assertEqual(self.records(), [])

    def test_the_board_reads_the_deadline_from_the_exit_record(self):
        from pmtool import codex_preflight, squad_state
        self.plan([[{"wait_file": self.flag("never")}]])
        with mock.patch.object(codex_preflight, "deadline_seconds",
                               return_value=3):
            self.launch()
        self.wait_settled()
        ex = squad_runtime.exit_record(self.state()["exit_file"])
        self.assertTrue(ex["deadline"])
        row = self.row()
        self.assertEqual((row["stop_reason"], row["lead"]["state"]),
                         ("error", "error"))
        self.assertEqual(squad_state.word(row["lead"]), "Stopped by an error")

    def test_spend_counts_codex_turns_and_prices_each_run(self):
        set_price(self)
        self.user("model", "add", "other-sol", "--preset", "codex")
        self.user("model", "update", "other-sol", "--option",
                  'price={"input": 2.0, "output": 8.0}')
        big = {"usage": {"input_tokens": 1000000, "output_tokens": 0}}
        self.plan([[big, {"wait_file": self.flag("finish")}],
                   [big, {"wait_file": self.flag("fail")}, {"exit": 7}]])
        self.launch()
        self.wait_for(lambda: (self.row()["spend"] or {}).get("turns") == 1,
                      what="the first priced turn")
        self.assertEqual(self.row()["spend"]["run_cost_usd"], 1)
        self.touch("finish")
        self.wait_settled()
        self.user("squad", "resume", "api", "--model", "other-sol")
        self.wait_for(lambda: self.row()["spend"]["turns"] == 3,
                      what="the next priced turn")
        spend = self.row()["spend"]
        self.assertEqual((spend["cost_usd"], spend["run_cost_usd"],
                          spend["runs"], spend["sessions"]), (3.00122, 2, 2, 1))
        self.touch("fail")
        self.wait_settled()
        self.assertEqual(squad_runtime.exit_record(
            self.state()["exit_file"])["returncode"], 7)
        def stopped():
            row = self.row()
            return row if row["lead"]["state"] == "error" else None

        row = self.wait_for(stopped, what="the board to refresh liveness")
        self.assertEqual(row["stop_reason"], "error")
        self.assertEqual(row["spend"]["cost_usd"], 3.00122)
        self.assertIsNone(row["spend"]["run_cost_usd"])

    @unittest.skipUnless(os.environ.get("PM_BROWSER_TESTS") == "1",
                         "set PM_BROWSER_TESTS=1 to run Chrome checks")
    def test_board_shows_missing_codex_and_the_failed_runs_badge(self):
        from tests.test_squads_list_rows import Page, ROW, VIEW
        os.environ["PM_CODEX_BIN"] = self.flag("missing-codex")
        page = Page(self.addCleanup, self.srv.url)
        page.size(1440, 900)
        page.open("/squads?project=demo")
        row = ROW % "api"
        start = row + " .sq-act"
        page.wait("!!document.querySelector(%s)" % json.dumps(start), 15)
        page.click(*page.center(start))
        view = VIEW % json.dumps("api")
        page.wait("(%s).note?.includes('Install Codex, restart the board')" %
                  view, 15)
        page.shot("codex-lead-missing")
        os.environ["PM_CODEX_BIN"] = self.codex
        set_price(self)
        self.plan([[{"usage": {"input_tokens": 1250000}}, {"exit": 7}]])
        page.click(*page.center(start))
        page.wait("(%s).word === 'Stopped by an error'" % view, 20)
        self.assertIn("$1.25", page.js(view)["meta"])
        page.shot("codex-lead-error")


class CodexLeadUnitTest(CodexBase):
    def test_took_a_turn_and_thread_id(self):
        log = os.path.join(self.tmp, "lead.jsonl")
        with open(log, "w") as f:
            f.write(json.dumps({"type": "thread.started",
                                "thread_id": "abc-123"}) + "\n")
        self.assertEqual(lc.thread_id(log), "abc-123")
        self.assertFalse(lc.took_a_turn(log))
        size = os.path.getsize(log)
        with open(log, "a") as f:
            f.write(json.dumps({"type": "item.completed",
                                "item": {"type": "agent_message"}}) + "\n")
        self.assertTrue(lc.took_a_turn(log, size))
        self.assertFalse(lc.took_a_turn(log, os.path.getsize(log)))

    def test_stop_reason_from_the_exit_record(self):
        self.assertIsNone(lc.stop_reason({"returncode": 0}))
        self.assertEqual(lc.stop_reason({"returncode": 1}), "error")
        self.assertEqual(lc.stop_reason({"deadline": True}), "error")
        self.assertEqual(lc.stop_reason({"returncode": 0,
                                         "signals_received": ["SIGINT"]}),
                         "interrupted")
        self.assertIn(squad_runtime.STOP_TEXT["error"], squad_runtime
                      .STOP_TEXT.values())


class CodexQaLeadTest(CodexBase):
    def test_qa_at_sprint_end_uses_the_qa_squads_lead_model(self):
        self.user("project", "set", "--qa", "--qa-squad", "qa")
        from pmtool import prefs  # the user's cap (a terminal's to set)
        prefs.set_pref(self.conn(), "project", "qa.budget", 20, "demo")
        self.user("squad", "update", "qa", "--lead-model", "sol")
        from pmtool import qa, squads
        sq = squads.get_squad(self.conn(), "demo", "qa")
        # The command the sprint close hands the PM names no model.
        self.assertEqual(qa.launch_cmd(sq, "qa-s1", "Sprint 1"),
                         "pm squad launch qa")
        # sol has no price: pm can't hold the lead to the QA cap.
        rc, out, err = self.run_as({}, "squad", "launch", "qa", "--goal",
                                   "Test the sprint", "--dry-run")
        self.assertEqual(rc, 2)
        self.assertIn("which has no price in the model registry, so pm "
                      "can't hold it to its cost cap of $20", err)
        set_price(self)
        d = json.loads(self.user("--json", "squad", "launch", "qa",
                                 "--goal", "Test the sprint", "--dry-run"))
        self.assertEqual((d["host"], d["model"]), ("codex", "sol"))
        self.assertEqual(d["budget"], 20)
        self.assertIn("pm stops it at its budget of $20 a run", d["limits"])
        self.assertNotIn("not enforced", d["limits"])


def set_price(t, model="sol"):
    """$1 per million input tokens, $0.1 cached, $8 output."""
    t.ok(*t.P, "model", "update", model, "--option",
         'price={"input": 1.0, "cached_input": 0.1, "output": 8.0}')


# ---------------------------------------------------------------- cost cap

BIG = {"usage": {"input_tokens": 2000000, "output_tokens": 0}}   # $2
NEVER = "never-written"


class CodexLeadCostCapTest(CodexBase):
    """pm holds a Codex lead to its cost cap (pmtool/lead_cost_cap.py)."""

    def setUp(self):
        super().setUp()
        for slug in ("t1", "t2"):
            self.user("task", "add", slug, "Task " + slug, "--squad", "api")
        self.user("squad", "update", "api", "--max-workers", "2")
        self.brief = os.path.join(self.tmp, "brief.md")
        with open(self.brief, "w") as f:
            f.write("Do the task.\n")

    def every(self, seconds):
        from pmtool import lead_cost_cap
        p = mock.patch.object(lead_cost_cap, "CHECK_EVERY", seconds)
        p.start()
        self.addCleanup(p.stop)

    def launch_capped(self, *flags, name="api"):
        d = json.loads(self.user("--json", "squad", "launch", name, *flags))
        self.wait_for(self.records, what="the launch")
        return d

    def worker_launch(self, slug):
        return {"pm": ["worker", "launch", slug, "--brief", self.brief]}

    def row(self, name="api"):
        rows = json.loads(self.user("--json", "squad", "ps"))["squads"]
        return [r for r in rows if r["name"] == name][0]

    def test_a_lead_is_stopped_at_its_cap(self):
        set_price(self)
        self.every(0.2)
        self.plan([[BIG, {"wait_file": self.flag(NEVER)}]])
        d = self.launch_capped("--budget", "1")
        self.assertEqual(d["budget"], 1)
        self.wait_settled()
        st = self.state()
        ex = squad_runtime.exit_record(st["exit_file"])
        self.assertEqual(ex["cost_cap"]["budget"], 1)
        self.assertEqual(ex["cost_cap"]["spent"], 2)
        self.assertNotIn("deadline", ex)
        r = self.row()
        self.assertEqual((r["status"], r["stop_reason"]),
                         ("stopped", "budget"))
        text = self.user("squad", "ps")
        self.assertIn("last run: stopped at the budget cap (pass a higher "
                      "--budget)", text)
        self.assertIn("pm stops it at its budget of $1 a run", text)
        self.assertIn("This run spent $2 of its $1 budget", text)
        ev = self.events("squad_exit")[0]["data"]
        self.assertEqual((ev["stop_reason"], ev["cost_cap"]["spent"]),
                         ("budget", 2))
        self.assertEqual(len(self.records()), 1)  # stopped: no after-run wake
        # The board's rollup says the same.
        from pmtool import squads
        sq = squads.get_squad(self.conn(), "demo", "api")
        self.assertEqual(squad_runtime.last_stop_reason(
            "demo", dict(sq, project="demo")), "budget")

    def test_under_its_cap_the_lead_runs_to_its_end(self):
        set_price(self)
        self.every(0.2)
        self.plan([[{"sleep": 1.0}]])
        self.launch_capped("--budget", "5")
        self.wait_settled()
        ex = squad_runtime.exit_record(self.state()["exit_file"])
        self.assertEqual(ex["returncode"], 0)
        self.assertNotIn("cost_cap", ex)
        self.assertIsNone(self.row()["stop_reason"])

    def test_a_worker_launch_past_the_cap_is_refused(self):
        set_price(self)
        self.every(3600)   # the wrapper's check stays out of the way
        self.plan([[self.worker_launch("t1"), BIG, self.worker_launch("t2"),
                    {"wait_file": self.flag(NEVER)}]])
        self.launch_capped("--budget", "1")
        self.wait_for(lambda: len(self.items()) >= 2, 90, "the lead's steps")
        first, second = self.items()[:2]
        self.assertIn("launched worker t1 on sol", first)
        self.assertIn(pm_gate.LEAD_OVER_CAP.format(
            slug="t2", mine="api", spent="$2", budget="$1"), second)
        # Its worker counts: it ran on sol, priced.
        self.wait_for(lambda: (lc_spend() or {}).get("workers_usd"),
                      what="the worker's cost")
        s = lc_spend()
        self.assertEqual(s["workers"], 1)
        self.assertGreater(s["workers_usd"], 0)
        self.assertTrue(s["over"])
        rc, out, err = self.pm("squad", "stop", "api")
        self.assertEqual(rc, 0, err)
        self.wait_settled()

    def test_a_capped_launch_on_an_unpriced_model_is_refused(self):
        rc, out, err = self.run_as({}, "squad", "launch", "api", "--budget",
                                   "5")
        self.assertEqual(rc, 2)
        self.assertIn("its lead would run on Codex model sol, which has no "
                      "price in the model registry, so pm can't hold it to "
                      "its cost cap of $5; set the price with `pm model "
                      "update sol --option 'price=", err)
        self.assertIn("run it yourself in a terminal with --no-budget and "
                      "--max-minutes N", err)
        # An agent (the PM here) is told only the user may run it uncapped.
        rc, out, err = self.pm("squad", "launch", "api", "--budget", "5")
        self.assertEqual(rc, 2)
        self.assertIn("only the user, at a terminal, may run it with no "
                      "cost cap", err)
        self.assertNotIn("--no-budget", err)
        self.assertEqual(self.records(), [])
        # No cap asked for: it runs, stopped only at its time limit.
        d = json.loads(self.user("--json", "squad", "launch", "api",
                                 "--dry-run"))
        self.assertIsNone(d["budget"])

    def test_only_the_user_runs_an_unpriced_qa_lead_uncapped(self):
        self.user("project", "set", "--qa", "--qa-squad", "qa")
        from pmtool import prefs
        prefs.set_pref(self.conn(), "project", "qa.budget", 20, "demo")
        self.user("squad", "update", "qa", "--lead-model", "sol")
        go = ("squad", "launch", "qa", "--goal", "Test", "--dry-run",
              "--no-budget")
        # An agent: the QA cap's own refusal.
        rc, out, err = self.pm(*go)
        self.assertEqual(rc, 2)
        self.assertIn("The QA cap is the user's", err)
        user = {"PM_PLUGIN_TRUST": "1"}   # the user at a terminal
        rc, out, err = self.run_as(user, *go)
        self.assertEqual(rc, 2)
        self.assertIn("needs an explicit time limit too: pass --max-minutes",
                      err)
        rc, out, err = self.run_as(user, "--json", *go, "--max-minutes", "5")
        self.assertEqual(rc, 0, err)
        d = json.loads(out)
        self.assertEqual((d["budget"], d["max_minutes"]), (None, 5))
        self.assertIn("with no cost cap", d["limits"])

    def test_the_qa_cap_holds_a_codex_qa_lead(self):
        set_price(self)
        self.every(0.2)
        self.user("project", "set", "--qa", "--qa-squad", "qa")
        from pmtool import prefs
        prefs.set_pref(self.conn(), "project", "qa.budget", 1.5, "demo")
        self.user("squad", "update", "qa", "--lead-model", "sol")
        self.plan([[BIG, {"wait_file": self.flag(NEVER)}]])
        rc, out, err = self.pm("--json", "squad", "launch", "qa", "--goal",
                               "Test the sprint")   # as the PM: no flag
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["budget"], 1.5)
        self.wait_for(self.records, what="the launch")
        st = squad_runtime.read_state("demo", "qa")
        self.wait_for(lambda: not squad_runtime.pid_exists(st["pid"]), 60,
                      "the QA lead to stop")
        ex = squad_runtime.exit_record(st["exit_file"])
        self.assertEqual(ex["cost_cap"]["budget"], 1.5)
        r = self.row("qa")
        self.assertEqual(r["stop_reason"], "budget")

    def test_this_run_is_counted_from_its_own_start(self):
        """A resume starts again from zero, as a Claude lead's
        --max-budget-usd does: only the log after the run's offset."""
        set_price(self)
        from pmtool import lead_cost_cap
        log = os.path.join(self.tmp, "lead.jsonl")
        with open(log, "w") as f:
            f.write(json.dumps({"type": "turn.completed", "usage": {
                "input_tokens": 3000000, "output_tokens": 0}}) + "\n")
        offset = os.path.getsize(log)
        with open(log, "a") as f:
            f.write(json.dumps({"type": "turn.completed", "usage": {
                "input_tokens": 500000, "output_tokens": 0}}) + "\n")
        st = {"host": "codex", "model": "sol", "budget": 1, "log": log,
              "runs": [{"started": "2026-01-01T00:00:00Z", "offset": 0,
                        "exit_file": "e1"},
                       {"started": "2026-01-01T01:00:00Z", "offset": offset,
                        "exit_file": "e2"}]}
        s = lead_cost_cap.spend(self.conn(), "demo", "api", st)
        self.assertEqual((s["lead_usd"], s["over"]), (0.5, False))
        s = lead_cost_cap.spend(self.conn(), "demo", "api", st,
                                exit_file="e1")
        self.assertEqual((s["lead_usd"], s["over"]), (3.5, True))
        self.assertIsNone(lead_cost_cap.spend(
            self.conn(), "demo", "api", dict(st, budget=None)))


def lc_spend():
    from pmtool import db, lead_cost_cap
    conn = db.connect()
    try:
        return lead_cost_cap.spend(conn, "demo", "api")
    finally:
        conn.close()
