"""The sprint strip and the burn-up agree on a closed sprint
(qa-bug-burnup-strip-count-mismatch, the part left after duplicates).

The burn-up (pmtool/burnup.py) keeps a closed sprint's carried-over tasks
in the scope at the close; the strip counted only the board's tasks still
in the sprint, i.e. what was done there, so a sprint that finished 2 of 16
said "2/2 done". sprint.js's carriedOver() counts retro.carried (tasks the board
has loaded, so a squad board counts its squad's; duplicates that are done left out) into
the strip's total, never as done, with a "carried over" legend key.

What still differs, by design or elsewhere: duplicates (the burn-up and
pm stats leave them out; the strip's own count is cli-leftovers-3's
change), the squad filter (the strip counts the squad, the burn-up is the
whole sprint and says so: "Whole sprint, all squads."), and a closed
sprint's tasks changed after the close (the burn-up ignores events after
it: a task reopened, or a carried task since deleted)."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from pmtool import burnup, db, relations
from tests import board_files

NODE = shutil.which("node")

CORE = ('export var state = globalThis.__state, $ = null, ALL = "*", NO_SPRINT = "none", '
        'SPRINT_PREFIX = "s:", ui = {}, el = null, LANES = [];\n'
        'export function feature() {}\n')
RUNS = "export function duration() {}\nexport function statsPayload() {}\n"
RUN = r"""
globalThis.__state = { project: "p", tasks: [] };
const { carriedOver } = await import("./sprint.mjs");
const S = globalThis.__state;
const closed = { name: "S1", status: "closed", retro: { carried: ["a", "b", "c", "d", "gone"] } };
S.tasks = [
  { project: "p", slug: "a", sprint: "S2" },
  { project: "p", slug: "b", sprint: "" },
  { project: "p", slug: "c", sprint: "S2", duplicate_of: "a", status: "done" },
  { project: "p", slug: "d", sprint: "S1" },
  { project: "q", slug: "a", sprint: "S2" },
  { project: "p", slug: "x", sprint: "S2" }];
console.log(JSON.stringify({
  closed: carriedOver(closed),
  open: carriedOver({ name: "S1", status: "active", retro: { carried: ["a"] } }),
  none: carriedOver(null),
  noRetro: carriedOver({ name: "S1", status: "closed", retro: {} }),
}));
"""


@unittest.skipUnless(NODE, "node is not installed")
class TestCarriedOver(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp)
        src = (board_files.read("sprint.js").replace('from "/core.js"', 'from "./core.mjs"')
               .replace('from "/runs.js"', 'from "./runs.mjs"'))
        for name, text in (("sprint.mjs", src), ("core.mjs", CORE), ("runs.mjs", RUNS),
                           ("run.mjs", RUN)):
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")], capture_output=True,
                             text=True, timeout=60)
        if res.returncode:
            raise AssertionError(res.stderr)
        cls.out = json.loads(res.stdout)

    def test_counts_loaded_carried_tasks_of_this_project(self):
        # a and b (moved on, or out of every sprint); not the done duplicate c,
        # not d (still in the sprint: counted by the lanes already), not a
        # task of another project, not one the board hasn't loaded.
        self.assertEqual(self.out["closed"], 2)

    def test_only_closed_sprints(self):
        self.assertEqual([self.out["open"], self.out["none"], self.out["noRetro"]], [0, 0, 0])


class TestStripWiring(unittest.TestCase):
    def test_strip_adds_them_to_the_total_as_unfilled(self):
        js = board_files.read("sprint.js")
        self.assertIn("export function carriedOver(sprint) {", js)
        self.assertNotRegex(js, r'import [^;]* from "/(?!core|runs)')  # node tests stub only these
        self.assertIn('var SEGMENTS = ["done", "review", "in_progress", "blocked", "backlog", "carried"];', js)
        self.assertIn('var LABEL = { carried: "carried over" };', js)
        self.assertIn("c.carried = carriedOver(sc.sprint);\n  c.total += c.carried;", js)
        # The backlog is a segment too (its count sits in the band); the
        # carried-over tasks stay the unfilled rest of the track.
        self.assertIn('if (k !== "carried" && n) {', js)

    def test_legend_key_is_styled(self):
        self.assertIn(".key.carried .swatch {", board_files.css())


class TestBurnupMatchesStripRule(unittest.TestCase):
    """The rule the strip follows (tasks now in the sprint, plus retro's
    carried, duplicates out) gives the burn-up's final numbers, open or
    closed."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = mock.patch.dict(os.environ, {"PM_DB": os.path.join(tmp.name, "pm.db")})
        env.start()
        self.addCleanup(env.stop)

    def strip(self, conn, name):
        tasks = [t for t in db.list_tasks(conn, "p") if not t.get("duplicate_of")]
        s = db.get_sprint(conn, "p", name)
        carried = set((s.get("retro") or {}).get("carried") or []) if s["status"] == "closed" else set()
        inside = [t for t in tasks if t["sprint"] == name]
        extra = [t for t in tasks if t["slug"] in carried and t["sprint"] != name]
        return sum(1 for t in inside if t["status"] == "done"), len(inside) + len(extra)

    def burn(self, conn, name):
        tot = burnup.burnup(conn, "p", name)["totals"]
        return tot["completed"], tot["scope"]

    def test_open_then_closed(self):
        conn = db.connect()
        self.addCleanup(conn.close)
        db.upsert_project(conn, "p")
        db.add_sprint(conn, "p", "S1")
        db.add_sprint(conn, "p", "S2")
        db.start_sprint(conn, "p", "S1")
        for slug in ("a", "b", "c", "d", "e"):
            db.add_task(conn, "p", slug, slug.upper(), sprint="S1")
        db.update_task(conn, "p", "a", status="done")
        db.update_task(conn, "p", "b", status="in_progress")
        db.update_task(conn, "p", "c", status="done")
        relations.relate(conn, "p", "c", "duplicate", "a")
        db.add_task(conn, "p", "late", "Late", sprint="S2")
        db.update_task(conn, "p", "late", sprint="S1")
        db.update_task(conn, "p", "e", sprint="S2")
        self.assertEqual(self.strip(conn, "S1"), (1, 4))
        self.assertEqual(self.burn(conn, "S1"), self.strip(conn, "S1"))
        db.close_sprint(conn, "p", "S1")
        self.assertEqual(self.strip(conn, "S1"), (1, 4))
        self.assertEqual(self.burn(conn, "S1"), self.strip(conn, "S1"))


if __name__ == "__main__":
    unittest.main()
