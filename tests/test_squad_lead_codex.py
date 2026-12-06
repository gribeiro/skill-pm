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
import sys
from unittest import mock

from pmtool import hosts, pm_gate, squad_lead_codex as lc, squad_runtime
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
    elif "sleep" in step:
        time.sleep(step["sleep"])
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
            if pid and wr.wrapper_alive(pid, unknown=False):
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
        self.assertIn("no cost or turn cap", h["limits"])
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
        d = json.loads(self.user("--json", "squad", "launch", "qa",
                                 "--goal", "Test the sprint", "--dry-run"))
        self.assertEqual((d["host"], d["model"]), ("codex", "sol"))
        self.assertEqual(d["budget"], 20)
        self.assertIn("Its budget of $20 is shown, not enforced", d["limits"])
