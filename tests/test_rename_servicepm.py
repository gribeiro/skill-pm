"""The product name, ServicePM, in the board's tab titles and header, the
CLI help and the README. Internal names (the `pm` command, the keychain
service, storage key prefixes) stay as they were."""

import unittest
from pathlib import Path

from pmtool import cli, secrets_store
from tests import board_files

ROOT = Path(__file__).resolve().parent.parent


class TestServicePMName(unittest.TestCase):
    def test_page_title_and_header(self):
        page = board_files.page()
        self.assertIn("<title>ServicePM</title>", page)
        # The header link holds the logo mark (decorative svg) and the name
        # (tests/test_servicepm_logo.py checks the link's accessible name).
        self.assertRegex(page, r'<h1><a href="/" data-route><svg [^>]*aria-hidden="true"'
                               r'.*?</svg><span class="brand-name">ServicePM</span></a></h1>')
        self.assertNotIn("PM Local Board", page)
        self.assertNotIn("PM Board", page)

    def test_scripts_set_the_new_title(self):
        self.assertIn('var title = "ServicePM";', board_files.served("board.js"))
        self.assertIn('" · Settings · ServicePM"', board_files.served("settings.js"))
        for name in board_files.MODULES:
            self.assertNotIn("PM Local Board", board_files.served(name), name)

    def test_cli_help_and_readme(self):
        self.assertIn("ServicePM", cli.build_parser().description)
        # The README opens with the logo, whose alt text is the name.
        first = (ROOT / "README.md").read_text().splitlines()[0]
        self.assertTrue(first.startswith("<h1><picture>"), first)
        self.assertIn('alt="ServicePM"', first)

    def test_internal_names_kept(self):
        self.assertEqual(secrets_store.SERVICE, "claude-pm")
        self.assertIn("pm-local-board:", board_files.served("core.js") + "".join(
            board_files.served(n) for n in board_files.MODULES))


if __name__ == "__main__":
    unittest.main()
