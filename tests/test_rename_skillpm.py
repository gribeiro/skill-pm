"""The product name, SkillPM, in the board's tab titles and header, the
CLI help and the README. Internal names (the `pm` command, the keychain
service, storage key prefixes) stay as they were."""

import subprocess
import sys
import unittest
from pathlib import Path

from pmtool import cli, secrets_store
from tests import board_files

ROOT = Path(__file__).resolve().parent.parent


class TestSkillPMName(unittest.TestCase):
    def test_page_title_and_header(self):
        page = board_files.page()
        self.assertIn("<title>SkillPM</title>", page)
        # The header link holds the logo mark (decorative svg) and the name
        # (tests/test_servicepm_logo.py checks the link's accessible name).
        self.assertRegex(page, r'<h1><a href="/" data-route><svg [^>]*aria-hidden="true"'
                               r'.*?</svg><span class="brand-name">SkillPM</span></a></h1>')
        self.assertNotIn("PM Local Board", page)
        self.assertNotIn("PM Board", page)

    def test_scripts_set_the_new_title(self):
        self.assertIn('var title = "SkillPM";', board_files.served("board.js"))
        self.assertIn('" · Settings · SkillPM"', board_files.served("settings.js"))
        for name in board_files.MODULES:
            self.assertNotIn("PM Local Board", board_files.served(name), name)

    def test_cli_help_and_readme(self):
        self.assertIn("SkillPM", cli.build_parser().description)
        # The README opens with the logo, whose alt text is the name.
        first = (ROOT / "README.md").read_text().splitlines()[0]
        self.assertTrue(first.startswith("<h1><picture>"), first)
        self.assertIn('alt="SkillPM"', first)

    def test_pm_help_says_skillpm(self):
        p = subprocess.run([sys.executable, "-m", "pmtool", "--help"], cwd=ROOT,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("SkillPM project manager", p.stdout)
        self.assertNotIn("ServicePM", p.stdout)

    def test_no_old_name_on_board_pages(self):
        # The data home's own words (settings-home.js, "the ServicePM home")
        # move with the folder itself (task skillpm-home).
        self.assertNotIn("ServicePM", board_files.page())
        for name in board_files.MODULES:
            if name != "settings-home.js":
                self.assertNotIn("ServicePM", board_files.served(name), name)
        for name in ("favicon.svg", "logo.svg", "logo-light.svg", "logo-dark.svg"):
            self.assertIn("<title>SkillPM</title>", board_files.read(name))

    def test_internal_names_kept(self):
        self.assertEqual(secrets_store.SERVICE, "claude-pm")
        self.assertIn("pm-local-board:", board_files.served("core.js") + "".join(
            board_files.served(n) for n in board_files.MODULES))


if __name__ == "__main__":
    unittest.main()
