"""scripts/browser_sweep.py: finding the Chrome test classes (gated ones,
ones under an ``if``, subclasses of gated base classes; never a base class
with no tests, never an ungated class), the summary and exit code with the
runner stubbed, and the temp environment's refusals. No Chrome is started."""
import contextlib
import importlib.util
import io
import os
import shutil
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load():
    name = "pm_browser_sweep"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(
            name, ROOT / "scripts" / "browser_sweep.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
    return sys.modules[name]


bs = load()

FX_A = '''
import os
import unittest

BROWSER = os.environ.get("PM_BROWSER_TESTS") == "1"


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class Gated(unittest.TestCase):
    def test_a(self):
        pass


class Plain(unittest.TestCase):
    def test_b(self):
        pass


@unittest.skipUnless(False, "node not found")
class NodeOnly(unittest.TestCase):
    def test_c(self):
        pass


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class Base(unittest.TestCase):
    def helper(self):
        pass


class Sub(Base):
    def test_d(self):
        pass


class Mixed(unittest.TestCase):
    def test_e(self):
        pass

    @unittest.skipUnless(BROWSER, "Chrome")
    def test_f(self):
        pass


if os.environ.get("PM_BROWSER_TESTS") == "1":
    class UnderIf(unittest.TestCase):
        def test_g(self):
            pass
'''

FX_B = '''
import unittest

from test_fx_a import Base, Gated, Plain


class SubB(Base):
    def test_h(self):
        pass
'''


def out(run, status="OK", extra="", body=""):
    return (body + "-" * 70 + "\n"
            + f"Ran {run} tests in 3.0s (1 processes, serial): {status}{extra}\n")


FAIL_OUT = out(2, "FAILED", " (failures=1)", body=(
    "=" * 70 + "\nFAIL: test_x.TestHeader.test_header  [test_x.TestHeader]\n"
    + "-" * 70 + "\nTraceback (most recent call last):\n"
    "  File \"t.py\", line 3, in test_header\n"
    "AssertionError: 2 != 1 : header wraps at 1024\n"))


class DiscoveryTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        for name, src in (("test_fx_a.py", FX_A), ("test_fx_b.py", FX_B),
                          ("helpers.py", "X = 1\n")):
            Path(self.dir, name).write_text(textwrap.dedent(src))

    def test_fixture_tree(self):
        env = dict(os.environ, PM_BROWSER_TESTS="1")   # the caller's value never matters
        classes, errors = bs.discover(env, tests_dir=self.dir)
        self.assertEqual(errors, [])
        self.assertEqual(classes, ["test_fx_a.Gated", "test_fx_a.Mixed",
                                   "test_fx_a.Sub", "test_fx_a.UnderIf",
                                   "test_fx_b.SubB"])

    def test_import_error_is_reported(self):
        Path(self.dir, "test_fx_c.py").write_text("import no_such_module_xyz\n")
        classes, errors = bs.discover(dict(os.environ), tests_dir=self.dir)
        self.assertEqual([m for m, _ in errors], ["test_fx_c"])
        self.assertIn("test_fx_b.SubB", classes)

    def test_real_suite(self):
        classes, errors = bs.discover(dict(os.environ))
        self.assertEqual(errors, [])
        for base in ("test_qa_fixes_s10_a.ChromeCase", "test_roadmap_view.RoadmapChrome",
                     "test_squad_msg_board.SquadThreadChrome"):
            self.assertNotIn(base, classes)
        for c in ("test_qa_fixes_s10_a.TestAutoReloadInChrome",   # subclasses
                  "test_roadmap_design.TestDesignInChrome",
                  "test_squad_msg_board.TestThreadInChrome",
                  "test_board_pipeline.TestPipelineInChrome",      # under an if
                  "test_rail_room.TestNoResizeObserverLoopInChrome",
                  "test_board_leftovers_4.TestHeaderOneRowInChrome",
                  "test_theme_picker.TestGalleryInChrome"):
            self.assertIn(c, classes)
        self.assertFalse([c for c in classes if c.startswith("tests.qa")
                          or c.split(".")[0] == "test_browser_sweep"])
        self.assertGreater(len(classes), 100)

    def test_select(self):
        names = ["test_a.TestOneInChrome", "test_b.TestTwoInChrome"]
        self.assertEqual(bs.select(names, None), names)
        self.assertEqual(bs.select(names, ["test_b"]), names[1:])
        self.assertEqual(bs.select(names, ["*One*"]), names[:1])
        self.assertEqual(bs.select(names, ["nothing"]), [])


class SweepTest(unittest.TestCase):
    def runner(self, script):
        calls = []

        def run(name):
            calls.append(name)
            return script[name].pop(0)
        return run, calls

    def test_statuses_and_exit_code(self):
        run, calls = self.runner({
            "m.Pass": [(0, out(3))],
            "m.Flaky": [(1, FAIL_OUT), (0, out(2))],
            "m.Fail": [(1, FAIL_OUT), (1, FAIL_OUT)],
            "m.Skip": [(0, out(2, extra=" (skipped=2)"))],
            "m.Crash": [(1, "Traceback\nImportError: boom\n"), (-1, "[browser_sweep] timed out after 1200s")],
        })
        saved = []
        res = bs.sweep(["m.Pass", "m.Flaky", "m.Fail", "m.Skip", "m.Crash", "m.Done"],
                       run, state=lambda r: saved.append(len(r)), skip={"m.Done"})
        by = {r["class"]: r for r in res}
        self.assertEqual([r["class"] for r in res],
                         ["m.Pass", "m.Flaky", "m.Fail", "m.Skip", "m.Crash", "m.Done"])
        self.assertEqual({k: v["status"] for k, v in by.items()},
                         {"m.Pass": "pass", "m.Flaky": "flaky", "m.Fail": "fail",
                          "m.Skip": "skipped", "m.Crash": "fail", "m.Done": "passed earlier"})
        self.assertEqual(calls.count("m.Fail"), 2)
        self.assertEqual(calls.count("m.Pass"), 1)
        self.assertNotIn("m.Done", calls)
        self.assertEqual(by["m.Fail"]["first_failure"],
                         "test_x.TestHeader.test_header: AssertionError: 2 != 1 : header wraps at 1024")
        self.assertIn("ImportError: boom", by["m.Crash"]["first_failure"])
        self.assertEqual(by["m.Pass"]["tests"], 3)
        self.assertEqual(saved, [1, 2, 3, 4, 5])
        self.assertEqual(bs.exit_code(res), 1)
        text = bs.summary(res, 120)
        for line in ("FAIL: m.Fail", "FLAKY: m.Flaky", "6 classes in 2.0 min",
                     "1 pass, 2 fail, 1 flaky, 1 skipped, 1 passed earlier: FAILED"):
            self.assertIn(line, text)

    def test_flaky_alone_exits_0(self):
        run, _ = self.runner({"m.A": [(0, out(1))], "m.B": [(1, FAIL_OUT), (0, out(1))]})
        res = bs.sweep(["m.A", "m.B"], run)
        self.assertEqual(bs.exit_code(res), 0)
        text = bs.summary(res, 60)
        self.assertIn("FLAKY: m.B", text)
        self.assertTrue(text.endswith(": OK"))

    def test_no_tests_run_is_a_failure(self):
        run, _ = self.runner({"m.A": [(1, out(0, "FAILED")), (1, out(0, "FAILED"))]})
        self.assertEqual(bs.exit_code(bs.sweep(["m.A"], run)), 1)

    def test_resume_reads_passes(self):
        state = {"results": {"a": "pass", "b": "fail", "c": "flaky", "d": "skipped"}}
        self.assertEqual(bs.passed_in(state), {"a", "c"})
        self.assertEqual(bs.passed_in({}), set())


class StubRunner:
    """A job's runner: answers from ``script`` and records, per call, the
    class and how many runners were busy at that moment."""

    def __init__(self, script, busy, lock, log):
        self.script, self.busy, self.lock, self.log = script, busy, lock, log
        self.counts = {"launch": 1, "load": 4}
        self.stopped = False

    def __call__(self, name):
        import time
        with self.lock:
            self.busy[0] += 1
            self.log.append((name, self.busy[0]))
            answer = self.script[name].pop(0)
        time.sleep(0.05)
        with self.lock:
            self.busy[0] -= 1
        return answer

    def stop(self):
        self.stopped = True


class ParallelSweepTest(unittest.TestCase):
    def runners(self, script, n):
        import threading
        busy, lock, log = [0], threading.Lock(), []
        return [StubRunner(script, busy, lock, log) for _ in range(n)], log

    def test_results_in_class_order_retry_alone_and_same_statuses(self):
        script = {"m.Pass": [(0, out(3))], "m.Flaky": [(1, FAIL_OUT), (0, out(2))],
                  "m.Fail": [(1, FAIL_OUT), (1, FAIL_OUT)],
                  "m.Skip": [(0, out(2, extra=" (skipped=2)"))],
                  "m.Long": [(0, out(1))], "m.Done": []}
        runners, log = self.runners(script, 3)
        saved = []
        names = ["m.Done", "m.Fail", "m.Flaky", "m.Long", "m.Pass", "m.Skip"]
        res = bs.sweep_parallel(names, runners, state=lambda r: saved.append(len(r)),
                                skip={"m.Done"}, known={"m.Long": 300.0, "m.Pass": 5.0})
        self.assertEqual([r["class"] for r in res], names)
        self.assertEqual({r["class"]: r["status"] for r in res},
                         {"m.Done": "passed earlier", "m.Fail": "fail", "m.Flaky": "flaky",
                          "m.Long": "pass", "m.Pass": "pass", "m.Skip": "skipped"})
        # More than one at once in the first pass; each retry alone, after it.
        first, retries = log[:5], log[5:]
        self.assertGreater(max(b for _, b in first), 1)
        self.assertEqual(sorted(n for n, _ in retries), ["m.Fail", "m.Flaky"])
        self.assertEqual([b for _, b in retries], [1, 1])
        # Not known yet first (it may be long), then the longest known.
        order = [n for n, _ in first]
        self.assertLess(order.index("m.Long"), order.index("m.Pass"))
        self.assertNotIn("m.Done", [n for n, _ in log])
        self.assertEqual(saved[-1], 5)
        by = {r["class"]: r for r in res}
        self.assertEqual(by["m.Fail"]["first_failure"],
                         "test_x.TestHeader.test_header: AssertionError: 2 != 1 : header wraps at 1024")
        self.assertEqual((by["m.Pass"]["launches"], by["m.Pass"]["loads"]), (1, 4))
        self.assertEqual(bs.exit_code(res), 1)
        # The same statuses as the serial sweep gives for the same answers.
        script2 = {"m.Pass": [(0, out(3))], "m.Flaky": [(1, FAIL_OUT), (0, out(2))],
                   "m.Fail": [(1, FAIL_OUT), (1, FAIL_OUT)],
                   "m.Skip": [(0, out(2, extra=" (skipped=2)"))], "m.Long": [(0, out(1))]}
        serial = bs.sweep(names, lambda n: script2[n].pop(0), skip={"m.Done"})
        self.assertEqual([(r["class"], r["status"]) for r in serial],
                         [(r["class"], r["status"]) for r in res])

    def test_a_failed_run_keeps_its_output(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        runner = type("R", (), {"shots_dir": d})()
        res = {"class": "m.A"}
        bs.keep_log(res, runner, "first", (1, "the whole output"))
        self.assertEqual(res["logs"], [os.path.join(d, "m.A.first.log")])
        self.assertEqual(Path(res["logs"][0]).read_text(), "the whole output")
        bs.keep_log(res, object(), "retry", (1, "x"))   # no folder: nothing kept
        self.assertEqual(len(res["logs"]), 1)

    def test_stop_starts_nothing_more(self):
        import threading
        stop = threading.Event()
        stop.set()
        runners, log = self.runners({"m.A": [(0, out(1))]}, 2)
        self.assertEqual(bs.sweep_parallel(["m.A"], runners, stop=stop), [])
        self.assertEqual(log, [])

    def test_schedule(self):
        self.assertEqual(bs.schedule(["a", "b", "c", "d"], {"a": 1.0, "c": 50.0, "d": 9.0}),
                         ["b", "c", "d", "a"])

    def test_default_jobs(self):
        self.assertEqual(bs.default_jobs(10), 3)
        self.assertEqual(bs.default_jobs(64), bs.DEFAULT_JOBS_CAP)
        self.assertEqual(bs.default_jobs(4), 1)
        self.assertEqual(bs.default_jobs(1), 1)

    def test_summary_keeps_its_last_line_and_lists_the_slowest(self):
        res = [{"class": "m.A", "status": "pass", "seconds": 12.0, "tests": 1,
                "first_failure": "", "launches": 1, "loads": 30},
               {"class": "m.B", "status": "fail", "seconds": 80.0, "tests": 1,
                "first_failure": "x: boom", "retry_failure": "x: boom", "launches": 1,
                "loads": 2, "shots": ["/tmp/s/m.B/a.png"], "logs": ["/tmp/s/m.B.first.log"],
                "left_behind": 2}]
        text = bs.summary(res, 600, jobs=3)
        lines = text.splitlines()
        self.assertEqual(lines[-1], "Browser sweep: 2 classes in 10.0 min: 1 pass, 1 fail: FAILED")
        self.assertIn("    screenshot: /tmp/s/m.B/a.png", lines)
        self.assertIn("    output: /tmp/s/m.B.first.log", lines)
        self.assertIn("slowest 2 classes (3 jobs; 2 Chrome launches, 32 page loads in all):", lines)
        self.assertLess(lines.index("     80.0s  m.B  (2 loads)"), lines.index("     12.0s  m.A  (30 loads)"))
        self.assertIn("LEFT BEHIND: m.B left 2 process(es) running after it ended (stopped)", lines)


TIMING_OUT = out(1, "FAILED", " (failures=1)", body=(
    "=" * 70 + "\nFAIL: test_t.TestThemeInChrome.test_switch  [test_t.TestThemeInChrome]\n"
    + "-" * 70 + "\nTraceback (most recent call last):\n"
    "  File \"t.py\", line 9, in test_switch\n"
    "AssertionError: 'Theme: Harbor' not found in 'Mode: dark'\n"))


class ModeRunner:
    """A fake runner (no Chrome) that knows the two modes: ``script[name]``
    is {"plain": [answers without screenshots, in order], "shots": answer
    with them}. Every call is logged as (name, "plain" or "shots"); a run
    with screenshots writes one PNG in its folder, as a test would."""

    def __init__(self, script, shots_dir, calls):
        self.script, self.shots_dir, self.calls = script, shots_dir, calls
        self.shots, self.left, self.counts = None, 0, {"launch": 1, "load": 1}

    def __call__(self, name, keep_shots=False):
        self.calls.append((name, "shots" if keep_shots else "plain"))
        self.shots = None
        if not keep_shots:
            return self.script[name]["plain"].pop(0)
        self.shots = os.path.join(self.shots_dir, name)
        os.makedirs(self.shots, exist_ok=True)
        Path(self.shots, "board-1024.png").write_bytes(b"png")
        return self.script[name]["shots"]

    def with_shots(self, name):
        return self(name, keep_shots=True)

    def stop(self):
        pass


class RetrySameModeTest(unittest.TestCase):
    """The retry runs a failed class the same way as its first run (no
    screenshots); screenshots come from a separate third run whose result
    never changes the verdict: flaky, failed with a timing problem (passes
    only with screenshots), failed everywhere."""

    def script(self):
        return {
            "m.Pass": {"plain": [(0, out(2))]},
            "m.Flaky": {"plain": [(1, FAIL_OUT), (0, out(2))]},
            "m.Timing": {"plain": [(1, TIMING_OUT), (1, TIMING_OUT)], "shots": (0, out(1))},
            "m.Broken": {"plain": [(1, FAIL_OUT), (1, FAIL_OUT)], "shots": (1, FAIL_OUT)},
        }

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.names = ["m.Broken", "m.Flaky", "m.Pass", "m.Timing"]

    def check(self, res, calls):
        by = {r["class"]: r for r in res}
        self.assertEqual({k: v["status"] for k, v in by.items()},
                         {"m.Broken": "fail", "m.Flaky": "flaky", "m.Pass": "pass",
                          "m.Timing": "fail"})
        # The first run and the retry never save screenshots.
        self.assertEqual([m for n, m in calls if n in ("m.Pass", "m.Flaky")], ["plain"] * 3)
        for n in ("m.Timing", "m.Broken"):
            self.assertEqual([m for c, m in calls if c == n], ["plain", "plain", "shots"], n)
            self.assertLess(calls.index((n, "plain")), calls.index((n, "shots")))
        # Flaky: no screenshot run; its summary says how it passed.
        self.assertNotIn("screenshot_run", by["m.Flaky"])
        # Passing with screenshots does not change the verdict.
        self.assertEqual(by["m.Timing"]["screenshot_run"], "pass")
        self.assertNotIn("shots", by["m.Timing"])
        self.assertFalse(os.path.exists(os.path.join(self.dir, "m.Timing")))
        # Failing with screenshots: they and the output are kept.
        self.assertEqual(by["m.Broken"]["screenshot_run"], "fail")
        self.assertEqual(by["m.Broken"]["shots"],
                         [os.path.join(self.dir, "m.Broken", "board-1024.png")])
        self.assertIn(os.path.join(self.dir, "m.Broken.screenshots.log"), by["m.Broken"]["logs"])
        self.assertEqual(bs.exit_code(res), 1)
        lines = bs.summary(res, 60).splitlines()
        timing = lines[lines.index("FAIL: m.Timing"):]
        self.assertEqual(timing[1], "    test_t.TestThemeInChrome.test_switch: "
                                    "AssertionError: 'Theme: Harbor' not found in 'Mode: dark'")
        self.assertEqual(timing[2], "    fails without screenshots, passes with them: a timing "
                                    "problem in the test (saving screenshots adds pauses)")
        broken = lines[lines.index("FAIL: m.Broken"):]
        self.assertEqual(broken[2], "    with screenshots: failed too")
        self.assertEqual(broken[3], "    screenshot: "
                         + os.path.join(self.dir, "m.Broken", "board-1024.png"))
        flaky = lines[lines.index("FLAKY: m.Flaky"):]
        self.assertEqual(flaky[2], "    passed when run again the same way (alone, no screenshots)")
        self.assertEqual(lines[-1], "Browser sweep: 4 classes in 1.0 min: 1 pass, "
                                    "2 fail (1 passing only with screenshots), 1 flaky: FAILED")

    def test_serial(self):
        calls, logged = [], []
        runner = ModeRunner(self.script(), self.dir, calls)
        res = bs.sweep(self.names, runner, log=logged.append)
        self.check(res, calls)
        self.assertIn("    with screenshots: passed: fails without screenshots, passes with them: "
                      "a timing problem in the test (saving screenshots adds pauses)", logged)
        self.assertIn("    screenshot run: m.Broken once more with screenshots "
                      "(alone; does not change the result)", logged)

    def test_parallel(self):
        calls = []
        script = self.script()
        runners = [ModeRunner(script, self.dir, calls) for _ in range(3)]
        res = bs.sweep_parallel(self.names, runners)
        self.check(res, calls)

    def test_flaky_alone_still_exits_0(self):
        calls = []
        script = {"m.Flaky": self.script()["m.Flaky"]}
        res = bs.sweep(["m.Flaky"], ModeRunner(script, self.dir, calls))
        self.assertEqual(bs.exit_code(res), 0)
        self.assertEqual(calls, [("m.Flaky", "plain"), ("m.Flaky", "plain")])

    def test_no_screenshot_run_after_a_retry_that_timed_out(self):
        calls = []
        hung = (-1, "[browser_sweep] timed out after 960s")
        script = {"m.Hung": {"plain": [hung, hung]}}
        res = bs.sweep(["m.Hung"], ModeRunner(script, self.dir, calls))
        self.assertEqual(calls, [("m.Hung", "plain"), ("m.Hung", "plain")])
        self.assertEqual((res[0]["status"], res[0]["screenshot_run"]), ("fail", "not run"))
        self.assertIn("    no screenshot run: the retry timed out",
                      bs.summary(res, 60).splitlines())


HUNG = """Thread 0x0000000170e2f000 (most recent call first):
  File "/usr/lib/python3/threading.py", line 359 in wait
  File "/usr/lib/python3/socketserver.py", line 235 in serve_forever

Current thread 0x00000001f1c0c240 (most recent call first):
  File "%(root)s/scripts/board_shots.py", line 404 in recv_text
  File "%(root)s/scripts/board_shots.py", line 438 in call
  File "%(root)s/tests/test_board_leftovers_3.py", line 229 in js
  File "%(root)s/tests/test_board_leftovers_3.py", line 234 in wait
  File "%(root)s/tests/test_header_tablet_widths.py", line 175 in test_the_disclosure_holds_the_pickers
  File "/usr/lib/python3/unittest/case.py", line 606 in _callTestMethod

[run_tests] timed out after 900s
"""


class TimeoutTest(unittest.TestCase):
    def test_where_a_hung_class_waited(self):
        text = HUNG % {"root": str(ROOT)}
        status, run, first = bs.parse(-1, text)
        self.assertEqual(status, "fail")
        src = (ROOT / "tests" / "test_header_tablet_widths.py").read_text().splitlines()[174].strip()
        self.assertEqual(first, ("timed out after 900s, waiting in tests/test_header_tablet_widths.py:175"
                                 " in test_the_disclosure_holds_the_pickers: " + src
                                 + " (innermost: board_shots.py:404 in recv_text)")[:300])

    def test_timeout_without_tracebacks(self):
        self.assertEqual(bs.parse(-1, "noise\n[browser_sweep] timed out after 960s\n")[2],
                         "timed out after 960s")

    def test_run_tests_dumps_tracebacks_before_killing(self):
        # A unit still running at its timeout prints where it waits.
        rt = bs.run_tests_mod()
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        script = Path(d, "hang.py")
        script.write_text("import faulthandler, signal, time\n"
                          "faulthandler.register(signal.SIGUSR1, all_threads=True)\n"
                          "def waiting_here():\n    time.sleep(60)\n"
                          "print('started', flush=True)\nwaiting_here()\n")
        output, rc = rt._spawn_unit([sys.executable, str(script)], Path(d), dict(os.environ),
                                    False, timeout=2)
        self.assertEqual(rc, -1)
        self.assertIn("in waiting_here", output)
        self.assertIn("[run_tests] timed out after 2s", output)


class LeftoverTest(unittest.TestCase):
    def test_matches_by_the_jobs_folder_only(self):
        top = "/var/x/pm-sweep.abc"
        env = {"PM_CHROME_ROOT": top + "/chrome"}
        procs = [(10, "python3 " + top + "/tmp/co/bin/pm serve --detached"),
                 (11, "python3 bin/pm serve"),
                 (12, "Google Chrome --user-data-dir=/var/x/pm-sweep.abcd/chrome/p"),
                 (13, "Google Chrome Helper"),
                 (os.getpid(), "python3 " + top + "/me")]
        cwds = {11: top + "/tmp/unit-1", 13: "/Users/me"}
        self.assertEqual([p for p, _ in bs.leftovers(env, procs, cwds)], [10, 11])
        self.assertEqual(bs.leftovers({}, procs, cwds), [])


class EnvTest(unittest.TestCase):
    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_make_env_is_temp_and_outside_the_home(self):
        caller = dict(os.environ, HOME=os.path.join(self.dir, "me"),
                      TMPDIR=os.path.join(self.dir, "tmp") + "/")
        os.makedirs(caller["TMPDIR"])
        env, tmp = bs.make_env(caller)
        self.addCleanup(shutil.rmtree, tmp, True)
        for k in ("HOME", "PM_HOME", "PM_DB", "PM_CHROME_ROOT", "TMPDIR"):
            self.assertTrue(env[k].startswith(tmp + os.sep), k)
            self.assertNotIn("//", env[k])
        self.assertEqual(env["PM_BROWSER_TESTS"], "1")
        self.assertIsNone(bs.env_problem(env, caller))

    def test_refuses_a_temp_folder_in_the_home(self):
        home = os.path.join(self.dir, "me")
        os.makedirs(os.path.join(home, "tmp"))
        caller = dict(os.environ, HOME=home, TMPDIR=os.path.join(home, "tmp"))
        with self.assertRaises(SystemExit) as cm:
            bs.make_env(caller)
        self.assertIn("refusing to run", str(cm.exception))
        self.assertEqual(os.listdir(os.path.join(home, "tmp")), [])

    def test_refuses_unset_or_relative(self):
        caller = dict(os.environ, HOME=os.path.join(self.dir, "me"))
        env = {"HOME": "rel/home", "PM_HOME": self.dir, "PM_DB": self.dir + "/pm.db",
               "PM_CHROME_ROOT": self.dir, "TMPDIR": self.dir}
        self.assertIn("HOME", bs.env_problem(env, caller))
        env["HOME"] = self.dir
        del env["PM_DB"]
        self.assertIn("PM_DB", bs.env_problem(env, caller))

    def test_state_in_repo_refused(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()) as err:
            bs.main(["--state", str(ROOT / "sweep.json"), "--list"])
        self.assertIn("--state must be outside the repo", err.getvalue())


if __name__ == "__main__":
    unittest.main()
