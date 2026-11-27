"""The activity feed's board_edit sentence (static/feed.js).

Board edits log ``changes: {field: {old, new}}`` next to ``fields``; the
feed reads ``changes`` when present and falls back to ``fields`` for older
events. When Node is installed the sentence itself is checked."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from pmtool import server
from tests import board_files

STATIC = server.STATIC_DIR


def read(name):
    # index.html as served; "app.css" is every stylesheet (tests/board_files.py).
    return board_files.served(name)


class TestBoardEditSource(unittest.TestCase):
    def test_board_edit_case_reads_changes_then_fields(self):
        js = read("feed.js")
        m = re.search(r'case "board_edit":(.*?)case "', js, re.S)
        self.assertIsNotNone(m)
        body = m.group(1)
        self.assertIn("d.changes", body)
        self.assertIn("d.fields", body)  # fallback for older events
        self.assertLess(body.index("d.changes"), body.index("d.fields"))


NODE = shutil.which("node")
CORE_STUB = """
export function feature() {}  // state.js's registry: not used here
export function eventKindSpec() { return null; }
export var ui = {};
export var LANE_LABEL = {backlog: "Backlog", in_progress: "In progress",
                         review: "Review", blocked: "Blocked", done: "Done"};
export var ALL = "";
export var state = {};
export function $() { return null; }
export function el() { return null; }
export function enc(s) { return encodeURIComponent(s); }
export function ago() { return ""; }
export function when() { return ""; }
export function api() { return new Promise(function () {}); }
export function findTask() { return null; }
"""
RUNS_STUB = "export function duration(s) { return String(s); }\n"
RUN = """
import { describeEvent } from "./feed.mjs";
const ev = (data) => ({kind: "board_edit", project: "p", task_id: "p--x", data});
const out = {
  changes: describeEvent(ev({source: "local-board",
    fields: {priority: "P0", sprint: null},
    changes: {priority: {old: "P1", new: "P0"},
              sprint: {old: "Sprint 6", new: null}}}), "X"),
  status: describeEvent(ev({source: "local-board", fields: {status: "review", notes: "long"},
    changes: {status: {old: "in_progress", new: "review"},
              notes: {old: "", new: "long text"}}}), "X"),
  old: describeEvent(ev({source: "local-board", fields: {priority: "P0"}}), "X"),
};
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node is not installed")
class TestBoardEditSentence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp)
        src = (read("feed.js").replace('from "/core.js"', 'from "./core.mjs"')
               .replace('from "/runs.js"', 'from "./runs.mjs"'))
        for name, text in (("feed.mjs", src), ("core.mjs", CORE_STUB),
                           ("runs.mjs", RUNS_STUB), ("run.mjs", RUN)):
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")],
                             capture_output=True, text=True, timeout=30)
        if res.returncode:
            raise AssertionError(res.stderr)
        cls.out = json.loads(res.stdout)

    def test_old_and_new_values(self):
        self.assertEqual(self.out["changes"], "You edited X on the board: "
                         "priority P1 → P0, Sprint 6 → no sprint")  # not "sprint Sprint 6"

    def test_status_lane_and_long_field(self):
        self.assertEqual(self.out["status"], "You edited X on the board: "
                         "status in progress → review, notes edited")

    def test_old_event_without_changes(self):
        self.assertEqual(self.out["old"],
                         "You edited X on the board: priority → P0")


if __name__ == "__main__":
    unittest.main()
