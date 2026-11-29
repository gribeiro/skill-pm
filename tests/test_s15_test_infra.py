"""fix-s15-test-infra: the leftovers of QA's Sprint 15 theme pass that are
not the Chrome driver itself (that is tests/test_chrome_cleanup.py).

- The theme gallery: a card's credit and description are in the page's
  font, so a theme's bundled font arriving late doesn't reflow the grid.
- The Activity feed's kb rows become links also when the feed drew them
  before the knowledge base page was added (the cause of
  test_kb_board.test_feed_row_opens_the_entry failing).
- Test cleanup that kills a squad lead's process group tolerates the macOS
  EPERM for a group that only holds an unreaped zombie (the cause of
  test_squad_liveness.LeadEndsEarlyTest.test_cut_off_worker_resume_message
  failing in full runs).

The Chrome checks need PM_BROWSER_TESTS=1 (and Chrome)."""

import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import unittest

from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser


class TestSources(unittest.TestCase):
    def test_kb_feed_rows_upgraded_when_the_page_is_added(self):
        js = board_files.read("kb-events.js")
        body = js.split("export function knowledgeKey(on) {", 1)[1].split("\n}\n", 1)[0]
        on = body.split("} else if", 1)[0]
        self.assertIn("upgrade();", on)

    def test_gallery_credit_in_the_page_font(self):
        css = board_files.read("css/710-theme-gallery.css")
        rule = re.search(r"\.tg-credit, \.tg-desc \{([^}]*)\}", css).group(1)
        self.assertIn("font-family: var(--font-body)", rule)


class TestKillAllTakesAZombieGroup(unittest.TestCase):
    """SquadRuntimeCase._kill_all on a lead whose wrapper has exited but
    was not reaped: macOS killpg says EPERM; the cleanup reaps it and
    passes (it raised PermissionError before)."""

    def test_unreaped_wrapper(self):
        from pmtool import squad_runtime
        from tests.test_squad_runtime import SquadRuntimeCase
        p = subprocess.Popen([sys.executable, "-c", "pass"], start_new_session=True)
        end = time.monotonic() + 30
        while time.monotonic() < end:   # exited, still a zombie (not waited)
            st = subprocess.run(["ps", "-o", "stat=", "-p", str(p.pid)], capture_output=True,
                                text=True).stdout.strip()
            if not st or st.startswith("Z"):
                break
            time.sleep(0.02)
        squad_runtime._CHILDREN[p.pid] = p
        self.addCleanup(squad_runtime._CHILDREN.pop, p.pid, None)
        case = SquadRuntimeCase("run")
        case.pids = [p.pid]
        case._kill_all()
        self.assertIsNotNone(p.returncode)


# ---------------------------------------------------------------- Chrome

CARDS = """JSON.stringify([...document.querySelectorAll('.tg-card')].map(c => {
  var r = c.getBoundingClientRect(); return [c.querySelector('.tg-name').textContent, Math.round(r.top + scrollY), Math.round(r.height)]; }))"""


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestGalleryFontSwapInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=5)
        cls.b.cdp.call("Network.enable")
        cls.b.cdp.call("Network.setCacheDisabled", cacheDisabled=True)

    def cards(self, w, blocked):
        b = self.b
        b.cdp.call("Network.setBlockedURLs", urls=["*.woff2"] if blocked else [])
        b.size(w, 900)
        b.open("/settings/board?project=demo")
        b.wait("document.querySelectorAll('.tg-card').length >= 22", 15)
        b.js("document.fonts.ready.then(() => 1)")
        return json.loads(b.js(CARDS))

    def test_cards_keep_their_place_when_fonts_arrive(self):
        for w in (390, 1024, 1440):
            without = self.cards(w, True)
            withf = self.cards(w, False)
            self.assertEqual(without, withf, w)
        self.b.cdp.call("Network.setBlockedURLs", urls=[])


if __name__ == "__main__":
    unittest.main()
