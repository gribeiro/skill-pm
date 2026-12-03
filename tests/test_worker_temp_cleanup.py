"""Exercise worker cleanup only on directories made inside a private fixture."""

from contextlib import ExitStack, redirect_stderr, redirect_stdout
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest import mock

from scripts import worker_temp_cleanup as cleanup


class WorkerTempCleanupTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        system = cleanup.system_temp().resolve(strict=True)
        runner_tmp = Path(tempfile.gettempdir()).resolve()
        cls.fixture_parent = runner_tmp if runner_tmp.is_relative_to(system) else system

    def setUp(self):
        fixture = tempfile.TemporaryDirectory(prefix="worker-cleanup-test-",
                                              dir=self.fixture_parent)
        self.addCleanup(fixture.cleanup)
        self.fixture = Path(fixture.name).resolve()
        self.root = self.fixture / "temp"
        self.root.mkdir()
        self.outside = self.fixture / "outside"
        self.outside.mkdir()

    def folder(self, name="pmwork.test", root=None, *, age=0):
        path = (root or self.root) / name
        path.mkdir()
        (path / "marker").write_text("keep me")
        old = time.time() - age * 3600
        os.utime(path, (old, old))
        return path

    def run_cleanup(self, *args, root=None, **patches):
        output = io.StringIO()
        errors = io.StringIO()
        patches.setdefault("live_commands", mock.Mock(
            side_effect=AssertionError("This test did not expect a process listing")))
        with ExitStack() as stack:
            stack.enter_context(redirect_stdout(output))
            stack.enter_context(redirect_stderr(errors))
            stack.enter_context(mock.patch.multiple(cleanup, **patches))
            status = cleanup.main(["--test-root", str(root or self.root),
                                   *map(str, args)])
        return status, output.getvalue(), errors.getvalue()

    def assert_refusal(self, args, reason, **kwargs):
        status, out, err = self.run_cleanup(*args, **kwargs)
        self.assertEqual((status, out), (1, ""))
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertTrue(err.startswith("Refusing cleanup because "), err)
        self.assertTrue(err.endswith(".\n"), err)
        self.assertIn(reason, err)

    def test_cli_removes_tree_with_internal_links(self):
        path = self.folder()
        inner = path / "inner"
        inner.mkdir()
        (inner / "relative").symlink_to("../marker")
        (path / "absolute").symlink_to(inner)
        os.link(path / "marker", inner / "hardlink")
        result = subprocess.run([sys.executable, cleanup.__file__, "--test-root",
                                 str(self.root), str(path)],
                                capture_output=True, text=True, timeout=30)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertFalse(path.exists())

    def test_wrong_name_nested_and_outside_paths(self):
        invalid = [self.root, self.folder("ordinary"), self.folder("pmwork."),
                   self.folder(root=self.folder("parent")),
                   self.folder(root=self.outside)]
        alias = self.root / "alias"
        alias.symlink_to(self.outside, target_is_directory=True)
        invalid.append(alias / "pmwork.test")
        for path in invalid:
            with self.subTest(path=path):
                self.assert_refusal([path], "directly in the temp root")
                self.assertTrue(path.exists())

    def test_invalid_test_roots_and_environment(self):
        # A mock OS root lets the outside case use a path we created too.
        system_temp = mock.Mock(return_value=self.root)
        alias = self.fixture / "alias"
        alias.symlink_to(self.outside, target_is_directory=True)
        for root in [self.root, self.outside, alias, self.folder().joinpath("marker")]:
            with self.subTest(root=root):
                self.assert_refusal(["--stale", 1], "test root must be",
                                    root=root, system_temp=system_temp)
        path = self.folder(root=self.outside)
        with mock.patch.dict(os.environ, dict.fromkeys(("TMPDIR", "TEMP", "TMP"),
                                                        str(self.outside))):
            with redirect_stderr(io.StringIO()) as errors:
                self.assertEqual(cleanup.main([str(path)]), 1)
            self.assertIn("directly in the temp root", errors.getvalue())
        self.assertTrue(path.is_dir())

    def test_accounts_home_pm_homes_and_checkout_are_protected(self):
        home = self.folder("pmwork.account")
        for name in (".skillpm", ".servicepm", ".claude/pm"):
            (home / name).mkdir(parents=True)
        repo = self.folder("pmwork.checkout")
        script = repo / "scripts" / "worker_temp_cleanup.py"
        script.parent.mkdir()
        script.touch()
        with mock.patch.object(cleanup.pwd, "getpwuid",
                               return_value=SimpleNamespace(pw_dir=str(home))):
            self.assert_refusal([home], "overlaps the account home")
            for name in (".skillpm", ".servicepm", ".claude/pm"):
                self.assert_refusal([home / name], "directly in the temp root")
                self.assertTrue((home / name).is_dir())
        self.assert_refusal([repo], "overlaps the account home", __file__=str(script))
        self.assertTrue(script.is_file())

    def test_symlink_at_root_even_when_its_target_is_eligible(self):
        target = self.folder("pmwork.target")
        link = self.root / "pmwork.link"
        link.symlink_to(target, target_is_directory=True)
        self.assert_refusal([str(link) + "/"], "without a symlink at its root")
        self.assertTrue(link.is_symlink())
        self.assertTrue((target / "marker").exists())

    def test_file_and_missing_directory(self):
        path = self.root / "pmwork.file"
        path.touch()
        self.assert_refusal([path], "must be a directory")
        self.assert_refusal([self.root / "pmwork.missing"], "could not be checked")
        self.assertTrue(path.is_file())

    def test_owner_must_match(self):
        path = self.folder()
        with mock.patch.object(cleanup.os, "getuid", return_value=os.getuid() + 1), \
             mock.patch.object(cleanup.pwd, "getpwuid",
                               return_value=SimpleNamespace(pw_dir=str(self.outside))):
            self.assert_refusal([path], "belongs to another user")
        self.assertTrue((path / "marker").exists())

    def test_escaping_symlinks_are_refused_before_any_removal(self):
        path = self.folder()
        bridge = self.outside / "returns-inside"
        bridge.symlink_to(path)
        inner = path / "inner"
        inner.mkdir()
        (inner / "shortcut").symlink_to("..")
        for dest in (str(self.outside), "../../outside",
                     str(bridge / "marker"), "shortcut/../outside"):
            link = inner / "escape"
            with self.subTest(dest=dest):
                link.symlink_to(dest)
                self.assert_refusal([path], "leads outside")
                self.assertTrue(link.is_symlink())
                self.assertEqual((path / "marker").read_text(), "keep me")
                link.unlink()

    def test_broken_and_cyclic_links_are_refused(self):
        path = self.folder()
        link = path / "link"
        for dest, reason in (("missing", "could not be checked"),
                             ("link", "chain could not be resolved")):
            with self.subTest(dest=dest):
                link.symlink_to(dest)
                self.assert_refusal([path], reason)
                self.assertTrue((path / "marker").exists())
                link.unlink()

    def test_refuses_to_cross_a_filesystem_boundary(self):
        path = self.folder()
        real_stat = os.stat

        def stat_other_device(name, *args, **kwargs):
            info = real_stat(name, *args, **kwargs)
            if name == "marker":
                return SimpleNamespace(st_dev=info.st_dev + 1)
            return info

        with mock.patch.object(cleanup.os, "stat", side_effect=stat_other_device):
            self.assert_refusal([path], "crosses a filesystem boundary")
        self.assertTrue((path / "marker").exists())

    def test_refuses_a_directory_replaced_between_inspection_and_removal(self):
        path = self.folder()
        target = self.folder("target", root=self.outside)
        with cleanup.open_root(self.root) as root_fd:
            with cleanup.candidate(path, self.root, root_fd) as opened:
                moved = path.rename(self.root / "moved")
                path.symlink_to(target)
                with self.assertRaisesRegex(cleanup.Refusal, "changed during cleanup"):
                    cleanup.remove(path, root_fd, opened)
        self.assertTrue((target / "marker").exists())
        self.assertTrue((moved / "marker").exists())

    def test_refuses_new_entries_added_in_a_child_directory(self):
        path = self.folder()
        inner = path / "inner"
        inner.mkdir()
        with cleanup.open_root(self.root) as root_fd:
            with cleanup.candidate(path, self.root, root_fd) as opened:
                (inner / "new").symlink_to(self.outside)
                with self.assertRaisesRegex(cleanup.Refusal, "changed during cleanup"):
                    cleanup.remove(path, root_fd, opened)
        self.assertTrue((inner / "new").is_symlink())

    def test_sweep_filters_lists_and_applies_only_inside_fixture(self):
        stale = self.folder("pmwork.stale", age=3)
        fresh = self.folder("pmwork.fresh")
        live = self.folder("pmwork.live", age=3)
        ordinary = self.folder("ordinary", age=3)
        escaped = self.folder("pmwork.escaped\nname", age=3)
        outside = self.folder("pmwork.outside", root=self.outside, age=3)
        link = self.root / "pmwork.link"
        link.symlink_to(outside)
        escape = self.folder("pmwork.escape")
        (escape / "link").symlink_to(outside)
        old = time.time() - 3 * 3600
        os.utime(escape, (old, old))
        listing = mock.Mock(return_value=[f"worker --file=/tmp/{live.name}/marker"])
        self.assertEqual(self.run_cleanup("--stale", 2, live_commands=listing),
                         (0, str(stale) + "\n", ""))
        self.assertTrue(stale.is_dir())
        self.assertEqual(self.run_cleanup("--stale", 2, "--apply", live_commands=listing),
                         (0, str(stale) + "\n", ""))
        self.assertFalse(stale.exists())
        for kept in [fresh, live, ordinary, escaped, outside, escape, link]:
            self.assertTrue(kept.exists(), kept)

    def test_sweep_rechecks_processes_before_removal(self):
        path = self.folder(age=3)
        listing = mock.Mock(side_effect=[["other"], [f"worker {path}"]])
        self.assertEqual(self.run_cleanup("--stale", 2, "--apply", live_commands=listing),
                         (0, "", ""))
        self.assertTrue(path.exists())

    def test_sweep_keeps_every_folder_if_either_listing_is_incomplete(self):
        paths = [self.folder("pmwork.first", age=3),
                 self.folder("pmwork.second", age=3)]
        for apply, snapshots in (((), [None]), (("--apply",), [None]),
                                  (("--apply",), [["other"], None])):
            with self.subTest(apply=apply, snapshots=snapshots):
                listing = mock.Mock(side_effect=snapshots)
                self.assertEqual(self.run_cleanup("--stale", 2, *apply, live_commands=listing),
                                 (0, "", "The process list was incomplete and nothing was removed.\n"))
                self.assertEqual(listing.call_count, len(snapshots))
                for path in paths:
                    self.assertTrue((path / "marker").exists())

    def test_sweep_refuses_a_failed_process_list(self):
        path = self.folder(age=3)
        failure = subprocess.TimeoutExpired("ps", 10)
        for snapshots in ([failure], [["other"], failure]):
            with self.subTest(snapshots=snapshots):
                self.assert_refusal(["--stale", 2, "--apply"], "process list",
                                    live_commands=mock.Mock(side_effect=snapshots))
                self.assertTrue((path / "marker").exists())

    def test_ps_observes_a_live_child(self):
        path = self.folder("pmwork." + self.fixture.name)
        code = ("import os, sys, time\n"
                "parent = int(sys.argv[1])\n"
                "deadline = time.monotonic() + 45\n"
                "while os.getppid() == parent and time.monotonic() < deadline:\n"
                "    time.sleep(0.1)\n")
        with subprocess.Popen([sys.executable, "-c", code, str(os.getpid()), str(path)]) as child:
            deadline = time.monotonic() + 5
            reason = "ps did not show the child's full command before the deadline"
            try:
                while time.monotonic() < deadline:
                    try:
                        commands = cleanup.live_commands()
                    except (cleanup.Refusal, OSError, subprocess.SubprocessError) as exc:
                        reason = f"ps did not provide a usable listing: {exc}"
                    else:
                        if commands is not None and any(str(path) in cmd for cmd in commands):
                            return
                        if commands is None:
                            reason = "ps kept returning incomplete process listings"
                    time.sleep(0.1)
                self.skipTest(reason)
            finally:
                if child.poll() is None:
                    child.terminate()
                child.wait(timeout=10)

    def test_process_list_returns_none_after_three_incomplete_snapshots(self):
        for row in ("42 S (Python)\n", "42 S\n"):
            with self.subTest(row=row):
                incomplete = subprocess.CompletedProcess("ps", 0, row, "")
                with mock.patch.object(cleanup.subprocess, "run", return_value=incomplete) as run:
                    self.assertIsNone(cleanup.live_commands())
                self.assertEqual(run.call_count, 3)

    def test_process_list_refuses_invalid_output(self):
        for output, error in (("", ""), ("invalid row\n", ""), ("42 S worker\n", "ps error")):
            with self.subTest(output=output, error=error):
                result = subprocess.CompletedProcess("ps", 0, output, error)
                with mock.patch.object(cleanup.subprocess, "run", return_value=result):
                    with self.assertRaisesRegex(cleanup.Refusal, "process list could not be read"):
                        cleanup.live_commands()

    def test_process_list_retries_unreadable_command_line(self):
        incomplete = subprocess.CompletedProcess("ps", 0, "42 S (Python)\n", "")
        complete = subprocess.CompletedProcess("ps", 0, "42 S worker pmwork.test\n", "")
        with mock.patch.object(cleanup.subprocess, "run",
                               side_effect=[incomplete, complete]) as run:
            self.assertEqual(cleanup.live_commands(), ["worker pmwork.test"])
        self.assertEqual(run.call_count, 2)

    def test_bad_usage_has_one_refusal_sentence(self):
        for args in ((), ("--stale", "not-hours"), ("--stale", "nan"),
                     ("--stale", "inf"), ("--stale", "-1"), ("--apply",)):
            with self.subTest(args=args):
                self.assert_refusal(args, "Refusing cleanup")


if __name__ == "__main__":
    unittest.main()
