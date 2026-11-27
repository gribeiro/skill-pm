"""Selecting several cards and editing them together (board-bulk-edit):
``POST /api/tasks/batch`` (pmtool/routes/bulk_edit.py), the selection model
and batch planning (static/bulk-model.js), the optimistic batch write and
its one-step undo (static/bulk-write.js, under node with stubs), and the
wiring (features, hooks in keys.js, quick.js and undo.js, shortcuts, CSS)."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from pmtool import db
from tests import board_files
from tests.test_server import ServerTestCase

NODE = shutil.which("node")


def read(name):
    return board_files.served(name)


# ---------------------------------------------------------------- the route

class TestBatchRoute(ServerTestCase):
    def setUp(self):
        super().setUp()
        conn = db.connect()
        db.add_sprint(conn, "alpha", "s1")
        db.add_sprint(conn, "alpha", "old")
        db.close_sprint(conn, "alpha", "old")
        db.add_task(conn, "alpha", "full", "Full of labels",
                    labels=["a1", "a2", "a3", "a4", "a5", "a6", "a7", "a8"])
        db.add_task(conn, "alpha", "tagged", "Tagged", labels=["bug"])
        conn.close()

    def batch(self, body, status=200):
        resp, data = self.request("POST", "/api/tasks/batch", body=body)
        out = json.loads(data)
        self.assertEqual(resp.status, status, out)
        return out

    def events(self, kind="board_edit"):
        conn = db.connect()
        try:
            return [e for e in db.list_events(conn, "alpha", limit=100)
                    if e["kind"] == kind]
        finally:
            conn.close()

    def task(self, slug):
        conn = db.connect()
        try:
            return db.get_task(conn, "alpha", slug)
        finally:
            conn.close()

    def test_moves_each_task_and_shares_one_batch_id(self):
        out = self.batch({"project": "alpha", "slugs": ["api", "ui"],
                          "changes": {"status": "review", "priority": "P2"}})
        self.assertEqual(out["refused"], [])
        self.assertEqual(sorted(t["slug"] for t in out["updated"]), ["api", "ui"])
        self.assertTrue(all(t["status"] == "review" and t["priority"] == "P2"
                            for t in out["updated"]))
        evs = self.events()
        self.assertEqual(len(evs), 2)
        self.assertEqual({e["data"]["batch"] for e in evs}, {out["batch"]})
        self.assertTrue(all(e["data"]["source"] == "local-board" for e in evs))
        self.assertEqual(evs[0]["data"]["changes"]["status"]["new"], "review")
        # The db's own status events are logged as for a single edit.
        self.assertEqual(len(self.events("status")), 2)

    def test_partial_refusal_names_the_task_and_keeps_the_rest(self):
        out = self.batch({"project": "alpha", "slugs": ["full", "tagged", "nope"],
                          "changes": {"labels_add": ["Urgent"], "labels_remove": ["bug"]}})
        self.assertEqual([t["slug"] for t in out["updated"]], ["tagged"])
        self.assertEqual(self.task("tagged")["labels"], ["urgent"])
        refused = {r["slug"]: r["error"] for r in out["refused"]}
        self.assertIn("at most 8 labels", refused["full"])
        self.assertIn("no task 'nope'", refused["nope"])
        self.assertEqual(len(self.task("full")["labels"]), 8)
        self.assertEqual(len(self.events()), 1)

    def test_unchanged_tasks_are_updated_without_an_event(self):
        out = self.batch({"project": "alpha", "slugs": ["api"], "changes": {"priority": "P0"}})
        self.assertEqual([t["slug"] for t in out["updated"]], ["api"])
        self.assertEqual(self.events(), [])

    def test_sprint_and_owner(self):
        out = self.batch({"project": "alpha", "slugs": ["api", "ui"],
                          "changes": {"sprint": "s1", "owner": "you"}})
        self.assertEqual({(t["sprint"], t["owner"]) for t in out["updated"]}, {("s1", "you")})
        self.batch({"project": "alpha", "slugs": ["api"], "changes": {"sprint": ""}})
        self.assertIsNone(self.task("api")["sprint"])

    def test_validation(self):
        bad = [
            ({"slugs": ["api"], "changes": {"status": "done"}}, 400, "project is required"),
            ({"project": "zzz", "slugs": ["api"], "changes": {"status": "done"}}, 404, "unknown project"),
            ({"project": "alpha", "slugs": [], "changes": {"status": "done"}}, 400, "non-empty list"),
            ({"project": "alpha", "slugs": ["api"], "changes": {}}, 400, "at least one"),
            ({"project": "alpha", "slugs": ["api"], "changes": {"notes": "x"}}, 400, "unknown change"),
            ({"project": "alpha", "slugs": ["api"], "changes": {"status": "later"}}, 400, "invalid status"),
            ({"project": "alpha", "slugs": ["api"], "changes": {"priority": 1}}, 400, "must be a string"),
            ({"project": "alpha", "slugs": ["api"], "changes": {"sprint": "old"}}, 400, "closed"),
            ({"project": "alpha", "slugs": ["api"], "changes": {"sprint": "nope"}}, 400, "nope"),
            ({"project": "alpha", "slugs": ["api"], "changes": {"labels_add": ["!"]}}, 400, "invalid label"),
            ({"project": "alpha", "slugs": ["api"], "changes": {"labels_add": ["x"], "labels_remove": ["x"]}},
             400, "both added and removed"),
            ({"project": "alpha", "slugs": ["api"], "changes": {"labels_add": []}}, 400, "no changes"),
            ({"project": "alpha", "slugs": ["s%d" % i for i in range(201)], "changes": {"status": "done"}},
             400, "at most 200"),
            ({"project": "alpha", "slugs": ["api"], "changes": {"status": "done"}, "extra": 1}, 400, "unknown field"),
        ]
        for body, status, text in bad:
            with self.subTest(body=body):
                self.assertIn(text, self.batch(body, status)["error"])
        self.assertEqual(self.events(), [])

    def test_duplicate_slugs_are_written_once(self):
        out = self.batch({"project": "alpha", "slugs": ["api", "api"], "changes": {"status": "blocked"}})
        self.assertEqual(len(out["updated"]), 1)
        self.assertEqual(len(self.events()), 1)

    def test_single_edit_still_logs_as_before(self):
        resp, data = self.request("POST", "/api/tasks/alpha/api", body={"priority": "P1"})
        self.assertEqual(resp.status, 200, data)
        ev = self.events()[0]
        self.assertEqual(ev["data"]["fields"], {"priority": "P1"})
        self.assertNotIn("batch", ev["data"])


# ---------------------------------------------------------------- the model

NODE_CORE = r"""
export var LANE_LABEL = { backlog: "Backlog", in_progress: "In progress", review: "Review", blocked: "Blocked", done: "Done" };
export var state = { tasks: [], pending: {}, pendingSeq: {}, errors: {} };
export var ui = { renders: 0, render: function () { ui.renders++; } };
export var calls = [];
export function feature() {}
export function findTask(id) { return state.tasks.filter(function (t) { return t.id === id; })[0] || null; }
// The server: refuses slugs in globalThis.REFUSE, writes the rest.
export function api(m, p, b) {
  calls.push([m, p, JSON.parse(JSON.stringify(b))]);
  var updated = [], refused = [];
  b.slugs.forEach(function (s) {
    if ((globalThis.REFUSE || []).indexOf(s) >= 0) { refused.push({ slug: s, error: "no way" }); return; }
    var t = state.tasks.filter(function (x) { return x.slug === s; })[0];
    var row = Object.assign({}, t);
    ["status", "priority", "owner", "sprint"].forEach(function (k) { if (k in b.changes) row[k] = b.changes[k]; });
    if (b.changes.labels_add || b.changes.labels_remove) {
      row.labels = row.labels.concat((b.changes.labels_add || []).filter(function (n) { return row.labels.indexOf(n) < 0; }))
        .filter(function (n) { return (b.changes.labels_remove || []).indexOf(n) < 0; }).sort();
    }
    row.updated = "later";
    updated.push(row);
  });
  return Promise.resolve({ batch: "b1", updated: updated, refused: refused });
}
"""

NODE_UNDO = r"""
export var said = [], stack = [];
export function say(m) { said.push(m); }
export function undoable(m, run) { said.push(m); stack.push(run); }
"""

NODE_RUNS = r"""
export function runKey(t) { return t.live ? [true, 1, null, 0, false] : null; }
"""

NODE_RUN = r"""
import * as m from "./bulk-model.mjs";
import * as core from "./core.mjs";
import * as undo from "./undo.mjs";
import * as w from "./bulk-write.mjs";
var out = {};

// selection
var s = m.selection(), seq = ["a", "b", "c", "d", "e"];
s.toggle("b"); out.toggle = s.list();
s.extend(seq, "d"); out.extend = s.list();
s.extend(seq, "c"); out.shrink = s.list();
s.extend(seq, "a"); out.backwards = s.list();
s.toggle("e"); s.extend(seq, "d"); out.newAnchor = [s.list(), s.anchor()];
out.outside = (s.extend(["x", "y"], "y"), [s.list(), s.anchor()]);
out.added = s.add(["a", "z"]);
out.pruned = s.prune(function (id) { return id !== "z" && id !== "y"; });
out.afterPrune = [s.list(), s.anchor()];
out.scopeFirst = s.scope("p1");
out.scopeSame = s.scope("p1");
out.scopeNew = [s.scope("p2"), s.size()];
out.cleared = (s.toggle("q"), s.clear());

// planning
var T = [
  { id: "1", project: "p", slug: "one", title: "One", status: "backlog", priority: "P1", owner: "pm", sprint: null, labels: ["bug"] },
  { id: "2", project: "p", slug: "two", title: "Two", status: "review", priority: "P0", owner: "pm", sprint: "s1", labels: [] },
  { id: "3", project: "q", slug: "three", title: "", status: "review", priority: "P2", owner: "you", sprint: "", labels: ["ux"] }];
out.plan = m.plan(T, { status: "review", sprint: "" });
out.labels = m.plan(T, { labels_add: ["ux"], labels_remove: ["bug"] });
out.calls = m.calls(m.plan(T, { priority: "P0" }).entries);
out.reverse = m.reverse(out.labels.entries[0]);
out.since = [m.changedSince({ status: "review", sprint: "" }, out.plan.entries[0]),
             m.changedSince({ status: "done", sprint: "" }, out.plan.entries[0])];
var many = []; for (var i = 0; i < 12; i++) many.push({ id: "m" + i, after: { status: "backlog" }, before: { status: "review" } });
out.confirmMany = m.needsConfirm(many, {}, function () { return false; });
out.confirmLive = m.needsConfirm([{ id: "x", before: { status: "in_progress" }, after: { status: "blocked" } }],
                                 { x: { live: true } }, function (t) { return t.live; });
out.confirmNot = m.needsConfirm([{ id: "x", before: { priority: "P1" }, after: { priority: "P0" } }], {}, function () { return true; });
out.confirmText = m.confirmText({ n: 12, live: 3, to: "backlog" }, core.LANE_LABEL);
out.phrase = m.phrase({ status: "review", priority: "P0" }, "4 tasks", core.LANE_LABEL);
out.phraseBack = m.phrase({ priority: null, status: null }, "4 tasks", core.LANE_LABEL, true);
out.refused = m.refusedText([{ title: "A", error: "x" }, { title: "B", error: "y" }, { title: "C", error: "z" }, { title: "D", error: "w" }]);
out.summary = m.summary([{ changes: { priority: "P1", labels_add: ["a"] } }, { changes: { priority: "P2", labels_add: ["b"] } }]);

// writing: optimistic, partial refusal, one undo
core.state.tasks = JSON.parse(JSON.stringify(T)).concat([
  { id: "4", project: "p", slug: "four", title: "Four", status: "in_progress", priority: "P1", owner: "worker", sprint: null, labels: [], live: true }]);
globalThis.REFUSE = ["two"];
var p = w.batchEdit(["1", "2", "4"], { priority: "P2" });
out.optimistic = core.state.tasks.map(function (t) { return t.priority; });
await p;
out.afterWrite = core.state.tasks.map(function (t) { return t.priority + (core.state.pending[t.id] ? "*" : ""); });
out.writeCalls = core.calls.slice();
out.writeSaid = undo.said.slice();
globalThis.REFUSE = [];
core.calls.length = 0;
core.state.tasks[0].priority = "P0"; // changed since by someone else
await undo.stack.pop()();
out.undoCalls = core.calls.slice();
out.undoSaid = undo.said[undo.said.length - 1];
out.afterUndo = core.state.tasks.map(function (t) { return t.priority; });

// the guard: moving a task with a worker running asks first
var asked = null;
w.setConfirm(function (text, ok, done) { asked = [text, ok]; done(false); });
await w.batchEdit(["4"], { status: "backlog" });
out.asked = asked;
out.declined = undo.said[undo.said.length - 1];
out.nothing = (await w.batchEdit(["2"], { status: "review" }), undo.said[undo.said.length - 1]);
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node is not installed")
class TestModelAndWrites(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp)

        def put(name, text):
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)

        def local(src):
            return re.sub(r'from "/([\w-]+)\.js"', r'from "./\1.mjs"', src)

        put("core.mjs", NODE_CORE)
        put("undo.mjs", NODE_UNDO)
        put("runs.mjs", NODE_RUNS)
        put("bulk-model.mjs", local(read("bulk-model.js")))
        put("bulk-write.mjs", local(read("bulk-write.js")))
        put("run.mjs", NODE_RUN)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")], capture_output=True,
                             text=True, timeout=60)
        if res.returncode:
            raise AssertionError(res.stderr)
        cls.out = json.loads(res.stdout)

    def test_selection(self):
        o = self.out
        self.assertEqual(o["toggle"], ["b"])
        self.assertEqual(o["extend"], ["b", "c", "d"])
        self.assertEqual(o["shrink"], ["b", "c"])        # back toward the anchor
        self.assertEqual(o["backwards"], ["b", "a"])     # and past it
        self.assertEqual(o["newAnchor"], [["b", "a", "e", "d"], "e"])
        self.assertEqual(o["outside"], [["b", "a", "e", "d", "y"], "y"])
        self.assertEqual(o["added"], 1)
        self.assertEqual(o["pruned"], ["y", "z"])
        self.assertEqual(o["afterPrune"], [["b", "a", "e", "d"], None])
        self.assertFalse(o["scopeFirst"])
        self.assertFalse(o["scopeSame"])
        self.assertEqual(o["scopeNew"], [True, 0])
        self.assertEqual(o["cleared"], 1)

    def test_plan_keeps_only_what_changes(self):
        p = self.out["plan"]
        self.assertEqual([e["id"] for e in p["entries"]], ["1", "2"])
        self.assertEqual(p["entries"][0]["before"], {"status": "backlog"})
        self.assertEqual(p["entries"][0]["changes"], {"status": "review"})
        self.assertEqual(p["entries"][1]["changes"], {"sprint": ""})
        self.assertEqual([t["id"] for t in p["unchanged"]], ["3"])
        lab = self.out["labels"]
        self.assertEqual([e["id"] for e in lab["entries"]], ["1", "2"])
        self.assertEqual(lab["entries"][0]["after"], {"labels": ["ux"]})
        self.assertEqual(lab["entries"][0]["before"], {"labels": ["bug"]})

    def test_calls_group_by_project_and_changes(self):
        self.assertEqual(self.out["calls"], [
            {"project": "p", "slugs": ["one"], "changes": {"priority": "P0"}, "ids": ["1"]},
            {"project": "q", "slugs": ["three"], "changes": {"priority": "P0"}, "ids": ["3"]}])

    def test_reverse_and_changed_since(self):
        r = self.out["reverse"]
        self.assertEqual(r["changes"], {"labels_add": ["bug"], "labels_remove": ["ux"]})
        self.assertEqual(r["after"], {"labels": ["bug"]})
        self.assertEqual(self.out["since"], [None, "status"])

    def test_guard_and_sentences(self):
        o = self.out
        self.assertEqual(o["confirmMany"], {"n": 12, "live": 0, "to": "backlog"})
        self.assertEqual(o["confirmLive"], {"n": 1, "live": 1, "to": "blocked"})
        self.assertIsNone(o["confirmNot"])
        self.assertEqual(o["confirmText"], "Move 12 tasks to Backlog? 3 have a worker running.")
        self.assertEqual(o["phrase"], "Moved 4 tasks to Review; changed priority of 4 tasks to P0")
        self.assertEqual(o["phraseBack"], "Moved 4 tasks back to their lanes; changed priority of 4 tasks back")
        self.assertEqual(o["refused"], "4 refused: A: x; B: y; C: z; and 1 more")
        self.assertEqual(o["summary"], {"priority": None, "labels_add": ["a", "b"]})

    def test_write_is_optimistic_and_rolls_back_the_refused(self):
        o = self.out
        self.assertEqual(o["optimistic"], ["P2", "P2", "P2", "P2"])
        self.assertEqual(o["afterWrite"], ["P2", "P0", "P2", "P2"])
        self.assertEqual(len(o["writeCalls"]), 1)
        self.assertEqual(o["writeCalls"][0][:2], ["POST", "/api/tasks/batch"])
        self.assertEqual(o["writeCalls"][0][2], {"project": "p", "slugs": ["one", "two", "four"],
                                                 "changes": {"priority": "P2"}})
        self.assertEqual(o["writeSaid"], ["Changed priority of 2 tasks to P2; 1 refused: Two: no way"])

    def test_one_undo_skips_tasks_changed_since(self):
        o = self.out
        self.assertEqual(o["undoCalls"], [["POST", "/api/tasks/batch",
                                           {"project": "p", "slugs": ["four"], "changes": {"priority": "P1"}}]])
        self.assertEqual(o["afterUndo"], ["P0", "P0", "P2", "P1"])
        self.assertEqual(o["undoSaid"], "Changed priority of Four back to P1; skipped One changed since "
                                        "(priority is now P0)")

    def test_guard_asks_and_a_no_writes_nothing(self):
        self.assertEqual(self.out["asked"], ["Move 1 task to Backlog? 1 has a worker running.", "Move 1 task"])
        self.assertEqual(self.out["declined"], "Didn't move the 1 task")
        self.assertEqual(self.out["nothing"], "Two already has status Review")


# ---------------------------------------------------------------- wiring

class TestWiring(unittest.TestCase):
    def test_features_and_orders(self):
        f = board_files.features()
        self.assertEqual(f["bulk-edit"][1], 360)
        self.assertEqual(f["bulk-bar"][1], 362)
        self.assertIn("bulk-model.js", board_files.MODULES)

    def test_hooks_in_shared_modules_are_small_public_functions(self):
        self.assertIn("export function moveAction(spec)", read("keys.js"))
        self.assertIn("export function quickGroup(spec)", read("quick.js"))
        self.assertIn("export function undoable(msg, run, id)", read("undo.js"))
        js = read("bulk-edit.js")
        for hook in ("moveAction(spec)", "cardAction(spec)", "quickGroup({"):
            self.assertIn(hook, js)

    def test_selection_runs_before_keys_and_display_move(self):
        js = read("bulk-edit.js")
        # Capture on #board: before keys.js's Shift+arrows and the card's click.
        self.assertIn('boardEl.addEventListener("keydown", onBoardKey, true)', js)
        self.assertIn('boardEl.addEventListener("click", onClick, true)', js)
        # Capture on document: before display-move.js's capture drop on #board.
        self.assertIn('document.addEventListener("drop", onDrop, true)', js)
        self.assertIn('document.addEventListener("keydown", onEscape, true)', js)

    def test_shortcuts_are_listed(self):
        html = read("index.html")
        self.assertIn("Select or deselect the card", html)
        self.assertIn("With cards selected", html)

    def test_x_is_not_taken_by_another_feature(self):
        for name in board_files.MODULES:
            if name.startswith("bulk-"):
                continue
            js = read(name)
            self.assertNotRegex(js, r'key\s*===?\s*"[xX]"', name)

    def test_css_is_structural(self):
        css = read("css/360-board-bulk-edit.css")
        self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b")
        self.assertNotRegex(css, r"rgba?\(")
        self.assertIn("var(--accent)", css)
        self.assertIn("prefers-reduced-motion", read("app.css"))  # --t covers it


if __name__ == "__main__":
    unittest.main()
