"""Moving cards without dragging (static/keys.js): the markup, CSS and script
pieces the headless-Chrome checks rely on, pinned so they don't regress."""
import re
import unittest

from tests.test_board_lanes import decl, read, rule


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
        self.assertIn("meta.append(dragHandle(t, c), moveButton(t));", self.board)
        # A role="button" card would hide the nested Move button; the card is
        # a plain <article> with no role, tab stop or overriding label.
        self.assertNotIn('c.setAttribute("role"', self.board)
        self.assertNotIn("c.tabIndex", self.board)
        self.assertNotIn('c.setAttribute("aria-label"', self.board)
        self.assertIn('el("button", "move", "Move")', self.js)
        for attr in ('"aria-haspopup", "menu"', '"aria-expanded"',
                     '"aria-label", "Move " + name(t)'):
            self.assertIn(attr, self.js)
        # The click must not reach the card, which opens the sheet.
        self.assertIn("e.stopPropagation();", self.js)

    def test_card_title_is_a_button_inside_the_heading(self):
        self.assertIn('var c = el("article", "card");', self.board)
        self.assertIn('var title = el("button", "card-title", t.title || "Untitled task");', self.board)
        self.assertIn('var h3 = el("h3", null);\n  h3.append(title);', self.board)
        # Its name is the title; the rest of the old label is its description.
        self.assertIn('title.setAttribute("aria-describedby", "card-d" + n);', self.board)
        self.assertIn("desc.hidden = true;", self.board)
        self.assertIn('c.setAttribute("aria-labelledby", title.id);', self.board)
        # Dragged by its grip (drag.js), so its text selects; a click anywhere
        # but another control (or the grip, or the end of a selection) opens it.
        self.assertNotIn("c.draggable = true;", self.board)
        self.assertIn("if (ctl && ctl !== title) return;", self.board)
        self.assertIn("if (selecting(c, e)) return;", self.board)

    def test_roving_tabindex(self):
        # board.js renders every title and Move button at -1; keys.js puts
        # one card's pair at 0 after every render and on focus.
        self.assertIn("title.tabIndex = -1;", self.board)
        self.assertIn("b.tabIndex = -1;", self.js)
        self.assertIn("function applyRoving()", self.js)
        self.assertRegex(self.js, r"function afterRender\(\) \{\n  applyRoving\(\);")
        self.assertIn('lane.querySelectorAll(".card-title")', self.js)
        self.assertIn("'.card-title[data-id=\"'", self.js)

    def test_lanes_are_regions_named_by_their_heading(self):
        self.assertIn('lane.setAttribute("role", "region");', self.board)
        self.assertIn('lane.setAttribute("aria-labelledby", h.id);', self.board)
        self.assertIn("lane.tabIndex = -1;", self.board)
        self.assertNotIn('lane.setAttribute("aria-label"', self.board)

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


class TestSkipLink(unittest.TestCase):
    def test_skip_link_is_the_first_focusable_element(self):
        html = read("index.html")
        body = html[html.index("<body>") + len("<body>"):]
        first = re.search(r"<(a|button|input|select|textarea)\b[^>]*>", body)
        self.assertEqual(first.group(0), '<a class="skip-link" href="#board" id="skip-board">')
        self.assertIn('id="skip-board">Skip to In progress</a>', html)
        js = read("keys.js")
        self.assertIn('$("skip-board").addEventListener("click", skipToDoing);', js)
        self.assertIn('.lane[data-status="in_progress"]', js)
        self.assertIn("(t || lane).focus();", js)

    def test_skip_link_is_hidden_until_focused(self):
        css = read("app.css")
        self.assertIn("transform: translateY(-200%)", rule(css, ".skip-link"))
        self.assertEqual(decl(rule(css, ".skip-link:focus"), "transform"), "none")


class TestKeysCss(unittest.TestCase):
    def setUp(self):
        self.css = read("app.css")

    def test_move_target_is_44px_on_phones_and_touch(self):
        m = re.search(r"@media \(max-width: 640px\), \(pointer: coarse\) \{(.*?)\n\}", self.css, re.S)
        self.assertIsNotNone(m)
        body = re.search(r"\.card \.move \{([^}]*)\}", m.group(1)).group(1)
        self.assertEqual(decl(body, "min-height"), "44px")  # qa-bug-phone-move-button-40px

    def test_small_controls_are_44px_on_phones_and_touch(self):
        blocks = re.findall(r"@media \(max-width: 640px\), \(pointer: coarse\) \{(.*?)\n\}", self.css, re.S)
        body = [m.group(1) for m in (re.search(r"button\.icon, #notice-close, \.chip \{([^}]*)\}", b)
                                     for b in blocks) if m][0]
        # After the base rules it overrides (same specificity: last one wins).
        self.assertGreater(self.css.index("button.icon, #notice-close, .chip {"),
                           self.css.index("button.icon {"))
        self.assertEqual(decl(body, "min-width"), "44px")
        self.assertEqual(decl(body, "min-height"), "44px")
        for sel in ("button.icon", "#notice-close", ".chip"):
            with self.subTest(selector=sel):
                self.assertEqual(decl(rule(self.css, sel), "min-height"), "24px")

    def test_menu_is_fixed_above_the_board(self):
        body = re.search(r"(?m)^\.move-menu \{([^}]*)\}", self.css).group(1)
        self.assertEqual(decl(body, "position"), "fixed")


if __name__ == "__main__":
    unittest.main()
