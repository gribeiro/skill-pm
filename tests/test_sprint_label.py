"""A sprint's name in a sentence says "Sprint" once (qa-bug-ask-result-sprint-sprint).

Sprints are usually named "Sprint 3", so text built as "Sprint " + name said
"Sprint Sprint 3": the Ask the PM result's TASK FILED row, the bulk-edit
command and undo sentences, the command menu's sprint filter, the triage
snooze choice, and the QA plan's lines. static/sprint-label.js and
pmtool/sprint_label.py add the word only when the name lacks it."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from pmtool import qa, triage
from pmtool.sprint_label import sprint_label
from tests import board_files

NODE = shutil.which("node")


class TestPython(unittest.TestCase):
    def test_sprint_label(self):
        self.assertEqual(sprint_label("Sprint 3"), "Sprint 3")
        self.assertEqual(sprint_label("sprint-9"), "sprint-9")
        self.assertEqual(sprint_label("S2"), "Sprint S2")
        self.assertEqual(sprint_label("S2", lower=True), "sprint S2")
        self.assertEqual(sprint_label("Sprinter"), "Sprint Sprinter")
        self.assertEqual(sprint_label("Sprint 3", lower=True), "Sprint 3")

    def test_triage_snooze_text(self):
        self.assertEqual(triage.until_text(triage.SPRINT_PREFIX + "Sprint 4"),
                         "Sprint 4 starts")
        self.assertEqual(triage.until_text(triage.SPRINT_PREFIX + "S2"),
                         "sprint S2 starts")

    def test_qa_lines(self):
        cmd = qa.launch_cmd({"name": "qa", "lead_session": "s"}, "qa-sprint-9", "Sprint 9")
        self.assertIn("'Sprint 9 closed: run qa-sprint-9'", cmd)
        lines = qa.fmt_plan({"created_squad": False, "task": "t", "squad": "qa",
                             "sprint": "Sprint 10", "created_sprint": "Sprint 10",
                             "created": False, "launch_cmd": "pm squad launch qa"})
        self.assertIn("qa: no planned sprint after this one: added planned Sprint 10", lines)


class TestBoardSources(unittest.TestCase):
    def test_every_site_checks_the_name_first(self):
        # The places that said "sprint " + name; cmdk.js, bulk-model.js and
        # bulk-write.js repeat the test inline (their node tests load them
        # without /sprint-label.js).
        sites = {"ask-view.js": "sprintLabel(t.sprint)",
                 "bulk-bar.js": '" to " + sprintLabel(s.name, true)',
                 "triage-forms.js": '"Until " + sprintLabel(sp, true) + " starts"',
                 "cmdk.js": '(/^sprint\\b/i.test(text) ? "" : "sprint ") + text',
                 # and show the name through sprintText() (sprint-names-in-error-text-and-qa-plan)
                 "bulk-model.js": '(/^sprint\\b/i.test(sprintText(sp)) ? sprintText(sp) : "sprint " + sprintText(sp))',
                 "bulk-write.js": '(/^sprint\\b/i.test(sprintText(c.sprint)) ? " " : " sprint ") + sprintText(c.sprint)',
                 # the Activity feed's change list (test_feed_board_edit runs it)
                 "feed.js": 'k === "sprint" && pair && /^sprint\\b/i.test('}
        for name, code in sites.items():
            with self.subTest(module=name):
                js = board_files.read(name)
                self.assertIn(code, js)
                self.assertNotIn('"Sprint " + t.sprint', js)
                self.assertNotIn('" to sprint " + s.name', js)
                self.assertNotIn('"Until sprint " + sp', js)

    def test_ask_result_uses_the_helper(self):
        js = board_files.read("ask-view.js")
        self.assertIn('import { sprintLabel, sprintText } from "/sprint-label.js";', js)
        self.assertIn('t.sprint ? sprintLabel(t.sprint) : "No sprint"', js)
        self.assertIn("sprint-label.js", board_files.MODULES)


RUN = r"""
const L = await import("./sprint-label.mjs");
const M = await import("./bulk-model.mjs");
console.log(JSON.stringify({
  label: [L.sprintLabel("Sprint 3"), L.sprintLabel("S2"), L.sprintLabel("S2", true),
          L.sprintLabel(" sprint 4"), L.sprintLabel(null)],
  phrase: [M.phrase({ sprint: "Sprint 3" }, "2 tasks", {}, false),
           M.phrase({ sprint: "S2" }, "2 tasks", {}, false)],
}));
"""


@unittest.skipUnless(NODE, "node is not installed")
class TestBoardHelpers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp)
        for name, text in (("sprint-label.mjs", board_files.read("sprint-label.js")),
                           ("bulk-model.mjs", board_files.read("bulk-model.js")),
                           ("run.mjs", RUN)):
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")], capture_output=True,
                             text=True, timeout=60)
        if res.returncode:
            raise AssertionError(res.stderr)
        cls.out = json.loads(res.stdout)

    def test_label(self):
        self.assertEqual(self.out["label"],
                         ["Sprint 3", "Sprint S2", "sprint S2", "sprint 4", "Sprint "])

    def test_bulk_undo_sentence(self):
        self.assertEqual([p.lower() for p in self.out["phrase"]],
                         ["moved 2 tasks to sprint 3", "moved 2 tasks to sprint s2"])
        self.assertNotIn("sprint Sprint", " ".join(self.out["phrase"]))


if __name__ == "__main__":
    unittest.main()
