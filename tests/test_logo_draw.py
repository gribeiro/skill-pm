"""The header mark draws itself on hover and on keyboard focus
(css/895-logo-draw.css; task logo-hover-animation).

The S is drawn from its start in the top lane to its end in the bottom
lane (stroke-dashoffset over pathLength="1"), then the dot drops in and
settles: once, about 0.6 s, ending in exactly the still mark. At rest the
mark is pixel for pixel what it was; leaving mid-way gives the full mark
back; nothing moves under reduced motion or on touch; a poll does not
replay it. The logo files stay still (scripts/logo.py --check). Static
checks always run; the Chrome checks need PM_BROWSER_TESTS=1 (and
Chrome)."""
import importlib.util
import os
import re
import subprocess
import sys
import time
import unittest

from tests import board_files
from tests.test_board_leftovers_3 import BROWSER, Browser

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSS_FILE = "css/895-logo-draw.css"
NAMES = ("logo-draw-s", "logo-draw-dot")
LINK = "header.top h1 a"


def _logo_module():
    spec = importlib.util.spec_from_file_location("logo", os.path.join(ROOT, "scripts", "logo.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestLogoDrawStatic(unittest.TestCase):
    def setUp(self):
        self.css = board_files.read(CSS_FILE)
        self.plain = re.sub(r"/\*.*?\*/", "", self.css, flags=re.S)

    def test_header_mark_is_the_logo_mark_with_a_unit_path_length(self):
        m = re.search(r"<h1>.*?</h1>", board_files.page(), re.S)
        h1 = m.group(0)
        logo = dict((tag, dict(attrs)) for tag, attrs in _logo_module().MARK)
        path = re.search(r"<path ([^>]*)/>", h1).group(1)
        self.assertIn('d="%s"' % logo["path"]["d"], path)  # the same S as the logo files
        self.assertIn('pathLength="1"', path)               # the dash trick's unit length
        self.assertIn('<circle cx="%s" cy="%s" r="%s"/>' % (
            logo["circle"]["cx"], logo["circle"]["cy"], logo["circle"]["r"]), h1)
        self.assertIn('aria-hidden="true"', h1)

    def test_logo_files_stay_still(self):
        proc = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "logo.py"), "--check"],
                              capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        for name in ("favicon.svg", "logo.svg", "logo-light.svg", "logo-dark.svg"):
            text = board_files.read(name)
            self.assertNotRegex(text, r"@keyframes|animation|<animate|pathLength|dasharray", name)

    def test_animations_only_on_hover_and_focus_visible_inside_the_guards(self):
        found = {"hover": 0, "focus": 0}
        # Each @media block and the rules in it.
        for prelude, body in re.findall(r"(@media[^{]*)\{((?:[^{}]*\{[^{}]*\})*)\s*\}", self.plain):
            for sel, decl in re.findall(r"([^{}]+)\{([^{}]*)\}", body):
                if "animation:" not in decl and "animation-name" not in decl:
                    continue
                sel = sel.strip()
                self.assertIn("prefers-reduced-motion: no-preference", prelude, sel)
                self.assertRegex(decl, r"animation:\s*logo-draw-(s|dot) var\(--dur-draw\) \S+(?: \S+\))? 1;?\s*$")
                if ":hover" in sel:
                    found["hover"] += 1
                    self.assertIn("(hover: hover)", prelude)
                    self.assertIn("(pointer: fine)", prelude)
                else:
                    self.assertIn(":focus-visible", sel)
                    found["focus"] += 1
        self.assertEqual(found, {"hover": 2, "focus": 2})

    def test_at_rest_nothing_animates_and_nothing_loops(self):
        self.assertNotIn("infinite", self.plain)
        self.assertNotRegex(self.plain, r"will-change|outline|width|height|margin|padding")
        # Every rule outside the hover/focus ones: no animation, no dashes.
        for sel, decl in re.findall(r"([^{}@]+)\{([^{}]*)\}", self.plain):
            sel = sel.strip()
            if sel.startswith(("from", "to", "70%", "84%")) or ":hover" in sel or ":focus-visible" in sel:
                continue
            self.assertNotIn("animation:", decl, sel)
            self.assertNotIn("stroke-dash", decl, sel)
        # Across the whole cascade, the mark's at-rest rules have none either.
        for sel, decl in re.findall(r"([^{}@]+)\{([^{}]*)\}", board_files.css()):
            if ".brand-mark" in sel and ":hover" not in sel and ":focus-visible" not in sel:
                self.assertNotRegex(decl, r"animation:|stroke-dash", sel.strip())

    def test_keyframes_end_in_the_still_mark(self):
        s = re.search(r"@keyframes logo-draw-s \{(.*?)\n\}", self.plain, re.S).group(1)
        self.assertRegex(s, r"from \{[^}]*stroke-dashoffset: 1;")
        self.assertRegex(s, r"to \{[^}]*stroke-dashoffset: 0;")
        dot = re.search(r"@keyframes logo-draw-dot \{(.*?)\n\}", self.plain, re.S).group(1)
        self.assertRegex(dot, r"to \{ opacity: 1; transform: none; \}")
        # Only paint and compositor properties move.
        props = set(re.findall(r"([a-z-]+):", s + dot))
        self.assertLessEqual(props, {"stroke-dasharray", "stroke-dashoffset", "opacity", "transform",
                                     "animation-timing-function"})

    def test_reduced_motion_zeroes_the_duration_and_colours_are_untouched(self):
        self.assertRegex(self.plain, r"@media \(prefers-reduced-motion: reduce\) \{\s*:root \{ --dur-draw: 0ms; \}")
        self.assertNotRegex(self.plain, r"#[0-9a-fA-F]{3,8}\b|rgb\(|fill:|stroke:|color:")


# ------------------------------------------------------------------ Chrome

BOX = """(() => { const r = document.querySelector('%s svg').getBoundingClientRect();
  return [r.left - 2, r.top - 2, r.width + 4, r.height + 4]; })()""" % LINK
ANIMS = """document.getAnimations().filter(a => %r.includes(a.animationName))""" % list(NAMES)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestLogoDrawInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls)

    def setUp(self):
        self.size(1024)
        self.b.open("/")
        self.media([])
        self.away()

    def size(self, w, dpr=1):
        self.b.cdp.call("Emulation.setDeviceMetricsOverride", width=w, height=800,
                        deviceScaleFactor=dpr, mobile=False)

    def media(self, features):
        self.b.cdp.call("Emulation.setEmulatedMedia", media="", features=features)

    def away(self):
        self.b.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=600, y=500)

    def onto(self):
        x, y = self.b.center(LINK + " svg")
        self.b.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)

    def anims(self):
        return self.b.js("%s.map(a => [a.animationName, a.effect.getComputedTiming().iterations,"
                         " a.effect.getComputedTiming().duration, a.playState])" % ANIMS)

    def shot(self):
        r = self.b.js(BOX)
        return self.b.cdp.call("Page.captureScreenshot", format="png",
                               clip=dict(x=r[0], y=r[1], width=r[2], height=r[3], scale=1))["data"]

    def wait_done(self):
        self.b.js("Promise.all(%s.map(a => a.finished)).then(() => 1)" % ANIMS)
        time.sleep(0.1)

    def test_at_rest_the_mark_is_what_it_was(self):
        b = self.b
        for dpr in (1, 2):
            self.size(1024, dpr)
            for mode in ("light", "dark"):
                with self.subTest(dpr=dpr, mode=mode):
                    b.js("document.documentElement.dataset.theme = %r; 1" % mode)
                    time.sleep(0.3)
                    now = self.shot()
                    # The mark as main had it: no pathLength, no 895-logo-draw.css.
                    b.js("(() => { const p = document.querySelector('%s svg path'); p.removeAttribute('pathLength');"
                         " document.querySelector('link[href*=\"895-logo-draw\"]').disabled = true; return 1; })()" % LINK)
                    time.sleep(0.3)
                    was = self.shot()
                    b.js("(() => { document.querySelector('%s svg path').setAttribute('pathLength', '1');"
                         " document.querySelector('link[href*=\"895-logo-draw\"]').disabled = false; return 1; })()" % LINK)
                    self.assertEqual(now, was)
        self.assertEqual(self.anims(), [])

    def test_hover_draws_once_and_ends_in_the_still_mark(self):
        rest = self.shot()
        self.onto()
        a = self.anims()
        self.assertEqual(sorted(x[0] for x in a), sorted(NAMES))
        for name, iterations, duration, _ in a:
            self.assertEqual(iterations, 1)
            self.assertEqual(duration, 600)
        # One frame mid-way: the S partly drawn, the dot not landed yet.
        mid = self.b.js("(() => { const a = %s; a.forEach(x => { x.pause(); x.currentTime = 200; });"
                        " const p = getComputedStyle(document.querySelector('%s svg path')),"
                        " c = getComputedStyle(document.querySelector('%s svg circle'));"
                        " return [parseFloat(p.strokeDashoffset), parseFloat(c.opacity)]; })()" % (ANIMS, LINK, LINK))
        self.assertGreater(mid[0], 0.05)
        self.assertLess(mid[0], 0.95)
        self.assertEqual(mid[1], 0)
        self.assertNotEqual(self.shot(), rest)
        self.b.js("%s.forEach(x => x.play()), 1" % ANIMS)
        self.wait_done()
        self.assertEqual(self.anims(), [])  # finished, nothing held
        self.assertEqual(self.shot(), rest)
        # Leaving and coming back plays it again.
        self.away()
        self.onto()
        self.assertEqual(len(self.anims()), 2)

    def test_leaving_mid_way_gives_the_full_mark_back(self):
        rest = self.shot()
        self.onto()
        time.sleep(0.15)
        self.assertEqual(len(self.anims()), 2)
        self.away()
        self.assertEqual(self.anims(), [])
        self.assertEqual(self.shot(), rest)

    def test_keyboard_focus_plays_it_once_and_keeps_the_ring(self):
        b = self.b
        b.js("document.activeElement && document.activeElement.blur(), document.body.focus(), 1")
        for _ in range(4):
            b.key("Tab")
            if b.js("document.activeElement === document.querySelector('%s')" % LINK):
                break
        self.assertTrue(b.js("document.querySelector('%s').matches(':focus-visible')" % LINK))
        a = self.anims()
        self.assertEqual(sorted(x[0] for x in a), sorted(NAMES))
        outline = b.js("getComputedStyle(document.querySelector('%s')).outlineStyle" % LINK)
        self.assertNotEqual(outline, "none")
        self.wait_done()
        self.assertEqual(self.anims(), [])

    def test_reduced_motion_nothing_moves(self):
        self.media([{"name": "prefers-reduced-motion", "value": "reduce"}])
        self.onto()
        self.assertEqual(self.anims(), [])
        self.b.js("document.querySelector('%s').focus({focusVisible: true}), 1" % LINK)
        self.b.key("Tab")
        self.b.key("Tab", shift=True)
        self.assertEqual(self.anims(), [])

    def test_touch_a_tap_starts_nothing_and_leaves_nothing(self):
        b = self.b
        b.cdp.call("Emulation.setTouchEmulationEnabled", enabled=True, maxTouchPoints=5)
        self.media([{"name": "hover", "value": "none"}, {"name": "pointer", "value": "coarse"}])
        try:
            b.open("/")  # a fresh page: no mouse has moved over it
            self.assertFalse(b.js("matchMedia('(hover: hover) and (pointer: fine)').matches"))
            rest = self.shot()
            x, y = b.center(LINK + " svg")
            for t in ("touchStart", "touchEnd"):
                b.cdp.call("Input.dispatchTouchEvent", type=t,
                           touchPoints=[] if t == "touchEnd" else [{"x": x, "y": y}])
            time.sleep(0.1)
            # Chrome keeps :hover on the tapped link (a sticky hover): the
            # media gate is what keeps it still.
            self.assertTrue(b.js("document.querySelector('%s').matches(':hover')" % LINK))
            self.assertEqual(self.anims(), [])
            self.assertEqual(b.js("location.pathname"), "/")  # the tap still went home
            time.sleep(0.3)
            self.assertEqual(self.shot(), rest)
        finally:
            b.cdp.call("Emulation.setTouchEmulationEnabled", enabled=False, maxTouchPoints=1)

    def test_a_poll_while_hovered_does_not_replay_it(self):
        b = self.b
        b.js("window.__logoStarts = 0; document.addEventListener('animationstart', e => {"
             " if (%r.includes(e.animationName)) window.__logoStarts++; }); 1" % list(NAMES))
        self.onto()
        self.wait_done()
        # A change on the server: the next poll re-renders that card.
        from pmtool import db
        slug = b.js("document.querySelector('#board .card').dataset.slug")
        self.assertTrue(slug)
        conn = db.connect(b.db_path)
        try:
            db.update_task(conn, "demo", slug, title="Logo poll check")
        finally:
            conn.close()
        b.wait("document.querySelector('#board').textContent.includes('Logo poll check')", timeout=10)
        time.sleep(2.5)  # and one more quiet poll
        self.assertEqual(b.js("window.__logoStarts"), 2)
        self.assertEqual(self.anims(), [])


if __name__ == "__main__":
    unittest.main()
