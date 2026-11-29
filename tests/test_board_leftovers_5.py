"""Small board, plugin and test fixes (board-leftovers-5), one class per
item; see changes/board-leftovers-5.md. Static checks always run; the
Chrome checks need PM_BROWSER_TESTS=1 (and Chrome), and every one sets its
window size first (headless Chrome's default ~756 px is inside the tablet
fold, where the header pickers move into Filters)."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest

from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser

read = board_files.read


# ------------------------------------------------- 1. /squads loaded directly

class TestReadyRendersAgain(unittest.TestCase):
    """The first poll renders before state.ready is set; features that show
    only once the board is ready (Inbox, Triage, Requests) waited for the
    next render, which /squads (no per-poll renders) never gave them."""

    def test_source(self):
        self.assertRegex(read("poll.js"), r"state\.ready = true; ui\.render\(\);")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestSquadsDirectLoadInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=10)

    def test_header_buttons_show(self):
        b = self.b
        for w in (1440, 1024):
            b.size(w, 900)
            b.open("/squads?project=demo")
            b.wait("!document.getElementById('squads-view').hidden")
            b.wait("['inbox-open', 'triage-open', 'requests-toggle'].every(id =>"
                   " !document.getElementById(id).hidden)", timeout=4)
            b.shot("squads-direct-%d" % w)


# ------------------------------------------- 3. carried-over reopened duplicates

def run_node(files, main):
    """Write `files` ({name: text}) to a temp dir and run `main` in node;
    its stdout parsed as JSON."""
    tmp = tempfile.mkdtemp()
    try:
        for name, text in files.items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, main)], capture_output=True, text=True,
                             timeout=60, cwd=tmp)
        if res.returncode:
            raise AssertionError(res.stderr)
        return json.loads(res.stdout)
    finally:
        shutil.rmtree(tmp, True)


NODE = shutil.which("node")


@unittest.skipUnless(NODE, "node is not installed")
class TestCarriedOverCountsReopenedDuplicates(unittest.TestCase):
    """carriedOver() (sprint.js) left every duplicate out, while countTasks()
    and the burn-up leave out only duplicates that are done."""

    def test_reopened_duplicate_counts(self):
        from tests.test_sprint_carried import CORE, RUNS
        src = (read("sprint.js").replace('from "/core.js"', 'from "./core.mjs"')
               .replace('from "/runs.js"', 'from "./runs.mjs"'))
        run = (
            'globalThis.__state = { project: "p", tasks: [] };\n'
            'const { carriedOver, countTasks } = await import("./sprint.mjs");\n'
            'globalThis.__state.tasks = [\n'
            '  { project: "p", slug: "open-dup", sprint: "S2", duplicate_of: "x", status: "in_progress" },\n'
            '  { project: "p", slug: "done-dup", sprint: "S2", duplicate_of: "x", status: "done" }];\n'
            'const s = { name: "S1", status: "closed", retro: { carried: ["open-dup", "done-dup"] } };\n'
            'console.log(JSON.stringify([carriedOver(s), countTasks(globalThis.__state.tasks).total]));\n')
        out = run_node({"sprint.mjs": src, "core.mjs": CORE, "runs.mjs": RUNS, "run.mjs": run}, "run.mjs")
        self.assertEqual(out, [1, 1])


# --------------------------------------------------- 7. Requests count past 50

class TestRequestsCountPastTheList(unittest.TestCase):
    """GET /api/requests lists the newest 50; the button counted only those,
    while the Inbox counts every failed request. The response now says how
    many older requests it left out and how many of them need you, and
    requests.js adds them to the count."""

    def test_route_counts_older_requests(self):
        from types import SimpleNamespace
        from unittest import mock
        from pmtool import assistant, db, requests_store
        from pmtool.routes import requests as route
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        env = mock.patch.dict(os.environ, {"PM_HOME": tmp, "PM_DB": os.path.join(tmp, "pm.db")})
        env.start()
        self.addCleanup(env.stop)
        conn = db.connect(os.path.join(tmp, "pm.db"))
        self.addCleanup(conn.close)
        db.upsert_project(conn, "demo")
        for i in range(55):
            r = requests_store.add_request(conn, "demo", "Please look at the export number %d" % i)
            if i < 4:  # the oldest four failed: past the newest 50
                assistant._fail(conn, "demo", r["id"], "exit", "it stopped")
        req = SimpleNamespace(conn=conn, query={"project": "demo"}, params={},
                              server=SimpleNamespace(repo_hint=None, db_path=os.path.join(tmp, "pm.db")))
        out = route.list_requests(req)
        self.assertEqual(len(out["requests"]), 50)
        self.assertEqual(out["older"], {"count": 5, "need_you": 4})

    def test_button_adds_them(self):
        js = read("requests.js")
        self.assertIn("var n = rows.filter(attention).length + older.need_you,", js)
        self.assertIn('" not listed"', js)


# ------------------------------------- 4. flaky test_serve_stale (both tests)

from tests.test_serve_ensure import EnsureTestCase  # noqa: E402


class TestBusyServerIsNotForgotten(EnsureTestCase):
    """test_serve_stale's restart and --status tests failed once each under
    load: the recorded server missed the 1 s health check, running_server()
    took it for dead and removed its state, so `pm serve --ensure` started
    a second server on the default port (8766: 8765 was taken) and --status
    said not running. A recorded pid that is still a `pm serve` now gets a
    second, longer check."""

    def test_one_missed_check_keeps_the_server(self):
        from unittest import mock
        from pmtool import server
        first = self.ensure()
        orig, calls = server._healthy, []

        def busy(host, port, timeout=None):
            calls.append(timeout)
            return False if len(calls) == 1 else orig(host, port, timeout)
        with mock.patch.object(server, "_healthy", busy):
            st = self.j("serve", "--status")
        # --status makes the short check only (board-leftovers-6): the
        # server is reported as not answering, and its record is kept.
        self.assertEqual((st["running"], st["answering"], st["pid"]), (True, False, first["pid"]))
        self.assertEqual(calls, [None])
        self.assertTrue(os.path.exists(self.state_file))
        calls.clear()
        with mock.patch.object(server, "_healthy", busy), \
                mock.patch.object(server, "code_fingerprint", return_value="0" * 12):
            out = self.ensure(port=first["port"])
        self.assertEqual((out["restarted"], out["url"]), (True, first["url"]))


# ------------------------------------------- 2b. peek: a finished run's 0s

@unittest.skipUnless(NODE, "node is not installed")
class TestPeekZeroSeconds(unittest.TestCase):
    def test_zero_says_nothing(self):
        run = ('import { latestRun } from "./c.mjs";\n'
               'const f = (s) => latestRun([{ run: 1, started: "2026-11-27T01:00:00Z",'
               ' finished: "2026-11-27T01:00:00Z", outcome: "done", seconds: s }], Date.now()).elapsed;\n'
               'console.log(JSON.stringify([f(0), f(null), f(45)]));\n')
        out = run_node({"c.mjs": read("peek-content.js"), "run.mjs": run}, "run.mjs")
        self.assertEqual(out, ["", "", "45s"])


# ------------------------------------------------ 2. plugins: reserved keys

from tests.test_plugin_cli import PluginCLITestCase  # noqa: E402
from tests.test_plugin_support import make_plugin  # noqa: E402


class TestReservedKeys(unittest.TestCase):
    """The board's own keys, derived from static/shortcuts/*.html."""

    def test_derived_from_the_shortcuts_dialog(self):
        from pmtool.plugins import keys
        r = keys.reserved_keys()
        plain = {x["key"]: x["where"] for x in r["keys"]}
        self.assertEqual(plain["i"], ["On a card", "Needs you list"])  # pin the peek
        for k in "12345gcfstux":
            self.assertIn(k, plain)
        for k in "zbyw":  # Ctrl/Cmd+Z and +B are not plain keys; Y, W are free
            self.assertNotIn(k, plain)
        self.assertEqual([x["key"] for x in r["go_keys"]], ["i", "k", "n", "r", "s", "t"])  # k: kb-board-page, r: roadmap-view

    def test_a_new_shortcut_file_counts(self):
        import tempfile as tf
        from pmtool.plugins import keys
        d = tf.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        os.makedirs(os.path.join(d, "shortcuts"))
        with open(os.path.join(d, "shortcuts", "900-x.html"), "w") as f:
            f.write('<!-- section order="10" title="Anywhere" -->\n'
                    "<dt><kbd>Q</kbd></dt><dd>Quit</dd>\n"
                    "<dt><kbd>Shift</kbd> + <kbd>W</kbd></dt><dd>Not plain</dd>\n"
                    "<dt><kbd>G</kbd> then <kbd>Q</kbd></dt><dd>Go to Q</dd>\n")
        r = keys.reserved_keys(d)
        self.assertEqual(r, {"keys": [{"key": "g", "where": ["Anywhere"]}, {"key": "q", "where": ["Anywhere"]}],
                             "go_keys": [{"key": "q", "what": "Go to Q"}]})

    def test_manifest_validates_keys(self):
        from pmtool.plugins import manifest
        errors, warnings = [], []
        manifest._check_provides({"keys": ["y", "g y", "Y", "ctrl+k", "y"]}, "/nowhere", errors, warnings)
        self.assertEqual(len([e for e in errors if "is not a lower-case letter" in e]), 2, errors)
        self.assertIn("provides.keys has duplicates", errors)

    def test_api_and_board_wiring(self):
        js = read("plugins.js")
        self.assertIn("if (data && data.reserved_keys) reserved = data.reserved_keys;", js)
        self.assertIn("reservedKeys: function ()", js)
        self.assertIn("goKey: function (s)", js)
        hello = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                  "examples", "plugins", "hello", "static", "hello.js")).read()
        self.assertIn('board.shortcut({ key: "y"', hello)
        self.assertIn('board.goKey({ key: "y"', hello)


class TestDoctorReportsKeyClash(PluginCLITestCase):
    def test_declared_and_found_keys(self):
        make_plugin(self.user, "peeky", None,
                    provides={"static": ["p.js"], "keys": ["y", "g n"]},
                    files={"static/p.js": 'export function mount(board) {\n'
                                          '  board.shortcut({ key: "i", title: "Mine", run: function () {} });\n}\n'})
        self.pmj("enable", "peeky")
        data = self.pmj("doctor", rc=1)
        clash = [p["message"] for p in data["problems"] if p["kind"] == "key_clash"]
        self.assertEqual(len(clash), 2, data["problems"])
        self.assertIn("G then N is the board's (Open Insights", clash[0])
        self.assertIn("key I is the board's (On a card, Needs you list)", clash[1])
        rc, out, _ = self.pm("doctor")
        self.assertIn("problem: peeky (user): key_clash: key I is the board's", out)

    def test_the_example_has_no_clash(self):
        src = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "examples", "plugins", "hello")
        from pmtool.plugins import keys, manifest
        m = manifest.load(src)
        self.assertEqual(keys.plugin_keys(m, src), {"y", "g y"})
        self.assertEqual(keys.clashes(m, src), [])


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestHelloKeysInChrome(unittest.TestCase):
    """The example plugin's Y and G then Y on a real board."""

    @classmethod
    def setUpClass(cls):
        from unittest import mock
        from pmtool.plugins import kernel as kernel_mod
        home = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, home, True)
        env = {k: v for k, v in os.environ.items() if k != "PM_NO_PLUGINS"}
        env["PM_HOME"] = home
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        cls.addClassCleanup(patch.stop)
        kernel_mod.reset()
        cls.addClassCleanup(kernel_mod.reset)
        root = os.path.join(home, "plugins", "hello")
        shutil.copytree(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                     "examples", "plugins", "hello"), root,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))

        def prepare(conn):
            from pmtool.plugins import manifest as manifest_mod, state as state_mod
            # The server's plugin kernel reads the enable records from PM_DB.
            os.environ["PM_DB"] = conn.execute("PRAGMA database_list").fetchone()[2]
            state_mod.enable(conn, manifest_mod.load(root, "user"))
        cls.b = Browser(cls, n_tasks=10, prepare=prepare)

    def test_keys(self):
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo")
        b.wait("!!document.getElementById('plugin-keys') && !document.getElementById('plugin-keys').hidden", 10)
        self.assertIn("Say hello (plugin hello)", b.js("document.getElementById('plugin-keys').textContent"))
        b.js("window.alert = function (m) { window.__said = (window.__said || 0) + 1; }")
        b.js("document.activeElement && document.activeElement.blur()")
        b.key("y")
        b.wait("window.__said === 1")
        b.key("g")
        self.assertIn("Y Hello", b.js("document.querySelector('.go-hint').textContent"))
        b.key("y")
        b.wait("window.__said === 2")
        reserved = b.js("fetch('/api/plugins').then(r => r.json()).then(d => d.reserved_keys.keys.map(k => k.key).join(''))")
        self.assertIn("i", reserved)


# ------------------------------------------- 6. README: Settings' sections

class TestReadmeSettingsSections(unittest.TestCase):
    def test_count_and_list_match_the_board(self):
        import glob
        static = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pmtool", "static")
        titles = set()
        for path in glob.glob(os.path.join(static, "*.js")):
            with open(path, encoding="utf-8") as f:
                titles.update(re.findall(r'settingsSection\(\{ id: "[a-z-]+", title: "([^"]+)"', f.read()))
        root = os.path.join(os.path.dirname(static), "..")
        readme = open(os.path.join(root, "README_AGENTS.md"), encoding="utf-8").read()
        words = {4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight"}
        phrase = "has %s sections, each also at `/settings/<section>`" % words[len(titles)]
        self.assertIn(phrase, readme)
        # README.md's short Settings line, when it has one, says the same.
        short = open(os.path.join(root, "README.md"), encoding="utf-8").read()
        if "sections, each also at" in short:
            self.assertIn(phrase, short)
        part = readme.split("### Settings", 1)[1].split("\n### ", 1)[0]
        for t in titles:
            self.assertIn("- **%s:**" % t, part)


# ------------------------------------------- 5. Insights: "(no label)" worst

@unittest.skipUnless(NODE, "node is not installed")
class TestMostReworkNamesARealGroup(unittest.TestCase):
    def test_no_group_is_never_named(self):
        def g(key, rate, n=4):
            return {"key": key, "done": n, "rework_rate": rate, "rework_tasks": int(rate * n)}
        groups = [g("(no label)", 0.75), g("ui", 0.5), g("api", 0.25)]
        run = ('import { groupFinding } from "./g.mjs";\n'
               "const G = %s;\n"
               'console.log(JSON.stringify([groupFinding(G, "label"), groupFinding([G[0]], "label"),'
               ' groupFinding([{key: "(supervisor)", done: 4, rework_rate: 0.5, rework_tasks: 2}], "squad")]));\n'
               % json.dumps(groups))
        out = run_node({"g.mjs": read("insights-geom.js"), "run.mjs": run}, "run.mjs")
        self.assertEqual(out[0], "Most rework: ui, 50% (2 of 4 done tasks).")
        self.assertEqual(out[1], "Only tasks without a label have 3 or more done tasks.")
        self.assertTrue(out[2].startswith("Most rework: (supervisor)"), out[2])


# ------------------------------------- 3. Insights: range and grouping kept

@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestInsightsPrefsInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=30)

    def test_kept_across_a_reload(self):
        b = self.b
        b.size(1440, 900)
        b.open("/insights?project=demo")
        b.wait("!!document.querySelector('.ins-range [data-range=\"3\"]')")
        b.js("document.querySelector('.ins-range [data-range=\"3\"]').click()")
        b.wait("!!document.querySelector('.ins-by [data-by=\"priority\"]')", 8)
        b.js("document.querySelector('.ins-by [data-by=\"priority\"]').click()")
        b.wait("fetch('/api/prefs').then(r => r.json()).then(d => JSON.stringify(d))"
               ".then(t => t.indexOf('\"by\": \"priority\"') >= 0 || t.indexOf('\"by\":\"priority\"') >= 0)", 5)
        b.open("/insights?project=demo")
        b.wait("!!document.querySelector('.ins-by [data-by=\"priority\"]')", 8)
        pressed = b.js("[...document.querySelectorAll('[aria-pressed=\"true\"]')]"
                       ".map(n => n.dataset.range || n.dataset.by).filter(Boolean).join(',')")
        self.assertEqual(pressed, "3,priority")
        b.shot("insights-prefs")


class TestInsightsUsesPrefs(unittest.TestCase):
    def test_source(self):
        js = read("insights.js")
        self.assertIn('var PREF = "board.insights";', js)
        self.assertNotRegex(js, r"localStorage|sessionStorage")


# ------------------------------------------- 4. Insights: cycle-time axis

@unittest.skipUnless(NODE, "node is not installed")
class TestCycleTimeAxis(unittest.TestCase):
    """One very slow task squashed every box (the axis went to the slowest
    task). The axis now stops at the highest upper fence and the outlier is
    an arrow with its time."""

    def test_top(self):
        H = 3600
        box = {"n": 8, "min": 600, "q1": H, "median": 1.5 * H, "q3": 2 * H, "max": 3 * H}
        wild = dict(box, max=200 * H)
        run = ('import { cycleTop } from "./g.mjs";\n'
               "console.log(JSON.stringify([cycleTop(%s), cycleTop(%s), cycleTop(%s), cycleTop([])]));\n"
               % (json.dumps([box, box]), json.dumps([box, wild]),
                  json.dumps([box, {"n": 2, "min": H, "median": 2 * H, "max": 100 * H}])))
        out = run_node({"g.mjs": read("insights-geom.js"), "run.mjs": run}, "run.mjs")
        self.assertEqual(out[0], 3 * H)        # nothing far out: the slowest task
        self.assertEqual(out[1], 3.5 * H)      # q3 + 1.5 * (q3 - q1)
        self.assertEqual(out[2], 3 * H)        # dots: their median counts, the box's max
        self.assertEqual(out[3], 60)

    def test_wiring(self):
        # The arrows and their labels moved to insights-over.js
        # (leftovers-s15-fix-round: laid out together at phone width).
        self.assertIn('drawOver(overs, w - LEFT, svg);', read("insights-charts.js"))
        self.assertIn('class: "over-val"', read("insights-over.js"))
        self.assertIn(".ins-svg .over-val", board_files.css())


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestCycleTimeOutlierInChrome(unittest.TestCase):
    """The real cycleFigure() on the board page, with five sprints of which
    one has a 9-day task among 1-3 hour ones."""

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=10)

    def test_arrow(self):
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo")
        H = 3600
        sprints = [{"name": "S%d" % i, "cycle": {"n": 8, "min": 600, "q1": H, "median": 1.5 * H,
                                                  "q3": 2 * H + i * 600, "max": 3 * H}} for i in range(5)]
        sprints[2]["cycle"]["max"] = 9 * 24 * H
        sprints.append({"name": "S5", "cycle": {"n": 2, "min": H, "median": 2 * H, "max": 5 * 24 * H}})
        out = b.js("import('/insights-charts.js').then(m => { const svg = m.cycleFigure(%s)(640);"
                   " svg.id = 'cycle-test'; const box = document.createElement('div');"
                   " box.className = 'ins-panel'; box.style.cssText = 'position:fixed;top:60px;left:20px;"
                   "z-index:99;background:var(--card);padding:8px';"
                   " box.append(svg); document.body.append(box);"
                   " return [...svg.querySelectorAll('.over-val')].map(t => t.textContent).join(','); })"
                   % json.dumps(sprints))
        self.assertEqual(out, "9d,5d")  # durShort says days from 48 h (board-leftovers-6)
        b.shot("insights-cycle-axis")
        # The boxes use the height (the plot is 14-168 px; with the axis at
        # 216h the boxes' tops were at 166).
        tops = b.js("Math.min(...[...document.querySelectorAll('#cycle-test .box')].map(r => +r.getAttribute('y')))")
        self.assertLess(tops, 110)

# ------------------------------- 7. milestones: put a sprint in one, on the board

class TestSprintMilestoneRoute(unittest.TestCase):
    def setUp(self):
        from types import SimpleNamespace
        from pmtool import db, milestones
        self.conn = db.connect(":memory:")
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "demo")
        db.add_sprint(self.conn, "demo", "First steps")
        db.add_sprint(self.conn, "demo", "Second steps")
        milestones.add_milestone(self.conn, "demo", "Launch")
        milestones.add_milestone(self.conn, "demo", "Polish")
        self.req = lambda body: SimpleNamespace(conn=self.conn, params={"project": "demo"}, query={}, body=body)

    def call(self, body):
        from pmtool.routes import milestones as route
        return route.set_sprint_milestone(self.req(body))

    def test_put_move_and_take_out(self):
        from pmtool.routes import HTTPError
        out = self.call({"sprint": "First steps", "milestone": "Launch"})
        self.assertEqual((out["sprint"], out["milestone"]), ("First steps", "Launch"))
        by = {m["name"]: [s["name"] for s in m["sprints"]] for m in out["milestones"]}
        self.assertEqual(by, {"Launch": ["First steps"], "Polish": []})
        out = self.call({"sprint": "First steps", "milestone": "Polish"})
        by = {m["name"]: [s["name"] for s in m["sprints"]] for m in out["milestones"]}
        self.assertEqual(by, {"Launch": [], "Polish": ["First steps"]})
        out = self.call({"sprint": "First steps", "milestone": ""})
        self.assertIsNone(out["milestone"])
        kinds = [e["kind"] for e in __import__("pmtool.db", fromlist=["db"]).list_events(self.conn, "demo", limit=20)]
        self.assertEqual(kinds.count("sprint_milestone"), 3)
        with self.assertRaises(HTTPError) as c:
            self.call({"sprint": "Nope", "milestone": "Launch"})
        self.assertEqual((c.exception.status, c.exception.field), (404, "sprint"))
        with self.assertRaises(HTTPError) as c:
            self.call({"sprint": "First steps", "milestone": "Nope"})
        self.assertEqual((c.exception.status, c.exception.field), (404, "milestone"))
        with self.assertRaises(HTTPError) as c:
            self.call({"sprint": "First steps", "milestone": "Launch", "extra": 1})
        self.assertEqual(c.exception.status, 400)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestMilestoneSprintsInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        def prepare(conn):
            from pmtool import milestones
            milestones.add_milestone(conn, "demo", "Launch")
        cls.b = Browser(cls, n_tasks=10, prepare=prepare)

    def test_add_then_remove(self):
        b = self.b
        for w in (1440, 390):
            b.size(w, 900)
            b.open("/settings/milestones?project=demo")
            b.wait("!!document.querySelector('.ms-add-sprint select')", 8)
            b.js("(() => { const s = document.querySelector('.ms-add-sprint select');"
                 " s.value = [...s.options].find(o => o.value === 'Board polish').value; })()")
            b.js("document.querySelector('.ms-add-sprint button').click()")
            b.wait("[...document.querySelectorAll('.ms-sprint')].some(n => n.textContent.indexOf('Board polish') === 0)", 8)
            self.assertTrue(b.js("document.activeElement && document.activeElement.closest('.ms-row') !== null"))
            self.assertLessEqual(b.js("document.documentElement.scrollWidth"), w)
            b.shot("milestone-sprints-%d" % w)
            b.js("document.querySelector('.ms-sprint-remove').click()")
            b.wait("!document.querySelector('.ms-sprint')", 8)


# ------------------------------- tablet header 1: Project and Squad comboboxes

class TestHeaderPickersAreComboboxes(unittest.TestCase):
    def test_wiring(self):
        js = read("project-picker.js")
        self.assertIn('["project", "project-filter-name", "project", "projects"]', js)
        self.assertIn('["squad", "squad-filter-name", "squad", "squads"]', js)
        self.assertEqual(board_files.features()["project-picker"][:2], ("project-picker.js", 452))


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestProjectComboboxInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.test_header_tablet_widths import prepare
        cls.b = Browser(cls, n_tasks=10, prepare=prepare)

    def test_pick_by_typing(self):
        from tests.test_header_tablet_widths import LONG_PROJECT, LONG_SQUAD
        b = self.b
        for w, touch in ((1440, False), (1100, True), (768, False)):
            with self.subTest(width=w, touch=touch):
                b.size(w, 900, touch=touch)
                b.open("/squad/%s?project=%s" % (LONG_SQUAD, LONG_PROJECT))
                if w < 1024:
                    b.js("document.getElementById('filters-toggle').click(), 1")
                box = b.wait("(() => { const i = document.getElementById('project-combo');"
                             " return i && i.offsetParent ? i.title : ''; })()")
                self.assertEqual(box, LONG_PROJECT)
                self.assertEqual(b.js("document.getElementById('squad-combo').title"), LONG_SQUAD)
                over = b.js("(() => { const i = document.getElementById('project-combo');"
                            " return i.scrollWidth > i.clientWidth; })()")
                ellipsis = b.js("getComputedStyle(document.getElementById('project-combo')).textOverflow")
                if over:
                    self.assertEqual(ellipsis, "ellipsis")
                self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"))
                b.shot("project-combobox-%d" % w)
        # Type to filter, Enter picks: the board switches project (board.js
        # reads the hidden select's change event).
        b.size(1440, 900)
        b.open("/?project=" + LONG_PROJECT)
        b.js("document.getElementById('project-combo').focus(), 1")
        for ch in "dem":
            b.key(ch)
        b.key("Enter")
        b.wait("document.getElementById('project').value === 'demo' && location.search.indexOf('project=demo') >= 0")
        self.assertEqual(b.js("document.getElementById('project-combo').value"), "demo")


# ------------------------------- tablet header 2: focus order in the disclosure

@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestDisclosureFocusOrderInChrome(unittest.TestCase):
    """In the open Filters disclosure Tab goes Needs you, Filters, then the
    pickers (shown in the band under the row), not pickers first."""

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=10)

    def test_order(self):
        b = self.b
        for w, touch in ((900, False), (700, True), (390, False)):
            with self.subTest(width=w):
                b.size(w, 900, touch=touch)
                b.open("/?project=demo")
                b.js("document.getElementById('filters-toggle').click(), 1")
                b.wait("document.getElementById('filters-toggle').getAttribute('aria-expanded') === 'true'")
                # Back from Needs you: Filters comes right before the pickers.
                b.js("document.getElementById('filters-toggle').focus(), 1")
                b.key("Tab")
                # Below 768 px the folded page links lead the band, before
                # the pickers (board-leftovers-6).
                self.assertEqual(b.js("document.activeElement.id"), "project-combo" if w >= 768 else "inbox-open")
                before = b.js("(() => { const all = [...document.querySelectorAll('header.top .bar *')];"
                              " return all.indexOf(document.getElementById('project')) < all.indexOf(document.getElementById('needs')); })()")
                self.assertFalse(before)
                b.shot("filters-focus-%d" % w)
        # From 1024 px the pickers are back in the row, before Needs you.
        b.size(1280, 900)
        b.open("/?project=demo")
        self.assertTrue(b.js("(() => { const all = [...document.querySelectorAll('header.top .bar *')];"
                             " return all.indexOf(document.getElementById('project')) < all.indexOf(document.getElementById('needs')); })()"))
        # Resizing across the seam moves them without a reload.
        b.size(900, 900)
        b.wait("(() => { const all = [...document.querySelectorAll('header.top .bar *')];"
               " return all.indexOf(document.getElementById('project')) > all.indexOf(document.getElementById('filters-toggle')); })()")


# ------------------------------- tablet header 3: the search row at 641-1023

ROW_LINES = """(() => { const r = document.getElementById('filter-row');
  const kids = [...r.children].filter(n => n.offsetParent && n.getBoundingClientRect().width > 2);
  const lines = [];
  kids.forEach(n => { const b = n.getBoundingClientRect(), c = (b.top + b.bottom) / 2;
    let l = lines.find(x => Math.abs(x.c - c) < 14); if (!l) lines.push(l = { c: c, ids: [] }); l.ids.push(n.id || n.className); });
  lines.sort((a, b) => a.c - b.c);
  return { lines: lines.map(l => l.ids), overflow: document.documentElement.scrollWidth > innerWidth }; })()"""


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestSearchRowInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=10)

    def test_lines(self):
        b = self.b
        for touch, w, two in ((False, 641, True), (False, 700, True), (False, 767, True), (False, 839, True),
                              (False, 840, False), (False, 1023, False),
                              (True, 641, True), (True, 768, True), (True, 899, True), (True, 900, False),
                              (True, 1023, False)):
            with self.subTest(touch=touch, width=w):
                b.size(w, 800, touch=touch)
                b.open("/?project=demo")
                got = b.js(ROW_LINES)
                self.assertFalse(got["overflow"])
                if two:
                    self.assertEqual(got["lines"][0], ["views-ctl", "filter-q"], got)
                    self.assertEqual(len(got["lines"]), 2, got)
                    self.assertEqual(got["lines"][1][-1], "display-btn", got)
                else:
                    self.assertEqual(len(got["lines"]), 1, got)
                if w in (641, 767):
                    b.shot("search-row-%s-%d" % ("touch" if touch else "mouse", w))


# ------------------------------- tablet header 5: the rail at the first paint

class TestRailClassBeforeModules(unittest.TestCase):
    """test_board_prefs.TestTwoBrowsersInChrome's first-paint check failed
    once under load: the board's modules (one module graph after the body)
    can arrive after the first paint, so activity-rail.js set the cached
    "rail hidden" class too late. theme.js, the classic script in <head>,
    now applies it from the same local copy of the prefs."""

    def test_source(self):
        js = read("theme.js")
        self.assertIn('var RAIL = "board.activity-rail", g = cachedGlobal();', js)
        self.assertIn('root.classList.add("activity-rail-hidden")', js)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestRailAtFirstPaintInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        def prepare(conn):
            from pmtool import prefs
            prefs.set_pref(conn, "global", "board.activity-rail", False)
        cls.b = Browser(cls, n_tasks=10, prepare=prepare)

    def test_slow_modules(self):
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo")  # fills the local copy of the prefs
        b.wait("document.documentElement.classList.contains('activity-rail-hidden')")
        # Modules that come late (a loaded machine): 1.5 s for /app.js.
        b.cdp.call("Fetch.enable", patterns=[{"urlPattern": "*/app.js*", "requestStage": "Request"}])
        b.cdp.call("Page.addScriptToEvaluateOnNewDocument", source=(
            "window.__railAtPaint = null; new PerformanceObserver((l) => { if (window.__railAtPaint === null)"
            " window.__railAtPaint = document.documentElement.classList.contains('activity-rail-hidden'); })"
            ".observe({ type: 'paint', buffered: true });"))
        cdp, paused = b.cdp, None
        try:
            # Navigate by hand to see the Fetch.requestPaused event (CDP.call
            # drops events).
            cdp.next_id += 1
            cdp.ws.send_text(json.dumps({"id": cdp.next_id, "method": "Page.navigate",
                                         "params": {"url": b.url.rstrip("/") + "/?project=demo"}}))
            end = time.monotonic() + 15
            while paused is None and time.monotonic() < end:
                msg = json.loads(cdp.ws.recv_text())
                if msg.get("method") == "Fetch.requestPaused":
                    paused = msg["params"]
            self.assertIsNotNone(paused, "app.js was never requested")
            # The page paints while its modules are held back.
            b.wait("window.__railAtPaint !== null && window.__railAtPaint !== undefined", 5)
            painted = b.js("window.__railAtPaint")
            self.assertTrue(b.js("!window.pmBoardModulesRan && !document.getElementById('board').children.length"))
        finally:
            if paused:
                cdp.call("Fetch.continueRequest", requestId=paused["requestId"])
            cdp.call("Fetch.disable")
        self.assertIs(painted, True)
        b.wait("document.getElementById('board').children.length > 0", 10)


# ------------------------------- tablet header 4: Chrome's default window

class TestChromeHasAnExplicitWindow(unittest.TestCase):
    """Headless Chrome's own default (~756 px) is inside the 641-1023 px
    fold; scripts/board_shots.py's Chrome now starts at 1280 x 800, so a
    check that never sizes the page sees the header pickers."""

    def test_flag(self):
        src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "scripts", "board_shots.py"), encoding="utf-8").read()
        self.assertIn('"--window-size=1280,800"', src)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestChromeDefaultWindowInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=10)

    def test_unsized_page_is_wide(self):
        b = self.b  # no b.size(): what a check that forgot it gets
        b.open("/?project=demo")
        self.assertEqual(b.js("innerWidth"), 1280)
        self.assertTrue(b.js("!!document.getElementById('project-combo').offsetParent"))


if __name__ == "__main__":
    unittest.main()
