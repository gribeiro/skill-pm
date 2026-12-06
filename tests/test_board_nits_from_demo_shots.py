"""Small board problems seen on the demo project while retaking the README
screenshots (board-nits-from-demo-shots):

1. The phone row's corner badges: Triage's count sat above its button,
   clear of a left-aligned icon; now the icon is centred and the count sits
   on its top right corner, the Filters count too. Inbox has its icon.
2. A task closed as a duplicate counts in neither a sprint's total nor its
   done, everywhere: the Roadmap counted it (18 tasks for the demo's active
   sprint where the strip said 6/17 done). db.count_tasks() and
   static/sprint.js countTasks() are the one count.
3. In Needs you, a row with no priority (a squad's question) keeps the
   priority column with a neutral marker, so every title starts at the
   same place.
4. A done card says its merge once: a note that says only "Merged into
   main (c161650)" is hidden while the card has the "merged c161650" chip;
   a note that says more stays, and the task sheet keeps the whole note.
5. The header takes the Board's give-way steps on every view: the Roadmap
   showed the mode switch, the live word and the command button at 1440 px
   where the Board did not (nav-room.js asBoard()); the rule over every
   view and width is in tests/test_header_and_shortcut_help_leftovers.py.
6a. On a phone the floating Ask the PM button steps aside while the Needs
   you strip reaches into its band, so it covers none of its rows.
6b. The header's Sprint picker has no 13rem cap from 1280 px: a sprint
   name of about 22 characters ("Reminders and waitlist (active)") shows
   whole at 1440 px; it narrows only as a give-way step.

Static checks always run; the Chrome checks need PM_BROWSER_TESTS=1 (and
Chrome) and run on the demo story (scripts/demo_story.py, project
``bookings``); PM_SHOTS_DIR=<dir> keeps their screenshots."""
import base64
import importlib.util
import os
import pathlib
import re
import sys
import time
import unittest

from pmtool import db, roadmap
from tests import board_files
from tests.test_board_leftovers_3 import BROWSER, Browser as _Browser
from tests.test_cli import CLITestCase

ROOT = pathlib.Path(__file__).resolve().parent.parent
read = board_files.read


def css(name):
    return re.sub(r"/\*.*?\*/", "", read(name), flags=re.S)


def _story():
    name = "demo_story"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / "demo_story.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
    return sys.modules[name]


class Browser(_Browser):
    """The demo story served, a phone or a desktop page."""

    def __init__(self, case_cls, then=None):
        def prepare(conn):
            _story().seed_story(conn)
            if then:
                then(conn)
        super().__init__(case_cls, n_tasks=4, prepare=prepare)

    def size(self, w, h=900, mobile=False, touch=False, scheme="light"):
        self.cdp.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=mobile)
        self.cdp.call("Emulation.setTouchEmulationEnabled", enabled=touch, maxTouchPoints=5 if touch else 1)
        self.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": scheme}])

    def phone(self, scheme="light"):
        self.size(390, 844, mobile=True, touch=True, scheme=scheme)

    def go(self, path):
        self.open(path + ("&" if "?" in path else "?") + "project=bookings")
        self.wait("!!document.querySelector('header.top .bar')", 10)
        time.sleep(0.4)

    def shot(self, name):
        out = os.environ.get("PM_SHOTS_DIR")
        if not out:
            return
        data = self.cdp.call("Page.captureScreenshot", format="png")["data"]
        pathlib.Path(out, name + ".png").write_bytes(base64.b64decode(data))


# A header button's icon and its count: their boxes, and the button's.
BADGE = """(sel => { const b = document.querySelector(sel); if (!b || !b.getClientRects().length) return null;
  const box = n => { const r = n.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; };
  const c = b.querySelector('.count');
  return { b: box(b), icon: box(b.querySelector('svg')),
           count: c && c.getClientRects().length ? box(c) : null }; })(%r)"""


class TestCornerBadgesStatic(unittest.TestCase):
    def test_served(self):
        self.assertIn("/css/895-board-nits.css", board_files.board_assets.stylesheets())

    def test_one_geometry_for_both_badges(self):
        rules = css("css/895-board-nits.css")
        self.assertRegex(rules, r"\.triage-open\.has-new,\s*header\.top:has\(\.triage-open\.has-new:not\(\[hidden\]\)\) "
                                r"\.filters-toggle \{ justify-content: center; gap: 1px; padding: 0; \}")
        self.assertRegex(rules, r"\.triage-open\.has-new \.count,\s*header\.top:has\(\.triage-open\.has-new:not\(\[hidden\]\)\) "
                                r"\.filters-toggle \.count \{ position: relative; inset: -8px auto auto auto; \}")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestCornerBadgesInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls)

    def corner(self, sel, where):
        got = self.b.js(BADGE % sel)
        self.assertIsNotNone(got, where)
        bl, bt, br, bb = got["b"]
        il, it, ir, ib = got["icon"]
        cl, ct, cr, cb = got["count"]
        # The icon and its count, side by side, are centred in the button;
        # the icon is in its vertical middle.
        self.assertLessEqual(abs((il + cr) / 2 - (bl + br) / 2), 1, (where, got))
        self.assertLessEqual(abs((it + ib) / 2 - (bt + bb) / 2), 1, (where, got))
        # The count sits on the icon's top right corner: its left edge at
        # the icon's right edge (hiding none of it), its middle level with
        # the icon's top; inside the button.
        self.assertGreaterEqual(cl, ir - 0.5, (where, got))
        self.assertLessEqual(cl, ir + 2, (where, got))
        self.assertLessEqual(abs((ct + cb) / 2 - it), 1, (where, got))
        self.assertGreaterEqual(ct, bt - 0.5, (where, got))
        self.assertLessEqual(cr, br + 0.5, (where, got))

    def test_triage_and_filters_badges(self):
        b = self.b
        for scheme in ("light", "dark"):
            b.phone(scheme)
            # A squad's board: the Filters count shows (a squad is picked),
            # and Triage has new items in the story, so the row is crowded.
            b.go("/squad/web")
            b.wait("document.querySelector('.triage-open').classList.contains('has-new')", 10)
            for n in ("3", "99", "120"):
                b.js("document.querySelector('.triage-open .count').textContent = %r, 1" % n)
                b.js("document.querySelector('#filters-toggle .count').textContent = %r, 1" % n)
                time.sleep(0.1)
                self.corner(".triage-open", "Triage %s, %s" % (n, scheme))
                self.corner("#filters-toggle", "Filters %s, %s" % (n, scheme))
            self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"))
            b.shot("nits-phone-row-" + scheme)
            b.go("/triage")
            self.corner(".triage-open", "Triage on its page, " + scheme)

    def test_inbox_has_its_icon(self):
        # In the phone's Filters and in the row on its own page.
        b = self.b
        b.phone()
        b.go("/")
        b.js("document.getElementById('filters-toggle').click(), 1")
        b.wait("document.querySelector('header.top').classList.contains('filters-open')", 5)
        icon = b.js(BADGE % "#inbox-open")["icon"]
        self.assertEqual((round(icon[2] - icon[0]), round(icon[3] - icon[1])), (16, 16))
        b.go("/inbox")
        icon = b.js(BADGE % "#inbox-open")["icon"]
        self.assertEqual((round(icon[2] - icon[0]), round(icon[3] - icon[1])), (16, 16))


# ------------------------------------------- 2. duplicates counted alike

class TestOneCountStatic(unittest.TestCase):
    def test_count_tasks(self):
        tasks = [{"status": "done"}, {"status": "done", "duplicate_of": "a"},
                 {"status": "backlog", "duplicate_of": "a"}, {"status": "review"}]
        c = db.count_tasks(tasks)
        self.assertEqual((c["total"], c["done"], c["backlog"], c["review"], c["duplicates"]), (3, 1, 1, 1, 1))
        self.assertEqual(db.count_tasks([])["total"], 0)

    def test_the_roadmap_counts_with_the_strips_rule(self):
        js = read("roadmap-rows.js")
        self.assertIn('import { countTasks } from "/sprint.js";', js)
        self.assertIn('if (it && typeof it.task_count === "number") return it.task_count;', js)
        self.assertRegex(js, r"return countTasks\(state\.tasks\.filter\(.*\)\)\.total;")


class TestOneCountOnTheDemo(CLITestCase):
    """The demo story's active sprint, Reminders: 18 tasks, one of them
    (confirmation-map) done as a duplicate. Every count says 17, 6 done."""

    def setUp(self):
        super().setUp()
        conn = db.connect(self.dbfile)
        try:
            _story().seed_story(conn)
        finally:
            conn.close()

    def pj(self, *argv):
        return self.j("-p", "bookings", *argv)

    def test_every_count_of_the_sprint(self):
        conn = db.connect(self.dbfile)
        self.addCleanup(conn.close)
        mine = [t for t in db.list_tasks(conn, "bookings") if t["sprint"] == "Reminders"]
        self.assertEqual(len(mine), 18)
        self.assertEqual([t["slug"] for t in mine if db.done_duplicate(t)], ["confirmation-map"])
        c = db.count_tasks(mine)
        self.assertEqual((c["total"], c["done"], c["duplicates"]), (17, 6, 1))
        row = [s for s in self.pj("sprint", "list")["sprints"] if s["name"] == "Reminders"][0]
        self.assertEqual((sum(row["counts"].values()), row["counts"]["done"], row["duplicates"]), (17, 6, 1))
        show = self.pj("sprint", "show", "Reminders")
        self.assertEqual((sum(show["counts"].values()), show["counts"]["done"]), (17, 6))
        totals = self.pj("stats", "--sprint", "Reminders")["totals"]
        self.assertEqual((totals["total"], totals["done"]), (17, 6))
        burn = self.pj("stats", "--burnup", "--sprint", "Reminders")["totals"]
        self.assertEqual((burn["scope"], burn["completed"]), (17, 6))
        # pm status counts by the same rule (status-duplicate-count-and-
        # repeats) and says how many it left out.
        st = self.pj("status", "--sprint", "Reminders")
        self.assertEqual((st["total"], st["counts"]["done"], st["duplicates"]), (17, 6, 1))

    def test_a_goals_task_count_leaves_a_done_duplicate_out(self):
        item = [i for i in self.pj("roadmap", "show")["items"] if i["sprint"] == "Front desk calendar"][0]
        self.assertEqual((len(item["tasks"]), item["task_count"]), (4, 4))
        self.ok("-p", "bookings", "task", "relate", "print-day-list", "duplicate", "day-view")
        conn = db.connect(self.dbfile)
        self.addCleanup(conn.close)
        got = roadmap.get_item(conn, "bookings", item["id"])
        self.assertEqual((len(got["tasks"]), got["task_count"]), (4, 3))
        item = [i for i in self.pj("roadmap", "show")["items"] if i["id"] == got["id"]][0]
        self.assertEqual(item["task_count"], 3)
        # Reopened, it counts again.
        self.ok("-p", "bookings", "task", "move", "print-day-list", "backlog")
        self.assertEqual(roadmap.get_item(conn, "bookings", item["id"])["task_count"], 4)


# The Roadmap's planned rows and the sprint strip, as the page shows them.
COUNTS = """[...document.querySelectorAll('.rm-item.is-planned .rm-foot')].map(n => n.textContent)"""


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestOneCountInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls)

    def test_strip_band_and_roadmap_agree(self):
        b = self.b
        b.size(1440)
        b.go("/")
        b.wait("/done/.test(document.getElementById('sprint-done').textContent)", 10)
        self.assertEqual(b.js("document.getElementById('sprint-done').textContent"), "6/17 done")
        self.assertTrue(b.js("document.getElementById('sprint-bar').getAttribute('aria-label')").endswith("of 17 tasks"))
        b.go("/roadmap")
        b.wait("document.documentElement.classList.contains('view-roadmap')", 10)
        b.wait("document.querySelectorAll('.rm-item.is-planned .rm-foot').length >= 2", 10)
        rows = b.js(COUNTS)
        now = [t for t in rows if "Sprint Reminders" in t]
        self.assertTrue(now, rows)
        # done/total, as the strip (roadmap-goal-per-sprint-and-leftovers).
        self.assertIn("Sprint Reminders, 6/17 tasks done", now[0])
        self.assertNotIn("18 tasks", " ".join(rows))
        b.shot("nits-roadmap-1440")


# ------------------------------------------- 3. Needs you rows line up

NEEDS = """[...document.querySelectorAll('.needs-row')].map(r => { const p = r.querySelector(':scope > .pri');
  const pr = p && p.getBoundingClientRect();
  return { ask: !!p && p.classList.contains('pri-ask'), hidden: p ? p.getAttribute('aria-hidden') : null,
           pri: pr ? [Math.round(pr.left), Math.round(pr.width)] : null,
           title: Math.round(r.querySelector('.needs-row-title').getBoundingClientRect().left),
           name: r.getAttribute('aria-label') }; })"""


class TestNeedsMarkStatic(unittest.TestCase):
    def test_marker(self):
        js = read("needs.js")
        self.assertIn('else b.append(askMark());', js)
        self.assertIn('var m = el("span", "pri pri-ask", "P0");', js)
        self.assertIn('m.setAttribute("aria-hidden", "true");', js)
        rules = css("css/895-board-nits.css")
        self.assertIn(".needs-row > .pri.pri-ask { position: relative; color: transparent; border-color: var(--line); }", rules)
        self.assertIn("mask: var(--icon-person) center / 12px no-repeat;", rules)
        self.assertIn("/* contrast: muted on card ui: the needs-you row's question marker */", read("css/895-board-nits.css"))


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestNeedsMarkInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls)

    def test_titles_line_up(self):
        b = self.b
        for w in (390, 1024, 1440):
            for scheme in ("light", "dark"):
                with self.subTest(w=w, scheme=scheme):
                    if w < 641:
                        b.phone(scheme)
                    else:
                        b.size(w, scheme=scheme)
                    b.go("/")
                    b.wait("document.querySelectorAll('.needs-row').length >= 2", 10)
                    rows = b.js(NEEDS)
                    asks = [r for r in rows if r["ask"]]
                    tasks = [r for r in rows if not r["ask"]]
                    self.assertTrue(asks and tasks, rows)   # the story: a review and a squad's question
                    # Every row has the column: the same box, the same place.
                    self.assertTrue(all(r["pri"] for r in rows), rows)
                    self.assertEqual({tuple(r["pri"]) for r in rows}.__len__(), 1, rows)
                    self.assertEqual({r["title"] for r in rows}.__len__(), 1, rows)
                    # The marker is decoration: the row's name says what it is.
                    self.assertTrue(all(r["hidden"] == "true" for r in asks), asks)
                    self.assertTrue(all("P0" not in (r["name"] or "") for r in asks), asks)
                    self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"))
                    b.shot("nits-needs-%d-%s" % (w, scheme))


# ------------------------------------------- 4. the merge said once

NOTES = """Object.fromEntries([...document.querySelectorAll('#board .card')].map(c => {
  const p = c.querySelector(':scope > p.note'), chip = c.querySelector('.run-chip.merged');
  return [c.dataset.slug, { note: p ? p.textContent : null, shown: !!p && p.getClientRects().length > 0,
                           chip: chip && chip.getClientRects().length ? chip.textContent : null }]; }))"""


class TestMergeNoteStatic(unittest.TestCase):
    def test_module_and_rule(self):
        self.assertEqual(board_files.features()["merge-note"][:2], ("merge-note.js", 262))
        js = read("merge-note.js")
        self.assertIn(r'export var MERGE_ONLY = /^\s*Merged into \S+ \([0-9a-f]{7,40}\)\.?\s*$/;', js)
        self.assertIn('feature({ name: "merge-note", order: 262, render: markMergeNotes, taskFetched: markMergeNotes });', js)
        self.assertIn(".card:has(.run-chip.merged) > p.note[data-merge-only] { display: none; }", css("css/895-board-nits.css"))
        # The merge's own note is the sentence the rule knows.
        self.assertIn('notes="Merged into %s (%s)" % (base, short)', (ROOT / "pmtool" / "cli.py").read_text())


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestMergeNoteInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls)
        conn = db.connect(cls.b.db_path)
        try:
            db.update_task(conn, "bookings", "waitlist-join",
                           notes="Merged into main (fb68f81). The waitlist page still says nothing when nobody waits.")
        finally:
            conn.close()

    def test_once_on_the_card_whole_in_the_sheet(self):
        b = self.b
        for w in (390, 1024, 1440):
            with self.subTest(w=w):
                if w < 641:
                    b.phone()
                else:
                    b.size(w)
                b.go("/")
                b.wait("!!document.querySelector('#board .card .run-chip.merged')", 15)
                time.sleep(0.3)
                cards = b.js(NOTES)
                only = cards["reply-c-to-cancel"]
                self.assertEqual(only["note"], "Merged into main (c161650)")
                self.assertEqual(only["chip"], "merged c161650")
                self.assertFalse(only["shown"], only)
                more = cards["waitlist-join"]
                self.assertTrue(more["shown"], more)
                self.assertEqual(more["chip"], "merged fb68f81")
                # Other notes are untouched (a done duplicate's own
                # "Duplicate of <slug>" is hidden by relations.js, as its
                # relation line says it: status-duplicate-count-and-repeats).
                self.assertTrue(cards["stop-double-bookings"]["shown"])
                dup = cards["confirmation-map"]
                self.assertEqual((dup["note"], dup["shown"]), ("Duplicate of clinic-address-map", False))
                if w == 1440:
                    b.shot("nits-done-lane-1440")
        # The sheet keeps the whole note.
        b.js("document.querySelector('.card[data-slug=\"reply-c-to-cancel\"] .card-title').click(), 1")
        b.wait("document.getElementById('detail').open", 5)
        b.wait("document.getElementById('detail-notes').value === 'Merged into main (c161650)'", 5)


# ------------------------------------------- 5. the same header on every view

ROW = """(() => { const bar = document.querySelector('header.top .bar');
  const vis = s => { const n = bar.querySelector(s); return !!n && n.getClientRects().length > 0 && n.getBoundingClientRect().width > 2; };
  const links = [...bar.querySelectorAll('nav.views > a')];
  const key = a => a.id || a.textContent.trim();
  return { room: bar.getAttribute('data-room') || '',
           current: links.filter(a => a.getAttribute('aria-current') === 'page').map(key),
           items: ['.theme-switch', '.cmdk-open', '#live-text', '.inbox-label', '.triage-open-text', '.requests-label'].filter(vis),
           links: links.filter(a => a.getClientRects().length).map(key),
           over: document.documentElement.scrollWidth > innerWidth }; })()"""


class TestSameHeaderStatic(unittest.TestCase):
    def test_measured_as_the_board(self):
        js = read("nav-room.js")
        self.assertLessEqual(len(js.splitlines()), 400)
        self.assertIn("function asBoard() {", js)
        self.assertIn('show($("squad-wrap"), state.project !== ALL && (hasSquads() || state.squad !== ALL));', js)
        self.assertIn("if (rowWatch) rowWatch.takeRecords();", js)
        self.assertIn("fit(b, asIs.floor, asIs.allowed, false);", js)
        self.assertIn("fit(b, 0, null, true);", js)   # as the Board: no link is current
        # The squad picker is filled off the Board too, as wide as there.
        self.assertIn('wrap.hidden = !(board && state.view === "board");', read("squads.js"))


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestSameHeaderInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls)

    def header_at(self, path):
        b = self.b
        b.go(path)
        # The demo has Inbox and Triage badges and a Knowledge link. Wait
        # for the asynchronous header content before comparing its fit.
        b.wait("""(() => {
            const shown = s => {
                const n = document.querySelector(s);
                return n && !n.hidden && n.textContent.trim();
            };
            return !!(shown('#inbox-open .count') && shown('#triage-open .count') &&
                      shown('#requests-toggle') &&
                      document.querySelector('nav.views a[href^="/kb"]'));
        })()""", 30)
        b.wait("import('/needs-ask-data.js').then(m => m.data.loaded)", 30)
        last = None
        end = time.monotonic() + 10
        while time.monotonic() < end:
            got = b.js(ROW)
            if got == last:
                return got
            last = got
            time.sleep(0.3)
        self.fail(f"Header did not settle on {path}: {last}")

    def test_every_view_shows_the_boards_items(self):
        b = self.b
        for w in (1024, 1440, 1600):
            for touch in (False, True):
                b.size(w, touch=touch)
                board = self.header_at("/")
                self.assertFalse(board["over"], (w, touch, board))
                for path in ("/roadmap", "/squads", "/insights", "/inbox", "/triage", "/settings", "/kb", "/skills"):
                    with self.subTest(w=w, touch=touch, path=path):
                        got = self.header_at(path)
                        self.assertFalse(got["over"], got)
                        self.assertEqual((got["room"], got["items"]), (board["room"], board["items"]), (path, got, board))
                        # An active view link stays visible even if it gives way on
                        # the Board. All other links follow the Board's fit.
                        self.assertEqual(set(got["links"]), set(board["links"]) | set(got["current"]), (path, got, board))
                        if w == 1440 and not touch and path == "/roadmap":
                            b.shot("nits-header-roadmap-1440")


# ------------------------------------------- 6b. the Sprint picker's room

LONG = "Reminders and waitlist"


def long_sprint(conn):
    """The story's active sprint under a 22-character name (the header's
    ordinary content, direction.md "View links first")."""
    with conn:
        conn.execute("UPDATE sprints SET name = ? WHERE project = 'bookings' AND name = 'Reminders'", (LONG,))
        for table in ("tasks", "sprint_updates", "roadmap_items", "insight_runs"):
            conn.execute("UPDATE %s SET sprint = ? WHERE project = 'bookings' AND sprint = 'Reminders'" % table, (LONG,))


PICKER = """(() => { const c = document.querySelector('#sprint-wrap .combo'), i = c.querySelector('input');
  return { w: Math.round(c.getBoundingClientRect().width), cut: i.scrollWidth > i.clientWidth + 0.5, value: i.value,
           room: document.querySelector('header.top .bar').getAttribute('data-room') || '' }; })()"""


class TestSprintPickerRoomStatic(unittest.TestCase):
    def test_no_cap_from_1280(self):
        rules = css("css/895-board-nits.css")
        self.assertRegex(rules, r"@media \(min-width: 1280px\) \{\s*header\.top \.bar > #sprint-wrap \.combo \{ max-width: none; \}")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestSprintPickerRoomInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, then=long_sprint)

    def test_whole_name_where_the_row_has_room(self):
        from tests.test_board_leftovers_4 import HEADER_ROWS
        b = self.b
        for w in (1280, 1440, 1600, 1920):
            for touch in (False, True):
                with self.subTest(w=w, touch=touch):
                    b.size(w, touch=touch)
                    b.go("/")
                    b.wait("document.querySelector('#sprint-wrap .combo input').value.startsWith(%r)" % LONG, 10)
                    time.sleep(0.2)
                    got = b.js(PICKER)
                    self.assertEqual(got["value"], LONG + " (active)")
                    # Whole, unless the row had to give way that far.
                    if "names" not in got["room"].split():
                        self.assertFalse(got["cut"], (w, touch, got))
                    self.assertEqual(b.js(HEADER_ROWS), {"rows": 1, "overflow": False})
                    if w == 1440 and not touch:
                        b.shot("nits-header-1440-long-sprint")
        # Below 1280 px the mid-width look stays: 136 px (120 on touch).
        b.size(1024)
        b.go("/")
        self.assertLessEqual(b.js(PICKER)["w"], 136)


# ------------------------------------------- 6a. the phone's Ask the PM button

FAB = """(() => { const f = document.getElementById('new-task-fab'), r = f.getBoundingClientRect();
  const under = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  // strip: a banner above the lanes (the Needs you strip, the sprint strip,
  // the PM's advice card...) reaches into the button's band (fab-room.js
  // banners(); tests/test_fab_room_banners.py).
  const inBand = n => { const s = n.getBoundingClientRect(); return s.bottom > innerHeight - 72 && s.top < innerHeight; };
  const banners = []; let n = document.querySelector('main > .wrap > .board-layout');
  while (n && (n = n.previousElementSibling)) if (n.getClientRects().length) banners.push(n);
  return { aside: f.classList.contains('is-aside'), seen: getComputedStyle(f).visibility === 'visible',
           onTop: !!under && f.contains(under), strip: banners.some(inBand) }; })()"""


class TestFabRoomStatic(unittest.TestCase):
    def test_module_and_rule(self):
        self.assertEqual(board_files.features()["fab-room"][:2], ("fab-room.js", 263))
        js = read("fab-room.js")
        self.assertIn("var BAND = 48 + 16 + 8;", js)
        self.assertIn("document.activeElement !== fab", js)
        self.assertIn(".new-task-fab.is-aside { visibility: hidden; opacity: 0;", css("css/895-board-nits.css"))


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestFabRoomInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls)

    def test_steps_aside_for_needs_you(self):
        b = self.b
        for scheme in ("light", "dark"):
            b.phone(scheme)
            b.go("/")
            b.wait("!!document.querySelector('.needs-row')", 10)
            b.js("window.scrollTo(0, 0), 1")
            time.sleep(0.4)
            got = b.js(FAB)
            self.assertFalse(got["strip"], got)    # at rest the strip is above it
            self.assertTrue(got["seen"] and got["onTop"] and not got["aside"], got)
            # Filters open push the strip down. Where it lands depends on the
            # panel's height: since the Sprint picker took its own row and the
            # pickers became 44 px on touch, the demo's strip starts below the
            # screen (before, a 1 px sliver showed, which alone put it in the
            # band). So assert the rule, not a position: aside exactly when
            # the strip reaches into the button's band.
            b.js("document.getElementById('filters-toggle').click(), 1")
            b.wait("document.querySelector('header.top').classList.contains('filters-open')", 5)
            time.sleep(0.4)
            b.wait("(g => g.aside === g.strip)(%s)" % FAB, 5)
            b.shot("nits-fab-filters-open-390-" + scheme)
            # Filters still open, the strip scrolled into the band: it steps aside.
            b.js("(s => window.scrollTo(0, window.scrollY + s.getBoundingClientRect().top - innerHeight + 120))"
                 "(document.getElementById('needs-strip')), 1")
            b.wait("document.getElementById('new-task-fab').classList.contains('is-aside')", 5)
            time.sleep(0.4)
            got = b.js(FAB)
            self.assertTrue(got["strip"], got)
            self.assertFalse(got["seen"] or got["onTop"], got)
            b.shot("nits-fab-aside-390-" + scheme)
            # Scrolled past the strip, it is back.
            b.js("window.scrollTo(0, document.documentElement.scrollHeight), 1")
            b.wait("!document.getElementById('new-task-fab').classList.contains('is-aside')", 5)
            time.sleep(0.4)
            got = b.js(FAB)
            self.assertTrue(got["seen"] and got["onTop"], got)
            # Back up the page, the strip in its band again: aside again.
            b.js("(s => window.scrollTo(0, window.scrollY + s.getBoundingClientRect().top - innerHeight + 120))"
                 "(document.getElementById('needs-strip')), 1")
            b.wait("document.getElementById('new-task-fab').classList.contains('is-aside')", 5)
            b.js("document.getElementById('filters-toggle').click(), 1")
            self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"))


if __name__ == "__main__":
    unittest.main()
