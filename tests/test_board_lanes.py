"""Board lanes at scale: the static rules a browser test would otherwise need.

The behaviour itself (sticky headers, page height, "Show N more", drops into
a collapsed lane) is checked in headless Chrome; these tests pin the CSS and
script pieces it relies on so they don't silently regress."""
import os
import re
import unittest

from pmtool import server
from tests import board_files

STATIC = server.STATIC_DIR


def read(name):
    # index.html as served; "app.css" is every stylesheet (tests/board_files.py).
    return board_files.served(name)


def rule(css, selector):
    """Declarations of the first top-level rule whose selector is exactly
    ``selector``."""
    m = re.search(r"(?m)^\s*" + re.escape(selector) + r"\s*\{([^}]*)\}", css)
    if m is None:
        raise AssertionError("no CSS rule for %r" % selector)
    return m.group(1)


def decl(body, prop):
    m = re.search(r"(?:^|;)\s*" + re.escape(prop) + r"\s*:\s*([^;]+)", body)
    return m.group(1).strip() if m else None


class TestLaneCss(unittest.TestCase):
    def setUp(self):
        self.css = read("app.css")

    def test_lane_titles_stick_inside_a_scrolling_lane(self):
        lane = rule(self.css, ".lane")
        self.assertEqual(decl(lane, "overflow-y"), "auto")
        self.assertIn("var(--top-h", decl(lane, "max-height"))
        head = rule(self.css, ".lane h2")
        self.assertEqual(decl(head, "position"), "sticky")
        self.assertEqual(decl(head, "top"), "0")
        # Opaque, so cards scroll under it, and it follows the drop colour.
        self.assertEqual(decl(head, "background"), "inherit")

    def test_board_is_a_size_container_and_empty_lanes_collapse_on_desktop(self):
        self.assertEqual(decl(rule(self.css, ".board"), "container-type"),
                         "inline-size")
        # Not tied to a wide board: empty lanes collapse at every desktop
        # width (above the phone layout), so the lanes with cards get the
        # room when it is tightest (1024 px, or beside the Activity rail).
        self.assertNotRegex(self.css, r"@container\s*\(min-width:\s*1100px\)")
        m = re.search(r"@media \(min-width: 641px\) \{\n  \.lane\.is-empty \{(.*?)\n\}",
                      self.css, re.S)
        self.assertIsNotNone(m)
        self.assertRegex(m.group(1), r"^[^}]*flex:\s*0 0 \d+px")
        # The collapsed lane keeps its title (name and count) on screen.
        self.assertNotRegex(m.group(1), r"\.lane\.is-empty h2\s*\{[^}]*display:\s*none")

    def test_five_lanes_fit_at_1024_and_beside_the_rail(self):
        # 1024 px window: 992 px board; from 1280 px the 300 px Activity rail
        # leaves 936 px. Five lanes and four 12 px gaps must fit either way.
        board = rule(self.css, ".board")
        self.assertEqual(decl(board, "--lane-min"), "170px")
        self.assertEqual(decl(board, "gap"), "12px")
        self.assertEqual(decl(rule(self.css, ".lane"), "min-width"), "var(--lane-min)")
        self.assertLessEqual(5 * 170 + 4 * 12, 1280 - 32 - 12 - 300)
        self.assertIn("@media (min-width: 1280px) {\n  .board-layout:has(> .activity:not([hidden]))"
                      " { display: grid; grid-template-columns: minmax(0, 1fr) 300px; gap: 12px;",
                      self.css)

    def test_titles_wrap_between_words_in_narrow_lanes(self):
        # break-word, not anywhere: anywhere lets a squeezed title wrap
        # letter by letter. The button's max-width lets break-word apply.
        self.assertEqual(decl(rule(self.css, ".card h3"), "overflow-wrap"), "break-word")
        title = rule(self.css, ".card-title")
        self.assertEqual(decl(title, "overflow-wrap"), "break-word")
        self.assertEqual(decl(title, "max-width"), "100%")
        self.assertNotIn("anywhere", rule(self.css, ".card h3"))
        # Each lane is a named size container; in a narrow one the title
        # takes a full line under the priority and badges.
        self.assertEqual(decl(rule(self.css, ".lane"), "container"), "lane / inline-size")
        m = re.search(r"@container lane \(max-width: [\d.]+px\) \{\n  \.card h3 \{ flex-basis: 100%; \}\n\}",
                      self.css)
        self.assertIsNotNone(m)

    def test_meta_text_is_at_least_12px(self):
        size = decl(rule(self.css, ".meta"), "font-size")
        # A token since the theme mechanism: 12 px, and no theme may go under 12.
        self.assertEqual(size, "var(--text-xs)")
        self.assertIn("--text-xs: 12px;", self.css)
        from pmtool import themes
        self.assertGreaterEqual(themes.SIZE_TOKENS["text-xs"][0], 12)

    def test_notes_clamp_to_two_lines(self):
        note = rule(self.css, ".card p.note")
        self.assertEqual(decl(note, "-webkit-line-clamp"), "2")
        self.assertEqual(decl(note, "line-clamp"), "2")

    def test_blocked_dependency_is_red(self):
        self.assertIn("var(--blocked)", rule(self.css, ".meta .waits.blocked"))


class TestLaneScript(unittest.TestCase):
    def setUp(self):
        self.js = read("board.js")

    def test_done_lane_shows_ten_with_a_real_button(self):
        self.assertRegex(self.js, r"DONE_SHOWN = 10\b")
        self.assertIn('el("button", "lane-more"', self.js)
        self.assertIn('"Show " + hidden + " more"', self.js)
        self.assertIn('key === "done" ? byUpdatedDesc', self.js)

    def test_expansion_uses_session_storage_guarded(self):
        for m in re.finditer(r"sessionStorage\.\w+\(", self.js):
            line = self.js[self.js.rfind("\n", 0, m.start()):m.start()]
            self.assertIn("try", line)

    def test_card_meta_rules(self):
        self.assertIn('t.branch !== "pm/" + t.slug', self.js)
        self.assertIn('"waits on "', self.js)
        self.assertNotIn('"after "', self.js)
        # One squad chip, not two.
        self.assertEqual(self.js.count('"squad-tag"'), 1)

    def test_lane_scroll_survives_a_rerender(self):
        # The lane nodes are kept across renders (so is their scrollTop);
        # only their children are reconciled.
        self.assertIn("if (shells[key]) return shells[key];", self.js)
        self.assertIn("syncChildren(L.lane, want)", self.js)
        self.assertNotIn("boardEl.replaceChildren", self.js)


if __name__ == "__main__":
    unittest.main()
