"""Resizing the Roadmap's dialogue (roadmap-dialogue-resize):
static/roadmap-resize.js and css/808-roadmap-resize.css.

From 1024 px a divider between the goals and the dialogue (role separator)
changes the dialogue's width by drag, keys (Left/Right 16 px, Shift 64 px,
Home or Enter resets, End widest) and double-click (reset). The width is
clamped in CSS (320 px to what leaves the goals 480 px), kept in this
browser's localStorage and shown clamped, not overwritten, when the window
is too narrow for it. The static checks always run; the Chrome checks need
PM_BROWSER_TESTS=1 (run one class at a time)."""
import json
import os
import pathlib
import re
import time
import unittest

from tests import board_files
from tests.test_roadmap_view import PROJECT, RoadmapChrome, key, seed

ROOT = pathlib.Path(__file__).resolve().parent.parent
read = board_files.read
KEY = "pm-roadmap-dialogue-width"
DEFAULT, MIN, GOALS_MIN, STEP, BIG = 400, 320, 480, 16, 64
WIDTHS = (1023, 1024, 1100, 1280, 1440, 1920, 2560)


class TestResizeStatic(unittest.TestCase):
    def test_module_wiring(self):
        js = read("roadmap-resize.js")
        self.assertTrue(js.startswith("// PM local board: "))
        self.assertIn('feature({ name: "roadmap-resize", order: 808, bind: mount, render: render });', js)
        self.assertIn('import { readLocal, writeLocal } from "/prefs.js";', js)
        self.assertIn('export var KEY = "pm-roadmap-dialogue-width";', js)
        self.assertIn("export var DEFAULT = 400, MIN = 320, GOALS_MIN = 480, STEP = 16, BIG = 64;", js)
        # The saved width is on the root before bind: the page never jumps.
        self.assertRegex(js, r"\napply\(saved\(\)\);")
        for attr in ('"role", "separator"', '"aria-orientation", "vertical"', '"aria-label", "Resize the dialogue"',
                     '"aria-valuenow"', '"aria-valuemin"', '"aria-valuemax"', "bar.tabIndex = 0;"):
            self.assertIn(attr, js)
        for ev in ("pointerdown", "pointermove", "pointerup", "pointercancel", "lostpointercapture", "dblclick",
                   "keydown"):
            self.assertIn('bar.addEventListener("%s"' % ev, js)
        self.assertIn("setPointerCapture(e.pointerId)", js)
        self.assertLessEqual(len(js.splitlines()), 400)

    def test_existing_roadmap_modules_untouched(self):
        # Mounted from its own bind: no hook in roadmap.js or roadmap-dialogue.js.
        for name in ("roadmap.js", "roadmap-dialogue.js", "roadmap-list.js"):
            self.assertNotIn("roadmap-resize", read(name))

    def test_stylesheet(self):
        css = board_files.css()
        own = (ROOT / "pmtool/static/css/808-roadmap-resize.css").read_text(encoding="utf-8")
        self.assertIn(".rm-resize-line::before", css)   # served with the board's stylesheets
        self.assertIn("clamp(320px, var(--rm-dlg-w, 400px), 100% - 480px - var(--space-6))", own)
        self.assertIn("grid-template-columns: minmax(0, 1fr) var(--rm-dlg-col);", own)
        self.assertIn("touch-action: none;", own)
        self.assertIn("cursor: col-resize;", own)
        self.assertIn("--rm-hit: 44px;", own)
        self.assertIn("prefers-reduced-motion: no-preference", own)
        self.assertEqual(own.count("{"), own.count("}"))
        # Tokens only: no colour literals.
        body = re.sub(r"/\*.*?\*/", "", own, flags=re.S)
        self.assertNotRegex(body, r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(")

    def test_docs(self):
        frag = (ROOT / "reference/roadmap-dialogue-resize.md").read_text(encoding="utf-8")
        self.assertIn("## keyboard-shortcuts.list", frag)
        self.assertIn("## what-it-shows.list", frag)
        self.assertIn("Make the dialogue wider or narrower", (ROOT / "pmtool/static/shortcuts/808-roadmap-resize.html")
                      .read_text(encoding="utf-8"))
        from tests.changelog_entry import entry
        self.assertIn("roadmap-resize.js", entry("roadmap-dialogue-resize"))
        self.assertIn("roadmap-resize.js", (ROOT / "docs/roadmap.md").read_text(encoding="utf-8"))


# ------------------------------------------------------------ Chrome

LONG_TITLE = ("Make every board view usable on a phone held in one hand: sheets, menus, the command menu "
              "and the roadmap")   # TITLE_MAX is 120
LONG_WORD = "supercalifragilistic" * 6
LONG_REPLY = ("Here is how I would order the next sprints, with my reasons:\n\n"
              + "\n".join("%d. Goal %d: %s" % (i, i, "a fairly long explanation of why this goal matters " * 3)
                          for i in range(1, 6))
              + "\n\nA long path: pmtool/static/" + LONG_WORD + ".js\n\nFor you to decide:\n- Phones first?\n"
              "- Is GitHub import worth a sprint now?")


def long_seed(conn):
    from pmtool import roadmap as rm
    seed(conn)
    rm.add_item(conn, PROJECT, LONG_TITLE, goal="One hand, " + LONG_WORD, by=rm.OWNER)
    for i in range(4):
        rm.say(conn, PROJECT, "Message %d from you about the plan, in a sentence or two." % i, by=rm.YOU)
        rm.say(conn, PROJECT, LONG_REPLY, by=rm.OWNER)


if os.environ.get("PM_BROWSER_TESTS") == "1":
    from tests.test_board_leftovers_4 import Browser

    class ResizeChrome(RoadmapChrome):
        @classmethod
        def setUpClass(cls):
            cls.fake_owner()
            cls.b = Browser(cls, n_tasks=8, prepare=long_seed)

        def setUp(self):
            self.b.size(1440, 900)

        def open(self, w=1440, h=900, saved=None, touch=False):
            b = self.b
            b.size(w, h, touch)
            b.open("/roadmap?project=" + PROJECT, rendered=False)
            if saved is not None:
                b.js("localStorage.setItem(%s, %s), 1" % (json.dumps(KEY), json.dumps(json.dumps(saved))))
            else:
                b.js("localStorage.removeItem(%s), 1" % json.dumps(KEY))
            b.open("/roadmap?project=" + PROJECT, rendered=False)
            b.wait("!!document.querySelector('#roadmap-view:not([hidden]) .rm-layout:not([hidden]) #rm-dialogue')"
                   " && !!document.querySelector('.rm-thread .rm-msg')", 20)
            time.sleep(0.3)
            return b

        def geo(self):
            return self.b.js("""(function () {
              var L = document.querySelector('.rm-layout'), m = document.querySelector('.rm-main'),
                  d = document.getElementById('rm-dialogue'), r = document.getElementById('rm-resize'),
                  rr = r.getBoundingClientRect(), dr = d.getBoundingClientRect(), mr = m.getBoundingClientRect();
              return {layout: L.clientWidth, main: mr.width, dlg: dr.width, dlgLeft: dr.left, mainRight: mr.right,
                      shown: getComputedStyle(r).display !== 'none', barLeft: rr.left, barW: rr.width,
                      now: +r.getAttribute('aria-valuenow'), min: +r.getAttribute('aria-valuemin'),
                      max: +r.getAttribute('aria-valuemax'),
                      overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
                      stored: localStorage.getItem(%s), sel: String(getSelection())};
            })()""" % json.dumps(KEY))

        def bar_point(self, dy=0):
            x, y = self.b.js("(function () { var r = document.getElementById('rm-resize').getBoundingClientRect(),"
                             " l = document.querySelector('.rm-resize-line').getBoundingClientRect();"
                             " return [r.left + r.width / 2, l.top + l.height / 2]; })()")
            return x, y + dy

        def mouse_drag(self, dx, steps=8, release=True, dy=0):
            cdp, (x, y) = self.b.cdp, self.bar_point()
            cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
            cdp.call("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button="left", buttons=1, clickCount=1)
            for i in range(1, steps + 1):
                cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x + dx * i / steps, y=y + dy * i / steps,
                         button="left", buttons=1)
            if release:
                cdp.call("Input.dispatchMouseEvent", type="mouseReleased", x=x + dx, y=y + dy, button="left",
                         buttons=0, clickCount=1)
            time.sleep(0.15)

        def focus_bar(self):
            self.b.js("document.getElementById('rm-resize').focus(), 1")

        def press(self, k, vk, shift=False):
            key(self.b, k, vk=vk, mods=8 if shift else 0)
            time.sleep(0.05)

    class TestSeparatorInChrome(ResizeChrome):
        def test_aria_values_and_default(self):
            self.open()
            g = self.geo()
            self.assertTrue(g["shown"])
            self.assertEqual(g["now"], DEFAULT)
            self.assertAlmostEqual(g["dlg"], DEFAULT, delta=1)
            self.assertEqual(g["min"], MIN)
            self.assertEqual(g["max"], g["layout"] - 24 - GOALS_MIN)
            attrs = self.b.js("(function () { var r = document.getElementById('rm-resize'); return [r.getAttribute"
                              "('role'), r.getAttribute('aria-orientation'), r.getAttribute('aria-label'), r.tabIndex,"
                              " r.getAttribute('aria-valuetext')]; })()")
            self.assertEqual(attrs, ["separator", "vertical", "Resize the dialogue", 0, "Dialogue 400 pixels wide"])
            # The hit area fills the gap: 24 px, between the goals and the dialogue.
            self.assertEqual(round(g["barW"]), 24)
            self.assertAlmostEqual(g["barLeft"], g["mainRight"], delta=1)
            self.assertAlmostEqual(g["barLeft"] + g["barW"], g["dlgLeft"], delta=1)

        def test_tab_reaches_it_and_it_shows_focus(self):
            self.open()
            self.b.js("document.querySelector('#rm-vision-edit, .rm-main button').focus(), 1")
            for _ in range(60):
                self.b.key("Tab")
                if self.b.js("document.activeElement.id") == "rm-resize":
                    break
            self.assertEqual(self.b.js("document.activeElement.id"), "rm-resize")
            ring = self.b.js("getComputedStyle(document.querySelector('.rm-resize-line'), '::after').outlineStyle")
            self.assertEqual(ring, "solid")

        def test_hidden_below_side_by_side(self):
            self.open(1023, saved=600)
            g = self.geo()
            self.assertFalse(g["shown"])
            self.assertAlmostEqual(g["dlg"], g["layout"], delta=1)   # under the goals, full width
            self.assertEqual(g["overflow"], 0)
            self.assertEqual(g["stored"], "600")

    class TestDragInChrome(ResizeChrome):
        def test_drag_widens_and_survives_a_reload_then_double_click_resets(self):
            self.open()
            # Left across the goals widens; the pointer leaves the divider.
            self.mouse_drag(-120, dy=60)
            g = self.geo()
            self.assertAlmostEqual(g["dlg"], DEFAULT + 120, delta=1)
            self.assertEqual(g["now"], DEFAULT + 120)
            self.assertEqual(g["stored"], str(DEFAULT + 120))
            self.assertEqual(g["overflow"], 0)
            self.b.open("/roadmap?project=" + PROJECT, rendered=False)
            self.b.wait("!!document.querySelector('.rm-layout:not([hidden]) #rm-dialogue')", 20)
            time.sleep(0.3)
            self.assertAlmostEqual(self.geo()["dlg"], DEFAULT + 120, delta=1)
            x, y = self.bar_point()
            self.b.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
            for n in (1, 2):
                self.b.cdp.call("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button="left",
                                buttons=1, clickCount=n)
                self.b.cdp.call("Input.dispatchMouseEvent", type="mouseReleased", x=x, y=y, button="left",
                                buttons=0, clickCount=n)
            time.sleep(0.15)
            g = self.geo()
            self.assertAlmostEqual(g["dlg"], DEFAULT, delta=1)
            self.assertIsNone(g["stored"])

        def test_drag_right_over_the_thread_narrows_to_the_floor_without_selecting(self):
            self.open()
            self.mouse_drag(300, release=False, dy=80)   # across the dialogue's scrolling thread
            g = self.geo()
            self.assertAlmostEqual(g["dlg"], MIN, delta=1)
            self.assertEqual(g["sel"], "")
            self.assertTrue(self.b.js("document.documentElement.classList.contains('rm-resizing')"))
            x, y = self.bar_point()
            self.b.cdp.call("Input.dispatchMouseEvent", type="mouseReleased", x=x + 300, y=y, button="left",
                            buttons=0, clickCount=1)
            time.sleep(0.1)
            g = self.geo()
            self.assertEqual(g["stored"], str(MIN))
            self.assertEqual(g["sel"], "")
            self.assertFalse(self.b.js("document.documentElement.classList.contains('rm-resizing')"))

        def test_drag_past_the_goals_floor_stops_there(self):
            self.open()
            self.mouse_drag(-900)
            g = self.geo()
            self.assertAlmostEqual(g["main"], GOALS_MIN, delta=1)
            self.assertEqual(g["now"], g["max"])
            self.assertEqual(g["overflow"], 0)

        def test_esc_mid_drag_puts_it_back(self):
            self.open(saved=480)
            self.mouse_drag(-100, release=False)
            self.assertAlmostEqual(self.geo()["dlg"], 580, delta=1)
            key(self.b, "Escape", vk=27)
            time.sleep(0.1)
            x, y = self.bar_point()
            self.b.cdp.call("Input.dispatchMouseEvent", type="mouseReleased", x=x - 100, y=y, button="left",
                            buttons=0, clickCount=1)
            time.sleep(0.1)
            g = self.geo()
            self.assertAlmostEqual(g["dlg"], 480, delta=1)
            self.assertEqual(g["stored"], "480")

        def test_touch_drag(self):
            self.open(touch=True)
            self.assertEqual(round(self.geo()["barW"]), 44)
            cdp, (x, y) = self.b.cdp, self.bar_point()
            cdp.call("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": x, "y": y}])
            for i in range(1, 9):
                cdp.call("Input.dispatchTouchEvent", type="touchMove", touchPoints=[{"x": x - 10 * i, "y": y}])
            cdp.call("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
            time.sleep(0.15)
            g = self.geo()
            self.assertAlmostEqual(g["dlg"], DEFAULT + 80, delta=1)
            self.assertEqual(g["stored"], str(DEFAULT + 80))

        def test_a_finger_on_a_goal_grip_blocks_the_divider(self):
            self.open(touch=True)
            gx, gy = self.b.center(".rm-item[data-id] .rm-grip")
            cdp, (x, y) = self.b.cdp, self.bar_point()
            grip = {"x": gx, "y": gy, "id": 1}
            cdp.call("Input.dispatchTouchEvent", type="touchStart", touchPoints=[grip])
            cdp.call("Input.dispatchTouchEvent", type="touchStart", touchPoints=[grip, {"x": x, "y": y, "id": 2}])
            for i in range(1, 6):
                cdp.call("Input.dispatchTouchEvent", type="touchMove",
                         touchPoints=[grip, {"x": x - 20 * i, "y": y, "id": 2}])
            cdp.call("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
            time.sleep(0.2)
            g = self.geo()
            self.assertAlmostEqual(g["dlg"], DEFAULT, delta=1)
            self.assertIsNone(g["stored"])

    class TestKeysInChrome(ResizeChrome):
        def test_steps_limits_and_reset(self):
            self.open()
            self.focus_bar()
            self.press("ArrowLeft", 37)
            self.assertEqual(self.geo()["now"], DEFAULT + STEP)
            self.press("ArrowLeft", 37, shift=True)
            self.assertEqual(self.geo()["now"], DEFAULT + STEP + BIG)
            self.press("ArrowRight", 39)
            g = self.geo()
            self.assertEqual(g["now"], DEFAULT + BIG)
            self.assertAlmostEqual(g["dlg"], DEFAULT + BIG, delta=1)
            self.assertEqual(g["stored"], str(DEFAULT + BIG))
            self.press("End", 35)
            g = self.geo()
            self.assertEqual(g["now"], g["max"])
            self.assertAlmostEqual(g["main"], GOALS_MIN, delta=1)
            self.press("ArrowLeft", 37)
            self.assertEqual(self.geo()["now"], g["max"])
            self.assertEqual(g["overflow"], 0)
            self.press("Home", 36)
            g = self.geo()
            self.assertEqual(g["now"], DEFAULT)
            self.assertIsNone(g["stored"])
            for _ in range(3):
                self.press("ArrowRight", 39, shift=True)
            g = self.geo()
            self.assertEqual(g["now"], MIN)
            self.assertAlmostEqual(g["dlg"], MIN, delta=1)
            key(self.b, "Enter", vk=13, text="\r")
            time.sleep(0.05)
            self.assertEqual(self.geo()["now"], DEFAULT)
            self.assertEqual(self.b.js("document.activeElement.id"), "rm-resize")

        def test_survives_a_poll_with_focus_and_typed_text(self):
            from pmtool import roadmap as rm
            self.open(saved=560)
            self.b.js("document.getElementById('rm-say').value = 'half a thought', 1")
            self.focus_bar()
            c = self.conn()
            rm.say(c, PROJECT, "A new owner message during the check.", by=rm.OWNER)
            self.b.wait("[...document.querySelectorAll('.rm-msg')].some(n => /during the check/"
                        ".test(n.textContent))", 20)
            g = self.geo()
            self.assertAlmostEqual(g["dlg"], 560, delta=1)
            self.assertEqual(self.b.js("document.activeElement.id"), "rm-resize")
            self.assertEqual(self.b.js("document.getElementById('rm-say').value"), "half a thought")

    class TestClampSweepInChrome(ResizeChrome):
        def test_every_width_at_narrowest_widest_and_too_wide(self):
            for w in WIDTHS:
                for saved in (MIN, "widest", 5000):
                    with self.subTest(width=w, saved=saved):
                        self.open(w, saved=None if saved == "widest" else saved)
                        g = self.geo()
                        self.assertEqual(g["overflow"], 0)
                        if w < 1024:
                            self.assertFalse(g["shown"])
                            self.assertAlmostEqual(g["dlg"], g["layout"], delta=1)
                            continue
                        if saved == "widest":
                            self.focus_bar()
                            self.press("End", 35)
                            g = self.geo()
                        expect = MIN if saved == MIN else g["layout"] - 24 - GOALS_MIN
                        self.assertAlmostEqual(g["dlg"], expect, delta=1)
                        self.assertEqual(g["now"], expect)
                        self.assertGreaterEqual(g["main"], GOALS_MIN - 1)
                        self.assertGreaterEqual(g["dlg"], MIN - 1)
                        if saved == 5000:
                            self.assertEqual(g["stored"], "5000")   # clamped for display only

        def test_a_saved_width_comes_back_when_the_window_widens(self):
            self.open(1100, saved=900)
            g = self.geo()
            self.assertAlmostEqual(g["main"], GOALS_MIN, delta=1)
            self.assertEqual(g["stored"], "900")
            self.b.size(1920, 900)
            self.b.wait("Math.abs(document.getElementById('rm-dialogue').getBoundingClientRect().width - 900) < 1", 5)
            self.b.wait("document.getElementById('rm-resize').getAttribute('aria-valuenow') === '900'", 5)
            self.b.size(1000, 900)
            time.sleep(0.2)
            g = self.geo()
            self.assertFalse(g["shown"])
            self.assertEqual(g["overflow"], 0)
            self.assertEqual(g["stored"], "900")


if __name__ == "__main__":
    unittest.main()
