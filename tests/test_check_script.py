"""Run scripts/check.sh end to end (skipped when already inside check.sh)."""

import os
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "check.sh"


@unittest.skipIf(os.environ.get("PM_CHECK_RUNNING"), "running inside check.sh")
class CheckScriptTest(unittest.TestCase):
    def test_check_script_passes(self):
        env = dict(os.environ)
        env.pop("CHECK_VERBOSE", None)
        proc = subprocess.run(
            ["bash", str(SCRIPT)], cwd="/", env=env,
            capture_output=True, text=True, timeout=300,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        for step in ("compile", "tests", "smoke"):
            self.assertIn(f"ok  {step}", proc.stdout)


if __name__ == "__main__":
    unittest.main()
