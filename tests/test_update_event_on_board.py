"""pm update's event shows in every project's Activity feed
(pm-update-event-on-board).

``pm update`` logs one ``app_update`` event under no project (``""``). The
server already sends it with every project's events (routes/core.py
GLOBAL_KINDS) and auto-update.js gives it a sentence, but the feed's poll
hook kept only events whose project was the board's own, so an update made
while a board was open never reached its Activity feed (it showed only after
a reload). The static checks pin the pieces; the Chrome check
(PM_BROWSER_TESTS=1) opens one project's board, logs an update the way
pm update does, and waits for its row in the feed without a reload."""
import unittest

from pmtool import db, update
from pmtool.routes import core
from tests import board_files
from tests.test_board_leftovers_3 import BROWSER


class TestUpdateEventPieces(unittest.TestCase):
    def test_server_sends_it_to_every_project(self):
        self.assertIn(update.EVENT_KIND, core.GLOBAL_KINDS)

    def test_it_has_a_sentence_and_a_feed_row(self):
        js = board_files.read("auto-update.js")
        self.assertIn('eventKind("app_update", { board: false, sentence:', js)
        self.assertNotIn("quiet: true", js)

    def test_feed_keeps_events_under_no_project(self):
        js = board_files.read("feed.js")
        self.assertIn('ev.project === state.project || ev.project === ""', js)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestUpdateEventInFeedInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.test_board_leftovers_4 import Browser
        cls.b = Browser(cls, n_tasks=6)

    def log_update(self, to):
        conn = db.connect(self.b.db_path)
        try:
            db.log_event(conn, "", update.EVENT_KIND, None,
                         {"from": "70.3.0", "to": to, "by": "auto"})
        finally:
            conn.close()

    def feed_text(self):
        return self.b.js("document.getElementById('activity-list').textContent")

    def test_live_update_reaches_one_projects_feed(self):
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo")
        b.wait("!!document.querySelector('#activity-list .feed-row')", 15)
        self.assertNotIn("70.4.1", self.feed_text())
        self.log_update("70.4.1")
        found = b.wait("document.getElementById('activity-list').textContent"
                       ".includes('Updated SkillPM from 70.3.0 to 70.4.1 automatically')", 15)
        b.shot("update-event-in-feed")
        self.assertTrue(found, self.feed_text())
        # A reload shows it too (the first page of the feed).
        b.open("/?project=demo")
        self.assertTrue(b.wait("document.getElementById('activity-list').textContent"
                               ".includes('to 70.4.1 automatically')", 15))


if __name__ == "__main__":
    unittest.main()
