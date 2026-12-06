"""Sprint 20 Roadmap and Settings checks using real Chrome input."""

import os
from pathlib import Path
import sys
import unittest

from pmtool import __version__

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "qa"))
import s19_board_lib as board  # noqa: E402


@unittest.skipUnless(os.environ.get("PM_BROWSER_TESTS") == "1", "requires headless Chrome")
class Sprint20RoadmapAndSettings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.h = board.Harness()
        cls.addClassCleanup(cls.h.close)
        cls.h.__enter__()

    def test_roadmap_resize_and_update_settings_at_three_widths(self):
        h = self.h
        for mode in ("light", "dark"):
            for width in (390, 1024, 1440):
                with self.subTest(mode=mode, width=width):
                    h.size_name(width, mode)
                    h.nav("/roadmap", board.PLAN, "!!document.querySelector('#rm-resize')")
                    self.assertEqual(h.js("!!document.querySelector('#rm-resize').offsetParent"),
                                     width >= 1024)
                    self.assert_no_overflow()
                    h.shot_top(f"s20-roadmap-{width}-{mode}", height=840, max_w=1440)
                    if width == 1440:
                        self.resize_roadmap()
                    h.nav("/settings/updates", board.P,
                          "!!document.querySelector('#set-auto-update-installed') && "
                          "!document.querySelector('#set-auto-update').disabled")
                    self.assertEqual(h.js("document.querySelector('#set-auto-update-installed').textContent"),
                                     __version__)
                    self.assertTrue(h.js("document.querySelector('#set-auto-update').checked"))
                    self.assertIn("Update automatically", h.js(
                        "document.querySelector('#set-auto-update').labels[0].textContent"))
                    self.assertTrue(h.js(f"matchMedia('(prefers-color-scheme: {mode})').matches"))
                    self.assert_no_overflow()
                    h.shot_top(f"s20-settings-{width}-{mode}", height=840, max_w=1440)
                    if width == 1440:
                        self.toggle_updates()

    def assert_no_overflow(self):
        self.assertTrue(self.h.js("document.documentElement.scrollWidth <= window.innerWidth"))

    def resize_roadmap(self):
        h = self.h
        divider = "#rm-resize"
        geometry = "Math.round(document.querySelector('#rm-dialogue').getBoundingClientRect().width)"
        original = h.js(geometry)
        self.assertEqual(original, 400)
        self.drag_divider(-130)
        widened = h.js(geometry)
        self.assertGreater(widened, original)
        self.drag_divider(65)
        narrowed = h.js(geometry)
        self.assertLess(narrowed, widened)
        h.real_key("ArrowLeft", "ArrowLeft", 37)
        self.assertEqual(h.js(geometry), narrowed + 16)
        h.real_key("ArrowRight", "ArrowRight", 39)
        self.assertEqual(h.js(geometry), narrowed)
        h.real_key("End", "End", 35)
        maximum = h.js(geometry)
        self.assertGreater(maximum, narrowed)
        self.assert_no_overflow()
        h.nav("/roadmap", board.PLAN, "!!document.querySelector('#rm-resize')?.offsetParent")
        self.assertEqual(h.js(geometry), maximum)
        x, y = self.divider_point()
        for count in (1, 2):
            for event in ("mousePressed", "mouseReleased"):
                h.cdp.call("Input.dispatchMouseEvent", type=event, x=x, y=y,
                           button="left", clickCount=count)
        self.assertEqual(h.js(geometry), original)
        self.drag_divider(300)
        self.assertEqual(h.js(geometry), 320)
        self.assert_no_overflow()
        self.assertEqual(h.js(f"document.querySelector('{divider}').getAttribute('aria-label')"),
                         "Resize the dialogue")
        h.real_key("Home", "Home", 36)
        self.assertEqual(h.js(geometry), original)

    def divider_point(self):
        return self.h.js("""(() => {
          const rect = document.querySelector('#rm-resize').getBoundingClientRect();
          return [rect.left + rect.width / 2, rect.top + 35];
        })()""")

    def drag_divider(self, distance):
        h = self.h
        x, y = self.divider_point()
        h.cdp.call("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y,
                   button="left", clickCount=1)
        h.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x + distance, y=y,
                   button="left", buttons=1)
        h.cdp.call("Input.dispatchMouseEvent", type="mouseReleased", x=x + distance, y=y,
                   button="left", clickCount=1)

    def toggle_updates(self):
        h = self.h
        selector = "#set-auto-update"
        for enabled in (False, True):
            h.click(selector)
            h.wait("""document.querySelector('#set-auto-update').checked === %s
                      && document.querySelector('#set-auto-update')
                        .closest('.settings-switch').querySelector('[role=status]')
                        .textContent === 'Saved'""" % str(enabled).lower(),
                   what="Updates preference saved")
            status, data = h.api("GET", "/api/auto-update")
            self.assertEqual(status, 200)
            self.assertIs(data["enabled"], enabled)
