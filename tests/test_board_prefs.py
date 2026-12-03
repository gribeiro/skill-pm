"""The board's remembered choices live in the database (static/prefs.js over
GET/PUT /api/prefs), so every browser shows the board the same way.

* The rule: no board module but prefs.js and theme.js (and stale.js, which
  only uses sessionStorage) touches localStorage; per-tab state stays in
  sessionStorage, in the modules listed in SESSION_USERS.
* prefs.js itself, run in Node against a fake server: the cache for the
  first render, the debounced optimistic write, the reserved keys, changes
  from another browser (events) and the server's answer, the one-time move
  of the old localStorage values, and a failed write.
* GET /api/events?project= also brings global pref writes, so a board
  showing one project hears about choices made in another browser.
* Settings > Board says where each choice is kept, and has card density
  (the QA bug qa-bug-settings-board-no-density).
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from pmtool import board_assets, db, prefs
from tests import board_files
from tests.test_server import ServerTestCase

PLUGIN_STATIC = os.path.join(os.path.dirname(board_assets.PKG_DIR), "pmtool", "plugins")

# Only these touch localStorage: prefs.js (the cache of the prefs and the
# first-paint caches it hands out) and theme.js (the theme is per device,
# and it reads prefs.js's cache before the first paint).
LOCAL_USERS = {"prefs.js", "theme.js", "stale.js"}
# Per-tab state that must not follow the user to another browser or tab.
SESSION_USERS = {
    "needs-ask.js",  # a Needs-you answer's picked choice and typed words, across a reload
    "archive.js",    # "Show archived" in the Done lane, for this tab
    "ask.js",        # the Ask box's unsent draft
    "board.js",      # the Done lane's "Show N more"
    "comments.js",   # each task's unsent comment draft
    "needs.js",      # the Needs you list unfolded
    "roadmap-dialogue.js",  # the unsent message to the product owner
    "roadmap.js",    # the Roadmap's unsaved vision
    "squad-thread.js",  # a squad thread's unsent message, per squad
    "skills-describe.js",  # New saved job: the unsent description, the open draft, picked answers
    "stale.js",      # scroll, open sheet and focus kept across the auto-reload
    "theme.js",      # the static files' mark this tab last loaded (Back/Forward guard)
}


def code_only(js):
    """`js` without its comments (a comment may name localStorage)."""
    js = re.sub(r"/\*.*?\*/", "", js, flags=re.S)
    return re.sub(r"(^|[^:\\])//[^\n]*", r"\1", js)


def board_scripts():
    """{name: text} of every board script: static/*.js and the built-in
    plugins' static files."""
    out = {}
    for n in sorted(os.listdir(board_files.STATIC)):
        if n.endswith(".js"):
            out[n] = board_files.read(n)
    for root, _, files in os.walk(PLUGIN_STATIC):
        for n in files:
            if n.endswith(".js") and os.sep + "static" in root:
                with open(os.path.join(root, n), encoding="utf-8") as f:
                    out[os.path.relpath(os.path.join(root, n), PLUGIN_STATIC)] = f.read()
    return out


class TestStorageRule(unittest.TestCase):
    def test_only_prefs_and_theme_touch_local_storage(self):
        users = {n for n, js in board_scripts().items() if "localStorage" in code_only(js)}
        self.assertEqual(users, {"prefs.js", "theme.js"})
        self.assertTrue(users <= LOCAL_USERS)

    def test_session_storage_users_are_the_listed_ones(self):
        users = {n for n, js in board_scripts().items() if "sessionStorage" in code_only(js)}
        self.assertEqual(users, SESSION_USERS)

    def test_no_old_keys_or_storage_wording_left(self):
        for name, js in board_scripts().items():
            if name == "prefs.js":
                continue  # its migration table names the old keys
            for old in ("pm-local-board:show-closed", "pm-local-board:activity-rail",
                        "pm-local-board:burnup", "pm-local-board:project", "pm-cmdk-recent",
                        "pm-local-board:display-collapsed", "pm-local-board:manual-order-hint",
                        "Kept in this browser"):
                self.assertNotIn(old, js, name)

    def test_features(self):
        feats = board_files.features()
        self.assertEqual(feats["prefs"][:2], ("prefs.js", 5))
        self.assertEqual(feats["theme-pref"][:2], ("theme-pref.js", 6))
        self.assertEqual(feats["last-project"][:2], ("last-project.js", 7))
        # poll.js is a core module: it reaches the pref through ui hooks.
        self.assertNotIn("/prefs.js", board_files.read("poll.js"))
        self.assertIn("ui.lastProject()", board_files.read("poll.js"))
        # Every module that keeps a choice imports prefs.js, so it runs first.
        for name in ("closed.js", "activity-rail.js", "last-project.js", "cmdk.js", "views.js",
                     "display.js", "display-groups.js", "manual-order.js", "theme-pref.js"):
            self.assertIn('from "/prefs.js";', board_files.read(name), name)


class TestSettingsBoard(unittest.TestCase):
    def setUp(self):
        self.js = board_files.read("settings-board.js")

    def test_every_control_says_where_it_is_kept(self):
        self.assertEqual(self.js.count("Saved for every browser"), 3)  # density, closed, rail
        self.assertIn("Kept on this device", self.js)  # the theme
        with open(os.path.join(PLUGIN_STATIC, "builtin", "burnup", "static", "burnup.js"),
                  encoding="utf-8") as f:
            self.assertIn("Saved for every browser.", f.read())

    def test_density_is_there_and_saved_with_the_prefs_api(self):
        # qa-bug-settings-board-no-density: Card density, Comfortable /
        # Compact, through display.js's changeDisplay (the board.display pref).
        self.assertIn('segmented("Card density", "set-density", DENSITY', self.js)
        self.assertIn('var DENSITY = [["comfortable", "Comfortable"], ["compact", "Compact"]];', self.js)
        self.assertIn("changeDisplay({ density:", self.js)
        self.assertIn('PREF_KEY = "board.display"', board_files.read("display.js"))
        self.assertIn('api("PUT", "/api/prefs"', board_files.read("display.js"))


# ---------------------------------------------------------------- prefs.js in Node

NODE = shutil.which("node")

STUBS = {
    "state.js": "export const feats = []; export function feature(f) { feats.push(f); }",
    "api.js": ("export const notices = []; export function showNotice(m) { notices.push(m); }"
               " export function api(m, p, b) { return globalThis.__api(m, p, b); }"
               " export function writeHeaders(h) { return h || {}; }"),
}

# A fake localStorage and /api/prefs. argv[2]: JSON {local: {...}, server:
# {global: {...}, projects: {...}}}; the scenario script follows.
HARNESS = r"""
const seed = JSON.parse(process.argv[2] || "{}");
const local = Object.assign({}, seed.local || {});
const server = { global: Object.assign({}, (seed.server || {}).global),
                 projects: Object.assign({}, (seed.server || {}).projects) };
const calls = [];
let failPut = null, holdGet = null, releaseGet = null;
// GETs wait for releaseGet(): the scenario reads the first-paint values
// before the server answers however slow the machine is (a timer here
// could fire while prefs.js is still loading, and the answer come first).
const holdGets = () => { holdGet = new Promise((r) => { releaseGet = r; }); };
const storageHandlers = [];
globalThis.document = { hidden: false, addEventListener() {} };
globalThis.window = {
  localStorage: { getItem: (k) => (k in local ? local[k] : null), setItem: (k, v) => { local[k] = String(v); },
                  removeItem: (k) => { delete local[k]; } },
  addEventListener: (k, f) => { if (k === "storage") storageHandlers.push(f); },
  setTimeout: setTimeout, clearTimeout: clearTimeout, fetch: () => Promise.reject(new Error("no keepalive")) };
function view(p) {
  const g = Object.assign({}, server.global), o = Object.assign({}, p ? server.projects[p] || {} : {});
  return { project: p || null, global: g, overrides: o, prefs: Object.assign({}, g, o) };
}
globalThis.__api = (method, path, body) => {
  calls.push([method, path, body === undefined ? null : body]);
  if (method === "GET") {
    const p = (/project=([^&]*)/.exec(path) || [])[1];
    const name = p ? decodeURIComponent(p) : "";
    if (name && name === "gone") return Promise.reject(Object.assign(new Error("unknown project"), { status: 404 }));
    const answer = () => view(name);
    return holdGet ? holdGet.then(answer) : Promise.resolve(answer());
  }
  if (failPut) return Promise.reject(failPut);
  const l = body.scope === "global" ? server.global : (server.projects[body.project] = server.projects[body.project] || {});
  if (body.value === null) delete l[body.key]; else l[body.key] = body.value;
  return Promise.resolve(view(body.project));
};
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const out = {};
const puts = () => calls.filter((c) => c[0] === "PUT").map((c) => c[2]);
"""

SCENARIOS = {
    # The cache gives the value before the server answers; the same answer
    # changes nothing, a different one tells the listeners.
    "cache": r"""
holdGets();
const P = await import("./prefs.js");
out.first = P.getPref("board.show-closed", false);
out.rail = P.getPref("board.activity-rail", true);
const heard = [];
P.onPref("board.show-closed", (v) => heard.push(["closed", v]));
P.onPref("board.activity-rail", (v) => heard.push(["rail", v]));
releaseGet();
await P.prefsReady();
await wait(10);
out.heard = heard;
out.after = [P.getPref("board.show-closed", false), P.getPref("board.activity-rail", true)];
out.cache = local["pm-prefs"] ? JSON.parse(local["pm-prefs"]).layers[""] : null;
out.ready = typeof P.prefsReady(5).then;
""",
    # Writes: optimistic, one PUT per key per burst, reserved keys refused.
    "write": r"""
const P = await import("./prefs.js");
await P.prefsReady();
const heard = [];
P.onPref("board.show-closed", (v) => heard.push(v));
P.setPref("board.show-closed", true);
out.now = P.getPref("board.show-closed", false);
P.setPref("board.show-closed", false);
P.setPref("board.show-closed", true);
P.setPref("board.collapsed", { priority: ["P2"] }, "alpha");
out.putsBefore = puts().length;
await wait(600);
out.puts = puts();
out.server = JSON.parse(JSON.stringify(server));
out.heard = heard;  // its own writes are not news
try { P.setPref("plugins.enabled", ["x"]); out.reserved = "allowed"; } catch (e) { out.reserved = e.message; }
try { P.setPref("Bad Key", 1); out.bad = "allowed"; } catch (e) { out.bad = "refused"; }
P.setPref("board.show-closed", null);
await wait(600);
out.deleted = [P.getPref("board.show-closed", "default"), "board.show-closed" in server.global];
""",
    # Another browser: its events reach onPref; a key being written here
    # ignores them; a project's pref is per project.
    "events": r"""
const P = await import("./prefs.js");
await P.prefsReady();
const feat = (await import("./state.js")).feats[0];
feat.bind();
const onEvents = feat.onEvents;
const heard = [];
P.onPref("board.show-closed", (v, p) => heard.push(["closed", v, p]));
P.onPref("board.collapsed", (v, p) => heard.push(["collapsed", v, p]));
onEvents([{ kind: "pref_set", project: "", data: { scope: "global", key: "board.show-closed", value: true } }]);
out.remote = P.getPref("board.show-closed", false);
P.setPref("board.show-closed", false);  // queued here: the late event of another browser loses
onEvents([{ kind: "pref_set", project: "", data: { scope: "global", key: "board.show-closed", value: true } }]);
out.busy = P.getPref("board.show-closed", null);
P.getPref("board.collapsed", {}, "alpha");  // load alpha's layer
await wait(20);
onEvents([{ kind: "pref_set", project: "alpha", data: { scope: "project", key: "board.collapsed", value: { owner: ["pm"] } } },
          { kind: "pref_unset", project: "", data: { scope: "global", key: "board.cmdk-recent" } }]);
out.project = [P.getPref("board.collapsed", {}, "alpha"), P.getPref("board.collapsed", "none")];
await wait(600);
out.heard = heard;
// Another tab of this browser: the storage event.
const c = JSON.parse(local["pm-prefs"]);
c.layers[""]["board.activity-rail"] = false;
local["pm-prefs"] = JSON.stringify(c);
storageHandlers.forEach((f) => f({ key: "pm-prefs" }));
out.tab = P.getPref("board.activity-rail", true);
""",
    # The old localStorage values move into prefs once.
    "migrate": r"""
holdGets();
const P = await import("./prefs.js");
out.firstPaint = [P.getPref("board.show-closed", false), P.getPref("board.activity-rail", true),
                  P.getPref("board.burnup-open", true), P.getPref("board.last-project", null),
                  P.getPref("board.collapsed", null, "alpha")];
releaseGet();
await P.prefsReady();
await wait(600);
out.puts = puts().map((b) => [b.scope, b.project || "", b.key, b.value]).sort();
out.left = Object.keys(local).filter((k) => k !== "pm-prefs").sort();
out.final = [P.getPref("board.show-closed", false), P.getPref("board.burnup-open", true)];
""",
    # A failed write: kept on this page, said once, sent again with the next.
    "fail": r"""
const P = await import("./prefs.js");
await P.prefsReady();
const A = await import("./api.js");
failPut = new Error("Failed to fetch");
P.setPref("board.show-closed", true);
P.setPref("board.activity-rail", false);
await wait(600);
out.kept = [P.getPref("board.show-closed", false), P.getPref("board.activity-rail", true)];
out.notices = A.notices.slice();
failPut = null;
P.setPref("board.burnup-open", false);
await wait(600);
out.server = JSON.parse(JSON.stringify(server.global));
out.notices2 = A.notices.length;
failPut = Object.assign(new Error("bad value"), { status: 400 });
P.setPref("board.cmdk-recent", ["x"]);
await wait(600);
failPut = null;
P.setPref("board.burnup-open", true);
await wait(600);
out.dropped = "board.cmdk-recent" in server.global;
""",
}


def run_scenario(name, seed=None):
    tmp = tempfile.mkdtemp()
    try:
        files = dict(STUBS)
        src = board_files.read("prefs.js")
        files["prefs.js"] = re.sub(r'from "/([\w-]+\.js)"', r'from "./\1"', src)
        files["run.mjs"] = HARNESS + SCENARIOS[name] + "\nconsole.log(JSON.stringify(out));\nprocess.exit(0);\n"
        files["package.json"] = '{"type": "module"}'
        for n, text in files.items():
            with open(os.path.join(tmp, n), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs"), json.dumps(seed or {})],
                             capture_output=True, text=True, timeout=30)
        if res.returncode:
            raise AssertionError(res.stderr)
        return json.loads(res.stdout.strip().splitlines()[-1])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def cache(glob=None, projects=None):
    layers = {"": glob or {}}
    layers.update(projects or {})
    return json.dumps({"v": 1, "layers": layers})


@unittest.skipUnless(NODE, "node is not installed")
class TestPrefsModule(unittest.TestCase):
    def test_cache_first_then_the_server(self):
        out = run_scenario("cache", {
            "local": {"pm-prefs": cache({"board.show-closed": True, "board.activity-rail": False})},
            "server": {"global": {"board.show-closed": True, "board.activity-rail": True}}})
        self.assertEqual((out["first"], out["rail"]), (True, False))
        # Same value: nothing heard. Different: the listener runs once.
        self.assertEqual(out["heard"], [["rail", True]])
        self.assertEqual(out["after"], [True, True])
        self.assertEqual(out["cache"], {"board.show-closed": True, "board.activity-rail": True})
        self.assertEqual(out["ready"], "function")

    def test_no_cache_no_server_value_is_the_fallback(self):
        out = run_scenario("cache")
        self.assertEqual((out["first"], out["rail"]), (False, True))
        self.assertEqual(out["heard"], [])

    def test_writes_are_optimistic_and_debounced(self):
        out = run_scenario("write")
        self.assertTrue(out["now"])
        self.assertEqual(out["putsBefore"], 0)
        self.assertEqual(out["puts"], [
            {"scope": "global", "key": "board.show-closed", "value": True},
            {"scope": "project", "project": "alpha", "key": "board.collapsed", "value": {"priority": ["P2"]}}])
        self.assertEqual(out["server"]["global"], {"board.show-closed": True})
        self.assertEqual(out["server"]["projects"], {"alpha": {"board.collapsed": {"priority": ["P2"]}}})
        self.assertEqual(out["heard"], [])
        self.assertIn("reserved", out["reserved"])
        self.assertEqual(out["bad"], "refused")
        self.assertEqual(out["deleted"], ["default", False])

    def test_changes_from_another_browser(self):
        out = run_scenario("events", {"server": {"global": {"board.cmdk-recent": ["a"]}}})
        self.assertTrue(out["remote"])
        self.assertFalse(out["busy"])
        self.assertEqual(out["project"], [{"owner": ["pm"]}, "none"])
        self.assertEqual(out["heard"], [["closed", True, ""], ["collapsed", {"owner": ["pm"]}, "alpha"]])
        self.assertFalse(out["tab"])  # another tab of this browser

    def test_old_values_move_once(self):
        out = run_scenario("migrate", {
            "local": {"pm-local-board:show-closed": "1", "pm-local-board:activity-rail": "hidden",
                      "pm-local-board:burnup": "closed", "pm-local-board:project": "alpha",
                      "pm-cmdk-recent": json.dumps(["task:1"]),
                      "pm-local-board:manual-order-hint": "1",
                      "pm-local-board:display-collapsed": json.dumps(
                          {"alpha\npriority": ["P2"], "gone\nowner": ["pm"], "\nsprint": []}),
                      "pm-theme": "dark"},
            # Another browser already saved the burn-up fold: that wins.
            "server": {"global": {"board.burnup-open": True}}})
        # The first render already uses the old values.
        self.assertEqual(out["firstPaint"], [True, False, False, "alpha", {"priority": ["P2"]}])
        self.assertEqual(out["puts"], [
            ["global", "", "board.activity-rail", False],
            ["global", "", "board.cmdk-recent", ["task:1"]],
            ["global", "", "board.hint.manual-order", True],
            ["global", "", "board.last-project", "alpha"],
            ["global", "", "board.show-closed", True],
            ["project", "alpha", "board.collapsed", {"priority": ["P2"]}]])
        # The old keys are gone; the theme stays per device.
        self.assertEqual(out["left"], ["pm-theme"])
        self.assertEqual(out["final"], [True, True])

    def test_a_failed_write(self):
        out = run_scenario("fail")
        self.assertEqual(out["kept"], [True, False])
        self.assertEqual(len(out["notices"]), 1)
        self.assertIn("Couldn't save your board preferences (Failed to fetch)", out["notices"][0])
        # Sent again with the next write; said only once.
        self.assertEqual(out["server"], {"board.show-closed": True, "board.activity-rail": False,
                                         "board.burnup-open": False})
        self.assertEqual(out["notices2"], 1)
        # A refused value (400) is not sent again.
        self.assertFalse(out["dropped"])


# ---------------------------------------------------------------- the events route

class TestGlobalPrefEvents(ServerTestCase):
    def put(self, body):
        resp, data = self.request("PUT", "/api/prefs", body=body)
        self.assertEqual(resp.status, 200, data)

    def test_a_project_poll_brings_global_pref_writes(self):
        latest = self.get("/api/events?project=alpha&limit=1")["latest_id"]
        self.put({"scope": "global", "key": "board.show-closed", "value": True})
        self.put({"scope": "project", "project": "beta", "key": "board.collapsed", "value": {"a": ["b"]}})
        got = self.get("/api/events?project=alpha&since=%d" % latest)
        self.assertEqual([(e["kind"], e["project"], e["data"]["key"]) for e in got["events"]],
                         [("pref_set", "", "board.show-closed")])
        # latest_id counts it, so the next poll doesn't ask for it again.
        self.assertEqual(got["latest_id"], got["events"][-1]["id"])
        self.assertEqual(self.get("/api/events?project=alpha&since=%d" % got["latest_id"])["events"], [])
        # The Activity feed skips them as before.
        feed = self.get("/api/events?project=alpha&limit=50&skip=pref_set,pref_unset")
        self.assertNotIn("pref_set", [e["kind"] for e in feed["events"]])
        # Other global events stay out of a project's poll.
        conn = db.connect()
        try:
            db._log(conn, "", "something_else", None, {})
            conn.commit()
        finally:
            conn.close()
        self.assertEqual(self.get("/api/events?project=alpha&since=%d" % got["latest_id"])["events"], [])

    def test_db_default_is_unchanged(self):
        conn = db.connect()
        try:
            prefs.set_pref(conn, "global", "board.x", 1)
            self.assertEqual([e["kind"] for e in db.list_events(conn, "alpha", since=0)
                              if e["kind"].startswith("pref")], [])
            self.assertEqual(prefs.EVENT_KINDS, ("pref_set", "pref_unset"))
        finally:
            conn.close()


# ---------------------------------------------------------------- two browsers

BROWSER = os.environ.get("PM_BROWSER_TESTS") == "1"


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestTwoBrowsersInChrome(unittest.TestCase):
    """Two Chrome profiles (two user-data-dirs, so nothing local is shared)
    against one board server."""

    @classmethod
    def setUpClass(cls):
        import pathlib
        import threading
        from pmtool import server
        from tests.test_board_leftovers_3 import load_shots
        cls.S = S = load_shots()
        if not S.find_chrome():
            raise unittest.SkipTest("Chrome not found")
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp, True)
        cls.db_path = S.prepare_db(tmp, None, 20)
        srv = server.BoardServer("127.0.0.1", 0, db_path=cls.db_path)
        srv.quiet = True
        threading.Thread(target=srv.serve_forever, args=(0.05,), daemon=True).start()
        cls.addClassCleanup(srv.server_close)
        cls.addClassCleanup(srv.shutdown)
        cls.url = srv.url.rstrip("/")
        cls.pages = []
        for name in ("a", "b"):
            prof = pathlib.Path(tmp) / name
            prof.mkdir()
            chrome = S.Chrome(S.find_chrome(), prof)
            cls.addClassCleanup(chrome.close)
            chrome.wait_port()
            ws = S.WebSocket(chrome.page_ws_url())
            cls.addClassCleanup(ws.close)
            cdp = S.CDP(ws)
            cdp.call("Page.enable")
            cdp.call("Network.enable")
            cdp.call("Emulation.setDeviceMetricsOverride", width=1440, height=900,
                     deviceScaleFactor=1, mobile=False)
            cls.pages.append(cdp)

    def open(self, cdp, path):
        cdp.navigate(self.url + path)
        self.S.wait_rendered(cdp)

    def wait(self, cdp, expr, timeout=8.0):
        import time
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if cdp.evaluate(expr):
                return
            time.sleep(0.1)
        self.fail("timed out: " + expr)

    def click(self, cdp, sel):
        x, y = cdp.evaluate("(() => { const n = document.querySelector(%s); n.scrollIntoView({block: 'center'});"
                            " const r = n.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()"
                            % json.dumps(sel))
        for t in ("mousePressed", "mouseReleased"):
            cdp.call("Input.dispatchMouseEvent", type=t, x=x, y=y, button="left", clickCount=1)

    def test_a_choice_in_one_browser_shows_in_the_other(self):
        a, b = self.pages
        self.open(a, "/settings/board?project=demo")
        self.open(b, "/?project=demo")
        self.assertFalse(b.evaluate("document.documentElement.classList.contains('activity-rail-hidden')"))
        self.click(a, "#set-activity-rail")
        self.click(a, "#set-show-closed")
        # B, without a reload: within a poll.
        self.wait(b, "document.documentElement.classList.contains('activity-rail-hidden')"
                     " && document.getElementById('closed-toggle').checked")
        conn = db.connect(self.db_path)
        try:
            self.assertEqual(prefs.get_prefs(conn).get("board.activity-rail"), False)
            self.assertEqual(prefs.get_prefs(conn).get("board.show-closed"), True)
        finally:
            conn.close()
        # B reloads with /api/prefs blocked: its cache keeps the choices,
        # applied before the first paint.
        b.call("Network.setBlockedURLs", urls=["*/api/prefs*"])
        try:
            b.call("Page.addScriptToEvaluateOnNewDocument", source=(
                "window.__railAtPaint = null; new PerformanceObserver((l) => { if (window.__railAtPaint === null)"
                " window.__railAtPaint = document.documentElement.classList.contains('activity-rail-hidden'); })"
                ".observe({ type: 'paint', buffered: true });"))
            self.open(b, "/?project=demo")
            self.assertTrue(b.evaluate("document.documentElement.classList.contains('activity-rail-hidden')"))
            self.assertTrue(b.evaluate("document.getElementById('closed-toggle').checked"))
            self.assertIs(b.evaluate("window.__railAtPaint"), True)
        finally:
            b.call("Network.setBlockedURLs", urls=[])
        # Back on in A: B follows again.
        self.click(a, "#set-activity-rail")
        self.wait(b, "!document.documentElement.classList.contains('activity-rail-hidden')")


if __name__ == "__main__":
    unittest.main()
