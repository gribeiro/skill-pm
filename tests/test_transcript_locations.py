"""The transcript path tests pass wherever the checkout and the temp
folder are (tests/transcript_outside.py).

They failed with a deep ``TMPDIR`` (a fixed count of ``..`` stayed inside
the temp folder) and with the checkout under ``/private/tmp``, an allowed
transcript root (its README.md was the "outside" file). This runs both
modules in a child with a 30-level ``TMPDIR`` and the checkout added to the
roots (``PM_TRANSCRIPT_ROOTS``), which is what a checkout under a temp
folder looks like to them.
"""

import os
import subprocess
import sys
import tempfile
import unittest

from pmtool import plugin_trust

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODULES = ("tests.test_transcripts", "tests.test_server_transcripts")


class DeepTmpAndCheckoutInARoot(unittest.TestCase):
    def test_both_modules_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            deep = os.path.join(tmp, *("d%02d" % i for i in range(30)))
            os.makedirs(deep)
            env = {k: v for k, v in os.environ.items()
                   if k not in plugin_trust.AGENT_ENVS}
            env.update(TMPDIR=deep, TEMP=deep, TMP=deep,
                       PM_DB=os.path.join(tmp, "pm.db"),
                       PM_HOME=os.path.join(tmp, "home"),
                       PM_TRANSCRIPT_ROOTS=ROOT)
            proc = subprocess.run(
                [sys.executable, "-m", "unittest", *MODULES], cwd=ROOT,
                env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, timeout=300)
        self.assertEqual(proc.returncode, 0, proc.stdout[-6000:])
        self.assertNotIn("skipped", proc.stdout.splitlines()[-1])


if __name__ == "__main__":
    unittest.main()
