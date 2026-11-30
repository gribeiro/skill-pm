"""README.md's Roadmap image (qa-bug-docs-readme-roadmap-shot-predates-
move): it is taken from the demo story by ``scripts/board_shots.py
--readme`` and must show what the Roadmap does now, so the story has a
planned goal whose sprint has not started (the board gives it a grip and
a Move button, roadmap-move-rows.js's ``movable``) and the image is newer
than the code that draws them. No Chrome: retake the image with
``scripts/board_shots.py --readme`` when this fails."""

import datetime as dt
import pathlib
import shutil
import subprocess
import tempfile
import unittest

from pmtool import db, roadmap as rm
from tests.test_demo_story import story

ROOT = pathlib.Path(__file__).resolve().parent.parent
SHOT = "docs/design/shots/roadmap/roadmap-desk-light.png"
# What draws a planned goal's grip and Move (roadmap-reorder-board).
MOVE_CODE = ("pmtool/static/roadmap-move-rows.js",
             "pmtool/static/roadmap-move-menu.js")


def _git(*args):
    p = subprocess.run(["git", "-C", str(ROOT)] + list(args), text=True,
                       capture_output=True)
    return p.returncode, p.stdout.strip()


class ReadmeRoadmapShot(unittest.TestCase):
    def test_story_has_a_planned_goal_that_can_move(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        conn = db.connect(pathlib.Path(tmp) / "story.db")
        self.addCleanup(conn.close)
        story.seed_story(conn, now=dt.datetime(2026, 11, 29, 15, 0,
                                               tzinfo=dt.timezone.utc))
        status = {s["name"]: s["status"]
                  for s in db.list_sprints(conn, story.PROJECT)}
        movable = [i["title"] for i in rm.list_items(conn, story.PROJECT)
                   if i["state"] == "planned"
                   and status.get(i.get("sprint")) == "planned"]
        self.assertTrue(movable, "no planned goal whose sprint has not "
                                 "started: the README shot shows no Move")

    def test_image_is_newer_than_the_move_controls(self):
        rc, shot = _git("log", "-1", "--format=%H", "--", SHOT)
        if rc != 0 or not shot:
            self.skipTest("no git history here")
        for path in MOVE_CODE:
            rc, first = _git("log", "--diff-filter=A", "--format=%H",
                             "--", path)
            if rc != 0 or not first:
                continue
            added = first.splitlines()[-1]
            rc, _ = _git("merge-base", "--is-ancestor", added, shot)
            self.assertEqual(rc, 0, "%s predates %s (added in %s): retake "
                             "it with scripts/board_shots.py --readme"
                             % (SHOT, path, added[:7]))


if __name__ == "__main__":
    unittest.main()
