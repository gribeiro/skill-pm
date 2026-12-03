"""What ``pm``'s cheap commands import, so its start-up does not grow back.

Agents run ``pm`` about 700 times a sprint and the test suite starts it
thousands of times; most of a call's CPU used to be imports (the secret
masker's regexes, the model registry's HTTP stack, the plugin kernel and
its state read) that ``pm --version``, ``pm --help`` and the reading
commands never use. Each test runs one command in a fresh process (through
``bin/pm``, as agents do) and checks, by module name rather than by
milliseconds (time is flaky under load), what it loaded.

When one fails: a module named here started being imported at module
level on the command's path. Import it inside the function that needs it
(see the comments at the top of ``pmtool/cli.py`` and ``pmtool/db.py``);
``python3 -X importtime bin/pm ARGS`` shows which module pulls it in.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

from pmtool import cli, db, hosts, lazy_re, plugin_trust
from tests.test_plugin_wiring import WiringTestCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PM = os.path.join(ROOT, "bin", "pm")
MASKER = ("pmtool.mask_rules", "pmtool.transcript_mask", "pmtool.text_mask",
          "pmtool.usage_mask")

# Runs bin/pm ARGV in this process, then reports what it loaded: the module
# names and how many of the masker's patterns were compiled.
CHILD = r"""
import contextlib, io, json, runpy, sys
argv = json.loads(sys.argv[1])
sys.argv = [%(pm)r] + argv
rc = None
with contextlib.redirect_stdout(io.StringIO()) as out:
    try:
        runpy.run_path(%(pm)r, run_name="__main__")
    except SystemExit as e:
        rc = e.code
compiled = 0
lazy = sys.modules.get("pmtool.lazy_re")
if lazy is not None:
    for name in %(masker)r:
        mod = sys.modules.get(name)
        for v in (vars(mod).values() if mod is not None else ()):
            items = v if isinstance(v, (list, tuple)) else [v]
            for x in items:
                x = x[-1] if isinstance(x, tuple) and x else x
                if isinstance(x, lazy.LazyPattern) and "_rx" in vars(x):
                    compiled += 1
print(json.dumps({"rc": rc, "out": out.getvalue(), "compiled": compiled,
                  "modules": sorted(sys.modules)}))
"""

# Never on the path of a command below: the board server, the network
# stack the model registry tests models with, thread pools (pm merge),
# the plugin kernel and its hooks (mounted only when a plugin can run:
# cli._READS), argparse's colours when nothing can show them.
EVERY = ("curses", "_curses", "pmtool.tui_cli", "pmtool.tui_model",
         "pmtool.tui_render", "pmtool.tui_terminal", "pmtool.tui_frame",
         "pmtool.tui_keys", "pmtool.server", "pmtool.routes", "http.server", "http.client",
         "socketserver", "ssl", "urllib.request", "concurrent.futures",
         "logging", "pmtool.worker_runtime", "pmtool.model_registry",
         "pmtool.plugins.kernel", "pmtool.plugins.hooks", "_colorize",
         # pm's setup page compares versions only where the knowledge base
         # is read or written anyway (pmtool/kb_setup.py).
         "pmtool.kb_setup",
         # Squad types are read only by the commands that use them.
         "pmtool.squad_types", "pmtool.squad_types_cli",
         "pmtool.squad_type_use",
         # Python 3.14+'s shutil loads bz2, lzma and zstd (argparse measures
         # the terminal without it: cli._columns; tempfile loads it too);
         # hashlib loads OpenSSL; uuid its C module.
         "shutil", "tempfile", "hashlib", "uuid")

# pm --version answers in bin/pm, before the CLI loads.
VERSION = EVERY + MASKER + ("pmtool.cli", "pmtool.db", "argparse", "sqlite3",
                            "subprocess", "pmtool.lazy_parser",
                            "pmtool.plugins.state")

# pm --help builds the parser (stubs from pmtool.cli_index) and opens no
# database: no masker, no database guard, no plugin state, no request or
# squad code.
HELP = EVERY + MASKER + ("pmtool.install_guard", "pmtool.home", "ctypes",
                         "pmtool.plugins.state", "pmtool.assistant",
                         "pmtool.squad_runtime", "pmtool.kb",
                         "pmtool.roadmap_order")

# pm task --help also imports the modules that add to pm task (some load
# the masker's modules; their patterns stay uncompiled).
GROUP_HELP = EVERY + ("pmtool.install_guard", "pmtool.plugins.state")

# The reading commands compile none of the masker's patterns: the pref key
# and the label they check are pm's own constants (pmtool/own_idents.py),
# and a host session's id is checked only where hosts are on
# (pmtool/hosts.py: role_of; a test database has them off). pm status reads
# the knowledge base's plugin state (pmtool.plugins.state) on its own
# connection.
READ = EVERY

# These don't load the masker's modules at all (pm status in a plain folder
# does, for the message that it is no repository: pmtool/no_repo.py).
READ_UNMASKED = READ + MASKER


class StartupImportsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        conn = db.connect()
        try:
            db.upsert_project(conn, "demo")
            if db.get_task(conn, "demo", "first") is None:
                db.add_task(conn, "demo", "first", "The first task")
            conn.commit()
        finally:
            conn.close()
        cls.cwd = tempfile.mkdtemp()  # not a repository: -p names it
        # The user at a terminal (no agent or host session: the suite may
        # run inside one), with nothing forcing colours.
        drop = {"FORCE_COLOR", "PYTHON_COLORS", "PM_NO_PLUGINS",
                hosts.PARENT_ENV}
        drop.update(plugin_trust.AGENT_ENVS, hosts.SESSION_ENVS.values(),
                    hosts.PID_ENVS.values())
        cls.env = {k: v for k, v in os.environ.items() if k not in drop}

    def run_pm(self, *argv):
        code = CHILD % {"pm": PM, "masker": MASKER}
        r = subprocess.run([sys.executable, "-c", code, json.dumps(argv)],
                           cwd=self.cwd, env=self.env, capture_output=True,
                           text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def check(self, argv, forbidden, rcs=(0,), compiles=False):
        got = self.run_pm(*argv)
        self.assertIn(got["rc"], rcs, got["out"])
        mods = set(got["modules"])
        found = sorted(m for m in mods if any(
            m == f or m.startswith(f + ".") for f in forbidden))
        self.assertEqual(found, [], (
            "pm %s imported %s. Import it inside the function that needs "
            "it (python3 -X importtime bin/pm %s shows which module pulls "
            "it in; see tests/test_startup_imports.py)."
            % (" ".join(argv), ", ".join(found), " ".join(argv))))
        if compiles:
            return got
        self.assertEqual(got["compiled"], 0, (
            "pm %s compiled %d of the masker's patterns: something checks "
            "or masks text on this path, or a pattern is used at import "
            "time (pmtool/lazy_re.py)" % (" ".join(argv), got["compiled"])))
        return got

    def test_version(self):
        got = self.check(["--version"], VERSION)
        self.assertEqual(got["out"], "pm %s\n" % __import__("pmtool")
                         .__version__)

    def test_help(self):
        got = self.check(["--help"], HELP)
        self.assertIn("SkillPM project manager", got["out"])

    def test_task_help(self):
        self.check(["task", "--help"], GROUP_HELP)

    def test_status(self):
        self.check(["-p", "demo", "status"], READ)

    def test_status_json(self):
        self.check(["-p", "demo", "--json", "status"], READ)

    def test_next(self):
        self.check(["-p", "demo", "--json", "next"], READ_UNMASKED)

    def test_next_text(self):
        self.check(["-p", "demo", "next"], READ_UNMASKED)

    def test_task_show(self):
        self.check(["-p", "demo", "task", "show", "first"], READ)

    def test_task_list(self):
        self.check(["-p", "demo", "task", "list"], READ_UNMASKED)

    def test_orient_in_a_plain_folder(self):
        # The cwd is no repository: git is null, nothing heavy is loaded
        # (pmtool/no_repo.py).
        got = self.check(["-p", "demo", "--json", "orient"], READ_UNMASKED)
        self.assertIsNone(json.loads(got["out"])["git"])

    def test_request_wait_once(self):
        # 1: nothing waits on the PM (pmtool/request_wait.py)
        self.check(["-p", "demo", "request", "wait", "--timeout", "0"],
                   READ_UNMASKED, rcs=(0, 1))

    def test_version_fast_path_matches_the_parser(self):
        # bin/pm answers --version itself; it must print what argparse does.
        import contextlib
        import io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["--version"]), 0)
        self.assertEqual(self.run_pm("--version")["out"], out.getvalue())


class HostSessionTest(StartupImportsTest):
    """The same commands run by an agent in a host session: the same
    imports, and its id isn't checked (that compiles the masker) while
    hosts are off, as on this test database (pm_gate.check and the other
    readers of hosts.detect ask hosts.role_of and hosts.active first)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = dict(cls.env, CLAUDECODE="1",
                       CLAUDE_CODE_SESSION_ID="0f8fad5b-d9cb-469f-a165-"
                                              "70867728950e")


# Runs cli.main(ARGV) in a fresh process (no plugin kernel yet, as for an
# agent's pm call); with PROBE, pm next first logs an event, as a read
# that writes one would. Prints the plugin modules it loaded.
PLUGIN_CHILD = r"""
import contextlib, io, json, sys
sys.path.insert(0, %(root)r)
argv, probe = json.loads(sys.argv[1]), json.loads(sys.argv[2])
from pmtool import cli, db
if probe:
    real = cli.cmd_next

    def cmd_next(ctx, args):
        db.log_event(ctx.conn, ctx.project, "startup_probe", None, {})
        return real(ctx, args)
    cmd_next.__module__ = real.__module__   # the same handler: still a read
    cli.cmd_next = cmd_next
with contextlib.redirect_stdout(io.StringIO()):
    rc = cli.main(argv)
print(json.dumps({"rc": rc, "modules": sorted(
    m for m in sys.modules if m.startswith(("pm_plugin", "pmtool.plugins.")))}))
"""


class DeferredPluginsTest(WiringTestCase):
    """A read (cli._READS) reads no plugin state and imports no plugin
    code unless it logs an event; then the event hooks still get it."""

    def child(self, *argv, probe=False):
        code = PLUGIN_CHILD % {"root": ROOT}
        r = subprocess.run([sys.executable, "-c", code,
                            json.dumps(list(argv) + list(self.G)),
                            json.dumps(probe)], cwd=self.repo,
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(got["rc"], 0, r.stderr)
        return got["modules"]

    def test_reads_mount_nothing(self):
        self.gate()
        self.ok("task", "add", "a", "Do A")
        before = self.seen()
        for argv in (["status"], ["next"], ["task", "show", "a"],
                     ["task", "list"], ["log"]):
            with self.subTest(argv=argv):
                mods = self.child(*argv)
                self.assertNotIn("pmtool.plugins.kernel", mods)
                self.assertFalse([m for m in mods
                                  if m.startswith("pm_plugin")], mods)
        self.assertEqual(self.seen(), before)

    def test_a_read_that_logs_an_event_still_reaches_the_hooks(self):
        self.gate()
        mods = self.child("next", probe=True)
        self.assertIn("pmtool.plugins.kernel", mods)
        self.assertIn("cli startup_probe", self.seen())

    def test_other_commands_mount_before_they_run(self):
        self.gate()
        mods = self.child("task", "add", "b", "Do B")
        self.assertIn("pmtool.plugins.hooks", mods)
        self.assertIn("cli task_add", self.seen())

    def test_a_misread_command_line_mounts_as_before(self):
        built = []
        with mock.patch.object(cli, "build_parser",
                               lambda *a, **k: built.append((a, k))):
            args = cli.argparse.Namespace(func=cli.cmd_status)
            deferred = [("pmtool.cli.cmd_next", None)]
            cli._settle_plugins(deferred, args, ["status"], True)
        self.assertEqual(built, [((["status"],), {"plugins": True})])
        self.assertEqual(deferred, [])
        self.assertIsNone(db._on_log)


class MaskerCompilesOnFirstUseTest(unittest.TestCase):
    def test_import_compiles_nothing(self):
        code = ("import sys; sys.path.insert(0, %r)\n"
                "from pmtool import lazy_re, text_mask, usage_mask\n"
                "n = sum(1 for m in %r for v in vars(sys.modules[m]).values()"
                " if isinstance(v, lazy_re.LazyPattern) and '_rx' in vars(v))"
                "\nprint(n)" % (ROOT, MASKER))
        r = subprocess.run([sys.executable, "-c", code], capture_output=True,
                           text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "0")

    def test_every_pattern_is_what_re_compiles(self):
        # The same pattern string and flags as re.compile would have had,
        # and it compiles (a typo would otherwise show at first use).
        seen = 0
        for name in MASKER:
            mod = __import__(name, fromlist=["x"])
            for v in list(vars(mod).values()):
                items = v if isinstance(v, (list, tuple)) else [v]
                for x in items:
                    x = x[-1] if isinstance(x, tuple) and x else x
                    if isinstance(x, lazy_re.LazyPattern):
                        rx = re.compile(*x._args)
                        self.assertEqual((x.pattern, x.flags),
                                         (rx.pattern, rx.flags))
                        seen += 1
        self.assertGreater(seen, 100)


class LazyPatternTest(unittest.TestCase):
    def test_behaves_as_the_compiled_pattern(self):
        p = lazy_re.compile(r"(?P<k>[a-z]+)=(\d+)", re.I)
        rx = re.compile(r"(?P<k>[a-z]+)=(\d+)", re.I)
        self.assertNotIn("_rx", vars(p))
        text = "A=1 bb=22 c=x"
        self.assertEqual(p.search(text).span(), rx.search(text).span())
        self.assertEqual(p.findall(text), rx.findall(text))
        self.assertEqual([m.group("k") for m in p.finditer(text)],
                         [m.group("k") for m in rx.finditer(text)])
        self.assertEqual(p.sub("-", text), rx.sub("-", text))
        self.assertEqual(p.subn("-", text), rx.subn("-", text))
        self.assertEqual(p.split(text), rx.split(text))
        self.assertIsNone(p.match("=1"))
        self.assertIsNotNone(p.fullmatch("abc=12"))
        self.assertEqual((p.pattern, p.flags, p.groups, p.groupindex),
                         (rx.pattern, rx.flags, rx.groups, rx.groupindex))
        self.assertIs(p.compiled(), p.compiled())
        self.assertEqual(repr(p), repr(rx))

    def test_rest_of_re_is_re(self):
        self.assertIs(lazy_re.S, re.S)
        self.assertIs(lazy_re.escape, re.escape)
        self.assertIs(lazy_re.error, re.error)
        self.assertIs(lazy_re.sub, re.sub)
        rx = re.compile("a")
        self.assertIs(lazy_re.compile(rx), rx)
        self.assertEqual(lazy_re.compile(lazy_re.compile("b")).pattern, "b")

    def test_bad_pattern_raises_re_error_at_first_use(self):
        p = lazy_re.compile("(")
        with self.assertRaises(re.error):
            p.search("x")

    def test_read_only(self):
        p = lazy_re.compile("a")
        with self.assertRaises(AttributeError):
            p.pattern = "b"

    def test_first_use_from_many_threads_compiles_once(self):
        p = lazy_re.compile(r"x+")
        made = []
        real = re.compile

        def counting(*a, **k):
            made.append(a)
            return real(*a, **k)

        go = threading.Barrier(8)
        results = []

        def use():
            go.wait()
            results.append(p.search("axxb").group())

        with mock.patch.object(lazy_re._re, "compile", counting):
            threads = [threading.Thread(target=use) for _ in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(results, ["xx"] * 8)
        self.assertEqual(len(made), 1)


class OwnIdentifiersTest(unittest.TestCase):
    """pmtool/own_idents.py answers for the masker without loading it,
    only where the masker gives the same answer."""

    def test_the_masker_passes_every_known_identifier(self):
        from pmtool import own_idents, text_mask
        seen = 0
        for what, values in own_idents.KNOWN.items():
            for v in values:
                self.assertEqual(text_mask.check_identifier(what, v), v)
                self.assertEqual(own_idents.check_identifier(what, v), v)
                seen += 1
        self.assertGreater(seen, 0)

    def test_anything_else_goes_to_the_masker(self):
        from pmtool import own_idents, text_mask
        key = "AKIA" + "IOSFODNN7EXAMPLE"   # AWS's documented example id
        with self.assertRaises(text_mask.SecretLike):
            own_idents.check_identifier("label", key.lower())
        # a known value under another name is checked as usual
        self.assertEqual(own_idents.check_identifier("squad name",
                                                     "from-user"),
                         "from-user")
        self.assertEqual(own_idents.check_identifier("label", ["a"]), ["a"])

    def test_the_readers_use_them(self):
        from pmtool import own_idents, prefs, ranking
        self.assertIn(ranking.PREF_KEY, own_idents.KNOWN["pref key"])
        self.assertEqual(prefs.check_key(ranking.PREF_KEY), ranking.PREF_KEY)
        self.assertEqual(db.clean_label("From-User"), "from-user")

    def test_needs_ask_writer_default_is_the_user(self):
        import inspect
        from pmtool import needs_ask, text_mask
        for fn in (needs_ask.answer, needs_ask.undo):
            self.assertEqual(
                inspect.signature(fn).parameters["writer"].default,
                text_mask.USER)


class TerminalColumnsTest(unittest.TestCase):
    """cli._columns is shutil.get_terminal_size().columns, without
    importing shutil."""

    def test_same_as_shutil(self):
        import shutil
        for cols in (None, "", "0", "-3", "abc", "57", "200"):
            env = {k: v for k, v in os.environ.items()
                   if k not in ("COLUMNS", "LINES")}
            if cols is not None:
                env["COLUMNS"] = cols
            with self.subTest(COLUMNS=cols), \
                    mock.patch.dict(os.environ, env, clear=True):
                self.assertEqual(cli._columns(),
                                 shutil.get_terminal_size().columns)

    def test_help_is_as_wide_as_before(self):
        import argparse
        with mock.patch.dict(os.environ, {"COLUMNS": "61"}):
            kw = {"color": False} if cli._HAS_COLOR else {}
            ours = cli._Parser(prog="x", description="d " * 60, **kw)
            plain = argparse.ArgumentParser(prog="x", description="d " * 60,
                                            **kw)
            for p in (ours, plain):
                p.add_argument("--flag", help="h " * 40)
            self.assertIs(ours.formatter_class, cli._Formatter)
            self.assertEqual(ours.format_help(), plain.format_help())


class RoleWithoutIdsTest(unittest.TestCase):
    """hosts.role_of is hosts.detect's role; hosts.names_parent says when
    hosts.resolve could change it."""

    ENVS = (
        {},
        {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "cc-0001"},
        {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "not an id!"},
        {"CLAUDECODE": "1"},
        {"CODEX_THREAD_ID": "cx-0002"},
        {"ANTIGRAVITY_AGENT": "1", "ANTIGRAVITY_CONVERSATION_ID": "ag-3"},
        {"PM_AGENT": "1", "CLAUDECODE": "1", hosts.SQUAD_ENV: "api"},
        {"PM_AGENT": "1", "PM_WORKER_TASK": "t1"},
        {"PM_AGENT": "1", "PM_REQUEST": "demo:1"},
        {"PM_AGENT": "1", hosts.ROADMAP_ENV: "demo"},
        {"PM_AGENT": "1", hosts.INSIGHTS_ENV: "1"},
        {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "cc-4",
         hosts.PARENT_ENV: "claude-code:cc-0001"},
        {"CLAUDECODE": "1", hosts.PARENT_ENV: "nonsense"},
    )

    def base(self):
        drop = {hosts.PARENT_ENV, hosts.SQUAD_ENV, hosts.ROADMAP_ENV,
                hosts.INSIGHTS_ENV, "PM_WORKER_TASK", "PM_REQUEST"}
        drop.update(plugin_trust.AGENT_ENVS, hosts.SESSION_ENVS.values(),
                    hosts.PID_ENVS.values())
        return {k: v for k, v in os.environ.items() if k not in drop}

    def test_same_role_as_detect(self):
        for extra in self.ENVS:
            env = dict(self.base(), **extra)
            with self.subTest(env=extra):
                d = hosts.detect(env)
                self.assertEqual(hosts.role_of(env), d["role"])
                self.assertEqual(hosts.names_parent(env),
                                 d["role"] == "host" and "parent" in d)


if __name__ == "__main__":
    unittest.main()
