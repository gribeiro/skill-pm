#!/usr/bin/env python3
"""Run every Chrome test class of the product suite, one at a time.

Usage:
  scripts/browser_sweep.py                  # every class, 3 at a time, then a summary
  scripts/browser_sweep.py --jobs 1         # one class at a time (one Chrome at a time)
  scripts/browser_sweep.py --list           # the classes it would run
  scripts/browser_sweep.py --only board     # classes whose name has "board"
  scripts/browser_sweep.py --only 'test_kb_*.*InChrome'   # a glob
  scripts/browser_sweep.py --resume         # skip what passed last time
  scripts/browser_sweep.py --json           # the summary as JSON

scripts/check.sh never sets PM_BROWSER_TESTS, so the Chrome classes (layout
sweeps, the header, dialogs driven with real keys) only run when someone
asks. This runs each of them in its own ``scripts/run_tests.py
module.Class`` call with PM_BROWSER_TESTS=1, ``--jobs`` at a time (default:
a third of the cores, at most 3; each job has its own temp home, so its own
Chromes, board servers and database; the longest classes start first, by
the seconds the state file remembers), and retries a failed class once,
alone, after the others, the same way as its first run (no screenshots):
"flaky" means it then passed, so the same test failed and passed under
the same conditions (listed, but the exit code stays 0). A class that
fails twice fails the sweep (exit 1), and then gets a screenshot run: once
more, alone, with screenshots kept (PM_SHOTS_DIR). That run never changes
the verdict, since saving screenshots adds pauses: when it fails its
screenshots and output are kept and listed; when it passes the summary
says "fails without screenshots, passes with them: a timing problem in
the test" (a test that does not wait for what it checks). Not run after
a retry that timed out. ``--jobs 1`` runs the classes one after another
and retries a failure right away. A class still running after
``--timeout`` seconds is
stopped with its Chrome and fails with the test line it was waiting in
(run_tests.py has it print its tracebacks first). Anything a class leaves
running inside its job's temp folder is stopped and reported. The summary
lists the classes in name order whatever the jobs, the slowest ten with
their page loads, and ends with the same last line as ever.

Discovery imports every tests/test*.py (not tests/qa) twice in a child
process, once without PM_BROWSER_TESTS and once with it set to 1: a class
is a Chrome class when it has tests and only exists, or is only run, with
the variable set (so classes under an ``if os.environ...`` block and
subclasses of gated base classes are found; a base class with no tests of
its own is not listed). A class imported into another module is listed
once, under the module that defines it.

Everything runs with a temp HOME, PM_HOME and PM_DB of the sweep's own
(and PM_CHROME_ROOT, so every Chrome it starts has its profile there); it
refuses to start when it can't make them or when they would be inside your
real home or a pm home (pmtool/install_guard.py), one set per job. On exit,
on Ctrl-C and on SIGTERM it stops every running test process, every Chrome
whose profile is under a job's folder and anything else running in it,
then removes the temp folders.

The state file (``--state``, default ``pm-browser-sweep-<hash>.json`` in
the system temp folder, never in the repo) records each class's result as
it finishes; ``--resume`` skips the classes it says passed.

Standard library only.
"""

import argparse
import contextlib
import fnmatch
import hashlib
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"
RUN_TESTS = ROOT / "scripts" / "run_tests.py"
# Seconds a class may take (--timeout): run_tests.py stops it then
# (PM_TEST_UNIT_TIMEOUT), printing where it waited; 900 is its own default.
CLASS_TIMEOUT = 900
# --jobs by default: a third of the cores, at most this many (Chrome under
# load is what makes the browser tests flaky; the machine is shared).
DEFAULT_JOBS_CAP = 3
SLOWEST = 10
SUMMARY_RE = re.compile(r"^Ran (\d+) tests in .*: (OK|FAILED)(?: \((.*)\))?$")
TIMEOUT_RE = re.compile(r"\[(run_tests|browser_sweep)\] timed out after (\d+)s")

PASS, FAIL, FLAKY, SKIPPED, EARLIER = (
    "pass", "fail", "flaky", "skipped", "passed earlier")
NOT_RUN = "not run"   # the screenshot step, after a retry that timed out
# A class that fails twice without screenshots and passes with them.
TIMING = ("fails without screenshots, passes with them: a timing problem "
          "in the test (saving screenshots adds pauses)")


_LOAD_LOCK = threading.Lock()   # jobs' threads load these at once


def _load(name, path):
    with _LOAD_LOCK:
        mod = sys.modules.get(name)
        if mod is None:
            spec = importlib.util.spec_from_file_location(name, path)
            mod = importlib.util.module_from_spec(spec)
            sys.modules[name] = mod
            spec.loader.exec_module(mod)
    return mod


def run_tests_mod():
    return _load("pm_run_tests", RUN_TESTS)


def chrome_procs():
    return _load("pm_chrome_procs", ROOT / "scripts" / "chrome_procs.py")


# --- discovery ---------------------------------------------------------------

def _skip_of(obj):
    return (getattr(obj, "__unittest_skip_why__", "<skip>")
            if getattr(obj, "__unittest_skip__", False) else None)


def inventory(tests_dir):
    """In this process: {"module.Class": {"tests": [...], "skip": why or
    None, "methods": {test: why or None}}} for every TestCase class with
    tests defined in a tests_dir/test*.py module, as the current
    environment imports it."""
    for p in (str(ROOT), str(tests_dir)):
        if p not in sys.path:
            sys.path.insert(0, p)
    loader = unittest.TestLoader()
    out = {}
    for path in sorted(Path(tests_dir).glob("test*.py")):
        mod_name = path.stem
        try:
            mod = importlib.import_module(mod_name)
        except Exception as e:
            out[mod_name] = {"error": f"{type(e).__name__}: {e}"}
            continue
        for name in dir(mod):
            obj = getattr(mod, name)
            if not (isinstance(obj, type) and issubclass(obj, unittest.TestCase)):
                continue
            if obj.__module__ not in (mod_name, f"tests.{mod_name}"):
                continue   # imported from another module: listed there
            tests = list(loader.getTestCaseNames(obj))
            if not tests:
                continue   # a base class with no tests of its own
            out[f"{mod_name}.{name}"] = {
                "tests": tests, "skip": _skip_of(obj),
                "methods": {t: _skip_of(getattr(obj, t)) for t in tests}}
    return out


def _inventory_in_child(tests_dir, env, browser):
    env = dict(env)
    env.pop("PM_BROWSER_TESTS", None)
    if browser:
        env["PM_BROWSER_TESTS"] = "1"
    proc = subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), "--inventory",
         str(tests_dir)], env=env, cwd=env.get("HOME") or None,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        stdin=subprocess.DEVNULL, timeout=600)
    if proc.returncode != 0:
        raise RuntimeError("discovery failed:\n" + proc.stderr[-4000:])
    return json.loads(proc.stdout)


def gated(without, with_browser):
    """The Chrome classes: with tests when PM_BROWSER_TESTS=1, and absent
    or skipped differently (the class or one of its tests) without it."""
    out = []
    for name, info in with_browser.items():
        if "tests" not in info:
            continue
        before = without.get(name)
        if (before is None or "tests" not in before
                or before["skip"] != info["skip"]
                or before["methods"] != info["methods"]):
            out.append(name)
    return sorted(out)


def import_errors(*inventories):
    return sorted({n: i["error"] for inv in inventories
                   for n, i in inv.items() if "error" in i}.items())


def discover(env, tests_dir=TESTS):
    """(Chrome classes, [(module, import error)]) under ``tests_dir``,
    importing in child processes with ``env``."""
    a = _inventory_in_child(tests_dir, env, False)
    b = _inventory_in_child(tests_dir, env, True)
    return gated(a, b), import_errors(a, b)


def select(classes, patterns):
    """Classes matching any pattern: a glob (with * ? or [) or a
    substring of "module.Class"."""
    if not patterns:
        return list(classes)

    def hit(name, p):
        if any(c in p for c in "*?["):
            return fnmatch.fnmatchcase(name, p)
        return p in name
    return [c for c in classes if any(hit(c, p) for p in patterns)]


# --- the temp environment ----------------------------------------------------

def _under(path, folder):
    path, folder = os.path.realpath(path), os.path.realpath(folder)
    if sys.platform == "darwin":
        path, folder = path.lower(), folder.lower()
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def env_problem(env, caller_env):
    """Why ``env`` (the sweep's) is not safe to run with, or None: HOME,
    PM_HOME, PM_DB and PM_CHROME_ROOT must be absolute, exist (PM_DB's
    folder), and lie outside the caller's home folders and every real pm
    home (pmtool/install_guard.py's ``real_homes`` and ``home_problem``)."""
    sys.path.insert(0, str(ROOT))
    try:
        from pmtool import install_guard
    finally:
        sys.path.remove(str(ROOT))
    keys = ("HOME", "PM_HOME", "PM_DB", "PM_CHROME_ROOT", "TMPDIR")
    for k in keys:
        v = env.get(k)
        if not v or not os.path.isabs(v):
            return f"{k} is not set to an absolute temp path"
        if not os.path.isdir(v if k != "PM_DB" else os.path.dirname(v)):
            return f"{k}={v}: its folder does not exist"
    homes = [h for h, _ in install_guard.real_homes(caller_env)]
    try:
        users = install_guard._user_homes(caller_env)
    except Exception:
        users = []
    for k in keys:
        v = env[k]
        for h in users + homes:
            if h and _under(v, h):
                return f"{k}={v} is inside your home or pm home {h}"
        why = (install_guard.home_problem(v, caller_env)
               or install_guard.home_problem(v, env))
        if why:
            return why
    why = install_guard.problem(env["PM_DB"], env)
    return why


def make_env(caller_env):
    """(env, temp folder): the caller's environment with a fresh temp HOME,
    PM_HOME, PM_DB, PM_CHROME_ROOT, TMPDIR and PM_BROWSER_TESTS=1. Raises
    SystemExit when it is not safe (:func:`env_problem`)."""
    base = (caller_env.get("TMPDIR") or tempfile.gettempdir()).rstrip("/") or "/tmp"
    tmp = tempfile.mkdtemp(prefix="pm-sweep.", dir=base)
    home = os.path.join(tmp, "home")
    pm_home = os.path.join(home, "pmhome")
    chrome = os.path.join(tmp, "chrome")
    tmpdir = os.path.join(tmp, "tmp")
    for d in (pm_home, chrome, tmpdir):
        os.makedirs(d)
    env = dict(caller_env)
    env.update(HOME=home, PM_HOME=pm_home, PM_DB=os.path.join(pm_home, "pm.db"),
               PM_CHROME_ROOT=chrome, TMPDIR=tmpdir, PM_BROWSER_TESTS="1")
    why = env_problem(env, caller_env)
    if why:
        shutil.rmtree(tmp, ignore_errors=True)
        raise SystemExit(f"browser_sweep: refusing to run: {why}")
    return env, tmp


# --- running -----------------------------------------------------------------

class Interrupted(Exception):
    """The sweep is stopping (Ctrl-C, SIGTERM): no more classes start."""


class Runner:
    """Runs one class per ``scripts/run_tests.py`` call with the temp
    environment ``env`` (one per job: nothing is shared between jobs);
    remembers the running process so :meth:`stop` can end it (and its
    Chromes). After a call, :attr:`counts` holds the Chrome launches and
    page loads it made and :attr:`left` the processes it left behind."""

    def __init__(self, env, timeout=CLASS_TIMEOUT, shots_dir=None):
        self.env = env
        self.timeout = timeout
        self.shots_dir = shots_dir
        self.proc = None
        self.stopped = False
        self.counts = {"launch": 0, "load": 0}
        self.left = 0
        self.shots = None
        self._lock = threading.Lock()

    def with_shots(self, name):
        """Run ``name`` once more (alone), keeping the screenshots its tests
        take (PM_SHOTS_DIR) in a folder of its own under shots_dir: the
        sweep's screenshot step, never its retry (saving screenshots adds
        pauses, which can hide a timing problem in a test)."""
        return self(name, keep_shots=True)

    def __call__(self, name, keep_shots=False):
        """(return code, output) of running test class ``name``."""
        counts_file = os.path.join(self.env["TMPDIR"], "counts.txt")
        with contextlib.suppress(OSError):
            os.unlink(counts_file)
        self.counts = {"launch": 0, "load": 0}
        self.left = 0
        self.shots = None
        env = dict(self.env, PM_SWEEP_COUNTS=counts_file,
                   PM_TEST_UNIT_TIMEOUT=str(self.timeout))
        if keep_shots and self.shots_dir:
            self.shots = os.path.join(self.shots_dir, name)
            shutil.rmtree(self.shots, ignore_errors=True)
            os.makedirs(self.shots, exist_ok=True)
            env["PM_SHOTS_DIR"] = self.shots
        with self._lock:
            if self.stopped:
                raise Interrupted
            self.proc = subprocess.Popen(
                [sys.executable, str(RUN_TESTS), name], cwd=str(ROOT),
                env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL, text=True, errors="replace",
                start_new_session=True)
        # run_tests.py stops the class at self.timeout itself (printing
        # where it waited); this is the backstop if that does not happen.
        backstop = max(self.timeout, run_tests_mod().PER_MODULE_TIMEOUT) + 60
        try:
            out, _ = self.proc.communicate(timeout=backstop)
            rc = self.proc.returncode
        except subprocess.TimeoutExpired:
            self.stop()
            out, _ = self.proc.communicate()
            out = (out or "") + f"\n[browser_sweep] timed out after {backstop}s"
            rc = -1
        except BaseException:   # Ctrl-C, SIGTERM: end the test process first
            self.stop()
            raise
        finally:
            self.proc = None
            stop_chromes(self.env)
            self.left = len(stop_leftovers(self.env))
            self.counts = read_counts(counts_file)
        return rc, out or ""

    def stop(self):
        """End the running class (its process group), and start no more."""
        with self._lock:
            self.stopped = True
            proc = self.proc
        if proc is None or proc.poll() is not None:
            return
        for sig, wait in ((signal.SIGTERM, 5), (signal.SIGKILL, 5)):
            try:
                os.killpg(proc.pid, sig)
            except OSError:
                return
            try:
                proc.wait(wait)
                return
            except subprocess.TimeoutExpired:
                continue


def read_counts(path):
    """{"launch": n, "load": n} from a PM_SWEEP_COUNTS file
    (scripts/board_shots.py writes one line per event)."""
    out = {"launch": 0, "load": 0}
    try:
        with open(path) as f:
            for line in f:
                if line.strip() in out:
                    out[line.strip()] += 1
    except OSError:
        pass
    return out


def stop_chromes(env):
    """Stop every Chrome with a profile under the sweep's PM_CHROME_ROOT
    (matched by profile path, never by name) and remove the profiles."""
    root = env.get("PM_CHROME_ROOT")
    if not root or not os.path.isdir(root):
        return 0
    cp = chrome_procs()
    n = 0
    # A Chrome whose profile is anywhere in the sweep's temp folder (a test
    # may pick its own root inside its TMPDIR, which is under it too).
    top = os.path.dirname(root.rstrip(os.sep))
    try:
        for pid, cmd in cp.processes():
            if pid != os.getpid() and ("--user-data-dir=" + top + os.sep) in cmd:
                cp._signal(pid, signal.SIGKILL)
                n += 1
    except Exception:
        pass
    for entry in os.listdir(root):
        path = os.path.join(root, entry)
        if os.path.isdir(path) and entry.startswith(cp.PREFIX):
            try:
                # Removed once ps shows nothing uses it (kept on no answer).
                n += len(cp.stop_and_remove(path)[0] or ())
            except Exception:
                pass
    return n


def _cwds():
    """{pid: cwd} of this user's processes (lsof), {} if it can't tell."""
    try:
        out = subprocess.run(["lsof", "-a", "-d", "cwd", "-u", str(os.getuid()),
                              "-Fpn"], capture_output=True, text=True,
                             timeout=30, stdin=subprocess.DEVNULL).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    cwds, pid = {}, None
    for line in out.splitlines():
        if line.startswith("p") and line[1:].isdigit():
            pid = int(line[1:])
        elif line.startswith("n") and pid is not None:
            cwds[pid] = line[1:]
    return cwds


def leftovers(env, procs=None, cwds=None):
    """[(pid, command)] of processes still running inside a job's temp
    folder (the parent of its PM_CHROME_ROOT): its path in their command
    line or their working directory. Matched by that path, never by
    name; this process is never listed."""
    root = env.get("PM_CHROME_ROOT")
    if not root:
        return []
    top = os.path.dirname(root.rstrip(os.sep))
    tops = {top + os.sep, os.path.realpath(top) + os.sep}
    procs = chrome_procs().processes() if procs is None else procs
    cwds = _cwds() if cwds is None else cwds
    me = os.getpid()
    out = []
    for pid, cmd in procs:
        if pid == me:
            continue
        cwd = cwds.get(pid, "")
        if any(t in cmd for t in tops) or any(
                (cwd + os.sep).startswith(t) for t in tops):
            out.append((pid, cmd))
    return out


def stop_leftovers(env):
    """SIGTERM, then SIGKILL, every process :func:`leftovers` lists; their
    [(pid, command)]. Only called when no class of that job runs."""
    found = leftovers(env)
    if not found:
        return []
    cp = chrome_procs()
    for pid, _ in found:
        cp._signal(pid, signal.SIGTERM)
    end = time.monotonic() + 3
    while time.monotonic() < end and any(cp.pid_alive(p) for p, _ in found):
        time.sleep(0.1)
    still = {p for p, _ in leftovers(env)}
    for pid, _ in found:
        if pid in still:
            cp._signal(pid, signal.SIGKILL)
    return found


def parse(rc, output):
    """(status, tests run, first failing line) of one run_tests.py call."""
    run = skipped = 0
    for line in reversed(output.splitlines()):
        m = SUMMARY_RE.match(line.strip())
        if m:
            run = int(m.group(1))
            s = re.search(r"skipped=(\d+)", m.group(3) or "")
            skipped = int(s.group(1)) if s else 0
            break
    if rc == 0 and run > 0:
        return (SKIPPED if skipped >= run else PASS), run, ""
    hung = TIMEOUT_RE.search(output)
    if hung:
        return FAIL, run, (f"timed out after {hung.group(2)}s"
                           + (f", waiting in {where_waiting(output)}"
                              if where_waiting(output) else ""))[:300]
    return FAIL, run, first_failure(output)


def where_waiting(output):
    """Where a class that timed out was waiting, from the tracebacks
    run_tests.py has its child print first (faulthandler): "<test file>:
    <line> in <function>: <source line>" of the test (or setUp/tearDown)
    method the thread running the test is in, and that thread's innermost
    frame (a helper's wait, a CDP read, a sleep). "" if none."""
    blocks, cur = [], None
    for line in output.splitlines():
        if re.match(r"^(Current thread|Thread) 0x[0-9a-f]+", line):
            cur = []
            blocks.append(cur)
            continue
        m = re.match(r'^\s+File "([^"]+)", line (\d+) in (\S+)', line)
        if m and cur is not None:
            cur.append((m.group(1), int(m.group(2)), m.group(3)))
        elif cur is not None and line.strip():
            cur = None
    tests_dir = str(TESTS) + os.sep
    for frames in blocks:   # most recent call first
        mine = [f for f in frames if f[0].startswith(tests_dir)
                and os.path.basename(f[0]).startswith("test")]
        if not mine:
            continue
        # The test (or fixture) method, and the helper it was in.
        top = next((f for f in mine if f[2].startswith(("test", "setUp", "tearDown"))),
                   mine[-1])
        path, line, func = top
        text = ""
        with contextlib.suppress(OSError, IndexError):
            text = Path(path).read_text(errors="replace").splitlines()[line - 1].strip()
        where = f"{os.path.relpath(path, ROOT)}:{line} in {func}"
        if text:
            where += f": {text}"
        inner = frames[0]
        if inner != top:
            where += f" (innermost: {os.path.basename(inner[0])}:{inner[1]} in {inner[2]})"
        return where
    return ""


def first_failure(output):
    """"<test id>: <its error line>" (run_tests.error_line) of the first
    FAIL/ERROR block run_tests.py printed, else the output's last line."""
    lines = output.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"^(FAIL|ERROR): (\S+)", line)
        if m:
            body = []
            for l in lines[i + 2:]:
                if l.startswith("=" * 20) or l.startswith("-" * 70):
                    break
                body.append(l)
            return f"{m.group(2)}: {run_tests_mod().error_line(chr(10).join(body))}"
    tail = [l for l in lines if l.strip()]
    return tail[-1].strip()[:200] if tail else "no output"


def _result(name, status, seconds, run, first, runner):
    used = dict(getattr(runner, "counts", None) or {})
    res = {"class": name, "status": status, "seconds": round(seconds, 1),
           "tests": run, "first_failure": first,
           "launches": used.get("launch", 0), "loads": used.get("load", 0)}
    if getattr(runner, "left", 0):
        res["left_behind"] = runner.left
    return res


def _add_left(res, runner):
    if getattr(runner, "left", 0):
        res["left_behind"] = res.get("left_behind", 0) + runner.left


def _retry(res, runner, name):
    """Run a failed class again, the same way as the first run (no
    screenshots), and fold the outcome into ``res`` (the first run's
    result): flaky if it now passes, else it stays a failure. True when
    it passed."""
    out = runner(name)
    _add_left(res, runner)
    status2, run2, retry = parse(*out)
    if status2 in (PASS, SKIPPED):
        res["status"], res["tests"] = FLAKY, run2
        return True
    keep_log(res, runner, "retry", out)
    res["tests"] = run2 or res["tests"]
    res["retry_failure"] = retry
    return False


def shots_step(res, runner, name, log=None):
    """The screenshot step, for a class that failed twice without
    screenshots: run it once more, alone, with screenshots
    (:meth:`Runner.with_shots`), and keep them and its output when it
    fails. Its result never changes ``res["status"]`` (the verdict is the
    two runs without screenshots'); it is recorded as
    ``res["screenshot_run"]``: "pass" (a timing problem: :data:`TIMING`),
    "fail", or "not run" when the retry timed out. Nothing happens when the
    runner cannot keep screenshots."""
    take = getattr(runner, "with_shots", None)
    if take is None:
        return
    if (res.get("retry_failure") or "").startswith("timed out"):
        res["screenshot_run"] = NOT_RUN
        if log:
            log("    no screenshot run: the retry timed out")
        return
    if log:
        log(f"    screenshot run: {name} once more with screenshots "
            "(alone; does not change the result)")
    out = take(name)
    _add_left(res, runner)
    status3, _, third = parse(*out)
    shots = getattr(runner, "shots", None)
    files = []
    if status3 in (PASS, SKIPPED):
        res["screenshot_run"] = PASS
        if shots:   # a passing run's screenshots do not show the failure
            shutil.rmtree(shots, ignore_errors=True)
    else:
        res["screenshot_run"] = FAIL
        res["screenshot_failure"] = third
        keep_log(res, runner, "screenshots", out)
        files = sorted(str(p) for p in Path(shots).glob("*.png")) if shots else []
        if files:
            res["shots"] = files
        elif shots:
            shutil.rmtree(shots, ignore_errors=True)
    if log:
        log("    with screenshots: " + (
            f"passed: {TIMING}" if res["screenshot_run"] == PASS else
            "failed too" + (f", {len(files)} screenshot(s) kept" if files else "")))


def _after_first_failure(res, runner, name, log=None):
    """A first run failed: the retry, then (if it failed too) the
    screenshot step."""
    if not _retry(res, runner, name):
        if log:
            log(f"    retry failed too ({res['retry_failure']})")
        shots_step(res, runner, name, log)


def keep_log(res, runner, which, out):
    """Save a failed run's whole output next to the screenshots
    (``<shots_dir>/<class>.<which>.log``) and list it in ``res``."""
    folder = getattr(runner, "shots_dir", None)
    if not folder:
        return
    try:
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"{res['class']}.{which}.log")
        with open(path, "w", errors="replace") as f:
            f.write(out[1])
    except OSError:
        return
    res.setdefault("logs", []).append(path)


def sweep(classes, runner, state=None, skip=(), log=None, clock=time.monotonic):
    """Run each class with ``runner(name) -> (rc, output)``, one after
    another, retrying a failure once right away the same way, then (when
    the retry fails too) the screenshot step (:func:`shots_step`);
    [{"class", "status", "seconds", "tests", "first_failure",
    "retry_failure", "screenshot_run"}]. ``skip`` are classes reported as
    passed earlier; ``state(results)`` is called after each class. This is
    ``--jobs 1``."""
    results = []
    for i, name in enumerate(classes, 1):
        if name in skip:
            results.append({"class": name, "status": EARLIER, "seconds": 0.0,
                            "tests": 0, "first_failure": ""})
            continue
        if log:
            log(f"[{i}/{len(classes)}] {name} ...")
        t0 = clock()
        out = runner(name)
        status, run, first = parse(*out)
        res = _result(name, status, 0, run, first, runner)
        if status == FAIL:
            keep_log(res, runner, "first", out)
            if log:
                log(f"    failed ({first}); retrying once, the same way "
                    "(no screenshots)")
            _after_first_failure(res, runner, name, log)
        res["seconds"] = round(clock() - t0, 1)
        results.append(res)
        if log:
            log(f"    {res['status']} in {res['seconds']:.0f}s"
                + left_note(res))
        if state:
            state(results)
    return results


def left_note(res):
    n = res.get("left_behind")
    return f" (left {n} process{'es' if n != 1 else ''} behind: stopped)" if n else ""


def schedule(classes, known):
    """``classes`` in the order a parallel sweep starts them: the longest
    first by the seconds ``known`` remembers (one not known yet first of
    all, as it may be long), so a long class does not start last."""
    return sorted(classes, key=lambda c: (c in known, -known.get(c, 0.0), c))


def sweep_parallel(classes, runners, state=None, skip=(), log=None,
                   clock=time.monotonic, known=None, stop=None):
    """Run the classes on ``len(runners)`` jobs at once, each job a thread
    with its own runner (its own temp environment, so its own Chromes,
    servers and database), the longest first (:func:`schedule`); then
    retry each failure once, alone, one after another, on the first
    runner, the same way (a class that then passes is flaky), and give
    one that fails again its screenshot step there. The results are in
    ``classes`` order, as :func:`sweep`'s. ``stop`` (a threading.Event) is
    set on an interrupt: no class starts after it."""
    stop = stop or threading.Event()
    todo = schedule([c for c in classes if c not in skip], known or {})
    pending = list(todo)
    lock = threading.Lock()
    done = {}

    def finished():
        return [done[c] for c in classes if c in done]

    def work(runner, job):
        while not stop.is_set():
            with lock:
                if not pending:
                    return
                name = pending.pop(0)
            t0 = clock()
            try:
                out = runner(name)
            except Interrupted:
                return
            if stop.is_set():
                return   # stopped mid-class: not a result
            status, run, first = parse(*out)
            res = _result(name, status, clock() - t0, run, first, runner)
            if status == FAIL:
                keep_log(res, runner, "first", out)
            with lock:
                done[name] = res
                if log:
                    log(f"[{len(done)}/{len(todo)}] "
                        f"{name}: {status} in {res['seconds']:.0f}s (job {job})"
                        + (f": {first}" if status == FAIL else "")
                        + left_note(res))
                if state:
                    state(finished())

    threads = [threading.Thread(target=work, args=(r, i), daemon=True,
                                name=f"sweep-job-{i}")
               for i, r in enumerate(runners, 1)]
    for t in threads:
        t.start()
    try:
        while any(t.is_alive() for t in threads):
            for t in threads:
                t.join(0.2)
    except BaseException:
        stop.set()
        for r in runners:
            stop_runner(r)
        for t in threads:
            t.join(30)
        raise
    failed = [c for c in classes if c in done and done[c]["status"] == FAIL]
    if failed and log:
        log(f"retrying {len(failed)} failed class(es) once, each alone, "
            "the same way (no screenshots)")
    for name in failed:
        if stop.is_set():
            break
        res = done[name]
        if log:
            log(f"    retry {name} (alone)")
        t0 = clock()
        _after_first_failure(res, runners[0], name, log)
        res["seconds"] = round(res["seconds"] + clock() - t0, 1)
        if log:
            log(f"    {res['status']}" + left_note(res))
        if state:
            state(finished())
    return [done.get(c) or {"class": c, "status": EARLIER, "seconds": 0.0,
                            "tests": 0, "first_failure": ""}
            for c in classes if c in done or c in skip]


def stop_runner(runner):
    stop = getattr(runner, "stop", None)
    if stop:
        stop()


def exit_code(results):
    """1 when a class failed (twice without screenshots, whatever its
    screenshot run did), else 0: flaky alone passes."""
    return 1 if any(r["status"] == FAIL for r in results) else 0


def counts(results):
    out = {}
    for r in results:
        out[r["status"]] = out.get(r["status"], 0) + 1
    return out


def summary(results, wall, jobs=1, slowest=SLOWEST):
    """The summary table, failures and flaky classes, the slowest classes,
    and the last line (whose form scripts and the sprint-close convention
    read), as text."""
    width = max([len(r["class"]) for r in results] + [5])
    lines = ["-" * 70, f"{'class':<{width}}  {'result':<14} {'seconds':>7}"]
    for r in results:
        lines.append(f"{r['class']:<{width}}  {r['status']:<14} "
                     f"{r['seconds']:>7.1f}"
                     + (f"  {r['first_failure']}" if r["first_failure"] else ""))
    c = counts(results)
    bad = [r for r in results if r["status"] in (FAIL, FLAKY)]
    if bad:
        lines.append("-" * 70)
        for r in bad:
            lines.append(f"{r['status'].upper()}: {r['class']}")
            lines.append(f"    {r['first_failure']}")
            if r["status"] == FLAKY:
                lines.append("    passed when run again the same way "
                             "(alone, no screenshots)")
            if r.get("retry_failure") and r["retry_failure"] != r["first_failure"]:
                lines.append(f"    retry: {r['retry_failure']}")
            shot_run = r.get("screenshot_run")
            if shot_run == PASS:
                lines.append(f"    {TIMING}")
            elif shot_run == FAIL:
                third = r.get("screenshot_failure") or ""
                lines.append("    with screenshots: failed too" + (
                    f": {third}" if third and third not in (
                        r["first_failure"], r.get("retry_failure")) else ""))
            elif shot_run == NOT_RUN:
                lines.append("    no screenshot run: the retry timed out")
            for p in r.get("shots") or ():
                lines.append(f"    screenshot: {p}")
            for p in r.get("logs") or ():
                lines.append(f"    output: {p}")
        lines.append("File each in triage (pm triage add ...).")
    ran = [r for r in results if r["status"] != EARLIER]
    left = [r for r in ran if r.get("left_behind")]
    if left:
        lines.append("-" * 70)
        for r in left:
            lines.append(f"LEFT BEHIND: {r['class']} left {r['left_behind']} "
                         "process(es) running after it ended (stopped)")
    if slowest and ran:
        lines.append("-" * 70)
        lines.append(f"slowest {min(slowest, len(ran))} classes "
                     f"({'serial' if jobs == 1 else f'{jobs} jobs'}; "
                     f"{sum(r.get('launches', 0) for r in ran)} Chrome launches, "
                     f"{sum(r.get('loads', 0) for r in ran)} page loads in all):")
        for r in sorted(ran, key=lambda r: -r["seconds"])[:slowest]:
            lines.append(f"  {r['seconds']:7.1f}s  {r['class']}  "
                         f"({r.get('loads', 0)} loads)")
    lines.append("-" * 70)
    timing = sum(1 for r in results if r["status"] == FAIL
                 and r.get("screenshot_run") == PASS)
    parts = [f"{c.get(k, 0)} {k}"
             + (f" ({timing} passing only with screenshots)"
                if k == FAIL and timing else "")
             for k in (PASS, FAIL, FLAKY, SKIPPED, EARLIER) if c.get(k)]
    lines.append(f"Browser sweep: {len(results)} classes in {wall / 60:.1f} min: "
                 + (", ".join(parts) or "nothing run")
                 + (": FAILED" if exit_code(results) else ": OK"))
    return "\n".join(lines)


# --- state file --------------------------------------------------------------

def default_state():
    h = hashlib.sha1(str(ROOT).encode()).hexdigest()[:10]
    return Path(tempfile.gettempdir()) / f"pm-browser-sweep-{h}.json"


def read_state(path):
    try:
        with open(path) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_state(path, data):
    fd, tmp = tempfile.mkstemp(prefix=".sweep-", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=1)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def passed_in(state):
    return {name for name, st in (state.get("results") or {}).items()
            if st in (PASS, FLAKY, EARLIER)}


# --- main --------------------------------------------------------------------

def default_jobs(cpus=None):
    """--jobs by default: a third of the cores, at least 1 and at most
    DEFAULT_JOBS_CAP (3 on a 10-core machine)."""
    cpus = cpus or os.cpu_count() or 1
    return max(1, min(DEFAULT_JOBS_CAP, cpus // 3))


def known_seconds(state):
    """{class: seconds} the state file remembers (for the order)."""
    out = state.get("seconds") or {}
    return {k: float(v) for k, v in out.items()
            if isinstance(v, (int, float))} if isinstance(out, dict) else {}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--only", action="append", metavar="PATTERN",
                    help="run only classes matching (a glob, or a substring of "
                         "module.Class); may be repeated")
    ap.add_argument("--resume", action="store_true",
                    help="skip the classes that passed in the last run")
    ap.add_argument("--state", metavar="FILE",
                    help="the state file (default: in the system temp folder)")
    ap.add_argument("-j", "--jobs", type=int, default=None, metavar="N",
                    help="classes run at once, each with its own Chrome, "
                         "server and temp home (default: a third of the "
                         f"cores, at most {DEFAULT_JOBS_CAP}: "
                         f"{default_jobs()} here); 1 runs them one after "
                         "another")
    ap.add_argument("--timeout", type=int, default=CLASS_TIMEOUT, metavar="S",
                    help="seconds a class may take before it is stopped, "
                         "with its Chrome, and fails (default %(default)s)")
    ap.add_argument("--list", action="store_true",
                    help="print the Chrome classes and exit")
    ap.add_argument("--json", action="store_true",
                    help="print the list or the summary as JSON")
    ap.add_argument("--inventory", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)

    if args.inventory:
        json.dump(inventory(args.inventory), sys.stdout)
        return 0
    jobs = default_jobs() if args.jobs is None else args.jobs
    if jobs < 1:
        ap.error("--jobs must be 1 or more")
    if args.timeout < 1:
        ap.error("--timeout must be 1 or more")

    state_path = Path(os.path.abspath(args.state)) if args.state else default_state()
    if _under(str(state_path), str(ROOT)):
        ap.error("--state must be outside the repo")
    shots_dir = str(state_path.with_suffix("")) + ".shots"

    # One temp environment per job (jobs share nothing): HOME, PM_HOME,
    # PM_DB, TMPDIR and PM_CHROME_ROOT of its own.
    envs = []
    try:
        for _ in range(1 if args.list else jobs):
            envs.append(make_env(dict(os.environ)))
    except BaseException:
        for _, tmp in envs:
            shutil.rmtree(tmp, ignore_errors=True)
        raise
    env = envs[0][0]
    runners = [Runner(e, timeout=args.timeout, shots_dir=shots_dir)
               for e, _ in envs]
    stop = threading.Event()
    results, latest = [], []
    t0 = time.monotonic()

    def on_term(signum, frame):
        raise KeyboardInterrupt

    old_term = signal.signal(signal.SIGTERM, on_term)
    interrupted = False
    try:
        classes, errors = discover(env)
        classes = select(classes, args.only)
        for mod, err in errors:
            print(f"browser_sweep: {mod} does not import: {err}", file=sys.stderr)
        if args.list:
            if args.json:
                json.dump(classes, sys.stdout, indent=1)
                print()
            else:
                print("\n".join(classes))
                print(f"{len(classes)} Chrome test classes", file=sys.stderr)
            return 1 if errors else 0
        prior = read_state(state_path)
        known = known_seconds(prior)
        if not args.resume:
            prior = {}
        skip = passed_in(prior) & set(classes)
        record = dict(prior.get("results") or {}) if args.resume else {}

        def save(done):
            latest[:] = done   # what an interrupt still reports
            for r in done:
                if r["status"] != EARLIER:
                    record[r["class"]] = r["status"]
                    if r["status"] in (PASS, SKIPPED, FLAKY):
                        known[r["class"]] = r["seconds"]
            write_state(state_path, {"root": str(ROOT), "results": record,
                                     "seconds": known,
                                     "updated": time.strftime("%Y-%m-%dT%H:%M:%S")})

        log = (lambda s: print(s, file=sys.stderr, flush=True))
        if jobs == 1:
            results = sweep(classes, runners[0], state=save, skip=skip, log=log)
        else:
            log(f"browser_sweep: {len(classes) - len(skip)} classes, "
                f"{jobs} at a time")
            results = sweep_parallel(classes, runners, state=save, skip=skip,
                                     log=log, known=known, stop=stop)
        # a module that does not import is a failure too
        for mod, err in errors:
            results.append({"class": mod, "status": FAIL, "seconds": 0.0,
                            "tests": 0, "first_failure": f"import: {err}"[:200]})
    except KeyboardInterrupt:
        interrupted = True
        results = list(latest)
        print("\nbrowser_sweep: interrupted; stopping the tests and Chrome",
              file=sys.stderr)
    finally:
        stop.set()
        for r in runners:
            r.stop()
        for e, tmp in envs:
            stop_chromes(e)
            stop_leftovers(e)
        signal.signal(signal.SIGTERM, old_term)
        for _, tmp in envs:
            shutil.rmtree(tmp, ignore_errors=True)
    wall = time.monotonic() - t0
    if args.json:
        json.dump({"classes": results, "counts": counts(results),
                   "minutes": round(wall / 60, 1), "jobs": jobs,
                   "launches": sum(r.get("launches", 0) for r in results),
                   "loads": sum(r.get("loads", 0) for r in results),
                   "interrupted": interrupted,
                   "state": str(state_path), "exit": 1 if interrupted
                   else exit_code(results)}, sys.stdout, indent=1)
        print()
    else:
        print(summary(results, wall, jobs))
        if interrupted:
            print("Interrupted: the classes above are all that ran.")
        print(f"state: {state_path} (--resume skips what passed)")
    if interrupted:
        return 130
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
