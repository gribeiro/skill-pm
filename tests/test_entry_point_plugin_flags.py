"""``python3 -m pmtool.cli`` registers a plugin's subcommands and their flags
exactly as the ``pm`` entry point does (bin/pm, also through a symlink),
and so do ``python3 -m pmtool``, the file's path and runpy.

cli.py run as ``__main__`` is a second copy of the module; its ``__main__``
block hands over to the real ``pmtool.cli`` (tests/test_gate_entry_points.py
is about the PM-only gate on the same path). Here: a user plugin whose
command has an option with a value, a switch, a typed default and a nested
subcommand with its own flag, enabled on a temp database, run each way with
the flags in different places; output and ``--help`` must be the same."""

import json
import os
import subprocess
import sys

from pmtool import db
from pmtool.plugins import manifest as manifest_mod
from pmtool.plugins import state as state_mod
from tests.test_plugin_support import PluginTestCase, make_plugin

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN_PM = os.path.join(ROOT, "bin", "pm")
CLI_PY = os.path.join(ROOT, "pmtool", "cli.py")

CODE = """
def setup(api):
    def cmd(ctx, args):
        data = {"loud": args.loud, "times": args.times, "tag": args.tag,
                "sub": args.sub, "deep": getattr(args, "deep", None),
                "project": ctx.project}
        return data, json.dumps(data, sort_keys=True)

    def configure(p):
        p.add_argument("--loud", action="store_true", help="say it loud")
        p.add_argument("--times", type=int, default=1, help="how often")
        p.add_argument("--tag", metavar="TAG", help="a tag")
        sub = p.add_subparsers(dest="sub")
        one = sub.add_parser("one", help="the first")
        one.add_argument("--deep", action="store_true", help="go deep")

    api.command("flagged", cmd, "a command with flags", configure=configure)

import json
"""


class PluginFlagsEveryEntryPoint(PluginTestCase):
    def setUp(self):
        super().setUp()
        root = make_plugin(self.user, "flagged", CODE,
                           provides={"commands": ["flagged"]})
        conn = db.connect()
        try:
            db.upsert_project(conn, "demo", goal="g")
            state_mod.enable(conn, manifest_mod.load(root, "user"))
            conn.commit()
        finally:
            conn.close()
        link = os.path.join(self.tmp, "bin", "pm")
        os.makedirs(os.path.dirname(link))
        os.symlink(BIN_PM, link)
        runpy_code = ("import runpy, sys; sys.argv[0] = 'pm'; "
                      "runpy.run_module('pmtool.cli', run_name='__main__')")
        self.ways = {
            "bin/pm": [sys.executable, BIN_PM],
            "symlinked pm": [link],
            "python3 -m pmtool.cli": [sys.executable, "-m", "pmtool.cli"],
            "python3 -m pmtool": [sys.executable, "-m", "pmtool"],
            "python3 pmtool/cli.py": [sys.executable, CLI_PY],
            "runpy": [sys.executable, "-c", runpy_code],
        }
        self.env = dict(os.environ, PYTHONPATH=ROOT)
        self.env.pop("PM_NO_PLUGINS", None)

    def run_way(self, way, argv):
        p = subprocess.run(self.ways[way] + argv, env=self.env, cwd=self.tmp,
                           capture_output=True, text=True, timeout=60)
        return p.returncode, p.stdout, p.stderr

    def each_way(self, argv):
        out = {}
        for way in self.ways:
            out[way] = self.run_way(way, argv)
        return out

    def test_flags_parse_the_same_every_way(self):
        cases = (
            (["-p", "demo", "flagged", "--loud", "--times", "3",
              "--tag", "x"],
             {"loud": True, "times": 3, "tag": "x", "sub": None,
              "deep": None}),
            (["flagged", "--times=2", "-p", "demo", "one", "--deep"],
             {"loud": False, "times": 2, "tag": None, "sub": "one",
              "deep": True}),
            (["--json", "-p", "demo", "flagged", "--tag", "y", "one"],
             {"loud": False, "times": 1, "tag": "y", "sub": "one",
              "deep": False}),
        )
        for argv, want in cases:
            res = self.each_way(argv)
            for way, (rc, out, err) in res.items():
                with self.subTest(way=way, argv=argv):
                    self.assertEqual(rc, 0, err)
                    got = json.loads(out)
                    self.assertEqual(got, dict(want, project="demo"))

    def test_help_and_a_bad_flag_read_the_same_every_way(self):
        for argv in (["-p", "demo", "flagged", "--help"],
                     ["-p", "demo", "flagged", "one", "--help"],
                     ["-p", "demo", "flagged", "--times", "many"],
                     ["-p", "demo", "flagged", "--nope"]):
            res = self.each_way(argv)
            want = res["bin/pm"]
            if argv[-1] == "--help":
                self.assertEqual(want[0], 0, want[2])
                self.assertIn("--deep" if "one" in argv else "--loud",
                              want[1])
            else:
                self.assertEqual(want[0], 2, want)
            for way, got in res.items():
                with self.subTest(way=way, argv=argv):
                    self.assertEqual(got, want)
        self.assertIn("--deep", self.run_way(
            "python3 -m pmtool.cli",
            ["-p", "demo", "flagged", "one", "--help"])[1])


if __name__ == "__main__":
    import unittest
    unittest.main()
