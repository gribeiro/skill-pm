"""Board display options (board-display-options): display.js (the options,
the prefs API, swimlane rows, the order), display-ui.js (the popover,
commands, Shift+V, Ctrl/Cmd+B) and display-move.js (drops across rows,
arrow keys in rows and in the list).

The wiring is pinned statically; with Node installed, the options' logic
(normalising, grouping, ordering, the #board attributes, saving through
PUT /api/prefs) runs for real against stubs. A headless Chrome check of the
default DOM runs only with PM_BROWSER_TESTS=1 (it starts Chrome)."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from pmtool import db, prefs
from tests import board_files
from tests.prefs_stub import PREFS_STUB

NODE = shutil.which("node")


def read(name):
    return board_files.served(name)


def own_css():
    return board_files.read("css/230-display.css")


class TestWiring(unittest.TestCase):
    def test_features_and_orders(self):
        f = board_files.features()
        self.assertEqual(f["display"][:2], ("display.js", 230))
        self.assertEqual(f["display-ui"][:2], ("display-ui.js", 231))
        self.assertEqual(f["display-move"][:2], ("display-move.js", 232))
        self.assertIn("getDisplay: getDisplay, setDisplay: setDisplay", f["display"][2])

    def test_board_asks_display_for_its_children_and_order(self):
        board = read("board.js")
        self.assertIn('import { boardLayout, laneOrder } from "/display.js";', board)
        self.assertIn("var out = boardLayout(shown, function (tasks, g) {", board)
        # Today's order stays the fallback: laneOrder() is null by default.
        self.assertIn('.sort(laneOrder(key) || (key === "done" ? byUpdatedDesc : byPriorityThenUpdated));', board)
        self.assertIn("if (!syncChildren(boardEl, out.nodes) && (changed || out.changed)) notifyBoard();", board)
        # The plain lanes keep their ids; a row's lanes get their own.
        self.assertIn('h.id = "lane-" + status + (g === null ? "" : "-" + (++laneSeq));', board)
        # "Show N more" stays on the plain Done lane only.
        self.assertIn('cutOk = key === "done" && g === null', board)

    def test_plain_lanes_are_returned_untouched_when_not_grouped(self):
        js = read("display-groups.js")
        self.assertIn('if (g === "none") return [{ key: null, name: "", tasks: tasks }];', js)
        self.assertIn("if (groups.length === 1 && groups[0].key === null) return { nodes: lanesFor(shown, null), changed: false };", js)

    def test_split_keeps_every_name_on_display_js(self):
        # The rows moved to display-groups.js; importers still use /display.js.
        js = read("display.js")
        self.assertIn('export { boardLayout, groupKeyOf, groupName, groupTasks, toggleRow } '
                      'from "/display-groups.js";', js)
        for name in ("getDisplay", "setDisplay", "changeDisplay", "resetDisplay", "onDisplayChange",
                     "holdDisplay", "releaseDisplay", "storedDisplay", "laneOrder"):
            self.assertIn("export function %s(" % name, js)
        for name in ("display.js", "display-groups.js"):
            self.assertLess(len(read(name).splitlines()), 300, name)

    def test_prefs_key_and_shape_are_documented(self):
        js = read("display.js")
        self.assertIn('export var PREF_KEY = "board.display";', js)
        for k in ("layout:", "group:", "showEmpty:", "order:", "dir:", "density:", "fields:"):
            self.assertIn(k, js.split("import {")[0])
        with open(os.path.join(os.path.dirname(board_files.STATIC), "..", "docs", "storage.md"), encoding="utf-8") as f:
            self.assertIn("`board.display`", f.read())

    def test_display_button_popover_and_shortcuts(self):
        ui = read("display-ui.js")
        self.assertIn('btn = el("button", "display-btn", "Display");', ui)
        self.assertIn('btn.setAttribute("aria-haspopup", "dialog");', ui)
        self.assertIn('btn.setAttribute("aria-keyshortcuts", "Shift+V");', ui)
        self.assertIn('pop.setAttribute("aria-label", "Display options");', ui)
        self.assertIn('"Reset to default"', ui)
        self.assertIn("registerCommand(function () {", ui)
        for text in ('"Show as a list"', '"Group rows by "', '"Use compact cards"', '"Order by "'):
            self.assertIn(text, ui)
        page = read("index.html")
        self.assertIn("<dt><kbd>Shift</kbd> + <kbd>V</kbd></dt>", page)
        self.assertIn("<kbd>B</kbd></dt><dd>Switch between the board and the list</dd>", page)

    def test_moves_run_before_drag_and_keys(self):
        js = read("display-move.js")
        self.assertIn('boardEl.addEventListener("drop", onDrop, true);', js)
        self.assertIn('boardEl.addEventListener("keydown", onKey, true);', js)
        self.assertIn("if (from === to) return; // the same row: drag.js's own drop", js)
        self.assertIn('if (d.group === "none" && d.layout !== "list") return;', js)

    def test_phone_lane_bar_follows_rows(self):
        js = read("phone.js")
        self.assertIn('var LANES_SEL = ":scope > .lane, :scope > .swim-cols > .swim-col";', js)

    def test_css_is_structural_and_keyed_on_board_attributes(self):
        css = own_css()
        self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b(?![\w-])(?=[^{]*;)")
        self.assertNotRegex(css, r"rgba?\(")
        self.assertNotIn("box-shadow: 0", css)
        for sel in ('#board[data-hide~="owner"]', '#board[data-show~="slug"] .card::before',
                    '#board[data-density="compact"]', '#board[data-layout="list"]',
                    '#board[data-group]:not([data-layout="list"])'):
            self.assertIn(sel, css)
        # Loaded after every earlier stylesheet.
        self.assertIn("/css/230-display.css", board_files.board_assets.stylesheets())


NODE_STUBS = r"""
export var LANES = [["backlog","Backlog"],["in_progress","In progress"],["review","Review"],["blocked","Blocked"],["done","Done"]];
export var OWNERS = ["pm","worker","you"], PRIORITIES = ["P0","P1","P2"];
export var LANE_LABEL = { review: "Review" };
var attrs = {};
export var boardEl = { getAttribute: function (k) { return k in attrs ? attrs[k] : null; },
  setAttribute: function (k, v) { attrs[k] = String(v); }, hasAttribute: function (k) { return k in attrs; },
  removeAttribute: function (k) { delete attrs[k]; }, attrs: attrs };
export var state = { project: "demo", projects: [{ name: "demo" }], ready: true, tasks: [], sprints: [],
  squadRows: [], showClosed: false };
export var ui = { renders: 0, render: function () { ui.renders++; } };
export var calls = [], notices = [];
export var api = function (m, p, b) {
  calls.push([m, p, b]);
  if (m === "PUT" && globalThis.FAIL) return Promise.reject(new Error("HTTP 500"));
  return Promise.resolve({ prefs: globalThis.SERVER || {} });
};
export function showNotice(m) { notices.push(m); }
export function enc(s) { return encodeURIComponent(s); }
export function el() { throw new Error("no DOM"); }
export function $() { return null; }
export function feature() {}
export function findTask() { return null; }
export function ago() { return ""; }
export function squadLabel(n) { return n === "(supervisor)" ? "No squad" : n; }
var PRI = { P0: 0, P1: 1, P2: 2 };
export function byPriorityThenUpdated(a, b) {
  var pa = PRI[a.priority] === undefined ? 9 : PRI[a.priority], pb = PRI[b.priority] === undefined ? 9 : PRI[b.priority];
  return pa !== pb ? pa - pb : String(b.updated || "").localeCompare(String(a.updated || ""));
}
"""

NODE_RUN = r"""
import * as core from "./core.mjs";
import * as d from "./display.mjs";
var out = {}, T = [
  { id: "a", title: "beta", slug: "b", priority: "P1", owner: "pm", status: "backlog", sprint: "s1", squad: "web", labels: ["ux", "bug"], updated: "2026-01-03", created: "2026-01-01" },
  { id: "b", title: "Alpha", slug: "a", priority: "P0", owner: "you", status: "done", sprint: null, squad: null, labels: [], updated: "2026-01-01", created: "2026-01-02" },
  { id: "c", title: "gamma", slug: "c", priority: "P1", owner: "pm", status: "backlog", sprint: "s1", squad: "web", labels: ["docs"], updated: "2026-01-02", created: "2026-01-03" }];
core.state.tasks = T;
core.state.sprints = [{ name: "s1", status: "active" }, { name: "s0", status: "closed" }, { name: "s2", status: "planned" }];
core.state.squadRows = [{ name: "web" }, { name: "core" }, { name: "(supervisor)", supervisor: true }];
out.defaults = d.getDisplay();
out.attrsAtDefaults = Object.assign({}, core.boardEl.attrs);
out.none = d.groupTasks(T);
out.noneSame = out.none[0].tasks === T;
out.orderDefault = d.laneOrder("backlog");
out.normBad = d.normalize({ layout: "grid", group: "x", order: 3, dir: "up", density: "tiny", fields: { slug: "yes", owner: false, extra: true }, more: 1 });
function rows(g, extra) { d.changeDisplay(Object.assign({ group: g }, extra || {})); return d.groupTasks(T).map(function (r) { return [r.key, r.name, r.tasks.map(function (t) { return t.id; })]; }); }
out.priority = rows("priority");
out.priorityEmpty = rows("priority", { showEmpty: true });
out.owner = rows("owner", { showEmpty: false });
out.sprint = rows("sprint");
out.sprintEmpty = rows("sprint", { showEmpty: true });
out.squad = rows("squad", { showEmpty: false });
out.squadEmpty = rows("squad", { showEmpty: true });
out.label = rows("label", { showEmpty: false });
function sorted(order, dir) { d.changeDisplay({ order: order, dir: dir }); return T.slice().sort(d.laneOrder("backlog")).map(function (t) { return t.id; }); }
out.byTitle = sorted("title", "asc");
out.byTitleDesc = sorted("title", "desc");
out.byUpdated = sorted("updated", "desc");
out.byCreated = sorted("created", "asc");
out.byPriorityDesc = sorted("priority", "desc");
d.changeDisplay({ layout: "list", density: "compact", fields: { slug: true, owner: false, time: false } });
out.attrs = Object.assign({}, core.boardEl.attrs);
out.kept = d.getDisplay();
d.setDisplay({ group: "owner" });
out.replaced = d.getDisplay();
await new Promise(function (r) { setTimeout(r, 1300); });
out.puts = core.calls.filter(function (c) { return c[0] === "PUT"; });
globalThis.FAIL = true;
d.changeDisplay({ density: "compact" });
d.changeDisplay({ density: "comfortable" });
d.changeDisplay({ density: "compact" });
await new Promise(function (r) { setTimeout(r, 1300); });
d.changeDisplay({ layout: "list" });
await new Promise(function (r) { setTimeout(r, 1300); });
out.notices = core.notices;
out.afterFail = d.getDisplay();
globalThis.FAIL = false;
globalThis.SERVER = { "board.display": { group: "label" } };
d.resetDisplay();
await new Promise(function (r) { setTimeout(r, 50); });
out.afterReset = d.getDisplay();
out.resetPut = core.calls[core.calls.length - 1];
d.setDisplay(null);
out.attrsBack = Object.assign({}, core.boardEl.attrs);
console.log(JSON.stringify(out));
"""

MOVE_RUN = r"""
import { rowFields } from "./move.mjs";
var t = { labels: ["bug", "ux"] }, out = {};
out.priority = rowFields(t, "priority", "P0", "P2");
out.owner = rowFields(t, "owner", "pm", "you");
out.ownerNone = rowFields(t, "owner", "pm", "");
out.sprint = rowFields(t, "sprint", "s1", "");
out.squad = rowFields(t, "squad", "web", "core");
out.label = rowFields(t, "label", "bug", "perf");
out.labelNone = rowFields(t, "label", "bug", "");
out.labelFromNone = rowFields({ labels: [] }, "label", "", "docs");
out.labelFull = rowFields({ labels: ["a", "b", "c", "d", "e", "f", "g", "h"] }, "label", "", "z");
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node is not installed")
class TestDisplayLogic(unittest.TestCase):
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
        put("run.mjs", NODE_RUN)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")], capture_output=True, text=True, timeout=60)
        if res.returncode:
            raise AssertionError(res.stderr)
        cls.out = json.loads(res.stdout)
        # display-move.js against stubs of the modules it imports.
        put("detail.mjs", "export function edit() {}\n")
        put("keys.mjs", "export function announce() {}\n")
        put("undo.mjs", "export function say() {}\n")
        put("move.mjs", local(read("display-move.js")))
        put("move-run.mjs", MOVE_RUN)
        res = subprocess.run([NODE, os.path.join(tmp, "move-run.mjs")], capture_output=True, text=True, timeout=60)
        if res.returncode:
            raise AssertionError(res.stderr)
        cls.move = json.loads(res.stdout)

    def test_defaults_are_todays_board(self):
        o = self.out
        self.assertEqual(o["defaults"], {
            "v": 1, "layout": "board", "group": "none", "showEmpty": False, "order": "priority",
            "dir": "asc", "density": "comfortable",
            "fields": {"slug": False, "priority": True, "owner": True, "sprint": True, "labels": True,
                       "runs": True, "git": True, "waits": True, "comments": True, "time": True}})
        # No attribute on #board, the tasks as one group (the same array),
        # and board.js's own sort (laneOrder() is null).
        self.assertEqual(o["attrsAtDefaults"], {})
        self.assertTrue(o["noneSame"])
        self.assertEqual(len(o["none"]), 1)
        self.assertIsNone(o["none"][0]["key"])
        self.assertIsNone(o["orderDefault"])
        self.assertEqual(o["attrsBack"], {})

    def test_bad_values_take_the_defaults(self):
        n = self.out["normBad"]
        self.assertEqual((n["layout"], n["group"], n["order"], n["dir"], n["density"]),
                         ("board", "none", "priority", "asc", "comfortable"))
        self.assertEqual(sorted(n["fields"]), sorted(self.out["defaults"]["fields"]))
        self.assertFalse(n["fields"]["slug"])
        self.assertFalse(n["fields"]["owner"])
        self.assertNotIn("more", n)

    def test_rows(self):
        o = self.out
        self.assertEqual(o["priority"], [["P0", "P0", ["b"]], ["P1", "P1", ["a", "c"]]])
        self.assertEqual([r[0] for r in o["priorityEmpty"]], ["P0", "P1", "P2"])
        self.assertEqual(o["owner"], [["pm", "pm", ["a", "c"]], ["you", "you", ["b"]]])
        self.assertEqual(o["sprint"], [["s1", "s1", ["a", "c"]], ["", "No sprint", ["b"]]])
        # Empty rows: listed sprints only (not the hidden closed one).
        self.assertEqual([r[0] for r in o["sprintEmpty"]], ["s1", "s2", ""])
        self.assertEqual(o["squad"], [["web", "web", ["a", "c"]], ["", "No squad", ["b"]]])
        self.assertEqual([r[0] for r in o["squadEmpty"]], ["web", "core", ""])
        # A task is in the row of its first label (sorted).
        self.assertEqual(o["label"], [["bug", "bug", ["a"]], ["docs", "docs", ["c"]], ["", "No label", ["b"]]])

    def test_orders(self):
        o = self.out
        self.assertEqual(o["byTitle"], ["b", "a", "c"])
        self.assertEqual(o["byTitleDesc"], ["c", "a", "b"])
        self.assertEqual(o["byUpdated"], ["a", "c", "b"])
        self.assertEqual(o["byCreated"], ["a", "b", "c"])
        self.assertEqual(o["byPriorityDesc"], ["c", "a", "b"])

    def test_attributes_only_for_changed_options(self):
        a = self.out["attrs"]
        self.assertEqual(a.get("data-layout"), "list")
        self.assertEqual(a.get("data-density"), "compact")
        self.assertEqual(a.get("data-show"), "slug")
        self.assertEqual(a.get("data-hide"), "owner time")
        self.assertEqual(a.get("data-group"), "label")

    def test_change_keeps_others_and_set_replaces(self):
        self.assertEqual(self.out["kept"]["order"], "priority")
        self.assertEqual(self.out["kept"]["fields"]["labels"], True)
        r = self.out["replaced"]
        self.assertEqual((r["group"], r["layout"], r["density"]), ("owner", "board", "comfortable"))

    def test_saved_once_per_burst_with_the_project_scope(self):
        puts = self.out["puts"]
        self.assertEqual(len(puts), 1)
        _, path, body = puts[0]
        self.assertEqual(path, "/api/prefs")
        self.assertEqual((body["scope"], body["project"], body["key"]), ("project", "demo", "board.display"))
        self.assertEqual(body["value"]["group"], "owner")

    def test_a_failed_save_keeps_the_choice_and_says_so_once(self):
        self.assertEqual(len(self.out["notices"]), 1)
        self.assertIn("Couldn't save the display options", self.out["notices"][0])
        self.assertEqual(self.out["afterFail"]["layout"], "list")
        self.assertEqual(self.out["afterFail"]["density"], "compact")

    def test_reset_clears_the_pref_and_takes_the_merged_one(self):
        m, path, body = self.out["resetPut"]
        self.assertEqual((m, body["value"]), ("PUT", None))
        # The project's pref is gone, so the global one (the PUT's answer) applies.
        self.assertEqual(self.out["afterReset"]["group"], "label")

    def test_drop_fields_per_grouping(self):
        m = self.move
        self.assertEqual(m["priority"], {"fields": {"priority": "P2"}})
        self.assertEqual(m["owner"], {"fields": {"owner": "you"}})
        self.assertEqual(m["ownerNone"]["fields"], {})
        self.assertEqual(m["sprint"], {"fields": {"sprint": ""}})
        self.assertEqual(m["squad"]["fields"], {})
        self.assertIn("squad can't be changed", m["squad"]["note"])
        self.assertEqual(m["label"], {"fields": {"labels": ["perf", "ux"]}})
        self.assertEqual(m["labelNone"], {"fields": {"labels": ["ux"]}})
        self.assertEqual(m["labelFromNone"], {"fields": {"labels": ["docs"]}})
        self.assertEqual(m["labelFull"]["fields"], {})


class TestPrefValue(unittest.TestCase):
    def test_a_full_display_value_round_trips(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        conn = db.connect(os.path.join(tmp, "pm.db"))
        self.addCleanup(conn.close)
        db.upsert_project(conn, "demo")
        value = {"v": 1, "layout": "list", "group": "label", "showEmpty": True, "order": "title",
                 "dir": "desc", "density": "compact",
                 "fields": {k: True for k in ("slug", "priority", "owner", "sprint", "labels",
                                              "runs", "git", "waits", "comments", "time")}}
        prefs.set_pref(conn, "project", "board.display", value, project="demo")
        self.assertEqual(prefs.get_pref(conn, "board.display", project="demo"), value)
        prefs.set_pref(conn, "global", "board.display", {"v": 1, "group": "owner"})
        prefs.unset_pref(conn, "project", "board.display", project="demo")
        self.assertEqual(prefs.get_pref(conn, "board.display", project="demo"), {"v": 1, "group": "owner"})


@unittest.skipUnless(os.environ.get("PM_BROWSER_TESTS") == "1", "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestDefaultDomInChrome(unittest.TestCase):
    """With the default options #board has no display attribute, and going
    to other options and back leaves exactly the DOM it had."""

    def test_default_dom_is_unchanged(self):
        import importlib.util
        import pathlib
        import threading
        import time
        root = pathlib.Path(__file__).resolve().parent.parent
        spec = importlib.util.spec_from_file_location("board_shots", root / "scripts" / "board_shots.py")
        shots = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(shots)
        if not shots.find_chrome():
            self.skipTest("Chrome not found")
        from pmtool import server
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        srv = server.BoardServer("127.0.0.1", 0, db_path=shots.prepare_db(tmp, None, 30))
        srv.quiet = True
        threading.Thread(target=srv.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        prof = pathlib.Path(tmp) / "prof"
        prof.mkdir()
        chrome = shots.Chrome(shots.find_chrome(), prof)
        self.addCleanup(chrome.close)
        chrome.wait_port()
        ws = shots.WebSocket(chrome.page_ws_url())
        self.addCleanup(ws.close)
        cdp = shots.CDP(ws)
        cdp.call("Page.enable")
        cdp.call("Page.navigate", url=srv.url)
        shots.wait_rendered(cdp)
        grab = ("document.getElementById('board').outerHTML.replace(/card-[td]\\d+/g, 'X')"
                ".replace(/lane-(\\w+)-\\d+/g, 'lane-$1')")
        before = cdp.evaluate(grab)
        self.assertEqual(cdp.evaluate("document.getElementById('board').getAttributeNames().sort().join(' ')"),
                         "aria-label class id role")
        for opts in ({"group": "priority"}, {"layout": "list", "density": "compact"},
                     {"fields": {"slug": True, "owner": False}}, {"group": "label", "order": "title"}):
            cdp.evaluate("import('/display.js').then(m => m.setDisplay(%s))" % json.dumps(opts))
            time.sleep(0.3)
        cdp.evaluate("import('/display.js').then(m => m.setDisplay(null))")
        time.sleep(0.5)
        self.assertEqual(cdp.evaluate(grab), before)


if __name__ == "__main__":
    unittest.main()
