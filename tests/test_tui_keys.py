"""One key decoder, one text-box rule, and how a screen plugs in."""

from contextlib import closing
from dataclasses import replace
import os
import unittest
from unittest import mock

from pmtool import db, requests_store, tui_ask, tui_board, tui_frame, tui_keys
from pmtool import tui_model, tui_roadmap
from pmtool.tui_keys import Draft, Paste, box_key
from pmtool.tui_model import State, handle_key
from pmtool.tui_render import render
from tests import test_tui_shell as shell

try:
    import curses
    from pmtool import tui_terminal
except ImportError:
    curses = None


def text(rows):
    return ["".join(r.text for r in value) for value in rows]


class TuiKeyNamesTest(unittest.TestCase):
    def test_raw_characters_get_names_and_the_rest_stays(self):
        for raw, name in (("\n", "enter"), ("\r", "enter"), ("\x1b", "esc"),
                          ("\t", "tab"), ("\x7f", "backspace"), ("\b", "backspace"),
                          ("\x0f", "ctrl+o"), ("\x07", "ctrl+g"), ("\x02", "ctrl+b"),
                          ("\x15", "ctrl+u"), ("\x00", "ctrl+space")):
            self.assertEqual(tui_keys.name(raw), name)
        for same in ("q", "<", "界", "up", "ctrl+o", Paste("x"), 410):
            self.assertEqual(tui_keys.name(same), same)

    def test_the_text_box_rule(self):
        draft = Draft("one", 3)
        self.assertEqual(box_key(draft, "enter"), (draft, "send"))
        self.assertEqual(box_key(draft, "esc"), (draft, "close"))
        self.assertEqual(box_key(draft, "ctrl+o")[0].text, "one\n")
        self.assertEqual(box_key(draft, "ctrl+o", multiline=False)[0], draft)
        self.assertEqual(box_key(draft, Paste("a\r\nb"))[0], Draft("onea\nb", 6))
        self.assertEqual(box_key(draft, Paste("a\nb"), multiline=False)[0].text, "onea b")
        self.assertEqual(box_key(draft, Paste("\x1b[2Jx\x07"))[0].text, "one[2Jx")
        self.assertEqual(box_key(draft, "ctrl+u"), (Draft(), ""))
        self.assertEqual(box_key(draft, "backspace")[0], Draft("on", 2))
        self.assertEqual(box_key(draft, "left")[0].cursor, 2)
        self.assertEqual(box_key(draft, "x", limit=3)[0], draft)
        self.assertEqual(box_key(draft, Paste("abc"), limit=5)[0].text, "oneab")
        self.assertEqual(box_key(draft, "f5"), (draft, ""))
        self.assertIs(tui_ask.Draft, Draft)
        self.assertIs(tui_ask.Paste, Paste)

    def test_a_paste_is_never_a_shortcut(self):
        for screen in ("b", "a", "r"):
            state = State("demo", screen=screen)
            self.assertEqual(handle_key(state, Paste("q")), (state, ()))
        self.assertEqual(handle_key(State("demo"), "q")[1], ("quit",))

    def test_roadmap_write_box_keeps_its_draft_and_pastes_lines(self):
        view = {"items": [], "messages": [], "questions": None, "vision": "",
                "pm_order": None,
                "run": {"state": "idle", "queued": False, "error": ""}}
        state = State("demo", screen="r", roadmap=tui_roadmap.Screen(0, view, {}))
        for key in ("w", "h", "i", Paste("two\nlines"), "ctrl+o", "x", "esc"):
            state, actions = handle_key(state, key)
            self.assertEqual(actions, ())
        self.assertEqual((state.roadmap.mode, state.roadmap.kept), ("goals", "hitwo\nlines\nx"))
        state, _ = handle_key(state, "w")
        self.assertEqual(state.roadmap.draft, "hitwo\nlines\nx")
        state, _ = handle_key(state, "ctrl+u")
        self.assertEqual(state.roadmap.draft, "")


@unittest.skipUnless(curses is not None, "requires curses")
class TuiDecoderTest(unittest.TestCase):
    class Window:
        def __init__(self, keys):
            self.keys = list(keys)

        def get_wch(self):
            if not self.keys:
                raise curses.error("no input")
            return self.keys.pop(0)

        def timeout(self, _):
            pass

        def keypad(self, _):
            pass

    def read(self, keys):
        return tui_terminal.read_key(self.Window(keys))

    def test_curses_codes_and_characters_get_names(self):
        for code, name in ((curses.KEY_UP, "up"), (curses.KEY_LEFT, "left"),
                           (curses.KEY_BTAB, "shift+tab"), (curses.KEY_DC, "delete"),
                           (curses.KEY_ENTER, "enter"), (curses.KEY_RESIZE, "resize"),
                           (curses.KEY_F5, "f5"), ("\x0f", "ctrl+o"), ("\r", "enter"),
                           ("q", "q"), ("界", "界")):
            self.assertEqual(self.read([code]), name)
        self.assertTrue(self.read([curses.KEY_F0 + 40]).startswith("key:"))

    def test_bracketed_paste_and_a_lone_escape(self):
        self.assertEqual(self.read("\x1b[200~ab\nq\x1b[2~\x1b[201~"), Paste("ab\nq\x1b[2~"))
        self.assertEqual(self.read("\x1b[200~unfinished"), Paste(""))
        self.assertEqual(self.read(["\x1b"]), "esc")
        with mock.patch.object(tui_terminal.curses, "unget_wch") as unget:
            self.assertEqual(self.read(["\x1b", "x"]), "esc")
        unget.assert_called_once_with("x")
        with mock.patch.object(tui_terminal, "MAX_BODY", 3):
            self.assertEqual(self.read("\x1b[200~abcd\x1b[201~"), Paste(None))

    def test_palette_without_colour_keeps_attributes(self):
        palette = tui_terminal.Palette(False)
        self.assertEqual(palette.attr("you bold reverse"), curses.A_BOLD | curses.A_REVERSE)
        self.assertEqual(palette.attr("plain"), 0)


class TuiScreenPlugTest(unittest.TestCase):
    def plugged(self, **changes):
        board = replace(
            tui_board.SCREEN,
            render=lambda state, width, height, theme: [tui_frame.fit("Body", width)],
            key_bar=lambda state, width: [("←→", "Lane"), ("Enter", "Open")],
            render_sheet=lambda state, width, height, theme: tui_frame.box(
                width, height, ["Sheet"], title="Task", double=True),
            help=(("←→", "Lane"),), **changes)
        ask = replace(tui_ask.SCREEN, badge=lambda state: 1, help=(("n", "New request"),))
        return mock.patch.object(tui_model, "SCREENS", (board, ask, tui_roadmap.SCREEN))

    def test_every_screen_registers_the_same_shape(self):
        self.assertEqual([s.key for s in tui_model.SCREENS], ["b", "a", "r"])
        for spec in tui_model.SCREENS:
            self.assertIsInstance(spec, tui_frame.Screen)
            state = State("demo", screen=spec.key)
            result = spec.handle_key(state, "f12", 80, 24)
            self.assertTrue(result is None or result[0] is state)

    def test_a_screen_gets_the_tab_bar_key_bar_and_its_sheet(self):
        with self.plugged():
            for width, height in ((80, 24), (160, 45), (60, 20), (39, 10)):
                for theme in (True, False, tui_frame.Theme(False, True)):
                    rows = render(State("demo"), width, height, theme)
                    self.assertEqual([sum(r.width for r in v) for v in rows],
                                     [width] * (height - 1) + [width - 1])
            lines = text(render(State("demo"), 80, 24, True))
            self.assertTrue(lines[0].startswith(" SkillPM  ▌Board▐   Ask the PM 1    Roadmap  "))
            self.assertTrue(lines[0].endswith("  demo "))
            self.assertEqual(lines[1].rstrip(), "Body")
            self.assertEqual(lines[-1].strip(), "←→ Lane  Enter Open  ? Keys")
            sheet = State("demo", sheet=tui_frame.Sheet("b", "task", "t1"))
            rows = render(sheet, 80, 24, True)
            self.assertTrue(text(rows)[1].startswith("Bo╔═ Task ═"))
            self.assertIn("dim", rows[1][0].style)
            elsewhere = State("demo", sheet=tui_frame.Sheet("a", "task"))
            self.assertNotIn("Task", text(render(elsewhere, 80, 24, True))[1])

    def test_keys_page_and_a_key_to_try(self):
        with self.plugged():
            state, _ = handle_key(State("demo"), "?")
            lines = text(render(state, 80, 24, False))
            self.assertEqual(lines[0].rstrip()[-4:], "Keys")
            body = "\n".join(line.rstrip() for line in lines)
            self.assertLess(body.index("Everywhere"), body.index("   Board"))
            self.assertLess(body.index("\n   Board"), body.index("\n   Ask the PM"))
            self.assertIn("     ←→      Lane", body)
            self.assertIn("     b a r   Switch screen", body)
            self.assertIn("     n       Ask the PM", body)  # shared by Ask the PM
            tried, _ = handle_key(state, "x")
            self.assertFalse(tried.help_open)
            self.assertEqual(handle_key(state, "esc")[0].help_open, False)
            self.assertEqual(handle_key(state, "q")[1], ("quit",))

    def test_modal_screen_hides_the_help_key_and_too_small(self):
        with self.plugged(modal=lambda state: True):
            lines = text(render(State("demo"), 80, 24, False))
            self.assertEqual(lines[-1].strip(), "←→ Lane  Enter Open")
            self.assertEqual([l.rstrip() for l in text(render(State("demo"), 38, 10, False))],
                             ["Window too small"] + [""] * 8 + ["Esc Back"])


@unittest.skipUnless(shell.curses is not None, "requires curses and a Unix pty")
class TuiKeysPtyTest(unittest.TestCase):
    def test_screens_text_box_paste_and_quit_in_colour_and_without(self):
        # 8 colours (TERM=xterm) draw P1 in the terminal's yellow;
        # tests/test_tui_shell.py covers 256 colours and true colour.
        for env in ({"TERM": "xterm"}, {"NO_COLOR": ""}):
            with self.subTest(env=env):
                terminal = shell.TuiPtyTest()
                terminal.setUp()
                self.addCleanup(terminal.doCleanups)
                with terminal.session(**env) as (child, master, _):
                    out = terminal.read_until(master, b"Board")
                    self.assertEqual(b"\x1b[33m" in out, "NO_COLOR" not in env)  # P1
                    # Pasted text on the Board is not read as keys: q stays.
                    os.write(master, b"\x1b[200~q?\x1b[201~a")
                    terminal.read_until(master, b"Request preview")
                    os.write(master, b"r")
                    terminal.read_until(master, b"Goal preview")
                    os.write(master, b"b")
                    terminal.read_until(master, b"Backlog")
                    os.write(master, b"an")
                    terminal.read_until(master, b"Enter Send")
                    os.write(master, b"hi \x1b[200~two\nlines\x1b[201~\x0fx")
                    terminal.read_until(master, "x│".encode())
                    os.write(master, b"\x1b")
                    terminal.read_until(master, b"Draft kept.")
                    os.write(master, b"n!\r")
                    terminal.read_until(master, b"Request #2 sent.")
                    with closing(db.connect(terminal.path)) as conn:
                        body = requests_store.get_request(conn, "demo", 2)["body"]
                    self.assertEqual(body, "hi two\nlines\nx!")
                    os.write(master, b"q")
                    self.assertEqual(terminal.wait_for_exit(child, master), 0)


if __name__ == "__main__":
    unittest.main()
