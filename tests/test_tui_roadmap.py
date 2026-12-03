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

from pmtool import cli, db, roadmap, roadmap_order, roadmap_order_pm, roadmap_run
from pmtool.tui_model import State, handle_key, refresh
from pmtool.tui_render import render
from tests import test_tui_shell as shell


PROJECT = "demo"


@unittest.skipUnless(shell.curses is not None, "requires Unix terminal keys")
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
        return "\n".join(map(shell.row_text, rows))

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

    def test_vision_order_selected_goal_and_json_match(self):
        self.assert_cli_view()
        text = self.screen_text()
        self.assertIn("> 1. #1 [planned] Started | Sprint S1 (active)", text)
        self.assertLess(text.index("Started"), text.index("Foundation"))
        self.assertLess(text.index("Follow-up"), text.index("Proposed idea"))
        self.keys("v")
        self.assertIn("Make every goal clear.\nKeep the order visible.", self.screen_text())
        self.keys("\x1b", "j", "j", "j", "\n")
        self.assertIn("A smaller goal.", self.screen_text())
        self.assertIn("[proposed]", self.screen_text())

    def test_approval_and_removal_ask_once_and_show_pm_ack(self):
        self.keys("j", "j", "j", "p")
        self.assertIn("The PM can now plan this goal.", self.screen_text())
        self.assertIn("Esc Cancel", self.screen_text(20, 4))
        self.assertEqual(roadmap.get_item(self.conn, PROJECT, 4)["state"], "proposed")
        self.keys("n")
        self.assertEqual(roadmap.get_item(self.conn, PROJECT, 4)["state"], "proposed")
        self.keys("p", "y")
        self.assertEqual(roadmap.get_item(self.conn, PROJECT, 4)["state"], "approved")
        self.assertIn("Not seen by the PM yet", self.screen_text())
        roadmap.ack(self.conn, PROJECT, [4], note="In the next plan")
        self.state = refresh(self.conn, self.state)
        self.assertIn("Seen by the PM (In the next plan)", self.screen_text())
        self.keys("x")
        self.assertIn("It leaves the roadmap and is kept in Removed goals.", self.screen_text())
        self.assertEqual(roadmap.get_item(self.conn, PROJECT, 4)["state"], "approved")
        self.keys("\x1b", "x", "y")
        self.assertEqual(self.order(), [1, 2, 3, 5])
        self.keys("h")
        self.assertIn("#4 [removed] Proposed idea", self.screen_text())
        self.assert_cli_view()

    def test_stale_confirmation_does_not_approve_an_edited_goal(self):
        self.keys("j", "j", "j", "p")
        roadmap.update_item(self.conn, PROJECT, 4, title="Different goal")
        self.state = refresh(self.conn, self.state)
        self.keys("y")
        self.assertIn("The goal changed.", self.screen_text())
        self.assertEqual(roadmap.get_item(self.conn, PROJECT, 4)["state"], "proposed")

    def test_started_goal_cannot_move_or_be_removed_or_approved(self):
        before = db.latest_event_id(self.conn, PROJECT)
        self.keys("m", "d")
        self.assertIn("only goals that have not started can be moved",
                      " ".join(self.screen_text().split()))
        self.keys("x")
        self.assertIn("Only proposed or approved goals can be removed.", self.screen_text())
        self.keys("p")
        self.assertIn("Only proposed goals can be approved.", self.screen_text())
        self.assertEqual(self.order(), [1, 2, 3, 4, 5])
        self.assertEqual(db.latest_event_id(self.conn, PROJECT), before)

    def test_move_up_down_top_position_and_undo(self):
        self.keys("j", "j", "j", "j", "m", "u")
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
        self.keys("j", "j", "m", "u")
        self.assertIn("S3 builds on S2", self.screen_text())
        self.assertIn("n Cancel   y Move anyway", self.screen_text())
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
        self.keys("j", "j", "m", "u")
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
        self.keys(shell.curses.KEY_LEFT)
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

    def test_data_cannot_become_terminal_controls_or_keys(self):
        screen = self.state.roadmap
        view = {**screen.view, "vision": shell.HOSTILE + " q py my"}
        self.state = replace(self.state, roadmap=replace(screen, view=view))
        self.keys("v")
        text = self.screen_text(40, 10)
        self.assertIn("Visible\n界é q py my", text)
        self.assertNotIn("EVIL TITLE", text)
        self.assertNotIn("\x1b", text)
        self.assertEqual(roadmap.get_item(self.conn, PROJECT, 4)["state"], "proposed")
        self.assertIs(self.state, refresh(self.conn, self.state))


@unittest.skipUnless(shell.curses is not None, "requires curses and a Unix pty")
class TuiRoadmapKeyboardPtyTest(unittest.TestCase):
    def test_approve_a_goal_with_keys_only(self):
        terminal = shell.TuiPtyTest()
        self.addCleanup(terminal.doCleanups)
        terminal.setUp()
        with terminal.session(NO_COLOR="") as (child, master, _):
            terminal.read_until(master, b"Live")
            os.write(master, b"r")
            terminal.read_until(master, b"p Approve")
            os.write(master, b"p")
            terminal.read_until(master, b"y Approve")
            os.write(master, b"y")
            terminal.read_until(master, b"Not seen by the PM yet")
            os.write(master, b"q")
            self.assertEqual(terminal.wait_for_exit(child, master), 0)
        with closing(db.connect(terminal.path)) as conn:
            self.assertEqual(roadmap.get_item(conn, PROJECT, 1)["state"], "approved")
