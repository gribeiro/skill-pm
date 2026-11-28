"""``pm``'s lazy parser (``pmtool.lazy_parser``): ``cli.main`` builds real
argparse parsers only for the command it runs, and gets the same help,
errors and parse results as the full build for every command path."""

import argparse
import contextlib
import io
import os
import tempfile
import unittest
from unittest import mock

from pmtool import cli, lazy_parser


def paths(parser, prefix=()):
    """Every command path of a full parser: ("task",), ("task", "add")..."""
    for a in parser._actions:
        if isinstance(a, argparse._SubParsersAction):
            for name, p in a.choices.items():
                yield prefix + (name,)
                for x in paths(p, prefix + (name,)):
                    yield x


_FULL = []


def full_parser():
    """One full build, reused (parsing doesn't change a parser)."""
    if not _FULL:
        _FULL.append(cli.build_parser([], plugins=False))
    return _FULL[0]


def outcome(argv, lazy):
    """What parsing ``argv`` does: ("ok", func, namespace without func),
    ("usage", message, usage) or ("exit", code, stdout)."""
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            p = (cli.build_parser(argv, plugins=False, lazy=True) if lazy
                 else full_parser())
            ns = p.parse_args(argv)
    except cli._UsageError as e:
        return ("usage",) + tuple(e.args)
    except SystemExit as e:
        return ("exit", e.code, out.getvalue())
    d = dict(vars(ns))
    func = d.pop("func", None)
    # Wrapped handlers are new closures per build: compare their names.
    return ("ok", getattr(func, "__qualname__", func), d)


def real_parsers(argv):
    """How many parsers the lazy build makes for ``argv`` (stubs too)."""
    made = []
    real = argparse.ArgumentParser.__init__

    def counting(self, *a, **kw):
        made.append(kw.get("add_help", True))
        real(self, *a, **kw)
    with mock.patch.object(argparse.ArgumentParser, "__init__", counting):
        cli.build_parser(argv, plugins=False, lazy=True)
    return len(made), made.count(False)


class Env(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = mock.patch.dict(os.environ, {
            "PM_DB": os.path.join(tmp.name, "pm.db"), "COLUMNS": "100"})
        env.start()
        self.addCleanup(env.stop)

    def same(self, argv):
        lazy, full = outcome(argv, True), outcome(argv, False)
        if lazy[0] == "ok" and lazy[2].get(lazy_parser.STUB):
            # A misread command line: main() builds everything.
            return
        self.assertEqual(lazy, full, argv)


class SameAsFullBuild(Env):
    def test_every_command_path(self):
        found = list(paths(full_parser()))
        self.assertGreater(len(found), 140)
        for path in found:
            argv = list(path)
            with self.subTest(path=" ".join(path)):
                self.same(argv + ["--help"])     # its help
                self.same(argv)                  # missing arguments
                self.same(argv + ["--no-such-flag"])
                self.same(["-p", "demo", "--json"] + argv + ["--help"])

    def test_top_level_help_errors_and_version(self):
        for argv in ([], ["--help"], ["-h"], ["bogus"], ["task", "bogus"],
                     ["--version"], ["-p"], ["--repo", "/x", "bogus"],
                     ["--json", "nope", "--key", "sk-ant-api03-SECRET"],
                     ["task", "--no-plugins", "bogus"],
                     ["--json", "--", "status"]):  # usage error on 3.9
            with self.subTest(argv=argv):
                self.same(argv)

    def test_parse_results(self):
        for argv in (["status"], ["-p", "demo", "status", "--json"],
                     ["--project=demo", "next"], ["-pdemo", "next"],
                     ["task", "add", "x", "Title", "--priority", "P0"],
                     ["task", "-p", "demo", "show", "x"],
                     ["--repo", "task", "status"],
                     ["comment", "add", "x", "--author", "worker", "hi"],
                     ["sprint", "update", "--health", "on-track", "--text", "ok"],
                     ["--proj", "status", "next"],
                     ["kb", "spike", "--all"]):
            with self.subTest(argv=argv):
                lazy, full = outcome(argv, True), outcome(argv, False)
                self.assertEqual(lazy, full)
                self.assertEqual(lazy[0], "ok")

    def test_misread_command_line_falls_back(self):
        # A pre-scan that ignores option values reads "-p status next" as
        # `status`; argparse runs `next`, built as a stub, and main() then
        # builds everything and runs it.
        def naive(tokens, value_opts):
            for i, t in enumerate(tokens):
                if not t.startswith("-"):
                    return i, t
            return None, None
        argv = ["-p", "status", "next"]
        with mock.patch.object(lazy_parser, "next_command", naive):
            self.assertTrue(outcome(argv, True)[2].get(lazy_parser.STUB))
            ran = []
            with mock.patch.object(cli, "cmd_next",
                                   lambda c, a: ran.append(a.command)
                                   or ({}, "")), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(argv), 0)
        self.assertEqual(ran, ["next"])


class Laziness(Env):
    def test_builds_only_the_command_it_runs(self):
        total, stubs = real_parsers(["status"])
        # pm, its global options' parent, status, and one stub per other
        # top-level command: far from the ~300 of a full build.
        self.assertLess(total - stubs, 6)
        total, stubs = real_parsers(["task", "add", "x", "T"])
        self.assertLess(total - stubs, 8)

    def test_registration_that_needs_real_parsers_builds_everything(self):
        def odd(sub):
            p = cli.add_command(sub, "odd", None, "odd")
            p.format_help()  # not something the recorders model
        with mock.patch.object(cli, "REGISTRARS", cli.REGISTRARS + [odd]):
            lazy = outcome(["status"], True)
            self.assertIn("odd", cli.build_parser(
                ["status"], plugins=False, lazy=True).format_help())
        self.assertEqual(lazy, outcome(["status"], False))
        self.assertEqual(lazy[0], "ok")

    def test_subcommands_and_choices_work_on_recorders(self):
        rec = lazy_parser.LazySubparsers()
        g = cli.add_command(rec, "grp", None, "group")
        gs = g.add_subparsers(dest="grp_cmd", required=True)
        a = cli.add_command(gs, "a", lambda c, a: ({}, ""), "a")
        a.add_argument("--n", default=3)
        self.assertIs(cli.subcommands(rec, "grp"), gs)
        self.assertIn("grp", rec.choices)
        self.assertEqual(gs.choices["a"].get_default("n"), 3)
        with self.assertRaises(KeyError):
            cli.subcommands(gs, "a")


if __name__ == "__main__":
    unittest.main()
