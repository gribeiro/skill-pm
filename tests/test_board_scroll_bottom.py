"""The board page stops scrolling at its last content
(board-main-scroll-empty-space).

The burn-up's screen-reader table carried .sr-only itself; a table ignores
height: 1px, so it kept its rows' height and stretched the page into an
empty band below the board. The static checks pin the rules that keep the
page's height to its content; the Chrome checks live in
tests/qa/test_board_scroll_bottom.py and run here with PM_BROWSER_TESTS=1
(they start Chrome)."""
import os
import pathlib
import re
import unittest

from tests import board_files

ROOT = pathlib.Path(__file__).resolve().parent.parent


def board_scripts():
    """Every JS file the board can load: its own modules and the plugins'."""
    pm = ROOT / "pmtool"
    return sorted(pm.joinpath("static").glob("*.js")) + sorted(pm.joinpath("plugins").glob("**/static/*.js"))


class TestNoTallHiddenBoxes(unittest.TestCase):
    def test_sr_only_is_a_one_pixel_box(self):
        css = board_files.css()
        rule = re.search(r"(?m)^\.sr-only \{([^}]*)\}", css)
        self.assertIsNotNone(rule)
        for decl in ("position: absolute", "width: 1px", "height: 1px", "overflow: hidden"):
            self.assertIn(decl, rule.group(1))

    def test_no_table_is_sr_only_itself(self):
        # height: 1px doesn't hold a table (or its rows) down; put the table
        # in an .sr-only box instead.
        bad = re.compile(r'el\(\s*"(table|thead|tbody|tr)"\s*,\s*"[^"]*\bsr-only\b'
                         r'|<(table|thead|tbody|tr)\b[^>]*class="[^"]*\bsr-only\b')
        found = []
        for path in board_scripts():
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if bad.search(line):
                    found.append("%s:%d" % (path.relative_to(ROOT), n))
        found += ["index.html"] if bad.search(board_files.page()) else []
        self.assertEqual(found, [])

    def test_burnup_table_sits_in_an_sr_only_box(self):
        js = (ROOT / "pmtool/plugins/builtin/burnup/static/burnup.js").read_text(encoding="utf-8")
        self.assertIn('var box = el("div", "sr-only"), t = el("table");', js)
        self.assertIn("  box.append(t);\n", js)
        self.assertIn("  return box;\n}", js)

    def test_bulk_padding_only_while_the_bar_shows(self):
        # The bulk bar's extra bottom padding (so the last cards scroll clear
        # of it) applies only while body.bulk-on is set.
        css = board_files.read("css/360-board-bulk-edit.css")
        for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
            if re.search(r"(?<![-\w])(scroll-)?padding-bottom\s*:", body) and "bulk-sheet" not in sel:
                self.assertIn("bulk-on", sel, sel.strip())

    def test_bottom_padding_of_main(self):
        css = board_files.css()
        self.assertIn("main .wrap { padding-block: var(--space-4) var(--space-10); }", css)
        # The phone's room for the floating "Ask the PM" button (48 px tall,
        # 16 px off the bottom) plus a gap: no more.
        self.assertIn("main .wrap { padding-bottom: 88px; }", css)
        self.assertNotRegex(css, r"(?m)^(html|body|main)\s*\{[^}]*min-height:\s*100(vh|dvh)")


if os.environ.get("PM_BROWSER_TESTS") == "1":
    from tests.qa import test_board_scroll_bottom as _qa

    setUpModule = _qa.setUpModule
    tearDownModule = _qa.tearDownModule
    TestBoardScrollsToItsContentInChrome = _qa.TestBoardScrollsToItsContent


if __name__ == "__main__":
    unittest.main()
