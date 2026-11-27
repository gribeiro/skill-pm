"""Board fixes from QA's pass over Sprint 12 (board-fixes-s12), one class
per bug; see changes/board-fixes-s12.md. Static and node checks always run;
the Chrome checks need PM_BROWSER_TESTS=1 (and Chrome), and every one sets
its window size first."""
import json
import time
import unittest

from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser
from tests.test_board_leftovers_5 import NODE, run_node

read = board_files.read


# ------------------------------------- Sprint pickers grouped by milestone

PICKER_CORE = """
export function feature() {}
export function el(tag, cls, text) { return { tag, cls, text }; }
export var $ = () => null, ALL = "", NO_SPRINT = "none", SPRINT_PREFIX = "s:";
"""

PICKER_RUN = r"""
const P = await import("./sprint-picker.mjs");
const MS = { Now: { name: "Launch", rank: 1, closed: false }, Old: { name: "Launch", rank: 1, closed: false },
             Beta1: { name: "Beta", rank: 0, closed: false }, Gone: { name: "Done one", rank: 2, closed: true } };
const pin = ["", "none"];
const rows = (list) => list.map(([v, t]) => Object.assign({ value: v, label: t }, P.describeSprint(v, t, "s:", pin)));
const LIST = [["", "All sprints"], ["s:Now", "Now (active)"], ["s:Beta1", "Beta1"], ["s:Loose", "Loose"],
              ["s:Old", "Old (closed)"], ["s:Gone", "Gone (closed)"], ["none", "No sprint"]];
const show = (rs) => rs.map((r) => [r.label, r.group || "", r.status || "", r.groupLabel || ""]);
const out = {};
out.plain = show(P.groupByMilestone(rows(LIST)));
P.sprintMilestone((n) => MS[n] || null);
out.grouped = show(P.groupByMilestone(rows(LIST)));
out.search = rows(LIST)[2].search;
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node is not installed")
class TestPickerGroupsInNode(unittest.TestCase):
    """groupByMilestone(): milestones in their order, then No milestone;
    statuses kept; pinned rows stay put; no milestones: as before."""

    def test_groups(self):
        src = read("sprint-picker.js").replace('from "/core.js"', 'from "./core.mjs"') \
            .replace('import { selectCombobox } from "/combobox.js";', "var selectCombobox = null;")
        out = run_node({"sprint-picker.mjs": src, "core.mjs": PICKER_CORE, "run.mjs": PICKER_RUN}, "run.mjs")
        self.assertEqual(out["plain"], [
            ["All sprints", "", "", ""], ["Now", "Active", "Active", ""], ["Beta1", "Planned", "Planned", ""],
            ["Loose", "Planned", "Planned", ""], ["Old", "Closed", "Closed", ""], ["Gone", "Closed", "Closed", ""],
            ["No sprint", "", "", ""]])
        self.assertEqual(out["grouped"], [
            ["All sprints", "", "", ""],
            ["Beta1", "Beta", "Planned", "Milestone Beta"],
            ["Now", "Launch", "Active", "Milestone Launch"],
            ["Old", "Launch", "Closed", "Milestone Launch"],
            ["Gone", "Done one (closed)", "Closed", "Milestone Done one (closed)"],
            ["Loose", "No milestone", "Planned", "No milestone"],
            ["No sprint", "", "", ""]])
        self.assertEqual(out["search"], "Beta1\nBeta")


def prepare_milestones(conn):
    from pmtool import db, milestones as ms
    db.add_sprint(conn, "demo", "Loose", goal="Loose work")
    ms.add_milestone(conn, "demo", "Pages beta", writer="user")
    ms.add_milestone(conn, "demo", "Q1 platform", writer="user")
    ms.set_sprint_milestone(conn, "demo", "Later", "Q1 platform")
    ms.set_sprint_milestone(conn, "demo", "Board polish", "Pages beta")
    ms.set_sprint_milestone(conn, "demo", "Foundations", "Pages beta")


PICKER = r"""((id) => { const i = document.getElementById(id);
  const list = document.getElementById(i.getAttribute('aria-controls'));
  return {groups: [...list.querySelectorAll('[role=group]')].map(g => [g.querySelector('.combo-head').textContent,
            g.getAttribute('aria-label') || document.getElementById(g.getAttribute('aria-labelledby')).textContent,
            [...g.querySelectorAll('[role=option]')].map(o => o.querySelector('.combo-label').textContent + ' ' +
              o.querySelector('.combo-status').textContent)]),
          loose: [...list.children].filter(n => n.getAttribute('role') === 'option').map(o => o.textContent),
          headsAreOptions: [...list.querySelectorAll('.combo-head')].some(h => h.getAttribute('role') === 'option' ||
            h.closest('[role=option]')),
          details: list.querySelectorAll('.combo-detail').length}; })"""


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestPickerGroupsInChrome(unittest.TestCase):
    """The three Sprint pickers group by milestone in Chrome."""

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=10, prepare=prepare_milestones)

    def open_picker(self, combo):
        b = self.b
        b.js("document.getElementById(%s).scrollIntoView({block: 'center'}), 1" % json.dumps(combo))
        b.click(*b.center("#" + combo))
        b.wait("document.getElementById(%s).getAttribute('aria-expanded') === 'true'" % json.dumps(combo))
        time.sleep(0.2)
        return b.js(PICKER + "(%s)" % json.dumps(combo))

    def close_picker(self):
        self.b.key("Escape")

    def test_grouped_with_status_and_show_closed(self):
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo")
        b.wait("!!document.getElementById('sprint-combo')")
        b.wait("document.getElementById('sprint').options.length > 2")
        time.sleep(0.5)  # milestones load
        p = self.open_picker("sprint-combo")
        b.shot("picker-grouped-1440")
        self.close_picker()
        self.assertEqual(p["groups"], [
            ["Pages beta", "Milestone Pages beta", ["Board polish Active"]],
            ["Q1 platform", "Milestone Q1 platform", ["Later Planned"]],
            ["No milestone", "No milestone", ["Loose Planned"]]])
        self.assertEqual(p["loose"], ["All sprints", "No sprint"])
        self.assertFalse(p["headsAreOptions"])
        self.assertEqual(p["details"], 0)
        # Typing filters across the groups, by sprint or milestone name.
        self.open_picker("sprint-combo")
        b.js("document.getElementById('sprint-combo').select(), 1")
        for ch in "q1 pl":
            b.cdp.call("Input.insertText", text=ch)
        time.sleep(0.3)
        p = b.js(PICKER + "('sprint-combo')")
        self.assertEqual([g[0] for g in p["groups"]], ["Q1 platform"])
        self.close_picker()
        self.close_picker()
        # Show closed: Foundations under its milestone, marked Closed.
        b.js("import('/closed.js').then(m => m.setShowClosed(true)), 1")
        b.wait("[...document.getElementById('sprint').options].some(o => o.value === 's:Foundations')")
        p = self.open_picker("sprint-combo")
        self.close_picker()
        self.assertEqual(p["groups"][0], ["Pages beta", "Milestone Pages beta", ["Board polish Active", "Foundations Closed"]])
        b.js("import('/closed.js').then(m => m.setShowClosed(false)), 1")
        # The task sheet's and New task's pickers too.
        for combo, opener in (("detail-sprint-combo", "document.querySelector('.card-title').click()"),
                              ("create-sprint-combo", "document.querySelector('.lane-add').click()")):
            with self.subTest(picker=combo):
                b.js("document.querySelectorAll('dialog[open]').forEach(d => d.close()), 1")
                b.js(opener + ", 1")
                b.wait("!!document.getElementById(%s) && !!document.getElementById(%s).offsetParent"
                       % (json.dumps(combo), json.dumps(combo)))
                p = self.open_picker(combo)
                self.close_picker()
                self.assertEqual([g[0] for g in p["groups"]], ["Pages beta", "Q1 platform", "No milestone"])
                self.assertEqual(p["groups"][0][2], ["Board polish Active"])
        b.js("document.querySelectorAll('dialog[open]').forEach(d => d.close()), 1")

    def test_no_milestones_groups_by_status(self):
        from pmtool import db, milestones as ms
        b = self.b
        conn = db.connect(b.db_path)
        try:
            for n in ("Pages beta", "Q1 platform"):
                ms.remove_milestone(conn, "demo", n)
            try:
                b.size(1440, 900)
                b.open("/?project=demo")
                b.wait("document.getElementById('sprint').options.length > 2")
                time.sleep(0.5)
                p = self.open_picker("sprint-combo")
                self.close_picker()
                self.assertEqual([(g[0], g[2]) for g in p["groups"]],
                                 [("Active", ["Board polish Active"]), ("Planned", ["Later Planned", "Loose Planned"])])
            finally:
                ms.add_milestone(conn, "demo", "Pages beta", writer="user")
                ms.add_milestone(conn, "demo", "Q1 platform", writer="user")
                ms.set_sprint_milestone(conn, "demo", "Later", "Q1 platform")
                ms.set_sprint_milestone(conn, "demo", "Board polish", "Pages beta")
                ms.set_sprint_milestone(conn, "demo", "Foundations", "Pages beta")
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()


# -------------------- phone lane tabs after a page opened by its URL

def hello_browser(cls, n_tasks=10):
    """A Browser on a board with the example plugin "hello" enabled (its
    /hello page), as tests/test_board_leftovers_6.py mounts it."""
    import os
    import shutil
    import tempfile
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
        os.environ["PM_DB"] = conn.execute("PRAGMA database_list").fetchone()[2]
        state_mod.enable(conn, manifest_mod.load(root, "user"))
    return Browser(cls, n_tasks=n_tasks, prepare=prepare)


PAGES = ("/hello", "/inbox", "/insights", "/settings", "/triage", "/squads")
LANE_BAR = """(() => { const b = document.getElementById('lane-bar');
  return {shown: !!(b && !b.hidden && b.offsetParent), current: b && b.querySelector('[aria-current]') ?
          b.querySelector('[aria-current]').dataset.status || b.querySelector('[aria-current]').textContent : null}; })()"""


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestPhoneLaneTabsAfterAPageInChrome(unittest.TestCase):
    """At 390 px (touch), each page opened by its URL, then Board in the
    header: the lane tabs are there, one marked as the lane in view, as
    after a reload."""

    @classmethod
    def setUpClass(cls):
        cls.b = hello_browser(cls)

    def test_board_after_each_page(self):
        b = self.b
        b.size(390, 844, touch=True)
        b.open("/?project=demo")
        b.wait(LANE_BAR + ".shown")
        bad = {}
        for path in PAGES:
            with self.subTest(path=path):
                b.size(390, 844, touch=True)
                b.open(path + "?project=demo")
                time.sleep(0.4)
                self.assertFalse(b.js(LANE_BAR)["shown"], path)
                b.js("document.getElementById('nav-board').click(), 1")
                b.wait("location.pathname === '/'")
                try:
                    b.wait(LANE_BAR + ".shown && " + LANE_BAR + ".current !== null", 3)
                except AssertionError:
                    bad[path] = b.js(LANE_BAR)
                if path == "/hello":
                    b.js("window.scrollTo(0, 0), 1")
                    b.shot("phone-lane-tabs-after-hello-390")
                self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"))
        self.assertEqual(bad, {})


# ------------------------------------ the skip link only where the board is

SKIP = """(() => { const s = document.getElementById('skip-board'), t = document.querySelector(s.getAttribute('href'));
  return {usable: !s.hidden && getComputedStyle(s).display !== 'none', target: !!(t && t.offsetParent)}; })()"""


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestSkipLinkInChrome(unittest.TestCase):
    """"Skip to In progress" leads to the board's lanes, so pages without
    the board (plugin pages, Inbox, Insights, Settings, Triage, Squads)
    hide it, opened by URL or by a link; Board shows it again."""

    @classmethod
    def setUpClass(cls):
        cls.b = hello_browser(cls)

    def test_pages(self):
        b = self.b
        b.size(1440, 900)
        for path in PAGES + ("/settings/milestones",):
            with self.subTest(path=path):
                b.open(path + "?project=demo")
                time.sleep(0.3)
                self.assertEqual(b.js(SKIP)["usable"], False, path)
                # The first Tab stop is not the skip link.
                b.js("document.activeElement && document.activeElement.blur(), 1")
                b.key("Tab")
                self.assertNotEqual(b.js("document.activeElement.id"), "skip-board")
                b.js("document.getElementById('nav-board').click(), 1")
                b.wait("location.pathname === '/'")
                b.wait(SKIP + ".usable")
                self.assertTrue(b.js(SKIP)["target"])
        # Board, then a page by its link: hidden again.
        b.js("document.getElementById('nav-squads').click(), 1")
        b.wait("location.pathname === '/squads'")
        b.wait("!" + SKIP + ".usable")


# ---------------------------- Settings > Models: Escape on the Remove confirm

def prepare_models(conn):
    from pmtool import models
    models.add_model(conn, "local", "openai-compatible", "gpt-x", base_url="http://127.0.0.1:9/v1")
    models.set_key_state(conn, "local", True, "abcd")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestModelRemoveEscapeInChrome(unittest.TestCase):
    """Escape on the "Remove local? ... Keep Remove" row is Keep: the row
    closes, focus is back on Remove, the model stays, and the page stays."""

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=5, prepare=prepare_models)

    def test_escape(self):
        b = self.b
        for w in (1440, 390):
            with self.subTest(width=w):
                b.size(w, 900, touch=w < 641)
                b.open("/settings/models?project=demo")
                b.wait("!!document.querySelector('[data-k=\"remove:local\"]')")
                b.js("document.querySelector('[data-k=\"remove:local\"]').focus(), 1")
                b.key("Enter")
                b.wait("!!document.querySelector('.model-confirm')")
                self.assertEqual(b.js("document.activeElement.dataset.k"), "no:local")
                b.key("Escape")
                b.wait("!document.querySelector('.model-confirm')")
                self.assertEqual(b.js("document.activeElement.dataset.k"), "remove:local")
                self.assertEqual(b.js("location.pathname"), "/settings/models")
                # From the confirming Remove too.
                b.key("Enter")
                b.wait("!!document.querySelector('.model-confirm')")
                b.js("document.querySelector('[data-k=\"yes:local\"]').focus(), 1")
                b.key("Escape")
                b.wait("!document.querySelector('.model-confirm')")
                self.assertEqual(b.js("document.activeElement.dataset.k"), "remove:local")
                self.assertTrue(b.js("!!document.querySelector('[data-k=\"edit:local\"]')"))


# ------------------------------ sprint updates: Tab out closes the popover

POP_STATE = """(() => { const p = document.getElementById('su-pop');
  return {open: !p.hidden, inside: p.contains(document.activeElement), text: document.getElementById('su-text').value}; })()"""


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestUpdatePopoverTabOutInChrome(unittest.TestCase):
    """Tab past Post update leaves the popover (via the browser's own UI):
    it closes and keeps the draft; Tab inside it keeps it open."""

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=10)

    def open_pop(self):
        b = self.b
        b.js("document.getElementById('sprint-update-open').click(), 1")
        b.wait("!document.getElementById('su-pop').hidden")

    def test_tab_out(self):
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo")
        b.wait("!!document.getElementById('sprint-update-open')")
        self.open_pop()
        b.cdp.call("Input.insertText", text="Half a draft")
        b.js("document.querySelector('.su-submit').focus(), 1")
        b.key("Tab", shift=True)  # inside: still open
        self.assertEqual(b.js(POP_STATE), {"open": True, "inside": True, "text": "Half a draft"})
        b.js("document.querySelector('.su-submit').focus(), 1")
        seen = []
        for _ in range(3):
            b.key("Tab")
            seen.append(b.js(POP_STATE))
        # The first Tab may stop on the browser's own UI (the document in
        # headless Chrome); once focus is on the page, the popover is shut.
        self.assertEqual([s for s in seen[1:] if s["open"]], [], seen)
        b.shot("update-pop-tab-out-1440")
        # The draft stays for the next open.
        self.open_pop()
        self.assertEqual(b.js(POP_STATE)["text"], "Half a draft")
        b.key("Escape")
        b.wait("document.getElementById('su-pop').hidden")


# ------------------------------------- a write with the server unreachable

NOT_SAVED = "Couldn't reach the board server. Your change wasn't saved; try again when it's back."


def offline(b, on):
    b.cdp.call("Network.enable")
    b.cdp.call("Network.emulateNetworkConditions", offline=on, latency=0,
               downloadThroughput=-1, uploadThroughput=-1)


class TestUnreachableWording(unittest.TestCase):
    def test_one_place(self):
        js = read("api.js")
        self.assertIn('export var NOT_SAVED = UNREACHABLE + " Your change wasn\'t saved; try again when it\'s back.";', js)
        self.assertIn("return fetch(path, opts).catch(function (e) { throw unreachable(method, e); })", js)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestWriteWhileUnreachableInChrome(unittest.TestCase):
    """With no answer from pm serve, a write says so in plain words (not
    the browser's "Failed to fetch"), not as a field's error, and keeps
    what was typed; once the server answers, the same click works."""

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=5)

    def tearDown(self):
        offline(self.b, False)

    def test_add_milestone(self):
        b = self.b
        b.size(1440, 900)
        b.open("/settings/milestones?project=demo")
        b.wait("!!document.querySelector('.ms-add button.primary')")
        offline(b, True)
        b.js("document.getElementById('ms-add-name').value = 'Written offline', 1")
        b.js("document.querySelector('.ms-add button.primary').click(), 1")
        b.wait("!!document.querySelector('.ms-form-err') && !document.querySelector('.ms-form-err').hidden")
        got = b.js("""(() => ({err: document.querySelector('.ms-form-err').textContent,
            role: document.querySelector('.ms-form-err').getAttribute('role'),
            name: document.getElementById('ms-add-name').value,
            invalid: document.getElementById('ms-add-name').getAttribute('aria-invalid'),
            nameErr: document.getElementById('ms-add-name-err').hidden}))()""")
        self.assertEqual(got, {"err": NOT_SAVED, "role": "alert", "name": "Written offline",
                               "invalid": None, "nameErr": True})
        b.shot("milestone-add-offline-1440")
        offline(b, False)
        b.js("document.querySelector('.ms-add button.primary').click(), 1")
        b.wait("[...document.querySelectorAll('.ms-list .ms-row-name')].some(n => n.textContent === 'Written offline')")
        self.assertTrue(b.js("document.querySelector('.ms-form-err').hidden"))

    def test_new_task(self):
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo")
        b.wait("!!document.querySelector('.lane-add')")
        b.js("document.querySelector('.lane-add').click(), 1")
        b.wait("document.getElementById('create').open")
        b.js("document.getElementById('create-title').value = 'Typed while offline', 1")
        offline(b, True)
        b.js("document.getElementById('create').querySelector('button[type=submit], .primary').click(), 1")
        b.wait("!document.getElementById('create-error').hidden")
        self.assertEqual(b.js("document.getElementById('create-error').textContent"), NOT_SAVED)
        self.assertEqual(b.js("document.getElementById('create-title').value"), "Typed while offline")
        self.assertTrue(b.js("document.getElementById('create').open"))
        b.js("document.getElementById('create').close(), 1")

    def test_a_read_says_unreachable(self):
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo")
        offline(b, True)
        msg = b.js("import('/api.js').then(m => m.api('GET', '/api/projects').then(() => 'ok', e => [e.message, !!e.network, e.status === undefined]))")
        self.assertEqual(msg, ["Couldn't reach the board server.", True, True])


# ------------------------------------------- Insights: one is singular

INS_CORE = """
export function el(tag, cls, text) {
  return { tag, cls, text: text == null ? "" : text, kids: [], append(...a) { this.kids.push(...a); },
           setAttribute() {}, classList: { add() {}, toggle() {} } };
}
export function feature() {}
"""
INS_CHARTS = """
export var PRI = [], CHART_MIN = 3;
export var seen = [];
export function countFigure(rows, value, label) { seen.push(rows.map(label)); return null; }
export function barsFigure() { return null; } export function cycleFigure() { return null; }
export function legend() { return null; } export function numbers() { return null; }
export function panel(o) { return o; } export function rateFigure() { return null; }
export function throughputFigure() { return null; }
"""
INS_RUN = r"""
const V = await import("./insights-view.mjs");
const sub = (d) => V.kpis(d).kids.map((box) => box.kids[2].text);
const T = (o) => Object.assign({ done: 1, tasks: 1, duplicates: 1, cycle: { n: 0 }, first_pass: { ok: 1, n: 1 },
                                 runs: { ok: 1, finished: 1 } }, o);
console.log(JSON.stringify({
  one: sub({ totals: T({}) }),
  many: sub({ totals: T({ tasks: 21, duplicates: 2, first_pass: { ok: 1, n: 4 }, runs: { ok: 3, finished: 5 } }) }),
  count: [V.count(0, "QA bug"), V.count(1, "QA bug"), V.count(2, "QA bug")]
}));
"""


@unittest.skipUnless(NODE, "node is not installed")
class TestInsightsSingular(unittest.TestCase):
    """"of 21 tasks, 1 duplicate left out", "Sprint 2: 1 QA bug, 1 fixed":
    one is singular in every count on the page."""

    def test_kpis(self):
        def fix(src):
            return (src.replace('from "/core.js"', 'from "./core.mjs"')
                    .replace('from "/insights-geom.js"', 'from "./geom.mjs"')
                    .replace('from "/insights-charts.js"', 'from "./charts.mjs"'))
        files = {"insights-view.mjs": fix(read("insights-view.js")), "geom.mjs": fix(read("insights-geom.js")),
                 "core.mjs": INS_CORE, "charts.mjs": INS_CHARTS, "run.mjs": INS_RUN}
        out = run_node(files, "run.mjs")
        self.assertEqual(out["one"][0], "of 1 task, 1 duplicate left out")
        self.assertEqual(out["one"][2:], ["1 of 1 task with a run", "1 of 1 finished run"])
        self.assertEqual(out["many"][0], "of 21 tasks, 2 duplicates left out")
        self.assertEqual(out["many"][2:], ["1 of 4 tasks with a run", "3 of 5 finished runs"])
        self.assertEqual(out["count"], ["0 QA bugs", "1 QA bug", "2 QA bugs"])

    def test_no_bare_plural_after_a_count(self):
        import re
        src = read("insights-view.js")
        # (CHART_MIN, a constant above one, is the exception.)
        self.assertEqual(re.findall(r'(?<!CHART_MIN )\+ " (?:QA bugs|duplicates|finished runs|runs|stops|tasks)\b', src), [])


# ------------------------ the search row holds with a 32-character label

LONG_LABEL = "needs-design-review-from-team-xx"  # 32, the longest a label may be
ROW_ITEMS = """(() => [...document.querySelectorAll('#filter-row > *')]
  .filter(n => n.offsetParent && n.getBoundingClientRect().width > 1)
  .map(n => { const r = n.getBoundingClientRect(); return {id: n.id || n.className.split(' ')[0], top: r.top, right: r.right}; }))()"""


def prepare_long_label(conn):
    slug = conn.execute("SELECT slug FROM tasks WHERE project = 'demo' ORDER BY id LIMIT 1").fetchone()[0]
    conn.execute("UPDATE tasks SET labels = ? WHERE project = 'demo' AND slug = ?", (json.dumps([LONG_LABEL, "ui"]), slug))
    conn.commit()


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestSearchRowLongLabelInChrome(unittest.TestCase):
    """With the longest label, the search row is one line from 840 px (900
    on touch) and two deliberate lines from 641 px, as with short labels:
    the Label select is capped and ends in an ellipsis, its title the whole
    name."""

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=10, prepare=prepare_long_label)

    def lines(self):
        out = []
        for k in sorted(self.b.js(ROW_ITEMS), key=lambda k: k["top"]):
            for line in out:
                if abs(line[0]["top"] - k["top"]) < 12:
                    line.append(k)
                    break
            else:
                out.append([k])
        return [[k["id"] for k in line] for line in out], [k for line in out for k in line]

    def test_sweep(self):
        b = self.b
        bad = {}
        for touch, one_from in ((False, 840), (True, 900)):
            for w in (641, 700, 768, 820, 839, 840, 860, 899, 900, 904, 944, 960, 1016, 1023, 1024, 1280, 1440):
                b.size(w, 900, touch=touch)
                b.open("/?project=demo")
                b.wait("!document.getElementById('filter-label-wrap').hidden")
                lines, items = self.lines()
                want = 1 if w >= one_from else 2
                if len(lines) != want or any(k["right"] > w + 1 for k in items) or \
                        b.js("document.documentElement.scrollWidth > innerWidth"):
                    bad[(w, touch)] = lines
                if w == 904 and not touch:
                    b.shot("search-row-long-label-904")
        self.assertEqual(bad, {})

    def test_picked_label_shows_whole_name_on_hover(self):
        b = self.b
        b.size(904, 900)
        b.open("/?project=demo&label=" + LONG_LABEL)
        b.wait("document.getElementById('filter-label').value === %s" % json.dumps(LONG_LABEL))
        sel = b.js("""(() => { const s = document.getElementById('filter-label');
          return {title: s.title, cut: s.scrollWidth > s.clientWidth || s.getBoundingClientRect().width <= 136.5,
                  ellipsis: getComputedStyle(s).textOverflow}; })()""")
        self.assertEqual(sel, {"title": LONG_LABEL, "cut": True, "ellipsis": "ellipsis"})
        # Any label again: the title follows.
        b.js("(() => { const s = document.getElementById('filter-label'); s.value = '';"
             " s.dispatchEvent(new Event('change', {bubbles: true})); return 1; })()")
        b.wait("document.getElementById('filter-label').title === 'Any label'")


# --------------------- phone: the Triage icon clear of its count badge

TRIAGE_RECTS = """(() => { const a = document.querySelector('.triage-open'), c = a.querySelector('.count'), s = a.querySelector('svg');
  const r = x => { const q = x.getBoundingClientRect(); return {l: q.left, t: q.top, r: q.right, b: q.bottom}; };
  return {link: r(a), count: r(c), icon: r(s), text: c.textContent,
          overflow: document.documentElement.scrollWidth > innerWidth}; })()"""


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestTriageBadgeInChrome(unittest.TestCase):
    """At 390 px (touch) with new Triage items, the count badge sits on the
    button's corner and leaves the icon whole (it hid half of it at "99"),
    up to three digits; the button stays a 44 px target."""

    @classmethod
    def setUpClass(cls):
        def prepare(conn):
            from pmtool import triage
            for i in range(120):
                triage.add_item(conn, "demo", "Problem %d" % i, "detail", source="worker")
        cls.b = Browser(cls, n_tasks=10, prepare=prepare)

    def test_badge_clear_of_the_icon(self):
        b = self.b
        b.size(390, 844, touch=True)
        b.open("/?project=demo")
        b.wait("document.querySelector('.triage-open .count') && !document.querySelector('.triage-open .count').hidden", 8)
        for text in ("120", "99", "7"):
            with self.subTest(count=text):
                b.js("document.querySelector('.triage-open .count').textContent = %s, 1" % json.dumps(text))
                r = b.js(TRIAGE_RECTS)
                ix = min(r["count"]["r"], r["icon"]["r"]) - max(r["count"]["l"], r["icon"]["l"])
                iy = min(r["count"]["b"], r["icon"]["b"]) - max(r["count"]["t"], r["icon"]["t"])
                self.assertFalse(ix > 1 and iy > 1, r)  # at most a 1 px touch
                self.assertGreaterEqual(r["link"]["r"] - r["link"]["l"], 44)
                self.assertGreaterEqual(r["link"]["b"] - r["link"]["t"], 44)
                self.assertGreaterEqual(r["count"]["t"], 0)
                self.assertLessEqual(r["count"]["r"], r["link"]["r"] + 0.5)
                self.assertFalse(r["overflow"])


# ---------------- Settings > Milestones: close and reopen move the row once

def prepare_three(conn):
    from pmtool import milestones as ms
    for n in ("Launch", "Beta", "GA"):
        ms.add_milestone(conn, "demo", n, writer="user")


ORDER_LOG = """(() => { window.__msLog = []; const list = document.querySelector('.ms-list');
  const snap = () => window.__msLog.push([...list.querySelectorAll('.ms-row')].map(li =>
    li.querySelector('.ms-row-name').textContent + (li.querySelector('[data-action="reopen"]') ? ' (closed)' : '')).join(', '));
  new MutationObserver(snap).observe(list, {childList: true, subtree: true}); snap(); return 1; })()"""


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestReopenedMilestoneInChrome(unittest.TestCase):
    """Close then Reopen a milestone: the row moves to its place (among the
    closed, then back among the open ones) at once, never shown open at
    the closed rows' place, and focus stays on it."""

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=5, prepare=prepare_three)

    def test_close_and_reopen(self):
        b = self.b
        b.size(1440, 900)
        b.open("/settings/milestones?project=demo")
        b.wait("document.querySelectorAll('.ms-list .ms-row').length === 3")
        b.js(ORDER_LOG)
        b.js("document.querySelectorAll('.ms-list .ms-row')[1].querySelector('[data-action=\"close\"]').focus(), 1")
        b.key("Enter")
        b.wait("window.__msLog.at(-1) === 'Launch, GA, Beta (closed)'")
        b.js("window.__msLog = [], 1")
        self.assertEqual(b.js("document.activeElement.dataset.action"), "reopen")
        b.key("Enter")
        b.wait("window.__msLog.at(-1) === 'Launch, Beta, GA'")
        b.js("window.dispatchEvent(new Event('focus')), 1")
        time.sleep(2.5)  # the reload after the event
        log = b.js("window.__msLog")
        self.assertEqual([s for s in log if "Beta (closed)" not in s and s != "Launch, Beta, GA"], [], log)
        self.assertEqual(b.js("""(() => { const a = document.activeElement, li = a.closest('.ms-row');
          return [li && li.querySelector('.ms-row-name').textContent, a.dataset.action]; })()"""), ["Beta", "close"])
