"""The seeded demo project of scripts/board_shots.py, for pm tui tests.

`DemoStore` (a TestCase mixin) seeds a temp store with `seed()` and
`seed_roadmap()`, a structured question on a blocked task, a waiting
round of the product owner's questions, and three requests: one failed
(Retry), one waiting on your answer and one whose filed tasks can be
dropped. No agent process can start: PM_CLAUDE_BIN is a script that
exits, and the roadmap run's spawn is cut off.
"""

from dataclasses import replace
import os
from pathlib import Path
import tempfile
from unittest import mock

from pmtool import assistant, db, needs_ask, prefs, requests_store, roadmap, roadmap_run
from pmtool import text_mask, tui_board
from pmtool.tui_model import State, handle_key, refresh
from scripts.board_shots import seed, seed_roadmap


SIZES = ((39, 10), (60, 20), (80, 24), (100, 30), (160, 45))
LAYOUT = {"questions": [{
    "header": "Layout", "question": "Which layout should the terminal app use?",
    "options": [{"label": "Panes", "description": "List left, detail right"},
                {"label": "Columns", "description": "Four lanes side by side"},
                {"label": "Merge this now", "description": "Asks for a merge"}]}]}


class DemoStore:
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name) / "home"
        pm_home = home / "pmhome"
        pm_home.mkdir(parents=True)
        self.path = pm_home / "pm.db"
        fake = home / "fake-claude"
        fake.write_text("#!/bin/sh\nexit 91\n")
        fake.chmod(0o700)
        env = mock.patch.dict(os.environ, {
            "HOME": str(home), "PM_HOME": str(pm_home), "PM_DB": str(self.path),
            "PM_CLAUDE_BIN": str(fake), "PM_INSIGHTS_AUTO": "0"})
        env.start()
        self.addCleanup(env.stop)
        spawn = mock.patch.object(roadmap_run, "_spawn")
        spawn.start()
        self.addCleanup(spawn.stop)
        self.conn = db.connect(self.path)
        self.addCleanup(self.conn.close)
        seed_demo(self.conn)
        self.state = refresh(self.conn, State("demo", repo_hint=os.getcwd()))

    def press(self, *keys, width=80, height=24, run=True):
        """Press keys; run the actions they return unless `run` is false."""
        for key in keys:
            self.state, actions = handle_key(self.state, key, width, height)
            for action in actions if run else ():
                self.state = action(self.conn, self.state)
            self.state = refresh(self.conn, self.state)
        return self.state


def seed_demo(conn):
    project = seed(conn)
    seed_roadmap(conn, project)
    blocked = next(t["slug"] for t in db.list_tasks(conn, project)
                   if t["status"] == "blocked" and t["sprint"] == "Board polish")
    needs_ask.ask(conn, project, blocked, LAYOUT)
    roadmap.ask(conn, project, {"questions": [{
        "header": "Teams", "question": "How many people share a board?",
        "options": [{"label": "Two or three"}, {"label": "Up to ten"}]}]})
    prefs.set_pref(conn, "project", "assistant.enabled", False, project)
    failed = requests_store.add_request(conn, project, "Add a dark theme to the terminal app",
                                        writer=text_mask.USER)["id"]
    assistant._fail(conn, project, failed, "missing")
    filed = requests_store.add_request(conn, project, "File the phone tasks",
                                       writer=text_mask.USER)["id"]
    db.add_task(conn, project, "filed", "Filed task", labels=["from-user"])
    requests_store.update_request(conn, project, filed, task_slugs=["filed"])
    asked = requests_store.add_request(conn, project,
                                       "Why did the run on t05 fail twice yesterday?",
                                       writer=text_mask.USER)["id"]
    requests_store.update_request(conn, project, asked, status="working")
    assistant.record_questions(conn, project, asked, {"questions": [{
        "header": "Runs", "question": "Look at both failed runs or only the last one?",
        "options": [{"label": "Both", "description": "Compare the two transcripts"},
                    {"label": "Last only", "description": "Faster"}]}]})
    return project


def board_with_draft(state, **answer):
    """The Board with an answer begun on the question on show."""
    board = state.board
    item, _ = tui_board.current(board)
    form = replace(tui_board._new_draft(board), **answer)
    return replace(state, board=replace(board, drafts={item["key"]: form}))
