"""On a phone the floating Ask the PM button stays off an open Needs you
answer form (phone-fab-covers-needs-form).

The button steps aside while a banner, the Needs you strip among them,
reaches into its band (fab-room.js; tests/test_fab_room_banners.py), but
never while it has focus, so a key press doesn't lose its place. Closing
the Ask the PM box hands focus back to the button, also when the box was
opened and closed by touch, so after one question to the PM the button
stayed over the strip at every scroll position: over an open form's Send
answer, its image tiles and the strip's rows, until focus moved on. Now
only keyboard focus (``:focus-visible``) keeps it, and focus moving
re-places it.

The static checks always run; the Chrome checks need PM_BROWSER_TESTS=1
(and Chrome); PM_SHOTS_DIR=<dir> keeps their screenshots."""
import json
import os
import re
import time
import unittest

from pmtool import db, images
from tests import board_files
from tests import image_fixtures as fx
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser
from tests.test_needs_images import P, seed

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir)
FORM = '#needs-list li.is-open form[data-key="task:n-mine"]'

# The button's state once its step-aside has finished (no fade under way),
# and every given target it lies over.
STATE = """(sels => {
  const f = document.getElementById('new-task-fab'), r = f.getBoundingClientRect(), cs = getComputedStyle(f);
  const over = n => { const q = n.getBoundingClientRect();
    return q.width > 0 && q.left < r.right && q.right > r.left && q.top < r.bottom && q.bottom > r.top; };
  const name = n => (n.className || n.tagName) + ' ' + (n.textContent || n.getAttribute('aria-label') || '').trim().slice(0, 30);
  const hits = [];
  for (const s of sels) for (const n of document.querySelectorAll(s)) if (over(n)) hits.push(name(n));
  const aside = f.classList.contains('is-aside');
  return { y: Math.round(scrollY), max: document.documentElement.scrollHeight - innerHeight,
           aside, seen: cs.visibility === 'visible' && f.getClientRects().length > 0,
           settled: aside ? cs.visibility === 'hidden' : cs.opacity === '1',
           focused: document.activeElement === f, keyed: f.matches(':focus-visible'), hits,
           overflowX: document.documentElement.scrollWidth > document.documentElement.clientWidth }; })(%s)"""

# What the button must never lie over: the open form's controls and tiles,
# and every row of the strip (the last one in particular).
TARGETS = [FORM + " button", FORM + " label", FORM + " .img-tile", FORM + " input",
           "#needs-strip .needs-row", "#needs-strip .needs-more", "#needs-strip button"]


class TestPhoneFabFocusStatic(unittest.TestCase):
    def test_only_keyboard_focus_holds_the_button(self):
        js = board_files.read("fab-room.js")
        self.assertIn('n.matches(":focus-visible")', js)
        self.assertIn("(document.activeElement !== fab || !keyFocus(fab))", js)
        self.assertIn('document.addEventListener("focusin", soon);', js)
        self.assertIn('document.addEventListener("focusout", soon);', js)

    def test_direction_says_keyboard_focus(self):
        with open(os.path.join(ROOT, "docs", "design", "direction.md"), encoding="utf-8") as f:
            doc = re.sub(r"\s+", " ", f.read())
        self.assertIn("never while it has keyboard focus", doc)
        self.assertIn("tests/test_phone_fab_covers_needs_form.py", doc)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestPhoneFabOffNeedsFormInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from unittest import mock
        cls.b = b = Browser(cls, n_tasks=6, prepare=seed)
        env = mock.patch.dict(os.environ, {"PM_HOME": os.path.dirname(os.path.realpath(str(b.db_path)))})
        env.start()
        cls.addClassCleanup(env.stop)
        c = db.connect(b.db_path)
        try:
            for colour in ((47, 107, 79), (31, 95, 191), (180, 53, 42)):
                images.add_draft(c, P, "task:n-mine", fx.png(320, 200, colour))
        finally:
            c.close()
        b.cdp.call("Emulation.setFocusEmulationEnabled", enabled=True)

    def load(self, w, scheme, touch):
        b = self.b
        b.cdp.call("Emulation.setDeviceMetricsOverride", width=w, height=844 if w == 390 else 900,
                   deviceScaleFactor=1, mobile=w == 390)
        b.cdp.call("Emulation.setTouchEmulationEnabled", enabled=touch, maxTouchPoints=5 if touch else 1)
        b.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": scheme}])
        b.open("/?project=" + P)
        row = '.needs-row[data-id="%s--n-mine"][data-key]' % P
        b.wait("!!document.querySelector(%s)" % json.dumps(row), 10)
        b.js("document.querySelector(%s).focus(), 1" % json.dumps(row))
        b.key("Enter")
        b.wait("document.querySelectorAll(%s).length === 3" % json.dumps(FORM + ' .img-tile[data-state="ready"]'), 10)
        b.js("document.activeElement.blur(), window.scrollTo(0, 0), 1")

    def state(self):
        b, end = self.b, time.monotonic() + 5
        # Two frames: the scroll's or the focus move's queued placeFab() has run.
        b.js("window.__fabTick = 0, requestAnimationFrame(() => requestAnimationFrame(() => { window.__fabTick = 1; })), 1")
        b.wait("window.__fabTick === 1", 5)
        while True:
            got = b.js(STATE % json.dumps(TARGETS))
            if got["settled"] or time.monotonic() > end:
                return got
            time.sleep(0.05)

    def tap(self, sel):
        x, y = self.b.center(sel)
        self.b.cdp.call("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": x, "y": y}])
        self.b.cdp.call("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])

    def shot(self, name):
        self.b.shot("phone-fab-" + name)

    def clear_of_everything(self, key):
        """Scroll each control of the form and the strip's last row to the
        foot of the screen, then the page to its end: the button is never
        over one of them once it has settled."""
        b = self.b
        n = b.js("document.querySelectorAll(%s).length" % json.dumps(", ".join(TARGETS)))
        self.assertGreater(n, 10, key)
        for i in range(n):
            b.js("document.querySelectorAll(%s)[%d].scrollIntoView({block: 'end'}), 1"
                 % (json.dumps(", ".join(TARGETS)), i))
            got = self.state()
            self.assertTrue(got["settled"], "%s #%d: %r" % (key, i, got))
            self.assertFalse(got["overflowX"], key)
            if got["seen"]:
                self.assertEqual(got["hits"], [], "%s #%d: the button covers %r" % (key, i, got))
        b.js("document.querySelector(%s).scrollIntoView({block: 'end'}), 1" % json.dumps(FORM + " .needs-send"))
        got = self.state()
        self.assertFalse(got["seen"] and got["hits"], "%s at Send: %r" % (key, got))
        self.shot("%s-send" % key)
        b.js("[...document.querySelectorAll('#needs-strip .needs-row')].pop().scrollIntoView({block: 'end'}), 1")
        got = self.state()
        self.assertFalse(got["seen"] and got["hits"], "%s at the last row: %r" % (key, got))
        b.js("window.scrollTo(0, document.documentElement.scrollHeight), 1")
        got = self.state()
        self.assertEqual(got["y"], got["max"], key)
        self.assertFalse(got["seen"] and got["hits"], "%s at the end: %r" % (key, got))
        self.shot("%s-end" % key)

    def test_never_over_the_open_form(self):
        for scheme in ("light", "dark"):
            self.load(390, scheme, True)
            self.clear_of_everything("390-%s" % scheme)

    def test_after_asking_the_pm_by_touch(self):
        """The reported case: Ask the PM by touch, closed by touch, focus
        back on the button; it still steps aside for the strip."""
        b = self.b
        for scheme in ("light", "dark"):
            key = "390-%s-after-ask" % scheme
            self.load(390, scheme, True)
            b.js("window.scrollTo(0, document.documentElement.scrollHeight), 1")
            self.assertTrue(self.state()["seen"], key)
            self.tap("#new-task-fab")
            b.wait("!!document.querySelector('dialog#ask[open]')", 5)
            self.tap("#ask-close")
            b.wait("!document.querySelector('dialog#ask[open]')", 5)
            got = self.state()
            self.assertTrue(got["focused"] and not got["keyed"], "%s: %r" % (key, got))
            # Scrolled up until Send answer sits at the foot of the screen.
            b.js("document.querySelector(%s).scrollIntoView({block: 'end'}), 1" % json.dumps(FORM + " .needs-send"))
            got = self.state()
            self.assertTrue(got["aside"] and not got["seen"], "%s: %r" % (key, got))
            self.shot(key)
            self.clear_of_everything(key)

    def test_keyboard_focus_keeps_its_place(self):
        """Escape from the Ask the PM box: the button keeps keyboard focus
        and stays; Tab moves on and it steps aside."""
        b = self.b
        self.load(390, "light", True)
        b.js("window.scrollTo(0, document.documentElement.scrollHeight), 1")
        self.state()
        self.tap("#new-task-fab")
        b.wait("!!document.querySelector('dialog#ask[open]')", 5)
        b.key("Escape")
        b.wait("!document.querySelector('dialog#ask[open]')", 5)
        got = self.state()
        self.assertTrue(got["focused"] and got["keyed"], got)
        b.js("document.querySelector(%s).scrollIntoView({block: 'end'}), 1" % json.dumps(FORM + " .needs-send"))
        got = self.state()
        self.assertTrue(got["focused"] and got["seen"] and not got["aside"], got)
        b.js("document.querySelector(%s).focus(), 1" % json.dumps(FORM + " .needs-send"))
        got = self.state()
        self.assertTrue(got["aside"] and not got["seen"] and not got["focused"], got)

    def test_no_overflow(self):
        for w in (390, 1024, 1440):
            for scheme in ("light", "dark"):
                self.load(w, scheme, w == 390)
                b = self.b
                b.js("document.querySelector(%s).scrollIntoView({block: 'end'}), 1" % json.dumps(FORM + " .needs-send"))
                got = self.state()
                self.assertFalse(got["overflowX"], "%d %s" % (w, scheme))
                if w > 390:
                    self.assertFalse(got["seen"], "%d %s: the button is the phone's" % (w, scheme))
                self.shot("%d-%s" % (w, scheme))


if __name__ == "__main__":
    unittest.main()
