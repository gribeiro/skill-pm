"""Task notes from ``pm task move --note`` / ``--append-notes`` and the
retro's cycle-time text."""

import os

from pmtool import db
from tests.test_cli import CLITestCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TaskNotesTest(CLITestCase):
    def setUp(self):
        super().setUp()
        self.P = ("-p", "demo")
        self.ok(*self.P, "task", "add", "t", "T")

    def test_move_note_sets_notes_and_logs(self):
        t = self.j(*self.P, "task", "move", "t", "blocked", "--note", "Q")
        self.assertEqual(t["notes"], "Q")
        ev = self.j(*self.P, "task", "show", "t")["events"]
        self.assertEqual([e["kind"] for e in ev], ["note", "status",
                                                   "task_add"])
        self.assertEqual(ev[0]["data"], {"text": "Q", "status": "blocked"})
        self.assertEqual(ev[1]["data"]["changes"]["notes"],
                         {"old": "", "new": "Q"})

    def test_append_notes(self):
        self.ok(*self.P, "task", "move", "t", "blocked", "--note", "Q")
        t = self.j(*self.P, "task", "update", "t", "--append-notes", "A")
        self.assertEqual(t["notes"], "Q\nA")
        ev = self.j(*self.P, "task", "show", "t")["events"][0]
        self.assertEqual(ev["kind"], "update")
        self.assertEqual(ev["data"]["changes"]["notes"],
                         {"old": "Q", "new": "Q\nA"})

    def test_append_notes_on_empty(self):
        t = self.j(*self.P, "task", "update", "t", "--append-notes", "A")
        self.assertEqual(t["notes"], "A")

    def test_notes_and_append_notes_conflict(self):
        out, err = self.pm_fail(*self.P, "task", "update", "t", "--notes",
                                "x", "--append-notes", "y")
        self.assertIn("not allowed with", err)
        self.assertEqual(self.j(*self.P, "task", "show", "t")["notes"], "")

    def test_move_append_note(self):
        self.ok(*self.P, "task", "update", "t", "--notes", "Q")
        t = self.j(*self.P, "task", "move", "t", "backlog", "--append-note",
                   "A")
        self.assertEqual(t["notes"], "Q\nA")
        self.pm_fail(*self.P, "task", "move", "t", "done", "--note", "x",
                     "--append-note", "y")

    def test_move_without_note_keeps_notes(self):
        self.ok(*self.P, "task", "update", "t", "--notes", "Q")
        t = self.j(*self.P, "task", "move", "t", "in_progress")
        self.assertEqual(t["notes"], "Q")

    def test_skill_mentions_append_notes(self):
        with open(os.path.join(ROOT, "skills", "pm", "SKILL.md")) as f:
            skill = f.read()
        self.assertIn("--append-notes", skill)
        unblock = skill.split("5. **Unblock:**", 1)[1].split("\n", 1)[0]
        self.assertIn('pm task update <esc> --append-notes "<decision>"',
                      unblock)


class RetroCycleTextTest(CLITestCase):
    P = ("-p", "demo")

    def _close_with_cycle(self, seconds):
        P = self.P
        self.ok(*P, "sprint", "add", "S1")
        self.ok(*P, "sprint", "start", "S1")
        self.ok(*P, "task", "add", "a", "A")
        self.ok(*P, "task", "move", "a", "in_progress")
        self.ok(*P, "task", "move", "a", "done")
        conn = db.connect(self.dbfile)
        try:
            rows = conn.execute(
                "SELECT id, data FROM events WHERE kind = 'status' "
                "ORDER BY id").fetchall()
            start = "2024-01-02T00:00:00Z"
            h, rem = divmod(seconds, 3600)
            m, s = divmod(rem, 60)
            end = "2024-01-02T%02d:%02d:%02dZ" % (h, m, s)
            for (eid, _), ts in zip(rows, (start, end)):
                conn.execute("UPDATE events SET ts = ? WHERE id = ?",
                             (ts, eid))
            conn.commit()
        finally:
            conn.close()
        return self.ok(*P, "sprint", "close")

    def test_sub_minute(self):
        text = self._close_with_cycle(55)
        self.assertIn("avg cycle time: 55s", text)
        self.assertIn("avg cycle time: 55s",
                      self.ok(*self.P, "sprint", "show", "S1"))

    def test_hours(self):
        text = self._close_with_cycle(2 * 3600 + 5 * 60)
        self.assertIn("avg cycle time: 2h 5m", text)

    def test_json_unchanged(self):
        self._close_with_cycle(55)
        s = self.j(*self.P, "sprint", "show", "S1")
        self.assertEqual(s["retro"]["cycle_time_avg_s"], 55)
