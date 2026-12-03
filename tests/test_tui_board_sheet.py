"""The Board's task sheet and the actions on a card (pm tui, design B).

The sheet against the "An opened task" drawings of
docs/spikes/tui-design-mockups-screens.md at 80x24 and 160x45, and every
action against a temp store: what it writes, and each way it is refused.
"""

from contextlib import closing
from datetime import timedelta
import os
import re
import unittest
from unittest import mock

from pmtool import comments, db, needs_ask, text_mask, tui_board, tui_board_sheet as sheet
from pmtool import tui_frame as F, tui_keys
from pmtool.routes import HTTPError
from pmtool.tui_model import State, refresh
from tests import test_tui_shell as shell
from tests.test_tui_board import (DOC, NOW, THEMES, BoardTestCase, lines, mockup_store,
                                  tab_row)


T06 = "t06-retro-summary-when-a-spr"
LABELS = ["bug", "found-by-worker", "needs design", "perf", "ux"]


def task_mockups():
    """Design B's opened task, at 80x24 and 160x45, as drawn."""
    text = DOC.read_text(encoding="utf-8")
    part = text.split("## Design B: Lanes", 1)[1].split("### An opened task", 1)[1]
    part = part.split("### Ask the PM", 1)[0]
    return [block.split("\n") for block in re.findall(r"```text\n(.*?)\n```", part, re.S)]


def events(conn, slug, kind):
    task = db.get_task(conn, "demo", slug)
    return [e for e in db.list_events(conn, "demo", task_id=task["id"]) if e["kind"] == kind]


class SheetTestCase(BoardTestCase):
    def drawn(self, labels=False):
        """The mockups' project with task 6 as the drawing shows it."""
        mockup_store(self.conn)
        db.update_task(self.conn, "demo", T06, detail="Demo task 6.",
                       labels=LABELS if labels else [], writer=text_mask.USER)
        comments.add_comment(self.conn, "demo", T06, "Keep the carried count, drop the chart.",
                             writer=text_mask.USER)
        day = (NOW - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self.conn:
            self.conn.execute("UPDATE comments SET created = '2026-12-03T04:18:22Z'")
            self.conn.execute("UPDATE tasks SET updated = ? WHERE slug = ?", (day, T06))
        self.state = refresh(self.conn, State("demo"))

    def open(self, slug):
        self.state, actions = sheet.open_sheet(self.state, slug)
        for action in actions:
            self.state = action(self.conn, self.state)

    def keys(self, *keys, size=None):
        for key in keys:
            shown = self.key(key, size)
        return shown

    def notice(self):
        return self.state.board.notice

    def small(self):
        """A sprint with one card selected in Backlog, owned by the PM."""
        self.sprint()
        self.task("card", title="The card")
        self.state = refresh(self.conn, State("demo"))
        self.key("left")


class TuiSheetMockupTest(SheetTestCase):
    def setUp(self):
        super().setUp()
        self.task80, self.task160 = task_mockups()

    def test_80x24_matches_the_drawing_in_every_theme(self):
        self.drawn()
        self.open(T06)
        want = self.task80
        for theme in THEMES:
            with self.subTest(theme=theme):
                got = lines(self.rows(80, 24, theme))
                expect = [r.translate(F.ASCII) for r in want] if theme.ascii else want
                tabs = tab_row(80)
                self.assertEqual(got[0], tabs.translate(F.ASCII) if theme.ascii else tabs)
                self.assertEqual(got[1:20], expect[1:20])
                # The drawing leaves rows 20-21 blank and says "Lines 1-18 of
                # 21"; its sheet has 20 rows of room, so the app shows lines
                # 1-20: the Runs heading and "No runs yet." come up.
                self.assertIn("─ Runs ─".translate(F.ASCII) if theme.ascii else "─ Runs ─",
                              got[20])
                self.assertIn("No runs yet.", got[21])
                self.assertEqual(got[22], expect[22].replace("1-18 of 21", "1-20 of 21"))
                self.assertEqual(got[23], expect[23])

    def test_80x24_styles(self):
        self.drawn()
        self.open(T06)
        rows = self.rows(80, 24)

        def style(y, text):
            return {r.style for r in rows[y] if text in r.text}

        self.assertEqual(style(0, "Board"), {"accent bold reverse"})
        self.assertTrue(all("dim" in r.style.split() for r in rows[2][:1]))  # the board, dim
        self.assertTrue(all("dim" in r.style.split() for r in rows[7][:1]))
        self.assertEqual(style(2, "║"), {"accent bold"})  # the sheet is on top, not dim
        self.assertEqual(style(1, "Task"), {"bold"})
        self.assertEqual(style(2, "Retro summary"), {"bold"})
        self.assertEqual(style(5, "◉"), {"you"})
        self.assertEqual(style(6, "1"), {"accent bold"})
        self.assertTrue(all("dim" not in r.style.split() for r in rows[23]))
        mono = self.rows(80, 24, F.Theme(colour=False))
        words = {w for value in mono for r in value for w in r.style.split()}
        self.assertFalse(words & set(F.COLOURS))

    def test_160x45_matches_the_drawing_with_the_comment_box_open(self):
        self.drawn(labels=True)
        self.open(T06)
        self.keys("c", *"Also keep the rework count.", size=(160, 45))
        got = lines(self.rows(160, 45, F.Theme(colour=False)))
        want = self.task160
        self.assertEqual([r[84:] for r in got[1:44]], [r[84:] for r in want[1:44]])
        # The board on the left, dim, as drawn; rows 4 and 5 list the next
        # questions in the web board's order (as the Board's own test says).
        for y in (*range(1, 4), *range(6, 44)):
            self.assertEqual(got[y][:84], want[y][:84], f"row {y}")
        self.assertEqual(got[0], tab_row(160))
        # While the box is open the key bar is the box's (the drawing kept
        # the sheet's own key bar under an open box).
        self.assertEqual(got[44].rstrip(), " Enter Post  Ctrl+O New line  Esc Keep the draft")
        self.key("esc", (160, 45))
        bar = lines(self.rows(160, 45))[44].rstrip()
        # "z Take back" shows only when the task has an answer to take back;
        # a task whose question waits on you has none, so it is not offered.
        self.assertEqual(bar, want[44].rstrip().replace("c Comment  z Take back",
                                                         "c Your draft"))

    def test_every_size_fills_the_window_with_the_sheet_box_and_menus(self):
        self.drawn(labels=True)
        self.open(T06)
        states = {"sheet": self.state}
        self.key("c")
        states["box"] = self.state
        self.key("esc")
        self.key("S")
        states["menu"] = self.state
        self.key("esc")
        self.key("esc")
        self.key("P")
        states["board menu"] = self.state
        self.key("esc")
        self.key("/")
        self.key("v")
        states["filter"] = self.state
        for name, state in states.items():
            self.state = state
            for width, height in ((80, 24), (100, 30), (120, 30), (160, 45), (60, 20),
                                  (59, 20), (80, 19), (39, 10), (200, 60)):
                for theme in THEMES:
                    with self.subTest(state=name, size=(width, height), theme=theme):
                        rows = self.rows(width, height, theme)
                        self.assert_fills(rows, width, height)
                        if theme.ascii:
                            self.assertTrue(all(line.isascii() for line in lines(rows)))


class TuiSheetKeysTest(SheetTestCase):
    def test_enter_opens_esc_closes_and_keeps_the_selection(self):
        self.drawn()
        self.key("down")
        self.assertIn("Board favicon", self.key("enter"))
        self.assertEqual(self.state.sheet, F.Sheet("b", "task", "t17-board-favicon"))
        self.assertIn("● running", self.show())  # its open run
        self.assertTrue(tui_board.SCREEN.render_sheet(self.state, 76, 22, F.Theme()))
        for key in ("s", "p", "/", "j"):  # the board's keys stay under the sheet
            self.key(key)
        self.assertEqual(self.state.board.picker, "")
        self.assertFalse(self.state.board.filtering)
        # A key the sheet does nothing with is not taken: the shell's n
        # opens Ask the PM over it, and b comes back to the sheet.
        self.assertIsNone(tui_board.handle_key(self.state, "x", 80, 24))
        self.key("n")
        self.assertEqual(self.state.screen, "a")
        self.key("esc")
        self.key("b")
        self.assertEqual(self.state.sheet, F.Sheet("b", "task", "t17-board-favicon"))
        self.key("esc")
        self.assertIsNone(self.state.sheet)
        self.assertEqual(tui_board.selected(self.state.board).slug, "t17-board-favicon")
        self.assertEqual(self.state.board.lane, "in_progress")

    def test_the_sheet_scrolls_and_stops_at_its_end(self):
        self.drawn()
        self.open(T06)
        self.assertIn("Lines 1-20 of 21", self.show())
        self.assertIn("Lines 2-21 of 21", self.keys("down", "down", "down"))
        self.assertIn("Lines 1-20 of 21", self.keys("home"))
        self.assertIn("Lines 2-21 of 21", self.keys("pgdn"))
        self.assertIn("Lines 1-20 of 21", self.keys("up"))
        self.assertIn("Lines 1-20 of 21", self.keys("k"))  # arrows scroll, letters act

    def test_a_question_in_the_sheet_is_answered_there(self):
        self.drawn()
        self.open(T06)
        self.assertEqual(self.state.board.ask, "task:t00-layout-choice")  # the strip's own
        self.key("3")  # Keep it
        self.assertIn("(•) Keep it", self.show())
        self.assertEqual(self.state.board.ask, "task:" + T06)
        self.assertIn("Answer saved.", self.key("enter"))
        answer = events(self.conn, T06, "task_answer")[-1]["data"]
        self.assertEqual(answer["answers"][0]["selected"], ["Keep it"])
        self.assertEqual(events(self.conn, "t00-layout-choice", "task_answer"), [])

    def test_move_with_angle_brackets_and_the_selection_follows(self):
        self.small()
        shown = self.key(">")
        self.assertIn("Moved The card to In progress", shown)
        task = db.get_task(self.conn, "demo", "card")
        self.assertEqual(task["status"], "in_progress")
        edit = events(self.conn, "card", "board_edit")[-1]["data"]
        self.assertEqual(edit["source"], "local-board")
        self.assertEqual(edit["changes"]["status"], {"old": "backlog", "new": "in_progress"})
        self.assertEqual(self.state.board.lane, "in_progress")
        self.assertEqual(tui_board.selected(self.state.board).slug, "card")
        self.key("<")
        self.assertEqual(db.get_task(self.conn, "demo", "card")["status"], "backlog")
        self.assertIn("The card is in the first lane already.", self.key("<"))
        for _ in range(4):
            self.key(">")
        self.assertEqual(db.get_task(self.conn, "demo", "card")["status"], "blocked")
        self.assertIn("The card is in the last lane already.", self.key(">"))

    def test_a_card_changed_since_it_was_drawn_is_not_written(self):
        self.small()
        db.update_task(self.conn, "demo", "card", priority="P0", writer=text_mask.USER)
        self.assertIn("Task changed. Look at it again.", self.key(">"))
        self.assertEqual(db.get_task(self.conn, "demo", "card")["status"], "backlog")
        self.assertIn("Moved The card to In progress", self.key(">"))  # drawn again: fine

    def test_a_card_that_went_is_not_written(self):
        self.small()
        db.delete_task(self.conn, "demo", "card")
        self.key("S")
        self.assertIn("Task no longer exists.", self.key("3"))

    def test_status_priority_and_owner_menus(self):
        self.small()
        shown = self.key("S")
        self.assertIn("Status", shown)
        self.assertIn("4 ✖ Blocked", shown)
        self.assertIn("now", shown)
        self.assertTrue(tui_board.modal(self.state))
        self.assertIn("1-5 Pick", shown.split("\n")[23])
        self.assertIn("Moved The card to Review", self.key("3"))
        self.assertEqual(db.get_task(self.conn, "demo", "card")["status"], "review")
        self.keys("P", "up")
        self.assertIn("Changed priority of The card to P0", self.key("enter"))
        self.assertEqual(db.get_task(self.conn, "demo", "card")["priority"], "P0")
        self.key("A")
        self.assertIn("Assigned The card to you", self.key("3"))
        self.assertEqual(db.get_task(self.conn, "demo", "card")["owner"], "you")
        self.key("A")
        self.assertIn("The card already has owner you", self.key("3"))
        self.key("P")
        self.assertFalse(self.key("esc").count("Priority"))
        self.assertEqual(self.state.board.menu, "")
        with mock.patch("pmtool.routes.tasks.apply_edit",
                        side_effect=HTTPError(400, "not now")):
            self.key("P")
            self.assertIn("Couldn't change priority of The card: not now", self.key("2"))
            self.key("S")
            self.assertIn("Couldn't move The card: not now", self.key("1"))
        self.key("P")
        db.update_task(self.conn, "demo", "card", owner="worker", writer=text_mask.USER)
        self.assertIn("Task changed. Look at it again.", self.key("2"))
        self.assertEqual(db.get_task(self.conn, "demo", "card")["priority"], "P0")

    def test_menus_and_moves_in_the_sheet(self):
        self.small()
        self.key("enter")
        self.key("S")
        self.assertIn("Moved The card to Done", self.key("5"))
        self.assertIn("· Done ·", self.show())  # the sheet read the task again
        self.assertIn("Moved The card to Review", self.key("<"))
        self.assertEqual(db.get_task(self.conn, "demo", "card")["status"], "review")
        self.key("esc")
        self.assertEqual(tui_board.selected(self.state.board).slug, "card")
        self.assertEqual(self.state.board.lane, "review")

    def test_comment_box_posts_as_you_and_keeps_a_draft(self):
        self.small()
        shown = self.key("c")  # from the board: the sheet opens with the box
        self.assertEqual(self.state.sheet.ref, "card")
        self.assertIn("Comment as you", shown)
        self.assertTrue(tui_board.modal(self.state))
        self.keys("q", "?", "b", "ctrl+o", *"two")  # shell keys are text here
        self.assertIsNotNone(self.state.sheet)
        shown = self.key("esc")
        self.assertNotIn("Comment as you", shown)
        self.assertIn("c Your draft", shown.split("\n")[23])
        self.assertIn("q?b", self.key("c"))  # the draft came back
        self.assertIn("Comment posted.", self.key("enter"))
        posted = comments.list_comments(self.conn, "demo", "card")
        self.assertEqual([(c["author"], c["body"]) for c in posted], [("you", "q?b\ntwo")])
        self.assertIn("q?b", self.show())
        self.assertNotIn("card", self.state.board.comments)
        self.assertIsNone(self.state.sheet.draft)

    def test_comment_refusals_keep_the_draft(self):
        self.small()
        self.key("c")
        self.assertIn("Write a comment first.", self.keys(" ", "enter"))
        self.key(tui_keys.Paste("x" * (16 * 1024 + 1)))
        self.assertIn("comment body is too long", self.key("enter"))
        self.assertIsNotNone(self.state.sheet.draft)
        self.key("ctrl+u")
        self.key("y")
        db.delete_task(self.conn, "demo", "card")
        self.assertIn("Task no longer exists.", self.key("enter"))
        self.assertEqual(self.state.sheet.draft.text, "y")

    def test_take_back_an_answer_and_its_refusals(self):
        self.sprint()
        self.task("mine", title="Mine to decide", owner="you")
        self.state = refresh(self.conn, State("demo"))
        self.assertIn("Couldn't take it back: task mine has no answer to take back",
                      self.key("z"))
        self.key("2")  # Hand it back to the PM
        self.assertIn("Answer saved.", self.key("enter"))
        self.assertEqual(db.get_task(self.conn, "demo", "mine")["owner"], "pm")
        self.assertIn("z Take back", self.show().split("\n")[23])
        shown = self.key("z")
        self.assertIn("Took back your answer on Mine to decide. It waits on you again.", shown)
        self.assertEqual(db.get_task(self.conn, "demo", "mine")["owner"], "you")
        self.assertEqual(len(events(self.conn, "mine", "task_answer_undo")), 1)
        self.assertIn("Needs you 1", shown)
        # Once the PM has read it, it stays (the board's own refusal), in
        # the sheet as on the board.
        self.key("2")
        self.key("enter")
        needs_ask.mark_read(self.conn, "demo", needs_ask.unread_for_pm(self.conn, "demo"))
        self.state = refresh(self.conn, self.state)
        self.assertNotIn("z Take back", self.show().split("\n")[23])
        refused = "Couldn't take it back: the PM has read your answer on mine already"
        self.assertIn(refused, self.key("z"))  # cut to the bar: the notice is whole
        self.assertIn("write to them instead", self.state.board.notice)
        self.key("enter")
        self.assertIn(refused, self.key("z"))
        self.assertEqual(len(events(self.conn, "mine", "task_answer_undo")), 1)

    def test_filter_narrows_the_lanes_and_esc_clears_it(self):
        self.drawn()
        shown = self.key("/")
        self.assertTrue(tui_board.modal(self.state))
        for ch in "squad":
            shown = self.key(ch)
        self.assertIn("│▌In progress 2▐│", shown)
        self.assertIn("Validate squad scopes (2)", shown)
        self.assertNotIn("Board favicon", shown)
        shown = self.key("enter")
        self.assertFalse(tui_board.modal(self.state))
        self.assertIn('/ "squad"', shown.split("\n")[23])
        self.assertIn('No card here matches "squad".', self.key("right"))

        self.key("left")
        shown = self.key("esc")
        self.assertIn("│▌In progress 5▐│", shown)
        self.assertIn("Board favicon", shown)
        # Typed in a lane with no match, the filter shows the first lane with one.
        self.keys("right", "right", "right")
        self.assertEqual(self.state.board.lane, "blocked")
        self.keys("/", *"squad", "esc")
        self.assertEqual(self.state.board.lane, "backlog")  # "Worker model per squad"
        self.key("right")
        self.keys("/", *"t17-board", "enter")  # the slug matches too; Enter keeps it
        self.assertEqual(tui_board.selected(self.state.board).slug, "t17-board-favicon")
        # Esc in the box puts back the filter you had, as on every screen.
        self.assertIn('/ "t17-board"', self.keys("/", *"zzz", "esc").split("\n")[23])
        self.assertEqual(tui_board.selected(self.state.board).slug, "t17-board-favicon")
        self.state = refresh(self.conn, replace_event(self.state))  # a poll keeps it
        self.assertEqual(self.state.board.cards["in_progress"][0].slug, "t17-board-favicon")


def replace_event(state):
    from dataclasses import replace
    return replace(state, board=replace(state.board, event=-1))


@unittest.skipUnless(shell.curses is not None, "requires curses and a Unix pty")
class TuiSheetPtyTest(unittest.TestCase):
    def test_open_move_comment_and_close_in_the_real_app(self):
        terminal = shell.TuiPtyTest()
        terminal.setUp()
        self.addCleanup(terminal.doCleanups)
        with closing(db.connect(terminal.path)) as conn:
            db.add_task(conn, "demo", "z-task", "Keyboard task",
                        detail="Opened the task in the terminal.", writer=text_mask.USER)
            db.update_task(conn, "demo", "z-task", status="in_progress",
                           writer=text_mask.USER)
        with terminal.session(NO_COLOR="") as (child, master, _):
            terminal.read_until(master, b"Keyboard task")
            os.write(master, b"\r")
            terminal.read_until(master, b"Opened the task in the terminal.")
            os.write(master, b">")
            terminal.read_until(master, b"Moved Keyboard task to Review")
            os.write(master, b"c")
            terminal.read_until(master, b"Comment as you")
            os.write(master, b"Typed in the sheet\r")
            terminal.read_until(master, b"Comment posted.")
            os.write(master, b"\x1b")
            terminal.read_until(master, b"Status, priority, owner")  # the board's key bar
            os.write(master, b"q")
            self.assertEqual(terminal.wait_for_exit(child, master), 0)
        with closing(db.connect(terminal.path)) as conn:
            self.assertEqual(db.get_task(conn, "demo", "z-task")["status"], "review")
            posted = comments.list_comments(conn, "demo", "z-task")
        self.assertEqual([(c["author"], c["body"]) for c in posted],
                         [("you", "Typed in the sheet")])


if __name__ == "__main__":
    unittest.main()
