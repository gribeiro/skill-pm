"""The board must never show on the Squads list (squads-list-board-on-top).

The user saw the board's lanes drawn above the Squads list, both at once,
"sometimes" while going between the board and Squads. The cause: every 15th
quiet poll (about 30 s with no events) refetches the project list, and
board.js renderProjectPicker() set ``#board.hidden = names.length === 0``,
which un-hid the board on /squads; no render followed on a quiet poll, so the
lanes stayed above the Squads list until the next full refetch (60 s) or a
navigation. The fix:

- board.js showView() is the one place that sets #board's and
  #squads-view's hidden attributes; render() and renderProjectPicker() call
  it, and render() applies it before a drag defers the lanes, so a route
  change during a drag still swaps the views;
- 530-squads-header.css hides the board's parts under html.view-squads (as
  /inbox does with its class), from the first paint on.

Node checks the render guard; the Chrome checks (PM_BROWSER_TESTS=1) sit on
/squads through sped-up quiet polls and walk a fixed-seed random route
through the header links, the command menu, Back and Forward, a squad's
board and its crumb, other pages, and drags, with /api replies held back at
random, asserting after every arrival that exactly one view shows."""
import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

from tests.board_files import read, served

ROOT = pathlib.Path(__file__).resolve().parent.parent
NODE = shutil.which("node")

CORE = r"""
const els = {};
export function $(id) {
  if (!els[id]) els[id] = { id, hidden: false, textContent: "", dataset: {}, attrs: {}, href: "",
    setAttribute(k, v) { this.attrs[k] = v; }, getAttribute(k) { return this.attrs[k]; },
    querySelector() { return $(id + ">q"); }, addEventListener() {}, append() {}, focus() {} };
  return els[id];
}
export const ALL = "", NO_SPRINT = "none", SPRINT_PREFIX = "s:", SUPERVISOR = "-";
export const LANES = [["backlog", "Backlog"]], LANE_LABEL = {}, STATUS_LABEL = {};
export const boardEl = $("board");
export const state = { view: "board", squad: "", project: "demo", projects: [{ name: "demo" }], tasks: [],
  sprints: [], squadRows: [], ready: true, dragging: null, renderQueued: false, pending: {}, errors: {} };
export const ui = { renderSprint() {} };
export const calls = [];
export function feature() {}
export function routeUrl(v) { return "/" + v; }
export function squadLabel(s) { return s; }
export function squadRow() { return null; }
export function sprintMatch() { return true; }
export function needsProject() { return false; }
export function needsYou() { return false; }
export function hasSquads() { return true; }
export function el() { return $("el"); }
export function ago() { return ""; }
export function when() { return ""; }
export function byPriorityThenUpdated() { return 0; }
export function isEscalation() { return false; }
export function errorText() { return ""; }
export function refresh() { return Promise.resolve(); }
export function showNotice() {}
export function switchProject() {}
export function syncUrl() {}
"""

RUN = r"""
globalThis.window = { sessionStorage: { getItem() { return null; }, setItem() {} } };
globalThis.document = { activeElement: null, title: "" };
globalThis.Option = function (text, value) { this.text = text; this.value = value; };
const C = await import("./core.js");
const B = await import("./board.js");
const { state, $, boardEl } = C;
const out = {};
const shown = () => ({ board: !boardEl.hidden, squads: !$("squads-view").hidden });

// On /squads after a render, then a quiet poll's project refetch.
state.view = "squads";
B.render();
out.squads = shown();
B.renderProjectPicker();
out.afterQuietPoll = shown();

// Back on the board.
state.view = "board";
B.render();
out.board = shown();

// A drag on the board defers the lanes, not the view.
state.dragging = "t1";
B.render();
out.dragQueued = state.renderQueued;
state.view = "squads";
B.render();
out.routeDuringDrag = shown();
B.renderProjectPicker();
out.pickerDuringDrag = shown();
state.dragging = null;
state.view = "board";
B.render();
out.afterDrag = shown();

// No projects: neither shows (the "No projects yet" note does).
state.projects = [];
B.renderProjectPicker();
out.noProjects = shown();
console.log(JSON.stringify(out));
"""


def stub(module, names):
    return "".join("export function %s() { return %s; }\n" % (n, RET.get(n, "null")) for n in names)


RET = {"boardLayout": "{ nodes: [], changed: false }", "syncChildren": "false", "closedEmpty": "false",
       "fallbackSprint": '""', "laneOrder": "null", "archiveNote": "null"}


def run_node():
    src = read("board.js")
    files = {"core.js": CORE, "run.mjs": RUN, "package.json": '{"type": "module"}'}
    for names, mod in re.findall(r'import \{([^}]*)\} from "/([a-z-]+\.js)";', src):
        if mod != "core.js":
            files[mod] = stub(mod, [n.strip() for n in names.split(",") if n.strip()])
    files["board.js"] = re.sub(r'from "/([a-z-]+\.js)"', r'from "./\1"', src)
    tmp = tempfile.mkdtemp()
    try:
        for name, text in files.items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")], capture_output=True, text=True, timeout=30)
        if res.returncode:
            raise AssertionError(res.stderr)
        return json.loads(res.stdout)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@unittest.skipUnless(NODE, "node is not installed")
class TestOneViewShows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = run_node()

    def test_squads_shows_the_list_only(self):
        self.assertEqual(self.out["squads"], {"board": False, "squads": True})

    def test_a_quiet_polls_project_refetch_keeps_the_board_hidden_on_squads(self):
        # The user's bug: renderProjectPicker() un-hid #board on /squads.
        self.assertEqual(self.out["afterQuietPoll"], {"board": False, "squads": True})

    def test_board_shows_the_board_only(self):
        self.assertEqual(self.out["board"], {"board": True, "squads": False})
        self.assertEqual(self.out["afterDrag"], {"board": True, "squads": False})

    def test_a_drag_defers_the_lanes_but_not_the_view(self):
        self.assertTrue(self.out["dragQueued"])
        self.assertEqual(self.out["routeDuringDrag"], {"board": False, "squads": True})
        self.assertEqual(self.out["pickerDuringDrag"], {"board": False, "squads": True})

    def test_no_projects_shows_neither(self):
        self.assertEqual(self.out["noProjects"], {"board": False, "squads": False})


class TestOnePlaceDecides(unittest.TestCase):
    def test_only_show_view_sets_the_views_hidden_attributes(self):
        static = ROOT / "pmtool" / "static"
        hits = []
        for p in sorted(static.rglob("*.js")):
            for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                if re.search(r'(boardEl|\$\("board"\)|\$\("squads-view"\))\.hidden\s*=[^=]', line):
                    hits.append("%s:%d" % (p.name, i))
        js = read("board.js")
        body = js[js.index("export function showView()"):js.index("export function render()")]
        self.assertEqual(len(hits), 2, hits)
        self.assertEqual(body.count("boardEl.hidden ="), 1)
        self.assertEqual(body.count('$("squads-view").hidden ='), 1)

    def test_late_callbacks_check_what_they_draw_for(self):
        # The invitation waits for this gen's task list, not any empty one.
        self.assertIn("state.tasksGen === state.gen", read("board-invite.js"))
        self.assertIn("state.tasksGen = gen;", read("poll.js"))
        # Triage switches pages before its items are in (and starts one
        # load at a time: tests/test_triage_reload.py).
        self.assertIn("  showPage();\n  if (loadingFor !== state.project) "
                      "load();", read("triage.js"))

    def test_squads_class_hides_the_boards_parts(self):
        # Every child of main .wrap but the Squads list (and the notes every
        # page keeps), not a list of the board's parts: a plugin's panel is
        # one too (qa-bug-plugin-board-panel-shows-on-squads,
        # test_board_only_off_other_views).
        css = served("app.css")
        self.assertIn("html.view-squads main .wrap > :not(#squads-view):not(#empty):not(#plugins-banner)", css)
        self.assertIn("html.view-squads #filter-row", css)


if os.environ.get("PM_BROWSER_TESTS") == "1":
    import base64
    import importlib.util
    import random
    import threading
    import time

    _spec = importlib.util.spec_from_file_location("board_shots", ROOT / "scripts" / "board_shots.py")
    shots = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(shots)
    H = {}

    # Polls every 100 ms instead of 2 s (so 15 quiet polls take seconds),
    # and /api replies held back up to 900 ms at random (past board-invite.js's
    # 400 ms wait), so a poll or a
    # refetch lands after the route changed.
    INIT = r"""(() => {
      const st = window.setTimeout.bind(window);
      window.setTimeout = (f, ms, ...a) => st(f, ms === 2000 ? 100 : ms, ...a);
      const real = window.fetch.bind(window);
      window.__delay = 900;
      window.fetch = (u, o) => new Promise(r => st(r, /\/api\//.test(String(u)) ? Math.random() * window.__delay : 0))
        .then(() => real(u, o));
    })();"""

    # What shows, from the DOM: an element shows when it has a box.
    STATE = r"""(() => {
      const vis = id => { const e = document.getElementById(id); if (!e || !e.getClientRects().length) return false;
        const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
      const lanes = [...document.querySelectorAll('#board .lane')].some(l => l.getBoundingClientRect().height > 0);
      return { path: location.pathname, live: document.getElementById('live').textContent,
        board: vis('board') || lanes, squads: vis('squads-view'), strip: vis('sprint-strip'), needs: vis('needs-strip'),
        invite: vis('board-invite'), rail: vis('activity'), filter: vis('filter-row'),
        other: vis('squad-missing') || vis('closed-empty'),
        boardAttr: document.getElementById('board').hidden, squadsAttr: document.getElementById('squads-view').hidden };
    })()"""

    def setUpModule():
        if not shots.find_chrome():
            raise unittest.SkipTest(shots.chrome_missing_message())
        from pmtool import server
        tmp = H["tmp"] = tempfile.mkdtemp(prefix="pm-squads-walk-")
        srv = server.BoardServer("127.0.0.1", 0, db_path=shots.prepare_db(tmp, None, 30))
        srv.quiet = True
        srv.handle_error = lambda request, address: None
        threading.Thread(target=srv.serve_forever, args=(0.05,), daemon=True).start()
        H["srv"] = srv
        prof = pathlib.Path(tmp) / "prof"
        prof.mkdir()
        chrome = H["chrome"] = shots.Chrome(shots.find_chrome(), prof)
        chrome.wait_port()
        H["ws"] = shots.WebSocket(chrome.page_ws_url())
        cdp = H["cdp"] = shots.CDP(H["ws"])
        cdp.call("Page.enable")
        cdp.call("Page.addScriptToEvaluateOnNewDocument", source=INIT)

    def tearDownModule():
        for key, stop in (("ws", lambda x: x.close()), ("chrome", lambda x: x.close()),
                          ("srv", lambda x: (x.shutdown(), x.server_close()))):
            if key in H:
                try:
                    stop(H.pop(key))
                except Exception:
                    pass
        if "tmp" in H:
            shutil.rmtree(H.pop("tmp"), ignore_errors=True)

    def problems(s):
        p, bad = s["path"].rstrip("/"), []
        if p == "/squads":
            bad += [k + " shows on /squads" for k in ("board", "strip", "needs", "invite", "rail", "filter") if s[k]]
            if not s["squads"] or not s["boardAttr"] or s["squadsAttr"]:
                bad.append("the Squads list is not the one view on /squads")
        elif p == "" or p.startswith("/squad/"):
            if s["squads"] or not s["squadsAttr"]:
                bad.append("the Squads list shows on " + (p or "/"))
            if not (s["board"] or s["other"]):
                bad.append("nothing shows on " + (p or "/"))
        elif s["squads"] or s["board"]:
            bad.append("the board or the Squads list shows on " + p)
        return bad

    def open_board(width):
        cdp = H["cdp"]
        cdp.call("Emulation.setDeviceMetricsOverride", width=width, height=900, deviceScaleFactor=1, mobile=False)
        cdp.call("Page.navigate", url=H["srv"].url + "/?project=" + shots.DEMO_PROJECT)
        shots.wait_rendered(cdp)

    def check(tag, out):
        cdp = H["cdp"]
        s = cdp.evaluate(STATE)
        bad = problems(s)
        if bad:
            png = pathlib.Path(tempfile.gettempdir()) / ("squads-walk-%d.png" % len(out))
            png.write_bytes(base64.b64decode(cdp.call("Page.captureScreenshot", format="png")["data"]))
            out.append("%s: %s (%s)" % (tag, "; ".join(bad), png))
        return bad

    def key(k, code, vk, mods=0):
        H["cdp"].call("Input.dispatchKeyEvent", type="keyDown", key=k, code=code, windowsVirtualKeyCode=vk,
                      modifiers=mods, **({"text": k} if len(k) == 1 and not mods else {}))
        H["cdp"].call("Input.dispatchKeyEvent", type="keyUp", key=k, code=code, windowsVirtualKeyCode=vk, modifiers=mods)

    def point(sel):
        return H["cdp"].evaluate(
            "(() => { const e = document.querySelector(%s); if (!e) return null; const b = e.getBoundingClientRect();"
            " return b.width ? [b.left + b.width / 2, b.top + b.height / 2] : null; })()" % json.dumps(sel))

    def click(sel):
        xy = point(sel)
        if not xy:
            return False
        for t in ("mousePressed", "mouseReleased"):
            H["cdp"].call("Input.dispatchMouseEvent", type=t, x=xy[0], y=xy[1], button="left", clickCount=1)
        return True

    def command(title):
        key("k", "KeyK", 75, mods=2)
        time.sleep(0.15)
        H["cdp"].call("Input.insertText", text=title)
        time.sleep(0.1)
        key("Enter", "Enter", 13)

    def drag(rng):
        """A real drag of a card's grip; dropped on another lane, cancelled
        with Esc, or held while the route changes to /squads."""
        cdp = H["cdp"]
        xy = cdp.evaluate(
            "(() => { const h = document.querySelector('#board .card .drag-handle'); if (!h) return null;"
            " h.closest('.card').scrollIntoView({block: 'center'}); const b = h.getBoundingClientRect();"
            " const l = [...document.querySelectorAll('#board .lane')].find(x => !x.contains(h));"
            " const lb = l.getBoundingClientRect(); return [b.left + 4, b.top + 4, lb.left + 40, lb.top + 60]; })()")
        if not xy:
            return click("#nav-squads")
        cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=xy[0], y=xy[1])
        cdp.call("Input.dispatchMouseEvent", type="mousePressed", x=xy[0], y=xy[1], button="left", clickCount=1)
        for i in range(1, 6):
            cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=xy[0] + 8 * i, y=xy[1] + 4 * i,
                     button="left", buttons=1)
        how = rng.choice(("drop", "esc", "route"))
        end = (xy[2], xy[3]) if how == "drop" else (xy[0] + 40, xy[1] + 20)
        if how == "route":
            cdp.evaluate("history.pushState(null, '', '/squads' + location.search);"
                         " dispatchEvent(new PopStateEvent('popstate'))")
            time.sleep(0.2)
        elif how == "esc":
            key("Escape", "Escape", 27)
        cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=end[0], y=end[1], button="left", buttons=1)
        cdp.call("Input.dispatchMouseEvent", type="mouseReleased", x=end[0], y=end[1], button="left")
        if how != "route":
            time.sleep(rng.random() * 0.3)
            click("#nav-squads")

    def act(rng, a):
        cdp = H["cdp"]
        if a == "links":
            for _ in range(rng.randint(1, 5)):
                click(rng.choice(("#nav-squads", "#nav-board")))
                time.sleep(rng.random() * 0.1)
        elif a == "command":
            command(rng.choice(("Go to Squads", "Go to Board")))
        elif a in ("back", "forward"):
            cdp.evaluate("history.%s()" % a)
        elif a == "squad":
            click("#squads-grid a[href^='/squad/']") or click("#nav-squads")
        elif a == "crumb":
            click("#crumb a") or click("#nav-squads")
        elif a == "page":
            key("g", "KeyG", 71)
            key(*rng.choice((("i", "KeyI", 73), ("t", "KeyT", 84))))
        elif a == "scrolled":
            cdp.evaluate("scrollTo(0, %d)" % rng.choice((300, 5000)))
            click(rng.choice(("#nav-squads", "#nav-board")))
        elif a == "drag":
            drag(rng)

    ACTIONS = ("links", "command", "back", "forward", "squad", "crumb", "page", "scrolled", "drag")

    def walk(seed, steps, width):
        open_board(width)
        rng, out, checks = random.Random(seed), [], 0
        for i in range(steps):
            a = rng.choice(ACTIONS)
            act(rng, a)
            time.sleep(rng.choice((0, 0.05, 0.3, 0.8)))
            check("step %d %s" % (i, a), out)
            checks += 1
        return checks, out

    def sit_on_squads(seconds):
        open_board(1440)
        H["cdp"].evaluate("window.__delay = 0")  # 15 quiet polls in about 2 s
        click("#nav-squads")
        out, end = [], time.monotonic() + seconds
        while time.monotonic() < end and not out:
            time.sleep(0.25)
            check("on /squads", out)
        return out

    class TestSquadsListInChrome(unittest.TestCase):
        def test_quiet_polls_on_squads_keep_the_board_hidden(self):
            # 15 quiet polls refetch the project list: 1.5 s at 100 ms.
            self.assertEqual(sit_on_squads(seconds=5), [])

        def test_random_walk_shows_one_view_after_every_arrival(self):
            for width in (1440, 1280):
                with self.subTest(width=width):
                    checks, bad = walk(seed=19, steps=30, width=width)
                    self.assertEqual(bad, [])
                    self.assertEqual(checks, 30)


if __name__ == "__main__":
    unittest.main()
