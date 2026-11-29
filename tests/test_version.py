import contextlib
import io
import json
import os
import subprocess
import sys
import unittest

import pmtool
from pmtool import cli

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class VersionTest(unittest.TestCase):
    def test_version_is_x_y_z_and_matches_plugin_json(self):
        # scripts/release.py bumps both (tests/test_release.py checks no
        # other file names the version).
        self.assertRegex(pmtool.__version__, r"^\d+\.\d+\.\d+$")
        with open(os.path.join(ROOT, "plugin.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["version"], pmtool.__version__)

    def test_main_version_flag(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cli.main(["--version"])
        self.assertEqual(rc, 0)
        self.assertEqual(out.getvalue().strip(), "pm " + pmtool.__version__)

    def test_bin_pm_version(self):
        res = subprocess.run([sys.executable, os.path.join(ROOT, "bin", "pm"),
                              "--version"], stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.strip(), "pm " + pmtool.__version__)


if __name__ == "__main__":
    unittest.main()
