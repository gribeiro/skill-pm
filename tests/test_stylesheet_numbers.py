"""Stylesheet numbers (stylesheet-number-ceiling; CONTRIBUTING.md, "Styles").

Feature stylesheets load in file-name order (board_assets.stylesheets()),
so every one is ``NNN-name.css`` with exactly three digits: a four-digit
``1000-x.css`` would sort before ``200-x.css``. 999 is kept for
tests/test_parallel_features.py, whose two demo features must sort after
every real stylesheet; a real file numbered 999 would break that test, as
one numbered 900 or more did when the test used 900."""
import os
import re
import unittest

from pmtool import board_assets
from tests import test_parallel_features

NAME = re.compile(r"^(\d{3})-[a-z0-9][a-z0-9-]*\.css$")


class TestStylesheetNumbers(unittest.TestCase):
    def names(self):
        return [u.rsplit("/", 1)[1] for u in board_assets.stylesheets()]

    def test_three_digits_and_under_the_kept_number(self):
        last = test_parallel_features.LAST
        self.assertEqual(last, 999)
        for name in self.names():
            with self.subTest(stylesheet=name):
                m = NAME.match(name)
                self.assertTrue(m, "pmtool/static/css/%s: name it NNN-feature.css with exactly three digits "
                                   "(CONTRIBUTING.md, Styles): files load in file-name order" % name)
                self.assertLess(int(m.group(1)), last,
                                "pmtool/static/css/%s: %d is kept for tests/test_parallel_features.py, whose demo "
                                "features must load last; take %d or less (numbers may repeat; ties sort by "
                                "name)" % (name, last, last - 1))

    def test_the_demo_features_sort_after_every_real_one(self):
        demo = ["%d-alpha.css" % test_parallel_features.LAST, "%d-beta.css" % test_parallel_features.LAST]
        self.assertEqual(sorted(self.names() + demo)[-2:], demo)

    def test_contributing_says_so(self):
        with open(os.path.join(test_parallel_features.ROOT, "CONTRIBUTING.md"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn("use 200 to 998, always three digits", text)
        self.assertIn("999 is kept for `tests/test_parallel_features.py`", text)

    def test_changelog_fragment(self):
        from tests.changelog_entry import entry
        self.assertIn("999", entry("stylesheet-number-ceiling"))


if __name__ == "__main__":
    unittest.main()
