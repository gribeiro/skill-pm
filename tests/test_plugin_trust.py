"""Who may grant plugin trust (``pmtool.plugin_trust``): agents marked with
``PM_AGENT`` are refused, the real database needs a terminal on stdin and
stdout whatever ``PM_PLUGIN_TRUST`` says, and trust-gated plugin settings
(the hooks-bridge's ``files``) can't be written with ``pm prefs`` or
``PUT /api/prefs``. Everything runs against a temp DB; "the real database"
is simulated by pointing ``plugin_trust.default_db_paths`` at it."""

import contextlib
import http.client
import io
import json
import os
import sys
import threading
from unittest import mock

from pmtool import (assistant, cli, db, plugin_cli, plugin_trust, prefs,
                    server, squad_runtime, worker_runtime)
from pmtool.plugins import kernel as kernel_mod
from pmtool.plugins import manifest as manifest_mod
from tests.plugin_trust_asserts import BoardTrustAssertions, trust_snapshot
from tests.test_cli import commit, init_repo
from tests.test_plugin_support import REAL_BUILTIN_DIR, PluginTestCase

HOOKS = {"hooks": {"PreMerge": [{"hooks": [
    {"type": "command", "command": "true"}]}]}}

FILES_KEY = "plugins.hooks-bridge.files"
OLD_FILES_KEY = "plugin.hooks-bridge.files"


def tty(stdin=True, stdout=True):
    """Make the trust check see stdin/stdout as terminals or not (the
    tests capture stdout, so sys.stdout itself can't say)."""
    return mock.patch.object(plugin_trust, "terminals", lambda: [
        ("stdin", stdin), ("stdout", stdout)])


class TrustTestCase(PluginTestCase):
    def setUp(self):
        super().setUp()
        env = {k: v for k, v in os.environ.items()
               if k not in (*plugin_trust.HOST_AGENT_ENVS,
                            plugin_trust.AGENT_ENV,
                            plugin_trust.TRUST_ENV)}
        env.update({"GIT_CONFIG_GLOBAL": os.devnull,
                    "GIT_CONFIG_NOSYSTEM": "1"})
        p = mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)
        init_repo(self.repo)
        commit(self.repo, "README", "hi\n", "init")
        if "pmtool.plugin_cli" not in cli.PLUGINS:
            p = mock.patch.object(cli, "PLUGINS",
                                  cli.PLUGINS + ["pmtool.plugin_cli"])
            p.start()
            self.addCleanup(p.stop)

    def real_db(self):
        """Make the temp DB count as the user's real one."""
        return mock.patch.object(plugin_trust, "default_db_paths",
                                 lambda: [self.dbfile])

    def pm(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main(list(argv) + ["--repo", self.repo])
        return rc, out.getvalue(), err.getvalue()

    def ok(self, *argv):
        rc, out, err = self.pm(*argv)
        self.assertEqual(rc, 0, "pm %s: %s%s" % (argv, out, err))
        return out

    def refused(self, *argv):
        rc, out, err = self.pm(*argv)
        self.assertEqual(rc, 2, out + err)
        self.assertNotIn("Traceback", err)
        return err


class TrustProblemTest(TrustTestCase):
    def test_terminal_on_both_streams(self):
        with tty(True, True):
            self.assertIsNone(plugin_trust.trust_problem())
        with tty(True, False):
            self.assertEqual(plugin_trust.trust_problem(),
                             "stdout is not a terminal")
        with tty(False, True):
            self.assertEqual(plugin_trust.trust_problem(),
                             "stdin is not a terminal")
        with tty(False, False):
            self.assertEqual(plugin_trust.trust_problem(),
                             "stdin and stdout are not a terminal")
        with tty(True, True):
            self.assertIsNone(plugin_cli.trust_problem())
        # terminals() asks the real streams.
        tty_in, pipe_out = mock.Mock(), mock.Mock()
        tty_in.isatty.return_value, pipe_out.isatty.return_value = True, False
        with mock.patch.object(sys, "stdin", tty_in), \
                mock.patch.object(sys, "stdout", pipe_out):
            self.assertEqual(plugin_trust.terminals(),
                             [("stdin", True), ("stdout", False)])
        with mock.patch.object(sys, "stdin", None):
            self.assertFalse(dict(plugin_trust.terminals())["stdin"])

    def test_agent_markers_always_refuse(self):
        for name in (*plugin_trust.HOST_AGENT_ENVS, plugin_trust.AGENT_ENV):
            env = {name: "1", plugin_trust.TRUST_ENV: "1"}
            with mock.patch.dict(os.environ, env), tty(True, True):
                why = plugin_trust.trust_problem()
            self.assertIn("%s is set" % name, why)
        with mock.patch.dict(os.environ, {"PM_AGENT": "1"}), tty():
            self.assertIn("squad lead, worker run or the request assistant",
                          plugin_trust.trust_problem())

    def test_override_works_on_a_temp_db_only(self):
        with mock.patch.dict(os.environ, {plugin_trust.TRUST_ENV: "1"}), \
                tty(False, False):
            self.assertIsNone(plugin_trust.real_state())
            self.assertIsNone(plugin_trust.trust_problem())
            with self.real_db():
                self.assertEqual(plugin_trust.real_state(), self.dbfile)
                why = plugin_trust.trust_problem()
        self.assertIn("stdin and stdout are not a terminal", why)
        self.assertIn("PM_PLUGIN_TRUST=1 is ignored on your real pm database",
                      why)
        # The real database with a terminal: fine.
        with self.real_db(), tty(True, True):
            self.assertIsNone(plugin_trust.trust_problem())

    def test_real_db_found_through_links_unset_pm_db_and_pm_home(self):
        real = os.path.join(self.tmp, "real", "pm.db")
        os.makedirs(os.path.dirname(real))
        with open(real, "w"):
            pass
        link = os.path.join(self.tmp, "link.db")
        os.symlink(real, link)
        hard = os.path.join(self.tmp, "hard.db")
        os.link(real, hard)
        fake = mock.patch.object(plugin_trust, "default_db_paths",
                                 lambda: [real])
        with fake, mock.patch.dict(os.environ, {plugin_trust.TRUST_ENV: "1"}), \
                tty(False, False):
            for path in (real, link, hard):
                with mock.patch.dict(os.environ, {"PM_DB": path}):
                    self.assertIsNotNone(plugin_trust.real_state(), path)
                    self.assertIsNotNone(plugin_trust.trust_problem())
            # A temp DB but the real home (where user plugins are copied).
            with mock.patch.dict(os.environ,
                                 {"PM_HOME": os.path.dirname(real)}):
                self.assertIsNotNone(plugin_trust.trust_problem())
            # Another DB file in the real directory: its home is the real one.
            with mock.patch.dict(os.environ, {"PM_DB": os.path.join(
                    os.path.dirname(real), "other.db")}):
                os.environ.pop("PM_HOME")
                self.assertEqual(plugin_trust.real_state(),
                                 os.path.dirname(real))
            # No PM_DB at all: always the real database (nothing is opened).
            with mock.patch.dict(os.environ):
                os.environ.pop("PM_DB")
                self.assertIsNotNone(plugin_trust.real_state())
                self.assertIsNotNone(plugin_trust.trust_problem())
        self.assertTrue(any(p.endswith(os.path.join(".claude", "pm", "pm.db"))
                            for p in plugin_trust.default_db_paths()))


class AgentEnvTest(TrustTestCase):
    def test_every_agent_env_carries_pm_agent(self):
        env, overrides, _ = squad_runtime.lead_env({"CLAUDECODE": "1"})
        self.assertEqual((env["PM_AGENT"], overrides["PM_AGENT"]), ("1", "1"))
        self.assertNotIn("CLAUDECODE", env)
        self.assertEqual(assistant.env_for(self.dbfile)["PM_AGENT"], "1")
        conn = db.connect()
        self.addCleanup(conn.close)
        m = {"name": "m", "provider": "openai", "options": {}}
        with mock.patch.object(worker_runtime.model_registry, "resolve_key",
                               return_value=None):
            wenv, names, _, _ = worker_runtime.child_env(conn, m, "codex", {})
        self.assertEqual(wenv["PM_AGENT"], "1")
        self.assertIn("PM_AGENT", names)

    def test_pm_plugin_refused_inside_an_agent_env(self):
        self.plugin("greet", "def setup(api):\n    pass\n")
        env, _, _ = squad_runtime.lead_env()
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.dict(os.environ, {plugin_trust.TRUST_ENV: "1"}), \
                tty(True, True):
            err = self.refused("plugin", "enable", "greet")
        self.assertIn("PM_AGENT is set", err)
        self.assertIn("Run `pm plugin enable ...` yourself in a terminal", err)
        self.assertEqual(trust_snapshot(self.dbfile), {})


class RealDatabaseTest(TrustTestCase):
    def test_real_db_needs_a_terminal_whatever_the_override(self):
        self.plugin("greet", "def setup(api):\n    pass\n")
        src = os.path.join(self.tmp, "src")
        os.makedirs(src)
        from tests.test_plugin_support import make_plugin
        other = make_plugin(src, "other", "def setup(api):\n    pass\n")
        with self.real_db(), \
                mock.patch.dict(os.environ, {plugin_trust.TRUST_ENV: "1"}):
            for streams in ((False, False), (True, False), (False, True)):
                with tty(*streams):
                    err = self.refused("plugin", "enable", "greet")
                    self.assertIn("is ignored on your real pm database", err)
                    self.refused("plugin", "add", other)
            self.assertFalse(os.path.exists(os.path.join(self.user, "other")))
            self.assertEqual(trust_snapshot(self.dbfile), {})
            with tty(True, True):
                self.ok("plugin", "enable", "greet")
        self.assertIn(("global", "", "plugins.enabled"),
                      trust_snapshot(self.dbfile))

    def test_temp_db_override_still_works(self):
        self.plugin("greet", "def setup(api):\n    pass\n")
        with mock.patch.dict(os.environ, {plugin_trust.TRUST_ENV: "1"}), \
                tty(False, False):
            self.ok("plugin", "enable", "greet")


class TrustedSettingTest(BoardTrustAssertions, TrustTestCase):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(kernel_mod, "BUILTIN_DIR", REAL_BUILTIN_DIR)
        p.start()
        self.addCleanup(p.stop)
        self.hooks = os.path.join(self.tmp, "hooks.json")
        with open(self.hooks, "w") as f:
            json.dump(HOOKS, f)
        self.trust = mock.patch.dict(os.environ,
                                     {plugin_trust.TRUST_ENV: "1"})

    def stored(self, key):
        conn = db.connect()
        try:
            return prefs.get_prefs(conn).get(key)
        finally:
            conn.close()

    def test_manifest_field(self):
        m = manifest_mod.load(os.path.join(REAL_BUILTIN_DIR, "hooks-bridge"),
                              "builtin")
        spec = m.settings["files"]
        self.assertIs(spec["trusted"], True)
        self.assertEqual(spec["set_with"], "pm hooks add|remove PATH")
        self.assertEqual(manifest_mod.setting_pref_key(m.name, "files", spec),
                         FILES_KEY)
        self.assertEqual(manifest_mod.setting_pref_key("x", "y", {}),
                         "plugin.x.y")
        self.assertTrue(prefs.reserved(FILES_KEY))
        from tests.test_plugin_support import make_plugin
        name = "bad" + "x" * 21  # plugin.<name>.<c*32> is 64 characters
        bad = make_plugin(self.tmp, name, settings={
            "a": {"type": "string", "trusted": "yes"},
            "b": {"type": "string", "trusted": True, "set_with": 3},
            "c" * 32: {"type": "string", "trusted": True}})
        with self.assertRaises(manifest_mod.ManifestError) as cm:
            manifest_mod.load(bad, "user")
        text = "\n".join(cm.exception.errors)
        self.assertIn("settings.a: trusted must be true or false", text)
        self.assertIn("settings.b: set_with must be a string", text)
        self.assertIn("plugins.%s.%s is longer than 64" % (name, "c" * 32),
                      text)

    def test_pm_prefs_refuses_with_the_command_to_use(self):
        for key in (FILES_KEY, OLD_FILES_KEY):
            for argv in (("set", key, "[]"), ("unset", key)):
                err = self.refused("prefs", *argv, "--global")
                self.assertIn("%s is a trust-gated setting of plugin "
                              "hooks-bridge" % key, err)
                self.assertIn("run `pm hooks add|remove PATH` yourself", err)
        # A trust-gated key of a plugin that isn't installed: still refused.
        err = self.refused("prefs", "set", "plugins.gone.files", "[]",
                           "--global")
        self.assertIn("trust-gated setting of plugin gone", err)
        # Ordinary plugin settings stay writable.
        self.ok("prefs", "set", "plugin.hooks-bridge.other", "1", "--global")
        self.ok("prefs", "set", "plugin.gate.frozen", "true", "--global")
        self.assertIsNone(self.stored(FILES_KEY))

    def test_hooks_add_writes_the_reserved_key(self):
        with self.trust, tty(False, False):
            self.ok("plugin", "enable", "hooks-bridge")
            self.ok("hooks", "add", self.hooks)
        files = self.stored(FILES_KEY)
        self.assertEqual([f["path"] for f in files],
                         [os.path.realpath(self.hooks)])
        self.assertIsNone(self.stored(OLD_FILES_KEY))
        out = self.ok("plugin", "info", "hooks-bridge")
        self.assertIn("[trust-gated: pm hooks add|remove PATH]", out)
        # An agent can't add one, even with the override on a temp DB.
        with self.trust, mock.patch.dict(os.environ, {"PM_AGENT": "1"}), \
                tty(True, True):
            err = self.refused("hooks", "add", self.hooks)
        self.assertIn("PM_AGENT is set", err)
        # On the real database the override doesn't help.
        with self.trust, self.real_db(), tty(False, True):
            err = self.refused("hooks", "add", self.hooks)
        self.assertIn("(stdin is not a terminal; PM_PLUGIN_TRUST=1 is ignored",
                      err)
        # Removing (less code runs) needs no terminal.
        with tty(False, False):
            self.ok("hooks", "remove", self.hooks)
        self.assertEqual(self.stored(FILES_KEY), [])

    def test_old_value_is_ignored_then_moved_by_enable(self):
        value = [{"path": os.path.realpath(self.hooks), "digest": "sha256:x"}]
        conn = db.connect()
        try:
            prefs.set_pref(conn, "global", OLD_FILES_KEY, value)
        finally:
            conn.close()
        with self.trust, tty(False, False):
            out = self.ok("plugin", "enable", "hooks-bridge")
            self.assertIn("moved %s to %s (global), check it" % (
                OLD_FILES_KEY, FILES_KEY), out)
            self.assertEqual(self.stored(FILES_KEY), value)
            self.assertIsNone(self.stored(OLD_FILES_KEY))
            # Both set: the new key wins, the old one is dropped.
            conn = db.connect()
            try:
                prefs.set_pref(conn, "global", OLD_FILES_KEY, [])
            finally:
                conn.close()
            data = json.loads(self.ok("plugin", "enable", "hooks-bridge",
                                      "--json"))
        self.assertEqual([m["kept"] for m in data["moved_settings"]], [False])
        self.assertEqual(self.stored(FILES_KEY), value)
        self.assertIsNone(self.stored(OLD_FILES_KEY))

    def test_old_key_is_not_read(self):
        k = kernel_mod.Kernel("cli", project_root=self.repo)
        st = plugin_cli.state_mod.State(
            {"hooks-bridge": {"origin": "builtin", "path": os.path.realpath(
                os.path.join(REAL_BUILTIN_DIR, "hooks-bridge")),
                "digest": None, "version": "1.0.0"}})
        k.load(st)
        self.addCleanup(k.unmount_all)
        p = k.plugins["hooks-bridge"]
        self.assertEqual(p.state, "mounted", p.error)
        conn = db.connect()
        self.addCleanup(conn.close)
        prefs.set_pref(conn, "global", OLD_FILES_KEY, [self.hooks])
        self.assertEqual(p.api.settings(conn)["files"], [])
        self.assertTrue(any("run `pm plugin enable hooks-bridge` yourself"
                            in n for n in p.notes), p.notes)

    # ------------------------------------------------------------ board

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

    def requester(self, srv):
        def request(method, path, body=None, headers=None):
            conn = http.client.HTTPConnection("127.0.0.1", srv.port,
                                              timeout=10)
            self.addCleanup(conn.close)
            data = json.dumps(body).encode() if body is not None else None
            h = {"Host": "127.0.0.1:%d" % srv.port,
                 "X-PM-Token": srv.write_token}
            if data is not None:
                h["Content-Type"] = "application/json"
            h.update(headers or {})
            conn.request(method, path, body=data, headers=h)
            resp = conn.getresponse()
            return resp.status, json.loads(resp.read() or b"null")
        return request

    def test_board_cannot_grant_trust(self):
        with self.trust, tty(False, False):
            self.ok("plugin", "enable", "hooks-bridge")
            self.ok("hooks", "add", self.hooks)
        request = self.requester(self.serve())
        self.assert_board_cannot_grant_trust(
            request, self.dbfile, trusted_keys=[FILES_KEY, OLD_FILES_KEY])
        status, body = request("PUT", "/api/prefs", {
            "scope": "global", "key": OLD_FILES_KEY, "value": []})
        self.assertIn("run `pm hooks add|remove PATH` yourself",
                      body["error"])
        status, _ = request("PUT", "/api/prefs", {
            "scope": "global", "key": "plugin.gate.frozen", "value": True})
        self.assertEqual(status, 200)
