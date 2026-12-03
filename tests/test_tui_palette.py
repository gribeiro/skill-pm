"""pm tui's colours: the board palette at the terminal's depth, decided in
one place, readable on a light and a dark terminal, and failing quietly.

tui_frame.decide_depth and decide_background decide; tui_palette maps
the board's tokens to each depth; tui_terminal.Palette makes the curses
calls (here against a fake curses) and puts the colours back on exit.
"""

from dataclasses import replace
import importlib.util
import io
import os
from pathlib import Path
import time
import unittest
from unittest import mock

from pmtool import tui_frame as F, tui_palette as P, tui_model
from pmtool.tui_model import handle_key
from pmtool.tui_render import render
from tests.tui_demo import SIZES, DemoStore, board_with_draft

try:
    import curses
    import pty
    import termios
    from pmtool import tui_terminal
except ImportError:  # Windows
    curses = None

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("contrast_check",
                                               ROOT / "scripts" / "contrast_check.py")
contrast_check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(contrast_check)

TRUE = {"COLORTERM": "truecolor"}


class TuiDepthTest(unittest.TestCase):
    def test_true_colour_needs_colorterm_256_colours_and_changeable_colours(self):
        depth = F.decide_depth
        self.assertEqual(depth(TRUE, True, 256, True), "true")
        self.assertEqual(depth({"COLORTERM": "24bit"}, True, 256, True), "true")
        self.assertEqual(depth(TRUE, True, 256, False), "256")  # curses cannot redefine
        self.assertEqual(depth({}, True, 256, True), "256")  # the terminal did not say
        self.assertEqual(depth({}, True, 88 * 3, False), "256")

    def test_eight_colours_as_before_and_none(self):
        depth = F.decide_depth
        self.assertEqual(depth(TRUE, True, 8, True), "8")  # TERM=xterm
        self.assertEqual(depth({}, True, 16, False), "8")
        self.assertEqual(depth(dict(TRUE, NO_COLOR=""), True, 256, True), "none")
        self.assertEqual(depth(TRUE, False, 256, True), "none")

    def test_asking_for_a_depth_never_goes_above_what_curses_can(self):
        depth = F.decide_depth
        self.assertEqual(depth({"PM_TUI_COLOURS": "8"}, True, 256, True), "8")
        self.assertEqual(depth({"PM_TUI_COLOURS": "none"}, True, 256, True), "none")
        self.assertEqual(depth({"PM_TUI_COLOURS": "true"}, True, 256, False), "256")
        self.assertEqual(depth({"PM_TUI_COLOURS": "truecolor"}, True, 8, True), "8")
        self.assertEqual(depth({"PM_TUI_COLOURS": "silly"}, True, 256, False), "256")

    def test_the_theme_carries_the_depth_and_the_background(self):
        theme = F.decide_theme(TRUE, True, "UTF-8", 256, True, "light")
        self.assertEqual(theme, F.Theme(True, False, "true", "light"))
        self.assertEqual(F.decide_theme({"NO_COLOR": ""}, True, "UTF-8", 256, True, "light"),
                         F.Theme(False, False, "none", "unknown"))
        self.assertEqual(F.decide_theme({}, True, "UTF-8", 8, False, "dark").background,
                         "unknown")  # the basic colours are the terminal's own

    def test_the_background(self):
        bg = F.decide_background
        self.assertEqual(bg({}), "unknown")
        self.assertEqual(bg({"PM_TUI_BACKGROUND": "Light"}, "#000000"), "light")
        self.assertEqual(bg({"COLORFGBG": "15;0"}), "dark")
        self.assertEqual(bg({"COLORFGBG": "0;default;15"}), "light")
        self.assertEqual(bg({"COLORFGBG": "0;7"}), "light")
        self.assertEqual(bg({"COLORFGBG": "default"}, "#fdf6e3"), "light")
        self.assertEqual(bg({}, "#1d1f21"), "dark")
        self.assertEqual(bg({}, "#ffffff"), "light")


class TuiPaletteMappingTest(unittest.TestCase):
    def test_the_maths_is_the_contrast_checks(self):
        for a, b in (("#7a3fb0", "#ffffff"), ("#e2b05a", "#1a1a1a"), ("#5f6a63", "#f3f4f1")):
            self.assertAlmostEqual(P.ratio(a, b), contrast_check.ratio(a, b))
            self.assertAlmostEqual(P.distance(a, b), contrast_check.delta_e(a, b))

    def test_the_hues_are_the_boards_tokens(self):
        board = contrast_check.themes(contrast_check.CSS.read_text(encoding="utf-8"))
        for word, token in P.WORDS.items():
            with self.subTest(word=word):
                self.assertEqual(P.hues("light")[word], board["light"][token])
                self.assertEqual(P.hues("dark")[word], board["dark"][token])
        self.assertEqual(P.WORDS["you"], "you")
        self.assertEqual(P.WORDS["danger"], "blocked")
        self.assertEqual(P.WORDS["focus"], "focus")
        self.assertEqual(P.WORDS["done"], "accent")

    def test_every_style_word_has_a_colour_at_every_depth(self):
        for background in P.BACKGROUNDS:
            for depth in ("true", "256"):
                palette = P.Palette(depth, background)
                for word in F.COLOURS:
                    with self.subTest(word=word, depth=depth, background=background):
                        self.assertIsNotNone(palette.look(word).fg)
                self.assertIsNotNone(palette.look("dim").fg)  # muted, not faint
                self.assertFalse(palette.look("dim").dim)
        basic = P.Palette("8")
        for word, colour in (("you", curses and curses.COLOR_MAGENTA or 5),
                             ("danger", 1), ("warn", 3), ("focus", 4), ("done", 2)):
            self.assertEqual(basic.look(word).fg, colour)
        for word in ("accent", "line", "selected", "shade"):  # attributes only, as before
            self.assertIsNone(basic.look(word).fg)
        self.assertEqual(basic.look("dim"), P.Look(dim=True))
        for word in F.COLOURS:
            self.assertIsNone(P.Palette("none").look(word).fg)
        self.assertEqual(P.Palette("none").look("you bold dim reverse underline"),
                         P.Look(None, True, True, True, True))

    def test_contrast_floors_on_light_and_dark_terminals(self):
        for background in P.BACKGROUNDS:
            for depth in ("true", "256"):
                palette = P.Palette(depth, background)
                for word, colour in palette.colours.items():
                    hex_ = colour if isinstance(colour, str) else P.xterm(colour)
                    with self.subTest(word=word, depth=depth, background=background):
                        self.assertGreaterEqual(P.worst(hex_, background),
                                                P.floor(word, background))
        self.assertEqual(P.floor("you", "light"), 4.5)
        self.assertEqual(P.floor("you", "unknown"), 3.0)
        self.assertEqual(P.backgrounds("unknown"), P.LIGHT_BACKGROUNDS + P.DARK_BACKGROUNDS)

    def test_256_colours_are_never_the_terminals_own_sixteen(self):
        for background in P.BACKGROUNDS:
            index = P.nearest(background)
            self.assertTrue(all(16 <= i < 256 for i in index.values()))
            hue = P.hues(background)
            for a in index:  # one index per hue, a different one per hue
                for b in index:
                    self.assertEqual(index[a] == index[b], hue[a] == hue[b], (a, b))

    def test_the_strongest_word_wins(self):
        palette = P.Palette("256", "dark")
        index = P.nearest("dark")
        self.assertEqual(palette.look("selected danger reverse").fg, index["selected"])
        self.assertEqual(palette.look("shade you dim").fg, index["shade"])
        self.assertFalse(palette.look("shade you dim").dim)
        self.assertTrue(palette.look("you dim").dim)  # a colour under a sheet fades
        self.assertEqual(palette.look("you accent bold reverse"),
                         P.Look(index["you"], True, False, True))
        self.assertEqual(P.Palette("true", "light").look("warn").fg, P.hues("light")["warn"])

    def test_a_missing_stylesheet_or_unknown_names_fall_back(self):
        self.assertEqual(P.Palette("16M", "sepia").depth, "8")
        self.assertEqual(P.Palette("16M", "sepia").background, "unknown")


class FakeCurses:
    """What Palette calls, recording the calls; `fail` names the calls
    that raise curses.error."""

    COLOR_BLACK = 0

    def __init__(self, fail=(), pairs=256, colors=256, oc=None):
        self.error = curses.error
        self.fail, self.COLOR_PAIRS, self.COLORS, self.oc = set(fail), pairs, colors, oc
        self.calls = []

    def _call(self, name, *args):
        self.calls.append((name, *args))
        if name in self.fail:
            raise curses.error(name)

    def start_color(self):
        self._call("start_color")

    def use_default_colors(self):
        self._call("use_default_colors")

    def init_color(self, *args):
        self._call("init_color", *args)

    def init_pair(self, *args):
        self._call("init_pair", *args)

    def color_pair(self, n):
        return n << 8

    def tigetstr(self, name):
        self._call("tigetstr", name)
        return self.oc


@unittest.skipUnless(curses is not None, "requires curses")
class TuiCursesPaletteTest(unittest.TestCase):
    def palette(self, fake, depth="true", background="dark"):
        with mock.patch.object(tui_terminal, "curses", fake):
            palette = tui_terminal.Palette(F.Theme(depth=depth, background=background))
            attrs = {s: palette.attr(s) for s in ("you bold", "warn", "dim", "plain", "reverse")}
            out = io.StringIO()
            palette.restore(out)
        return palette, attrs, out.getvalue()

    def calls(self, fake, name):
        return [c[1:] for c in fake.calls if c[0] == name]

    def test_true_colour_redefines_the_nearest_slots_and_restores_them(self):
        fake = FakeCurses()
        palette, attrs, out = self.palette(fake)
        index, hue = P.nearest("dark"), P.hues("dark")
        redefined = {c[0]: c[1:] for c in self.calls(fake, "init_color")}
        self.assertEqual(set(redefined), set(index.values()))
        r, g, b = (round(c * 1000) for c in P.rgb(hue["warn"]))
        self.assertEqual(redefined[index["warn"]], (r, g, b))
        pairs = {c[1]: c[0] for c in self.calls(fake, "init_pair")}
        self.assertEqual(self.calls(fake, "init_pair")[0][2], -1)  # never the background
        self.assertEqual(attrs["you bold"], (pairs[index["you"]] << 8) | curses.A_BOLD)
        self.assertEqual(attrs["plain"], 0)
        self.assertEqual(attrs["reverse"], curses.A_REVERSE)
        self.assertEqual(out, "".join(f"\x1b]104;{s}\x07" for s in redefined))
        self.assertEqual(palette.changed, [])  # once

    def test_the_terminals_own_reset_when_it_has_one(self):
        _, _, out = self.palette(FakeCurses(oc=b"\x1b]104\x07"))
        self.assertEqual(out, "\x1b]104\x07")

    def test_256_colours_redefine_nothing(self):
        fake = FakeCurses()
        _, attrs, out = self.palette(fake, "256", "light")
        self.assertEqual(self.calls(fake, "init_color"), [])
        self.assertIn((P.nearest("light")["warn"], -1), [c[1:] for c in self.calls(fake, "init_pair")])
        self.assertEqual(out, "")
        self.assertNotEqual(attrs["dim"] & curses.A_DIM, curses.A_DIM)  # muted, not faint

    def test_a_failing_colour_change_falls_back_to_the_nearest_colour(self):
        fake = FakeCurses(fail={"init_color"})
        palette, attrs, out = self.palette(fake)
        self.assertEqual(out, "")  # nothing changed, nothing to restore
        used = {c[1] for c in self.calls(fake, "init_pair")}
        self.assertIn(P.nearest("dark")["warn"], used)  # its slot shows the nearest
        self.assertTrue(attrs["warn"])

    def test_failing_pairs_and_too_few_pairs_draw_attributes_only(self):
        _, attrs, _ = self.palette(FakeCurses(fail={"init_pair"}))
        self.assertEqual(attrs["you bold"], curses.A_BOLD)
        _, attrs, _ = self.palette(FakeCurses(pairs=2))
        self.assertTrue(attrs["you bold"] & ~curses.A_BOLD)  # pair 1
        self.assertEqual(attrs["warn"], 0)  # no pair 2 left
        _, attrs, _ = self.palette(FakeCurses(colors=8), "256")
        self.assertEqual(attrs["warn"], 0)  # a terminal that lied about its colours

    def test_no_colour_at_all(self):
        fake = FakeCurses(fail={"start_color"})
        _, attrs, out = self.palette(fake)
        self.assertEqual(attrs["you bold"], curses.A_BOLD)
        self.assertEqual(attrs["dim"], curses.A_DIM)  # no muted colour: faint again
        self.assertEqual(out, "")
        fake = FakeCurses()
        _, attrs, _ = self.palette(fake, "none")
        self.assertEqual(fake.calls, [])
        self.assertEqual(attrs["dim"], curses.A_DIM)
        self.assertEqual(attrs["you bold"], curses.A_BOLD)

    def test_without_default_colours_the_old_black_background(self):
        fake = FakeCurses(fail={"use_default_colors"})
        self.palette(fake, "8")
        self.assertEqual({c[2] for c in self.calls(fake, "init_pair")}, {0})


@unittest.skipUnless(curses is not None, "requires a Unix pty")
class TuiBackgroundQueryTest(unittest.TestCase):
    def test_parse_the_answer(self):
        parse = tui_terminal.parse_background
        self.assertEqual(parse(b"\x1b]11;rgb:1d1d/1f1f/2121\x1b\\\x1b[?62;22c"), "#1d1f21")
        self.assertEqual(parse(b"\x1b]11;rgb:ff/ff/ff\x07"), "#ffffff")
        self.assertEqual(parse(b"\x1b]11;rgb:f/0/8\x07"), "#ff0088")
        self.assertIsNone(parse(b"\x1b[?62;22c"))
        self.assertIsNone(parse(b""))

    def modes(self, fd):
        modes = termios.tcgetattr(fd)
        modes[3] &= ~getattr(termios, "PENDIN", 0)  # BSD, until the next read
        return modes

    def ask(self, answer, timeout=1.0):
        master, slave = pty.openpty()
        try:
            before = self.modes(slave)
            if answer:
                os.write(master, answer)
            start = time.monotonic()
            got = tui_terminal.query_background(slave, slave, timeout)
            took = time.monotonic() - start
            self.assertEqual(self.modes(slave), before)
            asked = os.read(master, 1024)
            self.assertIn(b"\x1b]11;?", asked)
            return got, took
        finally:
            os.close(master)
            os.close(slave)

    def test_a_terminal_that_answers(self):
        got, took = self.ask(b"\x1b]11;rgb:ffff/ffff/ffff\x1b\\\x1b[?62;c")
        self.assertEqual(got, "#ffffff")
        self.assertLess(took, 0.9)  # stopped at the DA1 answer

    def test_a_terminal_that_only_answers_da1_costs_no_wait(self):
        got, took = self.ask(b"\x1b[?1;2c")
        self.assertIsNone(got)
        self.assertLess(took, 0.9)

    def test_a_terminal_that_answers_nothing(self):
        got, took = self.ask(b"", timeout=0.1)
        self.assertIsNone(got)
        self.assertGreaterEqual(took, 0.09)

    def test_not_a_terminal(self):
        read, write = os.pipe()
        try:
            self.assertIsNone(tui_terminal.query_background(read, write))
        finally:
            os.close(read)
            os.close(write)

    def test_the_environment_answers_first(self):
        with mock.patch.object(tui_terminal, "query_background") as asked:
            self.assertEqual(tui_terminal.terminal_background({"PM_TUI_BACKGROUND": "dark"}),
                             "dark")
            self.assertEqual(tui_terminal.terminal_background({"COLORFGBG": "0;15"}), "light")
            self.assertEqual(tui_terminal.terminal_background({"NO_COLOR": ""}), "unknown")
        asked.assert_not_called()


class TuiColourLeavesTextAloneTest(DemoStore, unittest.TestCase):
    def test_every_screen_has_the_same_text_at_every_depth(self):
        s = self.state
        a = tui_model.refresh(self.conn, replace(s, screen="a"))
        r = tui_model.refresh(self.conn, replace(s, screen="r"))
        states = {"Board": s, "card": handle_key(s, "enter")[0],
                  "answer": board_with_draft(s, editing=True), "keys": handle_key(s, "?")[0],
                  "Ask": a, "Ask typing": handle_key(a, "n")[0], "Roadmap": r,
                  "goal": handle_key(r, "enter")[0]}
        themes = [F.Theme(depth=d, background=b) for d in ("true", "256", "8")
                  for b in P.BACKGROUNDS] + [F.Theme(colour=False, depth="none")]
        for name, state in states.items():
            for width, height in SIZES:
                texts = {tuple("".join(r.text for r in row) for row in
                               render(state, width, height, theme)) for theme in themes}
                with self.subTest(screen=name, size=(width, height)):
                    self.assertEqual(len(texts), 1)
                mono = render(state, width, height, F.Theme(colour=False))
                words = {w for row in mono for run in row for w in run.style.split()}
                self.assertFalse(words & set(F.COLOURS))


if __name__ == "__main__":
    unittest.main()
