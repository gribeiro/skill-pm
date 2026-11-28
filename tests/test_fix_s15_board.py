"""Board fixes from QA's Sprint 15 pass (fix-s15-board, docs/qa/sprint-15.md):

- the sprint health badge's colours (On track, At risk, Off track) tell
  apart by CIEDE2000 15 in every theme and mode, checked by
  scripts/contrast_check.py's DISTINCT, and the badge never rests on colour
  alone (a shape and a word for every state);
- docs/design/direction.md calls the header's System / Light / Dark group
  the mode switch (it was named after the theme);
- the theme gallery's Esc ends a hover preview wherever focus is;
- the command menu: a click on "Show requests to the PM" opens the panel
  (it was closed again by the same click), and "Go to Board" is offered
  on every page that is not the board (Settings, Inbox, Insights, Triage).

The Chrome checks need PM_BROWSER_TESTS=1.
"""

import pathlib
import re
import sys
import time
import unittest

from tests import board_files
from tests.test_board_leftovers_3 import BROWSER, Browser

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import contrast_check as cc  # noqa: E402

HEALTH_NOTE = "sprint health: on track, at risk, off track"


class HealthColours(unittest.TestCase):

    def test_distinct_has_the_health_group_the_badge_uses(self):
        groups = {note: names for names, note in cc.DISTINCT}
        self.assertIn(HEALTH_NOTE, groups)
        css = board_files.css()
        used = tuple(re.search(r'\.su-badge\[data-health="%s"\]\s*\{\s*color:\s*var\(--([\w-]+)\)' % h, css).group(1)
                     for h in ("on-track", "at-risk", "off-track"))
        self.assertEqual(groups[HEALTH_NOTE], used)

    def test_every_theme_tells_the_health_states_apart_in_both_modes(self):
        rows, _ = cc.check_themes(cc.page_css())
        health = [r for r in rows if r[7] == HEALTH_NOTE]
        # 3 pairs x 2 modes x (the default + every theme file).
        from pmtool import themes
        self.assertEqual(len(health), 6 * (1 + len(themes.theme_ids())))
        self.assertEqual([cc.fmt(r) for r in health if not r[6]], [])
        self.assertTrue(all(r[4] >= cc.MIN_DELTA_E for r in health))

    def test_gruvbox_on_track_and_at_risk_differ(self):
        rows, _ = cc.check_themes(cc.page_css(), ["gruvbox", "gloaming"])
        low = {(r[0], r[1]): r[4] for r in rows if r[7] == HEALTH_NOTE and {r[2], r[3]} == {"accent", "p1"}}
        self.assertEqual(len(low), 4)
        self.assertTrue(all(v >= 15 for v in low.values()), low)

    def test_each_health_state_has_a_shape_and_a_word(self):
        js = (ROOT / "pmtool" / "static" / "sprint-updates.js").read_text(encoding="utf-8")
        states = re.findall(r'\["([a-z-]+)", "([A-Za-z ]+)"\]', js.split("export var HEALTH = ", 1)[1].split(";", 1)[0])
        self.assertEqual([s for s, _ in states], ["on-track", "at-risk", "off-track"])
        shapes = js.split("var SHAPE = ", 1)[1].split(";", 1)[0]
        kinds = dict(re.findall(r'"([a-z-]+)": \["(\w+)"', shapes))
        self.assertEqual(sorted(kinds), sorted(s for s, _ in states))
        self.assertEqual(len(set(kinds.values())), 3, "one shape per state")
        # badge() puts the word next to the shape.
        badge = js.split("function badge(health)", 1)[1].split("\n}\n", 1)[0]
        self.assertIn("b.append(svg, el(\"span\", null, LABEL[health] || health))", badge)


class ModeWording(unittest.TestCase):

    def test_direction_md_says_mode_switch(self):
        text = (ROOT / "docs" / "design" / "direction.md").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"(?i)\btheme\s+(?:switch|toggle)\b", text))
        self.assertGreaterEqual(len(re.findall(r"\bmode switch\b", text)), 8)

    def test_theme_js_top_comment(self):
        head = (ROOT / "pmtool" / "static" / "theme.js").read_text(encoding="utf-8").split("(function", 1)[0]
        self.assertIn("System / Light / Dark mode switch", head)
        self.assertNotRegex(head, r"(?i)theme switch")


def card(tid):
    return '.tg-card[data-theme-id="%s"]' % tid


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class InChrome(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=8)
        cls.b.size(1440, 900)

    def ctrl_k(self, text):
        b = self.b
        time.sleep(0.3)   # let the last close settle (conv-chrome-real-key-events)
        for t in ("keyDown", "keyUp"):
            b.cdp.call("Input.dispatchKeyEvent", type=t, key="k", code="KeyK", windowsVirtualKeyCode=75, modifiers=2)
        b.wait("document.getElementById('cmdk').open")
        if text:
            b.cdp.call("Input.insertText", text=text)
        time.sleep(0.4)
        return b.js("[...document.querySelectorAll('#cmdk .cmdk-item')].map(n => "
                    "[n.querySelector('.cmdk-label').textContent, n.getAttribute('aria-selected')])")

    def hover(self, tid):
        """Rest the mouse on a theme's card (scrolled into view first)."""
        b = self.b
        b.js("document.querySelector(%r).scrollIntoView({block: 'center'}), 1" % card(tid))
        x, y = b.center(card(tid))
        b.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x - 10, y=y - 10)
        b.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        b.wait("document.documentElement.getAttribute('data-theme-name') === %r" % tid)
        return x, y

    def close_menu(self):
        b = self.b
        if b.js("document.getElementById('cmdk').open"):
            b.key("Escape")
            b.wait("!document.getElementById('cmdk').open")

    def test_go_to_board_off_the_board(self):
        b = self.b
        for path in ("/settings/board", "/inbox", "/insights", "/triage"):
            with self.subTest(path):
                b.open(path)
                rows = self.ctrl_k("Go to Board")
                self.assertTrue(rows, path)
                self.assertEqual(rows[0], ["Go to Board", "true"], (path, rows[:3]))
                b.key("Enter")
                b.wait("location.pathname === '/'")
                self.close_menu()
        # On the board itself the row is not offered.
        b.open("/")
        rows = self.ctrl_k("Go to Board")
        self.assertNotIn("Go to Board", [r[0] for r in rows])
        self.close_menu()

    def test_requests_command_by_click(self):
        b = self.b
        b.open("/")
        rows = self.ctrl_k("Show requests to the PM")
        self.assertIn("Show requests to the PM", [r[0] for r in rows])
        b.js("[...document.querySelectorAll('#cmdk .cmdk-item')].find(n => n.querySelector('.cmdk-label').textContent"
             " === 'Show requests to the PM').setAttribute('data-t', '1'), 1")
        b.click(*b.center('#cmdk .cmdk-item[data-t="1"]'))
        time.sleep(0.6)
        shown = b.js("(() => { const p = document.getElementById('requests-panel');"
                     " return !!p && !p.hidden && p.getClientRects().length > 0; })()")
        self.assertTrue(shown, "the Requests panel stays open after a click on the row")
        self.assertTrue(b.js("document.getElementById('requests-panel').contains(document.activeElement)"))
        b.key("Escape")
        b.wait("document.getElementById('requests-panel').hidden")

    def test_escape_ends_a_hover_preview_with_focus_on_the_page(self):
        b = self.b
        b.open("/settings/board")
        b.wait("document.querySelectorAll('.tg-card').length > 5", timeout=10)
        b.js("document.activeElement && document.activeElement.blur(), 1")
        x, y = self.hover("dracula")
        self.assertIn("Esc goes back to", b.js("document.querySelector('.tg-status').textContent"))
        b.key("Escape")
        b.wait("!document.documentElement.hasAttribute('data-theme-name')")
        self.assertEqual(b.js("document.querySelector('.tg-status').textContent"), "")
        self.assertEqual(b.js("document.querySelectorAll('.tg-card[data-trying]').length"), 0)
        # A small move on the same card does not start it again.
        b.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x + 4, y=y + 2)
        time.sleep(0.8)
        self.assertFalse(b.js("document.documentElement.hasAttribute('data-theme-name')"))
        self.assertEqual(b.js("location.pathname"), "/settings/board")
        # Another card tries again.
        self.hover("nord")
        b.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=3, y=3)
        b.wait("!document.documentElement.hasAttribute('data-theme-name')")


if __name__ == "__main__":
    unittest.main()
