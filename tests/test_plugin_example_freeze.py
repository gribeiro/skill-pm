"""The example plugin ``examples/plugins/freeze`` (docs/plugins/design.md
section 11) works as documented: `pm plugin add ... --enable` installs it,
`pm freeze on|off|status` sets and shows the project's frozen state, a
merge is refused while frozen and goes through once thawed, and the merge
event hook writes to the plugins log.

It runs the worktree's ``bin/pm`` in subprocesses against a temp ``PM_DB``
and ``PM_HOME`` and a temp git repository; ``pm plugin add`` gets past the
terminal check with ``PM_PLUGIN_TRUST=1`` (allowed because ``PM_DB`` is not
the real database).
"""

import os
import subprocess
import sys

from pmtool.plugins import manifest as manifest_mod
from tests.test_plugin_support import PluginTestCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLE = os.path.join(ROOT, "examples", "plugins", "freeze")
PM = os.path.join(ROOT, "bin", "pm")


class TestFreezeExample(PluginTestCase):
    def setUp(self):
        super().setUp()
        self.env = {k: v for k, v in os.environ.items()
                    if k not in ("CODEX_THREAD_ID", "CLAUDECODE", "ANTIGRAVITY_AGENT",
                                 "PM_AGENT", "PM_NO_PLUGINS")}
        self.env["PM_PLUGIN_TRUST"] = "1"
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.invalid")
        self.git("config", "user.name", "Test")
        self.git("config", "pm.project", "demo")
        self.git("commit", "-q", "--allow-empty", "-m", "init")
        self.git("checkout", "-q", "-b", "pm/fix-login")
        self.git("commit", "-q", "--allow-empty", "-m", "fix login")
        self.git("checkout", "-q", "main")

    def git(self, *args):
        subprocess.run(["git", "-C", self.repo, *args], check=True,
                       env=self.env, capture_output=True, timeout=60)

    def pm(self, *argv):
        return subprocess.run(
            [sys.executable, PM, *argv], cwd=self.repo, env=self.env,
            stdin=subprocess.DEVNULL, capture_output=True, text=True,
            timeout=120)

    def ok(self, *argv):
        proc = self.pm(*argv)
        self.assertEqual(proc.returncode, 0,
                         "pm %s: %s%s" % (argv, proc.stdout, proc.stderr))
        return proc.stdout

    def test_manifest_is_valid(self):
        m = manifest_mod.load(EXAMPLE, "user")
        self.assertEqual((m.name, m.version, m.entry),
                         ("freeze", "1.0.0", "plugin.py"))
        self.assertEqual(m.warnings, [])
        self.assertEqual(m.provides["commands"], ["freeze"])
        self.assertEqual(m.provides["hooks"], ["before_merge", "event:merge"])

    def test_session_from_the_design_doc(self):
        out = self.ok("plugin", "add", EXAMPLE, "--enable")
        self.assertIn("enabled freeze 1.0.0", out)
        self.ok("task", "add", "fix-login", "Fix login")
        self.ok("task", "move", "fix-login", "review")
        self.assertEqual(self.ok("freeze").strip(), "demo is not frozen")

        self.assertEqual(self.ok("freeze", "on", "--reason",
                                 "release candidate").strip(),
                         "demo is frozen: release candidate")
        proc = self.pm("merge", "fix-login")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("pm: error: merge refused by plugin freeze: demo is "
                      "frozen (release candidate); run `pm freeze off` to "
                      "thaw", proc.stderr)

        self.assertEqual(self.ok("freeze", "off").strip(),
                         "demo is not frozen")
        self.assertIn("merged pm/fix-login into main",
                      self.ok("merge", "fix-login"))
        self.assertIn("[freeze] merged pm/fix-login into main",
                      self.read_log())
