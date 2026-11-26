"""The plugin kernel: discovery, resolution, mount/unmount, isolation."""

import argparse
import contextlib
import io
import os
import sys
import time
import unittest
from unittest import mock

from pmtool import cli, db
from pmtool.plugins import Veto, boot, kernel as kernel_mod, state as state_mod
from pmtool.plugins.api import Request
from tests.test_plugin_support import PluginTestCase, make_plugin

FULL_CODE = """
calls = []

def setup(api):
    def configure(p):
        p.add_argument("--loud", action="store_true")
    api.command("hello", lambda ctx, args: ({"loud": args.loud}, "hi"),
                "say hello", configure=configure)
    api.on_event(["merge", "sprint_*"], lambda h, e: calls.append(e))
    api.before_merge(lambda h, r: None)
    api.before_run_start(lambda h, r: None, timeout=1, on_error="deny")
    api.route("GET", "status", lambda req: {"ok": True})
    api.route("GET", "tasks/{slug}", lambda req: req.params)
    api.model_runner("echo", Runner())
    api.test_runner("plain", lambda cwd, cmd, timeout: {"returncode": 0})
    api.on_unmount(lambda: calls.append("unmounted"))

class Runner:
    def check(self, model): return []
    def launch(self, model, req): return {"argv": ["echo"], "env": {}}
"""

FULL_PROVIDES = {
    "commands": ["hello"],
    "hooks": ["event:merge", "event:sprint_*", "before_merge",
              "before_run_start"],
    "routes": [{"method": "GET", "path": "status"},
               {"method": "GET", "path": "tasks/{slug}"}],
    "static": ["full.js"], "css": ["full.css"],
    "model_runners": ["echo"], "test_runners": ["plain"],
}


def full_plugin(case, name="full", where=None):
    return case.plugin(name, FULL_CODE, where=where, provides=FULL_PROVIDES,
                       files={"static/full.js": "export function mount(){}",
                              "static/full.css": ".plugin-full{}"})


class DiscoveryTest(PluginTestCase):
    def test_three_origins_no_import(self):
        make_plugin(self.builtin, "core-thing", "raise SystemExit('imported')")
        self.plugin("mine", "raise SystemExit('imported')")
        make_plugin(self.project_plugins, "repo-thing",
                    "raise SystemExit('imported')")
        make_plugin(self.user, "broken", raw="{")
        os.makedirs(os.path.join(self.user, "not-a-plugin"))
        k = self.kernel()
        found = {(p.name, p.origin, p.state) for p in k.discover()}
        self.assertEqual(found, {("core-thing", "builtin", "available"),
                                 ("mine", "user", "available"),
                                 ("repo-thing", "project", "available"),
                                 ("broken", "user", "invalid")})
        self.assertFalse([m for m in sys.modules if m.startswith("pm_plugin_")])
        # Nothing is enabled, so nothing mounts, and a repo plugin is never
        # auto-enabled.
        self.assertEqual(k.load(state_mod.State()), [])
        states = {i["name"]: i["state"] for i in k.report()}
        self.assertEqual(states["repo-thing"], "available")
        self.assertEqual(states["broken"], "invalid")

    def test_builtin_default_enabled(self):
        make_plugin(self.builtin, "auto", "def setup(api): pass",
                    default_enabled=True)
        make_plugin(self.builtin, "manual", "def setup(api): pass")
        # default_enabled is honoured for builtins only.
        self.plugin("userauto", "def setup(api): pass", default_enabled=True)
        k = self.kernel()
        self.assertEqual(k.load(state_mod.State()), ["auto"])
        self.assertEqual(k.plugins["manual"].state, "available")
        self.assertEqual(k.plugins["userauto"].state, "available")
        k.load(state_mod.State(disabled=["auto"]))
        self.assertEqual(k.plugins["auto"].state, "disabled")
        self.assertNotIn("pm_plugin_auto", sys.modules)

    def test_record_picks_origin(self):
        make_plugin(self.builtin, "dup", self.mark("builtin"),
                    default_enabled=True)
        self.plugin("dup", self.mark("user") + "def setup(api): pass")
        k = self.kernel()
        k.load(self.state("dup"))
        self.assertEqual(k.plugins["dup"].origin, "user")
        self.assertTrue(self.marked("user"))
        self.assertFalse(self.marked("builtin"))
        others = [i for i in k.report() if i["origin"] == "builtin"]
        self.assertEqual(others[0]["state"], "available")

    def test_project_plugin_by_pinned_path_without_repo(self):
        root = make_plugin(self.project_plugins, "proj",
                           "def setup(api): pass")
        st = state_mod.State({"proj": self.record(root, "project")})
        k = self.kernel(context="server", project_root=None)
        self.assertEqual(k.load(st), ["proj"])
        self.assertEqual(k.plugins["proj"].origin, "project")

    def test_enabled_but_gone(self):
        st = state_mod.State({"ghost": {"origin": "user", "path": "/nowhere",
                                        "digest": "sha256:0"}})
        k = self.kernel()
        self.assertEqual(k.load(st), [])
        self.assertEqual(k.plugins["ghost"].state, "failed")
        self.assertIn("no plugin is there", k.plugins["ghost"].error)

    def test_digest_change_blocks_mount(self):
        root = self.plugin("pinned", self.mark("pinned") + "def setup(a): pass")
        st = self.state("pinned")
        with open(os.path.join(root, "extra.py"), "w") as f:
            f.write("# changed after enable\n")
        k = self.kernel()
        self.assertEqual(k.load(st), [])
        self.assertEqual(k.plugins["pinned"].state, "changed")
        self.assertFalse(self.marked("pinned"))

    def test_digest_ignores_pycache_and_dotfiles(self):
        root = self.plugin("stable", "def setup(api): pass")
        before = state_mod.digest(root)
        os.makedirs(os.path.join(root, "__pycache__"))
        for rel in ("__pycache__/x.pyc", ".DS_Store"):
            with open(os.path.join(root, rel), "w") as f:
                f.write("x")
        self.assertEqual(state_mod.digest(root), before)
        self.assertTrue(before.startswith("sha256:"))
        with mock.patch.object(state_mod, "MAX_DIGEST_BYTES", 10):
            with self.assertRaises(state_mod.DigestError):
                state_mod.digest(root)


class ResolveTest(PluginTestCase):
    def chain(self, name, requires=None, **kw):
        code = "def setup(api):\n    " + self.mark("order", name + "\n")
        return self.plugin(name, code, requires=requires or {}, **kw)

    def order(self):
        try:
            with open(os.path.join(self.marks, "order")) as f:
                return f.read().split()
        except OSError:
            return []

    def test_dependency_order(self):
        self.chain("zeta", {"base": ">=1"})
        self.chain("alpha", {"zeta": ">=1", "base": "==1.0"})
        self.chain("base")
        self.chain("mid", {"base": ">=1"})
        k = self.kernel()
        mounted = k.load(self.state("alpha", "base", "mid", "zeta"))
        self.assertEqual(mounted, ["base", "mid", "zeta", "alpha"])
        self.assertEqual(self.order(), mounted)  # ties broken by name

    def test_cycle(self):
        self.chain("one", {"two": ">=1"})
        self.chain("two", {"three": ">=1"})
        self.chain("three", {"one": ">=1"})
        self.chain("leaf", {"one": ">=1"})
        self.chain("free")
        k = self.kernel()
        self.assertEqual(k.load(self.state("one", "two", "three", "leaf",
                                           "free")), ["free"])
        for n in ("one", "two", "three"):
            self.assertEqual(k.plugins[n].state, "failed")
            self.assertIn("dependency cycle among one, three, two",
                          k.plugins[n].error)
        self.assertEqual(k.plugins["leaf"].state, "blocked")
        self.assertIn("dependency cycle", k.plugins["leaf"].error)
        self.assertEqual(self.order(), ["free"])

    def test_missing_disabled_and_transitive_deps(self):
        self.chain("needs-ghost", {"ghost": ">=1"})
        self.chain("needs-needs", {"needs-ghost": ">=1"})
        self.chain("off")
        self.chain("needs-off", {"off": ">=1"})
        self.chain("needs-available", {"lonely": ">=1"})
        self.chain("lonely")
        k = self.kernel()
        st = self.state("needs-ghost", "needs-needs", "off", "needs-off",
                        "needs-available", disabled=["off"])
        self.assertEqual(k.load(st), [])
        p = k.plugins
        self.assertIn("requires ghost, which is not installed",
                      p["needs-ghost"].error)
        self.assertIn("requires needs-ghost, which is blocked",
                      p["needs-needs"].error)
        self.assertIn("requires off, which is disabled", p["needs-off"].error)
        self.assertIn("requires lonely, which is available",
                      p["needs-available"].error)
        for n in ("needs-ghost", "needs-needs", "needs-off", "needs-available"):
            self.assertEqual(p[n].state, "blocked")
        self.assertEqual(self.order(), [])

    def test_dependency_version_constraint(self):
        self.chain("lib", version="1.4.2")
        self.chain("new-user", {"lib": ">=2"})
        self.chain("ok-user", {"lib": ">=1.4,<2"})
        k = self.kernel()
        self.assertEqual(k.load(self.state("lib", "new-user", "ok-user")),
                         ["lib", "ok-user"])
        self.assertEqual(k.plugins["new-user"].state, "blocked")
        self.assertIn("requires lib >=2, found 1.4.2",
                      k.plugins["new-user"].error)

    def test_pm_and_api_version(self):
        self.chain("old-pm", pm="<0.1")
        self.chain("new-api", api=2)
        self.chain("fine", pm=">=0.2.0,<0.4")
        k = self.kernel()
        self.assertEqual(k.load(self.state("old-pm", "new-api", "fine")),
                         ["fine"])
        self.assertEqual(k.plugins["old-pm"].state, "incompatible")
        self.assertIn("needs pm <0.1", k.plugins["old-pm"].error)
        self.assertEqual(k.plugins["new-api"].state, "incompatible")
        # The pm version is configurable (tests, future pm).
        k2 = self.kernel(pm_version="0.5")
        self.assertEqual(k2.load(self.state("old-pm", "new-api", "fine")), [])
        self.assertEqual(k2.plugins["fine"].state, "incompatible")

    def test_replaces(self):
        self.chain("burnup")
        self.chain("better-burnup", replaces=["burnup"])
        k = self.kernel()
        self.assertEqual(k.load(self.state("burnup", "better-burnup")),
                         ["better-burnup"])
        self.assertEqual(k.plugins["burnup"].state, "replaced")
        # Replacing only applies while the replacer is wanted.
        k.load(self.state("burnup", "better-burnup",
                          disabled=["better-burnup"]))
        self.assertEqual(k.mounted, ["burnup"])

    def test_project_disable_layer(self):
        self.chain("solo")
        k = self.kernel()
        self.assertEqual(k.load(self.state("solo", project_disabled=["solo"])),
                         [])
        self.assertEqual(k.plugins["solo"].state, "disabled")


class MountTest(PluginTestCase):
    def test_mount_unmount_symmetry(self):
        full_plugin(self)
        k = self.kernel()
        self.assertTrue(k.registry_empty())
        self.assertEqual(k.load(self.state("full")), ["full"])
        p = k.plugins["full"]
        self.assertEqual(p.state, "mounted")
        mod = sys.modules["pm_plugin_full"]
        kinds = sorted({r.kind for r in k.registrations()})
        self.assertEqual(kinds, ["before_merge", "before_run_start", "command",
                                 "css", "event", "model_runner", "route",
                                 "static", "test_runner", "unmount"])
        self.assertEqual([r.name for r in k.commands()], ["hello"])
        self.assertEqual(len(k.event_hooks("merge")), 1)
        self.assertEqual(len(k.event_hooks("sprint_close")), 1)
        self.assertEqual(k.event_hooks("status"), [])
        self.assertEqual(len(k.before_hooks("before_merge")), 1)
        self.assertEqual(k.before_hooks("before_run_start")[0].on_error, "deny")
        reg, params = k.find_route("full", "GET", ["tasks", "fix-login"])
        self.assertEqual(params, {"slug": "fix-login"})
        self.assertEqual(reg.func(Request("GET", ["tasks", "fix-login"],
                                          params)), {"slug": "fix-login"})
        self.assertEqual(k.find_route("full", "GET", ["status"])[0].path,
                         "status")
        self.assertIsNone(k.find_route("full", "POST", ["status"]))
        self.assertIsNone(k.find_route("other", "GET", ["status"]))
        self.assertEqual(k.model_runner("echo").check({}), [])
        self.assertEqual(k.test_runner("plain")("/", "true", 1)["returncode"], 0)
        self.assertTrue(k.resolve_static("full", "full.js").endswith(
            os.path.join("static", "full.js")))
        self.assertIsNone(k.resolve_static("full", "plugin.py"))
        self.assertEqual(k.board_payload()["plugins"][0]["modules"],
                         ["/plugins/full/full.js"])

        self.assertTrue(k.unmount("full"))
        self.assertTrue(k.registry_empty())
        self.assertEqual(k.mounted, [])
        self.assertEqual(p.state, "unmounted")
        self.assertEqual(mod.calls, ["unmounted"])
        self.assertNotIn("pm_plugin_full", sys.modules)
        self.assertIsNone(k.model_runner("echo"))
        self.assertIsNone(k.find_route("full", "GET", ["status"]))
        self.assertFalse(k.unmount("full"))
        self.assertEqual(k.board_payload(), {"plugins": []})
        # Mounting again after an unmount works (setup runs again).
        k.load(self.state("full"))
        self.assertEqual(k.mounted, ["full"])
        k.unmount_all()
        self.assertTrue(k.registry_empty())

    def test_unmount_takes_dependents_first(self):
        log = os.path.join(self.marks, "order")

        def code(name):
            return (self.mark_func("order", name + "\n")
                    + "def setup(api):\n    api.on_unmount(_mark)\n")
        self.plugin("base", code("base"))
        self.plugin("mid", code("mid"), requires={"base": ">=1"})
        self.plugin("top", code("top"), requires={"mid": ">=1"})
        self.plugin("other", "def setup(api): pass")
        k = self.kernel()
        k.load(self.state("base", "mid", "top", "other"))
        self.assertEqual(k.mounted, ["base", "mid", "other", "top"])
        k.unmount("base")
        with open(log) as f:
            self.assertEqual(f.read().split(), ["top", "mid", "base"])
        self.assertEqual(k.mounted, ["other"])
        self.assertEqual(k.plugins["mid"].state, "blocked")
        self.assertEqual(k.plugins["top"].state, "blocked")
        self.assertTrue(k.registry_empty("top"))

    def test_static_only_plugin(self):
        self.plugin("skin", provides={"css": ["skin.css"]},
                    files={"static/skin.css": ".plugin-skin{}"})
        k = self.kernel()
        self.assertEqual(k.load(self.state("skin")), ["skin"])
        self.assertEqual([r.url for r in k.static_files("css")],
                         ["/plugins/skin/skin.css"])

    def test_slow_setup_is_noted(self):
        self.plugin("slow", "def setup(api): pass")
        k = self.kernel()
        with mock.patch.object(kernel_mod, "SLOW_SETUP_MS", -1):
            k.load(self.state("slow"))
        self.assertEqual(k.plugins["slow"].state, "mounted")
        self.assertIn("setup took", k.plugins["slow"].notes[0])


class IsolationTest(PluginTestCase):
    def test_import_error(self):
        self.plugin("bad-import", "import no_such_module_anywhere\n")
        self.plugin("needs-bad", "def setup(api): pass",
                    requires={"bad-import": ">=1"})
        self.plugin("good", "def setup(api): pass")
        k = self.kernel()
        self.assertEqual(k.load(self.state("bad-import", "needs-bad", "good")),
                         ["good"])
        p = k.plugins["bad-import"]
        self.assertEqual(p.state, "failed")
        self.assertIn("import: ModuleNotFoundError", p.error)
        self.assertEqual(k.plugins["needs-bad"].state, "blocked")
        self.assertNotIn("pm_plugin_bad_import", sys.modules)
        log = self.read_log()
        self.assertIn("plugin bad-import failed in import", log)
        self.assertIn("Traceback", log)
        # The last outcome is kept for `pm plugin list`.
        status = state_mod.read_status(self.home)
        self.assertEqual(status["bad-import"]["state"], "failed")
        self.assertEqual(status["good"]["state"], "mounted")

    def test_syntax_error_and_system_exit_at_import(self):
        self.plugin("syntax", "def setup(api) pass\n")
        self.plugin("exits", "import sys\nsys.exit(3)\n")
        k = self.kernel()
        self.assertEqual(k.load(self.state("syntax", "exits")), [])
        self.assertIn("SyntaxError", k.plugins["syntax"].error)
        self.assertIn("SystemExit", k.plugins["exits"].error)

    def test_setup_error_rolls_back(self):
        self.plugin("half", self.mark_func("half-unmount") + """
def setup(api):
    api.command("half", lambda c, a: (None, ""))
    api.on_unmount(_mark)
    raise RuntimeError("boom in setup")
""", provides={"commands": ["half"]})
        k = self.kernel()
        self.assertEqual(k.load(self.state("half")), [])
        p = k.plugins["half"]
        self.assertEqual(p.state, "failed")
        self.assertEqual(p.error, "setup: RuntimeError: boom in setup")
        self.assertTrue(k.registry_empty())
        self.assertTrue(self.marked("half-unmount"))
        self.assertNotIn("pm_plugin_half", sys.modules)

    def test_no_setup_function(self):
        self.plugin("nosetup", "x = 1\n")
        k = self.kernel()
        k.load(self.state("nosetup"))
        self.assertIn("no setup(api) function", k.plugins["nosetup"].error)
        self.assertNotIn("pm_plugin_nosetup", sys.modules)

    def test_undeclared_registrations_fail_mount(self):
        cases = {
            "cmd": 'api.command("other", lambda c, a: (None, ""))',
            "hook": 'api.on_event("status", lambda h, e: None)',
            "before": "api.before_merge(lambda h, r: None)",
            "route": 'api.route("POST", "x", lambda r: 1)',
            "runner": 'api.model_runner("agent", object())',
            "timeout": 'api.on_event("merge", print, timeout=999)',
            "onerror": 'api.before_run_start(print, on_error="maybe")',
        }
        for name, line in cases.items():
            self.plugin(name, "def setup(api):\n    %s\n" % line,
                        provides={"commands": ["cmdx"],
                                  "hooks": ["event:merge", "before_run_start"],
                                  "routes": [{"method": "GET", "path": "x"}]})
        k = self.kernel()
        self.assertEqual(k.load(self.state(*cases)), [])
        for name in cases:
            with self.subTest(name=name):
                self.assertEqual(k.plugins[name].state, "failed")
                self.assertIn("PluginError", k.plugins[name].error)
        self.assertIn("does not declare it in provides.commands",
                      k.plugins["cmd"].error)
        self.assertIn('no matching "event:..." entry', k.plugins["hook"].error)
        self.assertTrue(k.registry_empty())

    def test_api_after_unmount_refuses(self):
        self.plugin("keeper", """
saved = []
def setup(api):
    saved.append(api)
""", provides={"commands": ["late"]})
        k = self.kernel()
        k.load(self.state("keeper"))
        api = sys.modules["pm_plugin_keeper"].saved[0]
        k.unmount("keeper")
        from pmtool.plugins import PluginError
        with self.assertRaises(PluginError):
            api.command("late", lambda c, a: (None, ""))
        self.assertTrue(k.registry_empty())

    def test_disabled_plugin_is_never_imported(self):
        self.plugin("sleeper", self.mark("sleeper") + "def setup(api): pass")
        self.plugin("awake", self.mark("awake") + "def setup(api): pass")
        k = self.kernel()
        k.load(self.state("sleeper", "awake", disabled=["sleeper"]))
        self.assertEqual(k.mounted, ["awake"])
        self.assertTrue(self.marked("awake"))
        self.assertFalse(self.marked("sleeper"))
        self.assertNotIn("pm_plugin_sleeper", sys.modules)
        self.assertEqual(k.plugins["sleeper"].state, "disabled")
        # An available (never enabled) plugin isn't imported either.
        self.plugin("idle", self.mark("idle") + "def setup(api): pass")
        k.load(self.state("awake"))
        self.assertFalse(self.marked("idle"))

    def test_command_collisions(self):
        self.plugin("taker", "def setup(api): api.command('task', print)",
                    provides={"commands": ["task"]})
        self.plugin("first", "def setup(api): api.command('dup', print)",
                    provides={"commands": ["dup"]})
        self.plugin("second", self.mark("second")
                    + "def setup(api): api.command('dup', print)",
                    provides={"commands": ["dup"]})
        k = self.kernel()
        k.load(self.state("taker", "first", "second"),
               builtin_commands={"task", "merge"})
        self.assertEqual(k.mounted, ["first"])
        self.assertIn("collides with a built-in", k.plugins["taker"].error)
        self.assertIn("collides with plugin first", k.plugins["second"].error)
        self.assertFalse(self.marked("second"))  # checked before import

    def test_guard_timeout_and_errors(self):
        self.plugin("g", "def setup(api): pass")
        k = self.kernel()
        k.load(self.state("g"))
        ok, value = k.guard("g", "hook", lambda x: x * 2, 21, timeout=1)
        self.assertEqual((ok, value), (True, 42))
        t0 = time.monotonic()
        ok, err = k.guard("g", "hook", time.sleep, 5, timeout=0.05)
        self.assertLess(time.monotonic() - t0, 2)
        self.assertFalse(ok)
        self.assertIsInstance(err, TimeoutError)
        self.assertIn("hook: TimeoutError", k.plugins["g"].error)
        ok, err = k.guard("g", "veto", self._raise_veto, timeout=1)
        self.assertFalse(ok)
        self.assertIsInstance(err, Veto)
        self.assertEqual(err.reason, "no")

        def interrupt():
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            k.guard("g", "x", interrupt)

    @staticmethod
    def _raise_veto():
        raise Veto("no")


class SyncTest(PluginTestCase):
    def test_sync_mounts_and_unmounts_the_difference(self):
        self.plugin("aa", self.mark("aa") + "def setup(api): pass")
        self.plugin("bb", self.mark("bb") + "def setup(api): pass",
                    requires={"aa": ">=1"})
        self.plugin("cc", self.mark("cc") + "def setup(api): pass")
        k = self.kernel(context="server")
        k.sync(self.state("aa"))
        self.assertEqual(k.mounted, ["aa"])
        mod_a = sys.modules["pm_plugin_aa"]
        k.sync(self.state("aa", "bb", "cc"))
        self.assertEqual(k.mounted, ["aa", "bb", "cc"])
        self.assertIs(sys.modules["pm_plugin_aa"], mod_a)  # kept, not redone
        # Same state: no-op.
        self.assertEqual(k.sync(self.state("aa", "bb", "cc")),
                         ["aa", "bb", "cc"])
        k.sync(self.state("aa", "bb", "cc", disabled=["aa"]))
        self.assertEqual(k.mounted, ["cc"])
        self.assertEqual(k.plugins["aa"].state, "disabled")
        self.assertEqual(k.plugins["bb"].state, "blocked")
        self.assertTrue(k.registry_empty("aa"))
        k.sync(state_mod.State())
        self.assertEqual(k.mounted, [])
        self.assertTrue(k.registry_empty())


class CommandTest(PluginTestCase):
    def parser(self):
        p = argparse.ArgumentParser()
        sub = p.add_subparsers(dest="command")
        sub.add_parser("task")
        return p, sub

    def test_apply_commands_to_real_parser(self):
        self.plugin("greet", """
def setup(api):
    def configure(p):
        p.add_argument("--loud", action="store_true")
    api.command("hello", hello, "say hello", configure=configure)
    api.command("crash", crash)
    api.command("user-error", user_error)
    api.command("bad-config", hello, configure=bad_configure)
    api.command("bad-result", lambda c, a: "text only")

def hello(ctx, args):
    return {"loud": args.loud}, "HELLO" if args.loud else "hello"

def crash(ctx, args):
    return 1 / 0

def user_error(ctx, args):
    raise ValueError("you did it wrong")

def bad_configure(p):
    raise RuntimeError("configure broke")
""", provides={"commands": ["hello", "crash", "user-error", "bad-config",
                            "bad-result"]})
        k = self.kernel()
        k.load(self.state("greet"), builtin_commands={"task"})
        parser = cli.build_parser(plugins=False)
        sub = next(a for a in parser._actions
                   if isinstance(a, argparse._SubParsersAction))
        added = k.apply_commands(sub, cli.add_command)
        self.assertEqual(added, ["hello", "crash", "user-error", "bad-result"])
        self.assertNotIn("bad-config", sub.choices)
        self.assertIn("configure broke", k.plugins["greet"].error)
        self.assertIn("[plugin greet] say hello", parser.format_help())
        args = parser.parse_args(["hello", "--loud", "--json"])
        data, text = args.func(None, args)
        self.assertEqual((data, text), ({"loud": True}, "HELLO"))
        args = parser.parse_args(["crash"])
        with self.assertRaises(cli.PMError) as cm:
            args.func(None, args)
        self.assertEqual(str(cm.exception), "plugin greet crashed in command "
                         "crash: ZeroDivisionError: division by zero")
        args = parser.parse_args(["user-error"])
        with self.assertRaisesRegex(ValueError, "you did it wrong"):
            args.func(None, args)
        args = parser.parse_args(["bad-result"])
        with self.assertRaisesRegex(cli.PMError, "expected \\(data, text\\)"):
            args.func(None, args)
        # Re-applying to a new parser tree works (cli.main runs many times).
        _, sub2 = self.parser()
        self.assertEqual(k.apply_commands(sub2, cli.add_command),
                         ["hello", "crash", "user-error", "bad-result"])
        # A name already taken in the tree is skipped, never replaced.
        p3 = argparse.ArgumentParser()
        sub3 = p3.add_subparsers()
        sub3.add_parser("hello")
        self.assertNotIn("hello", k.apply_commands(sub3, cli.add_command))
        k.unmount("greet")
        _, sub4 = self.parser()
        self.assertEqual(k.apply_commands(sub4, cli.add_command), [])


class SettingsAndStateTest(PluginTestCase):
    def setUp(self):
        super().setUp()
        self.conn = db.connect()
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "demo")

    def test_settings(self):
        self.plugin("cfg", "saved = []\ndef setup(api): saved.append(api)\n",
                    settings={
                        "frozen": {"type": "boolean", "default": False,
                                   "scope": "project"},
                        "limit": {"type": "integer", "default": 5,
                                  "minimum": 1},
                        "name": {"type": "string"}})
        k = self.kernel()
        k.load(self.state("cfg"))
        api = sys.modules["pm_plugin_cfg"].saved[0]
        self.assertEqual(api.settings(self.conn),
                         {"frozen": False, "limit": 5, "name": ""})
        api.set_setting(self.conn, "frozen", True, project="demo")
        api.set_setting(self.conn, "limit", 9)
        self.assertEqual(api.settings(self.conn, "demo"),
                         {"frozen": True, "limit": 9, "name": ""})
        self.assertEqual(api.settings(self.conn)["frozen"], False)
        with self.assertRaisesRegex(ValueError, "project-scoped"):
            api.set_setting(self.conn, "frozen", True)
        with self.assertRaisesRegex(ValueError, ">= 1"):
            api.set_setting(self.conn, "limit", 0)
        with self.assertRaisesRegex(ValueError, "no setting 'nope'"):
            api.set_setting(self.conn, "nope", 1)
        # A bad stored value is ignored (default used) and noted.
        from pmtool import prefs
        prefs.set_pref(self.conn, "global", "plugin.cfg.limit", "lots")
        self.assertEqual(api.settings(self.conn)["limit"], 5)
        self.assertIn("plugin.cfg.limit", k.plugins["cfg"].notes[0])
        api.set_setting(self.conn, "limit", None)
        self.assertNotIn("plugin.cfg.limit", prefs.list_prefs(self.conn,
                                                              "global"))
        self.assertTrue(os.path.isdir(api.data_dir))
        self.assertEqual(api.data_dir,
                         os.path.join(self.home, "plugin-data", "cfg"))

    def test_enable_disable_records(self):
        root = self.plugin("rec", "def setup(api): pass")
        from pmtool.plugins import manifest
        m = manifest.load(root)
        rec = state_mod.enable(self.conn, m)
        self.assertEqual(rec["path"], os.path.realpath(root))
        self.assertTrue(rec["digest"].startswith("sha256:"))
        st = state_mod.read_conn(self.conn)
        self.assertEqual(st.enabled["rec"]["version"], "1.0.0")
        self.assertEqual(self.kernel().load(st), ["rec"])
        state_mod.disable(self.conn, "rec", project="demo")
        st = state_mod.read_conn(self.conn, "demo")
        self.assertTrue(st.is_disabled("rec"))
        self.assertFalse(state_mod.read_conn(self.conn).is_disabled("rec"))
        state_mod.disable(self.conn, "rec")
        self.assertEqual(state_mod.read_conn(self.conn).disabled, {"rec"})
        state_mod.enable(self.conn, m, project="demo")  # clears both layers
        self.assertFalse(state_mod.read_conn(self.conn, "demo")
                         .is_disabled("rec"))
        self.assertTrue(state_mod.forget(self.conn, "rec"))
        self.assertFalse(state_mod.forget(self.conn, "rec"))
        self.assertEqual(state_mod.read_conn(self.conn).enabled, {})
        # Unknown projects don't raise.
        self.assertEqual(state_mod.read_conn(self.conn, "nope").enabled, {})

    def test_read_without_db_creates_nothing(self):
        other = os.path.join(self.tmp, "absent", "pm.db")
        with mock.patch.dict(os.environ, {"PM_DB": other}):
            st = state_mod.read()
        self.assertEqual(st.enabled, {})
        self.assertFalse(os.path.exists(os.path.dirname(other)))


class BootTest(PluginTestCase):
    def setUp(self):
        super().setUp()
        conn = db.connect()
        self.addCleanup(conn.close)
        self.conn = conn
        self.addCleanup(boot.reset)

    def enable(self, root):
        from pmtool.plugins import manifest
        state_mod.enable(self.conn, manifest.load(root))

    def test_mount_cli_end_to_end(self):
        self.enable(self.plugin("hi", """
def setup(api):
    api.command("hi", lambda ctx, args: ({"hi": 1}, "hi there"))
""", provides={"commands": ["hi"]}))
        parser = cli.build_parser(plugins=False)
        sub = next(a for a in parser._actions
                   if isinstance(a, argparse._SubParsersAction))
        self.assertEqual(boot.mount_cli(sub), ["hi"])
        self.assertEqual(boot.kernel().context, "cli")
        self.assertEqual(boot.status()[0]["state"], "mounted")
        args = parser.parse_args(["hi"])
        self.assertEqual(args.func(None, args), ({"hi": 1}, "hi there"))
        # Later calls (a new parser per cli.main) don't re-run setup.
        mod = sys.modules["pm_plugin_hi"]
        sub2 = next(a for a in cli.build_parser(plugins=False)._actions
                    if isinstance(a, argparse._SubParsersAction))
        self.assertEqual(boot.mount_cli(sub2), ["hi"])
        self.assertIs(sys.modules["pm_plugin_hi"], mod)
        # Disabling takes effect on the next call.
        state_mod.disable(self.conn, "hi")
        sub3 = next(a for a in cli.build_parser(plugins=False)._actions
                    if isinstance(a, argparse._SubParsersAction))
        self.assertEqual(boot.mount_cli(sub3), [])
        self.assertNotIn("pm_plugin_hi", sys.modules)

    def test_builtin_commands_win(self):
        self.enable(self.plugin("grab", self.mark("grab")
                                + "def setup(api): api.command('task', print)",
                                provides={"commands": ["task"]}))
        sub = next(a for a in cli.build_parser(plugins=False)._actions
                   if isinstance(a, argparse._SubParsersAction))
        self.assertEqual(boot.mount_cli(sub), [])
        self.assertFalse(self.marked("grab"))
        self.assertIn("built-in", boot.status()[0]["error"])

    def test_safe_mode(self):
        self.enable(self.plugin("safe", self.mark("safe")
                                + "def setup(api): pass"))
        _, sub = CommandTest.parser(self)
        with mock.patch.dict(os.environ, {"PM_NO_PLUGINS": "1"}):
            self.assertEqual(boot.mount_cli(sub), [])
            self.assertEqual(boot.mount_server(), [])
            self.assertFalse(boot.sync(force=True))
        self.assertFalse(self.marked("safe"))
        self.assertIsNone(boot.kernel())

    def test_boot_never_raises(self):
        _, sub = CommandTest.parser(self)
        with mock.patch.object(kernel_mod, "current",
                               side_effect=RuntimeError("kernel bug")):
            self.assertEqual(boot.mount_cli(sub), [])
            self.assertEqual(boot.mount_server(object()), [])
        self.assertIn("boot.mount_cli failed: RuntimeError: kernel bug",
                      self.read_log())
        with mock.patch.object(kernel_mod, "peek",
                               side_effect=RuntimeError("bug")):
            self.assertFalse(boot.sync(force=True))
            self.assertEqual(boot.status(), [])
            self.assertEqual(boot.board_payload(), {"plugins": []})
            self.assertIsNone(boot.model_runner("x"))
            self.assertIsNone(boot.test_runner("x"))
        # A broken sub object, too.
        self.assertEqual(boot.mount_cli(None), [])

    def test_cli_keeps_working_with_broken_plugins(self):
        self.enable(self.plugin("dies-import", "raise RuntimeError('x')\n"))
        self.enable(self.plugin("dies-setup",
                                "def setup(api): raise RuntimeError('y')\n"))
        sub = next(a for a in cli.build_parser(plugins=False)._actions
                   if isinstance(a, argparse._SubParsersAction))
        self.assertEqual(boot.mount_cli(sub), [])
        states = {i["name"]: i["state"] for i in boot.status()}
        self.assertEqual(states, {"dies-import": "failed",
                                  "dies-setup": "failed"})
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main(["--version"])
        self.assertEqual(rc, 0)

    def test_server_mount_and_sync(self):
        root = self.plugin("srv", "def setup(api): pass",
                           provides={"static": ["s.js"]},
                           files={"static/s.js": "export function mount(){}"})
        self.assertEqual(boot.mount_server(object()), [])
        self.assertFalse(boot.sync())  # rate limited
        self.enable(root)
        self.assertTrue(boot.sync(force=True))
        self.assertEqual(boot.kernel().mounted, ["srv"])
        self.assertEqual(boot.board_payload()["plugins"][0]["modules"],
                         ["/plugins/srv/s.js"])

    def test_singleton_follows_pm_db(self):
        k1 = kernel_mod.current("cli")
        self.assertIs(kernel_mod.current("cli"), k1)
        with mock.patch.dict(os.environ,
                             {"PM_DB": os.path.join(self.tmp, "other.db")}):
            self.assertIsNot(kernel_mod.current("cli"), k1)


if __name__ == "__main__":
    unittest.main()
