"""The sprint Board and its one write, using only seeded stores."""

from contextlib import closing
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from pmtool import comments, db, needs_ask, runs, text_mask
from pmtool.tui_model import State, handle_key, refresh
from pmtool.tui_render import render
from tests import test_tui_shell as shell


def display(state, width=80, height=24):
    rows = render(state, width, height, False)
    return "\n".join(map(shell.row_text, rows))


class TuiBoardScreenTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "pm.db"
        self.env = dict(shell.user_env(), HOME=temp.name, PM_HOME=temp.name,
                        PM_DB=str(self.path))
        self.conn = db.connect(self.path)
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "demo")
        db.add_sprint(self.conn, "demo", "This sprint")
        db.add_sprint(self.conn, "demo", "Empty sprint")
        db.start_sprint(self.conn, "demo", "This sprint")
        self.state = None

    def task(self, slug, status="backlog", title=None, owner="pm",
             sprint="This sprint", detail="", **fields):
        db.add_task(self.conn, "demo", slug, title or slug, owner=owner,
                    sprint=sprint, detail=detail, writer=text_mask.USER)
        if status != "backlog" or fields:
            db.update_task(self.conn, "demo", slug, status=status,
                           writer=text_mask.USER, **fields)

    def key(self, key):
        self.state, actions = handle_key(self.state, key)
        for action in actions:
            self.state = action(self.conn, self.state)
        return display(self.state)

    def test_lane_counts_match_status_and_switch_layout(self):
        for status in db.STATUSES:
            self.task(status.replace("_", "-"), status, title="Task for " + status)
        self.task("elsewhere", title="Another sprint's task", sprint="Empty sprint")
        self.state = refresh(self.conn, State("demo"))
        cli = subprocess.run([sys.executable, str(shell.PM), "-p", "demo",
                              "status", "--json"], env=self.env, check=True,
                             capture_output=True, text=True, timeout=15)
        status = json.loads(cli.stdout)
        self.assertEqual({k: self.state.board.counts[k] for k in db.STATUSES},
                         status["counts"])
        self.assertEqual(self.state.board.counts["total"], status["total"])
        narrow = display(self.state)
        self.assertIn("In progress 1  Review 1  Done 1", narrow)
        self.assertIn("Blocked (1)", narrow)
        self.assertIn("Task for backlog", narrow)
        self.assertNotIn("Task for review", narrow)
        self.assertIn("Task for in_progress", self.key("right"))
        self.assertIn("Task for review", self.key("l"))
        self.assertIn("Task for done", self.key("l"))
        self.assertIn("Task for review", self.key("left"))
        wide = display(self.state, 120, 24)
        self.assertTrue(any(all(name in row for name in
                                ("Backlog (1)", "In progress (1)", "Review (1)", "Done (1)"))
                            for row in wide.splitlines()))
        self.assertNotIn("Another sprint's task", wide)
        self.assertIn("Task for blocked", self.key("up"))

    def test_sprint_project_empty_and_recorded_web_address(self):
        self.task("first")
        with mock.patch("pmtool.server.read_state", return_value={
                "pid": os.getpid(), "url": "http://127.0.0.1:8991/"}):
            self.state = refresh(self.conn, State("demo"))
        self.assertIn("Squads, Insights, Knowledge, Settings  http://127.0.0.1:8991/",
                      display(self.state))
        self.assertIn("Pick a sprint", self.key("s"))
        self.key("j")
        self.key("j")
        empty = self.key("\n")
        self.assertIn("Sprint: Empty sprint", empty)
        self.assertIn("No tasks.", empty)
        self.assertNotIn("first", empty)
        db.upsert_project(self.conn, "second")
        db.add_task(self.conn, "second", "other", "Second project's task",
                    writer=text_mask.USER)
        self.assertIn("Pick a project", self.key("p"))
        self.key("down")
        picked = self.key("\n")
        self.assertIn("SkillPM | Board | second", picked)
        self.assertIn("Second project's task", picked)
        self.assertIn("pm serve --status", picked)

    def test_open_runs_and_scrollable_detail_with_untrusted_text(self):
        title = "Long title " + "界" * 64 + " title ending"
        self.task("long", title=title, detail="Detail marker\n\x1b]0;forbidden\nq\x07" + "Content\n" * 32,
                  notes="Notes marker")
        self.task("finished", sprint="Empty sprint")
        runs.start_run(self.conn, "demo", "long")
        runs.start_run(self.conn, "demo", "finished")
        runs.finish_run(self.conn, "demo", "finished", "ok", archive=False)
        comments.add_comment(self.conn, "demo", "long",
                             "Thread marker with harmless text",
                             writer=text_mask.USER)
        self.state = refresh(self.conn, State("demo"))
        shown = display(self.state)
        run = runs.list_runs(self.conn, "demo", "long")[0]
        self.assertIn("Running now (1)", shown)
        self.assertIn(f"since {run['started']}", shown)
        self.assertNotIn("title ending", shown)
        detail = self.key("\n")
        self.assertIn("title ending", detail)
        self.assertIn("Detail marker", detail)
        self.assertNotIn("Thread marker", detail)
        for _ in range(35):
            detail = self.key("down")
        for marker in ("Notes marker", "Thread marker", "harmless"):
            self.assertIn(marker, detail)
        self.assertNotIn("forbidden", detail)
        self.assertEqual(self.state.board.detail, "long")
        self.assertIn("Running now (1)", self.key("\x1b"))

    def test_answer_persists_user_text_and_supports_multiple_questions(self):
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
        self.assertIn("Needs you (1)", display(self.state))
        self.assertIn("Which layout?", display(self.state))
        self.assertIn("1 [ ] Cards | Use columns", self.key("\n"))
        self.key("1")
        self.assertIn("2 [x] List", self.key("2"))
        self.assertIn("How dense?", self.key("l"))
        self.key("2")
        self.key("e")
        for ch in "q?br":
            self.key(ch)
        self.key("\n")
        self.assertIn("Answer saved.", self.key("\n"))
        task = db.get_task(self.conn, "demo", "decision")
        events = db.list_events(self.conn, "demo", task_id=task["id"])
        answer = next(event["data"] for event in events if event["kind"] == "task_answer")
        self.assertEqual(answer["answers"][0]["selected"], ["Cards", "List"])
        self.assertEqual(answer["answers"][1]["selected"], [])
        self.assertEqual(answer["answers"][1]["other"], "q?br")
        self.assertIn("q?br", task["notes"])
        self.assertEqual(task["owner"], "pm")
        self.assertIn("Needs you (0)", display(self.state))

    def test_merge_and_drop_require_confirmation(self):
        for choice, warning in (("1", "asks for the work to be merged"),
                                ("3", "Drop the unmerged work")):
            with self.subTest(choice=choice):
                slug = "review-" + choice
                self.task(slug, "review", owner="you", branch="pm/" + slug)
                self.state = refresh(self.conn, State("demo"))
                self.assertIn("Merge this?", self.key("\n"))
                self.key(choice)
                self.assertIn(warning, self.key("\n"))
                self.assertEqual(db.get_task(self.conn, "demo", slug)["owner"], "you")
                self.key("\x1b")
                self.assertNotIn("Confirm answer", display(self.state))
                self.assertIn(warning, self.key("\n"))
                self.assertIn("Answer saved.", self.key("\n"))
                self.assertEqual(db.get_task(self.conn, "demo", slug)["owner"], "pm")

    def test_confirmation_cannot_answer_a_changed_question(self):
        self.task("review", "review", owner="you", branch="pm/review")
        self.state = refresh(self.conn, State("demo"))
        self.key("\n")
        self.key("1")
        self.key("\n")
        db.update_task(self.conn, "demo", "review", branch="pm/replacement",
                       writer=text_mask.USER)
        self.assertIn("Question changed.", self.key("\n"))
        self.assertEqual(db.get_task(self.conn, "demo", "review")["owner"], "you")

    def test_200_task_scroll_stays_inside_a_frame_budget(self):
        for i in range(200):
            self.task(f"item-{i:03}", title=f"Task {i:03}")
        initial = refresh(self.conn, State("demo"))
        # Measure CPU time so concurrent suites don't inflate frame costs.
        for width in (80, 120):
            self.state = initial
            durations = []
            for i in range(200):
                start = time.process_time()
                if i:
                    self.state, actions = handle_key(self.state, "down", width, 24)
                    self.assertEqual(actions, ())
                rows = render(self.state, width, 24, True)
                durations.append(time.process_time() - start)
            self.assertIn("Task 199", "\n".join(map(shell.row_text, rows)))
            p95 = sorted(durations)[189] * 1000
            self.assertLess(p95, 16.7, f"{width} columns p95 was {p95:.2f} ms")


@unittest.skipUnless(shell.curses is not None, "requires curses and a Unix pty")
class TuiBoardPtyTest(unittest.TestCase):
    def test_arrow_moves_and_enter_reads_task(self):
        terminal = shell.TuiPtyTest()
        terminal.setUp()
        self.addCleanup(terminal.doCleanups)
        with closing(db.connect(terminal.path)) as conn:
            db.add_task(conn, "demo", "z-task", "Keyboard task",
                        detail="Opened the task in the terminal.",
                        writer=text_mask.USER)
        with terminal.session(NO_COLOR="") as (child, master, _):
            out = terminal.read_until(master, b"Live")
            self.assertIn(b"Backlog (2)", out)
            self.assertIn(b"Keyboard task", out)
            os.write(master, b"\x1bOB\r")  # xterm application-cursor Down, then Enter
            terminal.read_until(master, b"Opened the task in the terminal.")
            os.write(master, b"q")
            self.assertEqual(terminal.wait_for_exit(child, master), 0)
