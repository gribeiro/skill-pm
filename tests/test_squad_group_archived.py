"""The board grouped by squad marks an archived squad's row (s20-small-design):
its heading says "<name> (archived)", as the squad filter does (squads.js),
so a row of an archived squad's tasks is not read as a live squad's.

display-groups.js groupName() runs in node against the stubs
tests/test_board_display.py uses."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from tests import board_files
from tests.prefs_stub import PREFS_STUB
from tests.test_board_display import NODE, NODE_STUBS

read = board_files.read

RUN = r"""
import * as core from "./core.mjs";
import * as d from "./display.mjs";
var T = [
  { id: "a", slug: "a", priority: "P1", owner: "pm", status: "backlog", squad: "web", labels: [] },
  { id: "b", slug: "b", priority: "P1", owner: "pm", status: "done", squad: "old", labels: [] },
  { id: "c", slug: "c", priority: "P1", owner: "pm", status: "done", squad: null, labels: [] }];
core.state.tasks = T;
core.state.squadRows = [{ name: "web" }, { name: "(supervisor)", supervisor: true }];
core.state.squadArchived = ["old"];
d.changeDisplay({ group: "squad" });
var out = { rows: d.groupTasks(T).map(function (r) { return [r.key, r.name]; }),
            owner: d.groupName("old", "owner") };
core.state.squadArchived = [];
out.restored = d.groupName("old", "squad");
console.log(JSON.stringify(out));
"""


class TestStatic(unittest.TestCase):
    def test_same_words_as_the_squad_filter(self):
        self.assertIn('" (archived)"', read("display-groups.js"))
        self.assertIn('" (archived)"', read("squads.js"))


@unittest.skipUnless(NODE, "node is not installed")
class TestGroupName(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp)

        def put(name, text):
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)

        def local(src):
            return re.sub(r'from "/([\w-]+)\.js"', r'from "./\1.mjs"', src)

        put("core.mjs", NODE_STUBS)
        put("labels.mjs", local(read("labels.js")))
        put("reconcile.mjs", local(read("reconcile.js")))
        put("display.mjs", local(read("display.js")))
        put("display-groups.mjs", local(read("display-groups.js")))
        put("prefs.mjs", PREFS_STUB)
        put("run.mjs", RUN)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")], capture_output=True, text=True, timeout=60)
        if res.returncode:
            raise AssertionError(res.stderr)
        cls.out = json.loads(res.stdout)

    def test_archived_squad_row_says_so(self):
        self.assertEqual(self.out["rows"], [["web", "web"], ["old", "old (archived)"], ["", "No squad"]])

    def test_only_squad_rows_and_only_while_archived(self):
        self.assertEqual(self.out["owner"], "old")
        self.assertEqual(self.out["restored"], "old")


if __name__ == "__main__":
    unittest.main()
