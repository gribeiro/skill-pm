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
