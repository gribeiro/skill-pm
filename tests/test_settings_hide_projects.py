"""Hide a project from the board, and show it again (settings-hide-projects;
pmtool/project_hidden.py, static/projects-shown.js,
static/settings-projects-hidden.js; docs/storage.md "Hidden projects").

The stored flag and its event, ``pm project set --hidden`` (the user's
only) and ``pm project list``, the API field and the server's All projects
reads, the Settings list's markup, the one filter that leaves a hidden
project out of the header's picker (in node), and, in headless Chrome
(PM_BROWSER_TESTS=1), the whole round trip with the keyboard."""

import contextlib
import importlib.util
import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

from pmtool import db, project_hidden, server
from tests import board_files
from tests.test_cli import CLITestCase
from tests.test_server import ServerTestCase

ROOT = pathlib.Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
USER = {"PM_PLUGIN_TRUST": "1"}
AGENTS = {"the PM (a Claude Code session)": {"CLAUDECODE": "1"},
          "a worker": {"PM_AGENT": "1", "PM_WORKER_TASK": "t"},
          "a Codex session": {"CODEX_THREAD_ID": "t"}}


def read(name):
    return board_files.served(name)


class TestHiddenFlagStore(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "pm.db")
        env = mock.patch.dict(os.environ, {"PM_DB": self.path})
        env.start()
        self.addCleanup(env.stop)

    def test_migration_adds_the_column_and_keeps_rows(self):
        hidden = next(i for i, step in enumerate(db.MIGRATIONS)
                      if "ALTER TABLE projects ADD COLUMN hidden" in
                      (step if isinstance(step, str) else step[0]))
        with mock.patch.object(db, "MIGRATIONS", db.MIGRATIONS[:hidden]):
            old = db.connect(self.path)
            db.upsert_project(old, "legacy", goal="g")
            db.add_task(old, "legacy", "t1", "Task one")
            old.close()
        conn = db.connect(self.path)
        self.addCleanup(conn.close)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0],
                         len(db.MIGRATIONS))
        self.assertEqual(db.get_project(conn, "legacy")["hidden"], 0)
        self.assertEqual(db.get_task(conn, "legacy", "t1")["title"],
                         "Task one")
        self.assertIn("hidden", db.PROJECT_FIELDS)
        self.assertIn("hidden", db.BOOL_PROJECT_FIELDS)

    def test_flag_is_stored_and_logged_as_a_project_event(self):
        conn = db.connect(self.path)
        self.addCleanup(conn.close)
        db.upsert_project(conn, "a")
        db.upsert_project(conn, "b")
        db.add_task(conn, "b", "t", "Task")
        db.upsert_project(conn, "b", hidden=True, source="local-board")
        self.assertEqual(db.get_project(conn, "b")["hidden"], 1)
        self.assertEqual(db.hidden_projects(conn), ["b"])
        ev = db.list_events(conn, "b", limit=1)[0]
        self.assertEqual(ev["kind"], "project")
        self.assertEqual(ev["data"]["changes"], {"hidden": {"old": 0,
                                                            "new": 1}})
        # Display only: the task is untouched and still listed by name.
        self.assertEqual([t["slug"] for t in db.list_tasks(conn, "b")], ["t"])
        # The board's All projects read leaves its events out.
        kept = db.list_events(conn, None, limit=100, skip_projects=["b"])
        self.assertTrue(kept)
        self.assertNotIn("b", {e["project"] for e in kept})
        db.upsert_project(conn, "b", hidden=False)
        self.assertEqual(db.hidden_projects(conn), [])


class TestProjectSetHidden(CLITestCase):
    def setUp(self):
        super().setUp()
        for name in ("alpha", "beta"):
            self.ok("-p", name, "project", "set", "--goal", "g " + name)
        self.ok("-p", "beta", "task", "add", "docs", "Write docs")

    def as_user(self, *argv):
        with mock.patch.dict(os.environ, USER):
            for k in ("CLAUDECODE", "PM_AGENT", "CODEX_THREAD_ID",
                      "ANTIGRAVITY_AGENT"):
                os.environ.pop(k, None)
            return self.ok(*argv)

    def test_user_hides_and_shows_list_marks_it(self):
        out = self.as_user("-p", "beta", "project", "set", "--hidden")
        self.assertIn("hidden: yes", out)
        text = self.ok("project", "list")
        self.assertIn("beta (hidden)  ", text)
        self.assertRegex(text, r"(?m)^alpha  ")
        rows = {p["name"]: p for p in self.j("project", "list")["projects"]}
        self.assertIs(rows["beta"]["hidden"], True)
        self.assertIs(rows["alpha"]["hidden"], False)
        # Every pm command still works on it by name.
        self.assertEqual([t["slug"] for t in self.j(
            "-p", "beta", "task", "list")["tasks"]], ["docs"])
        self.assertIs(self.j("-p", "beta", "project", "show")["hidden"], True)
        self.as_user("-p", "beta", "project", "set", "--no-hidden")
        self.assertNotIn("(hidden)", self.ok("project", "list"))

    def test_agents_are_refused_and_nothing_is_written(self):
        for who, env in AGENTS.items():
            for flag in ("--hidden", "--no-hidden"):
                with self.subTest(who=who, flag=flag), \
                        mock.patch.dict(os.environ, dict(env, **USER)):
                    _, err = self.pm_fail("-p", "beta", "project", "set",
                                          flag, "--goal", "changed")
                    err = " ".join(err.split())
                    self.assertIn("Hiding a project from the board is the "
                                  "user's choice", err)
                    self.assertIn("Settings > Projects on the board", err)
        self.assertEqual(self.j("-p", "beta", "project", "show")["goal"],
                         "g beta")
        self.assertIs(self.j("-p", "beta", "project", "show")["hidden"],
                      False)

    def test_no_terminal_is_refused(self):
        _, err = self.pm_fail("-p", "beta", "project", "set", "--hidden")
        self.assertIn("not a terminal", err)

    def test_label(self):
        self.assertEqual(project_hidden.label({"name": "x", "hidden": 1}),
                         "x (hidden)")
        self.assertEqual(project_hidden.label({"name": "x", "hidden": 0}),
                         "x")


class TestHiddenApi(ServerTestCase):
    def post_raw(self, path, body):
        resp, data = self.request("POST", path, body=body)
        return resp.status, json.loads(data)

    def test_post_hidden_logs_and_lists(self):
        out = self.post("/api/projects/beta", {"hidden": True})
        self.assertIs(out["hidden"], True)
        self.assertEqual(out["changed"], ["hidden"])
        rows = {p["name"]: p for p in self.get("/api/projects")["projects"]}
        self.assertEqual((rows["alpha"]["hidden"], rows["beta"]["hidden"]),
                         (0, 1))
        conn = db.connect()
        try:
            ev = [e for e in db.list_events(conn, "beta", limit=20)
                  if e["kind"] == "project"][0]
        finally:
            conn.close()
        self.assertEqual((ev["data"]["changes"], ev["data"]["source"]),
                         ({"hidden": {"old": 0, "new": 1}}, "local-board"))
        status, err = self.post_raw("/api/projects/beta", {"hidden": "yes"})
        self.assertEqual((status, err.get("field")), (400, "hidden"))
        # A hidden project's own reads still work.
        self.assertEqual([t["slug"] for t in self.get(
            "/api/tasks?project=beta")["tasks"]], ["docs"])
        self.assertIs(self.post("/api/projects/beta",
                                {"hidden": False})["hidden"], False)

    def test_write_needs_the_page_token(self):
        resp, _ = self.request("POST", "/api/projects/beta",
                               body={"hidden": True},
                               headers={server.TOKEN_HEADER: None})
        self.assertEqual(resp.status, 403)
        self.assertEqual(self.get("/api/projects/beta")["hidden"], 0)

    def test_all_projects_reads_leave_it_out(self):
        conn = db.connect()
        try:
            db.update_task(conn, "beta", "docs", owner="you")
        finally:
            conn.close()
        keys = lambda d: {i["project"] for i in d["items"]}
        self.assertIn("beta", keys(self.get("/api/needs")))
        self.assertIn("beta", {e["project"] for e in self.get(
            "/api/events?limit=50&hidden=0")["events"]})
        self.post("/api/projects/beta", {"hidden": True})
        self.assertNotIn("beta", keys(self.get("/api/needs")))
        self.assertIn("beta", keys(self.get("/api/needs?project=beta")))
        evs = self.get("/api/events?limit=50&hidden=0")
        self.assertNotIn("beta", {e["project"] for e in evs["events"]})
        everything = self.get("/api/events?limit=50")
        self.assertIn("beta", {e["project"] for e in everything["events"]})
        self.assertEqual(evs["latest_id"], everything["latest_id"])
        since = self.get("/api/events?since=0&limit=500&hidden=0")
        self.assertNotIn("beta", {e["project"] for e in since["events"]})


class TestHiddenModules(unittest.TestCase):
    def test_settings_list_markup(self):
        js = read("settings-projects-hidden.js")
        self.assertTrue(js.startswith("// PM local board: "))
        self.assertIn('settingsSection({ id: "projects", title: "Projects on '
                      'the board", order: 12,', js)
        kw = re.search(r'keywords: "([^"]+)"', js).group(1).split()
        for word in ("hide", "hidden", "show", "projects"):
            self.assertIn(word, kw)
        self.assertIn('input.type = "checkbox";', js)
        self.assertIn('el("span", "ph-words", "Show ")', js)
        self.assertIn('document.createTextNode(" on the board")', js)
        self.assertIn('st.setAttribute("role", "status");', js)
        self.assertIn('api("POST", "/api/projects/" + enc(name), '
                      '{ hidden: !want })', js)
        self.assertIn('setState(r, "Saved", "")', js)
        self.assertIn('setState(r, "Not saved", err.message)', js)
        self.assertIn("if (!saving[p.name] && r.input.checked", js)
        self.assertIn('export var SECTION = "projects";',
                      read("projects-shown.js"))
        self.assertTrue((ROOT / "pmtool" / "static" / "css" /
                         "898-projects-hidden.css").is_file())

    def test_the_one_filter_is_wired(self):
        shown = read("projects-shown.js")
        self.assertIn("ui: { shownProjects: shownProjects, projectHidden: "
                      "projectHidden }", shown)
        poll = read("poll.js")
        self.assertIn("state.allProjects = (data && data.projects) || [];",
                      poll)
        self.assertIn("state.projects = ui.shownProjects ? "
                      "ui.shownProjects(state.allProjects) : "
                      "state.allProjects;", poll)
        self.assertIn("ui.projectHidden(want)) want = ALL;", poll)
        self.assertIn("ui.projectHidden(t.project)", poll)
        self.assertIn("ui.projectHidden(ev.project)", read("feed.js"))
        self.assertIn('"&hidden=0"', read("first-events.js"))
        # The picker, Settings > Project's select and the command menu read
        # state.projects (the shown ones), never state.allProjects.
        for name in ("board.js", "settings-project.js", "cmdk.js"):
            self.assertNotIn("allProjects", read(name), name)
        self.assertIn("state.projects.map", read("board.js"))


NODE_CORE = """
export var ALL = "";
export var state = { ready: false, projects: [], allProjects: [], project: "",
  urlProject: null, view: "board", squad: "" };
export var ui = { renderProjectPicker: function () { ui.pickerRenders = (ui.pickerRenders || 0) + 1; } };
export var calls = [];
export function $() { return null; }
export function el() { return {}; }
export function feature() {}
export function refresh() { calls.push("refresh"); return Promise.resolve(); }
export function switchProject(n, persist) { state.project = n; calls.push(["switch", n, persist]); }
export function syncUrl() { calls.push("sync"); }
"""

NODE_RUN = """
import { state, calls } from "./core.mjs";
import * as ps from "./shown.mjs";
globalThis.window = { location: { search: "" } };
var out = {};
function names(list) { return list.map(function (p) { return p.name; }); }
var all = [{ name: "a", hidden: 0, updated: "1" }, { name: "b", hidden: 1, updated: "1" },
           { name: "c", hidden: 0, updated: "1" }, { name: "d", hidden: 0, updated: "1" }];
state.allProjects = all;
out.shown = names(ps.shownProjects(all));
out.hiddenB = ps.projectHidden("b");
out.hiddenA = ps.projectHidden("a");
out.unknown = ps.projectHidden("zz");
// A URL that names a hidden project keeps it while it is shown.
state.urlProject = "b";
out.kept = names(ps.shownProjects(all));
state.ready = true; state.project = "b";
out.keptReady = names(ps.shownProjects(all));
state.project = "";
out.left = names(ps.shownProjects(all));
// Hiding the project picked in the header: All projects, remembered.
state.project = "a";
ps.projectSaved({ name: "a", hidden: true, updated: "2", changed: ["hidden"] });
out.afterHide = { project: state.project, projects: names(state.projects), calls: calls.slice() };
// A list fetched before the write does not undo it.
out.stale = names(ps.shownProjects([{ name: "a", hidden: 0, updated: "1" },
  { name: "b", hidden: 1, updated: "1" }, { name: "c", hidden: 0, updated: "1" },
  { name: "d", hidden: 0, updated: "1" }]));
// One project left: the header takes it (the picker has no All projects then).
calls.length = 0;
state.project = "";
ps.projectSaved({ name: "c", hidden: true, updated: "2" });
out.oneLeft = { project: state.project, calls: calls.slice() };
// Every project hidden: none shown.
out.none = names(ps.shownProjects([{ name: "a", hidden: 1, updated: "3" }]));
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node is not installed")
class TestShownProjectsLogic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp)

        def put(name, text):
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        src = read("projects-shown.js")
        src = src.replace('from "/core.js"', 'from "./core.mjs"')
        src = src.replace('from "/settings.js"', 'from "./settings.mjs"')
        put("core.mjs", NODE_CORE)
        put("settings.mjs", "export function settingsUrl(id) { return '/settings/' + id; }\n")
        put("shown.mjs", src)
        put("run.mjs", NODE_RUN)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")],
                             capture_output=True, text=True, timeout=60)
        if res.returncode:
            raise AssertionError(res.stderr)
        cls.out = json.loads(res.stdout)

    def test_hidden_projects_are_left_out(self):
        self.assertEqual(self.out["shown"], ["a", "c", "d"])
        self.assertEqual((self.out["hiddenB"], self.out["hiddenA"],
                          self.out["unknown"]), (True, False, False))

    def test_a_url_keeps_its_hidden_project_while_shown(self):
        self.assertEqual(self.out["kept"], ["a", "b", "c", "d"])
        self.assertEqual(self.out["keptReady"], ["a", "b", "c", "d"])
        self.assertEqual(self.out["left"], ["a", "c", "d"])

    def test_hiding_the_picked_project_moves_to_all_projects(self):
        a = self.out["afterHide"]
        self.assertEqual((a["project"], a["projects"]), ("", ["c", "d"]))
        # Remembered (last-project.js) and in the URL; then a refetch.
        self.assertEqual(a["calls"], [["switch", "", True], "sync",
                                      "refresh"])
        one = self.out["oneLeft"]
        self.assertEqual(one["project"], "d")
        self.assertEqual(one["calls"][0], ["switch", "d", True])

    def test_a_stale_list_does_not_undo_a_write(self):
        self.assertEqual(self.out["stale"], ["c", "d"])

    def test_every_project_hidden(self):
        self.assertEqual(self.out["none"], [])


# ---------------------------------------------------------------- browser

def _shots():
    spec = importlib.util.spec_from_file_location(
        "board_shots", ROOT / "scripts" / "board_shots.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BROWSER = os.environ.get("PM_BROWSER_TESTS") == "1"
SHOTS = _shots() if BROWSER else None
CHROME = SHOTS.find_chrome() if SHOTS else None


@unittest.skipUnless(BROWSER and CHROME,
                     "set PM_BROWSER_TESTS=1 (and install Chrome) to run "
                     "Chrome checks")
class TestHideProjectInChrome(unittest.TestCase):
    """The task's "Done when", with real keys: Settings > Projects on the
    board, Tab to a switch and Space."""

    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        tmp = stack.enter_context(tempfile.TemporaryDirectory())
        self.dbfile = os.path.join(tmp, "pm.db")
        env = mock.patch.dict(os.environ, {"PM_DB": self.dbfile})
        env.start()
        stack.callback(env.stop)
        conn = db.connect(self.dbfile)
        for name in ("alpha", "beta", "gamma"):
            db.upsert_project(conn, name, goal="g", base="main")
            db.add_task(conn, name, "t1", "Task of " + name)
        conn.close()
        srv = server.BoardServer("127.0.0.1", 0, db_path=self.dbfile)
        srv.quiet = True
        stack.callback(srv.server_close)
        t = threading.Thread(target=srv.serve_forever, args=(0.05,),
                             daemon=True)
        t.start()
        stack.callback(srv.shutdown)
        self.base = srv.url.rstrip("/")
        chrome = SHOTS.Chrome(CHROME)
        stack.callback(chrome.close)
        chrome.wait_port()
        ws = SHOTS.WebSocket(chrome.page_ws_url())
        stack.callback(ws.close)
        self.cdp = SHOTS.CDP(ws)
        for m in ("Page.enable", "Runtime.enable"):
            self.cdp.call(m)

    def js(self, expr):
        return self.cdp.evaluate(expr)

    def wait(self, expr, timeout=20):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.js("!!(%s)" % expr):
                return
            time.sleep(0.05)
        self.fail("timed out: " + expr)

    def key(self, key, code, kc, text=""):
        p = dict(key=key, code=code, windowsVirtualKeyCode=kc)
        self.cdp.call("Input.dispatchKeyEvent",
                      type="keyDown" if text else "rawKeyDown",
                      text=text, **p)
        self.cdp.call("Input.dispatchKeyEvent", type="keyUp", **p)

    def open(self, path):
        self.cdp.navigate(self.base + path)
        self.wait("document.querySelector('#project option')")

    def all_projects(self):
        """The board under All projects (the header's picker, as a user
        picks it; the choice is remembered for the next load)."""
        self.open("/")
        self.js("(() => { const s = document.getElementById('project');"
                " s.value = ''; s.dispatchEvent(new Event('change',"
                " {bubbles: true})); })()")

    def picker(self):
        return self.js("[...document.getElementById('project').options]"
                       ".map(o => o.value)")

    def board_projects(self):
        return self.js("[...new Set([...document.querySelectorAll("
                       "'#board .card')].map(c => (c.dataset.id || '')"
                       ".split('--')[0]))].sort()")

    FOCUSED = ("document.activeElement && document.activeElement.labels && "
               "document.activeElement.labels[0].textContent")

    def toggle_beta(self):
        self.open("/settings/projects")
        self.wait("document.querySelectorAll('.ph-row input').length === 3")
        self.js("document.getElementById('settings-projects-h').focus()")
        self.key("Tab", "Tab", 9)
        self.key("Tab", "Tab", 9)
        self.assertEqual(self.js(self.FOCUSED), "Show beta on the board")
        self.key(" ", "Space", 32, " ")
        self.wait("document.querySelectorAll('.ph-row .settings-state')[1]"
                  ".textContent === 'Saved'")

    def test_hide_and_show_again(self):
        self.all_projects()
        self.wait("document.querySelectorAll('#board .card').length === 3")
        self.assertEqual(self.picker(), ["", "alpha", "beta", "gamma"])
        self.toggle_beta()
        # At once: out of the picker, the focus where it was.
        self.wait("![...document.getElementById('project').options]"
                  ".some(o => o.value === 'beta')", 5)
        self.assertEqual(self.picker(), ["", "alpha", "gamma"])
        self.assertIs(self.js("document.querySelectorAll('.ph-row input')[1]"
                              ".checked"), False)
        time.sleep(2.5)  # a poll or two
        self.assertEqual(self.js(self.FOCUSED), "Show beta on the board")
        conn = db.connect(self.dbfile)
        try:
            self.assertEqual(db.get_project(conn, "beta")["hidden"], 1)
            self.assertEqual([t["slug"] for t in db.list_tasks(conn, "beta")],
                             ["t1"])
        finally:
            conn.close()
        # A reload keeps it hidden; All projects leaves its task out.
        self.open("/")
        self.assertEqual(self.js("document.getElementById('project').value"),
                         "")
        self.wait("document.querySelectorAll('#board .card').length === 2")
        self.assertEqual(self.picker(), ["", "alpha", "gamma"])
        self.assertEqual(self.board_projects(), ["alpha", "gamma"])
        # Its URL still opens it, and says so.
        self.open("/?project=beta")
        self.wait("document.getElementById('project-hidden-line') && "
                  "!document.getElementById('project-hidden-line').hidden")
        self.assertIn("beta is hidden from the board", self.js(
            "document.getElementById('project-hidden-line').textContent"))
        # Back on.
        self.toggle_beta()
        self.wait("[...document.getElementById('project').options]"
                  ".some(o => o.value === 'beta')", 5)
        self.assertEqual(self.picker(), ["", "alpha", "beta", "gamma"])
        self.all_projects()
        self.wait("document.querySelectorAll('#board .card').length === 3")

    def test_activity_describes_hiding_and_showing(self):
        self.cdp.call("Emulation.setDeviceMetricsOverride", width=1440,
                      height=900, deviceScaleFactor=1, mobile=False)
        for sentence in ("Hid beta from the board",
                         "Showed beta on the board again"):
            with self.subTest(sentence=sentence):
                self.toggle_beta()
                with contextlib.closing(db.connect(self.dbfile)) as conn:
                    event = next(e for e in db.list_events(conn, "beta")
                                 if e["kind"] == "project")
                self.open("/?project=beta")
                selector = f'[data-ev="{event["id"]}"] .feed-text'
                row = f"document.querySelector({json.dumps(selector)})"
                self.wait(row)
                self.assertEqual(self.js(f"{row}.textContent"), sentence)

        # The same formatter describes combined visibility and settings edits,
        # and still uses the normal wording for events without a visibility edit.
        out = self.js("""
            import('/feed.js').then(({ describeEvent }) => {
              const describe = (data) => describeEvent({
                kind: 'project', project: 'beta', data,
              });
              const goal = { old: 'old goal', new: 'new goal' };
              return [
                describe({ action: 'create' }),
                describe({ action: 'update', changes: { goal } }),
                describe({ action: 'update', changes: {
                  hidden: { old: 0, new: 1 }, goal,
                } }),
              ];
            })
        """)
        self.assertEqual(out, [
            "Project created",
            "Project settings changed: goal edited",
            "Hid beta from the board. Project settings changed: goal edited",
        ])
