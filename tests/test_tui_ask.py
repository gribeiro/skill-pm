"""Ask the PM without a terminal or model process."""

import json
import os
from contextlib import closing
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from pmtool import assistant, db, prefs, request_waiting, requests_store, text_mask
from pmtool import tui_ask, tui_frame, tui_model
from pmtool.storage import MAX_BODY
from tests import test_tui_shell as shell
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
        self.state = refresh(self.conn, self.state)

    def press(self, *keys, width=80, height=24):
        for key in keys:
            self.state, actions = handle_key(self.state, key, width, height)
            for action in actions:
                self.state = action(self.conn, self.state)

    def show(self, width=80, height=24):
        rows = render(self.state, width, height, False)
        self.assertEqual(len(rows), height)
        self.assertEqual([tui_frame.width_of(value) for value in rows],
                         [width] * (height - 1) + [width - 1])
        return "\n".join("".join(cell.text for cell in value).rstrip() for value in rows)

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
        self.assertIn("Ctrl+O New line", self.show(40, 10))
        self.assertIn("x│界", self.show())
        draft = self.state.ask.draft
        self.press("esc", "b")  # Esc leaves the box and keeps the draft
        self.assertEqual(self.state.screen, "b")
        self.request("An unrelated request")
        self.press("n")  # from the Board: back in the box, the draft as it was
        self.poll()
        self.assertEqual((self.state.screen, self.state.ask.draft), ("a", draft))
        self.press("\n")
        self.poll()
        newest = requests_store.list_requests(self.conn, "demo")[0]
        self.assertEqual(newest["body"], "a好\nx界\n" + secret + "\nqra?\u200f")
        self.assertIn(f"Request #{newest['id']} sent.", self.show())
        self.assertIn("Waiting <1 min | No PM check yet", self.show())

    def test_escape_keeps_the_draft_without_sending(self):
        self.press("n", "\x1b")  # nothing written: nothing is said to be kept
        self.assertNotIn("Draft kept", self.show())
        self.assertIsNone(self.state.ask.kept)
        self.press("n", tui_ask.Paste("Keep this\nsecond line"), "\x1b")
        self.assertIn("Draft kept. Press n to go back to it.", self.show())
        self.assertFalse(requests_store.list_requests(self.conn, "demo"))
        arrived = self.request("Arrived while the draft was kept")
        self.press("n")
        self.assertEqual(self.state.ask.draft.text, "Keep this\nsecond line")
        self.press("ctrl+u")
        self.assertEqual(self.state.ask.draft, tui_ask.Draft())
        self.press("\n")
        self.assertIn("Write what you'd like the PM to do.", self.show())
        self.assertEqual([r["id"] for r in requests_store.list_requests(self.conn, "demo")],
                         [arrived])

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
        self.assertIn("You ·", self.show())
        self.assertIn("   A request", self.show())
        requests_store.add_message(self.writer, "demo", rid, "A live reply\nSecond line",
                                   author="pm", writer=text_mask.USER)
        self.poll()
        self.assertIn("PM reply ·", self.show())
        self.assertIn("   A live reply\n   Second line", self.show())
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
        self.assertIn("Which lane?", self.show())
        self.press("1", "right", "2", "1", "o", tui_ask.Paste("Also 界"))
        self.assertIn("Also 界│", self.show())
        self.press("esc", "r")  # Esc keeps the answer in Other
        self.assertEqual(self.state.screen, "r")
        self.press("a")
        self.poll()
        for text in ("1 (x) Board", "2 (x) CLI", "Other: Also 界"):
            self.assertIn(text, self.show())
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
        self.assertIn("Your answers", self.show())
        self.assertIn("   1. Done\n   2. Board, CLI, Also 界", self.show())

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
        self.assertIn("Safe reply\n   q", self.show())
        self.assertNotIn("hidden", self.show())

    def question(self, rid, inquiry, options, **kw):
        requests_store.update_request(self.writer, "demo", rid, status="working")
        assistant.record_questions(self.writer, "demo", rid, {"questions": [
            {"header": "Runs", "question": inquiry, "options": options, **kw}
        ]})
        self.poll()

    def mockup_data(self):
        body = "Why did the run on t05 fail twice yesterday?"
        with mock.patch.object(db, "now", return_value="2026-12-03T00:07:00Z"):
            self.request("Add a dark theme to the terminal app")
        with mock.patch.object(db, "now", return_value="2026-12-03T00:00:00Z"):
            rid = self.request(body)
        with mock.patch.object(db, "now", return_value="2026-12-03T00:09:00Z"):
            self.press("[")
            self.question(rid, "Look at both failed runs or only the last one?", [
                {"label": "Both", "description": "Compare the two transcripts"},
                {"label": "Last only", "description": "Faster"},
            ])

    def test_mockup_at_80_and_160_in_colour_mono_and_ascii(self):
        self.mockup_data()
        docs = Path(__file__).resolve().parents[1] / "docs/spikes/tui-design-mockups-screens.md"
        lanes = docs.read_text().split("## Design B", 1)[1].split("### Ask the PM", 1)[1]
        narrow, wide = [part.splitlines() for part in lanes.split("```text\n")[1:3]]
        wide = wide[:45]
        narrow = narrow[:24]
        # The live service supplies the allowed rounds and storage limit.
        for expected in (narrow, wide):
            for i, value in enumerate(expected):
                expected[i] = value.replace("round 1 of 3", f"round 1 of {assistant.MAX_ROUNDS}")
        draft = ("Show me the failing step of each run, and tell me whether the retry\n"
                 "would have passed on main.")
        # The counter reflects the text actually drawn, and Retry appears
        # for a failed request. This mockup has a pending question.
        counter = f"{len(draft)} of {MAX_BODY}"
        wide[42] = wide[42].replace("═ 142 of 16000", "═" * (1 + 12 - len(counter)) + " " + counter)
        wide[44] = wide[44].replace("  R Retry", "")
        board, ask, roadmap = tui_model.SCREENS
        with mock.patch.object(tui_model, "SCREENS", (
                board, ask, replace(roadmap, badge=lambda _: 2))):
            for width, expected in ((80, narrow), (160, wide)):
                if width == 160:
                    self.press("n", tui_ask.Paste(draft), width=160, height=45)
                for theme in (tui_frame.Theme(), tui_frame.Theme(False),
                              tui_frame.Theme(False, True)):
                    with self.subTest(width=width, theme=theme):
                        rows = render(self.state, width, len(expected), theme)
                        self.assertEqual([tui_frame.width_of(r) for r in rows],
                                         [width] * (len(expected) - 1) + [width - 1])
                        actual = list(map(shell.row_text, rows))
                        want = expected if not theme.ascii else [
                            value.translate(tui_frame.ASCII) for value in expected]
                        self.assertEqual([v.rstrip() for v in actual],
                                         [v.rstrip() for v in want])
                        question = next(r for value in rows for r in value
                                        if "The assistant asks" in r.text)
                        self.assertEqual(question.style, "you bold" if theme.colour else "bold")
                        self.assertTrue(any(r.style == "bold" and r.text == "You"
                                            for value in rows for r in value))

    def test_request_navigation_filter_and_thread_scroll(self):
        older = self.request("Older request\n" + "\n".join(f"Line {i}" for i in range(40)))
        newer = self.request("Newest request")
        self.press("[")
        self.poll()
        self.assertEqual(self.state.ask.selected, newer)
        self.press("down", width=160, height=45)
        self.poll()
        self.assertEqual(self.state.ask.selected, older)
        self.press("tab", "pgdn", width=160, height=45)
        self.assertIn("Line 39", self.show(160, 45))
        self.assertEqual(self.state.ask.selected, older)
        self.press("/", tui_ask.Paste("newest"), "enter")
        self.poll()
        self.assertEqual(self.state.ask.selected, newer)
        self.assertNotIn("Older request", self.show(160, 45))
        self.press("/", "ctrl+u", "enter", "]")
        self.poll()
        self.assertEqual(self.state.ask.selected, older)

    def test_replaced_question_is_refused_at_send(self):
        rid = self.request()
        self.question(rid, "Old question?", [{"label": "One"}, {"label": "Two"}])
        self.press("1")
        self.question(rid, "New question?", [{"label": "One"}, {"label": "Two"}])
        self.assertIsNone(self.state.ask.form)
        self.assertIn("The pending questions changed.", self.show())
        self.press("1")
        view = dict(self.state.ask.detail, questions=None)
        with mock.patch.object(assistant, "view", return_value=view), \
                mock.patch.object(assistant, "answer") as answer:
            self.press("enter")
        answer.assert_not_called()
        self.assertIn("The pending questions changed.", self.show())

    def test_retry_uses_board_refusal(self):
        rid = self.request()
        with mock.patch.object(assistant, "retry") as retry:
            self.press("R")
        retry.assert_not_called()
        assistant._fail(self.writer, "demo", rid, "missing")
        self.poll()
        self.assertIn("✖ Assistant failed", self.show())
        self.assertEqual(tui_ask.SCREEN.badge(self.state), 1)
        with mock.patch.object(assistant, "start") as start:
            self.press("R")
        start.assert_called_once_with(self.conn, "demo", rid, None, None, retry=True)

    def test_drop_asks_first_and_uses_board_undo(self):
        rid = self.request()
        db.add_task(self.writer, "demo", "filed", "Filed task", labels=["from-user"])
        db.add_task(self.writer, "demo", "moved", "Moved task", labels=["from-user"])
        db.update_task(self.writer, "demo", "moved", status="in_progress")
        requests_store.update_request(self.writer, "demo", rid, task_slugs=["filed", "moved"])
        self.poll()
        self.press("z")
        self.assertIn(f"Drop untouched tasks from #{rid}?", self.show())
        self.press("esc")
        self.assertIsNotNone(db.get_task(self.conn, "demo", "filed"))
        self.press("z", "y")
        self.assertIsNone(db.get_task(self.conn, "demo", "filed"))
        self.assertIsNotNone(db.get_task(self.conn, "demo", "moved"))
        self.assertIn("Dropped 1. Kept 1.", self.show())


@unittest.skipUnless(shell.curses is not None, "requires curses and a Unix pty")
class TuiAskLanesPtyTest(unittest.TestCase):
    def test_real_ask_send_answer_and_retry(self):
        terminal = shell.TuiPtyTest()
        terminal.setUp()
        self.addCleanup(terminal.doCleanups)
        with terminal.session(NO_COLOR="", PM_CLAUDE_BIN="/nonexistent/claude") as (child, master, _):
            terminal.read_until(master, b"Backlog")  # the Board has loaded
            os.write(master, b"an")
            terminal.read_until(master, b"Enter Send")
            os.write(master, b"Keep my draft\x1b")
            terminal.read_until(master, b"Draft kept.")
            with closing(db.connect(terminal.path)) as conn:
                self.assertEqual(len(requests_store.list_requests(conn, "demo")), 1)
                requests_store.add_request(conn, "demo", "Poll while the draft is kept",
                                           writer=text_mask.USER)
            terminal.read_until(master, b"2 of 2")
            os.write(master, b"n!\r")
            terminal.read_until(master, b"Request #3 sent.")
            with closing(db.connect(terminal.path)) as conn:
                self.assertEqual(requests_store.get_request(conn, "demo", 3)["body"],
                                 "Keep my draft!")
                requests_store.update_request(conn, "demo", 3, status="working",
                                              session_id="test-session")
                assistant.record_questions(conn, "demo", 3, {"questions": [
                    {"header": "Runs", "question": "Which runs?", "options": [
                        {"label": "Both"}, {"label": "Last only"}]},
                ]})
            terminal.read_until(master, b"Which runs?")
            os.write(master, b"1\r")
            terminal.read_until(master, b"Answers sent.")
            with closing(db.connect(terminal.path)) as conn:
                messages = requests_store.list_messages(conn, "demo", 3)
                answer = next(json.loads(m["body"]) for m in messages if m["author"] == "you")
                self.assertEqual(answer["answers"], [{
                    "header": "Runs", "question": "Which runs?", "selected": ["Both"], "other": "",
                }])
            os.write(master, b"R")
            terminal.read_until(master, b"Request #3 retried.")
            with mock.patch.dict(os.environ, terminal.env):
                state = assistant.read_state("demo", 3)
            self.assertEqual([run["kind"] for run in state["runs"]], ["answers", "retry"])
            self.assertTrue(all(run["done"] and "pid" not in run for run in state["runs"]))
            os.write(master, b"q")
            self.assertEqual(terminal.wait_for_exit(child, master), 0)
