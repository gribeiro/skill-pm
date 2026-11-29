"""The plugin system wired into pm's core, end to end against a temp DB and
temp plugin directories: ``cli.build_parser`` mounts plugin commands,
``cli.main`` flushes events to plugin hooks, ``db._log`` feeds the
observer, ``pm merge`` (single and batch), ``pm squad integrate`` and
``pm run start`` ask the veto hooks, ``pm --no-plugins`` / ``PM_NO_PLUGINS``
turn it all off, the board server flushes after each API request, the
``plugins.`` prefs are reserved and only the user can enable a plugin.
With no plugin enabled nothing of it runs."""

import contextlib
import http.client
import io
import json
import os
import subprocess
import sys
import threading
from unittest import mock

from pmtool import (cli, db, paths, plugin_cli, plugin_trust, prefs, server,
                    squad_runtime)
from pmtool.plugins import boot, hooks
from pmtool.plugins import kernel as kernel_mod
from tests.test_cli import commit, git, init_repo
from tests.test_plugin_support import PluginTestCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# A plugin with a command, an event hook and two vetoing hooks. Tasks whose
# slug starts with "veto" can't be merged or started; squad integrations
# are always refused. Every event kind it sees goes to <marks>/events.
GATE = """
from pmtool.plugins import Veto

MARKS = %(marks)r


def setup(api):
    def cmd_gate(ctx, args):
        return {"gate": True, "project": ctx.project}, "gate is up"

    def on_event(hctx, event):
        with open(MARKS + "/events", "a") as f:
            f.write("%%s %%s\\n" %% (hctx.context, event["kind"]))

    def before_merge(hctx, req):
        if req["kind"] == "integrate":
            return Veto("no integrations today")
        if (req["slug"] or "").startswith("veto"):
            return Veto("%%s is frozen" %% req["slug"])
        return None

    def before_run_start(hctx, req):
        if req["slug"].startswith("veto"):
            raise Veto("no runs on " + req["slug"])

    api.command("gate", cmd_gate, "a sample plugin command")
    api.on_event("*", on_event)
    api.before_merge(before_merge, timeout=5.0)
    api.before_run_start(before_run_start, timeout=5.0)
"""

GATE_PROVIDES = {"commands": ["gate"],
                 "hooks": ["event:*", "before_merge", "before_run_start"]}


class WiringTestCase(PluginTestCase):
    def setUp(self):
        super().setUp()
        # PM_PLUGIN_TRUST=1 works because PM_DB is a temp file; CLAUDECODE
        # and PM_AGENT (the suite running inside an agent) would refuse.
        env = {k: v for k, v in os.environ.items()
               if k not in plugin_trust.AGENT_ENVS}
        env.update({plugin_cli.TRUST_ENV: "1", "GIT_CONFIG_GLOBAL": os.devnull,
                    "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"})
        p = mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)
        os.environ.pop("PM_NO_PLUGINS", None)
        init_repo(self.repo)
        commit(self.repo, "README", "hi\n", "init")
        self.G = ("--repo", self.repo, "-p", "demo")
        self.ok("project", "set", "--base", "main")
        self.addCleanup(hooks.discard)
        self.addCleanup(hooks.remove_observer)

    # ------------------------------------------------------------ helpers

    def pm(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main(list(argv) + list(self.G))
        return rc, out.getvalue(), err.getvalue()

    def ok(self, *argv):
        rc, out, err = self.pm(*argv)
        self.assertEqual(rc, 0, "pm %s: %s%s" % (argv, out, err))
        return out

    def j(self, *argv):
        return json.loads(self.ok(*(list(argv) + ["--json"])))

    def refused(self, *argv):
        rc, out, err = self.pm(*argv)
        self.assertEqual(rc, 2, out + err)
        self.assertTrue(err.startswith("pm: error: "), err)
        self.assertNotIn("Traceback", err)
        return err

    def gate(self, enable=True):
        self.plugin("gate", GATE % {"marks": self.marks},
                    provides=GATE_PROVIDES)
        if enable:
            self.ok("plugin", "enable", "gate")

    def seen(self):
        try:
            with open(os.path.join(self.marks, "events")) as f:
                return f.read().split("\n")
        except OSError:
            return []

    def task(self, slug):
        """Task ``slug`` in review on branch pm/<slug> with one commit."""
        self.ok("task", "add", slug, "Task " + slug)
        self.ok("task", "move", slug, "review", "--branch", "pm/" + slug)
        git(self.repo, "checkout", "-q", "-b", "pm/" + slug)
        commit(self.repo, slug + ".txt", slug + "\n")
        git(self.repo, "checkout", "-q", "main")

    def events(self, kind):
        conn = db.connect()
        try:
            return [e for e in db.list_events(conn, "demo", limit=200)
                    if e["kind"] == kind]
        finally:
            conn.close()

    def status(self, slug):
        return self.j("task", "show", slug)["status"]


class NothingEnabledTest(WiringTestCase):
    def test_core_commands_unchanged_and_no_plugin_code(self):
        self.gate(enable=False)  # installed, never enabled
        self.ok("task", "add", "a", "Do A")
        argv = ["status", "--json"] + list(self.G)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(cli._main(argv, plugins=False), 0)
        rc, out2, err2 = self.pm("status", "--json")
        self.assertEqual((rc, out2, err2), (0, out.getvalue(), err.getvalue()))
        self.assertEqual(err2, "")
        self.assertNotIn("gate", cli.build_parser([]).format_help())
        self.assertIsNone(kernel_mod.peek())
        self.assertIsNone(db._on_log)
        self.assertEqual([m for m in sys.modules if m.startswith("pm_plugin")],
                         [])
        self.assertEqual(self.seen(), [])
        self.assertFalse(os.path.exists(os.path.join(self.user,
                                                     "status.json")))

    def test_fresh_process_imports_no_plugin_code(self):
        self.gate(enable=False)
        code = ("import sys; from pmtool import cli; rc = cli.main(%r); "
                "print(sorted(m for m in sys.modules if m.startswith("
                "('pm_plugin', 'pmtool.plugins.'))))" % (
                    ["task", "add", "b", "Do B"] + list(self.G),))
        out = subprocess.run([sys.executable, "-c", code], cwd=ROOT,
                             env=dict(os.environ), check=True,
                             stdout=subprocess.PIPE, text=True).stdout
        mods = eval(out.strip().splitlines()[-1])
        self.assertFalse([m for m in mods if m.startswith("pm_plugin")], mods)
        # The kernel's own modules load with `pm plugin` (pmtool/plugin_cli
        # imports them), but no hooks module, no observer, no plugin.
        self.assertNotIn("pmtool.plugins.hooks", mods)

    def test_flush_is_skipped_without_hooks(self):
        with mock.patch.object(boot, "flush_events") as flush, \
                mock.patch.dict(sys.modules):
            sys.modules.pop("pmtool.plugins.hooks", None)
            self.ok("task", "add", "c", "Do C")
        flush.assert_not_called()


class EnabledPluginTest(WiringTestCase):
    def test_command_and_event_hook(self):
        self.gate()
        self.assertEqual(self.j("gate"), {"gate": True, "project": "demo"})
        self.assertIn("[plugin gate] a sample plugin command",
                      self.ok("gate", "--help"))
        self.assertIn("pm plugin list shows the plugins", self.ok("--help"))
        self.ok("task", "add", "a", "Do A")
        self.assertIsNotNone(db._on_log)
        kinds = [e["kind"] for e in db.list_events(db.connect(), "demo",
                                                    limit=1)]
        self.assertIn("cli " + kinds[0], self.seen())

    def test_merge_veto_force_and_no_plugins(self):
        self.gate()
        self.task("veto-a")
        head = git(self.repo, "rev-parse", "main")
        err = self.refused("merge", "veto-a", "--no-serve")
        self.assertIn("merge refused by plugin gate: veto-a is frozen", err)
        err = self.refused("merge", "veto-a", "--force", "--no-serve")
        self.assertIn("refused by plugin gate", err)
        self.assertEqual(git(self.repo, "rev-parse", "main"), head)
        self.assertEqual(self.status("veto-a"), "review")
        ev = self.events("plugin_veto")
        self.assertEqual(len(ev), 2)
        self.assertEqual(ev[0]["task_id"], "demo--veto-a")
        self.assertEqual((ev[0]["data"]["plugin"], ev[0]["data"]["action"],
                          ev[0]["data"]["reason"]),
                         ("gate", "merge", "veto-a is frozen"))
        self.assertIn("cli plugin_veto", self.seen())
        # The user's escape hatch: every plugin unmounted, said on stderr.
        rc, out, err = self.pm("--no-plugins", "merge", "veto-a",
                               "--no-serve", "--json")
        self.assertEqual(rc, 0, out + err)
        self.assertIn("pm: plugins are off for this run (--no-plugins)", err)
        self.assertEqual(self.status("veto-a"), "done")
        rc, _, err = self.pm("--no-plugins", "gate")
        self.assertEqual(rc, 2)
        self.assertIn("invalid choice: 'gate'", err)
        self.assertEqual(self.j("gate")["gate"], True)  # back next run

    def test_batch_drops_vetoed_task(self):
        self.gate()
        self.task("veto-b")
        self.task("fine")
        rc, out, err = self.pm("merge", "veto-b", "fine", "--no-serve",
                               "--json")
        self.assertEqual(rc, 0, out + err)
        data = json.loads(out)
        self.assertEqual([m["slug"] for m in data["merged"]], ["fine"])
        self.assertEqual([(d["slug"], d["reason"], d["plugin"])
                          for d in data["dropped"]],
                         [("veto-b", "plugin_veto", "gate")])
        self.assertEqual(data["dropped"][0]["message"],
                         "merge refused by plugin gate: veto-b is frozen")
        self.assertEqual(self.status("veto-b"), "review")
        self.assertEqual(self.events("merge_batch")[0]["data"]["dropped"],
                         [{"slug": "veto-b", "reason": "plugin_veto"}])
        rc, out, _ = self.pm("merge", "veto-b", "--ready", "--no-serve")
        self.assertEqual(rc, 2)  # slugs and --ready don't mix (unchanged)
        self.task("veto-c")
        rc, out, err = self.pm("merge", "veto-b", "veto-c", "--no-serve")
        self.assertEqual(rc, 1, out + err)  # nothing merged
        self.assertIn("dropped veto-b: merge refused by plugin gate: veto-b "
                      "is frozen", out)

    def test_run_start_and_worker_launch_vetoes(self):
        self.gate()
        self.ok("task", "add", "veto-r", "Run me")
        err = self.refused("run", "start", "veto-r", "--force")
        self.assertIn("run start refused by plugin gate: no runs on veto-r",
                      err)
        self.assertEqual(self.j("run", "list", "veto-r")["runs"], [])
        self.assertEqual(self.events("plugin_veto")[0]["data"]["action"],
                         "run_start")
        self.ok("task", "add", "ok-r", "Run me too")
        self.assertEqual(self.j("run", "start", "ok-r")["run"], 1)

    def test_squad_integrate_veto(self):
        self.gate()
        self.ok("squad", "add", "s", "--scope", "s/**")
        git(self.repo, "checkout", "-q", "-b", "squad/s")
        commit(self.repo, "s.txt", "s\n")
        git(self.repo, "checkout", "-q", "main")
        err = self.refused("squad", "integrate", "s", "--no-serve")
        self.assertIn("integrate refused by plugin gate: no integrations "
                      "today", err)
        ev = self.events("plugin_veto")[0]
        self.assertIsNone(ev["task_id"])
        self.assertEqual((ev["data"]["action"], ev["data"]["branch"],
                          ev["data"]["squad"]), ("integrate", "squad/s", "s"))
        rc, out, err = self.pm("--no-plugins", "squad", "integrate", "s",
                               "--no-serve")
        self.assertEqual(rc, 0, out + err)

    def test_env_safe_mode(self):
        self.gate()
        with mock.patch.dict(os.environ, {"PM_NO_PLUGINS": "1"}):
            rc, _, err = self.pm("gate")
            self.assertEqual(rc, 2)
            self.assertIn("plugins are off for this run (PM_NO_PLUGINS is "
                          "set)", err)
            self.task("veto-e")
            rc, out, err = self.pm("merge", "veto-e", "--no-serve")
            self.assertEqual(rc, 0, out + err)


class BrokenPluginTest(WiringTestCase):
    def test_import_mount_and_hook_failures_never_break_pm(self):
        self.plugin("bad-import", "raise RuntimeError('at import')\n",
                    provides={"commands": ["bad1"]})
        self.plugin("bad-setup", "def setup(api):\n    raise KeyError('x')\n",
                    provides={"commands": ["bad2"]})
        self.plugin("bad-hooks", """
def setup(api):
    def boom(h, x):
        raise RuntimeError("hook boom")
    api.on_event("*", boom)
    api.before_merge(boom)
    api.before_run_start(boom)
""", provides={"hooks": ["event:*", "before_merge", "before_run_start"]})
        for name in ("bad-import", "bad-setup", "bad-hooks"):
            self.ok("plugin", "enable", name)
        rc, out, err = self.pm("task", "add", "a", "Do A")
        self.assertEqual((rc, err), (0, ""), out)
        self.ok("status")
        rows = {r["name"]: r["status"] for r in self.j("plugin", "list")[
            "plugins"]}
        self.assertEqual((rows["bad-import"], rows["bad-setup"],
                          rows["bad-hooks"]), ("failed", "failed", "mounted"))
        # A raising before hook allows (on_error="allow"); pm carries on.
        self.ok("run", "start", "a")
        self.task("m")
        self.ok("merge", "m", "--no-serve")
        self.assertEqual(self.status("m"), "done")
        errors = self.events("plugin_error")
        self.assertTrue(errors)
        self.assertTrue(all(e["data"]["plugin"] == "bad-hooks"
                            for e in errors))
        self.assertIn("before_merge", {e["data"]["point"] for e in errors})

    def test_kernel_failure_means_no_plugins(self):
        self.gate()
        with mock.patch.object(kernel_mod.Kernel, "sync",
                               side_effect=RuntimeError("kernel bug")):
            kernel_mod.reset()
            rc, out, err = self.pm("task", "add", "k", "Kernel bug")
        self.assertEqual((rc, err), (0, ""), out)
        self.assertIn("kernel bug", self.read_log())


class ServerTest(WiringTestCase):
    def wait_for(self, check, timeout=10.0):
        """The hooks run after the response is sent: poll for them."""
        import time
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if check():
                return
            time.sleep(0.02)
        self.fail("timed out waiting for the server's event hooks")

    def serve(self):
        srv = server.BoardServer("127.0.0.1", 0)
        srv.quiet = True
        t = threading.Thread(target=srv.serve_forever, args=(0.05,),
                             daemon=True)
        t.start()

        def stop():
            srv.shutdown()
            srv.server_close()
            t.join(5)
        self.addCleanup(stop)
        return srv

    def request(self, srv, method, path, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=10)
        self.addCleanup(conn.close)
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Host": "127.0.0.1:%d" % srv.port,
                   "X-PM-Token": srv.write_token}
        if data is not None:
            headers["Content-Type"] = "application/json"
        conn.request(method, path, body=data, headers=headers)
        resp = conn.getresponse()
        return resp.status, json.loads(resp.read() or b"null")

    def test_board_write_reaches_event_hook_after_response(self):
        self.gate()
        self.ok("task", "add", "b", "Board task")
        kernel_mod.reset()
        srv = self.serve()
        self.assertEqual(boot.mount_server(srv), ["gate"])
        status, _ = self.request(srv, "POST", "/api/tasks/demo/b",
                                 {"status": "in_progress"})
        self.assertEqual(status, 200)
        self.wait_for(lambda: any(l.startswith("server ")
                                  for l in self.seen()))

    def test_raising_hook_never_breaks_the_server(self):
        self.plugin("bad-hooks", """
def setup(api):
    api.on_event("*", lambda h, e: 1 / 0)
""", provides={"hooks": ["event:*"]})
        self.ok("plugin", "enable", "bad-hooks")
        self.ok("task", "add", "b", "Board task")
        kernel_mod.reset()
        srv = self.serve()
        boot.mount_server(srv)
        status, _ = self.request(srv, "POST", "/api/tasks/demo/b",
                                 {"status": "in_progress"})
        self.assertEqual(status, 200)
        status, _ = self.request(srv, "GET", "/api/projects")
        self.assertEqual(status, 200)
        self.wait_for(lambda: self.events("plugin_error"))

    def test_reserved_prefs(self):
        srv = self.serve()
        status, body = self.request(srv, "PUT", "/api/prefs", {
            "scope": "global", "key": "plugins.enabled", "value": {}})
        self.assertEqual((status, body["field"]), (403, "key"))
        status, body = self.request(srv, "PUT", "/api/prefs", {
            "scope": "global", "key": "plugins.disabled", "value": None})
        self.assertEqual(status, 403)
        status, _ = self.request(srv, "PUT", "/api/prefs", {
            "scope": "global", "key": "plugin.gate.frozen", "value": True})
        self.assertEqual(status, 200)  # plugin settings stay writable


class TrustAndPrefsTest(WiringTestCase):
    def test_agents_cannot_enable(self):
        self.gate(enable=False)
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1"}):
            err = self.refused("plugin", "enable", "gate")
            self.assertIn("CLAUDECODE is set", err)
            self.refused("plugin", "add", os.path.join(self.user, "gate"),
                      "--replace")
            err = self.refused("prefs", "set", "plugins.enabled", "{}",
                            "--global")
            self.assertIn("plugins.enabled is reserved", err)
            self.refused("prefs", "unset", "plugins.disabled", "--global")
        self.assertEqual(self.j("plugin", "list")["plugins"][0]["enabled"],
                         False)
        # Nor inside an agent pm started (squad lead, worker, assistant).
        with mock.patch.dict(os.environ, {"PM_AGENT": "1"}):
            err = self.refused("plugin", "enable", "gate")
            self.assertIn("PM_AGENT is set", err)
        # The test override works only without CLAUDECODE and PM_AGENT.
        self.ok("plugin", "enable", "gate")
        self.assertEqual(self.j("gate")["gate"], True)
        # The kernel's own writes still go through prefs.set_pref.
        self.assertTrue(prefs.reserved("plugins.enabled"))
        self.assertFalse(prefs.reserved("plugin.gate.frozen"))

    def test_plugin_commands_never_mount_plugins(self):
        self.plugin("hang", "import time\ntime.sleep(60)\n",
                    provides={"commands": ["hang"]})
        with mock.patch.object(kernel_mod.Kernel, "_mount") as mount:
            self.ok("plugin", "enable", "hang")
            self.j("plugin", "list")
            self.ok("plugin", "disable", "hang")
        mount.assert_not_called()


class PathsTest(WiringTestCase):
    def test_one_rule_for_every_state_dir(self):
        self.assertEqual(paths.pm_home(), self.home)
        with mock.patch.dict(os.environ):
            os.environ.pop("PM_HOME")
            self.assertEqual(paths.pm_home(), self.tmp)
            self.assertEqual(server.state_dir(), self.tmp)
            self.assertEqual(squad_runtime.state_dir(), self.tmp)
        with mock.patch.dict(os.environ, {"PM_HOME": "~/x"}):
            self.assertEqual(paths.state_dir(),
                             os.path.expanduser("~/x"))
        from pmtool.plugins import state
        self.assertEqual(state.pm_home(), paths.pm_home())


if __name__ == "__main__":
    import unittest
    unittest.main()
