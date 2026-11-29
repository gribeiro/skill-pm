"""Small board problems seen on the demo project while retaking the README
screenshots (board-nits-from-demo-shots):

1. The phone row's corner badges: Triage's count sat above its button,
   clear of a left-aligned icon; now the icon is centred and the count sits
   on its top right corner, the Filters count too. Inbox has its icon.

Static checks always run; the Chrome checks need PM_BROWSER_TESTS=1 (and
Chrome) and run on the demo story (scripts/demo_story.py, project
``bookings``); PM_SHOTS_DIR=<dir> keeps their screenshots."""
import base64
import importlib.util
import os
import pathlib
import re
import sys
import time
import unittest

from tests import board_files
from tests.test_board_leftovers_3 import BROWSER, Browser as _Browser

ROOT = pathlib.Path(__file__).resolve().parent.parent
read = board_files.read


def css(name):
    return re.sub(r"/\*.*?\*/", "", read(name), flags=re.S)


def _story():
    name = "demo_story"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / "demo_story.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
    return sys.modules[name]


class Browser(_Browser):
    """The demo story served, a phone or a desktop page."""

    def __init__(self, case_cls):
        super().__init__(case_cls, n_tasks=4, prepare=lambda conn: _story().seed_story(conn))

    def size(self, w, h=900, mobile=False, touch=False, scheme="light"):
        self.cdp.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=mobile)
        self.cdp.call("Emulation.setTouchEmulationEnabled", enabled=touch, maxTouchPoints=5 if touch else 1)
        self.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": scheme}])

    def phone(self, scheme="light"):
        self.size(390, 844, mobile=True, touch=True, scheme=scheme)

    def go(self, path):
        self.open(path + ("&" if "?" in path else "?") + "project=bookings")
        self.wait("!!document.querySelector('header.top .bar')", 10)
        time.sleep(0.4)

    def shot(self, name):
        out = os.environ.get("PM_SHOTS_DIR")
        if not out:
            return
        data = self.cdp.call("Page.captureScreenshot", format="png")["data"]
        pathlib.Path(out, name + ".png").write_bytes(base64.b64decode(data))


# A header button's icon and its count: their boxes, and the button's.
BADGE = """(sel => { const b = document.querySelector(sel); if (!b || !b.getClientRects().length) return null;
  const box = n => { const r = n.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; };
  const c = b.querySelector('.count');
  return { b: box(b), icon: box(b.querySelector('svg')),
           count: c && c.getClientRects().length ? box(c) : null }; })(%r)"""


class TestCornerBadgesStatic(unittest.TestCase):
    def test_served(self):
        self.assertIn("/css/895-board-nits.css", board_files.board_assets.stylesheets())

    def test_one_geometry_for_both_badges(self):
        rules = css("css/895-board-nits.css")
        self.assertRegex(rules, r"\.triage-open\.has-new,\s*header\.top:has\(\.triage-open\.has-new:not\(\[hidden\]\)\) "
                                r"\.filters-toggle \{ justify-content: center; gap: 1px; padding: 0; \}")
        self.assertRegex(rules, r"\.triage-open\.has-new \.count,\s*header\.top:has\(\.triage-open\.has-new:not\(\[hidden\]\)\) "
                                r"\.filters-toggle \.count \{ position: relative; inset: -8px auto auto auto; \}")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestCornerBadgesInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls)

    def corner(self, sel, where):
        got = self.b.js(BADGE % sel)
        self.assertIsNotNone(got, where)
        bl, bt, br, bb = got["b"]
        il, it, ir, ib = got["icon"]
        cl, ct, cr, cb = got["count"]
        # The icon and its count, side by side, are centred in the button;
        # the icon is in its vertical middle.
        self.assertLessEqual(abs((il + cr) / 2 - (bl + br) / 2), 1, (where, got))
        self.assertLessEqual(abs((it + ib) / 2 - (bt + bb) / 2), 1, (where, got))
        # The count sits on the icon's top right corner: its left edge at
        # the icon's right edge (hiding none of it), its middle level with
        # the icon's top; inside the button.
        self.assertGreaterEqual(cl, ir - 0.5, (where, got))
        self.assertLessEqual(cl, ir + 2, (where, got))
        self.assertLessEqual(abs((ct + cb) / 2 - it), 1, (where, got))
        self.assertGreaterEqual(ct, bt - 0.5, (where, got))
        self.assertLessEqual(cr, br + 0.5, (where, got))

    def test_triage_and_filters_badges(self):
        b = self.b
        for scheme in ("light", "dark"):
            b.phone(scheme)
            # A squad's board: the Filters count shows (a squad is picked),
            # and Triage has new items in the story, so the row is crowded.
            b.go("/squad/web")
            b.wait("document.querySelector('.triage-open').classList.contains('has-new')", 10)
            for n in ("3", "99", "120"):
                b.js("document.querySelector('.triage-open .count').textContent = %r, 1" % n)
                b.js("document.querySelector('#filters-toggle .count').textContent = %r, 1" % n)
                time.sleep(0.1)
                self.corner(".triage-open", "Triage %s, %s" % (n, scheme))
                self.corner("#filters-toggle", "Filters %s, %s" % (n, scheme))
            self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"))
            b.shot("nits-phone-row-" + scheme)
            b.go("/triage")
            self.corner(".triage-open", "Triage on its page, " + scheme)

    def test_inbox_has_its_icon(self):
        # In the phone's Filters and in the row on its own page.
        b = self.b
        b.phone()
        b.go("/")
        b.js("document.getElementById('filters-toggle').click(), 1")
        b.wait("document.querySelector('header.top').classList.contains('filters-open')", 5)
        icon = b.js(BADGE % "#inbox-open")["icon"]
        self.assertEqual((round(icon[2] - icon[0]), round(icon[3] - icon[1])), (16, 16))
        b.go("/inbox")
        icon = b.js(BADGE % "#inbox-open")["icon"]
        self.assertEqual((round(icon[2] - icon[0]), round(icon[3] - icon[1])), (16, 16))


if __name__ == "__main__":
    unittest.main()
