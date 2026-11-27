"""One rule for duplicates in every count (reopened-duplicate-in-milestone-
progress): only a duplicate that is done is left out; a reopened one is in
scope again. pmtool/db.py done_duplicate() and static/sprint.js
doneDuplicate() are the rule; this feeds one fixture to every counter:
milestone progress, ``pm stats``, Insights, the burn-up, ``pm sprint
show`` / ``list``, the sprint retro of ``pm sprint close``, and the sprint
strip's countTasks() / carriedOver() in Node.

Fixture: sprint S1 (milestone M, started) with a done, b a duplicate of a
reopened to backlog, c in progress, d a duplicate of a (done), e in review:
4 in scope (a, b, c, e), 1 done, 1 duplicate left out.
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from pmtool import db, insights
from tests import board_files
from tests.test_cli import CLITestCase
from tests.test_sprint_carried import CORE, NODE, RUNS

RUN = r"""
const input = JSON.parse(process.argv[2]);
globalThis.__state = { project: "demo", tasks: input.tasks };
const { countTasks, carriedOver, doneDuplicate } = await import("./sprint.mjs");
console.log(JSON.stringify({
  each: input.tasks.map(doneDuplicate),
  count: countTasks(input.tasks.filter(function (t) { return t.sprint === input.sprint; })),
  carried: input.closed ? carriedOver(input.closed) : null,
}));
"""


class OneRuleForDuplicates(CLITestCase):
    def setUp(self):
        super().setUp()
        self.P = ("-p", "demo")
        pm = self.pm
        pm("milestone", "add", "M")
        pm("sprint", "add", "S1", "--milestone", "M")
        pm("sprint", "add", "S2")
        pm("sprint", "start", "S1")
        for s in "abcde":
            pm("task", "add", s, "Task " + s, "--sprint", "S1")
        pm("task", "move", "a", "done")
        pm("task", "relate", "b", "duplicate", "a")
        pm("task", "move", "b", "backlog")       # reopened duplicate
        pm("task", "move", "c", "in_progress")
        pm("task", "relate", "d", "duplicate", "a")  # done duplicate
        pm("task", "move", "e", "review")

    def pm(self, *argv):
        return self.ok(*self.P, *argv)

    def pj(self, *argv):
        return self.j(*self.P, *argv)

    def tasks(self):
        conn = db.connect()
        self.addCleanup(conn.close)
        return db.list_tasks(conn, "demo")

    def strip(self, sprint, closed=None):
        if not NODE:
            self.skipTest("node is not installed")
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        src = (board_files.read("sprint.js")
               .replace('from "/core.js"', 'from "./core.mjs"')
               .replace('from "/runs.js"', 'from "./runs.mjs"'))
        for name, text in (("sprint.mjs", src), ("core.mjs", CORE),
                           ("runs.mjs", RUNS), ("run.mjs", RUN)):
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        tasks = self.tasks()
        res = subprocess.run(
            [NODE, os.path.join(tmp, "run.mjs"), json.dumps(
                {"tasks": tasks, "sprint": sprint, "closed": closed})],
            capture_output=True, text=True, timeout=60, cwd=tmp)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        # The rule itself: the same answer for every task in both languages.
        self.assertEqual(out["each"], [db.done_duplicate(t) for t in tasks])
        return out

    def test_the_rule(self):
        cases = [({"status": "done", "duplicate_of": "a"}, True),
                 ({"status": "backlog", "duplicate_of": "a"}, False),
                 ({"status": "review", "duplicate_of": "a"}, False),
                 ({"status": "done", "duplicate_of": None}, False),
                 ({"status": "done"}, False)]
        for t, want in cases:
            self.assertIs(db.done_duplicate(t), want, t)
        by = {t["slug"]: db.done_duplicate(t) for t in self.tasks()}
        self.assertEqual(by, {"a": False, "b": False, "c": False, "d": True,
                              "e": False})

    def test_every_counter_agrees_on_an_open_sprint(self):
        want = {"total": 4, "done": 1, "duplicates": 1}
        # Milestone progress (pm milestone show, Settings > Milestones).
        m = self.pj("milestone", "show", "M")
        self.assertEqual(m["tasks"], want)
        self.assertEqual(m["sprints"][0]["total"], 4)
        # pm stats.
        totals = self.pj("stats", "--sprint", "S1")["totals"]
        self.assertEqual({k: totals[k] for k in want}, want)
        # Insights (one named sprint; the page shows closed ones).
        conn = db.connect()
        self.addCleanup(conn.close)
        ins = insights.insights(conn, "demo", sprint="S1")
        s1 = [s for s in ins["sprints"] if s["name"] == "S1"][0]
        self.assertEqual((s1["tasks"], s1["done"], s1["duplicates"]),
                         (4, 1, 1))
        # The burn-up.
        burn = self.pj("stats", "--burnup", "--sprint", "S1")["totals"]
        self.assertEqual((burn["scope"], burn["completed"]), (4, 1))
        # pm sprint show / list.
        show = self.pj("sprint", "show", "S1")
        self.assertEqual((sum(show["counts"].values()), show["counts"]["done"],
                          show["duplicates"]), (4, 1, 1))
        self.assertIn("1 duplicate left out", self.pm("sprint", "show", "S1"))
        row = [s for s in self.pj("sprint", "list")["sprints"]
               if s["name"] == "S1"][0]
        self.assertEqual((sum(row["counts"].values()), row["duplicates"]),
                         (4, 1))
        self.assertIn("4 task(s), 1 done, 1 duplicate left out",
                      self.pm("sprint", "list"))
        # The sprint strip.
        count = self.strip("S1")["count"]
        self.assertEqual((count["total"], count["done"]), (4, 1))

    def test_the_retro_and_the_strip_of_the_closed_sprint(self):
        retro = self.pj("sprint", "close", "S1", "--carry-to", "S2")
        self.assertEqual(retro["done"], ["a"])
        self.assertEqual(sorted(retro["carried"]), ["b", "c", "e"])
        self.assertEqual(retro["duplicates"], ["d"])
        closed = [s for s in self.pj("sprint", "list")["sprints"]
                  if s["name"] == "S1"][0]
        out = self.strip("S1", closed)
        # In the strip: a and the done duplicate d stay in S1 (d left out),
        # b, c and e carried over: 1 + 3, as the retro and the burn-up.
        self.assertEqual(out["count"]["total"] + out["carried"], 4)
        burn = self.pj("stats", "--burnup", "--sprint", "S1")["totals"]
        self.assertEqual(burn["scope"], 4)
        s2 = self.strip("S2")["count"]
        self.assertEqual(s2["total"], 3)
        totals = self.pj("stats", "--sprint", "S2")["totals"]
        self.assertEqual((totals["total"], totals["duplicates"]), (3, 0))

    def test_a_closed_sprints_burnup_is_as_at_its_close(self):
        # burnup-duplicate-reopened-after-close: the close's done
        # duplicates come from the events, not the tasks' state now.
        retro = self.pj("sprint", "close", "S1", "--carry-to", "S2")
        want = (len(retro["done"]) + len(retro["carried"]), len(retro["done"]))
        burn = self.pj("stats", "--burnup", "--sprint", "S1")["totals"]
        self.assertEqual((burn["scope"], burn["completed"]), want)
        self.assertEqual(want, (4, 1))
        # d (a done duplicate at the close) reopened: still out of S1's
        # burn-up, as the retro listed it under duplicates.
        self.pm("task", "move", "d", "backlog")
        burn = self.pj("stats", "--burnup", "--sprint", "S1")["totals"]
        self.assertEqual((burn["scope"], burn["completed"]), want)
        # a (done at the close) marked a duplicate afterwards: still
        # delivered then.
        self.pm("task", "relate", "a", "duplicate", "c", "--force")
        self.assertTrue(db.done_duplicate([t for t in self.tasks()
                                           if t["slug"] == "a"][0]))
        burn = self.pj("stats", "--burnup", "--sprint", "S1")["totals"]
        self.assertEqual((burn["scope"], burn["completed"]), want)
        # An open sprint goes by the state now: d is in S1 no more (it
        # stayed when S1 closed), so S2's burn-up is unchanged by it.
        self.pm("sprint", "start", "S2")
        s2 = self.pj("stats", "--burnup", "--sprint", "S2")["totals"]
        self.assertEqual(s2["scope"], 3)


if __name__ == "__main__":
    unittest.main()
