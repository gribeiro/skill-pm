"""Ask the PM without a terminal or model process."""

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from pmtool import assistant, db, prefs, request_waiting, requests_store, text_mask, tui_ask
from pmtool.tui_model import State, handle_key, refresh
from pmtool.tui_render import render


class TuiAskTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name) / "home"
        pm_home = home / "pmhome"
        pm_home.mkdir(parents=True)
        path = pm_home / "pm.db"
        fake = home / "fake-claude"
        fake.write_text("#!/bin/sh\nexit 91\n")
        fake.chmod(0o700)
        env = mock.patch.dict(os.environ, {"HOME": str(home), "PM_HOME": str(pm_home),
                                           "PM_DB": str(path), "PM_CLAUDE_BIN": str(fake),
                                           "PM_INSIGHTS_AUTO": "0"})
        env.start()
        self.addCleanup(env.stop)
        self.conn = db.connect(path)
        self.addCleanup(self.conn.close)
        self.writer = db.connect(path)
        self.addCleanup(self.writer.close)
        db.upsert_project(self.conn, "demo")
        prefs.set_pref(self.conn, "project", "assistant.enabled", False, "demo")
        self.state = State("demo", screen="a")
        self.poll()

    def poll(self):
        self.state = tui_ask.refresh(self.conn, refresh(self.conn, self.state), None)

    def press(self, *keys):
        for key in keys:
            self.state, actions = handle_key(self.state, key)
            for action in actions:
                self.state = action(self.conn, self.state)

    def show(self, width=80, height=24):
        rows = render(self.state, width, height, False)
        self.assertEqual(len(rows), height)
        self.assertTrue(all(sum(c.width for c in row) < width for row in rows))
        return "\n".join("".join(cell.text for cell in row) for row in rows)

    def request(self, body="A request"):
        rid = requests_store.add_request(self.writer, "demo", body,
                                         writer=text_mask.USER)["id"]
        self.poll()
        return rid

    def test_multiline_paste_cursor_and_screen_switch_preserve_user_text(self):
        secret = "sk-ant-api03-" + "A" * 90
        pasted = "ab界\r\n" + secret + "\nqra?\u200f\x07"
        self.press("n", tui_ask.Paste(pasted), "up", "up", "home",
                   "right", "delete", "好", "ctrl+o", "x")
        self.assertFalse(requests_store.list_requests(self.conn, "demo"))
        self.assertIn("Enter Send   Ctrl+O New line", self.show(40, 10))
        self.assertIn("x│界", self.show())
        draft = self.state.ask.draft
        self.press("\x02")
        self.assertEqual(self.state.screen, "b")
        self.request("An unrelated request")
        self.press("a")
        self.poll()
        self.assertEqual(self.state.ask.draft, draft)
        self.press("\n")
        self.poll()
        newest = requests_store.list_requests(self.conn, "demo")[0]
        self.assertEqual(newest["body"], "a好\nx界\n" + secret + "\nqra?\u200f")
        self.assertIn(f"Request #{newest['id']} sent.", self.show())
        self.assertIn("Waiting <1 min | No PM check yet", self.show())

    def test_escape_keeps_the_draft_without_sending(self):
        self.press("n", tui_ask.Paste("Keep this\nsecond line"), "\x1b")
        self.assertIn("Draft kept. Press n to go back to it.", self.show())
        self.assertFalse(requests_store.list_requests(self.conn, "demo"))
        self.press("n")
        self.assertEqual(self.state.ask.draft.text, "Keep this\nsecond line")
        self.press("ctrl+u")
        self.assertEqual(self.state.ask.draft, tui_ask.Draft())
        self.press("\n")
        self.assertIn("Write what you'd like the PM to do.", self.show())
        self.assertFalse(requests_store.list_requests(self.conn, "demo"))

    def test_enabled_project_uses_the_boards_assistant_start(self):
        prefs.set_pref(self.conn, "project", "assistant.enabled", True, "demo")
        self.press("n", tui_ask.Paste("Start the assistant on this"))
        with mock.patch.object(assistant, "start") as start:
            self.press("\n")
        rid = requests_store.list_requests(self.conn, "demo")[0]["id"]
        start.assert_called_once_with(self.conn, "demo", rid, None, None)

    def test_wait_age_checked_and_reply_arrive_while_open(self):
        with mock.patch.object(db, "now", return_value="2026-01-01T00:00:00Z"):
            rid = self.request()
        with mock.patch.object(db, "now", return_value="2026-01-01T00:09:00Z"):
            self.poll()
            self.assertIn("Waiting 9 min | No PM check yet", self.show())
            self.writer.execute(
                "INSERT INTO prefs (scope, project, key, value, updated) VALUES (?, ?, ?, ?, ?)",
                ("project", "demo", request_waiting.CHECK_KEY, json.dumps(db.now()), db.now()))
            self.writer.commit()
            self.poll()
            self.assertIn("Waiting 9 min | PM checked since", self.show())
        self.press("\n")
        self.poll()
        self.assertIn("You asked\nA request", self.show())
        requests_store.add_message(self.writer, "demo", rid, "A live reply\nSecond line",
                                   author="pm", writer=text_mask.USER)
        self.poll()
        self.assertIn("PM reply\nA live reply\nSecond line", self.show())
        self.press("\x1b")
        self.assertNotIn("Waiting 9 min", self.show())
        self.assertIn("PM seen", self.show())

    def test_question_options_other_answer_and_stored_user_reply(self):
        rid = self.request()
        requests_store.update_request(self.writer, "demo", rid, status="working")
        assistant.record_questions(self.writer, "demo", rid, {"questions": [
            {"header": "Lane", "question": "Which lane?", "options": [
                {"label": "Done", "description": "The last lane"}, {"label": "Review"}]},
            {"header": "Where", "question": "Where should it show?", "multi_select": True,
             "options": [{"label": "Board"}, {"label": "CLI"}]},
        ]})
        self.poll()
        self.assertIn("Waiting on your answer", self.show())
        self.press("\n")
        self.poll()
        self.assertIn("Assistant questions\n1. Which lane?", self.show())
        self.press("e", "1", "right", "2", "1", "o", tui_ask.Paste("Also 界"),
                   "\x12")
        self.assertEqual(self.state.screen, "r")
        self.press("a")
        self.poll()
        self.assertIn("Also 界│", self.show())
        self.press("\t")
        self.assertIn("1 [x] Board\n2 [x] CLI\nOther: Also 界", self.show())
        with mock.patch.object(assistant, "_resume") as resume:
            self.press("\n")
        resume.assert_called_once()
        self.assertEqual(resume.call_args.args[1:4], ("demo", rid, "answers"))
        row = requests_store.list_messages(self.conn, "demo", rid)[-1]
        self.assertEqual(row["author"], "you")
        answers = json.loads(row["body"])["answers"]
        self.assertEqual([a["selected"] for a in answers], [["Done"], ["Board", "CLI"]])
        self.assertEqual(answers[1]["other"], "Also 界")
        self.poll()
        self.assertIn("Answers sent.", self.show())
        self.assertIn("Your answers\n1. Done\n2. Board, CLI, Also 界", self.show())

    def test_stored_terminal_data_is_rendered_without_control_sequences(self):
        rid = self.request()
        requests_store.add_message(self.writer, "demo", rid, "Regular reply",
                                   author="pm", writer=text_mask.USER)
        # Older or manually imported records can contain terminal controls.
        with self.writer:
            self.writer.execute("UPDATE request_messages SET body = ? WHERE request_id = ?",
                                ("Safe\x1b]0;hidden\ntext\x07 reply\nq", rid))
        self.press("\n")
        self.poll()
        self.assertIn("Safe reply\nq", self.show())
        self.assertNotIn("hidden", self.show())
