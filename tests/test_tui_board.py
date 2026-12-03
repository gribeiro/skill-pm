"""The Board screen of pm tui (design B, "Lanes") against its mockups.

The store below holds the mockups' own project: the sprint "Board
polish", its 29 tasks, 12 questions waiting on you and 4 open runs, so
the renders can be compared with the drawings in
docs/spikes/tui-design-mockups-screens.md, row for row.
"""

from contextlib import closing
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import re
import tempfile
import time
import unittest
from unittest import mock

from pmtool import db, needs_ask, runs, squads, text_mask, tui_board, tui_frame as F
from pmtool.tui_model import State, handle_key, refresh
from pmtool.tui_render import render
from tests import test_tui_shell as shell


DOC = Path(__file__).resolve().parent.parent / "docs/spikes/tui-design-mockups-screens.md"
NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
THEMES = (F.Theme(), F.Theme(colour=False), F.Theme(colour=False, ascii=True))
L31 = "Retro summary when a sprint closes, with carried and rework counts"
L20 = "Long titles wrap cleanly on narrow screens without overflowing the card"
LAYOUT = "Pick the terminal app's layout before the design pass starts"
# The mockups' tasks, in the order they were made: (slug, title, status,
# priority, owner, squad, run open). Two differ from the drawing's data:
# "Empty-state copy (2)" is P1 (the strip ranks blocked P0 questions first,
# as the web board does, and the drawing shows the layout question first)
# and the layout question's slug sorts first among the P1 ones.
TASKS = (
    ("t37-validate-squad-scopes-2", "Validate squad scopes (2)", "in_progress", "P0", "pm", "", 1),
    ("t17-board-favicon", "Board favicon", "in_progress", "P1", "you", "web", 1),
    ("t32-phone-layout-for-lanes-2", "Phone layout for lanes (2)", "in_progress", "P1", "pm", "web", 0),
    ("t12-validate-squad-scopes", "Validate squad scopes", "in_progress", "P2", "you", "core", 0),
    ("t27-card-drag-between-lanes", "Card drag between lanes (2)", "in_progress", "P2", "worker", "core", 1),
    ("t13-migrate-legacy-sprint-no", "Migrate legacy sprint notes", "review", "P0", "pm", "", 0),
    ("t08-dark-theme-tokens", "Dark theme tokens", "review", "P1", "pm", "web", 0),
    ("t23-priority-badge-contrast", "Priority badge contrast", "review", "P1", "you", "web", 0),
    ("t38-migrate-legacy-sprint-no", "Migrate legacy sprint notes (2)", "review", "P1", "pm", "web", 0),
    ("t18-owner-filter", "Owner filter", "review", "P2", "you", "core", 0),
    ("t19-search-tasks-by-title", "Search tasks by title", "blocked", "P0", "pm", "", 0),
    ("t34-empty-state-copy-2", "Empty-state copy (2)", "blocked", "P1", "worker", "", 0),
    ("t29-keyboard-shortcuts-for-l", "Keyboard shortcuts for lanes (2)", "blocked", "P1", "you", "web", 0),
    ("t00-layout-choice", LAYOUT, "blocked", "P1", "you", "", 0),
    ("t09-empty-state-copy", "Empty-state copy", "blocked", "P2", "worker", "core", 0),
    ("t24-gc-dry-run-output", "gc dry-run output", "blocked", "P2", "you", "core", 0),
    ("t39-auto-push-pause-banner-2", "Auto-push pause banner (2)", "blocked", "P2", "worker", "core", 0),
    ("t16-worker-model-per-squad", "Worker model per squad", "backlog", "P0", "worker", "", 0),
    ("t31-retro-summary-when-a-spr", L31 + " (2)", "backlog", "P0", "pm", "", 0),
    ("t26-sprint-picker-on-the-boa", "Sprint picker on the board (2)", "backlog", "P1", "pm", "web", 0),
    ("t06-retro-summary-when-a-spr", L31, "backlog", "P2", "you", "core", 0),
    ("t36-faster-ready-task-query", "Faster ready-task query (2)", "backlog", "P2", "you", "core", 0),
    ("t10-event-log-pagination", "Event log pagination", "done", "P0", "worker", "", 0),
    ("t25-status-all-summary", "Status --all summary", "done", "P0", "pm", "", 0),
    ("t40-merge-conflict-hint-2", "Merge conflict hint (2)", "done", "P0", "worker", "", 0),
    ("t05-run-history-in-the-task", "Run history in the task detail", "done", "P1", "you", "web", 0),
    ("t20-long-titles-wrap-cleanly", L20, "done", "P1", "pm", "web", 0),
    ("t15-merge-conflict-hint", "Merge conflict hint", "done", "P2", "worker", "core", 0),
    ("t30-run-history-in-the-task", "Run history in the task detail (2)", "done", "P2", "you", "core", 0),
)
LAYOUT_QUESTION = {"questions": [{
    "header": "Layout", "question": "Which layout should the terminal app use?",
    "options": [{"label": "Panes", "description": "List left, detail right"},
                {"label": "Columns", "description": "Four lanes side by side"},
                {"label": "Table", "description": "One dense table"}]}]}


def mockup_store(conn):
    """The mockups' project in `conn`; returns the project's name."""
    db.upsert_project(conn, "demo", max_workers=3)
    db.add_sprint(conn, "demo", "Board polish")
    db.add_sprint(conn, "demo", "Later")
    db.start_sprint(conn, "demo", "Board polish")
    squads.add_squad(conn, "demo", "web", goal="Board front end")
    squads.add_squad(conn, "demo", "core", goal="CLI and store")
    for slug, title, status, priority, owner, squad, run in TASKS:
        db.add_task(conn, "demo", slug, title, detail="Demo task.", priority=priority,
                    owner=owner, sprint="Board polish", squad=squad or None,
                    writer=text_mask.USER)
        fields = {"status": status}
        if status == "blocked":
            fields["notes"] = ("Escalated: waiting on the PM." if owner == "pm"
                               else "Waiting on a decision from you.")
        if status in ("in_progress", "review"):
            fields["branch"] = "pm/" + slug
        db.update_task(conn, "demo", slug, writer=text_mask.USER, **fields)
        if run:
            runs.start_run(conn, "demo", slug, model="opus")
    db.add_task(conn, "demo", "t07-phone-layout-for-lanes", "Phone layout for lanes",
                sprint="Later", writer=text_mask.USER)
    db.update_task(conn, "demo", "t07-phone-layout-for-lanes", status="in_progress",
                   writer=text_mask.USER)
    runs.start_run(conn, "demo", "t07-phone-layout-for-lanes", model="opus")
    needs_ask.ask(conn, "demo", "t00-layout-choice", LAYOUT_QUESTION)

    # The ages the mockups show: runs started 6 min ago, the question 12.
    def stamp(minutes):
        return (NOW - timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")

    with conn:
        conn.execute("UPDATE events SET ts = ? WHERE kind = ?", (stamp(6), runs.START))
        conn.execute("UPDATE events SET ts = ? WHERE kind = 'task_ask'", (stamp(12),))
    return "demo"


def mockups():
    """Design B's Board blocks from the screens page: 80x24, the same
    without colour and Unicode, and 160x45."""
    text = DOC.read_text(encoding="utf-8")
    part = text.split("## Design B: Lanes", 1)[1].split("### An opened task", 1)[0]
    return [block.split("\n") for block in re.findall(r"```text\n(.*?)\n```", part, re.S)]


def lines(rows):
    """A rendered window as the mockups draw it (the empty last cell is a space)."""
    out = ["".join(r.text for r in value) for value in rows]
    out[-1] += " "
    return out


def tab_row(width, badge=12):
    board = f"▌Board {badge}▐" if badge else "▌Board▐"
    left = f" SkillPM  {board}   Ask the PM    Roadmap "
    return left + " " * (width - len(left) - 5) + "demo "


def bar(text, width=80):
    """The key bar as drawn: its last cell is the window's, left empty."""
    return text + " " * (width - len(text))


class BoardTestCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "pm.db"
        self.conn = db.connect(self.path)
        self.addCleanup(self.conn.close)
        clock = mock.patch("pmtool.tui_board_view._now", return_value=NOW)
        clock.start()
        self.addCleanup(clock.stop)
        self.state = None
        self.size = (80, 24)

    def mockup(self):
        mockup_store(self.conn)
        self.state = refresh(self.conn, State("demo"))

    def sprint(self):
        db.upsert_project(self.conn, "demo")
        db.add_sprint(self.conn, "demo", "This sprint")
        db.add_sprint(self.conn, "demo", "Empty sprint")
        db.start_sprint(self.conn, "demo", "This sprint")

    def task(self, slug, status="backlog", title=None, owner="pm", **fields):
        db.add_task(self.conn, "demo", slug, title or slug, owner=owner,
                    sprint="This sprint", writer=text_mask.USER)
        if status != "backlog" or fields:
            db.update_task(self.conn, "demo", slug, status=status,
                           writer=text_mask.USER, **fields)

    def key(self, key, size=None):
        width, height = size or self.size
        self.state, actions = handle_key(self.state, key, width, height)
        for action in actions:
            self.state = action(self.conn, self.state)
        return self.show(width, height)

    def show(self, width=None, height=None):
        width, height = width or self.size[0], height or self.size[1]
        return "\n".join(lines(render(self.state, width, height, False)))

    def rows(self, width, height, theme=F.Theme()):
        return render(self.state, width, height, theme)

    def styles(self, rows, y, text):
        return {r.style for r in rows[y] if text in r.text}

    def assert_fills(self, rows, width, height):
        self.assertEqual(len(rows), height)
        for y, value in enumerate(rows):
            self.assertEqual(sum(r.width for r in value), width - (y == height - 1),
                             f"row {y}")


class TuiBoardMockupTest(BoardTestCase):
    """The renders against the drawings, row for row."""

    def setUp(self):
        super().setUp()
        self.mockup()
        self.board80, self.ascii80, self.board160 = mockups()

    def test_80x24_matches_the_mockup(self):
        got = lines(self.rows(80, 24))
        # The Board's tab carries its badge, the 12 questions (the drawing
        # left it off); the other screens' badges are theirs and 0 here.
        self.assertEqual(got[0], tab_row(80))
        self.assertEqual(got[1:24], self.board80[1:24])  # the key bar too
        mono = lines(self.rows(80, 24, F.Theme(colour=False)))
        self.assertEqual(mono[1:23], self.board80[1:23])
        ascii_ = lines(self.rows(80, 24, F.Theme(colour=False, ascii=True)))
        self.assertEqual(ascii_[1:23], self.ascii80[1:23])
        self.assertEqual(ascii_[0], tab_row(80).replace("▌", "[").replace("▐", "]"))

    def test_80x24_styles(self):
        rows = self.rows(80, 24)
        style = self.styles
        self.assertEqual(style(rows, 0, "Board"), {"accent bold reverse"})
        self.assertEqual(style(rows, 0, "12"), {"you accent bold reverse"})
        self.assertEqual(style(rows, 1, "█"), {"done"})
        self.assertEqual(style(rows, 1, "░"), {"dim"})
        self.assertEqual(style(rows, 1, "4 running"), {"live"})
        self.assertEqual(style(rows, 1, "7 blocked"), {"danger"})
        self.assertEqual(style(rows, 2, "◉ Needs you 12"), {"you bold"})
        self.assertEqual(style(rows, 4, "1"), {"accent bold"})
        self.assertEqual(style(rows, 6, "In progress 5"), {"accent bold reverse"})
        self.assertEqual(style(rows, 7, "▶"), {"selected focus reverse"})
        self.assertEqual(style(rows, 7, "P0"), {"selected danger reverse"})
        self.assertEqual(style(rows, 10, "P1"), {"warn"})
        self.assertEqual(style(rows, 11, "● run 1"), {"live"})
        self.assertEqual(style(rows, 11, "◉ needs you"), {"you"})
        self.assertEqual(style(rows, 23, "Enter"), {"accent bold"})
        mono = self.rows(80, 24, F.Theme(colour=False))
        words = {w for value in mono for r in value for w in r.style.split()}
        self.assertFalse(words & set(F.COLOURS))
        self.assertIn("reverse", words)

    def test_160x45_matches_the_mockup(self):
        got = lines(self.rows(160, 45))
        want = list(self.board160)
        self.assertEqual(got[0], tab_row(160))
        self.assertEqual(got[1:4], want[1:4])
        # Rows 4 and 5 list the next questions in the web board's order
        # (blocked first), not the drawing's.
        self.assertIn("Keyboard shortcuts for lanes (2) — Waiting on a decision from you.",
                      got[4])
        self.assertIn("Empty-state copy (2) — Waiting on a decision from you.", got[5])
        self.assertEqual(got[6:10], want[6:10])
        # One title rule for every card (see tui_board_view's docstring): a
        # title that fits stays whole, a longer one wraps once at a space
        # and its second line is cut with "…" where the room ends.
        want = [row.replace("Migrate legacy sprint notes (… ",
                            "Migrate legacy sprint notes (2)")
                .replace("narrow screens without…       ", "narrow screens without overfl…")
                for row in want]
        self.assertEqual(got[10:44], want[10:44])
        # "n Ask the PM" is the shell's (Everywhere), not offered here yet.
        self.assertEqual(got[44].rstrip(), " ←→ Lane  ↑↓ Card  Enter Open  < > Move card to "
                                           "the next lane  S P A Status, priority, owner  "
                                           "1-3 Answer  [ ] Question  / Filter  ? All keys")

    def test_160x45_styles(self):
        rows = self.rows(160, 45)
        style = self.styles
        self.assertEqual(style(rows, 10, "╔"), {"accent bold"})
        self.assertEqual(style(rows, 10, "┌"), {"line"})
        self.assertEqual(style(rows, 10, "▶"), {"focus"})
        self.assertEqual(style(rows, 10, "◆"), {"you"})
        self.assertEqual(style(rows, 10, "✓"), {"done"})
        self.assertEqual(style(rows, 9, "✖"), {"danger"})
        self.assertEqual(style(rows, 11, "Validate"), {"selected reverse"})
        self.assertEqual(style(rows, 11, "Worker model"), {"plain"})
        self.assertEqual(style(rows, 3, "12m ago"), {"dim"})

    def test_every_size_fills_the_window_in_every_theme(self):
        for width, height in ((80, 24), (100, 30), (120, 30), (160, 45), (60, 20),
                              (59, 20), (80, 19), (39, 10), (200, 60)):
            for theme in THEMES:
                with self.subTest(size=(width, height), theme=theme):
                    rows = self.rows(width, height, theme)
                    self.assert_fills(rows, width, height)
                    text = lines(rows)
                    if theme.ascii:
                        self.assertTrue(all(line.isascii() for line in text))
                    self.assertIn("Board", text[0])


class TuiBoardFallbackTest(BoardTestCase):
    """How B falls back below 80x24, as the design says."""

    def setUp(self):
        super().setUp()
        self.mockup()

    def test_60_to_79_columns_one_line_cards_and_choices_on_the_key_bar(self):
        got = lines(self.rows(70, 24, F.Theme(colour=False)))
        self.assertEqual(got[2], "╔═ ◉ Needs you 12 " + "═" * 51 + "╗")
        self.assertEqual(got[3], "║ " + LAYOUT + " — Wh… ║")
        self.assertEqual(got[4], "╚" + "═" * 45 + " [ ] Question 1 of 12 ═╝")
        self.assertEqual(got[5].rstrip(),
                         "  Backlog 5 │▌In progress 5▐│ Review 5 │ Done 7 │ Blocked 7")
        self.assertEqual(got[6].rstrip(), "› ▶ P0 Validate squad scopes (2)")
        self.assertEqual(got[7].rstrip(), "  ▶ P1 Board favicon")  # no meta line
        self.assertEqual(got[23].rstrip(),
                         " 1 Panes  2 Columns  3 Table  e Words  [ ] Question  ←→ Lane  ? Keys")

    def test_below_60_columns_the_lane_tabs_become_arrows(self):
        got = lines(self.rows(59, 24, F.Theme(colour=False)))
        self.assertEqual(got[5].rstrip(), " ◂ In progress 5 ▸")
        self.key("right", (59, 24))
        self.assertEqual(lines(self.rows(59, 24))[5].rstrip(), " ◂ Review 5 ▸")

    def test_below_20_rows_the_strip_folds_into_the_band(self):
        self.key("resize", (80, 19))
        got = lines(self.rows(80, 19, F.Theme(colour=False)))
        self.assertEqual(got[1].rstrip(), " Board polish  █████░░░░░░░░░░░░░░░ ◉ 12 · 7/29 done · "
                                          "4 running · 7 blocked")
        self.assertTrue(got[2].startswith("  Backlog 5 │▌In progress 5▐│"))
        self.assertFalse(any("Needs you" in line for line in got))
        # Nothing is answered unseen: the answer keys do nothing there.
        self.key("1", (80, 19))
        self.key("e", (80, 19))
        self.assertEqual(self.state.board.drafts, {})
        self.assertIn("A taller window shows the questions", self.show(80, 19))

    def test_window_too_small(self):
        self.assertEqual(lines(self.rows(38, 10))[0].rstrip(), "Window too small")


class TuiBoardLooksIntendedTest(BoardTestCase):
    """A long title, an empty lane, an empty sprint, no question, many."""

    def test_long_title_wraps_once_and_is_cut(self):
        mockup_store(self.conn)
        title = "A very long title " + "that keeps going " * 12 + "END"
        db.add_task(self.conn, "demo", "long", title, priority="P0", sprint="Board polish",
                    writer=text_mask.USER)
        db.update_task(self.conn, "demo", "long", status="in_progress", writer=text_mask.USER)
        self.state = refresh(self.conn, State("demo"))
        got = lines(self.rows(80, 24, F.Theme(colour=False)))
        at = next(i for i, line in enumerate(got) if "A very long title" in line)
        self.assertEqual(got[at].rstrip(), "  ▶ P0 A very long title that keeps going that "
                                           "keeps going that keeps going")
        self.assertTrue(got[at + 1].startswith("        that keeps going"))
        self.assertTrue(got[at + 1].rstrip().endswith("…"))
        self.assertEqual(got[at + 2].rstrip(), "        pm")
        self.assertNotIn("END", "\n".join(got))
        self.assertTrue(got[6].rstrip().endswith("↓ 1 more"))  # the lane does not fit

    def test_empty_lane_empty_sprint_and_no_question(self):
        db.upsert_project(self.conn, "demo")
        db.add_sprint(self.conn, "demo", "Empty")
        db.start_sprint(self.conn, "demo", "Empty")
        self.state = refresh(self.conn, State("demo"))
        got = lines(self.rows(80, 24, F.Theme(colour=False)))
        self.assertEqual(got[0], tab_row(80, badge=0))
        self.assertEqual(got[1].rstrip(), " Empty  ░░░░░░░░░░░░░░░░░░░░ no tasks yet")
        self.assertEqual(got[2].rstrip(), "  ✓ Nothing waits on you.")
        self.assertEqual(got[4].rstrip(), "  No tasks in this sprint yet. s picks another sprint.")
        wide = lines(self.rows(160, 45, F.Theme(colour=False)))
        self.assertEqual(wide[3].rstrip(), " Blocked 0 ▸ Nothing is blocked.")
        self.assertIn("No tasks in this sprint yet.", wide[5])
        db.add_task(self.conn, "demo", "one", "The only task", sprint="Empty",
                    writer=text_mask.USER)
        self.state = refresh(self.conn, self.state)
        got = lines(self.rows(80, 24, F.Theme(colour=False)))
        self.assertEqual(got[4].rstrip(), "  Nothing in progress.")
        self.assertNotIn("Enter Open", got[23])
        self.assertIn("› ○ P1 The only task", self.key("left"))
        self.assertIn("Enter Open", self.show().split("\n")[23])

    def test_twelve_questions_page_with_brackets_and_keep_their_place(self):
        self.mockup()
        notes = []
        for _ in range(13):
            notes.append(lines(self.rows(80, 24))[5].strip("╚═ ╝"))
            self.key("]")
        self.assertEqual(notes[0], "[ ] Question 1 of 12")
        self.assertEqual(notes[11], "[ ] Question 12 of 12")
        self.assertEqual(notes[12], notes[11])  # the last stays the last
        for _ in range(12):
            self.key("[")
        self.assertIn(LAYOUT, self.show())
        wide = lines(self.rows(160, 45))
        self.assertTrue(wide[3].startswith("║ › " + LAYOUT))
        for _ in range(6):
            self.key("]")
        wide = lines(self.rows(160, 45))
        self.assertIn("Question 7 of 12", wide[8])
        self.assertTrue(wide[4].startswith("║ › "))  # the one on show is in the middle


class TuiBoardKeysTest(BoardTestCase):
    """Moving and answering, against a temp store."""

    def test_lanes_and_cards_move_and_each_lane_scrolls_on_its_own(self):
        self.mockup()
        board = self.state.board
        self.assertEqual(board.lane, "in_progress")
        self.assertEqual(tui_board.selected(board).slug, "t37-validate-squad-scopes-2")
        self.key("down")
        shown = self.key("down")
        self.assertIn("› ▶ P1 Phone layout for lanes (2)", shown)
        self.assertIn("› ◆ P0 Migrate legacy sprint notes", self.key("right"))
        self.assertEqual(self.state.board.lane, "review")
        self.assertIn("› ▶ P1 Phone layout for lanes (2)", self.key("left"))
        # Arrows move; letters act: h j k l are not lane or card keys.
        for letter in "hjkl":
            self.assertIsNone(tui_board.handle_key(self.state, letter, 80, 24))
        for _ in range(4):
            self.key("right")
        self.assertEqual(self.state.board.lane, "blocked")
        self.key("right")  # the last lane stays
        self.assertEqual(self.state.board.lane, "blocked")
        # At 80x24 a lane shows five cards: the seventh scrolls into view.
        for _ in range(6):
            shown = self.key("down")
        self.assertIn("› ✖ P2 Auto-push pause banner (2)", shown)
        self.assertNotIn("Search tasks by title", shown)
        self.assertTrue(shown.split("\n")[6].rstrip().endswith("↑ 2"))
        self.assertEqual(self.state.board.scrolls["blocked"], 2)
        self.key("left")  # another lane keeps its own place
        self.assertEqual(self.state.board.scrolls.get("done", 0), 0)
        self.key("end")
        self.assertEqual(tui_board.selected(self.state.board).title,
                         "Run history in the task detail (2)")
        self.key("home")
        self.assertEqual(tui_board.selected(self.state.board).title, "Event log pagination")
        self.key("end")
        # Wide: the same selection, in its column, scrolled into view.
        self.assertIn("║› ✓ P2 Run history in the task detail ║", self.show(160, 30))
        self.key("pgup")
        self.assertLess(self.state.board.cursors["done"], 6)

    def test_selection_survives_a_poll(self):
        self.mockup()
        self.key("down")
        db.add_task(self.conn, "demo", "new", "A new first task", priority="P0",
                    sprint="Board polish", writer=text_mask.USER)
        db.update_task(self.conn, "demo", "new", status="in_progress", writer=text_mask.USER)
        self.state = refresh(self.conn, self.state)
        self.assertEqual(tui_board.selected(self.state.board).slug, "t17-board-favicon")
        state = tui_board.select(self.state, "t20-long-titles-wrap-cleanly", 80, 24)
        self.assertEqual((state.board.lane, tui_board.selected(state.board).title),
                         ("done", L20))

    def test_answer_in_the_strip_with_a_choice(self):
        self.mockup()
        self.assertIn("1-3 Answer", self.show())
        shown = self.key("2")
        self.assertIn(" Enter Send ", shown.split("\n")[23])
        self.assertIn("Esc Clear", shown.split("\n")[23])
        self.assertIn(("2", "accent bold reverse"), [(r.text, r.style) for r in self.rows(80, 24)[4]])
        self.key("2")  # again: picked no more
        self.assertNotIn("Enter Send", self.show().split("\n")[23])
        self.key("2")
        self.assertIn("Answer saved.", self.key("enter"))
        task = db.get_task(self.conn, "demo", "t00-layout-choice")
        events = db.list_events(self.conn, "demo", task_id=task["id"])
        answer = next(e["data"] for e in events if e["kind"] == "task_answer")
        self.assertEqual(answer["answers"][0]["selected"], ["Columns"])
        self.assertEqual(self.state.board.questions[0]["task"]["slug"],
                         "t29-keyboard-shortcuts-for-l")
        self.assertIn("Needs you 11", self.show())
        self.assertIn("Board 11", self.show().split("\n")[0])

    def test_answer_in_your_own_words_with_the_box_rule(self):
        self.sprint()
        self.task("decision", title="Pick the layout")
        needs_ask.ask(self.conn, "demo", "decision", {"questions": [
            {"header": "Layout", "question": "Which layout?", "multi_select": True,
             "options": [{"label": "Cards", "description": "Use columns"},
                         {"label": "List", "description": "Use rows"}]},
            {"header": "Density", "question": "How dense?", "options": [
                {"label": "Compact", "description": "Less space"},
                {"label": "Roomy", "description": "More space"}]},
        ]})
        self.state = refresh(self.conn, State("demo"))
        self.assertIn("Pick the layout — Which layout?", self.show())
        self.assertIn("Question 1 of 1, part 1 of 2", self.show())
        self.key("1")
        self.key("2")  # several choices: both stay picked
        self.assertIn("How dense?", self.key("]"))
        self.key("2")
        shown = self.key("e")  # words replace the choice of a one-answer part
        self.assertIn("Your words", shown)
        self.assertTrue(tui_board.modal(self.state))
        for ch in "q?br":  # shell keys are text while the box is open
            self.key(ch)
        self.assertEqual(self.state.screen, "b")
        shown = self.key("esc")  # leave the box, keep the draft
        self.assertIn("“q?br”", shown)
        self.assertFalse(tui_board.modal(self.state))
        self.key("e")
        self.key("!")
        self.assertIn("Answer saved.", self.key("enter"))  # Enter sends from the box
        task = db.get_task(self.conn, "demo", "decision")
        events = db.list_events(self.conn, "demo", task_id=task["id"])
        answer = next(e["data"] for e in events if e["kind"] == "task_answer")
        self.assertEqual(answer["answers"][0]["selected"], ["Cards", "List"])
        self.assertEqual(answer["answers"][1]["selected"], [])
        self.assertEqual(answer["answers"][1]["other"], "q?br!")
        self.assertIn("q?br!", task["notes"])
        self.assertIn("✓ Nothing waits on you.", self.show())

    def test_esc_clears_a_draft_and_a_draft_survives_paging(self):
        self.mockup()
        self.key("3")
        self.key("]")
        self.key("[")
        self.assertIn(("3", "accent bold reverse"), [(r.text, r.style) for r in self.rows(80, 24)[4]])
        self.key("esc")
        self.assertEqual(self.state.board.drafts, {})
        self.assertIsNone(tui_board.handle_key(self.state, "esc", 80, 24))

    def test_merge_and_drop_ask_to_confirm_with_y(self):
        self.sprint()
        for choice, warning in (("1", "asks for the work to be merged"),
                                ("3", "Drop the unmerged work")):
            with self.subTest(choice=choice):
                slug = "review-" + choice
                self.task(slug, "review", owner="you", branch="pm/" + slug)
                self.state = refresh(self.conn, State("demo"))
                self.assertIn("Merge this?", self.show())
                self.key(choice)
                shown = self.key("enter")
                self.assertIn(warning, shown)
                # The warning wraps in the strip; its keys are never cut.
                self.assertIn("y Send anyway  Esc Cancel", "".join(shown.split("\n")[3:5]))
                self.assertEqual(" y Send anyway  Esc Cancel", shown.split("\n")[23].rstrip())
                self.assertTrue(tui_board.modal(self.state))  # no "? Keys"; n cancels
                self.assertEqual(tui_board.handle_key(self.state, "enter", 80, 24),
                                 (self.state, ()))
                self.key("n")
                self.assertEqual(self.state.screen, "b")
                self.assertNotIn(warning, self.show())
                self.assertIn(warning, self.key("enter"))
                self.assertEqual(db.get_task(self.conn, "demo", slug)["owner"], "you")
                self.key("esc")
                self.assertNotIn(warning, self.show())
                self.assertIn(warning, self.key("enter"))
                self.assertIn("Answer saved.", self.key("y"))
                self.assertEqual(db.get_task(self.conn, "demo", slug)["owner"], "pm")

    def test_a_changed_question_is_not_answered(self):
        self.sprint()
        self.task("review", "review", owner="you", branch="pm/review")
        self.state = refresh(self.conn, State("demo"))
        self.key("1")
        self.key("enter")
        db.update_task(self.conn, "demo", "review", branch="pm/replacement",
                       writer=text_mask.USER)
        self.assertIn("Question changed. Read it again.", self.key("y"))
        self.assertEqual(db.get_task(self.conn, "demo", "review")["owner"], "you")

    def test_a_refused_answer_says_why_and_keeps_the_draft(self):
        self.sprint()
        self.task("stuck", "blocked", owner="worker", notes="Waiting on a decision from you.")
        self.state = refresh(self.conn, State("demo"))
        self.key("1")  # "Answer it" needs your words
        self.assertIn("needs your words", self.key("enter"))
        self.assertTrue(self.state.board.drafts)

    def test_enter_opens_the_card_as_a_sheet_and_it_scrolls(self):
        self.sprint()
        self.task("long", title="Long title " + "界" * 64 + " title ending",
                  notes="Notes marker",
                  detail="Detail marker\n\x1b]0;forbidden\nq\x07" + "Content\n" * 32)
        self.state = refresh(self.conn, State("demo"))
        self.assertNotIn("title ending", self.show())
        detail = self.key("enter")
        self.assertEqual(self.state.sheet.ref, "long")
        self.assertIn("title ending", detail)
        self.assertIn("Detail marker", detail)
        self.assertIn("↑↓ Scroll", detail.split("\n")[23])
        self.assertIn("Esc Close", detail.split("\n")[23])
        for _ in range(60):
            detail = self.key("down")
        self.assertIn("Notes marker", detail)
        self.assertNotIn("forbidden", detail)
        self.assertIn("Long title", self.key("esc"))
        self.assertIsNone(self.state.sheet)
        self.assertEqual(tui_board.selected(self.state.board).slug, "long")

    def test_sprint_and_project_pickers(self):
        self.sprint()
        self.task("first")
        self.state = refresh(self.conn, State("demo"))
        self.assertIn("Pick a sprint", self.key("s"))
        self.key("down")
        self.key("down")
        empty = self.key("enter")
        self.assertIn(" Empty sprint ", empty)
        self.assertNotIn("first", empty)
        db.upsert_project(self.conn, "second")
        db.add_task(self.conn, "second", "other", "Second project's task",
                    writer=text_mask.USER)
        self.assertIn("Pick a project", self.key("p"))
        self.key("down")
        picked = self.key("enter")
        self.assertIn("Second project's task", picked)
        self.assertTrue(picked.split("\n")[0].rstrip().endswith("second"))

    def test_badge_follows_the_questions_on_every_screen(self):
        self.mockup()
        self.key("a")
        self.assertEqual(self.state.screen, "a")
        self.assertEqual(tui_board.badge(self.state), 12)
        db.update_task(self.conn, "demo", "t24-gc-dry-run-output", owner="pm",
                       status="backlog", writer=text_mask.USER)
        self.state = refresh(self.conn, self.state)
        self.assertEqual(tui_board.badge(self.state), 11)

    def test_no_agent_action_is_offered(self):
        self.mockup()
        offered = " ".join(k + " " + w for k, w in tui_board.HELP)
        for width in (60, 80, 160):
            offered += " ".join(" ".join(map(str, e[:2]))
                                for e in tui_board.SCREEN.key_bar(self.state, width))
        for word in ("Merge", "Start", "Stop", "Launch", "Run", "Worker", "Close the sprint"):
            self.assertNotIn(word, offered)
        for word in ("Move card", "Status", "Filter"):
            self.assertIn(word, offered)

    def test_200_task_scroll_stays_inside_a_frame_budget(self):
        self.sprint()
        for i in range(200):
            self.task(f"item-{i:03}", title=f"Task {i:03}")
        initial = refresh(self.conn, State("demo"))
        # Measure CPU time so concurrent suites don't inflate frame costs.
        for width, height in ((80, 24), (120, 30), (160, 45)):
            self.state = initial
            durations = []
            for i in range(200):
                start = time.process_time()
                if i:
                    self.state, actions = handle_key(self.state, "down", width, height)
                    self.assertEqual(actions, ())
                rows = render(self.state, width, height, True)
                durations.append(time.process_time() - start)
            self.assertIn("Task 199", "\n".join(map(shell.row_text, rows)))
            p95 = sorted(durations)[189] * 1000
            self.assertLess(p95, 16.7, f"{width} columns p95 was {p95:.2f} ms")
            # The last card opened as a sheet over the lanes, scrolled.
            self.key("enter", (width, height))
            durations = []
            for i in range(40):
                start = time.process_time()
                self.state, _ = handle_key(self.state, "down" if i % 2 else "up", width, height)
                rows = render(self.state, width, height, True)
                durations.append(time.process_time() - start)
            self.assertIn("Task 199", "\n".join(map(shell.row_text, rows)))
            p95 = sorted(durations)[37] * 1000
            self.assertLess(p95, 16.7, f"{width} columns, sheet open: p95 was {p95:.2f} ms")


@unittest.skipUnless(shell.curses is not None, "requires curses and a Unix pty")
class TuiBoardPtyTest(unittest.TestCase):
    def test_answer_and_move_by_keyboard_in_the_real_app(self):
        terminal = shell.TuiPtyTest()
        terminal.setUp()
        self.addCleanup(terminal.doCleanups)
        with closing(db.connect(terminal.path)) as conn:
            db.add_task(conn, "demo", "z-task", "Keyboard task",
                        detail="Opened the task in the terminal.", writer=text_mask.USER)
            db.update_task(conn, "demo", "z-task", status="in_progress",
                           writer=text_mask.USER)
            db.add_task(conn, "demo", "choice", "Pick a colour", owner="you",
                        writer=text_mask.USER)
            needs_ask.ask(conn, "demo", "choice", {"questions": [{
                "header": "Colour", "question": "Which colour?",
                "options": [{"label": "Teal", "description": "Cool"},
                            {"label": "Amber", "description": "Warm"}]}]})
        with terminal.session(NO_COLOR="") as (child, master, _):
            out = terminal.read_until(master, b"Which colour?")
            self.assertIn(b"Needs you 1", out)
            os.write(master, b"2\r")  # pick Amber; Enter sends it
            terminal.read_until(master, b"Answer saved.")
            # xterm application-cursor Right, then Left: back on In progress.
            os.write(master, b"\x1bOC")
            terminal.read_until(master, b"Nothing waits for review.")
            os.write(master, b"\x1bOD")
            terminal.read_until(master, b"Keyboard task")
            os.write(master, b"\r")
            terminal.read_until(master, b"Opened the task in the terminal.")
            os.write(master, b"q")
            self.assertEqual(terminal.wait_for_exit(child, master), 0)
        with closing(db.connect(terminal.path)) as conn:
            task = db.get_task(conn, "demo", "choice")
            events = db.list_events(conn, "demo", task_id=task["id"])
        answer = next(e["data"] for e in events if e["kind"] == "task_answer")
        self.assertEqual(answer["answers"][0]["selected"], ["Amber"])


if __name__ == "__main__":
    unittest.main()
