"""Small board, plugin and test fixes (board-leftovers-5), one class per
item; see changes/board-leftovers-5.md. Static checks always run; the
Chrome checks need PM_BROWSER_TESTS=1 (and Chrome), and every one sets its
window size first (headless Chrome's default ~756 px is inside the tablet
fold, where the header pickers move into Filters)."""
import json
import os
import re
import unittest

from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser

read = board_files.read


# ------------------------------------------------- 1. /squads loaded directly

class TestReadyRendersAgain(unittest.TestCase):
    """The first poll renders before state.ready is set; features that show
    only once the board is ready (Inbox, Triage, Requests) waited for the
    next render, which /squads (no per-poll renders) never gave them."""

    def test_source(self):
        self.assertRegex(read("poll.js"), r"state\.ready = true; ui\.render\(\);")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestSquadsDirectLoadInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=10)

    def test_header_buttons_show(self):
        b = self.b
        for w in (1440, 1024):
            b.size(w, 900)
            b.open("/squads?project=demo")
            b.wait("!document.getElementById('squads-view').hidden")
            b.wait("['inbox-open', 'triage-open', 'requests-toggle'].every(id =>"
                   " !document.getElementById(id).hidden)", timeout=4)
            b.shot("squads-direct-%d" % w)


if __name__ == "__main__":
    unittest.main()
