"""The Roadmap screen against a real temporary store and the curses shell."""

from contextlib import closing, redirect_stderr, redirect_stdout
from dataclasses import replace
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from pmtool import cli, db, prefs, requests_store, roadmap, roadmap_order, roadmap_order_pm, roadmap_run
from pmtool import text_mask, tui_frame, tui_keys, tui_model
from scripts.board_shots import seed_roadmap
from pmtool.tui_model import State, handle_key, refresh
from pmtool.tui_render import render
from tests import test_tui_shell as shell


PROJECT = "demo"


class TuiRoadmapTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name) / "home"
        pm_home = home / "pmhome"
        self.path = pm_home / "pm.db"
        env = mock.patch.dict(os.environ, dict(shell.user_env(), HOME=str(home),
                              PM_HOME=str(pm_home), PM_DB=str(self.path)), clear=True)
        env.start()
        self.addCleanup(env.stop)
        # Exercise the real start/queue path and its store writes. Cut off
        # process creation even when a poll settles a run.
        spawn = mock.patch.object(roadmap_run, "_spawn")
        self.spawn = spawn.start()
        self.addCleanup(spawn.stop)
        self.conn = db.connect(self.path)
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, PROJECT)
        roadmap.set_vision(self.conn, PROJECT, "Make every goal clear.\nKeep the order visible.")
        for sprint, title in (("S1", "Started"), ("S2", "Foundation"), ("S3", "Follow-up")):
            db.add_sprint(self.conn, PROJECT, sprint)
            goal = roadmap.add_item(self.conn, PROJECT, title)
            roadmap.approve(self.conn, PROJECT, [goal["id"]])
            db.add_task(self.conn, PROJECT, title.lower(), title, sprint=sprint)
            roadmap.mark_planned(self.conn, PROJECT, goal["id"], sprint)
        db.start_sprint(self.conn, PROJECT, "S1")
        roadmap.add_item(self.conn, PROJECT, "Proposed idea", "A smaller goal.")
        roadmap.add_item(self.conn, PROJECT, "Another idea")
        self.state = refresh(self.conn, State(PROJECT, screen="r", repo_hint=os.getcwd()))

    def keys(self, *keys):
        for key in keys:
            self.state, actions = handle_key(self.state, key)
            for action in actions:
                self.state = action(self.conn, self.state)

    def screen_text(self, width=80, height=24):
        rows = render(self.state, width, height, False)
        return "\n".join(shell.row_text(row).rstrip() for row in rows)

    def order(self):
        return [item["id"] for item in roadmap.list_items(self.conn, PROJECT)
                if item["state"] != "removed"]

    def sprints(self):
        return [row["name"] for row in db.list_sprints(self.conn, PROJECT)]

    def assert_cli_view(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["-p", PROJECT, "--json", "roadmap", "show"])
        self.assertEqual(code, 0, err.getvalue())
        self.assertEqual(self.state.roadmap.view, json.loads(out.getvalue()))

    def test_tabs_vision_and_goal_sheet(self):
        self.assert_cli_view()
        text = self.screen_text()
        self.assertIn("› #4 Proposed idea", text)
        self.assertIn("Proposed 2▐│ Approved 0 │ Planned 3 │ Removed 0", text)
        self.keys("v")
        self.assertIn("Make every goal clear.", self.screen_text())
        self.assertIn("Keep the order visible.", self.screen_text())
        self.keys("esc", "right", "right")
        self.assertIn("› #1 Started", self.screen_text())
        self.keys("down", "enter")
        self.assertEqual(self.state.sheet, tui_frame.Sheet("r", "goal", "2"))
        for width, height, x in ((80, 24, 2), (160, 45, 84)):
            rows = render(self.state, width, height, True)
            self.assertTrue(shell.row_text(rows[1])[x:].startswith("╔═ Goal ═"))
            self.assertIn("#2 Foundation", shell.row_text(rows[2]))
            self.assertTrue(all("dim" in r.style for r in rows[2][:1]))
            self.assertIn("Esc Close", shell.row_text(rows[-1]))
        self.keys("esc", "left", "left", "enter")
        self.assertIn("A smaller goal.", self.screen_text())

    def test_approval_unapproval_removal_and_restore(self):
        self.keys("p")
        self.assertIn("The PM can now plan this goal.", self.screen_text())
        self.assertIn("Esc Back", self.screen_text(20, 4))
        self.assertEqual(roadmap.get_item(self.conn, PROJECT, 4)["state"], "proposed")
        self.keys("n", "p", "y")
        self.assertEqual(roadmap.get_item(self.conn, PROJECT, 4)["state"], "approved")
        self.assertIn("Not seen by the PM yet", self.screen_text())
        roadmap.ack(self.conn, PROJECT, [4], note="In the next plan")
        self.state = refresh(self.conn, self.state)
        self.assertIn("PM saw it: In the next plan", self.screen_text())
        self.keys("u")
        self.assertEqual(roadmap.get_item(self.conn, PROJECT, 4)["state"], "proposed")
        self.keys("x")
        self.assertIn("It leaves the roadmap and is kept in Removed goals.", self.screen_text())
        self.assertEqual(roadmap.get_item(self.conn, PROJECT, 4)["state"], "proposed")
        self.keys("esc", "x", "y", "h")
        self.assertEqual(self.order(), [1, 2, 3, 5])
        self.assertIn("› #4 Proposed idea", self.screen_text())
        self.assertIn("R Restore", self.screen_text())
        self.keys("R")
        self.assertEqual(self.order(), [1, 2, 3, 5, 4])
        self.assertIn("Restored as a proposed goal.", self.screen_text())
        self.assert_cli_view()

    def test_stale_confirmation_does_not_approve_an_edited_goal(self):
        self.keys("p")
        roadmap.update_item(self.conn, PROJECT, 4, title="Different goal")
        self.state = refresh(self.conn, self.state)
        self.keys("y")
        self.assertIn("The goal changed.", self.screen_text())
        self.assertEqual(roadmap.get_item(self.conn, PROJECT, 4)["state"], "proposed")

    def test_started_goal_uses_the_boards_refusals(self):
        before = db.latest_event_id(self.conn, PROJECT)
        self.keys("right", "right", "m", "d")
        self.assertIn("only goals that have not started can be moved",
                      " ".join(self.screen_text().split()))
        for key, refused in (("x", "removed"), ("p", "approved again"), ("u", "unapproved")):
            self.keys(key)
            self.assertIn(f"so it can't be {refused}", " ".join(self.screen_text().split()))
        self.assertEqual(self.order(), [1, 2, 3, 4, 5])
        self.assertEqual(db.latest_event_id(self.conn, PROJECT), before)

    def test_move_up_down_top_position_and_undo(self):
        self.keys("down", "m", "u")
        self.assertEqual(self.order(), [1, 2, 3, 5, 4])
        self.keys("m", "d")
        self.assertEqual(self.order(), [1, 2, 3, 4, 5])
        self.keys("m", "t")
        self.assertEqual(self.order(), [1, 5, 2, 3, 4])
        self.keys("m", "n", "a", "\n")
        self.assertIn("Enter a positive whole number.", self.screen_text())
        self.keys("\x7f", "4", "\n")
        self.assertEqual(self.order(), [1, 2, 3, 5, 4])
        self.keys("z")
        self.assertEqual(self.order(), [1, 5, 2, 3, 4])
        self.assertIn("Put back the order from before the move.", self.screen_text())
        self.assert_cli_view()

    def test_move_warns_before_reordering_sprints_and_undo_restores_both(self):
        db.update_task(self.conn, PROJECT, "follow-up", depends_on=["foundation"])
        self.keys("right", "right", "down", "down", "m", "u")
        self.assertIn("S3 builds on S2", self.screen_text())
        self.assertIn("y Move anyway  Esc Cancel", self.screen_text())
        self.assertEqual(self.sprints(), ["S1", "S2", "S3"])
        self.keys("n", "m", "u", "y")
        self.assertEqual(self.order(), [1, 3, 2, 4, 5])
        self.assertEqual(self.sprints(), ["S1", "S3", "S2"])
        self.assertIn("The PM hasn't seen the new order yet", self.screen_text())
        roadmap_order_pm.ack(self.conn, PROJECT, "I'll follow the new order")
        self.state = refresh(self.conn, self.state)
        self.assertIn("The PM saw the new order (I'll follow the new order)", self.screen_text())
        self.keys("z")
        self.assertEqual(self.order(), [1, 2, 3, 4, 5])
        self.assertEqual(self.sprints(), ["S1", "S2", "S3"])
        self.assert_cli_view()

    def test_changed_dependency_reopens_warning_and_newer_move_refuses_undo(self):
        db.update_task(self.conn, PROJECT, "follow-up", depends_on=["foundation"])
        self.keys("right", "right", "down", "down", "m", "u")
        db.add_task(self.conn, PROJECT, "another", "Extra work",
                    sprint="S3", depends_on=["foundation"])
        self.keys("y")
        self.assertIn("another depends on foundation", " ".join(self.screen_text().split()))
        self.assertEqual(self.sprints(), ["S1", "S2", "S3"])
        self.keys("y")
        roadmap_order.move(self.conn, PROJECT, 5, by_step=-1)
        self.keys("z")
        self.assertIn("the goals were moved again", self.screen_text())
        self.assertEqual(self.order(), [1, 3, 2, 5, 4])

    def test_write_reply_and_structured_answers_use_the_owner_run(self):
        self.keys("w", *"a q ? r", "\n")
        self.spawn.assert_called_once()
        self.assertEqual(roadmap.list_messages(self.conn, PROJECT)[0]["body"], "a q ? r")
        self.assertIn("Sent to the product owner.", self.screen_text())
        roadmap.say(self.conn, PROJECT, "I can propose a smaller first sprint.", by=roadmap.OWNER)
        self.state = refresh(self.conn, self.state)
        self.assertIn("I can propose a smaller first sprint.", self.screen_text())
        self.assertIn("a q ? r", self.screen_text())
        self.keys("esc")
        self.assertNotIn("a q ? r", self.screen_text())
        self.keys("d")
        self.assertIn("a q ? r", self.screen_text())

        roadmap.ask(self.conn, PROJECT, [
            {"header": "Scope", "question": "Which parts matter?",
             "multi_select": True,
             "options": [{"label": "Core", "description": "What ships first"},
                         {"label": "Docs"}]},
            {"header": "Timing", "question": "When should it ship?",
             "options": [{"label": "Today"}, {"label": "Tomorrow"}]},
        ])
        self.state = refresh(self.conn, self.state)
        self.keys("f", "\n")
        self.assertIn("Pick an option or enter Other.", self.screen_text())
        self.keys("1", "2", "\n", "1", "o", *"Next week", "\n", "\n")
        self.assertEqual(self.spawn.call_count, 2)
        answer = roadmap.list_messages(self.conn, PROJECT)[-1]
        self.assertEqual((answer["author"], answer["kind"]), ("you", "answers"))
        first, second = answer["data"]["answers"]
        self.assertEqual(first["selected"], ["Core", "Docs"])
        self.assertEqual((second["selected"], second["other"]), ([], "Next week"))
        self.assertIn("Next week", self.screen_text())
        self.assert_cli_view()

    def test_dialogue_opens_at_latest_and_scrolls_to_the_first_turn(self):
        roadmap.say(self.conn, PROJECT, "First message", by=roadmap.YOU)
        for i in range(12):
            roadmap.say(self.conn, PROJECT, f"Earlier reply {i}", by=roadmap.OWNER)
        self.state = refresh(self.conn, self.state)
        self.keys("w", *"Latest message", "enter")
        self.assertIn("Latest message", self.screen_text())
        self.assertIn("Sent to the product owner.", self.screen_text())
        self.assertNotIn("First message", self.screen_text())
        self.keys("home")
        self.assertIn("First message", self.screen_text())
        self.assertNotIn("Latest message", self.screen_text())
        self.keys("end", "esc")
        self.assertIn("Latest message", self.screen_text())

    def test_start_from_vision_and_reject_a_stale_question_form(self):
        self.keys("s")
        self.spawn.assert_called_once()
        question = [{"header": "Scope", "question": "First choice?",
                     "options": [{"label": "Core"}, {"label": "Docs"}]}]
        roadmap.ask(self.conn, PROJECT, question)
        self.state = refresh(self.conn, self.state)
        self.keys("f", "1")
        roadmap.say(self.conn, PROJECT, "Already replied on the board.")
        roadmap.ask(self.conn, PROJECT, question)
        self.keys("\n")
        self.spawn.assert_called_once()
        self.assertIn("The questions changed.", self.screen_text())
        self.assertEqual(roadmap.view(self.conn, PROJECT)["questions"]["round"], 2)

    def test_edit_vision_keeps_draft_and_uses_user_writer(self):
        self.keys("e", "ctrl+u", tui_keys.Paste("界line\nnew"), "left", "!")
        self.keys("esc", "e", "end", "ctrl+o", *"third")
        with mock.patch.object(roadmap, "set_vision", wraps=roadmap.set_vision) as save:
            self.keys("enter")
        save.assert_called_once_with(self.conn, PROJECT, "界line\nne!w\nthird",
                                     by=roadmap.YOU, writer=text_mask.USER)
        self.assertIn("Vision saved.", self.screen_text())
        self.assertEqual(roadmap.view(self.conn, PROJECT)["vision"], "界line\nne!w\nthird")

    def test_edit_vision_refuses_a_concurrent_write(self):
        self.keys("e", "ctrl+u", *"My vision")
        roadmap.set_vision(self.conn, PROJECT, "From the board")
        self.keys("enter")
        self.assertIn("The vision changed.", self.screen_text())
        self.assertIn("My vision", self.screen_text())
        self.assertEqual(roadmap.view(self.conn, PROJECT)["vision"], "From the board")
        self.keys("esc", "e")
        self.assertIn("From the board", self.screen_text())

    def test_filter_and_tab_focus(self):
        self.keys("/", *"#5", "enter")
        self.assertIn("› #5 Another idea", self.screen_text())
        self.assertNotIn("#4 Proposed idea", self.screen_text())
        self.keys("esc", "tab", "tab", "tab", "tab")
        self.assertIn("Enter Open", self.screen_text())
        self.keys("enter")
        self.assertEqual(self.state.roadmap.mode, "dialogue")
        self.keys("esc", "left", "left", "left")
        self.assertIn("› #4 Proposed idea", self.screen_text())

    def test_n_asks_the_pm_from_the_roadmap_through_the_shared_route(self):
        prefs.set_pref(self.conn, "project", "assistant.enabled", False, PROJECT)
        self.keys("n")
        self.assertEqual(self.state.screen, "a")
        self.keys(*"Ask about qra?", "esc", "r", "n", "enter")
        request, = requests_store.list_requests(self.conn, PROJECT)
        self.assertEqual(request["body"], "Ask about qra?")
        self.assertIn("Request #1 sent.", self.screen_text())
        self.assertEqual(self.state.roadmap.mode, "goals")

    def test_data_cannot_become_terminal_controls_or_keys(self):
        screen = self.state.roadmap
        view = {**screen.view, "vision": shell.HOSTILE + " q py my"}
        self.state = replace(self.state, roadmap=replace(screen, view=view))
        self.keys("v")
        text = self.screen_text(40, 10)
        self.assertIn("Visible", text)
        self.assertIn("界é q py my", text)
        self.assertNotIn("EVIL TITLE", text)
        self.assertNotIn("\x1b", text)
        self.assertEqual(roadmap.get_item(self.conn, PROJECT, 4)["state"], "proposed")
        self.assertIs(self.state, refresh(self.conn, self.state))


MOCKUPS = (Path(__file__).resolve().parents[1] /
           "docs/spikes/tui-design-mockups-screens.md")


def roadmap_mockups():
    section = MOCKUPS.read_text().split("## Design B: Lanes", 1)[1]
    section = section.split("### Roadmap", 1)[1].split("### Help", 1)[0]
    return [block.split("```", 1)[0].splitlines()
            for block in section.split("```text\n")[1:]]


class TuiRoadmapDesignTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        conn = db.connect(Path(temp.name) / "test.db")
        self.addCleanup(conn.close)
        db.upsert_project(conn, PROJECT)
        seed_roadmap(conn, PROJECT)
        # The drawing uses an abbreviated acknowledgement and one Ask badge.
        roadmap.ack(conn, PROJECT, [2], note="after Phones", by=roadmap.PM)
        with mock.patch.object(roadmap_run, "state", return_value={
                "state": "idle", "queued": False, "error": ""}):
            self.state = refresh(conn, State(PROJECT, screen="r"))
        board, ask, road = tui_model.SCREENS
        badges = mock.patch.object(tui_model, "SCREENS", (board, replace(
            ask, badge=lambda _: 1), road))
        badges.start()
        self.addCleanup(badges.stop)

    def assert_fills(self, rows, width, height):
        self.assertEqual(len(rows), height)
        self.assertEqual([sum(run.width for run in row) for row in rows],
                         [width] * (height - 1) + [width - 1])
        self.assertTrue(all(tui_frame.width_of(shell.row_text(row)) ==
                            sum(run.width for run in row) for row in rows))

    def test_overview_matches_both_full_mockups_with_colour_mono_and_ascii(self):
        for (width, height), expected in zip(((80, 24), (160, 45)), roadmap_mockups(),
                                             strict=True):
            for theme in (tui_frame.Theme(), tui_frame.Theme(False),
                          tui_frame.Theme(False, True)):
                with self.subTest(size=(width, height), theme=theme):
                    rows = render(self.state, width, height, theme)
                    self.assert_fills(rows, width, height)
                    lines = list(map(shell.row_text, rows))
                    lines[-1] += " "
                    if theme.ascii:
                        self.assertTrue(all(line.isascii() for line in lines))
                    self.assertEqual(lines, [row.translate(tui_frame.ASCII)
                                             if theme.ascii else row for row in expected])
                    styles = {word for row in rows for run in row for word in run.style.split()}
                    for word in ("you", "done") if width == 160 else ("you",):
                        self.assertEqual(word in styles, theme.colour)
                    self.assertIn("reverse", styles)

    def test_wide_legend_and_selected_row_styles(self):
        rows = render(self.state, 160, 45, True)
        legend = {"p Approve · x Remove": "you", "PM saw it: after Phones": "done",
                  "Sprint Phones (planned)": "dim"}
        for text, style in legend.items():
            matching = [run for row in rows for run in row if text in run.text]
            self.assertTrue(matching)
            self.assertTrue(all(style in run.style.split() for run in matching))
        self.assertTrue(any("reverse" in run.style.split() and "#3 Edits" in run.text
                            for run in rows[3]))

    def test_fallback_and_overlays_fill_the_window(self):
        for width, height in ((80, 24), (160, 45), (60, 20), (39, 10), (38, 9)):
            look = tui_frame.Theme(False, True)
            for key in (None, "enter", "d", "w", "e", "p"):
                with self.subTest(size=(width, height), key=key):
                    state = self.state if key is None else handle_key(
                        self.state, key, width, height)[0]
                    rows = render(state, width, height, look)
                    self.assert_fills(rows, width, height)
                    self.assertTrue(all(shell.row_text(row).isascii() for row in rows))
        lines = list(map(shell.row_text, render(self.state, 59, 19, False)))
        self.assertIn("Proposed 2 ▸", lines[2])
        self.assertNotIn("Edits wait", "\n".join(lines))
        self.assertNotIn("Open the dialogue", "\n".join(lines))


@unittest.skipUnless(shell.curses is not None, "requires curses and a Unix pty")
class TuiRoadmapKeyboardPtyTest(unittest.TestCase):
    def test_approve_a_goal_and_answer_the_product_owner_with_keys_only(self):
        terminal = shell.TuiPtyTest()
        self.addCleanup(terminal.doCleanups)
        terminal.setUp()
        with closing(db.connect(terminal.path)) as conn:
            roadmap.ask(conn, PROJECT, [{
                "header": "Scope", "question": "Which part ships first?",
                "options": [{"label": "Core"}, {"label": "Docs"}],
            }])
        with terminal.session(NO_COLOR="", PM_TUI_ASCII="1") as (child, master, _):
            terminal.read_until(master, b"Board")
            os.write(master, b"r")
            terminal.read_until(master, b"p Approve")
            os.write(master, b"p")
            terminal.read_until(master, b"The PM can now plan this goal.")
            os.write(master, b"y")
            terminal.read_until(master, b"Not seen by the PM yet")
            os.write(master, b"df")
            terminal.read_until(master, b"Next or send")
            os.write(master, b"1\r")
            terminal.read_until(master, b"The assistant is turned off")
            with closing(db.connect(terminal.path)) as conn:
                self.assertEqual(roadmap.get_item(conn, PROJECT, 1)["state"], "approved")
                self.assertIsNotNone(roadmap.view(conn, PROJECT)["questions"])
                prefs.set_pref(conn, "project", "assistant.enabled", True, PROJECT)
            os.write(master, b"\r")
            terminal.read_until(master, b"Answered: Core")
            os.write(master, b"q")
            self.assertEqual(terminal.wait_for_exit(child, master), 0)
        with closing(db.connect(terminal.path)) as conn:
            answer = roadmap.list_messages(conn, PROJECT)[-1]
            self.assertEqual((answer["author"], answer["kind"]), ("you", "answers"))
            self.assertEqual(answer["data"]["answers"][0]["selected"], ["Core"])
            self.assertIsNone(roadmap.view(conn, PROJECT)["questions"])
