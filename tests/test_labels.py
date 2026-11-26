"""Task labels: the v6 migration, db rules, the CLI flags, the board API and
the static wiring (labels.js, the card chips, the sheet editor, ?label=)."""
import json
import os
import pathlib
import re
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from unittest import mock

from pmtool import db, server
from tests.test_cli import CLITestCase
from tests.test_server import ServerTestCase
from tests import board_files

STATIC = server.STATIC_DIR


def read(name):
    # index.html as served; "app.css" is every stylesheet (tests/board_files.py).
    return board_files.served(name)


def labels_migration_index():
    for i, step in enumerate(db.MIGRATIONS):
        sql = step if isinstance(step, str) else step[0]
        if "ADD COLUMN labels" in sql:
            return i
    raise AssertionError("no labels migration")


class TestMigrationV6(unittest.TestCase):
    def test_labels_is_v6_and_additive(self):
        idx = labels_migration_index()
        self.assertEqual(idx, 5)
        sql = db.MIGRATIONS[idx]
        self.assertIsInstance(sql, str)
        self.assertNotRegex(sql, r"(?i)\b(DROP|DELETE|UPDATE)\b")

    def test_v5_db_migrates_with_tasks_kept(self):
        idx = labels_migration_index()
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "v5.db"
            old = sqlite3.connect(str(path))
            old.row_factory = sqlite3.Row
            with mock.patch.object(db, "MIGRATIONS", db.MIGRATIONS[:idx]):
                self.assertEqual(db.migrate(old), 5)
            old.execute("INSERT INTO projects (name, updated) VALUES ('legacy', 'x')")
            for i in range(80):
                old.execute("INSERT INTO tasks (id, project, slug, title, notes,"
                            " created, updated) VALUES (?, 'legacy', ?, ?, 'n',"
                            " 'x', 'x')", ("legacy--t%d" % i, "t%d" % i, "T%d" % i))
            old.execute("INSERT INTO task_deps VALUES ('legacy--t1', 'legacy--t0')")
            old.commit()
            events = old.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            old.close()

            conn = db.connect(path)
            try:
                self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0],
                                 len(db.MIGRATIONS))
                tasks = db.list_tasks(conn, "legacy")
                self.assertEqual(len(tasks), 80)
                self.assertTrue(all(t["labels"] == [] for t in tasks))
                t1 = db.get_task(conn, "legacy", "t1")
                self.assertEqual((t1["title"], t1["notes"], t1["depends_on"]),
                                 ("T1", "n", ["t0"]))
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM events")
                                 .fetchone()[0], events)
                t = db.update_task(conn, "legacy", "t1", labels=["bug"])
                self.assertEqual(t["labels"], ["bug"])
            finally:
                conn.close()
            # Running the migrations again is a no-op.
            conn = db.connect(path)
            try:
                self.assertEqual(db.get_task(conn, "legacy", "t1")["labels"], ["bug"])
            finally:
                conn.close()


class TestDBLabels(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.conn = db.connect(pathlib.Path(self.tmp.name) / "pm.db")
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "p")

    def test_clean_labels_rules(self):
        self.assertEqual(db.clean_labels(["  UX ", "bug", "ux", "Needs   Design"]),
                         ["bug", "needs design", "ux"])
        self.assertEqual(db.clean_labels("a, b,,"), ["a", "b"])
        self.assertEqual(db.clean_labels(None), [])
        self.assertEqual(db.clean_labels(""), [])
        self.assertEqual(db.clean_labels(["x" * 32]), ["x" * 32])
        self.assertEqual(db.clean_labels(["a_b-c 1"]), ["a_b-c 1"])
        for bad in (["x" * 33], ["-x"], ["_x"], [" "], ["a/b"], ["été"],
                    [3], 5, ["a,b"]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                db.clean_labels(bad)
        names = ["l%d" % i for i in range(8)]
        self.assertEqual(db.clean_labels(names + ["l0"]), sorted(names))
        with self.assertRaisesRegex(ValueError, "at most 8"):
            db.clean_labels(names + ["l8"])

    def test_add_update_and_events(self):
        t = db.add_task(self.conn, "p", "a", "A", labels=["Bug", "ux"])
        self.assertEqual(t["labels"], ["bug", "ux"])
        ev = db.list_events(self.conn, "p", task_id=t["id"], limit=1)[0]
        self.assertEqual(ev["data"]["labels"], ["bug", "ux"])
        self.assertEqual(db.add_task(self.conn, "p", "b", "B")["labels"], [])
        t = db.update_task(self.conn, "p", "a", labels=["ux", "found-by-worker"])
        self.assertEqual(t["labels"], ["found-by-worker", "ux"])
        ev = db.list_events(self.conn, "p", task_id=t["id"], limit=1)[0]
        self.assertEqual((ev["kind"], ev["data"]), ("update", {"changes": {"labels": {
            "old": ["bug", "ux"], "new": ["found-by-worker", "ux"]}}}))
        last = ev["id"]
        db.update_task(self.conn, "p", "a", labels=["UX", "found-by-worker"])
        self.assertEqual(db.latest_event_id(self.conn, "p"), last)  # no change
        t = db.update_task(self.conn, "p", "a", status="in_progress", labels=[])
        ev = db.list_events(self.conn, "p", task_id=t["id"], limit=1)[0]
        self.assertEqual(ev["kind"], "status")
        self.assertEqual(ev["data"]["changes"]["labels"]["new"], [])
        with self.assertRaises(ValueError):
            db.update_task(self.conn, "p", "a", labels=["-no"])

    def test_filters(self):
        db.add_task(self.conn, "p", "a", "A", labels=["bug", "ux"])
        db.add_task(self.conn, "p", "b", "B", labels=["bug"])
        db.add_task(self.conn, "p", "c", "C")
        slugs = lambda ts: [t["slug"] for t in ts]
        self.assertEqual(slugs(db.list_tasks(self.conn, "p", labels=["bug"])), ["a", "b"])
        self.assertEqual(slugs(db.list_tasks(self.conn, "p", labels=["BUG", "ux"])), ["a"])
        self.assertEqual(slugs(db.list_tasks(self.conn, "p", labels=[])), ["a", "b", "c"])
        self.assertEqual(slugs(db.ready_tasks(self.conn, "p", labels=["ux"])), ["a"])

    def test_bad_stored_json_reads_as_empty(self):
        db.add_task(self.conn, "p", "a", "A")
        with self.conn:
            self.conn.execute("UPDATE tasks SET labels = 'nope' WHERE slug = 'a'")
        self.assertEqual(db.get_task(self.conn, "p", "a")["labels"], [])


class TestCLILabels(CLITestCase):
    def test_add_update_list_next_show(self):
        t = self.j("-p", "demo", "task", "add", "a", "A", "--label", "Bug",
                   "--label", "ux,found-by-worker")
        self.assertEqual(t["labels"], ["bug", "found-by-worker", "ux"])
        self.assertEqual(self.j("-p", "demo", "task", "add", "b", "B")["labels"], [])
        t = self.j("-p", "demo", "task", "update", "b", "--add-label", "ux",
                   "--add-label", "Needs Design")
        self.assertEqual(t["labels"], ["needs design", "ux"])
        t = self.j("-p", "demo", "task", "update", "a", "--remove-label", "UX",
                   "--remove-label", "not-there")
        self.assertEqual(t["labels"], ["bug", "found-by-worker"])
        t = self.j("-p", "demo", "task", "update", "a", "--labels", "x,y",
                   "--add-label", "z", "--remove-label", "y")
        self.assertEqual(t["labels"], ["x", "z"])
        out = self.j("-p", "demo", "task", "list", "--label", "ux")
        self.assertEqual(([t["slug"] for t in out["tasks"]], out["labels"]), (["b"], ["ux"]))
        self.assertIn("labels: needs design,ux", self.ok("-p", "demo", "task", "list"))
        nxt = self.j("-p", "demo", "next", "--label", "x")
        self.assertEqual([t["slug"] for t in nxt["tasks"]], ["a"])
        self.assertEqual(self.j("-p", "demo", "next")["tasks"][1]["labels"],
                         ["needs design", "ux"])
        show = self.j("-p", "demo", "task", "show", "a")
        self.assertEqual(show["labels"], ["x", "z"])
        self.assertIn("labels: x, z", self.ok("-p", "demo", "task", "show", "a"))
        self.assertEqual(self.j("-p", "demo", "task", "update", "a", "--labels", "")["labels"], [])
        st = self.j("-p", "demo", "status")
        self.assertTrue(all(isinstance(t["labels"], list)
                            for col in st["columns"].values() for t in col))
        self.assertTrue(all(isinstance(t["labels"], list) for t in st["needs_you"] + st["escalations"]))

    def test_invalid_labels_exit_2(self):
        self.ok("-p", "demo", "task", "add", "a", "A")
        for argv in (("task", "add", "b", "B", "--label=-x"),
                     ("task", "update", "a", "--add-label", "x" * 33),
                     ("task", "update", "a", "--labels", "a/b"),
                     ("task", "update", "a", "--labels", ",".join("l%d" % i for i in range(9))),
                     ("task", "list", "--label", "!"),
                     ("next", "--label", "a/b")):
            with self.subTest(argv=argv):
                out, err = self.pm_fail("-p", "demo", *argv)
                self.assertRegex(err, "label")
        conn = db.connect()
        self.addCleanup(conn.close)
        self.assertIsNone(db.get_task(conn, "demo", "b"))
        self.assertEqual(db.get_task(conn, "demo", "a")["labels"], [])


class TestServerLabels(ServerTestCase):
    def test_payloads_have_labels(self):
        for t in self.get("/api/tasks?project=alpha")["tasks"]:
            self.assertEqual(t["labels"], [])
        self.assertEqual(self.get("/api/tasks/alpha/api")["task"]["labels"], [])

    def test_post_labels(self):
        t = self.post("/api/tasks/alpha/api", {"labels": [" UX", "bug", "ux"]})
        self.assertEqual(t["labels"], ["bug", "ux"])
        conn = db.connect()
        ev = db.list_events(conn, "alpha", task_id="alpha--api", limit=2)
        conn.close()
        self.assertEqual(ev[0]["kind"], "board_edit")
        self.assertEqual(ev[0]["data"]["changes"], {"labels": {"old": [], "new": ["bug", "ux"]}})
        self.assertEqual(ev[1]["data"]["changes"]["labels"]["new"], ["bug", "ux"])
        self.assertEqual(self.get("/api/tasks/alpha/api")["task"]["labels"], ["bug", "ux"])
        self.assertEqual(self.post("/api/tasks/alpha/api", {"labels": []})["labels"], [])

    def test_post_bad_labels(self):
        for body in ({"labels": "bug"}, {"labels": [1]}, {"labels": None},
                     {"labels": ["-x"]}, {"labels": ["x" * 33]},
                     {"labels": ["l%d" % i for i in range(9)]}):
            with self.subTest(body=body):
                msg = self.error("POST", "/api/tasks/alpha/api", 400, body=body)
                self.assertIn("label", msg)
        self.assertEqual(self.get("/api/tasks/alpha/api")["task"]["labels"], [])

    def test_squad_payload_tasks_have_labels(self):
        from pmtool import squads
        conn = db.connect()
        squads.add_squad(conn, "alpha", "core")
        db.update_task(conn, "alpha", "api", squad="core", labels=["bug"],
                       status="in_progress")
        conn.close()
        data = self.get("/api/tasks?project=alpha&squad=core")
        self.assertEqual([t["labels"] for t in data["tasks"]], [["bug"]])


class TestStaticLabels(unittest.TestCase):
    def test_card_uses_chips_and_keys_on_labels(self):
        board = read("board.js")
        self.assertIn('import { labelChips } from "/labels.js";', board)
        self.assertIn("t.labels,", board)
        self.assertIn("var lc = labelChips(t); if (lc) meta.append(lc);", board)

    def test_sheet_editor_markup_and_wiring(self):
        html = read("index.html")
        sheet = re.search(r'<dialog id="detail".*?</dialog>', html, re.S).group(0)
        self.assertIn('<label class="sr-only" for="detail-label-new">Add a label</label>', sheet)
        self.assertIn('id="detail-labels" aria-labelledby="detail-labels-h"', sheet)
        self.assertIn('maxlength="32"', sheet)
        self.assertIn('id="detail-labels-state" role="status"', sheet)
        detail = read("detail.js")
        self.assertIn("renderLabels(t);", detail)
        self.assertIn("bindLabels(edit);", detail)
        js = read("labels.js")
        self.assertIn('"Remove label " + n', js)
        self.assertNotIn("innerHTML", js)

    def test_filter_select(self):
        html = read("index.html")
        row = re.search(r'id="filter-row".*?</div>\s*<div class="wrap notice"', html, re.S).group(0)
        self.assertIn('<label class="filter" for="filter-label" id="filter-label-wrap" hidden>', row)
        self.assertIn('<select id="filter-label">', row)
        self.assertIn('FILTER_KEYS = ["q", "pri", "owner", "label"]', read("filter.js"))
        self.assertIn("(f.label ? 1 : 0)", read("phone.js"))

    def test_chip_tones_are_contrast_checked(self):
        css = read("app.css")
        found = re.findall(r'\.label-chip\[data-tone="(\d)"\] \{ color: var\(--([\w-]+)\); '
                           r'background: var\(--([\w-]+)\);', css)
        tones = {n: (fg, bg) for n, fg, bg in found}
        self.assertEqual(sorted(tones), ["0", "1", "2", "3"])
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "contrast_check", os.path.join(os.path.dirname(STATIC), "..", "scripts",
                                           "contrast_check.py"))
        cc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cc)
        pairs = {(fg, bg) for fg, bg, minimum, _ in cc.PAIRS if minimum == cc.TEXT}
        for fg, bg in tones.values():
            self.assertIn((fg, bg), pairs)


NODE = shutil.which("node")
STUB = """
export var state = { tasks: [] };
export function $() { return null; }
export function findTask() { return null; }
export function el(tag, cls, text) {
  return { tag, className: cls || "", text: text == null ? "" : String(text), dataset: {}, kids: [],
           append(...k) { this.kids.push(...k); } };
}
"""
RUN = """
import { cleanLabel, tone, labelChips, knownLabels, TONES } from "./labels.mjs";
const out = {};
out.clean = ["  Needs   Design ", "-x", "", "x".repeat(33), "bug"].map(cleanLabel);
out.tones = ["bug", "ux", "found-by-worker", "bug"].map(tone);
out.inRange = Array.from({length: 50}, (_, i) => tone("l" + i)).every(n => n >= 0 && n < TONES);
const c = labelChips({labels: ["a", "b", "c", "d", "e"]});
out.chips = c.kids.map(k => [k.className, k.text, k.dataset.tone === undefined ? null : k.dataset.tone]);
out.moreKids = c.kids[4].kids.map(k => k.text);
out.none = labelChips({labels: []});
out.noField = labelChips({});
out.known = knownLabels([{labels: ["ux", "bug"]}, {}, {labels: ["bug"]}]);
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node is not installed")
class TestLabelFunctions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp)
        src = read("labels.js").replace('from "/core.js"', 'from "./core.mjs"')
        for name, text in (("labels.mjs", src), ("core.mjs", STUB), ("run.mjs", RUN)):
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")], capture_output=True,
                             text=True, timeout=30)
        if res.returncode:
            raise AssertionError(res.stderr)
        cls.out = json.loads(res.stdout)

    def test_clean_matches_server_rules(self):
        c = self.out["clean"]
        self.assertEqual(c[0], {"name": "needs design"})
        self.assertIn("error", c[1])
        self.assertIn("error", c[2])
        self.assertIn("error", c[3])
        self.assertEqual(c[4], {"name": "bug"})

    def test_tone_is_stable(self):
        t = self.out["tones"]
        self.assertEqual(t[0], t[3])
        self.assertTrue(self.out["inRange"])

    def test_card_chips_truncate_after_three(self):
        chips = self.out["chips"]
        self.assertEqual(chips[0][:2], ["sr-only", "Labels: "])
        self.assertEqual([c[1] for c in chips[1:4]], ["a", "b", "c"])
        self.assertTrue(all(c[0] == "label-chip" and c[2] is not None for c in chips[1:4]))
        self.assertEqual(chips[4][:2], ["label-more", "+2"])
        self.assertEqual(self.out["moreKids"], [" more: d, e"])
        self.assertIsNone(self.out["none"])
        self.assertIsNone(self.out["noField"])
        self.assertEqual(self.out["known"], ["bug", "ux"])


if __name__ == "__main__":
    unittest.main()
