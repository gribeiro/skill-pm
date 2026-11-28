"""``pm plugin ...`` (pmtool/plugin_cli.py), driven through ``cli.main``.

``pmtool.plugin_cli`` is not in ``cli.PLUGINS`` yet (core wiring is the
supervisor's), so the tests add it for their duration. ``PM_DB`` and
``PM_HOME`` point at a temp dir (PluginTestCase), the kernel's built-in
dir is a temp dir too, and the trust gate is overridden except in the
tests of the gate itself.
"""

import argparse
import contextlib
import io
import json
import os
import shutil
import sys
import unittest
from unittest import mock

from pmtool import cli, db, plugin_cli, plugin_trust
from pmtool.plugins import boot, kernel as kernel_mod
from pmtool.plugins import manifest as manifest_mod
from pmtool.plugins import state as state_mod
from tests.test_plugin_support import PluginTestCase, make_plugin

HELLO = """
def setup(api):
    api.command("hello", lambda ctx, args: ({"hi": True}, "hi"), "say hi")
"""


class PluginCLITestCase(PluginTestCase):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(kernel_mod, "BUILTIN_DIR", self.builtin)
        p.start()
        self.addCleanup(p.stop)
        # The documented test override of the terminal check (works since
        # PM_DB is a temp file); CLAUDECODE (set when the suite runs inside
        # Claude Code) and PM_AGENT (inside a pm-started agent) would still
        # refuse.
        env = {k: v for k, v in os.environ.items()
               if k not in (*plugin_trust.HOST_AGENT_ENVS,
                            plugin_trust.AGENT_ENV)}
        env[plugin_cli.TRUST_ENV] = "1"
        p = mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)
        if "pmtool.plugin_cli" not in cli.PLUGINS:
            p = mock.patch.object(cli, "PLUGINS",
                                  cli.PLUGINS + ["pmtool.plugin_cli"])
            p.start()
            self.addCleanup(p.stop)
        self.src = os.path.join(self.tmp, "src")
        os.makedirs(self.src)

    def pm(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main(["plugin"] + list(argv) + ["--repo", self.repo])
        return rc, out.getvalue(), err.getvalue()

    def pmj(self, *argv, rc=0):
        code, out, err = self.pm(*(list(argv) + ["--json"]))
        self.assertEqual(code, rc, out + err)
        return json.loads(out)

    def source(self, name, code=HELLO, **fields):
        """A plugin directory outside pm's dirs, ready for ``add``."""
        return make_plugin(self.src, name, code, **fields)

    def st(self):
        return state_mod.read()

    def rows(self, *args):
        return {(r["name"], r["origin"]): r
                for r in self.pmj("list", *args)["plugins"]}

    def enable_directly(self, root, origin="user"):
        """Write an enable record without the CLI (to set up bad states)."""
        conn = db.connect()
        try:
            state_mod.enable(conn, manifest_mod.load(root, origin))
        finally:
            conn.close()


class ListInfoTest(PluginCLITestCase):
    def test_list_empty(self):
        rc, out, _ = self.pm("list")
        self.assertEqual(rc, 0)
        self.assertIn("no plugins found", out)
        self.assertEqual(self.pmj("list")["plugins"], [])
        self.assertFalse(os.path.exists(self.dbfile))  # list never creates it

    def test_list_columns(self):
        self.plugin("greet", HELLO, provides={"commands": ["hello"]})
        make_plugin(self.user, "broken", raw="{")
        make_plugin(self.builtin, "auto", "def setup(api): pass",
                    default_enabled=True, version="2.1")
        rows = self.rows()
        self.assertEqual(
            {k: (r["version"], r["enabled"], r["status"])
             for k, r in rows.items()},
            {("greet", "user"): ("1.0.0", False, "available"),
             ("broken", "user"): (None, False, "invalid"),
             ("auto", "builtin"): ("2.1", True, "enabled")})
        self.assertIn("not valid JSON", rows[("broken", "user")]["error"])
        self.assertEqual(rows[("greet", "user")]["provides"],
                         "commands: hello")
        rc, out, _ = self.pm("list")
        self.assertEqual(rc, 0)
        self.assertIn("NAME", out.splitlines()[0])
        self.assertRegex(out, r"greet\s+1\.0\.0\s+user\s+no\s+available")
        self.assertRegex(out, r"auto\s+2\.1\s+builtin\s+yes\s+enabled")
        # No plugin code was imported.
        self.assertFalse([m for m in sys.modules if m.startswith("pm_plugin_")])

    def test_list_shows_last_load_outcome_and_other_copies(self):
        self.plugin("dies", "def setup(api): raise RuntimeError('boom')")
        make_plugin(self.builtin, "dies", "def setup(api): pass")
        self.pmj("enable", "dies", "--origin", "user")
        self.pmj("doctor", rc=1)
        rows = self.rows()
        self.assertEqual(rows[("dies", "user")]["status"], "failed")
        self.assertIn("boom", rows[("dies", "user")]["error"])
        self.assertNotIn(("dies", "builtin"), rows)
        rows = self.rows("--all")
        self.assertEqual(rows[("dies", "builtin")]["status"], "available")
        self.assertFalse(rows[("dies", "builtin")]["enabled"])

    def test_info(self):
        self.plugin("greet", HELLO, provides={"commands": ["hello"]},
                    requires={"base": ">=1"},
                    settings={"loud": {"type": "boolean", "default": False,
                                       "description": "shout"}})
        data = self.pmj("info", "greet")
        self.assertEqual(data["plugin"]["name"], "greet")
        self.assertEqual(data["manifest"]["requires"], {"base": ">=1"})
        self.assertIsNone(data["record"])
        self.assertEqual(data["settings"]["loud"]["value"], False)
        self.assertFalse(data["settings"]["loud"]["stored"])
        rc, out, _ = self.pm("info", "greet")
        self.assertEqual(rc, 0)
        self.assertIn("requires: base >=1", out)
        self.assertIn("setting loud = false (default)", out)

    def test_info_unknown_is_an_error(self):
        data = self.pmj("info", "nope", rc=2)
        self.assertIn("no plugin named 'nope'", data["error"])
        rc, out, err = self.pm("info", "nope")
        self.assertEqual((rc, out), (2, ""))
        self.assertIn("pm: error: no plugin named", err)


class AddTest(PluginCLITestCase):
    def test_add_copies(self):
        src = self.source("greet", provides={"commands": ["hello"]},
                          files={"__pycache__/x.pyc": "junk",
                                 "lib/util.py": "X = 1\n"})
        data = self.pmj("add", src)
        dest = os.path.join(self.user, "greet")
        self.assertEqual(data["path"], dest)
        self.assertFalse(data["link"])
        self.assertIsNone(data["enabled"])
        self.assertTrue(os.path.isdir(dest) and not os.path.islink(dest))
        self.assertTrue(os.path.isfile(os.path.join(dest, "lib", "util.py")))
        self.assertFalse(os.path.exists(os.path.join(dest, "__pycache__")))
        self.assertEqual(self.st().enabled, {})  # add does not enable
        self.assertEqual(self.rows()[("greet", "user")]["status"], "available")
        # Again: refused unless --replace.
        data = self.pmj("add", src, rc=2)
        self.assertIn("--replace", data["error"])
        with open(os.path.join(src, "extra.txt"), "w") as f:
            f.write("new")
        self.assertTrue(self.pmj("add", src, "--replace")["replaced"])
        self.assertTrue(os.path.isfile(os.path.join(dest, "extra.txt")))
        self.assertEqual(sorted(os.listdir(self.user)), ["greet"])

    def test_add_link(self):
        src = self.source("greet", provides={"commands": ["hello"]})
        data = self.pmj("add", src, "--link", "--enable")
        dest = os.path.join(self.user, "greet")
        self.assertTrue(os.path.islink(dest))
        self.assertEqual(os.path.realpath(dest), os.path.realpath(src))
        self.assertEqual(data["enabled"]["state"], "enabled")
        rec = self.st().enabled["greet"]
        self.assertEqual(rec["path"], os.path.realpath(src))
        row = self.rows()[("greet", "user")]
        self.assertEqual((row["enabled"], row["status"]), (True, "enabled"))
        # Editing the source changes the digest: not trusted until re-enabled.
        with open(os.path.join(src, "plugin.py"), "a") as f:
            f.write("# edited\n")
        self.assertEqual(self.rows()[("greet", "user")]["status"], "changed")
        self.pmj("enable", "greet")
        self.assertEqual(self.rows()[("greet", "user")]["status"], "enabled")

    def test_add_rejects_bad_manifests(self):
        bad = make_plugin(self.src, "bad", raw="{")
        data = self.pmj("add", bad, rc=2)
        self.assertIn("not valid JSON", data["error"])
        wrong = make_plugin(self.src, "other", dirname="mismatch")
        self.assertIn("must equal the directory name",
                      self.pmj("add", wrong, rc=2)["error"])
        nofile = os.path.join(self.src, "empty")
        os.makedirs(nofile)
        self.assertIn("no pm-plugin.json", self.pmj("add", nofile, rc=2)["error"])
        self.assertIn("not a directory",
                      self.pmj("add", os.path.join(self.src, "missing"),
                               rc=2)["error"])
        self.assertEqual(os.listdir(self.user), [])

    def test_add_enable_with_dependency(self):
        self.plugin("base", "def setup(api): pass")
        src = self.source("greet", requires={"base": ">=1.0"},
                          provides={"commands": ["hello"]})
        rc, out, _ = self.pm("add", src, "--enable")
        self.assertEqual(rc, 0, out)
        self.assertIn("greet requires base; enabling it too: base 1.0.0 "
                      "(user, was available)", out)
        self.assertEqual(sorted(self.st().enabled), ["base", "greet"])


class EnableDisableTest(PluginCLITestCase):
    def chain(self):
        """a requires b requires c; d stands alone."""
        self.plugin("aa", "def setup(api): pass", requires={"bb": ">=1"})
        self.plugin("bb", "def setup(api): pass", requires={"cc": ">=1"})
        self.plugin("cc", "def setup(api): pass")
        self.plugin("dd", "def setup(api): pass")

    def test_enable_enables_dependencies(self):
        self.chain()
        data = self.pmj("enable", "aa")
        self.assertEqual(data["enabled"], ["cc", "bb", "aa"])
        self.assertEqual([d["name"] for d in data["dependencies"]],
                         ["cc", "bb"])
        self.assertEqual(data["state"], "enabled")
        self.assertEqual(sorted(self.st().enabled), ["aa", "bb", "cc"])
        # Already-enabled dependencies are not listed again.
        self.pmj("disable", "aa")
        data = self.pmj("enable", "aa")
        self.assertEqual(data["dependencies"], [])
        rc, out, _ = self.pm("enable", "dd")
        self.assertEqual(out.strip().splitlines()[0][:10], "enabled dd")

    def test_enable_text_lists_dependencies(self):
        self.chain()
        rc, out, _ = self.pm("enable", "bb")
        self.assertEqual(rc, 0)
        self.assertIn("bb requires cc; enabling it too: cc 1.0.0 (user, was "
                      "available)", out)

    def test_enable_refuses_missing_or_wrong_dependency(self):
        self.plugin("aa", "def setup(api): pass", requires={"zz": ">=1"})
        self.assertIn("requires zz, which is not installed",
                      self.pmj("enable", "aa", rc=2)["error"])
        self.plugin("bb", "def setup(api): pass", requires={"cc": ">=2"})
        self.plugin("cc", "def setup(api): pass")
        self.assertIn("bb requires cc >=2, but the installed one is 1.0.0",
                      self.pmj("enable", "bb", rc=2)["error"])
        self.assertFalse(os.path.exists(self.dbfile)
                         and self.st().enabled)  # nothing written

    def test_enable_ambiguous_needs_origin(self):
        self.plugin("twin", "def setup(api): pass")
        make_plugin(self.builtin, "twin", "def setup(api): pass")
        self.assertIn("--origin", self.pmj("enable", "twin", rc=2)["error"])
        self.assertEqual(self.pmj("enable", "twin", "--origin",
                                  "builtin")["origin"], "builtin")
        self.assertEqual(self.st().enabled["twin"]["origin"], "builtin")

    def test_enable_invalid_and_unknown(self):
        make_plugin(self.user, "broken", raw="{")
        self.assertIn("can't be enabled: invalid",
                      self.pmj("enable", "broken", rc=2)["error"])
        self.assertIn("no plugin named 'nope'",
                      self.pmj("enable", "nope", rc=2)["error"])

    def test_disable_disables_dependants_first(self):
        self.chain()
        self.pmj("enable", "aa")
        self.pmj("enable", "dd")
        data = self.pmj("disable", "cc")
        self.assertEqual(data["disabled"], ["aa", "bb", "cc"])
        self.assertEqual(data["dependants"], ["aa", "bb"])
        self.assertEqual(self.st().disabled, {"aa", "bb", "cc"})
        rows = self.rows()
        self.assertEqual({n: r["status"] for (n, _), r in rows.items()},
                         {"aa": "disabled", "bb": "disabled",
                          "cc": "disabled", "dd": "enabled"})
        # Records are kept; enable re-enables (and un-disables) the chain.
        self.assertEqual(self.pmj("enable", "aa")["enabled"],
                         ["cc", "bb", "aa"])
        self.assertEqual(self.st().disabled, set())

    def test_disable_text_and_idempotence(self):
        self.chain()
        self.pmj("enable", "bb")
        rc, out, _ = self.pm("disable", "cc")
        self.assertEqual(rc, 0)
        self.assertIn("bb depends on cc; disabling it first: bb", out)
        self.assertIn("disabled cc", out)
        rc, out, _ = self.pm("disable", "cc")
        self.assertIn("already disabled: cc", out)
        self.assertIn("no plugin named",
                      self.pmj("disable", "nope", rc=2)["error"])

    def test_disable_for_one_project(self):
        self.plugin("dd", "def setup(api): pass")
        self.pmj("enable", "dd")
        conn = db.connect()
        try:
            db.upsert_project(conn, "demo")
            conn.commit()
        finally:
            conn.close()
        data = self.pmj("disable", "dd", "--this-project", "-p", "demo")
        self.assertEqual((data["scope"], data["project"]), ("project", "demo"))
        self.assertEqual(self.st().disabled, set())
        self.assertEqual(state_mod.read("demo").project_disabled, {"dd"})
        self.assertIn("unknown project",
                      self.pmj("disable", "dd", "--this-project", "-p",
                               "ghost", rc=2)["error"])

    def test_disable_builtin_default(self):
        make_plugin(self.builtin, "auto", "def setup(api): pass",
                    default_enabled=True)
        self.pmj("disable", "auto")
        row = self.rows()[("auto", "builtin")]
        self.assertEqual((row["enabled"], row["status"]), (False, "disabled"))


class RemoveTest(PluginCLITestCase):
    def test_remove_disables_and_deletes(self):
        self.plugin("base", "def setup(api): pass")
        self.plugin("greet", HELLO, requires={"base": ">=1"},
                    provides={"commands": ["hello"]})
        self.pmj("enable", "greet")
        data = self.pmj("remove", "base")
        self.assertEqual(data["disabled"], ["greet", "base"])
        self.assertEqual(data["dependants"], ["greet"])
        self.assertTrue(data["forgotten"])
        self.assertFalse(os.path.exists(os.path.join(self.user, "base")))
        st = self.st()
        self.assertNotIn("base", st.enabled)
        self.assertIn("greet", st.disabled)
        self.assertNotIn(("base", "user"), self.rows())

    def test_remove_link_keeps_source(self):
        src = self.source("greet")
        self.pmj("add", src, "--link", "--enable")
        data = self.pmj("remove", "greet")
        self.assertTrue(data["link"])
        self.assertFalse(os.path.lexists(os.path.join(self.user, "greet")))
        self.assertTrue(os.path.isfile(os.path.join(src, "pm-plugin.json")))

    def test_remove_invalid_plugin(self):
        make_plugin(self.user, "broken", raw="{")
        self.pmj("remove", "broken")
        self.assertEqual(os.listdir(self.user), [])

    def test_remove_only_user_plugins(self):
        make_plugin(self.builtin, "auto", "def setup(api): pass")
        self.assertIn("not a user plugin",
                      self.pmj("remove", "auto", rc=2)["error"])
        self.assertTrue(os.path.isdir(os.path.join(self.builtin, "auto")))
        self.assertIn("no plugin named",
                      self.pmj("remove", "nope", rc=2)["error"])


class DoctorTest(PluginCLITestCase):
    def test_clean(self):
        self.plugin("greet", HELLO, provides={"commands": ["hello"]})
        self.pmj("enable", "greet")
        data = self.pmj("doctor")
        self.assertTrue(data["ok"])
        self.assertEqual(data["problems"], [])
        self.assertEqual(data["mounted"], ["greet"])
        rc, out, _ = self.pm("doctor")
        self.assertEqual(rc, 0)
        self.assertIn("mounted: greet", out)
        self.assertIn("no problems found", out)

    def test_broken_plugin(self):
        self.plugin("dies", "def setup(api): raise RuntimeError('boom')")
        self.pmj("enable", "dies")
        make_plugin(self.user, "junk", raw="[]")  # not enabled: a warning
        data = self.pmj("doctor", rc=1)
        self.assertFalse(data["ok"])
        self.assertEqual([(p["plugin"], p["kind"]) for p in data["problems"]],
                         [("dies", "load_error")])
        self.assertIn("RuntimeError: boom", data["problems"][0]["message"])
        self.assertTrue(any(w["plugin"] == "junk" and "invalid" in w["message"]
                            for w in data["warnings"]))
        self.assertTrue(any("boom" in line for line in data["log"]))
        rc, out, _ = self.pm("doctor")
        self.assertEqual(rc, 1)
        self.assertIn("problem: dies (user): load_error", out)
        self.assertIn("last lines of", out)

    def test_missing_dependency(self):
        base = self.plugin("base", "def setup(api): pass")
        self.plugin("greet", HELLO, requires={"base": ">=1"},
                    provides={"commands": ["hello"]})
        self.pmj("enable", "greet")
        shutil.rmtree(base)
        conn = db.connect()
        try:
            state_mod.forget(conn, "base")
        finally:
            conn.close()
        data = self.pmj("doctor", rc=1)
        kinds = {(p["plugin"], p["kind"]) for p in data["problems"]}
        self.assertIn(("greet", "missing_dependency"), kinds)
        self.assertEqual(data["mounted"], [])
        # A disabled dependency is reported as such.
        self.plugin("base", "def setup(api): pass")
        self.pmj("enable", "greet")
        conn = db.connect()
        try:
            state_mod.disable(conn, "base")
        finally:
            conn.close()
        data = self.pmj("doctor", rc=1)
        self.assertIn(("greet", "dependency_disabled"),
                      {(p["plugin"], p["kind"]) for p in data["problems"]})

    def test_command_conflicts(self):
        self.plugin("one", HELLO, provides={"commands": ["hello"]})
        self.plugin("two", HELLO, provides={"commands": ["hello"]})
        self.plugin("three", "def setup(api): pass",
                    provides={"commands": ["task"]}, entry="plugin.py")
        for n in ("one", "two", "three"):
            self.enable_directly(os.path.join(self.user, n))
        data = self.pmj("doctor", rc=1)
        conflicts = {c["item"]: c["plugins"] for c in data["conflicts"]}
        self.assertEqual(conflicts, {"hello": ["one", "two"],
                                     "task": ["pm", "three"]})
        self.assertEqual(data["mounted"], ["one"])
        kinds = {(p["plugin"], p["kind"]) for p in data["problems"]}
        self.assertTrue({("two", "conflict"), ("three", "conflict"),
                         ("two", "load_error")} <= kinds, kinds)
        rc, out, _ = self.pm("doctor")
        self.assertIn("problem: conflict: command 'hello' is provided by one "
                      "and two", out)

    def test_changed_and_safe_mode(self):
        root = self.plugin("greet", HELLO, provides={"commands": ["hello"]})
        self.pmj("enable", "greet")
        with open(os.path.join(root, "plugin.py"), "a") as f:
            f.write("# changed\n")
        data = self.pmj("doctor", rc=1)
        self.assertEqual([p["kind"] for p in data["problems"]], ["changed"])
        with mock.patch.dict(os.environ, {"PM_NO_PLUGINS": "1"}):
            data = self.pmj("doctor", rc=1)
        self.assertTrue(data["safe_mode"])
        self.assertEqual(data["mounted"], [])


class TrustGateTest(PluginCLITestCase):
    def setUp(self):
        super().setUp()
        os.environ.pop(plugin_cli.TRUST_ENV, None)
        self.plugin("greet", HELLO, provides={"commands": ["hello"]})

    def tty(self, value):
        """stdin and stdout are (not) terminals (``plugin_trust``)."""
        return mock.patch.object(plugin_trust, "terminals", lambda: [
            ("stdin", value), ("stdout", value)])

    def test_refuses_agents(self):
        src = self.source("other")
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1"}), self.tty(True):
            err = self.pmj("enable", "greet", rc=2)["error"]
            self.assertIn("CLAUDECODE is set", err)
            self.assertIn("Run `pm plugin enable ...` yourself in a terminal",
                          err)
            self.assertIn("CLAUDECODE", self.pmj("add", src, rc=2)["error"])
        self.assertFalse(os.path.exists(os.path.join(self.user, "other")))
        self.assertFalse(os.path.exists(self.dbfile))

    def test_refuses_without_tty(self):
        with self.tty(False):
            self.assertIn("stdin and stdout are not a terminal",
                          self.pmj("enable", "greet", rc=2)["error"])

    def test_allows_user(self):
        with self.tty(True):
            self.pmj("enable", "greet")
        self.assertIn("greet", self.st().enabled)

    def test_no_flag_grants_trust(self):
        # Answer 9: an agent can't grant trust by passing a flag.
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1"}), self.tty(False):
            code, out, err = self.pm("enable", "greet", "--yes")
            self.assertEqual(code, 2)
            self.assertIn("unrecognized arguments: --yes", err)
            code, out, err = self.pm("add", self.source("other"), "--yes")
            self.assertEqual(code, 2)
        self.assertFalse(os.path.exists(os.path.join(self.user, "other")))
        self.assertNotIn("greet", self.st().enabled)

    def test_trust_env_skips_only_the_terminal_check(self):
        with mock.patch.dict(os.environ, {plugin_cli.TRUST_ENV: "1"}), \
                self.tty(False):
            self.pmj("enable", "greet")
            self.assertIn("greet", self.st().enabled)
            with mock.patch.dict(os.environ, {"CLAUDECODE": "1"}):
                err = self.pmj("add", self.source("other"), rc=2)["error"]
        self.assertIn("CLAUDECODE is set", err)
        self.assertFalse(os.path.exists(os.path.join(self.user, "other")))
        with mock.patch.dict(os.environ, {plugin_cli.TRUST_ENV: "yes"}), \
                self.tty(False):
            self.pmj("add", self.source("other"), rc=2)  # only "1" counts

    def test_list_info_doctor_always_work(self):
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1"}), self.tty(False):
            self.pmj("list")
            self.pmj("info", "greet")
            self.pmj("doctor")

    def test_disable_and_remove_are_the_users(self):
        # Turning a plugin off is the user's choice too (qa-bug-kb-agent-
        # can-turn-kb-off): every agent marker is refused, with or without
        # a terminal; the user needs no terminal.
        for var in plugin_trust.AGENT_ENVS:
            for tty in (False, True):
                with self.subTest(var=var, tty=tty), \
                        mock.patch.dict(os.environ, {var: "1"}), self.tty(tty):
                    for action in ("disable", "remove"):
                        err = self.pmj(action, "greet", rc=2)["error"]
                        self.assertIn("`pm plugin %s` is the user's action"
                                      % action, err)
                        self.assertIn("%s is set" % var, err)
                    err = self.pmj("disable", "kb", "--this-project",
                                   rc=2)["error"]
                    self.assertIn("Ask the user to run `pm plugin disable "
                                  "kb`", err)
        self.assertTrue(os.path.isdir(os.path.join(self.user, "greet")))
        with self.tty(False):
            self.pmj("disable", "greet")
            self.pmj("remove", "greet")
        self.assertFalse(os.path.exists(os.path.join(self.user, "greet")))


class MountTest(PluginCLITestCase):
    def test_enabled_plugin_command_in_help(self):
        self.plugin("greet", HELLO, provides={"commands": ["hello"]})
        self.pmj("enable", "greet")
        parser = cli.build_parser(plugins=False)
        sub = next(a for a in parser._actions
                   if isinstance(a, argparse._SubParsersAction))
        self.assertIn("plugin", sub.choices)
        self.assertEqual(boot.mount_cli(sub), ["hello"])
        self.assertIn("[plugin greet] say hi", parser.format_help())


if __name__ == "__main__":
    unittest.main()
