"""The PM-only gate holds however pm is started (gate-holds-under-python-m).

Run as ``python3 -m pmtool.cli`` (or ``python3 pmtool/cli.py``, or through
runpy), cli.py is the module ``__main__``: its handlers were named
``__main__.cmd_merge`` and missed :data:`pmtool.pm_gate.PM_ONLY`, so any
agent could run ``pm merge``, ``pm sprint start``, ``pm recover --apply``
and the other PM-only commands defined in cli.py. Two fixes, each tested on
its own here: cli.py's ``__main__`` block hands over to the real
``pmtool.cli``, and :func:`pmtool.pm_gate.handler_name` names a pmtool file
by where it is, whatever name it was loaded under.

The full who-may-run-what grid (tests/test_hosts.py ``COMMANDS``) runs
in-process through ``runpy.run_module("pmtool.cli", run_name="__main__")``
(what ``-m`` does) and through a second copy of cli.py loaded under another
name; a slice runs in real processes for each way of starting pm."""

import contextlib
import io
import os
import runpy
import subprocess
import sys
import unittest
from unittest import mock

from pmtool import cli, pm_gate
from tests.test_hosts import (ACTORS, COMMANDS, GATE_WORDS, WHO, Base,
                              clean_env)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI_PY = os.path.join(ROOT, "pmtool", "cli.py")


def refused(err):
    return any(w in err for w in GATE_WORDS)


def _code(e):
    return e.code if isinstance(e.code, int) else (0 if e.code is None
                                                    else 1)


class GateEntryNames(unittest.TestCase):
    """handler_name, on handlers of a cli.py loaded under another name."""

    @classmethod
    def setUpClass(cls):
        # The `if __name__ == "__main__"` block does not run for this name.
        cls.copy = runpy.run_path(CLI_PY, run_name="cli_copy")

    def test_a_copy_of_cli_names_its_handlers_as_pmtool_cli(self):
        parser = self.copy["build_parser"]([], plugins=False)
        for argv, rule in COMMANDS:
            func = parser.parse_args(argv).func
            with self.subTest(cmd=" ".join(argv)):
                name = pm_gate.handler_name(func)
                self.assertTrue(name.startswith("pmtool."), name)
                self.assertEqual(
                    name, pm_gate.handler_name(
                        cli.build_parser([], plugins=False)
                        .parse_args(argv).func))

    def test_every_pm_only_command_of_the_copy_is_gated(self):
        parser = self.copy["build_parser"]([], plugins=False)
        for argv, rule in COMMANDS:
            with self.subTest(cmd=" ".join(argv)):
                args = parser.parse_args(argv)
                name = pm_gate.handler_name(args.func)
                pm_or_user_only = pm_gate.rule_for(args) is not None or name in pm_gate.USER_ONLY
                self.assertEqual(pm_or_user_only,
                                 any(cell == "R" for who, cell in zip(WHO, rule) if who != "assistant"))

    def test_a_handler_outside_pmtool_keeps_its_name(self):
        ns = {"__name__": "__main__"}
        exec("def cmd_x(ctx, args):\n    return None, ''\n", ns)
        self.assertEqual(pm_gate.handler_name(ns["cmd_x"]), "__main__.cmd_x")
        self.assertEqual(pm_gate.handler_name(None), "?.?")


class GateMatrixUnderDashM(Base):
    """Every cell of the who-may-run-what grid, as ``-m`` runs pm, then
    through a copy of cli.py whose own main runs the command."""

    def setUp(self):
        super().setUp()
        from pmtool import hosts
        hosts.claim(self.conn, "demo", self.actor("pm"))

    def _as_dash_m(self, argv):
        with mock.patch.object(sys, "argv", ["pm"] + argv):
            try:
                runpy.run_module("pmtool.cli", run_name="__main__",
                                 alter_sys=False)
            except SystemExit as e:
                return _code(e)
        return 0

    def _as_copy(self, argv):
        # The gate alone, on the copy's handlers: a copy's own main is not
        # run, since its PMError is not the one other modules raise (the
        # reason cli.py's __main__ block hands over to pmtool.cli).
        if not hasattr(self, "copy_parser"):
            self.copy_parser = runpy.run_path(
                CLI_PY, run_name="cli_copy")["build_parser"]([],
                                                           plugins=False)
        args, force = self.copy_parser.parse_args(argv), False
        ctx = cli.Context(args)
        try:
            pm_gate.check(ctx, args, force=force)
        except pm_gate.Refused as e:
            sys.stderr.write("pm: error: %s\n" % e)
            return 2
        finally:
            ctx.close()
        return 0

    def _grid(self, run, gate_only=False):
        from pmtool import hosts
        for argv, rule in COMMANDS:
            for who, want in zip(WHO, rule):
                if gate_only and who == "user":
                    # pm roadmap ack refuses the user itself, not the gate.
                    want = "A"
                with self.subTest(cmd=" ".join(argv), who=who):
                    out, err = io.StringIO(), io.StringIO()
                    with self.env(who), contextlib.redirect_stdout(out), \
                            contextlib.redirect_stderr(err):
                        rc = run(["-p", "demo"] + argv)
                    err = err.getvalue()
                    self.assertNotIn("couldn't check the PM role", err)
                    if want == "R":
                        self.assertEqual(rc, 2, err)
                        self.assertTrue(refused(err), err)
                    else:
                        self.assertFalse(refused(err), err)
        self.assertEqual(hosts.get_role(self.conn, "demo")["session"],
                         "cc-pm-0001")
        self.assertEqual([k for k, _ in self.events()], ["pm_claim"])

    def test_every_cell_through_run_module_as_main(self):
        self._grid(self._as_dash_m)

    def test_every_cell_through_a_copy_of_cli(self):
        self._grid(self._as_copy, gate_only=True)


class GateEntryProcesses(Base):
    """Real processes: ``-m``, the file's path, runpy, and a symlinked
    ``pm``, as a pm worker run (refused) and as the PM session and the
    user at a terminal (allowed, as before)."""

    SLICE = (["sprint", "start", "S9"], ["recover", "--apply"],
             ["merge", "nope"])

    def setUp(self):
        super().setUp()
        from pmtool import hosts
        hosts.claim(self.conn, "demo", self.actor("pm"))
        self.conn.commit()
        link = os.path.join(self.tmp, "bin", "pm")
        os.makedirs(os.path.dirname(link))
        os.symlink(os.path.join(ROOT, "bin", "pm"), link)
        runpy_code = ("import runpy, sys; sys.argv[0] = 'pm'; "
                      "runpy.run_module('pmtool.cli', run_name='__main__')")
        self.ways = {
            "-m": [sys.executable, "-m", "pmtool.cli"],
            "path": [sys.executable, CLI_PY],
            "runpy": [sys.executable, "-c", runpy_code],
            "symlink": [link],
        }

    def run_proc(self, way, who, argv):
        env = clean_env(ACTORS[who])
        env["PYTHONPATH"] = ROOT
        p = subprocess.run(self.ways[way] + ["-p", "demo"] + argv,
                           env=env, cwd=self.plain, capture_output=True,
                           text=True, timeout=60,
                           stdin=subprocess.DEVNULL)
        return p.returncode, p.stderr

    def test_a_worker_is_refused_every_way(self):
        for way in self.ways:
            for argv in self.SLICE:
                with self.subTest(way=way, cmd=" ".join(argv)):
                    rc, err = self.run_proc(way, "worker", argv)
                    self.assertEqual(rc, 2, err)
                    self.assertIn("is for the PM, and this is a pm worker "
                                  "run", err)

    def test_the_pm_and_the_user_are_not_refused(self):
        for way in ("-m", "path"):
            for who in ("pm", "user"):
                with self.subTest(way=way, who=who):
                    rc, err = self.run_proc(way, who,
                                            ["sprint", "start", "S9"])
                    self.assertFalse(refused(err), err)
                    # The sprint's name as its reader gets it
                    # (pmtool.sprint_text.named): repr for the user, an
                    # identifier as it is for the PM (an agent).
                    self.assertIn("no sprint 'S9'" if who == "user"
                                  else "no sprint S9 ", err)


if __name__ == "__main__":
    unittest.main()
