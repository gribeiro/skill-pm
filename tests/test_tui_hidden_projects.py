"""The Board's project picker follows the hidden flag."""

from pathlib import Path
import tempfile
import unittest

from pmtool import db
from pmtool.tui_model import State, handle_key, refresh


class TuiHiddenProjectsTest(unittest.TestCase):
    def test_project_picker_skips_hidden_projects_until_shown(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        conn = db.connect(Path(temp.name) / "pm.db")
        self.addCleanup(conn.close)
        db.upsert_project(conn, "alpha")
        db.upsert_project(conn, "beta", hidden=True)
        db.upsert_project(conn, "gamma")
        state, actions = handle_key(refresh(conn, State("alpha")), "p")
        for action in actions:
            state = action(conn, state)
        self.assertEqual(state.board.projects, ("alpha", "gamma"))
        state, _ = handle_key(state, "down")
        picked, _ = handle_key(state, "enter")
        self.assertEqual(picked.project, "gamma")

        db.upsert_project(conn, "beta", hidden=False)
        self.assertEqual(refresh(conn, state).board.projects,
                         ("alpha", "beta", "gamma"))
