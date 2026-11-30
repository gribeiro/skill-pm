"""Incremental board refresh (board-incremental-refresh).

poll.js refetches only the tasks a poll's events name, board.js keeps card
and lane nodes whose content didn't change, and reconcile.js moves the "ago"
labels in place. The browser behaviour (request counts, node identity,
selection, scroll) is checked in headless Chrome; these tests pin the wiring
and, when Node is installed, patchPlan() and syncChildren() themselves."""
import glob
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
PKG = os.path.dirname(STATIC)
NODE = shutil.which("node")


def read(name):
    # index.html as served; "app.css" is every stylesheet (tests/board_files.py).
    return board_files.served(name)


def task_kinds():
    """poll.js's TASK_KINDS plus every kind a module registers with
    eventKind("kind", { task: true, ... }) (state.js)."""
    m = re.search(r"var TASK_KINDS = \[([^\]]*)\]", read("poll.js"))
    kinds = re.findall(r'"([a-z_]+)"', m.group(1))
    for name in board_files.MODULES:
        code = re.sub(r"(?m)^\s*//.*$", "", read(name))  # not the examples in comments
        kinds += re.findall(r'eventKind\("([a-z_]+)",\s*\{\s*task: true\b', code)
    return kinds


def logged_kinds():
    """Event kinds pmtool logs: {kind: [task_id argument source, ...]}."""
    out = {}
    consts = {"START": "run_start", "FINISH": "run_finish"}
    call = re.compile(r'(?:_log|log_event)\(\s*[\w.]+,\s*[\w."\[\]]+,\s*'
                      r'("([a-z_]+)"|START|FINISH|kind|"squad_" \+ kind)\s*,\s*([^,)]*)')
    for path in glob.glob(os.path.join(PKG, "**", "*.py"), recursive=True):
        with open(path, encoding="utf-8") as f:
            src = f.read()
        for m in call.finditer(src):
            kind = m.group(2) or consts.get(m.group(1), m.group(1))
            out.setdefault(kind, []).append(m.group(3).strip())
    return out


class TestEventKinds(unittest.TestCase):
    def test_task_kinds_are_logged_with_a_task_id(self):
        logged = logged_kinds()
        for kind in task_kinds():
            with self.subTest(kind=kind):
                self.assertIn(kind, logged)
                self.assertTrue(any(a != "None" for a in logged[kind]), logged[kind])

    def test_kinds_that_change_more_than_a_task_refetch_everything(self):
        kinds = set(task_kinds())
        for kind in logged_kinds():
            if re.match(r"^(project|sprint_|squad|gc)", kind) or "squad_" in kind:
                with self.subTest(kind=kind):
                    self.assertNotIn(kind, kinds)
        for kind in ("project", "sprint_add", "sprint_start", "sprint_close", "squad",
                     "squad_integrate", "gc", "push_resumed"):
            self.assertNotIn(kind, kinds)

    def test_every_task_scoped_kind_is_classified(self):
        # A kind newly logged with a task_id must be added to TASK_KINDS (if
        # it changes only that task) or else refetch everything by design.
        kinds = set(task_kinds())
        scoped = {k for k, args in logged_kinds().items()
                  if re.match(r"^[a-z_]+$", k) and k != "kind" and any(a != "None" for a in args)}
        self.assertTrue(scoped)
        self.assertEqual(scoped - kinds, set())


class TestWiring(unittest.TestCase):
    def test_poll_patches_and_keeps_a_safety_net(self):
        poll = read("poll.js")
        self.assertIn("export var timing = { fullMs: 60000 };", poll)
        self.assertIn("var PATCH_MAX = 20;", poll)
        self.assertIn('"/api/tasks/" + enc(x.project) + "/" + enc(x.slug)', poll)
        self.assertIn("patchTasks(plan).catch(function () { return refresh(events); })", poll)
        # The sheet refetches only for its own task's events.
        self.assertIn("(!events || targets(events, state.openId))", poll)

    def test_no_periodic_full_render(self):
        app = read("app.js")
        self.assertNotIn("setInterval", app)
        self.assertIn("bindAgo();", app)
        self.assertIn("agoTiming = { ms: 60000 }", read("reconcile.js"))

    def test_ago_labels_carry_their_timestamp(self):
        for name, part in (("board.js", "u.dataset.ts = t.updated;"),
                           ("needs.js", "time.dataset.ts = t.updated;"),
                           ("feed.js", 'tm.dataset.ts = ev.ts || "";'),
                           ("detail.js", 'tm.dataset.ts = ev.ts || "";')):
            with self.subTest(module=name):
                self.assertIn(part, read(name))

    def test_cards_are_reconciled_not_rebuilt(self):
        board = read("board.js")
        self.assertNotIn("boardEl.replaceChildren", board)
        self.assertIn("if (!c || c.key !== key) c = { key: key, node: card(t, waits) };", board)
        # What a card shows from elsewhere is part of its key.
        key = board[board.index("function cardNode"):board.index("// project + slug")]
        for part in ("needsReason(t)", "reasonKey(t)", "runKey(t)", "waits",
                     "!!state.pending[t.id]", "t.updated"):
            self.assertIn(part, key)
        # Not the run text: its elapsed time ("12m") moves in place.
        self.assertNotIn("runLabel(t)", key)
        self.assertIn("notifyBoard();", board)

    def test_run_elapsed_times_move_in_place(self):
        runs = read("runs.js")
        # runKey() is the chips' content without the elapsed time.
        key = runs[runs.index("export function runKey"):runs.index("// An elapsed-time label")]
        self.assertNotIn("elapsed(", key)
        # The chip and the card's hidden description hold since() labels...
        self.assertIn("s.dataset.since = iso;", runs)
        self.assertIn('text.append(" ", since(i.started));', runs)  # after "Running, run 1,"
        self.assertIn('out.append(" for ", since(i.started));', runs)
        self.assertIn("desc.append(runLabel(t));", read("board.js"))
        # ...which tickRuns() updates on the runs timer.
        self.assertIn('querySelectorAll("[data-since]")', runs)
        self.assertRegex(runs, r"loadRuns\(\);\n    tickRuns\(\);")

    def test_sheet_and_runs_reuse_the_single_task_fetch(self):
        app = read("app.js")
        self.assertIn('taskFetched: chain("taskFetched")', app)
        detail, runs = read("detail.js"), read("runs.js")
        for part in ("detailLimit: detailLimit", "applyDetail: applyDetail"):
            self.assertIn(part, detail[detail.index('feature({ name: "detail"'):])
        self.assertIn("taskFetched: function (t, data) { noteRuns(t, data.runs); }", runs)
        self.assertIn("export function applyDetail(id, limit, data)", read("detail.js"))
        self.assertIn("export function noteRuns(t, runs)", read("runs.js"))


STATE_STUB = """
export var ALL = "", SUPERVISOR = "(supervisor)";
export var state = {view: "board", squad: "", project: "demo", squadsFor: "demo", squadMissing: null, squadRows: []};
export var ui = {};
export function enc(s) { return encodeURIComponent(s); }
export function needsProject() { return false; }
export function eventKindSpec() { return null; }
export function offBoard() { return false; }
export function squadRow(name) { return state.squadRows.filter(function (r) { return r.name === name; })[0] || null; }
"""

RUN = r"""
import { patchPlan } from "./poll.mjs";
import { state } from "./state.mjs";
import { syncChildren } from "./reconcile.mjs";
const ev = (kind, slug, project = "demo") => ({kind, project, task_id: slug === null ? null : project + "--" + slug});
const out = {};
out.one = patchPlan([ev("update", "a")]);
out.dupes = patchPlan([ev("update", "a"), ev("status", "a"), ev("note", "b")]);
out.noTask = patchPlan([ev("update", "a"), ev("push_resumed", null)]);
out.sprint = patchPlan([ev("sprint_add", null)]);
out.squad = patchPlan([ev("update", "a"), ev("squad", null)]);
out.unknown = patchPlan([ev("something_new", "a")]);
out.twenty = (patchPlan(Array.from({length: 20}, (_, i) => ev("update", "t" + i))) || []).length;
out.twentyOne = patchPlan(Array.from({length: 21}, (_, i) => ev("update", "t" + i)));
out.deleted = patchPlan([ev("update", "a"), ev("task_delete", "a")]);
out.readded = patchPlan([ev("task_delete", "a"), ev("task_add", "a")]);
out.badPrefix = patchPlan([{kind: "update", project: "demo", task_id: "other--a"}]);
out.dashes = patchPlan([ev("update", "x--y")]);
out.empty = patchPlan([]);
state.view = "squads"; out.squadsView = patchPlan([ev("update", "a")]); state.view = "board";
state.squad = "web"; out.unknownSquad = patchPlan([ev("update", "a")]);
state.squadRows = [{name: "web"}]; out.knownSquad = !!patchPlan([ev("update", "a")]);
state.squadsFor = null; out.squadsNotLoaded = patchPlan([ev("update", "a")]);

// syncChildren on a minimal fake parent; count moves.
function parent(names) {
  const p = {childNodes: [], moves: 0,
    removeChild(n) { this.childNodes.splice(this.childNodes.indexOf(n), 1); this.moves++; },
    insertBefore(n, ref) {
      const at = this.childNodes.indexOf(n); if (at >= 0) this.childNodes.splice(at, 1);
      this.childNodes.splice(ref ? this.childNodes.indexOf(ref) : this.childNodes.length, 0, n); this.moves++; }};
  p.nodes = {};
  names.forEach(x => { const n = {name: x}; p.nodes[x] = n; p.childNodes.push(n); });
  return p;
}
function run(from, to) {
  const p = parent(from);
  const want = to.map(x => p.nodes[x] || (p.nodes[x] = {name: x}));
  const changed = syncChildren(p, want);
  return {order: p.childNodes.map(n => n.name).join(""), moves: p.moves, changed};
}
out.sync = {
  same: run("abcde".split(""), "abcde".split("")),
  up: run("abcde".split(""), "dabce".split("")),
  down: run("abcde".split(""), "bcdae".split("")),
  insert: run("abcde".split(""), "abXcde".split("")),
  remove: run("abcde".split(""), "abde".split("")),
  shuffle: run("abcde".split(""), "edcba".split("")),
  fromEmpty: run([], "abc".split("")),
};
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node is not installed")
class TestPlanAndSync(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp)
        poll = read("poll.js").replace('from "/api.js"', 'from "./api.mjs"') \
                              .replace('from "/state.js"', 'from "./state.mjs"')
        rec = read("reconcile.js").replace('from "/core.js"', 'from "./core.mjs"')
        files = (("poll.mjs", poll), ("state.mjs", STATE_STUB), ("run.mjs", RUN),
                 ("api.mjs", "export function api() {}\nexport function setLive() {}\n"),
                 ("reconcile.mjs", rec),
                 ("core.mjs", "export function ago() { return ''; }\nexport var boardEl = null, state = {};\n"))
        for name, text in files:
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")], capture_output=True,
                             text=True, timeout=30)
        if res.returncode:
            raise AssertionError(res.stderr)
        cls.out = json.loads(res.stdout)

    def test_single_task_events_become_a_plan(self):
        self.assertEqual(self.out["one"], [{"id": "demo--a", "project": "demo", "slug": "a", "gone": False}])
        self.assertEqual([x["slug"] for x in self.out["dupes"]], ["a", "b"])
        self.assertEqual(self.out["dashes"][0]["slug"], "x--y")
        self.assertEqual(self.out["twenty"], 20)

    def test_anything_else_refetches_everything(self):
        for case in ("noTask", "sprint", "squad", "unknown", "twentyOne", "badPrefix",
                     "empty", "squadsView", "unknownSquad", "squadsNotLoaded"):
            with self.subTest(case=case):
                self.assertIsNone(self.out[case])
        self.assertTrue(self.out["knownSquad"])

    def test_a_deleted_task_is_not_fetched(self):
        self.assertTrue(self.out["deleted"][0]["gone"])
        self.assertFalse(self.out["readded"][0]["gone"])

    def test_sync_children_order_and_moves(self):
        s = self.out["sync"]
        self.assertEqual(s["same"], {"order": "abcde", "moves": 0, "changed": False})
        for case, order in (("up", "dabce"), ("down", "bcdae"), ("insert", "abXcde"),
                            ("remove", "abde"), ("shuffle", "edcba"), ("fromEmpty", "abc")):
            with self.subTest(case=case):
                self.assertEqual(s[case]["order"], order)
                self.assertTrue(s[case]["changed"])
        # One card moving up or down, inserted or removed: one or two moves,
        # never a rebuild of the lane.
        self.assertEqual(s["up"]["moves"], 1)
        self.assertLessEqual(s["down"]["moves"], 2)
        self.assertEqual(s["insert"]["moves"], 1)
        self.assertEqual(s["remove"]["moves"], 1)


if __name__ == "__main__":
    unittest.main()
