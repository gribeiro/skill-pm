"""Settings gaps: the QA switch's route (GET/PUT /api/projects/<name>/qa,
the code of ``pm project set --qa``), the project id line, and the board
options of Settings > Board, each driven through its module's exported
setter (closed.js setShowClosed, display.js changeDisplay, activity-rail.js
setActivityRail, the burnup plugin's setBurnupOpen) rather than another
control's DOM. The JS parts run in node with stub modules when it is
installed."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from pmtool import db, prefs, qa, squads
from tests import board_files
from tests.prefs_stub import PREFS_STUB
from tests.test_server import ServerTestCase

BURNUP_JS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "pmtool", "plugins", "builtin", "burnup", "static", "burnup.js")


class TestQARoute(ServerTestCase):
    def put(self, body, project="alpha", status=200, **kw):
        resp, data = self.request("PUT", "/api/projects/%s/qa" % project,
                                  body=body, **kw)
        self.assertEqual(resp.status, status, data)
        return json.loads(data)

    def conn(self):
        c = db.connect()
        self.addCleanup(c.close)
        return c

    def test_get_is_qa_settings(self):
        out = self.get("/api/projects/alpha/qa")
        self.assertEqual(out, {"enabled": False, "squad": "qa",
                               "scope": qa.DEFAULT_SCOPE,
                               "squad_exists": False})
        self.get("/api/projects/nope/qa", status=404)

    def test_on_creates_the_squad_like_the_cli(self):
        out = self.put({"enabled": True})
        self.assertTrue(out["enabled"])
        self.assertTrue(out["created_squad"])
        self.assertTrue(out["squad_exists"])
        c = self.conn()
        self.assertIs(prefs.get_prefs(c, "alpha")[qa.KEY_ENABLED], True)
        sq = squads.get_squad(c, "alpha", "qa")
        self.assertEqual(sq["scope"], qa.DEFAULT_SCOPE)
        self.assertEqual(sq["goal"], qa.DEFAULT_GOAL)
        rc, text, _ = self.pm("project", "show", "-p", "alpha", "--json")
        self.assertEqual(rc, 0)
        self.assertTrue(json.loads(text)["qa"]["enabled"])
        # Again: nothing new created.
        self.assertFalse(self.put({"enabled": True})["created_squad"])
        self.assertEqual(self.get("/api/projects/alpha/qa"),
                         {k: v for k, v in out.items() if k != "created_squad"})

    def test_on_adopts_an_existing_squad_and_off_keeps_it(self):
        c = self.conn()
        squads.add_squad(c, "alpha", "qa", goal="ours", scope=["qa/**"])
        out = self.put({"enabled": True})
        self.assertFalse(out["created_squad"])
        self.assertEqual(out["scope"], ["qa/**"])
        self.assertEqual(squads.get_squad(c, "alpha", "qa")["goal"], "ours")
        out = self.put({"enabled": False})
        self.assertFalse(out["enabled"])
        self.assertTrue(out["squad_exists"])
        self.assertIs(prefs.get_prefs(c, "alpha")[qa.KEY_ENABLED], False)
        self.assertIsNotNone(squads.get_squad(c, "alpha", "qa"))

    def test_bad_bodies_change_nothing(self):
        for body in ({}, {"enabled": "yes"}, {"enabled": 1},
                     {"enabled": True, "squad": "x"}, {"scope": ["a"]}):
            with self.subTest(body=body):
                out = self.put(body, status=400)
                self.assertIn("error", out)
        self.put({"enabled": True}, project="nope", status=404)
        c = self.conn()
        self.assertNotIn(qa.KEY_ENABLED, prefs.get_prefs(c, "alpha"))
        self.assertIsNone(squads.get_squad(c, "alpha", "qa"))

    def test_guards(self):
        self.put({"enabled": True}, status=403,
                 headers={"Origin": "http://evil.example"})
        with mock.patch("pmtool.model_api._loopback_client",
                        return_value=False):
            out = self.put({"enabled": True}, status=403)
        self.assertIn("this machine", out["error"])
        self.assertIsNone(squads.get_squad(self.conn(), "alpha", "qa"))


class TestWiring(unittest.TestCase):
    def test_modules(self):
        feats = board_files.features()
        for name in ("settings-qa", "activity-rail"):
            self.assertIn(name, feats)
            self.assertTrue(370 <= feats[name][1] <= 379, feats[name])

    def test_board_section_uses_setters_not_other_controls(self):
        js = board_files.read("settings-board.js")
        for part in ('import { setShowClosed } from "/closed.js";',
                     'import { changeDisplay, getDisplay } from "/display.js";',
                     'import { activityRailShown, setActivityRail } from "/activity-rail.js";'):
            self.assertIn(part, js)
        for other in ("closed-toggle", "activity-toggle", "burnup-toggle",
                      "dispatchEvent", "localStorage"):
            self.assertNotIn(other, js)
        with open(BURNUP_JS, encoding="utf-8") as f:
            burnup = f.read()
        self.assertIn('import { boardOption } from "/settings-board.js";', burnup)
        self.assertIn("export function setBurnupOpen(on, fromPref)", burnup)

    def test_qa_switch_uses_its_route(self):
        js = board_files.read("settings-qa.js")
        self.assertIn('"/qa", { enabled: on }', js)
        self.assertNotIn("/api/prefs", js)
        self.assertIn('projectRow({ after: "test_cmd"', js)

    def test_project_id_line(self):
        js = board_files.read("settings-project.js")
        self.assertIn('"pm project rename " + p.name + " NEW"', js)
        self.assertIn('"Project id "', js)
        self.assertIn('key: "archive_after_days"', js)

    def test_rail_css_only_from_1280(self):
        css = board_files.read("css/370-activity-rail.css")
        self.assertTrue(css.lstrip().startswith("/*"))
        body = re.sub(r"/\*.*?\*/", "", css, flags=re.S).strip()
        self.assertTrue(body.startswith("@media (min-width: 1280px)"))
        self.assertNotRegex(body, r"#[0-9a-fA-F]{3,8}\b")


NODE = shutil.which("node")

FAKE_DOM = r"""
const byId = {};
class Node {
  constructor(tag) { this.tag = tag; this.children = []; this.attrs = {}; this.handlers = {};
    this.textContent = ""; this.hidden = false; this.checked = false; this.parent = null; this._id = ""; }
  set id(v) { this._id = v; byId[v] = this; } get id() { return this._id; }
  set className(v) { this.attrs.class = v; } get className() { return this.attrs.class || ""; }
  append(...ns) { ns.forEach((n) => { if (n instanceof Node) { n.parent = this; this.children.push(n); } }); }
  prepend(n) { n.parent = this; this.children.unshift(n); }
  replaceChildren(...ns) { this.children = []; this.append(...ns); }
  setAttribute(k, v) { this.attrs[k] = String(v); } getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; } hasAttribute(k) { return k in this.attrs; }
  addEventListener(k, f) { (this.handlers[k] = this.handlers[k] || []).push(f); }
  removeEventListener(k, f) { this.handlers[k] = (this.handlers[k] || []).filter((x) => x !== f); }
  fire(k, e) { (this.handlers[k] || []).forEach((f) => f(Object.assign({ target: this }, e || {}))); }
  contains(n) { for (; n; n = n.parent) if (n === this) return true; return false; }
  all() { return this.children.flatMap((c) => [c, ...c.all()]); }
  querySelectorAll(sel) { return this.all().filter((n) => n.tag === sel); }
  closest(sel) { const m = sel.match(/^(\w+)\[([\w-]+)\]$/);
    for (let n = this; n; n = n.parent) if (n.tag === m[1] && n.hasAttribute(m[2])) return n; return null; }
  focus() { document.activeElement = this; }
  get classList() { const self = this; return { toggle(c, on) { const s = new Set((self.attrs.class || "").split(" ").filter(Boolean));
    if (on) s.add(c); else s.delete(c); self.attrs.class = [...s].join(" "); },
    contains(c) { return (self.attrs.class || "").split(" ").includes(c); } }; }
}
const html = new Node("html");
globalThis.document = { documentElement: html, activeElement: null, getElementById: (id) => byId[id] || null,
  createTextNode: (t) => ({ text: t }), createElementNS: (ns, tag) => new Node(tag) };
const store = {};
const winHandlers = {};
globalThis.window = { addEventListener: (k, f) => { winHandlers[k] = f; },
  localStorage: { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); },
                  removeItem: (k) => { delete store[k]; } } };
if (process.env.BLOCKED) Object.defineProperty(window, "localStorage", { get() { throw new Error("blocked"); } });
export function el(tag, cls, text) { const n = new Node(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; }
export const $ = (id) => byId[id];
export const state = { showClosed: false, gen: 1, project: "alpha" };
export const ui = {};
export const calls = [];
export const features = [];
export function feature(f) { features.push(f); }
export function api() { return new Promise(() => {}); }
export { store, winHandlers, html, Node };
"""

STUBS = {
    "keys.js": "export function showHelp() {}",
    "settings.js": "export const sections = []; export function settingsSection(s) { sections.push(s); }",
    "settings-models.js": "export function backendText() { return ''; } export function loadModels() { return Promise.resolve(null); }",
    "closed.js": "import { calls, state } from './core.js'; export function setShowClosed(on) { calls.push(['closed', on]); state.showClosed = on; }",
    "display.js": ("import { calls } from './core.js'; let d = 'comfortable';"
                   " export function getDisplay() { return { density: d }; }"
                   " export function changeDisplay(p) { calls.push(['display', p]); d = p.density; }"),
    "runs.js": "export function duration() { return ''; }",
    "prefs.js": PREFS_STUB,
}

RUN_BOARD = r"""
const C = await import("./core.js");
const R = await import("./activity-rail.js");
const out = { railStart: R.activityRailShown(), htmlStart: C.html.className };
const S = await import("./settings.js");
const B = await import("./settings-board.js");
const board = S.sections.filter((s) => s.id === "board")[0];
const box = C.el("section");
board.build(box);
board.render(box);
const $ = C.$;
out.ids = ["set-show-closed", "set-activity-rail"].map((id) => !!$(id));
out.densityPressed = box.querySelectorAll("button").filter((b) => b.getAttribute("data-density-choice"))
  .map((b) => [b.getAttribute("data-density-choice"), b.getAttribute("aria-pressed")]);
// Density: a click on Compact goes to changeDisplay.
const compact = box.querySelectorAll("button").filter((b) => b.getAttribute("data-density-choice") === "compact")[0];
const group = compact.parent;
group.fire("click", { target: compact });
board.render(box);
out.afterCompact = compact.getAttribute("aria-pressed");
// Show closed: setShowClosed, and a change elsewhere shows up at render.
$("set-show-closed").checked = true;
$("set-show-closed").fire("change");
C.state.showClosed = false;
board.render(box);
out.closedAfterRender = $("set-show-closed").checked;
// Activity rail: setActivityRail; storage and the html class follow.
$("set-activity-rail").checked = false;
$("set-activity-rail").fire("change");
out.railOff = { shown: R.activityRailShown(), cls: C.html.className, stored: globalThis.__prefs["board.activity-rail"] };
R.setActivityRail(true);
board.render(box);
out.railOn = { shown: R.activityRailShown(), cls: C.html.className, stored: globalThis.__prefs["board.activity-rail"],
               box: $("set-activity-rail").checked };
// The burnup plugin: mount() adds its option, its setter folds the graph.
for (const id of ["burnup", "burnup-toggle", "burnup-body", "burnup-summary"]) C.el("div").id = id;
const U = await import("./burnup.js");
const fake = { sprintStrip() {}, onEvents() {}, api() { return new Promise(() => {}); }, enc: encodeURIComponent };
const unmount = U.mount(fake);
out.option = !!$("set-burnup");
out.burnupStart = [U.burnupOpen(), $("set-burnup").checked];
// Folded by default (pass-2.md section 7): open it first, then fold it.
$("set-burnup").checked = true;
$("set-burnup").fire("change");
out.burnupOpened = [U.burnupOpen(), globalThis.__prefs["board.burnup-open"]];
$("set-burnup").checked = false;
$("set-burnup").fire("change");
out.burnupOff = [U.burnupOpen(), globalThis.__prefs["board.burnup-open"]];
U.renderBurnup({ name: "S1", started: "x", status: "active" }, false);
out.toggleExpanded = $("burnup-toggle").getAttribute("aria-expanded");
U.setBurnupOpen(true);
out.burnupOn = [U.burnupOpen(), globalThis.__prefs["board.burnup-open"], $("burnup-toggle").getAttribute("aria-expanded")];
// Another browser folds it: the graph and the Settings switch follow, nothing is saved back.
globalThis.__firePref("board.burnup-open", false);
board.render(box);
out.burnupRemote = [U.burnupOpen(), $("set-burnup").checked];
U.setBurnupOpen(true);
$("burnup-toggle").fire("click");
board.render(box);
out.afterToggle = [U.burnupOpen(), $("set-burnup").checked];
unmount();
out.optionAfterUnmount = box.all().some((n) => n.id === "set-burnup");
out.calls = C.calls;
console.log(JSON.stringify(out));
"""

RUN_RAIL = r"""
const C = await import("./core.js");
const R = await import("./activity-rail.js");
const out = { start: R.activityRailShown(), cls: C.html.className };
R.setActivityRail(false);
out.off = [R.activityRailShown(), C.html.className];
// Another browser shows it again.
for (const f of C.features) if (f.bind) f.bind();
globalThis.__firePref("board.activity-rail", true);
out.remote = [R.activityRailShown(), C.html.className];
console.log(JSON.stringify(out));
"""


def run_node(script, env=None, stored=None):
    tmp = tempfile.mkdtemp()
    try:
        files = dict(STUBS)
        core = FAKE_DOM
        if stored:
            core = "globalThis.__prefs = %s;\n" % json.dumps(stored) + core
        files["core.js"] = core
        for name in ("settings-board.js", "activity-rail.js"):
            files[name] = board_files.read(name)
        with open(BURNUP_JS, encoding="utf-8") as f:
            files["burnup.js"] = f.read()
        files["run.mjs"] = script
        files["package.json"] = '{"type": "module"}'
        for name, text in files.items():
            text = re.sub(r'from "/([\w-]+\.js)"', r'from "./\1"', text)
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")], capture_output=True,
                             text=True, timeout=30, env=dict(os.environ, **(env or {})))
        if res.returncode:
            raise AssertionError(res.stderr)
        return json.loads(res.stdout)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@unittest.skipUnless(NODE, "node is not installed")
class TestSetters(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = run_node(RUN_BOARD)

    def test_density_through_change_display(self):
        o = self.out
        self.assertEqual(o["densityPressed"], [["comfortable", "true"], ["compact", "false"]])
        self.assertIn(["display", {"density": "compact"}], o["calls"])
        self.assertEqual(o["afterCompact"], "true")

    def test_show_closed_through_set_show_closed(self):
        self.assertIn(["closed", True], self.out["calls"])
        self.assertFalse(self.out["closedAfterRender"])

    def test_activity_rail(self):
        o = self.out
        self.assertEqual((o["railStart"], o["htmlStart"]), (True, ""))
        self.assertEqual(o["railOff"], {"shown": False, "cls": "activity-rail-hidden", "stored": False})
        self.assertEqual(o["railOn"], {"shown": True, "cls": "", "stored": True, "box": True})
        hidden = run_node(RUN_RAIL, stored={"board.activity-rail": False})
        self.assertEqual((hidden["start"], hidden["cls"]), (False, "activity-rail-hidden"))
        self.assertEqual(hidden["remote"], [True, ""])

    def test_burnup_fold(self):
        o = self.out
        self.assertTrue(o["option"])
        self.assertEqual(o["burnupStart"], [False, False])
        self.assertEqual(o["burnupOpened"], [True, True])
        self.assertEqual(o["burnupOff"], [False, False])
        self.assertEqual(o["toggleExpanded"], "false")
        self.assertEqual(o["burnupOn"], [True, True, "true"])
        self.assertEqual(o["burnupRemote"], [False, False])
        self.assertEqual(o["afterToggle"], [False, False])
        self.assertFalse(o["optionAfterUnmount"])


if __name__ == "__main__":
    unittest.main()
