"""argparse errors don't repeat secret-looking argument values
(leftovers-s14, argparse-errors-echo-values)."""
import json
import os
import subprocess
import sys
import unittest

from pmtool import usage_mask
from tests.test_cli import CLITestCase

RANDOM = "Zx9kQ2mPw7vLr4Tb"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class CleanTest(unittest.TestCase):
    def test_messages(self):
        cases = {
            "unrecognized arguments: --lead-sesion " + RANDOM:
                "unrecognized arguments: --lead-sesion [masked]",
            "unrecognized arguments: --password hunter2 --json":
                "unrecognized arguments: --password [masked] --json",
            "unrecognized arguments: --api-token=abc":
                "unrecognized arguments: --api-token=[masked]",
            "unrecognized arguments: --x=" + RANDOM:
                "unrecognized arguments: --x=[masked]",
            "argument --status: invalid choice: '%s' (choose from 'a', 'b')"
            % RANDOM: "argument --status: invalid choice: '[masked]' "
                      "(choose from 'a', 'b')",
            "argument --api-token: invalid int value: 'hunter2'":
                "argument --api-token: invalid int value: '[masked]'",
            "ambiguous option: --le=%s could match --lead, --least" % RANDOM:
                "ambiguous option: --le=[masked] could match --lead, --least",
            "unrecognized arguments: ghp_" + "a1B2" * 9:
                "unrecognized arguments: [masked]",
        }
        for given, want in cases.items():
            self.assertEqual(usage_mask.clean(given), want, given)

    def test_ordinary_words_and_slugs_stay(self):
        for msg in ("unrecognized arguments: --limt 5 fix-login-2 backlog",
                    "argument --status: invalid choice: 'doen' (choose from "
                    "'backlog', 'done')",
                    "argument --token-file: expected one argument",
                    "argument --api-token: expected one argument",
                    "the following arguments are required: slug, title",
                    "unrecognized arguments: --password $PW",
                    "unrecognized arguments: -5 --since 2026-11-27T10:00"):
            self.assertEqual(usage_mask.clean(msg), msg)


class CLIUsageErrorTest(CLITestCase):
    def test_unknown_flag_value_is_masked(self):
        out, err = self.pm_fail("-p", "demo", "squad", "add", "api",
                                "--lead-sesion", RANDOM)
        self.assertIn("unrecognized arguments: --lead-sesion [masked]", err)
        self.assertNotIn(RANDOM, err + out)

    def test_invalid_choice_and_json(self):
        out, err = self.pm_fail("--json", "task", "list", "--status", RANDOM)
        self.assertNotIn(RANDOM, err + out)
        self.assertIn("invalid choice: '[masked]'", json.loads(out)["error"])

    def test_invalid_int_value(self):
        out, err = self.pm_fail("request", "list", "--limit", RANDOM)
        self.assertNotIn(RANDOM, err + out)
        self.assertIn("--limit", err)

    def test_mistyped_command_name_stays(self):
        out, err = self.pm_fail("tsk", "list")
        self.assertIn("'tsk'", err)


@unittest.skipUnless(os.path.exists("/usr/bin/python3"), "no /usr/bin/python3")
class SystemPythonTest(unittest.TestCase):
    """argparse words its errors differently across versions; the system
    Python (3.9 on macOS) masks them too."""

    def test_system_python(self):
        env = dict(os.environ, PM_DB=os.devnull + ".none")
        for argv in (["task", "list", "--lead-sesion", RANDOM],
                     ["--json", "task", "list", "--status", RANDOM],
                     ["request", "list", "--limit", RANDOM],
                     ["task", "list", "--password", "hunter2"]):
            p = subprocess.run(["/usr/bin/python3", "-m", "pmtool"] + argv,
                               cwd=ROOT, env=env, capture_output=True,
                               text=True, timeout=60)
            self.assertEqual(p.returncode, 2, p.stderr)
            self.assertIn("[masked]", p.stderr)
            self.assertNotIn(RANDOM, p.stdout + p.stderr)
            self.assertNotIn("hunter2", p.stdout + p.stderr)


if __name__ == "__main__":
    unittest.main()
