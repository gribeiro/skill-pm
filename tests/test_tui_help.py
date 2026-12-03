"""The key bar and the keys page agree with what each screen handles.

Each screen draws both from one key table. For every screen, in every
state below and at three widths: every key the key bar shows is handled;
outside a prompt or a text box, every key the screen handles is listed on
the keys page (its own section or "Everywhere") and so is every key its
bar shows; and every key the keys page lists is handled in one of the
screen's states.
"""

from dataclasses import replace
import string
import unittest

from pmtool import roadmap, tui_ask, tui_board, tui_frame, tui_keys, tui_model, tui_render
from pmtool import tui_roadmap
from pmtool.tui_model import State, handle_key
from pmtool.tui_render import render
from tests.tui_demo import DemoStore, board_with_draft


NAMED = ("up", "down", "left", "right", "home", "end", "pgup", "pgdn", "insert",
         "delete", "backspace", "enter", "esc", "tab", "shift+tab", "shift+left",
         "shift+right", "f1", "f5", "f12", *(f"ctrl+{c}" for c in string.ascii_lowercase))
UNIVERSE = (*string.printable.strip(), " ", *NAMED)

# The Board handles these without listing them. They belong to the task
# sheet's branch (tui-lanes-board-sheet), which owns tui_board.HELP: h and
# l move between lanes (h is "Removed goals" on the Roadmap), j k Home
# End move the selection and Esc clears an answer or closes the detail.
BOARD_UNLISTED = {"h", "l", "j", "k", "home", "end", "esc"}


def bar_keys(entries):
    """The key names a key bar's entries show."""
    out = []
    for key, *_ in entries:
        text = "".join(r.text for r in key) if isinstance(key, tuple) else key
        out.extend(tui_keys.names(text))
    return out


def listed(spec):
    keys = {name for keys, _ in tui_render.everywhere()[1] for name in tui_keys.names(keys)}
    return keys | {name for keys, _ in spec.help for name in tui_keys.names(keys)}


class TuiKeysAgreeTest(DemoStore, unittest.TestCase):
    def states(self):
        """(screen key, name, state) for every state the screens have."""
        s = self.state
        out = [("b", "lanes", s)]
        board = s.board
        out.append(("b", "answer begun", board_with_draft(
            s, choices=((tui_board._options(tui_board.current(board)[0]["questions"][0])[0]
                         ["label"],),))))
        out.append(("b", "words box", board_with_draft(s, editing=True)))
        out.append(("b", "confirm", board_with_draft(s, confirm="Merge it?")))
        out.append(("b", "detail", replace(s, board=replace(board, detail="t05",
                                                            detail_lines=("x",) * 80))))
        out.append(("b", "sprint picker", replace(s, board=replace(board, picker="sprint"))))
        a = replace(s, screen="a")
        a = tui_model.refresh(self.conn, a)
        out.append(("a", "question", a))
        out.append(("a", "typing", handle_key(a, "n")[0]))
        out.append(("a", "other answer", handle_key(a, "o")[0]))
        out.append(("a", "filter", handle_key(a, "/")[0]))
        rows = a.ask.rows
        for request in rows:
            chosen = tui_model.refresh(self.conn, replace(
                a, ask=tui_ask._select(a.ask, request.id)))
            out.append(("a", f"request {request.id}", chosen))
            if tui_ask._can_drop(chosen.ask.detail):
                out.append(("a", "drop prompt", handle_key(chosen, "z")[0]))
        out.append(("a", "thread focus", replace(a, ask=replace(a.ask, focus="thread"))))
        r = tui_model.refresh(self.conn, replace(s, screen="r"))
        out.append(("r", "proposed", r))
        for keys, name in ((("right",), "approved"), (("h",), "removed"),
                           (("tab",) * 4, "dialogue focus"), (("d",), "dialogue"),
                           (("v",), "vision"), (("enter",), "goal sheet"),
                           (("p",), "confirm"), (("m",), "move"), (("f",), "questions"),
                           (("w",), "write box"), (("/",), "filter box"),
                           (("m", "n"), "position box"), (("f", "o"), "other box"),
                           (("e",), "vision box")):
            state = r
            for key in keys:
                state = handle_key(state, key, 80, 24)[0]
            out.append(("r", name, state))
        return out

    def handled(self, state, key, width=80, height=24):
        """True when the key does something here: the screen takes it, or
        the shell does something with it."""
        spec = tui_model.screen_for(state)
        if spec.handle_key(state, key, width, height) is not None:
            return True
        return handle_key(state, key, width, height) != (state, ())

    def test_every_bar_key_is_handled_and_the_bar_is_on_the_keys_page(self):
        for screen, name, state in self.states():
            spec = tui_model.screen_for(state)
            self.assertEqual(spec.key, screen, name)
            modal = spec.modal(state)
            for width in (60, 80, 160):
                bar = list(spec.key_bar(state, width))
                with self.subTest(screen=screen, state=name, width=width, bar=bar):
                    for key in bar_keys(bar):
                        self.assertTrue(self.handled(state, key, width, 45), key)
                        if not modal:
                            self.assertIn(key, listed(spec) | BOARD_UNLISTED
                                          if screen == "b" else listed(spec))

    def test_every_key_handled_outside_a_prompt_is_listed(self):
        seen = set()
        for screen, name, state in self.states():
            spec = tui_model.screen_for(state)
            if spec.modal(state):
                continue
            seen.add(screen)
            allowed = listed(spec) | (BOARD_UNLISTED if screen == "b" else set())
            for width, height in ((80, 24), (160, 45)):
                for key in UNIVERSE:
                    if spec.handle_key(state, key, width, height) is None:
                        continue
                    with self.subTest(screen=screen, state=name, key=key, width=width):
                        self.assertIn(key, allowed)
        self.assertEqual(seen, {"b", "a", "r"})

    def test_every_key_on_the_keys_page_is_handled_somewhere(self):
        states = self.states()
        everywhere = [name for keys, _ in tui_render.everywhere()[1]
                      for name in tui_keys.names(keys)]
        for spec in tui_model.SCREENS:
            mine = [state for screen, _, state in states if screen == spec.key]
            for keys, words in spec.help:
                for key in tui_keys.names(keys):
                    with self.subTest(screen=spec.key, entry=keys, key=key):
                        self.assertTrue(any(self.handled(state, key, width, 45)
                                            for state in mine for width in (80, 160)))
            for key in everywhere:
                if key == spec.key:
                    continue  # the screen's own key: it is already there
                with self.subTest(screen=spec.key, everywhere=key):
                    self.assertTrue(self.handled(mine[0], key))

    def test_ask_and_roadmap_draw_bar_and_page_from_one_table(self):
        for module in (tui_ask, tui_roadmap):
            self.assertEqual(module.SCREEN.help, tui_frame.help_rows(module.KEYS))
            for key in module.KEYS.values():
                tui_keys.names(key.keys)  # every entry names real keys
        with self.assertRaises(KeyError):
            tui_frame.bar_entry(tui_ask.KEYS, "F9")
        with self.assertRaises(ValueError):
            tui_frame.key_table(tui_frame.Key("n"), tui_frame.Key("n"))


class TuiSharedKeysTest(DemoStore, unittest.TestCase):
    def test_n_opens_ask_the_pm_from_every_screen_with_the_kept_draft(self):
        for screen in ("b", "a", "r"):
            with self.subTest(screen=screen):
                state = handle_key(replace(self.state, screen=screen), "n")[0]
                self.assertEqual(state.screen, "a")
                self.assertTrue(tui_model.screen_for(state).modal(state))
                self.assertEqual(state.ask.draft, tui_keys.Draft())
        self.press("r", "n", *"Keep me", "esc", "b", "n")
        self.assertEqual((self.state.screen, self.state.ask.draft.text), ("a", "Keep me"))
        self.assertEqual(tui_render.everywhere()[1][1], ("n", "Ask the PM"))
        # Inside a text box n is a letter.
        self.press("esc", "r", "w", "n")
        self.assertEqual((self.state.screen, self.state.roadmap.draft), ("r", "n"))

    def test_badges_are_current_on_every_screen(self):
        def tabs(state):
            return [spec.badge(state) for spec in tui_model.SCREENS]

        first = tabs(self.state)
        self.assertTrue(all(first), first)
        for screen in "bar":
            self.press(screen)
            self.assertEqual(tabs(self.state), first, screen)
        self.press("b")
        roadmap.add_item(self.conn, "demo", "One more idea")
        self.press("right")
        self.assertEqual(tabs(self.state)[2], first[2] + 1)
        top = "".join(r.text for r in render(self.state, 80, 24, False)[0])
        self.assertIn(f"Roadmap {first[2] + 1}", top)


class TuiKeysPageTest(DemoStore, unittest.TestCase):
    def page(self, width, height):
        return ["".join(r.text for r in value).rstrip()
                for value in render(self.state, width, height, False)]

    def test_page_at_80x24_and_160x45_as_the_mockup_draws_it(self):
        self.press("?")
        narrow = self.page(80, 24)
        self.assertEqual(narrow[0][-4:], "Keys")
        self.assertEqual(narrow[1], " Keys · press a key to try it, Esc to go back")
        self.assertEqual(narrow[3:8], ["   Everywhere", "     b a r   Switch screen",
                                       "     n       Ask the PM", "     ?       These keys",
                                       "     q       Quit"])
        self.assertEqual(narrow[9], "   Board")
        board = len(tui_board.SCREEN.help)
        self.assertEqual(narrow[11 + board], "   Ask the PM and Roadmap: ↓ scroll for more")
        self.assertEqual(narrow[-1], " ↑↓ Scroll  Esc Back  q Quit")
        wide = self.page(160, 45)
        self.assertTrue(wide[3].startswith("   Everywhere" + " " * 30 + "Board" + " " * 35
                                           + "Ask the PM" + " " * 30 + "Roadmap"))
        self.assertIn("   Every compose box: Enter sends, Ctrl+O starts a new line, "
                      "Esc leaves and keeps the draft.", wide)
        self.assertEqual(wide[-1], " Esc Back  q Quit")

    def test_page_scrolls_a_section_at_a_time_and_cuts_a_tall_one(self):
        # The Roadmap's section does not fit below Everywhere at 80x24.
        self.press("r", "?")
        first = self.page(80, 24)
        self.assertEqual(first[9], "   Roadmap, Board and Ask the PM: ↓ scroll for more")
        self.press("down")
        roadmap_page = self.page(80, 24)
        self.assertEqual(roadmap_page[3], "   Roadmap")
        self.assertEqual(roadmap_page[4:4 + len(tui_roadmap.HELP)],
                         [f"     {keys:<8}{words}" if len(keys) < 8 else
                          f"     {keys} {words}" for keys, words in tui_roadmap.HELP])
        self.press("down")
        later = self.page(80, 24)
        self.assertEqual(later[3], "   Board")
        self.press("up", "up")
        self.assertEqual(self.page(80, 24), first)
        self.press("up")
        self.assertEqual(self.state.help_offset, 0)
        # At 39x10 a section is taller than the page: it is cut, then paged.
        small = self.page(39, 10)
        self.assertIn("↓ scroll for more", small[-2])
        for _ in range(30):
            self.press("down", width=39, height=10)
        self.assertIn("Writes that cannot", "\n".join(self.page(39, 10)))
        offset = self.state.help_offset
        self.press("down", width=39, height=10)
        self.assertEqual(self.state.help_offset, offset)  # nothing more below

    def test_a_key_tried_on_the_page_closes_it_and_acts(self):
        self.press("?")
        self.press("r", run=False)
        self.assertEqual((self.state.help_open, self.state.screen), (False, "r"))
        self.press("?", "esc")
        self.assertFalse(self.state.help_open)
        self.press("?", "?")
        self.assertFalse(self.state.help_open)
        self.press("?")
        self.assertEqual(handle_key(self.state, "q")[1], ("quit",))
        self.press("n")
        self.assertEqual((self.state.help_open, self.state.screen), (False, "a"))


if __name__ == "__main__":
    unittest.main()
