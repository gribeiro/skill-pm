"""The run chip fits one line on a card at 1024 px (run-chip-one-line-at-1024;
static/runs.js, css/812-run-chip-fit.css, docs/design/pass-2.md "Run chip
wording").

"Running, run 1, under a minute" was 193 px against 143 px of room on a
card at 1024 px, so it took two lines at every desktop width. The chip now
reads "Run 1, just started", then "Run 1, 12m"; the pulsing dot and the
title say it is running, and the card's description for screen readers
keeps the whole sentence ("running run 1 for under a minute").

The Chrome check (PM_BROWSER_TESTS=1) puts the longest words the chip can
show ("Run 12, 23h 59m", "Run 12, just started") in every running chip and
asserts one line at 1024 and 1440 px, and no horizontal overflow at 390,
1024 and 1440 px."""

import time
import unittest

from tests import board_files
from tests.test_board_leftovers_3 import BROWSER

OVERFLOW = "document.documentElement.scrollWidth - document.documentElement.clientWidth"


class TestRunChipWords(unittest.TestCase):
    def setUp(self):
        self.js = board_files.read("runs.js")

    def test_the_chip_says_run_and_its_time(self):
        self.assertIn('el("span", "run-what", "Run " + i.run + ",")', self.js)
        self.assertNotIn('"Running, run "', self.js)
        self.assertIn('text.append(" ", since(i.started, true));', self.js)
        self.assertIn('el("span", "since", "running")', self.js)  # start time not loaded yet

    def test_running_is_said_in_the_title(self):
        self.assertIn('" is running; it started " + when(i.started)', self.js)

    def test_just_started_is_the_chips_word_only(self):
        self.assertIn('(chip ? "just started" : "under a minute")', self.js)
        # The description keeps its sentence: ", running run 1 for under a minute".
        self.assertIn('out.append(" for ", since(i.started));', self.js)
        self.assertIn('n.classList.contains("on-chip")', self.js)

    def test_phrases_still_never_break(self):
        css = board_files.read("css/812-run-chip-fit.css")
        self.assertIn(".run-chip.running .since { white-space: nowrap; }", css)

    def test_the_decision_is_written_down(self):
        from tests.changelog_entry import ROOT
        import os
        with open(os.path.join(ROOT, "docs", "design", "pass-2.md"), encoding="utf-8") as f:
            doc = f.read()
        self.assertIn("Run chip wording (decided, `run-chip-one-line-at-1024`)", doc)

    def test_changelog_fragment(self):
        from tests.changelog_entry import entry
        self.assertIn("Run 1, just started", entry("run-chip-one-line-at-1024"))


# The longest words a chip shows: a two-digit run and the longest time
# under a day (a day or more is "1d 3h", shorter).
LONGEST = ("Run 12,", "23h 59m")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestRunChipOneLineInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.test_board_leftovers_4 import Browser
        cls.b = Browser(cls, n_tasks=30)

    def lines(self, what, when):
        """Set every visible running chip's words and return, per chip, its
        text and how many lines it takes."""
        return self.b.js("""[...document.querySelectorAll('#board .card .run-chip.running')]
          .filter(c => c.getClientRects().length).map(c => {
            c.querySelector('.run-what').textContent = %r;
            const s = c.querySelector('.since');
            delete s.dataset.since;  // tickRuns() would put the real time back
            s.textContent = %r;
            const tops = [...c.querySelectorAll('.run-what, .since')].map(p => Math.round(p.getBoundingClientRect().top));
            return [c.textContent, new Set(tops).size];
          })""" % (what, when))

    def test_one_line_at_1024_and_wider(self):
        b = self.b
        for w in (390, 1024, 1440):
            with self.subTest(width=w):
                if w == 390:
                    b.cdp.call("Emulation.setDeviceMetricsOverride", width=w, height=844, deviceScaleFactor=1,
                               mobile=True)
                else:
                    b.size(w, 900)
                b.open("/?project=demo")
                b.wait("!!document.querySelector('#board .card .run-chip.running')", 10)
                time.sleep(0.5)
                shown = b.js("[...document.querySelectorAll('#board .card .run-chip.running')]"
                             ".filter(c => c.getClientRects().length).map(c => c.textContent)")
                self.assertTrue(shown)
                for text in shown:
                    self.assertRegex(text, r"^Run \d+, (just started|\d+[mhd]\b)")
                for words in (LONGEST, ("Run 12,", "just started")):
                    chips = self.lines(*words)
                    self.assertTrue(chips)
                    for text, n in chips:
                        self.assertEqual(n, 1, "%s takes %d lines at %d px" % (text, n, w))
                    self.assertLessEqual(b.js(OVERFLOW), 0)


if __name__ == "__main__":
    unittest.main()
