"""Two features built on parallel branches merge with zero conflicts.

The proof for CONTRIBUTING.md's "Adding a feature without touching shared
files": a throwaway git repo holding a copy of this checkout gets two
branches, each adding a whole feature the documented way (a board module
that registers itself, its stylesheet, shortcut entries, an event kind, an
API route, a CLI command, a contrast pair and a changelog fragment). Both
merge into the base without a conflict, and the merged tree has both
features wired: served, routed, registered and checked.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GIT = shutil.which("git")
# The demo features' number: their stylesheets must sort after every real
# one. Stylesheets load in file-name order, so this is the highest
# three-digit number, which CONTRIBUTING.md keeps for this test
# (tests/test_stylesheet_numbers.py holds every real file under it).
# It used to be 900, and a real stylesheet numbered 900 or more broke it.
LAST = 999


def feature_files(name, order):
    """The new files one feature adds (path -> text): nothing else."""
    cap = name.capitalize()
    return {
        "pmtool/static/%s.js" % name: textwrap.dedent("""\
            // PM local board: the %(name)s demo feature.
            import { $, eventKind, feature } from "/core.js";

            export function bind%(cap)s() { return $("board"); }

            eventKind("%(name)s_poke", { task: true,
              sentence: function (d, T) { return ["Poked ", T]; } });
            feature({ name: "%(name)s", order: %(order)d, bind: bind%(cap)s });
            """) % {"name": name, "cap": cap, "order": order},
        "pmtool/static/css/%d-%s.css" % (order, name): textwrap.dedent("""\
            /* %(name)s (%(name)s.js) */
            /* contrast: fg on card text: %(name)s text */
            .%(name)s { color: var(--fg); }
            """) % {"name": name},
        "pmtool/static/shortcuts/%d-%s.html" % (order, name): textwrap.dedent("""\
            <!-- section order="10" title="Anywhere" -->
            <dt><kbd>%(key)s</kbd></dt><dd>Poke with %(name)s</dd>
            """) % {"name": name, "key": name[0].upper()},
        "pmtool/routes/%s.py" % name: textwrap.dedent('''\
            """``/api/%(name)s``: the %(name)s demo feature."""
            from pmtool.routes import route


            @route("GET", "%(name)s", doc="the %(name)s demo")
            def get_%(name)s(req):
                return {"feature": "%(name)s"}
            ''') % {"name": name},
        "pmtool/%s_cli.py" % name: textwrap.dedent('''\
            """``pm %(name)s``: the %(name)s demo command."""
            from pmtool import cli


            def cmd_%(name)s(ctx, args):
                return {"ok": True}, "%(name)s"


            def register(sub):
                cli.add_command(sub, "%(name)s", cmd_%(name)s, "%(name)s demo")
            ''') % {"name": name},
        "changes/%s.md" % name: "- The %s demo feature.\n" % name,
    }


@unittest.skipUnless(GIT, "git is not installed")
class TestParallelFeaturesMerge(unittest.TestCase):
    def git(self, *args):
        res = subprocess.run([GIT, "-C", self.repo] + list(args),
                             capture_output=True, text=True, timeout=60,
                             env=self.env)
        return res.returncode, res.stdout + res.stderr

    def ok(self, *args):
        rc, out = self.git(*args)
        self.assertEqual(rc, 0, "git %s: %s" % (" ".join(args), out))
        return out

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = os.path.join(tmp.name, "repo")
        shutil.copytree(ROOT, self.repo, ignore=shutil.ignore_patterns(
            ".git", "__pycache__", "*.pyc", ".DS_Store"))
        self.env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                        GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t",
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                        PM_DB=os.path.join(tmp.name, "pm.db"))
        self.ok("init", "-q", "-b", "main")
        self.ok("add", "-A")
        self.ok("commit", "-qm", "base")

    def add_feature(self, branch, name, order):
        self.ok("checkout", "-q", "-b", branch, "main")
        for rel, text in feature_files(name, order).items():
            path = os.path.join(self.repo, *rel.split("/"))
            self.assertFalse(os.path.exists(path), rel)  # new files only
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
        self.ok("add", "-A")
        self.ok("commit", "-qm", "add " + name)
        self.ok("checkout", "-q", "main")

    def test_two_features_merge_cleanly_and_both_are_wired(self):
        # The same order value on both sides: ties are broken by name.
        self.add_feature("pm/alpha", "alpha", LAST)
        self.add_feature("pm/beta", "beta", LAST)
        self.ok("merge", "-q", "--no-edit", "pm/alpha")
        rc, out = self.git("merge", "--no-edit", "pm/beta")
        self.assertEqual(rc, 0, "conflict merging the second feature:\n" + out)
        self.assertNotIn("CONFLICT", out)
        self.assertEqual(self.ok("status", "--porcelain"), "")

        check = textwrap.dedent("""\
            import json, subprocess, sys
            from pmtool import board_assets, cli, routes, server
            html = board_assets.index_html()
            out = {
              "modules": board_assets.modules(),
              "modules_js": board_assets.modules_js(),
              "css": board_assets.stylesheets(),
              "shortcuts": "Poke with alpha" in html and "Poke with beta" in html,
              "routes": sorted(r.path for r in routes.table()),
              "doc": "/api/alpha" in server.__doc__ and "/api/beta" in server.__doc__,
              "plugins": cli.plugins(),
              "pm": subprocess.run([sys.executable, "-m", "pmtool", "beta"],
                                   capture_output=True, text=True).stdout.strip(),
            }
            print(json.dumps(out))
            """)
        res = subprocess.run([sys.executable, "-c", check], cwd=self.repo,
                             capture_output=True, text=True, timeout=60,
                             env=self.env)
        self.assertEqual(res.returncode, 0, res.stderr)
        import json
        got = json.loads(res.stdout)
        for name in ("alpha", "beta"):
            with self.subTest(feature=name):
                self.assertIn(name + ".js", got["modules"])
                self.assertIn('import "/%s.js";' % name, got["modules_js"])
                self.assertIn("/css/%d-%s.css" % (LAST, name), got["css"])
                self.assertIn(name, got["routes"])
                self.assertIn("pmtool.%s_cli" % name, got["plugins"])
        self.assertTrue(got["shortcuts"])
        self.assertTrue(got["doc"])
        self.assertEqual(got["pm"], "beta")
        # The feature CSS stays after the base stylesheets.
        self.assertEqual(got["css"][-2:], ["/css/%d-alpha.css" % LAST,
                                           "/css/%d-beta.css" % LAST])

        # The repo's own checks still pass on the merged tree.
        for cmd in (["scripts/changelog.py", "check"],
                    ["scripts/contrast_check.py"]):
            res = subprocess.run([sys.executable] + cmd, cwd=self.repo,
                                 capture_output=True, text=True, timeout=60,
                                 env=self.env)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            if cmd[0].endswith("contrast_check.py"):
                self.assertIn("alpha text", res.stdout)
                self.assertIn("beta text", res.stdout)
        res = subprocess.run(
            [sys.executable, "-m", "unittest", "tests.test_server_static",
             "tests.test_routes", "tests.test_board_core_split"],
            cwd=self.repo, capture_output=True, text=True, timeout=300,
            env=self.env)
        self.assertEqual(res.returncode, 0, res.stderr[-3000:])


if __name__ == "__main__":
    unittest.main()
