"""The example plugin ``examples/plugins/hello`` (docs/plugins/authoring.md)
works as documented: its manifest is valid, the kernel mounts it, ``pm
hello`` runs, its hook sees committed ``task_add`` events, its route answers
on a real board server and its board module is listed and served.

Every test copies the example into a temp ``PM_HOME`` (as ``pm plugin add``
does), so nothing is written into ``examples/``.
"""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys

from pmtool import cli, db, plugin_trust
from pmtool.plugins import boot
from pmtool.plugins import kernel as kernel_mod
from pmtool.plugins import manifest as manifest_mod
from pmtool.plugins import state as state_mod
from tests.test_plugin_board import BoardPluginTestCase
from tests.test_plugin_support import PluginTestCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLE = os.path.join(ROOT, "examples", "plugins", "hello")
PM = os.path.join(ROOT, "bin", "pm")


class HelloMixin:
    def install(self, enable=True):
        root = os.path.join(self.user, "hello")
        shutil.copytree(EXAMPLE, root, ignore=shutil.ignore_patterns(
            "__pycache__", "*.pyc"))
        if enable:
            self.enable_hello()
        return root

    def enable_hello(self):
        """The enable record `pm plugin enable hello` writes."""
        conn = db.connect()
        try:
            state_mod.enable(conn, manifest_mod.load(
                os.path.join(self.user, "hello"), "user"))
        finally:
            conn.close()

    def pm(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main(list(argv) + ["--repo", self.repo, "-p", "demo"])
        return rc, out.getvalue(), err.getvalue()

    def ok(self, *argv):
        rc, out, err = self.pm(*argv)
        self.assertEqual(rc, 0, "pm %s: %s%s" % (argv, out, err))
        return out

    def greetings(self):
        path = os.path.join(self.home, "plugin-data", "hello", "greeted.jsonl")
        try:
            with open(path, encoding="utf-8") as f:
                return [json.loads(line) for line in f if line.strip()]
        except FileNotFoundError:
            return []


class TestHelloInTheKernel(HelloMixin, PluginTestCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(boot.reset)

    def test_manifest_is_valid(self):
        m = manifest_mod.load(self.install(enable=False), "user")
        self.assertEqual((m.name, m.version, m.entry), ("hello", "1.0.0",
                                                         "plugin.py"))
        self.assertEqual(m.warnings, [])
        self.assertEqual(m.provides["commands"], ["hello"])
        self.assertEqual(m.provides["hooks"], ["event:task_add"])
        self.assertEqual(m.route_keys, {("GET", "greeted")})
        self.assertEqual(m.provides["static"], ["hello.js"])

    def test_mounts_and_registers_everything(self):
        self.install()
        k = self.kernel()
        self.assertEqual(k.load(), ["hello"])
        self.assertEqual([r.name for r in k.commands()], ["hello"])
        self.assertEqual([r.plugin for r in k.event_hooks("task_add")],
                         ["hello"])
        self.assertEqual(k.event_hooks("status"), [])
        self.assertIsNotNone(k.find_route("hello", "GET", ["greeted"]))
        self.assertEqual([r.url for r in k.static_files()],
                         ["/x/hello/hello.js"])

    def test_command_runs(self):
        self.install()
        # pm --help opens no database, so it can't list plugin commands
        # (install_guard); the command's own help can.
        self.assertNotIn("hello", self.ok("--help").split("\n\n")[2])
        self.assertIn("[plugin hello] say hello", self.ok("hello", "--help"))
        self.assertEqual(self.ok("hello", "Ada").strip(),
                         "Hello, Ada! 0 new task(s) greeted in demo.")
        self.assertEqual(json.loads(self.ok("hello", "--json")),
                         {"name": "world", "project": "demo", "greeted": 0})

    def test_hook_sees_committed_task_add(self):
        self.install()
        self.ok("task", "add", "first", "First task")
        rows = self.greetings()
        self.assertEqual([(r["task_id"], r["project"], r["slug"])
                          for r in rows], [("demo--first", "demo", "first")])
        # A refused add commits nothing, so the hook doesn't run.
        rc, _, err = self.pm("task", "add", "first", "Again")
        self.assertEqual(rc, 2, err)
        # Other event kinds don't reach it.
        self.ok("task", "move", "first", "in_progress")
        self.assertEqual(len(self.greetings()), 1)
        self.assertEqual(json.loads(self.ok("hello", "--json"))["greeted"], 1)
        self.assertIn("[hello] greeted demo--first", self.read_log())

    def test_off_without_enable_or_with_no_plugins(self):
        self.install(enable=False)
        rc, _, err = self.pm("hello")
        self.assertEqual(rc, 2)
        self.assertIn("invalid choice: 'hello'", err)
        self.enable_hello()
        rc, _, err = self.pm("--no-plugins", "hello")
        self.assertEqual(rc, 2)
        self.assertIn("invalid choice: 'hello'", err)


class TestHelloOnTheBoard(HelloMixin, BoardPluginTestCase):
    def test_route_and_board_module(self):
        self.install()
        self.ok("task", "add", "greet-me", "Greet me")
        kernel_mod.reset()  # the CLI's kernel; the server mounts its own
        self.assertEqual(
            self.json("GET", "/api/x/hello/greeted")["greeted"][0]["task_id"],
            "demo--greet-me")
        self.assertEqual(
            self.json("GET", "/api/x/hello/greeted?project=other"),
            {"greeted": []})
        row = self.rows()["hello"]
        self.assertEqual((row["status"], row["modules"], row["css"]),
                         ("mounted", ["/x/hello/hello.js"], []))
        resp, data = self.request("GET", "/x/hello/hello.js")
        self.assertEqual(resp.status, 200, data)
        self.assertEqual(resp.getheader("Content-Type"),
                         "text/javascript; charset=utf-8")
        js = data.decode()
        self.assertIn("export function mount(board)", js)
        for call in ("board.api(", "board.cardChip(", "board.command(",
                     "board.onEvents("):
            self.assertIn(call, js)
        self.assertNotIn("innerHTML", js)


class TestHelloEndToEnd(PluginTestCase):
    """The authoring guide's steps with the real ``bin/pm``."""

    def run_pm(self, *argv, rc=0):
        env = {k: v for k, v in os.environ.items()
               if k not in plugin_trust.AGENT_ENVS}
        env.update({"PM_DB": self.dbfile, "PM_HOME": self.home,
                    "PM_PLUGIN_TRUST": "1"})
        env.pop("PM_NO_PLUGINS", None)
        proc = subprocess.run([sys.executable, PM] + list(argv), cwd=self.tmp,
                              env=env, stdin=subprocess.DEVNULL, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=60)
        self.assertEqual(proc.returncode, rc,
                         "pm %s: %s%s" % (argv, proc.stdout, proc.stderr))
        return proc.stdout

    def test_add_enable_run(self):
        self.run_pm("plugin", "add", EXAMPLE)
        self.run_pm("plugin", "enable", "hello")
        self.run_pm("plugin", "doctor")
        self.run_pm("-p", "demo", "task", "add", "a", "Do A")
        out = self.run_pm("-p", "demo", "hello", "Ada")
        self.assertEqual(out.strip(), "Hello, Ada! 1 new task(s) greeted in demo.")
        rows = {r["name"]: r for r in json.loads(
            self.run_pm("plugin", "list", "--json"))["plugins"]}
        self.assertEqual(rows["hello"]["origin"], "user")
        self.assertTrue(rows["hello"]["enabled"])
        self.run_pm("--no-plugins", "-p", "demo", "hello", rc=2)
