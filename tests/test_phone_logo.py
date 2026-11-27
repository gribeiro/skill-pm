"""The ServicePM mark and name on phones (qa-bug-logo-hidden-on-phone).

PM decision: the phone header row stays as docs/design/direction.md has it
(Board/Squads, Needs you, Filters, Activity, live dot); the mark and name
head the open Filters disclosure instead, a full-width 44 px row before the
page links. 090-phone.css keeps the h1 visually hidden in the row;
290-servicepm-logo.css, which loads later, shows it while header.top has
.filters-open. Checked in headless Chrome at 390 px, light and dark."""
import re
import unittest

from pmtool import board_assets
from tests import board_files


def phone_block(css):
    m = re.search(r"@media \(max-width: 640px\) \{(.*?)\n\}", css, re.S)
    return m.group(1) if m else ""


class TestPhoneLogo(unittest.TestCase):
    def setUp(self):
        self.logo = board_files.read("css/290-servicepm-logo.css")
        self.phone = board_files.read("css/090-phone.css")

    def test_logo_rules_load_after_the_phone_rules(self):
        sheets = board_assets.stylesheets()
        self.assertLess(sheets.index("/css/090-phone.css"),
                        sheets.index("/css/290-servicepm-logo.css"))

    def test_row_still_hides_it(self):
        self.assertIn("header.top h1, #live-text { position: absolute; width: 1px; height: 1px;",
                      phone_block(self.phone))

    def test_open_disclosure_shows_it_first(self):
        block = phone_block(self.logo)
        h1 = re.search(r"header\.top\.filters-open h1 \{([^}]*)\}", block)
        self.assertIsNotNone(h1)
        for want in ("position: static", "order: 8", "flex: 1 1 100%", "width: auto",
                     "height: auto", "overflow: visible", "clip: auto"):
            self.assertIn(want, h1.group(1))
        # Before the page links, which the disclosure puts at order 9.
        self.assertRegex(board_files.css(), r"#inbox-open[^{}]*\{[^}]*order: 9")
        link = re.search(r"header\.top\.filters-open h1 a \{([^}]*)\}", block)
        self.assertIsNotNone(link)
        self.assertIn("min-height: 44px", link.group(1))

    def test_name_is_shown_on_phones(self):
        # The name is hidden only between 641 and 1439 px.
        self.assertIn("@media (min-width: 641px) and (max-width: 1439px) {\n  .brand-name",
                      self.logo)
        self.assertIn('<span class="brand-name">ServicePM</span>', board_files.page())


if __name__ == "__main__":
    unittest.main()
