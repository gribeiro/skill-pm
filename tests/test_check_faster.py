"""What makes scripts/check.sh faster must not change what it runs or
what a test sees: the reused CLI parser (pmtool.cli._parser_for) and the
fork server of scripts/run_tests.py (task check-faster-again)."""

import argparse
import importlib.util
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from pmtool import cli

ROOT = Path(__file__).resolve().parent.parent

spec = importlib.util.spec_from_file_location(
    "run_tests_for_speed", ROOT / "scripts" / "run_tests.py")
rt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rt)


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = mock.patch.dict(os.environ, {
            "PM_DB": os.path.join(self.tmp, "pm.db"),
            "PM_HOME": os.path.join(self.tmp, "home")})
        env.start()
        self.addCleanup(env.stop)
        cwd = os.getcwd()
        os.chdir(self.tmp)
        self.addCleanup(os.chdir, cwd)

    def pm(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = cli.main(list(argv))
        self.assertEqual(rc, 0, err.getvalue())
        return out.getvalue()


class ParserReuse(Tmp):
    def setUp(self):
        super().setUp()
        # As in a fresh process: no plugin would mount (a plugin kernel
        # left by another test in this process would make it rebuild).
        p = mock.patch.object(cli, "_plugins_wanted", lambda argv: False)
        p.start()
        self.addCleanup(p.stop)

    def counting(self):
        calls = []
        real = cli.build_parser

        def build(*a, **kw):
            calls.append(kw.get("plugins"))
            return real(*a, **kw)
        p = mock.patch.object(cli, "build_parser", build)
        p.start()
        self.addCleanup(p.stop)
        cli._PARSER_CACHE.clear()
        self.addCleanup(cli._PARSER_CACHE.clear)
        return calls

    def test_built_once_while_no_plugin_mounts(self):
        calls = self.counting()
        self.pm("-p", "demo", "task", "add", "a", "A")
        self.pm("-p", "demo", "task", "add", "b", "B", "--label", "x")
        listed = json.loads(self.pm("--json", "-p", "demo", "task", "list"))
        self.assertEqual(sorted(t["slug"] for t in listed["tasks"]),
                         ["a", "b"])
        self.assertEqual(calls, [False])

    def test_a_list_default_is_never_shared(self):
        # --label is action="append" with default=[]: a command that
        # changes its list must not change the next call's default.
        parser, shared = cli._parser_for(["task", "add", "a", "A"], True)
        args = parser.parse_args(["task", "add", "a", "A"])
        cli._fresh_defaults(args, shared)
        self.assertEqual(args.label, [])
        args.label.append("leaked")
        again = parser.parse_args(["task", "add", "a", "A"])
        cli._fresh_defaults(again, shared)
        self.assertEqual(again.label, [])
        # Through main as well: b gets no label from a's call.
        self.pm("-p", "demo", "task", "add", "a", "A", "--label", "one")
        out = json.loads(self.pm("--json", "-p", "demo", "task", "add",
                                 "b", "B"))
        self.assertEqual(out["labels"], [])

    def test_rebuilt_when_the_command_modules_change(self):
        calls = self.counting()
        self.pm("-p", "demo", "status")
        with mock.patch.object(cli, "PLUGINS", list(cli.PLUGINS)[:-1]):
            self.pm("-p", "demo", "status")
        self.pm("-p", "demo", "status")
        self.assertEqual(calls, [False, False, False])

    def test_built_fresh_each_time_when_plugins_mount(self):
        calls = self.counting()
        with mock.patch.object(cli, "_plugins_wanted", lambda argv: True), \
                mock.patch.object(cli, "_mount_plugins", lambda sub, argv:
                                  None):
            self.pm("-p", "demo", "status")
            self.pm("-p", "demo", "status")
        self.assertEqual(calls, [True, True])

    def test_same_help_and_parse_as_a_fresh_parser(self):
        def helps(p):
            out = [p.format_help()]
            for a in p._actions:
                if isinstance(a, argparse._SubParsersAction):
                    for sp in a.choices.values():
                        out += helps(sp)
            return out
        cached, shared = cli._parser_for([], True)
        fresh = cli.build_parser([])
        self.assertEqual(helps(cached), helps(fresh))
        for argv in (["-p", "x", "status"], ["task", "list", "--json"],
                     ["task", "add", "s", "T", "--dep", "a", "b"]):
            a, b = vars(cached.parse_args(argv)), vars(fresh.parse_args(argv))
            self.assertEqual({k: v for k, v in a.items() if k != "func"},
                             {k: v for k, v in b.items() if k != "func"})
            # The same handler (some are wrappers made per build).
            self.assertEqual((a["func"].__module__, a["func"].__qualname__),
                             (b["func"].__module__, b["func"].__qualname__))


class ForkServer(unittest.TestCase):
    """A child forked by the fork server looks like one started from
    scratch: its own cwd, TMPDIR, PM_DB and PM_HOME, empty stdin, the
    child's argv, its output captured, atexit handlers run; and two
    children can't see each other's files."""

    def setUp(self):
        self.base = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.base, True)
        if rt._no_fork_reason():
            self.skipTest(rt._no_fork_reason())

    def probe(self, out, others=()):
        env = {"FORK_PROBE_OUT": out, "FORK_PROBE_OTHERS": json.dumps(
            list(others))}
        with mock.patch.dict(os.environ, env):
            label, data, output = rt.run_unit(["fork_probe.Probe"], 1,
                                              self.base, "probe")
        self.assertEqual((data["run"], data["failures"], data["errors"]),
                         (1, [], []), output)
        self.assertIn("probe says hello", output)
        self.assertTrue(os.path.exists(out + ".atexit"))
        with open(out) as f:
            return json.load(f)

    def test_forked_child_matches_a_spawned_one(self):
        spawned = self.probe(os.path.join(self.base, "spawned.json"))
        server = rt.ForkServer()
        self.addCleanup(server.close)
        with mock.patch.object(rt, "_FORK", server):
            one = self.probe(os.path.join(self.base, "one.json"))
            two = self.probe(os.path.join(self.base, "two.json"),
                             others=[one["mine"]])
        self.assertIsNotNone(server.proc, "the fork server was used")
        for got in (one, two):
            for key in ("tmpdir_env", "pm_db", "pm_home", "cwd", "mine"):
                # Per work item: a directory of its own, like the spawned.
                self.assertNotEqual(got[key], spawned[key], key)
            self.assertEqual(got["gettempdir"],
                             os.path.realpath(got["tmpdir_env"]))
            self.assertEqual(got["cwd"],
                             os.path.dirname(os.path.realpath(got["pm_db"])))
            self.assertEqual((got["argv1"], got["stdin_empty"]),
                             (spawned["argv1"], spawned["stdin_empty"]))
        self.assertEqual(spawned["argv1"], ["--child"])
        self.assertTrue(spawned["stdin_empty"])
        self.assertNotEqual(one["tmpdir_env"], two["tmpdir_env"])
        self.assertFalse(two["sees_others"])

    def test_falls_back_to_spawning_when_the_server_is_gone(self):
        server = rt.ForkServer()
        server.close()
        with mock.patch.object(rt, "_FORK", server):
            got = self.probe(os.path.join(self.base, "after.json"))
        self.assertTrue(got["stdin_empty"])


class CommittedRepoTemplate(unittest.TestCase):
    """tests/repo_template.init_repo_committed: the same repo as init +
    commit, a copy per caller, and the template never changes."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": os.devnull,
                                           "GIT_CONFIG_NOSYSTEM": "1"})
        env.start()
        self.addCleanup(env.stop)

    def git(self, repo, *args):
        return subprocess.run(["git", "-C", repo] + list(args), check=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True).stdout.strip()

    def test_copies_are_independent_and_the_template_unchanged(self):
        from tests import repo_template
        a = repo_template.init_repo_committed(
            os.path.join(self.tmp, "a"), "README", "hi\n", "init")
        b = repo_template.init_repo_committed(
            os.path.join(self.tmp, "b"), "README", "hi\n", "init")
        tpl = [p for k, p in repo_template._COMMITTED.items()
               if k[:4] == ("main", "README", "hi\n", "init")][0]
        head = self.git(tpl, "rev-parse", "HEAD")
        for repo in (a, b):
            self.assertEqual(self.git(repo, "log", "--format=%s"), "init")
            self.assertEqual(self.git(repo, "status", "--porcelain"), "")
            self.assertEqual(self.git(repo, "symbolic-ref", "HEAD"),
                             "refs/heads/main")
            self.assertEqual(self.git(repo, "config", "user.name"),
                             "Test User")
            with open(os.path.join(repo, "README")) as f:
                self.assertEqual(f.read(), "hi\n")
        with open(os.path.join(a, "new.txt"), "w") as f:
            f.write("only in a\n")
        self.git(a, "add", "new.txt")
        self.git(a, "commit", "-q", "-m", "a's own")
        self.git(a, "branch", "side")
        self.assertFalse(os.path.exists(os.path.join(b, "new.txt")))
        self.assertEqual(self.git(b, "log", "--format=%s"), "init")
        self.assertEqual(self.git(b, "branch", "--format=%(refname:short)"),
                         "main")
        self.assertEqual(self.git(tpl, "rev-parse", "HEAD"), head)
        self.assertEqual(self.git(tpl, "status", "--porcelain"), "")
        c = repo_template.init_repo_committed(
            os.path.join(self.tmp, "c"), "README", "hi\n", "init")
        self.assertEqual(self.git(c, "log", "--format=%s"), "init")


class ServerStopWaitsForRequests(unittest.TestCase):
    """ServerTestCase's cleanup waits for request threads still running
    after their reply, so none writes into a temp dir being removed (the
    test_labels flake seen while measuring this task)."""

    def test_wait_idle_waits_for_a_late_handler(self):
        import socket
        import threading
        import time
        from pmtool import server
        from test_server import _track_handlers
        srv = server.BoardServer("127.0.0.1", 0)
        done, go = [], threading.Event()

        def slow(request, client_address):
            go.wait(30)   # still working when the server is stopped
            time.sleep(0.2)
            done.append(True)
            srv.shutdown_request(request)
        srv.process_request_thread = slow
        handlers = _track_handlers(srv)
        t = threading.Thread(target=srv.serve_forever, args=(0.05,),
                             daemon=True)
        t.start()
        socket.create_connection(("127.0.0.1", srv.port), timeout=5).close()
        deadline = time.monotonic() + 10
        while not handlers.active and time.monotonic() < deadline:
            time.sleep(0.01)
        srv.shutdown()
        srv.server_close()
        t.join(5)
        self.assertEqual(done, [])
        go.set()
        handlers.wait_idle(10)
        self.assertEqual((done, handlers.active), ([True], 0))


class SameTests(unittest.TestCase):
    def test_list_is_the_serial_suite(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(rt.main(["--list"]), 0)
        ids = out.getvalue().split()
        self.assertGreater(len(ids), 2000)
        self.assertEqual(ids, sorted(ids))
        self.assertIn("test_check_faster.SameTests.test_list_is_the_serial_"
                      "suite", ids)


if __name__ == "__main__":
    unittest.main()
