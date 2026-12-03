#!/usr/bin/env python3
"""Run the unittest suite in parallel across CPU cores (stdlib only).

Usage:
  scripts/run_tests.py                     # every tests/test_*.py, --jobs = core count
  scripts/run_tests.py --jobs 4            # at most 4 worker processes
  scripts/run_tests.py --serial            # one process, one after another
  scripts/run_tests.py --qa                # also the QA squad's tests/qa suites
  scripts/run_tests.py test_cli            # one module (or Class, or Class.test_name)
  scripts/run_tests.py test_cli.CLITest.test_version -v
  scripts/run_tests.py test_cli test_db --jobs 4   # their classes, 4 at a time
  scripts/run_tests.py --retry-failed 1   # rerun a failed class once, alone
  scripts/run_tests.py --flaky             # the tests that passed on a retry
  scripts/run_tests.py --list              # the test ids a full run runs

Each test class runs in its own child process with its own TMPDIR, PM_DB,
PM_HOME and working directory, so tests can't share temp paths, the
database or cwd. The slowest classes start first (times are remembered in
the system temp directory). Failures are printed in full with the test id;
the last line is the summary with the number of tests run. Named modules,
classes or tests run in one process writing straight to the terminal,
unless --jobs is given: then their classes are planned and run exactly as
a full run's (same leftover checks, output and exit codes), and the times
file is only read, as for every named run. Exits non-zero
on any failure, error or crashed worker, and when a test process leaves
a process running: a ``pm serve`` or anything else naming its temp folder
(tests/serve_procs.py), or a helper its watchdog had to stop
(scripts/proc_watch.py reports to ``$PM_TEST_LEFTOVERS``). Each child has
``PM_TEST_PID`` set to its own pid, which board servers and fake agents
watch to end with it.

Nothing it starts outlives it (check-sh-fork-server-ends-with-its-parent).
On TERM, INT or HUP, or when the process that started it is gone (its
parent pid changes), the runner stops every test process and the fork
server, says which work items were still running, and exits with 128 +
the signal number. Each test process holds the read end of a pipe whose
write end only its starter holds (the runner, or the fork server for a
forked one), runs in a process group of its own, and kills that group
the moment the pipe reads end of file: so even a SIGKILL of the runner
alone leaves nothing behind. The fork server stops its test processes
when its stdin (from the runner) closes or on TERM, INT or HUP.

With --retry-failed N, a work item that failed in the parallel pass runs
again on its own, up to N times. If a retry passes, the run still passes,
but the test is reported as FLAKY: a banner before the summary, "flaky=K"
in the summary line, and an entry in the flaky log next to the times file
(with a `pm triage add` line to file it). A test that fails every retry
fails the run as before, with the first failure's traceback.
"""

import argparse
import concurrent.futures as cf
import importlib
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

try:
    from scripts import check_machine
except ModuleNotFoundError:
    import check_machine

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"
TIMES = Path(tempfile.gettempdir()) / "claude-pm-test-times.json"
FLAKY_LOG = TIMES.with_name("claude-pm-flaky.log")
UNIT_TIMEOUT = 900
# A unit of several modules (``--serial`` runs every module in one unit,
# and named modules share one) gets this much per module on top: a loaded
# machine took more than 900 s for the whole serial suite.
PER_MODULE_TIMEOUT = 120


# A unit that is still running at its timeout is first sent this signal,
# on which the child prints every thread's traceback (faulthandler), so the
# report says where it was waiting; then it is killed.
DUMP_SIGNAL = getattr(signal, "SIGUSR1", None)
DUMP_WAIT = 5

# --- stopping: nothing the runner starts outlives it ------------------------

STOP_SIGNALS = tuple(getattr(signal, n) for n in ("SIGTERM", "SIGINT",
                                                    "SIGHUP")
                     if hasattr(signal, n))
# A test process's end of its lifeline pipe (an fd number); see
# _follow_lifeline().
LIFELINE_ENV = "PM_TEST_LIFELINE"
STOP_GRACE_S = 2.0       # TERM, then KILL after this long
PARENT_POLL_S = 0.5

_STOP = threading.Event()       # set once the run is being stopped
_STOP_WHY = []                  # why, when it isn't a signal of ours
_PROCS_LOCK = threading.Lock()
_SPAWNED = {}                   # pid -> (Popen, leads its own group)
_LIFELINE = []                  # [read fd, write fd] of the runner's pipe
_RUNNING = {}                   # label -> start (monotonic) of running items
_RUNNING_AT_STOP = []           # their labels when the stop began


class Interrupted(BaseException):
    """Raised in the runner's main thread by a stop signal."""

    def __init__(self, signum):
        super().__init__(signum)
        self.signum = signum


def _on_stop_signal(signum, frame):
    if _STOP.is_set():
        return   # already stopping
    _RUNNING_AT_STOP[:] = sorted(list(_RUNNING))   # no lock in a handler
    _STOP.set()
    raise Interrupted(signum)


def _watch_parent():
    """Stop the run (as on SIGHUP) when the process that started the
    runner is gone: its parent pid changes (to 1 or a subreaper)."""
    start = os.getppid()
    if start <= 1:
        return

    def loop():
        while not _STOP.is_set():
            time.sleep(PARENT_POLL_S)
            if os.getppid() != start:
                _STOP_WHY.append("the process that started it is gone")
                os.kill(os.getpid(), signal.SIGHUP)
                return
    threading.Thread(target=loop, daemon=True,
                     name="run_tests-parent").start()


def _lifeline_fd():
    """The read end of the runner's lifeline pipe, created on first use.
    Its write end stays in this process only (not inheritable), so a test
    process holding the read end sees end of file when the runner is gone,
    however it ended."""
    with _PROCS_LOCK:
        if not _LIFELINE:
            _LIFELINE.extend(os.pipe())
        return _LIFELINE[0]


def _signal_proc(pid, group, sig):
    try:
        if group:
            os.killpg(pid, sig)
        else:
            os.kill(pid, sig)
    except OSError:
        pass


def _kill_proc(proc, group):
    """Kill a spawned test process (its whole group when it leads one)."""
    _signal_proc(proc.pid, group, signal.SIGKILL)
    try:
        proc.wait(10)
    except subprocess.TimeoutExpired:
        pass


def _follow_lifeline():
    """In a test process: end it, with its process group when it leads one,
    as soon as its lifeline pipe (``$PM_TEST_LIFELINE``, from the runner or
    the fork server) reads end of file, i.e. its starter is gone. The
    variable is removed, so nothing the tests start sees it."""
    try:
        fd = int(os.environ.pop(LIFELINE_ENV, ""))
        os.set_inheritable(fd, False)
    except (ValueError, OSError):
        return

    def wait():
        try:
            while os.read(fd, 64):
                pass
        except OSError:
            return   # not our pipe after all: never kill on a doubt
        pid = os.getpid()
        try:
            if os.getpgrp() == pid:
                os.killpg(pid, signal.SIGKILL)
        except OSError:
            pass
        os.kill(pid, signal.SIGKILL)
    threading.Thread(target=wait, daemon=True,
                     name="run_tests-lifeline").start()


def _stop_children():
    """Stop every process the runner started: the fork server (which stops
    its own test processes when its stdin closes) and each spawned test
    process with its group. TERM first, KILL after STOP_GRACE_S."""
    _STOP.set()
    with _PROCS_LOCK:
        spawned = list(_SPAWNED.values())
    server = _FORK
    if server is not None and server.proc is not None:
        try:
            server.proc.stdin.close()
        except (OSError, ValueError):
            pass
    for proc, group in spawned:
        _signal_proc(proc.pid, group, signal.SIGTERM)
    end = time.monotonic() + STOP_GRACE_S
    procs = [(p, g) for p, g in spawned]
    if server is not None and server.proc is not None:
        procs.append((server.proc, False))
    for proc, group in procs:
        try:
            proc.wait(max(0.0, end - time.monotonic()))
        except subprocess.TimeoutExpired:
            pass
    for proc, group in procs:
        # A group can outlive its leader: KILL it whether or not the
        # leader is gone (a no-op when the group is empty).
        _signal_proc(proc.pid, group, signal.SIGKILL)
        if not group and proc.poll() is None:
            _signal_proc(proc.pid, False, signal.SIGKILL)
    for proc, _ in procs:
        try:
            proc.wait(5)
        except subprocess.TimeoutExpired:
            pass


def _interrupted(signum, t0, total):
    """Say why and where the run stopped (stderr), then exit at once with
    128 + ``signum`` (pool threads are not waited for)."""
    why = (_STOP_WHY[0] if _STOP_WHY
           else f"it received {signal.Signals(signum).name}")
    running = _RUNNING_AT_STOP
    lines = [f"[run_tests] stopped after {time.monotonic() - t0:.1f}s: "
             f"{why}. Every test process it started was stopped."]
    if total:
        lines.append(f"[run_tests] {total[1]} of {total[0]} work items had "
                     "finished.")
    if running:
        lines.append("[run_tests] still running when it stopped: "
                     + ", ".join(running[:20])
                     + (f" and {len(running) - 20} more"
                        if len(running) > 20 else ""))
    try:
        sys.stdout.flush()
        sys.stderr.write("\n".join(lines) + "\n")
        sys.stderr.flush()
    except (OSError, ValueError):
        pass
    os._exit(128 + signum)


def unit_timeout(names):
    """Seconds a unit running ``names`` may take: UNIT_TIMEOUT (or
    $PM_TEST_UNIT_TIMEOUT, which scripts/browser_sweep.py sets from its
    --timeout) for one module, PER_MODULE_TIMEOUT per module when that is
    more."""
    try:
        base = int(os.environ.get("PM_TEST_UNIT_TIMEOUT") or UNIT_TIMEOUT)
    except ValueError:
        base = UNIT_TIMEOUT
    modules = {n.split(".")[0] for n in names}
    return max(base, PER_MODULE_TIMEOUT * len(modules))


def setup_path():
    # Same import layout as `python3 -m unittest discover -s tests` run from
    # the repo root: `test_x` from tests/, `tests.test_x` from the root.
    for p in (str(ROOT), str(TESTS)):
        if p not in sys.path:
            sys.path.insert(0, p)


def test_names(cls):
    return unittest.TestLoader().getTestCaseNames(cls)


def _own_class_fixture(cls):
    for name in ("setUpClass", "tearDownClass"):
        if getattr(cls, name).__func__ is not getattr(unittest.TestCase,
                                                      name).__func__:
            return True
    return False


def test_modules(qa=False):
    """The modules a full run is made of, in both modes: every
    tests/test*.py (as ``test_x``), plus, with ``qa``, the QA squad's
    tests/qa/test*.py (as ``tests.qa.test_x``, the name they expect)."""
    mods = [p.stem for p in sorted(TESTS.glob("test*.py"))]
    if qa:
        mods += [f"tests.qa.{p.stem}"
                 for p in sorted((TESTS / "qa").glob("test*.py"))]
    return mods


def discover_units(qa=False):
    """(name, [test method names], splittable) per test class, the name
    being "module.Class"; a module that fails to import (or has its own
    load_tests) is one unit on its own, so its error is reported."""
    setup_path()
    units = []
    for mod_name in test_modules(qa):
        units += _module_units(mod_name)
    return units


def _module_units(mod_name):
    """discover_units()'s units of one module."""
    try:
        mod = importlib.import_module(mod_name)
    except Exception:
        return [(mod_name, [], False)]
    if hasattr(mod, "load_tests"):
        return [(mod_name, [], False)]
    units = []
    for name in dir(mod):
        obj = getattr(mod, name)
        if (isinstance(obj, type) and issubclass(obj, unittest.TestCase)
                and test_names(obj)):
            units.append(_class_unit(f"{mod_name}.{name}", mod, obj))
    return units


def _class_unit(name, mod, cls):
    module_fixture = (hasattr(mod, "setUpModule")
                      or hasattr(mod, "tearDownModule"))
    return (name, list(test_names(cls)),
            not module_fixture and not _own_class_fixture(cls))


def named_units(names):
    """The units of a named run with --jobs, as discover_units() makes
    them for the whole suite: a module is its classes, a class is itself,
    a single test is a unit of its own (its time is its test's time). A
    name that does not resolve to one of those (a typo, a module that
    fails to import or has its own load_tests) is one unit on its own, so
    its child reports it. Each unit once, in the order named."""
    setup_path()
    units, seen = [], set()
    for n in names:
        found = _resolve(n)
        for unit in found or [(n, [], False)]:
            if unit[0] not in seen:
                seen.add(unit[0])
                units.append(unit)
    return units


def _resolve(name):
    """The units ``name`` (module, module.Class or module.Class.test)
    stands for, or None when it is none of those."""
    parts = name.split(".")
    for i in range(len(parts), 0, -1):
        mod_name = ".".join(parts[:i])
        try:
            mod = importlib.import_module(mod_name)
        except ImportError as e:
            if e.name and mod_name.startswith(e.name):
                continue   # not a module: try a shorter prefix
            return None    # the module itself fails to import
        except Exception:
            return None
        rest = parts[i:]
        if not rest:
            return _module_units(mod_name)
        cls = getattr(mod, rest[0], None)
        if not (isinstance(cls, type) and issubclass(cls, unittest.TestCase)):
            return None
        if len(rest) == 1:
            return [_class_unit(name, mod, cls)]
        if len(rest) == 2 and rest[1] in test_names(cls):
            return [(name, [], False)]
        return None
    return None


CLASS_PREFIX = "class:"   # a class's own time in the times file


def plan(units, known, jobs):
    """Work items as (label, [names], estimate), longest first. A class
    that would take much longer than its share is split into chunks of its
    tests, so one big class doesn't set the wall-clock time; a class with
    class or module fixtures runs them once per chunk (each test of a
    class must pass on its own, CONTRIBUTING), so it is split only when
    its tests, not its set-up, are most of its time. Estimates use the
    class's remembered time with its fixtures when there is one."""
    def tests_est(name, methods):
        return sum(known.get(f"{name}.{m}", 0.3) for m in methods)

    def est(name, methods):
        if not methods:
            return known.get(name, 1.0)
        return max(tests_est(name, methods),
                   known.get(CLASS_PREFIX + name, 0.0))

    total = sum(est(n, m) for n, m, _ in units)
    target = max(3.0, total / (jobs * 3))
    items = []
    for name, methods, splittable in units:
        e = est(name, methods)
        tests = tests_est(name, methods) if methods else e
        fixture = max(0.0, e - tests)   # set-up paid by each chunk
        k = 1
        if methods:
            k = min(len(methods), int(e // target) + 1)
            if not splittable:
                # Each extra chunk runs the set-up again: at most a
                # quarter of the class's test time spent on that.
                k = min(k, 1 + int(0.25 * tests / max(fixture, 0.5)))
        if k <= 1:
            items.append((name, [name], e))
            continue
        chunks = [[0.0, []] for _ in range(k)]
        for m in sorted(methods, key=lambda m: -known.get(f"{name}.{m}", 0.3)):
            c = min(chunks, key=lambda c: c[0])
            c[0] += known.get(f"{name}.{m}", 0.3)
            c[1].append(m)
        for i, (ce, ms) in enumerate(chunks, 1):
            items.append((f"{name}[{i}/{k}]",
                          [f"{name}.{m}" for m in sorted(ms)], ce + fixture))
    # Quick classes share a process, so process start-up doesn't dominate.
    small = sorted((it for it in items if it[2] < 1.0), key=lambda it: it[0])
    items = [it for it in items if it[2] >= 1.0]
    while small:
        labels, names, e = [], [], 0.0
        while small and (not labels or e + small[0][2] <= 2.0):
            label, unit_names, ie = small.pop(0)
            labels.append(label)
            names += unit_names
            e += ie
        label = (labels[0] if len(labels) == 1
                 else f"{labels[0]} (+{len(labels) - 1} more)")
        items.append((label, names, e))
    items.sort(key=lambda it: -it[2])
    return items


# --- child side ------------------------------------------------------------

class TimedResult(unittest.TextTestResult):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.times = {}
        self._t0 = {}

    keys = {}

    def startTest(self, test):
        self._t0[id(test)] = time.monotonic()
        super().startTest(test)

    def stopTest(self, test):
        super().stopTest(test)
        t0 = self._t0.pop(id(test), None)
        if t0 is not None:
            key = self.keys.get(id(test), test.id())
            sec = time.monotonic() - t0
            self.times[key] = sec
            _class_add(test.__class__, sec)


# Seconds per test class in this process ("module.Class"): its tests (with
# setUp and cleanups) plus its class and module fixtures, which per-test
# times leave out and which are often most of a class's cost.
CLASS_TIMES = {}


def class_key(cls):
    return f"{cls.__module__}.{cls.__qualname__}"


def _class_add(cls, sec):
    if cls is not None and isinstance(cls, type):
        key = class_key(cls)
        CLASS_TIMES[key] = CLASS_TIMES.get(key, 0.0) + sec


def _time_class_fixtures():
    """Count class and module set-up and tear-down in CLASS_TIMES (set-up
    to the class about to run, tear-down to the one that ran). Wraps
    unittest's own fixture steps, in this test process only."""
    suite = unittest.suite.TestSuite
    if getattr(suite, "_pm_timed", False):
        return

    def timed(name, which):
        orig = getattr(suite, name)

        def wrapper(self, *args):
            test, result = (args[0], args[1]) if len(args) == 2 else (
                None, args[0])
            cls = (test.__class__ if which == "next"
                   else getattr(result, "_previousTestClass", None))
            t0 = time.monotonic()
            try:
                return orig(self, *args)
            finally:
                _class_add(cls, time.monotonic() - t0)
        setattr(suite, name, wrapper)
    timed("_handleClassSetUp", "next")
    timed("_handleModuleFixture", "next")
    timed("_tearDownPreviousClass", "previous")
    timed("_handleModuleTearDown", "previous")
    suite._pm_timed = True


def iter_tests(suite):
    if isinstance(suite, unittest.TestSuite):
        for t in suite:
            yield from iter_tests(t)
    else:
        yield suite


def child_main(out_path, names, verbosity):
    _follow_lifeline()
    setup_path()
    os.environ["PM_TEST_PID"] = str(os.getpid())   # see tests/__init__.py
    if DUMP_SIGNAL is not None:
        import faulthandler
        try:
            faulthandler.register(DUMP_SIGNAL, all_threads=True)
        except (ValueError, OSError, RuntimeError):
            pass
    loader = unittest.TestLoader()
    keys = {}
    if names:
        suite = unittest.TestSuite()
        for n in names:
            sub = loader.loadTestsFromName(n)
            suite.addTest(sub)
            for t in iter_tests(sub):
                m = getattr(t, "_testMethodName", None)
                # "module.Class" or a test in it (not a dotted module)
                if m and "." in n and n not in sys.modules:
                    keys[id(t)] = n if n.endswith("." + m) else f"{n}.{m}"
    else:
        suite = loader.loadTestsFromNames(test_modules())
    TimedResult.keys = keys
    _time_class_fixtures()
    stream = io.StringIO() if verbosity < 2 else sys.stderr
    runner = unittest.TextTestRunner(stream=stream, verbosity=verbosity,
                                     resultclass=TimedResult)
    t0 = time.monotonic()
    result = runner.run(suite)
    data = {
        "run": result.testsRun,
        "failures": [(t.id(), tb) for t, tb in result.failures],
        "errors": [(t.id(), tb) for t, tb in result.errors],
        "unexpected": [t.id() for t in result.unexpectedSuccesses],
        "skipped": len(result.skipped),
        "times": result.times,
        "classes": CLASS_TIMES,
        "seconds": time.monotonic() - t0,
    }
    with open(out_path, "w") as f:
        json.dump(data, f)
    return 0 if result.wasSuccessful() else 1


# --- parent side -----------------------------------------------------------

# Git's automatic upkeep, off in the test processes and everything they
# start (pm, git): since git 2.29 each commit, merge, fetch, pull and
# rebase starts a `git maintenance run --auto` of its own, and a push's
# receiving side a `git gc --auto`. In throwaway repositories that only
# costs a process each time (commits 40% cheaper) and leaves lock files
# behind a copied repository. Set through git's environment config, which
# a test's GIT_CONFIG_GLOBAL=/dev/null doesn't remove; a test that sets
# GIT_CONFIG_COUNT itself replaces it.
QUIET_GIT = (("maintenance.auto", "false"), ("gc.auto", "0"),
             ("receive.autogc", "false"))


def quiet_git(env):
    """Add QUIET_GIT to ``env``'s git environment config (after any
    entries it has)."""
    try:
        n = int(env.get("GIT_CONFIG_COUNT") or 0)
    except ValueError:
        return
    for key, value in QUIET_GIT:
        env[f"GIT_CONFIG_KEY_{n}"] = key
        env[f"GIT_CONFIG_VALUE_{n}"] = value
        n += 1
    env["GIT_CONFIG_COUNT"] = str(n)


def run_unit(names, verbosity, base_tmp, label, live=False,
             machine=None):
    """Run `names` in a fresh child process; return (label, data, output).
    With `live`, the child writes straight to this terminal. While a
    :class:`ForkServer` is running (the parallel pass), the child is forked
    from it instead of started from scratch."""
    work = Path(tempfile.mkdtemp(prefix="unit-", dir=base_tmp))
    tmp = work / "tmp"
    tmp.mkdir()
    out = work / "result.json"
    env = dict(os.environ)
    env.update(TMPDIR=str(tmp), TEMP=str(tmp), TMP=str(tmp),
               PM_DB=str(work / "pm.db"), PM_HOME=str(work / "home"),
               PM_TEST_LEFTOVERS=str(work / LEFTOVERS))
    quiet_git(env)
    cmd = [sys.executable, str(Path(__file__).resolve()), "--child", str(out),
           "--verbosity", str(verbosity), *names]
    timeout = unit_timeout(names)
    evidence = None

    def on_timeout():
        nonlocal evidence
        evidence = machine() if machine else None
        line = f"[run_tests] timed out after {timeout}s ({label})"
        if evidence is not None:
            line += "\n" + check_machine.format_snapshot("timeout", evidence)
        sys.stdout.write(line + "\n")
        sys.stdout.flush()

    t0 = time.monotonic()
    with _PROCS_LOCK:
        _RUNNING[label] = t0
    try:
        forked = None if live or _FORK is None else _FORK.run(
            cmd[1:], str(work), env, str(work / "output.log"), timeout,
            on_timeout)
        if forked is not None:
            output, rc = forked
        else:
            output, rc = _spawn_unit(cmd, work, env, live, timeout, on_timeout)
    finally:
        with _PROCS_LOCK:
            _RUNNING.pop(label, None)
    elapsed = time.monotonic() - t0
    data = None
    try:
        with open(out) as f:
            data = json.load(f)
    except (OSError, ValueError):
        pass
    if data is None:
        data = {"run": 0, "failures": [], "unexpected": [], "skipped": 0,
                "times": {}, "classes": {}, "seconds": elapsed,
                "errors": [(label, f"worker exited with rc {rc} and no "
                                   f"result\n{output[-8000:]}")]}
    data["wall"] = elapsed
    if evidence is not None:
        data["machine"] = evidence
    if not _STOP.is_set():   # when stopping, the runner stops it all
        data["errors"] = list(data["errors"]) + leftover_errors(label, work)
    shutil.rmtree(work, ignore_errors=True)
    return label, data, output


def _serve_procs():
    mod = sys.modules.get("pm_serve_procs")
    if mod is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "pm_serve_procs", TESTS / "serve_procs.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        sys.modules["pm_serve_procs"] = mod
    return mod


LEFTOVERS = "helpers-left.log"   # in a unit's folder: $PM_TEST_LEFTOVERS


def servers_left(work):
    """``(processes, watchdogs, reports)`` a unit left behind, all stopped
    by now. ``processes``: ``[(pid, command)]`` still running whose
    command line names the unit's folder ``work`` (its TMPDIR, PM_HOME and
    cwd are in it): board servers, a fake agent copied into it and its
    wrapper. ``watchdogs``: scripts/proc_watch.py watchdogs that had not
    ended 10 s after the unit (killed). ``reports``: the lines watchdogs
    wrote when they had to stop a helper (Chrome, a stand-in process)
    because its test process ended without stopping it. One ``ps`` call
    when there is nothing (tests/serve_procs.py): the same listing answers
    both questions, and only a unit that left something gets the waits. A
    timed-out unit was killed before its cleanups ran: its helpers are
    found and stopped here too."""
    try:
        procs = _serve_procs()
        folders = [str(work)]
        rows = procs._ps()
        if (procs.watchers_under(*folders, rows=rows)
                or procs.left_under(*folders, rows=rows, any_command=True)
                or not rows):   # ps failed: take the long way
            stuck = procs.wait_watchers(folders)
            left = procs.settle(folders, any_command=True)
            procs.stop([pid for pid, _ in left])
        else:
            stuck, left = [], []
        try:
            with open(work / LEFTOVERS, errors="replace") as f:
                reports = [l.rstrip() for l in f if l.strip()]
        except OSError:
            reports = []
        return left, stuck, reports
    except Exception as e:   # never fail a run over the check itself
        print(f"[run_tests] leftover check skipped: {e}", file=sys.stderr)
        return [], [], []


def leftover_errors(label, work):
    """The errors for what the unit in ``work`` left running (stopped by
    now): ``[(id, text)]``, empty when it left nothing."""
    left, stuck, reports = servers_left(work)
    errors = []
    procs = _serve_procs()
    servers = [(p, c) for p, c in left if procs.is_serve_cmd(c)]
    others = [(p, c) for p, c in left if not procs.is_serve_cmd(c)]
    if servers:
        errors.append((
            f"{label} (left a board server running)",
            "pm serve processes naming this test process's temp folder "
            "were still running after it ended (now stopped); stop each "
            "server a test starts in a cleanup registered before it "
            "starts (tests/serve_procs.py):\n" + "\n".join(
                f"  pid {pid}: {cmd[:300]}" for pid, cmd in servers)))
    if others or stuck or reports:
        lines = [f"  pid {pid}: {cmd[:300]}" for pid, cmd in others + stuck]
        lines += [f"  {r[:300]}" for r in reports]
        errors.append((
            f"{label} (left a helper process running)",
            "processes this test process started were still running after "
            "it ended (now stopped); stop each helper in a cleanup, and "
            "start it so that it ends by itself when its test process is "
            "gone (scripts/proc_watch.py, $PM_TEST_PID):\n"
            + "\n".join(lines)))
    return errors


def _spawn_unit(cmd, work, env, live, timeout=UNIT_TIMEOUT, on_timeout=None):
    """Run the child command ``cmd`` as a new process: (output, rc). It
    gets the runner's lifeline (it ends when the runner is gone) and,
    unless ``live`` (writing to this terminal), a session and so a process
    group of its own, which is what is killed."""
    pipe = None if live else subprocess.PIPE
    group = not live
    fd = _lifeline_fd()
    env = dict(env)
    env[LIFELINE_ENV] = str(fd)
    with _PROCS_LOCK:
        if _STOP.is_set():
            return "[run_tests] not started: the run is stopping", -1
        proc = subprocess.Popen(cmd, cwd=str(work), env=env, stdout=pipe,
                                stderr=None if live else subprocess.STDOUT,
                                text=True, errors="replace",
                                stdin=subprocess.DEVNULL, pass_fds=(fd,),
                                start_new_session=group)
        _SPAWNED[proc.pid] = (proc, group)
    try:
        return _wait_unit(proc, group, timeout, on_timeout)
    finally:
        with _PROCS_LOCK:
            _SPAWNED.pop(proc.pid, None)


def _wait_unit(proc, group, timeout, on_timeout):
    try:
        out, _ = proc.communicate(timeout=timeout)
        return out or "", proc.returncode
    except subprocess.TimeoutExpired:
        if on_timeout is not None:
            on_timeout()
    except BaseException:
        _kill_proc(proc, group)
        raise
    # Still running: ask for its tracebacks (where it waits), then kill it.
    out = ""
    if DUMP_SIGNAL is not None:
        try:
            proc.send_signal(DUMP_SIGNAL)
            out, _ = proc.communicate(timeout=DUMP_WAIT)
        except subprocess.TimeoutExpired:
            pass
        except OSError:
            pass
    if proc.poll() is None:
        proc.kill()
        out, _ = proc.communicate()
    output = out or ""
    if on_timeout is None:
        output += f"\n[run_tests] timed out after {timeout}s"
    return output, -1


# --- fork server -----------------------------------------------------------
#
# Starting a child from scratch costs a Python start-up plus importing
# unittest and pmtool (its CLI modules and the board server): about a third
# of a CPU-second each, a tenth of a full run's CPU time. The fork server is
# one process that imports those once and forks a child per work item; each
# child then sets the environment, cwd, stdio and argv a spawned child gets,
# runs child_main() and exits the way the interpreter would (threads joined,
# atexit handlers run). Only modules every child imports anyway are loaded
# first (the test modules themselves are imported in the child), and
# --serial runs all of them in one process, so a test can't tell. Retries
# still start a child from scratch. If the server can't start, fork, or
# dies, the items fall back to spawned children.

_FORK = None

# Imported once in the fork server: the stdlib parts of unittest and of
# the test helpers, and pmtool with every CLI module (cli.PLUGINS, which
# includes the board server).
PRELOAD = ("unittest", "unittest.mock", "http.client", "json", "sqlite3",
           "subprocess", "tempfile", "threading", "pmtool.cli", "pmtool.db")


def _no_fork_reason():
    if os.environ.get("PM_TEST_FORK", "1").strip() in ("0", "no", "false"):
        return "PM_TEST_FORK=0"
    if not hasattr(os, "fork") or not hasattr(os, "waitstatus_to_exitcode"):
        return "no os.fork on this Python"
    return None


class ForkServer:
    """Parent-side handle on the fork server (``--fork-server``). Thread
    safe: run() may be called from the pool's threads at once."""

    def __init__(self):
        import threading
        self.lock = threading.Lock()
        self.waiting = {}   # id -> [Event, rc]
        self.next_id = 0
        self.proc = None    # started by the first run()
        self.alive = True

    def _start(self):
        """Start the server (with self.lock held); False if it can't."""
        import threading
        try:
            self.proc = subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve()),
                 "--fork-server"], cwd=str(ROOT), stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                text=True, bufsize=1)
        except OSError:
            self.alive = False
            return False
        if self.proc.stdout.readline().strip() != "ready":
            self.alive = False
            self._stop()
            return False
        threading.Thread(target=self._read, daemon=True).start()
        return True

    def _read(self):
        for line in self.proc.stdout:
            parts = line.split()
            if len(parts) == 3 and parts[0] == "done":
                with self.lock:
                    w = self.waiting.get(int(parts[1]))
                if w is not None:
                    w[1] = int(parts[2])
                    w[0].set()
        with self.lock:   # the server is gone: wake everyone waiting
            self.alive = False
            for w in self.waiting.values():
                w[0].set()

    def _send(self, msg):
        try:
            self.proc.stdin.write(json.dumps(msg) + "\n")
            self.proc.stdin.flush()
            return True
        except (OSError, ValueError):
            return False

    def run(self, argv, cwd, env, log, timeout, on_timeout):
        """Run the child command line ``argv`` (run_tests.py's own
        arguments) forked from the server: (output, rc), or None if the
        server isn't available (the caller spawns the child instead)."""
        import threading
        with self.lock:
            if _STOP.is_set():
                return "[run_tests] not started: the run is stopping", -1
            if not self.alive or (self.proc is None and not self._start()):
                return None
            self.next_id += 1
            uid = self.next_id
            w = self.waiting[uid] = [threading.Event(), None]
            sent = self._send({"run": uid, "argv": argv, "cwd": cwd,
                               "env": env, "log": log})
        if not sent:
            with self.lock:
                self.waiting.pop(uid, None)
            return None
        timed_out = not w[0].wait(timeout)
        if timed_out:
            on_timeout()
            with self.lock:
                self._send({"kill": uid})
            w[0].wait(30)
        with self.lock:
            self.waiting.pop(uid, None)
        if w[1] is None and not timed_out:
            return None   # the server died before forking: spawn instead
        try:
            with open(log, errors="replace") as f:
                output = f.read()
        except OSError:
            output = ""
        return output, -1 if timed_out else w[1]

    def close(self):
        with self.lock:
            self.alive = False
            self._stop()

    def _stop(self):
        if self.proc is None:
            return
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()


def fork_server_main():
    """The fork server: preload, say "ready", then fork a child per "run"
    request on stdin and report "done ID RC" on stdout."""
    import select
    import signal
    import threading
    setup_path()
    try:
        for mod in PRELOAD:
            importlib.import_module(mod)
        from pmtool import cli
        for mod in cli.PLUGINS:
            importlib.import_module(mod)
    except Exception:
        pass   # a child that needs a broken module reports it itself
    if threading.active_count() != 1:
        print("no: threads", flush=True)   # forking with threads is unsafe
        return 1
    children = {}   # pid -> id
    ids = {}        # id -> pid
    lifelines = {}  # pid -> write end of that child's lifeline pipe
    # Stopped (by a signal, or the runner closing stdin, which it does
    # only when no work item is running, or when it is gone): every test
    # process goes, with its group.
    saved = {s: signal.getsignal(s) for s in STOP_SIGNALS}

    def stop(signum=None, frame=None):
        _end_forked(children)
        os._exit(128 + signum if signum else 0)
    for s in STOP_SIGNALS:
        signal.signal(s, stop)
    print("ready", flush=True)
    buf = b""
    stdin = sys.stdin.fileno()
    while True:
        r, _, _ = select.select([stdin], [], [], 0.01 if children else None)
        if r:
            chunk = os.read(stdin, 65536)
            if not chunk:
                stop()
            buf += chunk
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            msg = json.loads(line)
            if "kill" in msg:
                pid = ids.get(msg["kill"])
                if pid:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except OSError:
                        pass
                continue
            # Signals wait until the child has its own handlers back.
            mask = signal.pthread_sigmask(signal.SIG_BLOCK, STOP_SIGNALS)
            life_r, life_w = os.pipe()
            pid = os.fork()
            if pid == 0:
                for s, h in saved.items():
                    signal.signal(s, h)
                signal.pthread_sigmask(signal.SIG_SETMASK, mask)
                # Only the server may hold a write end: a sibling's would
                # keep that sibling's lifeline open.
                for fd in [life_w, *lifelines.values()]:
                    os.close(fd)
                try:
                    os.setpgid(0, 0)
                except OSError:
                    pass
                msg["env"][LIFELINE_ENV] = str(life_r)
                _forked_child(msg)   # never returns
            os.close(life_r)
            try:
                os.setpgid(pid, pid)   # also here: no race with a kill
            except OSError:
                pass
            lifelines[pid] = life_w
            children[pid] = msg["run"]
            ids[msg["run"]] = pid
            signal.pthread_sigmask(signal.SIG_SETMASK, mask)
        while children:
            try:
                pid, status = os.waitpid(-1, os.WNOHANG)
            except ChildProcessError:
                break
            if pid == 0:
                break
            uid = children.pop(pid, None)
            fd = lifelines.pop(pid, None)
            if fd is not None:
                os.close(fd)
            if uid is not None:
                ids.pop(uid, None)
                try:
                    print("done %d %d" % (uid, os.waitstatus_to_exitcode(
                        status)), flush=True)
                except (OSError, ValueError):
                    stop()   # the runner is gone


def _end_forked(children):
    """Stop the fork server's test processes, each with its group: TERM,
    KILL after STOP_GRACE_S (or at once if they are gone by then)."""
    for pid in children:
        _signal_proc(pid, True, signal.SIGTERM)
    end = time.monotonic() + STOP_GRACE_S
    left = set(children)
    while left and time.monotonic() < end:
        try:
            pid, _ = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            break
        if pid:
            left.discard(pid)
        else:
            time.sleep(0.02)
    for pid in children:   # a group can outlive its leader
        _signal_proc(pid, True, signal.SIGKILL)


def _forked_child(msg):
    """In a child forked by the fork server: become what ``python
    run_tests.py --child ...`` would be, run, exit."""
    rc = 1
    try:
        os.chdir(msg["cwd"])
        os.environ.clear()
        os.environ.update(msg["env"])
        tempfile.tempdir = None   # gettempdir() reads the new TMPDIR
        null = os.open(os.devnull, os.O_RDONLY)
        log = os.open(msg["log"], os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
        os.dup2(null, 0)
        os.dup2(log, 1)
        os.dup2(log, 2)
        os.close(null)
        os.close(log)
        sys.argv = [str(Path(__file__).resolve())] + msg["argv"][1:]
        try:
            rc = main(msg["argv"][1:])
        except SystemExit as e:
            rc = e.code if isinstance(e.code, int) else (0 if e.code is None
                                                          else 1)
        except BaseException:
            import traceback
            traceback.print_exc()
            rc = 1
        # As the interpreter exits: join non-daemon threads, run atexit.
        import threading
        import atexit
        shutdown = getattr(threading, "_shutdown", None)
        if shutdown is not None:
            shutdown()
        atexit._run_exitfuncs()
        sys.stdout.flush()
        sys.stderr.flush()
    finally:
        os._exit(rc)


def sweep_chrome():
    """Stop and remove the headless Chromes of test processes that were
    killed (a timed-out unit gets SIGKILL and can't clean up): only
    profiles whose owner is gone, matched by profile path, never by
    process name (scripts/chrome_procs.py)."""
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "pm_chrome_procs", ROOT / "scripts" / "chrome_procs.py")
        mod = sys.modules.get("pm_chrome_procs")
        if mod is None:
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        for path, pids in mod.sweep():
            print(f"[run_tests] removed a leftover Chrome profile {path} "
                  f"({len(pids)} processes)", file=sys.stderr)
    except Exception as e:   # never fail a run over the sweep
        print(f"[run_tests] Chrome sweep skipped: {e}", file=sys.stderr)


def load_times():
    try:
        with open(TIMES) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_times(times):
    try:
        tmp = TIMES.with_suffix(f".{os.getpid()}.tmp")
        with open(tmp, "w") as f:
            json.dump(times, f)
        os.replace(tmp, TIMES)
    except OSError:
        pass


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("names", nargs="*",
                    help="test module, class or test to run (e.g. test_cli, "
                         "test_cli.CLITest.test_version); default: all")
    ap.add_argument("-j", "--jobs", type=int, default=None,
                    help="worker processes (default: core count, "
                         f"{os.cpu_count() or 1}); with NAMEs, given --jobs "
                         "runs their classes in that many processes as a "
                         "full run does, and without it they run in one")
    ap.add_argument("--serial", action="store_true",
                    help="run everything in one process, one test at a time")
    ap.add_argument("--qa", action="store_true",
                    help="also run the QA squad's tests/qa suites (slow; "
                         "the browser ones start headless Chrome)")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--slowest", type=int, default=10,
                    help="how many of the slowest tests to list (default 10)")
    ap.add_argument("--slowest-classes", type=int, default=5, metavar="N",
                    help="how many of the slowest test classes to list, "
                         "with the suite's wall and CPU time (default 5)")
    ap.add_argument("--retry-failed", type=int, default=0, metavar="N",
                    help="rerun a failed class on its own up to N times; one "
                         "that then passes is reported as flaky (default 0)")
    ap.add_argument("--flaky", action="store_true",
                    help="print the flaky log (tests that passed on a retry) "
                         "and exit")
    ap.add_argument("--flaky-clear", action="store_true",
                    help="empty the flaky log (once its tests are filed)")
    ap.add_argument("--list", action="store_true",
                    help="print the sorted ids of the tests a full run "
                         "runs (with --qa: and the QA suites) and exit")
    ap.add_argument("--child", help=argparse.SUPPRESS)
    ap.add_argument("--fork-server", action="store_true",
                    help=argparse.SUPPRESS)
    ap.add_argument("--verbosity", type=int, default=1, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)

    if args.child:
        return child_main(args.child, args.names, args.verbosity)
    if args.fork_server:
        return fork_server_main()
    if args.flaky or args.flaky_clear:
        return flaky_command(args.flaky_clear)
    if args.list:
        for test_id in list_ids(args.qa):
            print(test_id)
        return 0

    names = [n[len("tests."):] if n.startswith("tests.") else n
             for n in (Path(n).stem if n.endswith(".py") else n
                       for n in args.names)]
    verbosity = 2 if args.verbose else 1
    start = check_machine.sample()
    check_start = os.environ.pop("PM_CHECK_MACHINE_START", "")
    check_pid = os.environ.pop("PM_CHECK_MACHINE_PID", "")
    in_check = bool(check_start) and check_pid == str(os.getppid())
    root = int(check_pid) if in_check else os.getpid()
    incident_start = tuple(map(float, check_start.split())) if in_check else start

    def machine():
        return check_machine.snapshot(incident_start, root)

    t0 = start[1]
    progress = []   # [work items, finished]
    old = {}
    if threading.current_thread() is threading.main_thread():
        old = {s: signal.signal(s, _on_stop_signal) for s in STOP_SIGNALS}
        _watch_parent()
    try:
        return run_all(args, names, verbosity, t0, progress, machine, in_check)
    except Interrupted as e:
        _stop_children()
        _interrupted(e.signum, t0, progress)   # never returns
    finally:
        for s, h in old.items():
            signal.signal(s, h)


def run_all(args, names, verbosity, t0, progress, machine, in_check):
    """The run proper (main()'s): plan, run every work item, retry, report."""
    base_tmp = tempfile.mkdtemp(prefix="pm-tests-")
    pool = None
    try:
        if names and (args.jobs is None or args.serial):
            # Named without --jobs: one quiet process writing straight to
            # the terminal, as scripts and workers expect.
            if args.jobs is not None:
                print(f"[run_tests] runs the named tests serially, in one "
                      f"process: --serial was given, so --jobs {args.jobs} "
                      "is not used", flush=True)
            jobs = 1
            units = [(" ".join(names), names)]
        elif args.serial:
            # The same modules as the parallel plan, in one process.
            jobs = 1
            units = [("all", test_modules(args.qa))]
        else:
            # Named with --jobs: their classes, scheduled as a full run's.
            jobs = max(1, args.jobs if args.jobs is not None
                       else os.cpu_count() or 1)
            units = [(label, unit_names) for label, unit_names, _ in
                     plan(named_units(names) if names
                          else discover_units(args.qa), load_times(), jobs)]
        progress[:] = [len(units), 0]
        results = []
        global _FORK
        if len(units) > 1 and _no_fork_reason() is None:
            _FORK = ForkServer()
        # Not a with block: on a stop signal its exit would wait for every
        # running work item.
        pool = cf.ThreadPoolExecutor(max_workers=jobs)
        futs = [pool.submit(run_unit, unit_names, verbosity, base_tmp,
                            label, len(units) == 1, machine)
                for label, unit_names in units]
        for fut in cf.as_completed(futs):
            label, data, output = fut.result()
            results.append((label, data, output))
            progress[1] += 1
            bad = is_bad(data)
            if bad and args.retry_failed and "machine" not in data:
                # If it passes on retry, report conditions from the failure.
                data["machine"] = machine()
            if args.verbose or bad:
                sys.stdout.write(f"{'FAIL' if bad else 'ok  '} {label} "
                                 f"({data['run']} tests, "
                                 f"{data['wall']:.1f}s)\n")
                sys.stdout.flush()
        pool.shutdown()
        if _FORK is not None:   # retries start their child from scratch
            _FORK.close()
            _FORK = None
        flaky = retry_failed(results, dict(units), args.retry_failed,
                             verbosity, base_tmp, machine)
    except Interrupted:
        _stop_children()   # first, so nothing below waits on a test
        raise
    finally:
        stopping = _STOP.is_set()
        if pool is not None:
            pool.shutdown(wait=not stopping, cancel_futures=True)
        if _FORK is not None:
            _FORK.close()
            _FORK = None
        shutil.rmtree(base_tmp, ignore_errors=True)
        if not stopping:
            sweep_chrome()
    wall = time.monotonic() - t0
    return report(results, wall, jobs, args, names, flaky,
                  finished=None if in_check else machine())


def list_ids(qa=False):
    """Sorted ids of every test a full run runs (the --serial suite, which
    tests/test_run_tests_discovery.py checks the parallel plan matches)."""
    setup_path()
    suite = unittest.TestLoader().loadTestsFromNames(test_modules(qa))
    return sorted(t.id() for t in iter_tests(suite))


def is_bad(data):
    return bool(data["failures"] or data["errors"] or data["unexpected"])


def retry_failed(results, names_of, tries, verbosity, base_tmp, machine):
    """Rerun each failed item of ``results`` on its own, up to ``tries``
    times; an item that then passes replaces its result in ``results``.
    Returns [(label, first data, tries it took)] for those (the flaky)."""
    flaky = []
    for i, (label, data, output) in enumerate(list(results)):
        if not is_bad(data) or label not in names_of:
            continue
        for n in range(1, tries + 1):
            sys.stdout.write(f"retry {n}/{tries} {label} (on its own)\n")
            sys.stdout.flush()
            _, again, out = run_unit(names_of[label], verbosity, base_tmp,
                                     label, machine=machine)
            if not is_bad(again) and again["run"] > 0:
                results[i] = (label, again, out)
                flaky.append((label, data, n))
                break
    return flaky


# pmtool/flaky.py keeps this much of a FLAKY: line's error.
ERROR_MAX = 300
CHAINED = ("During handling of the above exception, another exception "
           "occurred:", "The above exception was the direct cause of the "
           "following exception:")


def error_line(tb, cap=ERROR_MAX):
    """One line for a failed test's traceback: its exception (the last of a
    chain), ``Type: message``. A message of several lines (an assertion's
    msg carrying a process's stderr, whose first line is often a notice
    such as pm's "plugins are off") keeps the start of its first line and
    its last line, where the cause is: the first line alone hid it. Text
    that is not a traceback ("worker exited ...") keeps its first and last
    lines the same way."""
    lines = tb.strip().splitlines()
    i = 0
    while lines and lines[0].startswith("Traceback"):
        starts = [n for n in range(i, len(lines))
                  if lines[n].startswith("Traceback")]
        if not starts:
            block = lines[i:]
            break
        j = starts[0] + 1
        while j < len(lines) and (not lines[j].strip()
                                  or lines[j][:1].isspace()):
            j += 1  # the frames and their source lines, indented
        nxt = [n for n in range(j, len(lines) - 2) if lines[n] in CHAINED
               and lines[n + 2].startswith("Traceback")]
        if not nxt:
            block = lines[j:]
            break
        i = nxt[0] + 1
    else:
        block = lines
    block = [" ".join(line.split()) for line in block if line.strip()]
    while len(block) > 1 and block[-1].startswith("? "):
        block.pop()  # difflib's markers under a changed line
    if not block:
        return ""
    head, last = block[0], block[-1]
    if len(block) == 1:
        return head[:cap]
    if len(head) + len(last) + 5 <= cap:
        return head + " ... " + last
    keep = max(cap - 5 - min(len(head), cap // 3), cap // 2)
    last = last[:keep]
    return head[:cap - 5 - len(last)] + " ... " + last


def flaky_entries(flaky):
    """[(test id, error line, traceback)] per failed test of each flaky
    item."""
    out = []
    for label, data, _ in flaky:
        for test_id, tb in data["failures"] + data["errors"]:
            out.append((test_id, error_line(tb), tb))
        for test_id in data["unexpected"]:
            out.append((test_id, "unexpected success", ""))
    return out


def triage_line(test_id, err):
    detail = (f"Failed in a full parallel run of scripts/run_tests.py and "
              f"passed when rerun on its own: {err}. Find the timing or "
              f"isolation cause (see {FLAKY_LOG}).")
    return ("pm triage add " + shell_quote(f"Flaky test: {test_id}")
            + " --detail " + shell_quote(detail)
            + " --source pm --label flaky --label test")


def shell_quote(s):
    return "'" + s.replace("'", "'\\''") + "'"


def write_flaky_log(entries):
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S")
    try:
        with open(FLAKY_LOG, "a") as f:
            for test_id, err, tb in entries:
                tail = "\n".join("    | " + l for l in
                                 tb.rstrip().splitlines()[-30:])
                f.write(f"{stamp} {ROOT}\n  FLAKY {test_id}\n  {err}\n"
                        f"  {triage_line(test_id, err)}\n{tail}\n")
    except OSError:
        pass


def flaky_command(clear):
    if clear:
        try:
            FLAKY_LOG.unlink()
        except FileNotFoundError:
            pass
        print(f"emptied {FLAKY_LOG}")
        return 0
    try:
        text = FLAKY_LOG.read_text()
    except FileNotFoundError:
        text = ""
    if not text.strip():
        print(f"no flaky tests logged ({FLAKY_LOG})")
        return 0
    print(text.rstrip())
    print(f"-- {FLAKY_LOG}: file each with its pm triage add line, then "
          "scripts/run_tests.py --flaky-clear")
    return 0


# A test class that takes longer than this on a quiet machine is worth a
# look (CONTRIBUTING, "Writing fast tests"). Reported, not enforced: a
# class's wall time doubles or triples when other suites run beside it
# (the landing shares the machine with workers), so a hard limit would
# fail runs over load, not over the class.
CLASS_BUDGET_S = 60.0


def cpu_seconds():
    """User + system CPU seconds of every process this one has waited for
    (the test processes, the fork server and, through them, what they
    started and waited for): the suite's CPU cost, nearly independent of
    load."""
    try:
        import resource
        r = resource.getrusage(resource.RUSAGE_CHILDREN)
        return r.ru_utime + r.ru_stime
    except (ImportError, OSError):
        return None


def print_slowest_classes(classes, n, wall, jobs):
    """The suite's wall and CPU time, then the ``n`` slowest test classes
    (their tests plus their class and module set-up, summed over the
    chunks of a split class), each over CLASS_BUDGET_S marked."""
    if not classes or n <= 0:
        return
    cpu = cpu_seconds()
    print("-" * 70)
    print(f"suite wall time {wall:.1f}s"
          + (f", CPU {cpu:.0f}s" if cpu is not None else "")
          + f", {jobs} jobs; slowest {min(n, len(classes))} classes "
          f"(budget {CLASS_BUDGET_S:.0f}s each, reported, not enforced):")
    for name, sec in sorted(classes.items(), key=lambda kv: -kv[1])[:n]:
        over = "  over budget" if sec > CLASS_BUDGET_S else ""
        print(f"  {sec:6.1f}s  {name}{over}")


def report(results, wall, jobs, args, names, flaky=(), finished=None):
    run = skipped = 0
    failures, errors, unexpected, times = [], [], [], {}
    classes = {}
    for label, data, output in sorted(results, key=lambda r: r[0]):
        run += data["run"]
        skipped += data["skipped"]
        failures += [(label, *f) for f in data["failures"]]
        errors += [(label, *e) for e in data["errors"]]
        unexpected += [(label, u) for u in data["unexpected"]]
        times.update(data["times"])
        for name, sec in data.get("classes", {}).items():
            classes[name] = classes.get(name, 0.0) + sec   # chunks add up
        if (data["failures"] or data["errors"]) and output.strip():
            print("=" * 70)
            print(f"output of {label} (last 60 lines):")
            print("\n".join(output.rstrip().splitlines()[-60:]))
    for kind, items in (("FAIL", failures), ("ERROR", errors)):
        for label, test_id, tb in items:
            print("=" * 70)
            print(f"{kind}: {test_id}  [{label}]")
            print("-" * 70)
            print(tb.rstrip())
    for label, test_id in unexpected:
        print(f"UNEXPECTED SUCCESS: {test_id}  [{label}]")
    entries = flaky_entries(flaky)
    if entries:
        write_flaky_log(entries)
        bar = "!" * 70
        print(bar)
        print(f"{len(entries)} test(s) failed in the parallel run and "
              "passed when rerun on their own.")
        print(f"Logged to {FLAKY_LOG} (scripts/run_tests.py --flaky).")
        # pm merge reads the FLAKY lines. check.sh prints this banner.
        for item in flaky:
            for test_id, err, _ in flaky_entries([item]):
                print(f"FLAKY: {' '.join(test_id.split())} :: "
                      f"{' '.join(err.split())}")
                evidence = item[1].get("machine")
                if evidence is not None:
                    print(check_machine.format_snapshot("flaky", evidence))
                print(f"        {triage_line(test_id, err)}")
        print(bar)

    if not names and not args.serial:
        known = load_times()
        known.update(times)
        known.update((CLASS_PREFIX + k, v) for k, v in classes.items())
        save_times(known)
    if args.slowest and times:
        print("-" * 70)
        print(f"slowest {min(args.slowest, len(times))} tests:")
        for test_id, sec in sorted(times.items(),
                                   key=lambda kv: -kv[1])[:args.slowest]:
            print(f"  {sec:6.2f}s  {test_id}")
    print_slowest_classes(classes, getattr(args, "slowest_classes", 5),
                          wall, jobs)
    if finished is not None:
        print(check_machine.format_snapshot("test-run-end", finished))
    print("-" * 70)
    ok = not (failures or errors or unexpected)
    bits = []
    if failures:
        bits.append(f"failures={len(failures)}")
    if errors:
        bits.append(f"errors={len(errors)}")
    if unexpected:
        bits.append(f"unexpected successes={len(unexpected)}")
    if skipped:
        bits.append(f"skipped={skipped}")
    if entries:
        bits.append(f"FLAKY={len(entries)}, passed on retry, see above")
    status = "OK" if ok else "FAILED"
    if bits:
        status += f" ({', '.join(bits)})"
    mode = "serial" if jobs == 1 else f"{jobs} jobs"
    print(f"Ran {run} tests in {wall:.1f}s ({len(results)} processes, "
          f"{mode}): {status}")
    return 0 if ok and run > 0 else 1


if __name__ == "__main__":
    sys.exit(main())
