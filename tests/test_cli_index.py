"""``pm`` imports only the CLI modules the command it runs needs
(pmtool/cli_index.py; the index is a cache in pmtool/__pycache__/).

Every ``pm`` process imported all ``*_cli`` modules and the board server
to register their commands (about 0.1 CPU-second of a 0.29 s ``pm
next``). The others' commands are now stubs from the index; the lazy
parser tests (tests/test_lazy_parser.py) check that help, errors and
parse results stay those of the full build for every command path.
The index is derived: rebuilt when a module changes, never committed (it
was pmtool/cli_index.json, rewritten by hand after most merges).
"""

import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from pmtool import cli, cli_index, lazy_parser, plugin_trust

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PROBE = r"""
import os, sys
sys.path.insert(0, %r)
from pmtool.cli import main
try:
    main(sys.argv[1:])
except SystemExit:
    pass
mods = sorted(m for m in sys.modules if m.startswith("pmtool."))
with open(os.environ["PM_TEST_MODULES_OUT"], "w") as f:
    f.write("\n".join(mods))
"""


def imported(*argv):
    """The pmtool modules a ``pm`` process running ``argv`` imports."""
    with tempfile.TemporaryDirectory() as tmp:
        env = {k: v for k, v in os.environ.items()
               if k not in plugin_trust.AGENT_ENVS}
        env.update(PM_DB=os.path.join(tmp, "pm.db"),
                   PM_HOME=os.path.join(tmp, "home"), PM_NO_PLUGINS="1")
        out_file = os.path.join(tmp, "modules.txt")
        env["PM_TEST_MODULES_OUT"] = out_file
        subprocess.run([sys.executable, "-c", PROBE % ROOT] + list(argv),
                       cwd=tmp, env=env, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=60)
        with open(out_file) as f:
            out = f.read()
    return set(out.split())


class TheIndexIsRight(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.built = {e["module"]: e for e in cli_index.build()["modules"]}
        cls.index = cli_index.current()

    def test_every_entry_is_what_registration_does(self):
        self.assertGreater(len(self.index), 10)
        self.assertEqual(sorted(self.index), sorted(cli.PLUGINS))
        for mod in self.index:
            with self.subTest(mod):
                self.assertEqual(self.index[mod], self.built[mod])

    def test_it_is_not_in_the_repo(self):
        # A committed index went stale with every *_cli.py edit, and two
        # branches' rewrites conflicted.
        self.assertFalse(os.path.exists(os.path.join(ROOT, "pmtool",
                                                     "cli_index.json")))
        self.assertIn("__pycache__", cli_index.INDEX_FILE)

    def test_a_changed_or_new_module_is_imported(self):
        index = dict(self.index)
        mod = "pmtool.kb_cli"
        self.assertIn(mod, cli_index.stubs_for("status", [mod], index))
        index[mod] = dict(index[mod], fingerprint=[1, 2])
        self.assertEqual(cli_index.stubs_for("status", [mod], index), {})
        self.assertEqual(cli_index.stubs_for(
            "status", ["pmtool.new_feature_cli"], index), {})

    def test_the_command_s_modules_are_imported(self):
        # kb_cli adds kb; milestone_cli adds an option to status.
        got = cli_index.stubs_for("kb", cli.PLUGINS, self.index)
        self.assertNotIn("pmtool.kb_cli", got)
        self.assertNotIn("pmtool.milestone_cli",
                         cli_index.stubs_for("status", cli.PLUGINS,
                                             self.index))
        self.assertNotIn("pmtool.template_cli",
                         cli_index.stubs_for("task", cli.PLUGINS, self.index))
        self.assertIn("pmtool.server", cli_index.stubs_for(None, cli.PLUGINS,
                                                           self.index))

    def test_a_missing_or_broken_index_imports_everything(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = os.path.join(tmp, "i.json")
            self.assertEqual(cli_index.load(bad), {})
            with open(bad, "w") as f:
                f.write("{not json")
            self.assertEqual(cli_index.load(bad), {})


class TheCacheFollowsTheCode(unittest.TestCase):
    """:func:`cli_index.current` rebuilds the cache when a module is new
    or changed, so nobody rewrites an index after a merge."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "cache", "cli_index.json")

    def test_a_missing_cache_is_built_and_written(self):
        got = cli_index.current(path=self.path)
        self.assertIn("pmtool.kb_cli", got)
        self.assertEqual(cli_index.load(self.path), got)

    def test_a_changed_module_rebuilds_it(self):
        cli_index.current(path=self.path)
        stale = cli_index.load(self.path)
        stale["pmtool.kb_cli"]["fingerprint"] = [1, 2]
        stale["pmtool.kb_cli"]["tops"] = [["kb", "old help"]]
        cli_index._write({"comment": "", "modules": list(stale.values())},
                         self.path)
        with mock.patch.object(cli_index, "build",
                               wraps=cli_index.build) as build:
            got = cli_index.current(path=self.path)
            self.assertEqual(build.call_count, 1)
            # Current again: no second build.
            cli_index.current(path=self.path)
            self.assertEqual(build.call_count, 1)
        self.assertEqual(got["pmtool.kb_cli"]["fingerprint"],
                         cli_index.fingerprint("pmtool.kb_cli"))
        self.assertNotEqual(got["pmtool.kb_cli"]["tops"], [["kb", "old help"]])

    def test_an_unwritable_cache_still_gives_the_index(self):
        os.makedirs(os.path.dirname(self.path))
        with mock.patch.object(cli_index, "_write",
                               side_effect=PermissionError("read-only")):
            got = cli_index.current(path=self.path)
        self.assertIn("pmtool.kb_cli", got)
        self.assertFalse(os.path.exists(self.path))

    def test_a_failed_build_imports_the_stale_modules(self):
        cli_index.current(path=self.path)
        stale = cli_index.load(self.path)
        stale["pmtool.kb_cli"]["fingerprint"] = [1, 2]
        cli_index._write({"comment": "", "modules": list(stale.values())},
                         self.path)
        with mock.patch.object(cli_index, "build",
                               side_effect=ImportError("broken")):
            got = cli_index.current(path=self.path)
        self.assertNotIn("pmtool.kb_cli", got)
        self.assertIn("pmtool.inbox_cli", got)
        self.assertNotIn("pmtool.kb_cli",
                         cli_index.stubs_for("status", cli.PLUGINS, got))

    def test_a_module_that_needs_real_parsers_is_always_imported(self):
        index = {"pmtool.kb_cli": {
            "module": "pmtool.kb_cli", "full": True, "tops": [],
            "touches": [], "fingerprint": cli_index.fingerprint("pmtool.kb_cli")}}
        self.assertEqual(cli_index.stubs_for("status", ["pmtool.kb_cli"],
                                             index), {})


class StubsStayStubs(unittest.TestCase):
    def test_touching_a_stub_builds_everything(self):
        sub = lazy_parser.LazySubparsers({})
        sub.add_stub("kb", "the knowledge base")
        with self.assertRaises(lazy_parser.NeedFull):
            cli.subcommands(sub, "kb")
        with self.assertRaises(lazy_parser.NeedFull):
            sub.choices["kb"].add_argument("--x")

    def test_a_plugin_adding_to_a_stubbed_group_gets_the_full_build(self):
        calls = []
        real = cli.build_parser

        def plugin(sub, argv):
            calls.append(type(sub).__name__)
            cli.add_command(cli.subcommands(sub, "kb"), "extra", None, "x")
        with mock.patch.object(cli, "_mount_plugins", plugin):
            p = real(["status"], plugins=True, lazy=True)
        # The lazy try met the stub, then the full build ran it.
        self.assertEqual(calls[0], "LazySubparsers")
        self.assertEqual(calls[-1], "_SubParsersAction")
        self.assertEqual(p.parse_args(["status"]).func.__name__,
                         "cmd_status")


class ImportsPerCommand(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cli_index.current()     # the first pm after a code change builds it

    def test_help_and_next_import_no_cli_module_nor_the_server(self):
        for argv in (["--help"], ["-p", "demo", "next"]):
            with self.subTest(argv=argv):
                mods = imported(*argv)
                self.assertIn("pmtool.cli", mods)
                self.assertEqual(sorted(m for m in mods
                                        if m.endswith("_cli")), [])
                self.assertNotIn("pmtool.server", mods)

    def test_a_command_imports_its_own_modules(self):
        self.assertIn("pmtool.kb_cli", imported("-p", "demo", "kb", "list"))
        self.assertNotIn("pmtool.server", imported("-p", "demo", "status"))
        self.assertIn("pmtool.server", imported("serve", "--help"))


if __name__ == "__main__":
    unittest.main()
