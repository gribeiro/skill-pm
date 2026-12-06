"""Fake ``claude`` and ``codex`` runners and a saved job fixture for the
Skill board run tests (tests/test_skill_runtime.py, test_skill_commands.py,
test_skill_needs.py).

No real agent is ever started: the runner is this small Python script,
named by ``PM_CLAUDE_BIN``/``PM_CODEX_BIN`` in the test's temp folder. It
answers ``codex login status`` from ``FAKE_LOGIN``, records what it was
given (argv, environment names, whether stdin held the brief), runs the
``pm`` commands listed in ``FAKE_PM`` (one JSON list per line) through the
``pm`` on PATH, and then acts per ``FAKE_MODE``. Every process it starts
ends by itself at a deadline.
"""

import json
import os
import signal
import subprocess
import sys
import time
from contextlib import closing
from unittest import mock

from pmtool import db, skill_runtime
from pmtool import squad_runtime as sr
from tests.test_cli import CLITestCase, git

FAKE = r'''#!%(python)s
import json, os, signal, subprocess, sys, time

if sys.argv[1:3] == ["login", "status"]:
    sys.exit(int(os.environ.get("FAKE_LOGIN", "0")))
codex = os.path.basename(sys.argv[0]).startswith("codex") or \
    (len(sys.argv) > 1 and sys.argv[1] == "exec")
brief = sys.stdin.read()
read_file = os.environ.get("FAKE_READ_FILE")
if read_file:
    root = next(json.loads(line.split(": ", 1)[1]) for line in brief.splitlines()
                if line.startswith("Project folder (absolute path): "))
    folder = os.path.dirname(os.path.join(root, read_file))
    if not codex:
        settings = json.loads(sys.argv[sys.argv.index("--settings") + 1])
        assert folder in settings["permissions"]["additionalDirectories"]
    with open(os.path.join(root, read_file)) as f:
        assert f.read() == "project input"
rec = os.environ.get("FAKE_RECORD")
if rec:
    with open(rec, "a") as f:
        f.write(json.dumps({
            "argv": sys.argv, "cwd": os.getcwd(), "pid": os.getpid(),
            "env": {k: os.environ.get(k) for k in (
                "PM_AGENT", "PM_SKILL_RUN", "PM_SKILL_SEGMENT", "HOME",
                "PM_DB", "PM_HOME", "ANTHROPIC_API_KEY", "OPENAI_API_KEY",
                "CODEX_API_KEY", "ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN",
                "CLAUDE_CODE_SESSION_ID", "PM_WORKER_TASK")},
            "token_len": len(os.environ.get("PM_SKILL_TOKEN", "")),
            "brief": brief}) + "\n")
mode = os.environ.get("FAKE_MODE", "done")
results = []
script = os.environ.get("FAKE_PM") or ""
if os.environ.get("PM_SKILL_SEGMENT") == "2" and "FAKE_PM2" in os.environ:
    script = os.environ["FAKE_PM2"]
for line in script.splitlines():
    if line.strip():
        p = subprocess.run(json.loads(line), stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, text=True, timeout=60)
        results.append({"argv": json.loads(line), "rc": p.returncode,
                        "out": p.stdout, "err": p.stderr[-2000:]})
out_file = os.environ.get("FAKE_OUT")
if out_file:
    with open(out_file, "a") as f:
        for r in results:
            f.write(json.dumps(r) + "\n")


def emit(ev):
    sys.stdout.write(json.dumps(ev) + "\n")
    sys.stdout.flush()


cost = float(os.environ.get("FAKE_COST", "0.0123"))
if codex:
    emit({"type": "thread.started", "thread_id": "t1"})
    usage = {"input_tokens": 1000, "cached_input_tokens": 400,
             "output_tokens": 50}
else:
    emit({"type": "system", "subtype": "init", "session_id": "s1"})
    usage = {"input_tokens": 100, "cache_read_input_tokens": 800,
             "cache_creation_input_tokens": 50, "output_tokens": 20}


def finish(ok=True, sub="success"):
    if codex:
        emit({"type": "turn.completed", "usage": usage})
    else:
        emit({"type": "result", "subtype": sub, "is_error": not ok,
              "num_turns": 2, "total_cost_usd": cost, "usage": usage,
              "terminal_reason": "completed" if ok else "budget_exhausted"})


if mode == "done":
    finish()
    sys.exit(0)
if mode == "fail":
    sys.stderr.write("fatal: the fake runner failed on purpose\n")
    sys.exit(3)
if mode == "budget_exit":
    finish(False, "error_max_budget_usd")
    sys.exit(1)
if mode == "turns":  # codex: one turn per second until stopped
    for _ in range(600):
        emit({"type": "turn.completed", "usage": usage})
        time.sleep(0.2)
    sys.exit(0)
if mode in ("long_output", "heavy_output"):
    # Stream JSON text in chunks so the fake does not need a big buffer.
    for size in (20 << 10, 4 << 20, 65 << 20 if mode == "heavy_output" else 0):
        if not size:
            continue
        sys.stdout.write('{"type":"item.completed","item":{"aggregated_output":"')
        block = "x" * 4096
        full, tail = divmod(size, len(block))
        for _ in range(full):
            sys.stdout.write(block)
        sys.stdout.write(block[:tail] + '"}}\n')
    # This usage-shaped suffix starts at a chunk boundary, but is still
    # on the preceding oversized line and must not count.
    sys.stdout.write("x" * ((16 << 10) + 1))
    emit({"type": "turn.completed", "usage": usage})
    finish()
    # Also hit EOF in the middle of an oversized, unterminated line.
    sys.stdout.write("x" * (20 << 10))
    sys.exit(0)
if mode == "stubborn":
    # Ignores the first SIGTERM and starts a child that ignores it too.
    hits = []
    signal.signal(signal.SIGTERM, lambda s, f: hits.append(s))
    child = subprocess.Popen([sys.executable, "-c",
        "import signal, time\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "time.sleep(120)\n"])
    pidf = os.environ.get("FAKE_PIDS")
    if pidf:
        with open(pidf, "w") as f:
            f.write("%%d %%d\n" %% (os.getpid(), child.pid))
    emit({"type": "assistant", "message": {"content": []}})
    end = time.monotonic() + 120
    while time.monotonic() < end:
        time.sleep(0.1)
    sys.exit(0)
if mode == "sleep":
    pidf = os.environ.get("FAKE_PIDS")
    if pidf:
        with open(pidf, "w") as f:
            f.write("%%d\n" %% os.getpid())
    end = time.monotonic() + 120
    while time.monotonic() < end:
        time.sleep(0.1)
    sys.exit(0)
sys.exit(0)
'''


class SkillRunCase(CLITestCase):
    """A git repository registered as project ``demo``, a fake ``claude``
    and ``codex``, two models (``fc`` on the claude runner, ``fx`` on
    codex) and helpers to add a saved job, run it and wait for it."""

    MODEL = "fc"

    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        bindir = os.path.join(self.tmp, "bin")
        os.makedirs(bindir)
        for name in ("claude", "codex"):
            path = os.path.join(bindir, "fake-" + name)
            with open(path, "w") as f:
                f.write(FAKE % {"python": sys.executable})
            os.chmod(path, 0o755)
        self.claude = os.path.join(bindir, "fake-claude")
        self.codex = os.path.join(bindir, "fake-codex")
        self.record = os.path.join(self.tmp, "record.jsonl")
        self.outs = os.path.join(self.tmp, "outs.jsonl")
        self.pidfile = os.path.join(self.tmp, "pids.txt")
        env = mock.patch.dict(os.environ, {
            "HOME": self.home, "PM_HOME": os.path.join(self.tmp, "state"),
            "PM_CLAUDE_BIN": self.claude, "PM_CODEX_BIN": self.codex,
            "FAKE_RECORD": self.record, "FAKE_OUT": self.outs,
            "FAKE_PIDS": self.pidfile, "FAKE_MODE": "done", "FAKE_PM": "",
            "FAKE_LOGIN": "0",
            "PM_HOSTS": "0", "PM_INSIGHTS_AUTO": "0"})
        env.start()
        self.addCleanup(env.stop)
        for name in ("PM_AGENT", "CLAUDECODE", "CODEX_THREAD_ID",
                     "ANTIGRAVITY_AGENT", "PM_SKILL_RUN", "PM_SKILL_SEGMENT",
                     "PM_SKILL_TOKEN", "PM_WORKER_TASK", "PM_REQUEST",
                     "PM_ALLOW_REAL_AGENT", "CLAUDE_CODE_SESSION_ID",
                     "FAKE_PM2", "FAKE_READ_FILE"):
            os.environ.pop(name, None)
        self.addCleanup(self._kill_all)
        self.repo = os.path.join(self.tmp, "demo")
        os.makedirs(self.repo)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "pm.project", "demo")
        with open(os.path.join(self.repo, "README"), "w") as f:
            f.write("demo\n")
        git(self.repo, "add", "README")
        git(self.repo, "-c", "user.name=t", "-c", "user.email=t@e",
            "commit", "-q", "-m", "init")
        self.P = ("-p", "demo", "--repo", self.repo)
        self.ok(*self.P, "project", "set", "--base", "main")
        self.ok(*self.P, "model", "add", "fc", "--provider", "anthropic",
                "--model-id", "fake-claude-model", "--runner", "claude")
        self.ok(*self.P, "model", "add", "fx", "--provider", "openai",
                "--model-id", "fake-codex-model", "--runner", "codex")
        self.conn = db.connect()
        self.addCleanup(self.conn.close)

    # ------------------------------------------------------------ helpers

    def _kill_all(self):
        """Nothing a test started may outlive it."""
        rows = []
        try:
            with closing(db.connect()) as conn:
                rows = conn.execute("SELECT runtime_json FROM skill_runs") \
                    .fetchall()
        except Exception:  # noqa: BLE001 - best effort
            pass
        for (raw,) in rows:
            pid = (json.loads(raw or "{}") or {}).get("wrapper_pid")
            # A test may record its own pid as a stand-in wrapper: never
            # signal this process's own group (it holds the test runner).
            if pid and not self._own_group(pid):
                try:
                    os.killpg(pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError, OSError):
                    pass
        for pid in list(sr._CHILDREN):
            proc = sr._CHILDREN.pop(pid)
            if not self._own_group(pid):
                try:
                    os.killpg(pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError, OSError):
                    pass
            try:
                proc.wait(timeout=10)
            except Exception:  # noqa: BLE001
                pass
        try:
            with open(self.pidfile) as f:
                for p in f.read().split():
                    try:
                        os.kill(int(p), signal.SIGKILL)
                    except (ProcessLookupError, ValueError, OSError):
                        pass
        except OSError:
            pass
        # The wrapper's watchdog and finalizer run outside the group: give
        # them a moment to finish, then end whatever still names this
        # test's folder.
        deadline = time.monotonic() + 15
        while True:
            left = self.leftovers()
            if not left or time.monotonic() >= deadline:
                break
            time.sleep(0.1)
        for pid in left:
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, OSError):
                pass

    @staticmethod
    def _own_group(pid):
        group = os.getpgrp()
        if pid == group or pid == os.getpid():
            return True
        try:
            return os.getpgid(pid) == group
        except OSError:
            return False

    def leftovers(self):
        """Pids of live processes whose command line names this test's
        temp folder (wrappers, watchdogs, finalizers, fake runners)."""
        out = subprocess.run(["ps", "-Ao", "pid=,stat=,command="],
                             stdout=subprocess.PIPE, text=True).stdout
        pids = []
        for line in out.splitlines():
            bits = line.split(None, 2)
            if len(bits) == 3 and self.tmp in bits[2] and \
                    not bits[1].startswith("Z") and \
                    int(bits[0]) != os.getpid():
                pids.append(int(bits[0]))
        return pids

    def pj(self, *argv):
        return self.j(*self.P, *argv)

    def pfail(self, *argv):
        return self.pm_fail(*self.P, *argv)

    def add_job(self, slug="weekly", commands=("skill done",),
                model="default", **extra):
        body = dict({"slug": slug, "title": "Weekly %s" % slug,
                     "instructions": "Do the weekly thing.",
                     "commands": list(commands),
                     "model": self.MODEL if model == "default" else model},
                    **extra)
        path = os.path.join(self.tmp, "job-%s.json" % slug)
        with open(path, "w") as f:
            json.dump(body, f)
        return self.pj("skill", "add", "--file", path)["job"]

    def pm_lines(self, *commands, segment=1):
        os.environ["FAKE_PM" if segment == 1 else "FAKE_PM2"] = "\n".join(
            json.dumps(["pm"] + list(c)) for c in commands)

    def start(self, slug="weekly", revision=None):
        if revision is None:
            revision = self.pj("skill", "show", slug)["job"]["revision"]
        return self.pj("skill", "run", slug, "--revision",
                       str(revision))["run"]

    def run_row(self, run_id):
        return self.conn.execute("SELECT * FROM skill_runs WHERE id = ?",
                                 (run_id,)).fetchone()

    def result(self, run_id):
        return self.pj("skill", "result", str(run_id))["run"]

    def wait_state(self, run_id, states, timeout=30):
        """Poll the run through ``pm skill result`` (which settles)."""
        if isinstance(states, str):
            states = (states,)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            run = self.result(run_id)
            if run["state"] in states:
                return run
            time.sleep(0.1)
        raise AssertionError("run %s stayed %s (wanted %s)" % (
            run_id, self.result(run_id)["state"], states))

    def wait_db_state(self, run_id, states, timeout=30):
        """Wait without settling: what the wrapper's finalizer did."""
        if isinstance(states, str):
            states = (states,)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with closing(db.connect()) as conn:
                row = conn.execute("SELECT state FROM skill_runs WHERE"
                                   " id = ?", (run_id,)).fetchone()
            if row and row[0] in states:
                return row[0]
            time.sleep(0.1)
        raise AssertionError("run %s never reached %s" % (run_id, states))

    def records(self):
        try:
            with open(self.record) as f:
                return [json.loads(x) for x in f if x.strip()]
        except OSError:
            return []

    def pm_results(self):
        try:
            with open(self.outs) as f:
                return [json.loads(x) for x in f if x.strip()]
        except OSError:
            return []

    def wait_file(self, path, timeout=20):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if os.path.exists(path) and os.path.getsize(path):
                return
            time.sleep(0.05)
        raise AssertionError("no %s" % path)

    def events(self, kind=None):
        rows = self.conn.execute(
            "SELECT id, kind, data FROM events WHERE project = 'demo'"
            " ORDER BY id").fetchall()
        return [(i, k, json.loads(d or "{}")) for i, k, d in rows
                if kind is None or k == kind]

    def alive(self, pid):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        # A zombie counts as gone.
        out = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)],
                             stdout=subprocess.PIPE, text=True).stdout
        return bool(out.strip()) and not out.strip().startswith("Z")

    def wrapper_pid(self, run_id):
        return skill_runtime.runtime(self.run_row(run_id))["wrapper_pid"]
