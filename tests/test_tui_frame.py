"""The terminal frame pieces against design B's mockups, cell for cell."""

import unittest

from pmtool import tui_frame as F
from tests import tui_mockups as M


TABS = [("b", "Board", 0), ("a", "Ask the PM", 1), ("r", "Roadmap", 2)]
SIZES = ((80, 24), (160, 45), (60, 20), (39, 10))
THEMES = (F.Theme(), F.Theme(colour=False), F.Theme(colour=False, ascii=True))
CARDS = (
    ("Validate squad scopes (2)", "in_progress", "P0", ["pm", ("● run 1", "done"), "6 min"]),
    ("Board favicon", "in_progress", "P1",
     ["you", "web", ("● run 1", "done"), "6 min", ("◉ needs you", "you")]),
    ("Phone layout for lanes (2)", "in_progress", "P1", ["pm", "web"]),
    ("Validate squad scopes", "in_progress", "P2", ["you", "core", ("◉ needs you", "you")]),
    ("Card drag between lanes (2)", "in_progress", "P2",
     ["worker", "core", ("● run 1", "done"), "6 min"]),
)
BACKLOG = (
    ("Worker model per squad", "backlog", "P0", ["worker"]),
    ("Retro summary when a sprint closes, with carried and rework counts", "backlog",
     "P0", ["pm"]),
    ("Sprint picker on the board (2)", "backlog", "P1", ["pm", "web"]),
    ("Retro summary when a sprint closes, with carried and rework counts", "backlog",
     "P2", ["you", "core", ("◉ needs you", "you")]),
    ("Faster ready-task query (2)", "backlog", "P2", ["you", "core", ("◉ needs you", "you")]),
)
QUESTION = ("Pick the terminal app's layout before the design pass starts — "
            "Which layout should the terminal app use?")
CHOICES = F.row("   ", ("1", "bold"), " Panes   ", ("2", "bold"), " Columns   ",
                ("3", "bold"), " Table   ", ("e", "bold"), " Your words   ",
                ("Enter", "bold"), " Send")
BOARD_KEYS = [("←→", "Lane"), ("↑↓", "Card"), ("Enter", "Open"), ("< >", "Move card"),
              ("1-3", "Answer"), ("[ ]", "Question"), ("?", "Keys", 0)]
TASK_KEYS = [("↑↓", "Scroll"), ("1-3", "Choose"), ("S", "Status"), ("P", "Priority"),
             ("c", "Comment"), ("Esc", "Close"), ("?", "Keys", 0)]


def text(rows):
    return ["".join(r.text for r in value) for value in rows]


def screen(rows):
    """A whole window as the mockups draw it: the empty last cell is a space."""
    lines = text(rows)
    lines[-1] += " "
    return lines


def board_layers(width, height):
    """Design B's Board from the pieces, at any size."""
    body = []
    for i, (title, mark, priority, meta) in enumerate(CARDS):
        body += F.card(width, title, mark, priority, meta, selected=i == 0)
        body.append(F.fit("", width))
    strip = F.box(width, 4, [QUESTION, CHOICES], title="◉ Needs you 12",
                  note="[ ] Question 1 of 12", double=True, style_name="you bold")
    lanes = [("Backlog", 5), ("In progress", 5), ("Review", 5), ("Done", 7), ("Blocked", 7)]
    return [
        F.Layer(tuple(body), 0, 7),
        F.Layer((F.tab_bar(width, TABS, "b", "demo"),)),
        F.Layer((F.sprint_band(width, "Board polish", 7, 29, [
            "7/29 done", ("4 running", "done"), ("7 blocked", "danger")]),), 0, 1),
        F.Layer(tuple(strip), 0, 2),
        F.Layer((F.lane_tabs(width, lanes, 1),), 0, 6),
        F.Layer((F.key_bar(width, BOARD_KEYS),), 0, height - 1),
    ]


def task_sheet(width, height):
    content = width - 4
    return F.box(width, height, [
        "Retro summary when a sprint closes, with carried and rework counts",
        "t06-retro-summary-when-a-spr · Backlog · P2 · you · Board polish · core", "",
        F.row(("◉", "you"), " The PM asks, 1d ago: This is yours: what next?"),
        " 1 ( ) Done                    Moves it to Done; the PM hears about it.",
        " 2 ( ) Hand it back to the PM  The PM picks it up. Say why in the box.",
        " 3 ( ) Keep it                 It stays with you and leaves this list until "
        "you move it.", "",
        F.rule(content, "Detail"), "Demo task 6.", "",
        F.rule(content, "Notes"), "No notes.", "",
        F.rule(content, "Thread 1"), "you · 2026-12-03 04:18",
        "Keep the carried count, drop the chart.",
    ], title="Task", note="Lines 1-18 of 21", double=True, style_name="bold")


def task_layers(width, height):
    x, y, w, h = F.sheet_geometry(width, height)
    base = board_layers(width, height)
    return [*base[:-1], F.Layer(tuple(task_sheet(w, h)), x, y, dim_below=True),
            F.Layer((F.tab_bar(width, TABS, "b", "demo"),)),
            F.Layer((F.key_bar(width, TASK_KEYS),), 0, height - 1)]


EVERYWHERE = ("Everywhere", [("b a r", "Switch screen"), ("Tab", "Next pane"),
                             ("n", "Ask the PM"), ("/", "Filter the list"),
                             ("?", "These keys"), ("q", "Quit")])
BOARD_HELP = ("Board", [("←→ ↑↓", "Lane, card"), ("Enter", "Open the card"),
                        ("< >", "Move the card a lane"), ("1-9 e", "Answer, your words"),
                        ("[ ]", "Previous, next question"),
                        ("S P A", "Status, priority, owner"), ("c z", "Comment, take back")])
ASK_HELP = ("Ask the PM", [("n", "New request"), ("1-4 o", "Choose, other"),
                           ("Enter", "Send"), ("Ctrl+O", "New line"),
                           ("R", "Retry failed one"), ("z", "Drop its new tasks")])
ROADMAP_HELP = ("Roadmap", [("p u", "Approve/unapprove"), ("x", "Remove a goal"),
                            ("m z", "Move, undo move"), ("w f", "Write, answer"),
                            ("s", "Start or retry"), ("e", "Edit the vision"),
                            ("h R", "Removed, restore")])
NOTES = ("Every compose box: Enter sends, Ctrl+O starts a new line, Esc leaves and "
         "keeps the draft.",
         "Writes that cannot be taken back (merge, drop, remove a goal) ask you first.")


def help_layers(width, height):
    body, more = F.help_page(width, height - 2,
                             [EVERYWHERE, BOARD_HELP, ASK_HELP, ROADMAP_HELP], NOTES)
    keys = ([("↑↓", "Scroll")] if more else []) + [("Esc", "Back"), ("q", "Quit")]
    return [F.Layer((F.tab_bar(width, TABS, "b", "Keys"),)), F.Layer(tuple(body), 0, 1),
            F.Layer((F.key_bar(width, keys),), 0, height - 1)]


def styles_of(rows, glyph):
    return {r.style for value in rows for r in value if glyph in r.text}


class TuiFrameMockupTest(unittest.TestCase):
    def test_board_80x24_cell_for_cell_with_and_without_unicode(self):
        rows = F.compose(80, 24, board_layers(80, 24))
        self.assertEqual(screen(rows), list(M.BOARD_80))
        self.assertEqual(screen(F.finish(rows, F.Theme(colour=False))), list(M.BOARD_80))
        self.assertEqual(screen(F.finish(rows, F.Theme(colour=False, ascii=True))),
                         list(M.BOARD_80_ASCII))

    def test_board_styles_in_colour_and_without(self):
        rows = F.finish(F.compose(80, 24, board_layers(80, 24)), F.Theme())
        self.assertEqual(styles_of(rows[:1], "▌Board▐"), {"accent bold reverse"})
        self.assertEqual(styles_of(rows[2:3], "◉ Needs you 12"), {"you bold"})
        self.assertEqual(styles_of(rows[7:8], "Validate"), {"selected reverse"})
        self.assertEqual(styles_of(rows[7:8], "▶"), {"selected focus reverse"})
        self.assertEqual(styles_of(rows[7:8], "P0"), {"selected danger reverse"})
        self.assertEqual(styles_of(rows[10:11], "▶"), {"focus"})
        self.assertEqual(styles_of(rows[10:11], "P1"), {"warn"})
        self.assertEqual(styles_of(rows[11:12], "● run 1"), {"done"})
        self.assertEqual(styles_of(rows[11:12], "◉ needs you"), {"you"})
        self.assertEqual(styles_of(rows[1:2], "░"), {"dim"})
        self.assertEqual(styles_of(rows[1:2], "7 blocked"), {"danger"})
        self.assertEqual(styles_of(rows[23:], "Enter"), {"accent bold"})
        mono = F.finish(F.compose(80, 24, board_layers(80, 24)), F.Theme(colour=False))
        everything = {r.style for value in mono for r in value}
        self.assertFalse({w for s in everything for w in s.split()} & set(F.COLOURS))
        self.assertEqual(styles_of(mono[:1], "▌Board▐"), {"bold reverse"})
        self.assertEqual(styles_of(mono[7:8], "▶"), {"reverse"})
        self.assertEqual(styles_of(mono[2:3], "◉ Needs you 12"), {"bold"})

    def test_opened_task_is_a_sheet_over_the_dimmed_board(self):
        rows = F.compose(80, 24, task_layers(80, 24))
        self.assertEqual(screen(rows), list(M.TASK_80))
        self.assertEqual(F.sheet_geometry(80, 24), (2, 1, 76, 22))
        self.assertEqual(F.sheet_geometry(160, 45), (84, 1, 76, 43))
        self.assertTrue(all("dim" in r.style.split() for r in rows[2][:1]))
        self.assertEqual(styles_of(rows[:1], "▌Board▐"), {"accent bold reverse"})
        self.assertTrue(all("dim" not in r.style.split() for r in rows[23]))
        self.assertEqual(styles_of(rows[2:3], "║"), {"accent bold"})  # the sheet is on top

    def test_lanes_side_by_side_at_160(self):
        layers = []
        for i, (title, focused, cards) in enumerate(
                (("○ Backlog 5", False, BACKLOG), ("▶ In progress 5", True, CARDS))):
            body = []
            for j, (name, mark, priority, meta) in enumerate(cards):
                body += F.card(38, name, mark, priority, meta,
                               selected=focused and j == 0, wrap=True)
                body.append(())
            layers.append(F.Layer(tuple(F.box(40, 34, body, title=title, double=focused,
                                              pad_x=0)), 40 * i))
        self.assertEqual(text(F.compose(80, 35, layers))[:34], list(M.LANES_160))

    def test_tab_bar_band_ask_and_roadmap_pieces(self):
        self.assertEqual(text([F.tab_bar(160, TABS, "b", "demo"),
                               F.sprint_band(160, "Sprint Board polish", 7, 29, [
                                   "7 of 29 done", "4 running (3 slots)", "7 blocked",
                                   "5 in review", "s Sprint  p Project"],
                                   bar=40, gap="  ", sep="  ·  ")]), list(M.TOP_160))
        asks = F.box(78, 7, [
            "Look at both failed runs or only the last one?", " 1 ( ) Both",
            " 2 ( ) Last only", " o     Other…"],
            title="The assistant asks · round 1 of 3", note="1-2 Choose  Enter Send",
            style_name="you")
        compose = F.box(80, 5, [("Ask the PM something new…", "dim"), "",
                                "Enter Send · Ctrl+O New line"], title="Ask the PM")
        rows = F.compose(80, 14, [F.Layer((F.tab_bar(80, TABS, "a", "demo"),)),
                                  F.Layer(tuple(asks), 1, 1), F.Layer(tuple(compose), 0, 8)])
        self.assertEqual(text(rows)[:13], list(M.ASK_80))
        owner = F.box(80, 6, [
            "Product owner",
            "  I proposed four goals in order, phones first, and one suggestion of mine.",
            "  I left out a server rewrite: nothing in your vision needs it.",
            F.row(("w", "bold"), " Write  ", ("f", "bold"), " Answer  ", ("d", "bold"),
                  " Open the dialogue")], title="Product owner · idle", note="d Open")
        states = [("Proposed", 2), ("Approved", 1), ("Planned", 1), ("Removed", 1)]
        bar = F.key_bar(80, [("←→", "State"), ("↑↓", "Goal"), ("p", "Approve"),
                             ("x", "Remove"), ("m", "Move"), ("w", "Write"),
                             ("d", "Dialogue"), ("?", "Keys", 0)])
        self.assertEqual(text([F.tab_bar(80, TABS, "r", "demo"), F.lane_tabs(80, states, 0),
                               *owner]) + [text([bar])[0] + " "], list(M.ROADMAP_80))

    def test_keys_page_at_80_and_160(self):
        self.assertEqual(screen(F.compose(80, 24, help_layers(80, 24))), list(M.HELP_80))
        rows = screen(F.compose(160, 45, help_layers(160, 45)))
        self.assertEqual(rows[:14] + rows[44:], list(M.HELP_160))
        self.assertEqual(set(rows[14:44]), {" " * 160})


class TuiFrameSizeTest(unittest.TestCase):
    def assert_fills(self, rows, width, height):
        self.assertEqual(len(rows), height)
        for y, value in enumerate(rows):
            self.assertEqual(sum(r.width for r in value),
                             width - (y == height - 1), f"row {y}")
            self.assertEqual(sum(F.width_of(r.text) for r in value),
                             sum(r.width for r in value))

    def test_every_piece_fills_every_size_in_every_theme(self):
        for width, height in SIZES:
            for theme in THEMES:
                for name, layers in (("board", board_layers), ("task", task_layers),
                                     ("keys", help_layers)):
                    with self.subTest(size=(width, height), theme=theme, screen=name):
                        rows = F.finish(F.compose(width, height, layers(width, height)),
                                        theme)
                        self.assert_fills(rows, width, height)
                        lines = text(rows)
                        if theme.ascii:
                            self.assertTrue(all(line.isascii() for line in lines))
                        if not theme.colour:
                            words = {w for value in rows for r in value
                                     for w in r.style.split()}
                            self.assertFalse(words & set(F.COLOURS))
                        if name != "keys":
                            self.assertIn("Board", lines[0])
                            self.assertTrue(lines[-1].startswith(" "))

    def test_narrow_fallbacks(self):
        lanes = [("Backlog", 5), ("In progress", 5), ("Review", 5), ("Done", 7)]
        self.assertEqual(text([F.lane_tabs(40, lanes, 1)])[0],
                         " ◂ In progress 5 ▸" + " " * 22)
        self.assertEqual(text([F.lane_tabs(39, lanes, 0)])[0].rstrip(), "   Backlog 5 ▸")
        self.assertEqual(text([F.tab_bar(39, TABS, "a", "demo")])[0],
                         "  Board   ▌Ask the PM 1▐   Roadmap 2   ")
        self.assertEqual(text([F.tab_bar(30, TABS, "a", "demo")])[0],
                         "  b   ▌a 1▐   r 2" + " " * 13)
        bar = text([F.key_bar(39, BOARD_KEYS)])[0]
        self.assertEqual(bar, " ←→ Lane  ↑↓ Card  Enter Open  ? Keys ")  # 38: last row
        band = text([F.sprint_band(39, "Board polish", 7, 29, ["7/29 done", "4 running"])])[0]
        self.assertEqual(band, " Board polish  ███░░░░░░░░░░░ 7/29 done")  # the first fact stays
        self.assertEqual(text([F.sprint_band(30, "Board polish", 7, 29)])[0],
                         " Board polish  ████░░░░░░░░░░░")
        self.assertEqual(text(F.card(30, "Validate squad scopes (2)", "in_progress", "P0",
                                     ["pm", "web"])),
                         ["  ▶ P0 Validate squad scopes… ", "        pm · web" + " " * 14])

    def test_window_too_small(self):
        for width, height in ((38, 10), (39, 9), (20, 3)):
            with self.subTest(size=(width, height)):
                rows = F.too_small(width, height)
                self.assert_fills(rows, width, height)
                self.assertEqual(text(rows)[0].rstrip(), "Window too small")
                self.assertEqual(text(rows)[-1].rstrip(), "q Quit")
        self.assertEqual(text(F.too_small(20, 1)), ["Window too small   "])
        self.assertEqual(F.too_small(0, 0), ())


class TuiFrameTextTest(unittest.TestCase):
    def test_fit_measures_display_width_and_strips_controls(self):
        self.assertEqual(text([F.fit("Retro summary", 8)]), ["Retro s…"])
        self.assertEqual(text([F.fit("界界界", 4)]), ["界… "])
        self.assertEqual(text([F.fit("ab cdef", 4)]), ["ab… "])
        self.assertEqual(text([F.fit("ééé", 2)]), ["é…"])
        self.assertEqual(text([F.fit("ok", 4)]), ["ok  "])
        hostile = "Vis\x1b]0;EVIL\x07ible\x1b[2J\x9b31m\x00‮\n!"
        self.assertEqual(text([F.fit(hostile, 12)]), ["Visible !   "])
        self.assertEqual(F.width_of("a界é"), 4)
        styled = F.fit(F.row(("ab", "bold"), ("cdef", "you")), 4)
        self.assertEqual(styled, (F.Run("ab", 2, "bold"), F.Run("c", 1, "you"),
                                  F.Run("…", 1, "you")))

    def test_compose_cuts_wide_characters_and_keeps_the_last_cell_empty(self):
        rows = F.compose(8, 2, [F.Layer((F.row("界界界界"), F.row("界界界界"))),
                                F.Layer((F.row("X"),), 1, 0)])
        self.assertEqual(text(rows), [" X界界界", "界界界 "])
        self.assertEqual([r.width for r in rows[1]], [7])
        rows = F.compose(4, 1, [F.Layer((F.row("abcd"),))])
        self.assertEqual(text(rows), ["abc"])

    def test_box_rule_and_styles(self):
        self.assertEqual(text(F.box(12, 3, ["hello world!"], title="T", note="n")),
                         ["┌─ T ──────┐", "│ hello w… │", "└────── n ─┘"])
        self.assertEqual(text(F.box(6, 2, double=True)), ["╔════╗", "╚════╝"])
        self.assertEqual(text([F.rule(12, "Notes")]), ["─ Notes ────"])
        self.assertEqual(F.style("bold", "you", "plain", "bold"), "you bold")
        self.assertEqual(F.style(), "plain")
        done = F.finish([(F.Run("●", 1, "done bold"), F.Run("x", 1, "done bold"))],
                        F.Theme(colour=False, ascii=True))
        self.assertEqual(done, ((F.Run("@x", 2, "bold"),),))

    def test_theme_is_decided_in_one_place(self):
        decide = F.decide_theme
        self.assertEqual(decide({}, True, "UTF-8"), F.Theme(True, False))
        self.assertEqual(decide({"NO_COLOR": ""}, True, "UTF-8"), F.Theme(False, False, "none"))
        self.assertEqual(decide({}, False, "utf8"), F.Theme(False, False, "none"))
        self.assertEqual(decide({}, True, "US-ASCII"), F.Theme(True, True))
        self.assertEqual(decide({"PM_TUI_ASCII": "1"}, True, "UTF-8"), F.Theme(True, True))
        self.assertEqual(F.as_theme(False), F.Theme(colour=False))
        self.assertTrue(all(len(k) == 1 and len(v) == 1 and v.isascii()
                            for k, v in ((chr(k), v) for k, v in F.ASCII.items())))


if __name__ == "__main__":
    unittest.main()
