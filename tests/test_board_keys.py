"""Moving cards without dragging (static/keys.js): the markup, CSS and script
pieces the headless-Chrome checks rely on, pinned so they don't regress."""
import re
import unittest

from tests.test_board_lanes import decl, read


class TestKeysMarkup(unittest.TestCase):
    def setUp(self):
        self.html = read("index.html")

    def test_menu_announcer_and_dialog_sit_after_main(self):
        tail = self.html[self.html.index("</main>"):]
        self.assertIn('<div class="move-menu" id="move-menu" role="menu" hidden></div>', tail)
        self.assertIn('<dialog id="shortcuts" aria-labelledby="shortcuts-title">', tail)
        # role="status" is an implicit polite live region; the page keeps one
        # explicit aria-live (the sprint count, test_server_static).
        self.assertIn('<div class="sr-only" id="announcer" role="status"></div>', tail)
        self.assertLess(tail.index('id="announcer"'), tail.index('<script type="module"'))

    def test_shortcuts_dialog_lists_every_shortcut(self):
        dialog = self.html[self.html.index('<dialog id="shortcuts"'):]
        dialog = dialog[:dialog.index("</dialog>")]
        keys = set(re.findall(r"<kbd>([^<]+)</kbd>", dialog))
        # filter.js's `/` and Esc, keys.js's `?`, arrows, Shift, Enter/Space,
        # and the menu's Home/End.
        for k in ("/", "Esc", "?", "&uarr;", "&darr;", "&larr;", "&rarr;",
                  "Shift", "Enter", "Space", "Home", "End"):
            self.assertIn(k, keys)
        # The search box advertises the same key.
        self.assertIn('aria-keyshortcuts="/"', self.html)


class TestKeysScript(unittest.TestCase):
    def setUp(self):
        self.js = read("keys.js")
        self.board = read("board.js")

    def test_cards_get_a_move_button_and_are_not_buttons(self):
        self.assertIn('import { moveButton } from "/keys.js";', self.board)
        self.assertIn("meta.append(moveButton(t));", self.board)
        # A role="button" card would hide the nested Move button.
        self.assertNotIn('c.setAttribute("role", "button")', self.board)
        self.assertIn('el("button", "move", "Move")', self.js)
        for attr in ('"aria-haspopup", "menu"', '"aria-expanded"',
                     '"aria-label", "Move " + name(t)'):
            self.assertIn(attr, self.js)
        # The click must not reach the card, which opens the sheet.
        self.assertIn("e.stopPropagation();", self.js)

    def test_moves_go_through_edit(self):
        self.assertIn('import { edit } from "/detail.js";', self.js)
        self.assertIn("edit(id, { status: status })", self.js)
        self.assertNotIn("api(", self.js)

    def test_does_not_take_filter_keys(self):
        # filter.js owns `/` and Esc in the search box.
        self.assertNotIn('"/"', self.js)
        self.assertIn('e.key !== "?"', self.js)
        self.assertIn("typing(e.target)", self.js)

    def test_menu_items_and_live_region(self):
        self.assertIn('b.setAttribute("role", "menuitem")', self.js)
        for k in ('"ArrowDown"', '"ArrowUp"', '"Home"', '"End"', '"Escape"'):
            self.assertIn(k, self.js)
        self.assertNotIn("aria-live", self.js)


class TestKeysCss(unittest.TestCase):
    def setUp(self):
        self.css = read("app.css")

    def test_move_target_is_40px_on_phones_and_touch(self):
        m = re.search(r"@media \(max-width: 640px\), \(pointer: coarse\) \{(.*?)\n\}", self.css, re.S)
        self.assertIsNotNone(m)
        body = re.search(r"\.card \.move \{([^}]*)\}", m.group(1)).group(1)
        self.assertEqual(decl(body, "min-height"), "40px")

    def test_menu_is_fixed_above_the_board(self):
        body = re.search(r"(?m)^\.move-menu \{([^}]*)\}", self.css).group(1)
        self.assertEqual(decl(body, "position"), "fixed")


if __name__ == "__main__":
    unittest.main()
