#!/usr/bin/env python3
"""Run the unittest suite in parallel across CPU cores (stdlib only).

Usage:
  scripts/run_tests.py                     # every tests/test_*.py, --jobs = core count
  scripts/run_tests.py --jobs 4            # at most 4 worker processes
  scripts/run_tests.py --serial            # one process, one after another
  scripts/run_tests.py --qa                # also the QA squad's tests/qa suites
  scripts/run_tests.py test_cli            # one module (or Class, or Class.test_name)
  scripts/run_tests.py test_cli.CLITest.test_version -v
  scripts/run_tests.py --retry-failed 1   # rerun a failed class once, alone
  scripts/run_tests.py --flaky             # the tests that passed on a retry

Each test class runs in its own child process with its own TMPDIR, PM_DB,
PM_HOME and working directory, so tests can't share temp paths, the
database or cwd. The slowest classes start first (times are remembered in
the system temp directory). Failures are printed in full with the test id;
the last line is the summary with the number of tests run. Exits non-zero
on any failure, error or crashed worker.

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
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"
TIMES = Path(tempfile.gettempdir()) / "claude-pm-test-times.json"
FLAKY_LOG = TIMES.with_name("claude-pm-flaky.log")
UNIT_TIMEOUT = 900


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
        try:
            mod = importlib.import_module(mod_name)
        except Exception:
            units.append((mod_name, [], False))
            continue
        if hasattr(mod, "load_tests"):
            units.append((mod_name, [], False))
            continue
        module_fixture = (hasattr(mod, "setUpModule")
                          or hasattr(mod, "tearDownModule"))
        for name in dir(mod):
            obj = getattr(mod, name)
            if (isinstance(obj, type) and issubclass(obj, unittest.TestCase)
                    and test_names(obj)):
                units.append((f"{mod_name}.{name}", list(test_names(obj)),
                              not module_fixture
                              and not _own_class_fixture(obj)))
    return units


def plan(units, known, jobs):
    """Work items as (label, [names], estimate), longest first. A class
    without class or module fixtures that would take much longer than its
    share is split into chunks of its tests, so one big class doesn't set
    the wall-clock time."""
    def est(name, methods):
        if not methods:
            return known.get(name, 1.0)
        return sum(known.get(f"{name}.{m}", 0.3) for m in methods)

    total = sum(est(n, m) for n, m, _ in units)
    target = max(3.0, total / (jobs * 3))
    items = []
    for name, methods, splittable in units:
        e = est(name, methods)
        k = min(len(methods), int(e // target) + 1) if splittable else 1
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
                          [f"{name}.{m}" for m in sorted(ms)], ce))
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
            self.times[key] = time.monotonic() - t0


def iter_tests(suite):
    if isinstance(suite, unittest.TestSuite):
        for t in suite:
            yield from iter_tests(t)
    else:
        yield suite


def child_main(out_path, names, verbosity):
    setup_path()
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
        "seconds": time.monotonic() - t0,
    }
    with open(out_path, "w") as f:
        json.dump(data, f)
    return 0 if result.wasSuccessful() else 1


# --- parent side -----------------------------------------------------------

def run_unit(names, verbosity, base_tmp, label, live=False):
    """Run `names` in a fresh child process; return (label, data, output).
    With `live`, the child writes straight to this terminal."""
    work = Path(tempfile.mkdtemp(prefix="unit-", dir=base_tmp))
    tmp = work / "tmp"
    tmp.mkdir()
    out = work / "result.json"
    env = dict(os.environ)
    env.update(TMPDIR=str(tmp), TEMP=str(tmp), TMP=str(tmp),
               PM_DB=str(work / "pm.db"), PM_HOME=str(work / "home"))
    cmd = [sys.executable, str(Path(__file__).resolve()), "--child", str(out),
           "--verbosity", str(verbosity), *names]
    t0 = time.monotonic()
    try:
        pipe = None if live else subprocess.PIPE
        proc = subprocess.run(cmd, cwd=str(work), env=env, timeout=UNIT_TIMEOUT,
                              stdout=pipe,
                              stderr=None if live else subprocess.STDOUT,
                              text=True, errors="replace",
                              stdin=subprocess.DEVNULL)
        output, rc = proc.stdout or "", proc.returncode
    except subprocess.TimeoutExpired as e:
        output = (e.stdout or "") if isinstance(e.stdout, str) else ""
        output += f"\n[run_tests] timed out after {UNIT_TIMEOUT}s"
        rc = -1
    elapsed = time.monotonic() - t0
    data = None
    try:
        with open(out) as f:
            data = json.load(f)
    except (OSError, ValueError):
        pass
    if data is None:
        data = {"run": 0, "failures": [], "unexpected": [], "skipped": 0,
                "times": {}, "seconds": elapsed,
                "errors": [(label, f"worker exited with rc {rc} and no "
                                   f"result\n{output[-8000:]}")]}
    data["wall"] = elapsed
    shutil.rmtree(work, ignore_errors=True)
    return label, data, output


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
    ap.add_argument("-j", "--jobs", type=int, default=os.cpu_count() or 1,
                    help="worker processes (default: core count, %(default)s)")
    ap.add_argument("--serial", action="store_true",
                    help="run everything in one process, one test at a time")
    ap.add_argument("--qa", action="store_true",
                    help="also run the QA squad's tests/qa suites (slow; "
                         "the browser ones start headless Chrome)")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--slowest", type=int, default=10,
                    help="how many of the slowest tests to list (default 10)")
    ap.add_argument("--retry-failed", type=int, default=0, metavar="N",
                    help="rerun a failed class on its own up to N times; one "
                         "that then passes is reported as flaky (default 0)")
    ap.add_argument("--flaky", action="store_true",
                    help="print the flaky log (tests that passed on a retry) "
                         "and exit")
    ap.add_argument("--flaky-clear", action="store_true",
                    help="empty the flaky log (once its tests are filed)")
    ap.add_argument("--child", help=argparse.SUPPRESS)
    ap.add_argument("--verbosity", type=int, default=1, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)

    if args.child:
        return child_main(args.child, args.names, args.verbosity)
    if args.flaky or args.flaky_clear:
        return flaky_command(args.flaky_clear)

    names = [n[len("tests."):] if n.startswith("tests.") else n
             for n in (Path(n).stem if n.endswith(".py") else n
                       for n in args.names)]
    verbosity = 2 if args.verbose else 1
    base_tmp = tempfile.mkdtemp(prefix="pm-tests-")
    t0 = time.monotonic()
    try:
        if names:
            jobs = 1
            units = [(" ".join(names), names)]
        elif args.serial:
            # The same modules as the parallel plan, in one process.
            jobs = 1
            units = [("all", test_modules(args.qa))]
        else:
            jobs = max(1, args.jobs)
            units = [(label, unit_names) for label, unit_names, _ in
                     plan(discover_units(args.qa), load_times(), jobs)]
        results = []
        with cf.ThreadPoolExecutor(max_workers=jobs) as pool:
            futs = [pool.submit(run_unit, unit_names, verbosity, base_tmp,
                                label, len(units) == 1)
                    for label, unit_names in units]
            for fut in cf.as_completed(futs):
                label, data, output = fut.result()
                results.append((label, data, output))
                bad = data["failures"] or data["errors"] or data["unexpected"]
                if args.verbose or bad:
                    sys.stdout.write(f"{'FAIL' if bad else 'ok  '} {label} "
                                     f"({data['run']} tests, "
                                     f"{data['wall']:.1f}s)\n")
                    sys.stdout.flush()
        flaky = retry_failed(results, dict(units), args.retry_failed,
                             verbosity, base_tmp)
    finally:
        shutil.rmtree(base_tmp, ignore_errors=True)
    wall = time.monotonic() - t0
    return report(results, wall, jobs, args, names, flaky)


def is_bad(data):
    return bool(data["failures"] or data["errors"] or data["unexpected"])


def retry_failed(results, names_of, tries, verbosity, base_tmp):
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
                                     label)
            if not is_bad(again) and again["run"] > 0:
                results[i] = (label, again, out)
                flaky.append((label, data, n))
                break
    return flaky


def first_line(tb):
    """The assertion or error line of a traceback (its last non-blank
    line that isn't a diff marker), shortened."""
    lines = [l.strip() for l in tb.strip().splitlines() if l.strip()]
    for l in lines:
        if l.startswith(("AssertionError", "worker exited")) or "Error:" in l:
            return l[:200]
    return (lines[-1] if lines else "")[:200]


def flaky_entries(flaky):
    """[(test id, error line, traceback)] per failed test of each flaky
    item."""
    out = []
    for label, data, _ in flaky:
        for test_id, tb in data["failures"] + data["errors"]:
            out.append((test_id, first_line(tb), tb))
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


def report(results, wall, jobs, args, names, flaky=()):
    run = skipped = 0
    failures, errors, unexpected, times = [], [], [], {}
    for label, data, output in sorted(results, key=lambda r: r[0]):
        run += data["run"]
        skipped += data["skipped"]
        failures += [(label, *f) for f in data["failures"]]
        errors += [(label, *e) for e in data["errors"]]
        unexpected += [(label, u) for u in data["unexpected"]]
        times.update(data["times"])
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
        print(f"FLAKY: {len(entries)} test(s) failed in the parallel run and "
              "passed when rerun on their own.")
        print("Not counted as failures, but each is a timing or isolation bug:"
              " file it in triage.")
        for test_id, err, _ in entries:
            print(f"  FLAKY {test_id}")
            print(f"        {err}")
            print(f"        {triage_line(test_id, err)}")
        print(f"Logged to {FLAKY_LOG} (scripts/run_tests.py --flaky).")
        # Machine-readable, one per test (pmtool/flaky.py's convention;
        # pm merge files them in triage). Inside the banner, which is what
        # scripts/check.sh prints of a passing run.
        for test_id, err, _ in entries:
            print(f"FLAKY: {' '.join(test_id.split())} :: "
                  f"{' '.join(err.split())}")
        print(bar)

    if not names and not args.serial:
        known = load_times()
        known.update(times)
        save_times(known)
    if args.slowest and times:
        print("-" * 70)
        print(f"slowest {min(args.slowest, len(times))} tests:")
        for test_id, sec in sorted(times.items(),
                                   key=lambda kv: -kv[1])[:args.slowest]:
            print(f"  {sec:6.2f}s  {test_id}")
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
