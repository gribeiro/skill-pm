#!/usr/bin/env python3
"""Run every Chrome test class of the product suite, one at a time.

Usage:
  scripts/browser_sweep.py                  # every class, then a summary
  scripts/browser_sweep.py --list           # the classes it would run
  scripts/browser_sweep.py --only board     # classes whose name has "board"
  scripts/browser_sweep.py --only 'test_kb_*.*InChrome'   # a glob
  scripts/browser_sweep.py --resume         # skip what passed last time
  scripts/browser_sweep.py --json           # the summary as JSON

scripts/check.sh never sets PM_BROWSER_TESTS, so the Chrome classes (layout
sweeps, the header, dialogs driven with real keys) only run when someone
asks. This runs each of them in its own ``scripts/run_tests.py
module.Class`` call with PM_BROWSER_TESTS=1, one after another (one Chrome
at a time), and retries a failed class once: one that then passes is
"flaky" (listed, but the exit code stays 0). A class that fails twice fails
the sweep (exit 1). The whole sweep takes about 40 minutes.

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
real home or a pm home (pmtool/install_guard.py). On exit, on Ctrl-C and on
SIGTERM it stops the running test process and every Chrome whose profile is
under its PM_CHROME_ROOT, then removes the temp folder.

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
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"
RUN_TESTS = ROOT / "scripts" / "run_tests.py"
CLASS_TIMEOUT = 1200   # run_tests.py's own unit timeout is 900 s
SUMMARY_RE = re.compile(r"^Ran (\d+) tests in .*: (OK|FAILED)(?: \((.*)\))?$")

PASS, FAIL, FLAKY, SKIPPED, EARLIER = (
    "pass", "fail", "flaky", "skipped", "passed earlier")


def _load(name, path):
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

class Runner:
    """Runs one class per ``scripts/run_tests.py`` call; remembers the
    running process so :meth:`stop` can end it (and its Chromes)."""

    def __init__(self, env):
        self.env = env
        self.proc = None

    def __call__(self, name):
        """(return code, output) of running test class ``name``; the
        Chrome launches and page loads it made are in :attr:`counts`."""
        counts_file = os.path.join(self.env["TMPDIR"], "counts.txt")
        with contextlib.suppress(OSError):
            os.unlink(counts_file)
        self.counts = {"launch": 0, "load": 0}
        self.proc = subprocess.Popen(
            [sys.executable, str(RUN_TESTS), name], cwd=str(ROOT),
            env=dict(self.env, PM_SWEEP_COUNTS=counts_file), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, text=True, errors="replace",
            start_new_session=True)
        try:
            out, _ = self.proc.communicate(timeout=CLASS_TIMEOUT)
            rc = self.proc.returncode
        except subprocess.TimeoutExpired:
            self.stop()
            out, _ = self.proc.communicate()
            out = (out or "") + f"\n[browser_sweep] timed out after {CLASS_TIMEOUT}s"
            rc = -1
        except BaseException:   # Ctrl-C, SIGTERM: end the test process first
            self.stop()
            raise
        finally:
            self.proc = None
            stop_chromes(self.env)
            self.counts = read_counts(counts_file)
        return rc, out or ""

    def stop(self):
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
                n += len(cp.stop_profile_procs(path) or ())
            except Exception:
                pass
            cp.remove_profile(path)
    return n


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
    return FAIL, run, first_failure(output)


def first_failure(output):
    """"<test id>: <assertion or error line>" of the first FAIL/ERROR block
    run_tests.py printed, else the output's last line."""
    lines = output.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"^(FAIL|ERROR): (\S+)", line)
        if m:
            body = []
            for l in lines[i + 2:]:
                if l.startswith("=" * 20) or l.startswith("-" * 70):
                    break
                body.append(l)
            return f"{m.group(2)}: {run_tests_mod().first_line(chr(10).join(body))}"
    tail = [l for l in lines if l.strip()]
    return tail[-1].strip()[:200] if tail else "no output"


def sweep(classes, runner, state=None, skip=(), log=None, clock=time.monotonic):
    """Run each class with ``runner(name) -> (rc, output)``, retrying a
    failure once; [{"class", "status", "seconds", "tests", "first_failure",
    "retry_failure"}]. ``skip`` are classes reported as passed earlier;
    ``state(results)`` is called after each class."""
    results = []
    for i, name in enumerate(classes, 1):
        if name in skip:
            results.append({"class": name, "status": EARLIER, "seconds": 0.0,
                            "tests": 0, "first_failure": ""})
            continue
        if log:
            log(f"[{i}/{len(classes)}] {name} ...")
        t0 = clock()
        status, run, first = parse(*runner(name))
        used = dict(getattr(runner, "counts", None) or {})
        retry = ""
        if status == FAIL:
            if log:
                log(f"    failed ({first}); retrying once")
            status2, run2, retry = parse(*runner(name))
            if status2 in (PASS, SKIPPED):
                status, run = FLAKY, run2
            else:
                run = run2 or run
        res = {"class": name, "status": status,
               "seconds": round(clock() - t0, 1), "tests": run,
               "first_failure": first,
               "launches": used.get("launch", 0), "loads": used.get("load", 0)}
        if status == FAIL:
            res["retry_failure"] = retry
        results.append(res)
        if log:
            log(f"    {status} in {res['seconds']:.0f}s")
        if state:
            state(results)
    return results


def exit_code(results):
    """1 when a class failed (twice), else 0: flaky alone passes."""
    return 1 if any(r["status"] == FAIL for r in results) else 0


def counts(results):
    out = {}
    for r in results:
        out[r["status"]] = out.get(r["status"], 0) + 1
    return out


def summary(results, wall):
    """The summary table, failures and flaky classes last, as text."""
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
            if r.get("retry_failure") and r["retry_failure"] != r["first_failure"]:
                lines.append(f"    retry: {r['retry_failure']}")
        lines.append("File each in triage (pm triage add ...).")
    lines.append("-" * 70)
    parts = [f"{c.get(k, 0)} {k}" for k in (PASS, FAIL, FLAKY, SKIPPED, EARLIER)
             if c.get(k)]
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

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--only", action="append", metavar="PATTERN",
                    help="run only classes matching (a glob, or a substring of "
                         "module.Class); may be repeated")
    ap.add_argument("--resume", action="store_true",
                    help="skip the classes that passed in the last run")
    ap.add_argument("--state", metavar="FILE",
                    help="the state file (default: in the system temp folder)")
    ap.add_argument("--list", action="store_true",
                    help="print the Chrome classes and exit")
    ap.add_argument("--json", action="store_true",
                    help="print the list or the summary as JSON")
    ap.add_argument("--inventory", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)

    if args.inventory:
        json.dump(inventory(args.inventory), sys.stdout)
        return 0

    state_path = Path(os.path.abspath(args.state)) if args.state else default_state()
    if _under(str(state_path), str(ROOT)):
        ap.error("--state must be outside the repo")

    env, tmp = make_env(dict(os.environ))
    runner = Runner(env)
    results = []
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
        prior = read_state(state_path) if args.resume else {}
        skip = passed_in(prior) & set(classes)
        record = dict(prior.get("results") or {}) if args.resume else {}

        def save(done):
            for r in done:
                if r["status"] != EARLIER:
                    record[r["class"]] = r["status"]
            write_state(state_path, {"root": str(ROOT), "results": record,
                                     "updated": time.strftime("%Y-%m-%dT%H:%M:%S")})

        log = (lambda s: print(s, file=sys.stderr, flush=True))
        results = sweep(classes, runner, state=save, skip=skip, log=log)
        # a module that does not import is a failure too
        for mod, err in errors:
            results.append({"class": mod, "status": FAIL, "seconds": 0.0,
                            "tests": 0, "first_failure": f"import: {err}"[:200]})
    except KeyboardInterrupt:
        interrupted = True
        print("\nbrowser_sweep: interrupted; stopping the tests and Chrome",
              file=sys.stderr)
    finally:
        runner.stop()
        stop_chromes(env)
        signal.signal(signal.SIGTERM, old_term)
        shutil.rmtree(tmp, ignore_errors=True)
    wall = time.monotonic() - t0
    if args.json:
        json.dump({"classes": results, "counts": counts(results),
                   "minutes": round(wall / 60, 1), "interrupted": interrupted,
                   "state": str(state_path), "exit": 1 if interrupted
                   else exit_code(results)}, sys.stdout, indent=1)
        print()
    else:
        print(summary(results, wall))
        if interrupted:
            print("Interrupted: the classes above are all that ran.")
        print(f"state: {state_path} (--resume skips what passed)")
    if interrupted:
        return 130
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
