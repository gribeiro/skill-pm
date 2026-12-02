"""What was left of the board's duplicate fetches at start (task
board-start-leftovers-theme-name-preload-fetches).

- Theme names: theme-name.js asked for every project's prefs at start
  (GET /api/prefs?project=, up to 50) so a switch had the project's own
  theme at hand. Now one GET /api/theme-names brings every project's pick,
  asked for once when the header's project picker is pointed at, touched
  or focused; prefs.js caches the picks (seedPref) for the switch and the
  next first paint. With 20 projects the first load went from 21 prefs
  requests to 2 (the global prefs, and the project shown).
- /api/events: the poll's starting cursor (limit=1) and the Activity feed's
  first page (limit=50) were two requests; now one (first-events.js) gives
  both, and the poll asks for everything after that answer's latest_id.
- requests.js: an answer for a project no longer shown (switched while it
  was on its way, by a switch that doesn't render) marked the new project
  loaded with the old project's rows; now it is dropped and asked again.

Static and API checks always run; the Chrome checks need PM_BROWSER_TESTS=1.
"""
import json
import time
import unittest

from pmtool import db, prefs, requests_store
from tests import board_files
from tests.test_board_first_load import RECORD
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser
from tests.test_server import ServerTestCase

OTHERS = ["proj%02d" % i for i in range(19)]   # with demo: 20 projects
NORD = OTHERS[::3]                               # each with its own theme


class StartLeftoversSource(unittest.TestCase):
    def test_theme_names_in_one_request_not_at_start(self):
        js = board_files.read("theme-name.js")
        self.assertNotIn("PRELOAD_MAX", js)
        self.assertNotIn("state.projects.slice(", js)
        self.assertIn('api("GET", "/api/theme-names")', js)
        self.assertIn("seedPref(THEME_NAME_PREF, res.projects)", js)
        follow = js[js.index("function follow()"):]
        self.assertNotIn("preload()", follow[:follow.index("\n}\n")])
        self.assertIn("export function seedPref(key, byProject)", board_files.read("prefs.js"))

    def test_events_asked_for_once(self):
        self.assertIn("ui.firstEvents ? ui.firstEvents(p)", board_files.read("poll.js"))
        self.assertIn("ui.firstEvents(p).then(", board_files.read("feed.js"))
        self.assertIn("ui: { firstEvents: firstEvents }", board_files.read("first-events.js"))

    def test_requests_drop_an_answer_for_another_project(self):
        js = board_files.read("requests.js")
        body = js[js.index("export function load()"):]
        body = body[:body.index("\n}\n")]
        self.assertIn("asked = state.project", body)
        self.assertIn("if (asked !== state.project) { load(); return; }", body)
        self.assertIn("loadedFor = asked;", body)


class ThemeNamesRoute(ServerTestCase):
    def test_every_project_with_its_own_pick_or_null(self):
        conn = db.connect()
        prefs.set_pref(conn, "project", "board.theme-name", "nord", project="alpha")
        prefs.set_pref(conn, "project", "board.display", {"density": "compact"}, project="alpha")
        prefs.set_pref(conn, "global", "board.theme-name", "floe")
        conn.close()
        got = self.get("/api/theme-names")
        self.assertEqual(got["key"], "board.theme-name")
        names = got["projects"]
        self.assertEqual(names["alpha"], "nord")
        others = {k: v for k, v in names.items() if k != "alpha"}
        self.assertTrue(others)
        self.assertEqual(set(others.values()), {None})   # the global pick is not a project's


def twenty(conn):
    for name in OTHERS:
        db.upsert_project(conn, name, goal="g")
        db.add_task(conn, name, "first", "First task in " + name)
    for name in NORD:
        prefs.set_pref(conn, "project", "board.theme-name", "nord", project=name)
    requests_store.add_request(conn, "demo", "Rename the sprint", writer="user")
    conn.commit()


# With localStorage "test-hold" = [[regexp source, ms], ...]: answers whose
# URL matches come that late. window.__asked lists every URL asked for.
HOLD = """(() => {
  var rules = [];
  try { rules = JSON.parse(localStorage.getItem('test-hold') || '[]'); } catch (e) { /* blocked */ }
  window.__asked = [];
  var real = window.fetch;
  window.fetch = function (url) {
    var p = real.apply(this, arguments), u = String(url && url.url || url);
    window.__asked.push(u);
    var r = rules.filter(function (x) { return new RegExp(x[0]).test(u); })[0];
    if (!r) return p;
    return p.then(function (res) { return new Promise(function (ok) { setTimeout(function () { ok(res); }, r[1]); }); });
  };
})();"""

NAME = "(document.documentElement.getAttribute('data-theme-name') || 'default')"
FEED_ROWS = "document.querySelectorAll('#activity-list .feed-row').length"


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class StartLeftoversInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=60, prepare=twenty)
        cls.b.cdp.call("Page.addScriptToEvaluateOnNewDocument", source=RECORD)
        cls.b.cdp.call("Page.addScriptToEvaluateOnNewDocument", source=HOLD)

    def tearDown(self):
        self.b.js("(() => { localStorage.removeItem('test-hold'); return 1; })()")

    def api(self, since=0):
        got = json.loads(self.b.js("JSON.stringify(window.__reqs || [])"))
        return ["/" + u.split("//", 1)[-1].split("/", 1)[-1] for u, _ in got[since:] if "/api/" in u]

    def count(self, paths, prefix):
        return sum(1 for p in paths if p.startswith(prefix))

    def fresh_open(self, hold=None, path="/?project=demo"):
        """Open ``path`` with no cached prefs (a first visit), answers
        matching ``hold`` held back."""
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo", rendered=False)
        b.js("(() => { localStorage.clear(); %s return 1; })()"
             % ("localStorage.setItem('test-hold', %s);" % json.dumps(json.dumps(hold)) if hold else ""))
        b.open(path, rendered=False)

    def test_first_load_with_twenty_projects_then_a_switch(self):
        b = self.b
        self.fresh_open()
        b.wait("!!document.querySelector('#board .card')", timeout=30)
        b.wait("%s === 50" % FEED_ROWS, timeout=15)
        time.sleep(3)  # what loads after the first render
        paths = self.api()
        prefs_reqs = [p for p in paths if p.startswith("/api/prefs")]
        self.assertLessEqual(len(prefs_reqs), 2, prefs_reqs)
        self.assertEqual(self.count(paths, "/api/theme-names"), 0, paths)
        self.assertEqual(self.count(paths, "/api/events?limit="), 1, paths)
        self.assertEqual(self.count(paths, "/api/events?since="), self.count(paths, "/api/events?"
                         ) - 1, paths)  # the rest are polls
        # The pointer on the project picker: every project's pick in one answer.
        seen = len(self.api())
        x, y = b.js("(() => { var r = document.getElementById('project-combo').getBoundingClientRect();"
                    " return [r.x + r.width / 2, r.y + r.height / 2]; })()")
        b.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        b.wait("(window.__reqs || []).some(r => r[0].indexOf('/api/theme-names') >= 0)", timeout=10)
        b.wait("(JSON.parse(localStorage.getItem('pm-prefs')).layers[%r] || {})['board.theme-name'] === 'nord'"
               % NORD[1], timeout=5)
        # A switch to a project not shown yet: its theme at once, before
        # its own prefs answer.
        b.js("(() => { var s = document.getElementById('project'); s.value = %r;"
             " s.dispatchEvent(new Event('change', {bubbles: true})); return 1; })()" % NORD[1])
        self.assertEqual(b.js(NAME), "nord")
        after = self.api(seen)
        self.assertEqual(self.count(after, "/api/theme-names"), 1, after)
        self.assertLessEqual(self.count(after, "/api/prefs"), 1, after)  # the switch's own refresh

    def add_event(self):
        conn = db.connect(self.b.db_path)
        try:
            db.add_task(conn, "demo", "added-%d" % time.monotonic_ns(), "Added between the two uses")
            conn.commit()
            return conn.execute("SELECT MAX(id) FROM events").fetchone()[0]
        finally:
            conn.close()

    def test_an_event_after_the_feed_used_the_answer_comes_through_the_poll(self):
        """The task list held back (the poll has no cursor yet) and the board
        rendered: the feed shows its 50 rows from the shared answer; an event
        added then comes through the poll, which starts at that answer."""
        b = self.b
        self.fresh_open(hold=[["/api/tasks\\?", 4000]])
        b.wait("import('/core.js').then(c => c.state.projects.length > 0)", timeout=30)
        b.js("import('/core.js').then(c => { c.ui.render(); return 1; })")
        b.wait("%s === 50" % FEED_ROWS, timeout=15)
        self.assertTrue(b.js("import('/core.js').then(c => c.state.latestId === null)"))
        eid = self.add_event()
        b.wait("!!document.querySelector('#activity-list [data-ev=\"%d\"]')" % eid, timeout=20)
        self.assertEqual(b.js(FEED_ROWS), 50)
        self.assertGreaterEqual(b.js("import('/core.js').then(c => c.state.latestId)"), eid)
        self.assertEqual(self.count(self.api(), "/api/events?limit="), 1, self.api())
        b.shot("start-leftovers-feed")

    def test_an_event_before_the_feed_shows_makes_it_ask_again(self):
        """/squads has no feed: the poll starts from the shared answer alone.
        Going to the board with no event since, the feed uses that answer; an
        event since (the poll moved past it), the feed asks again and shows it."""
        b = self.b
        for event in (False, True):
            with self.subTest(event=event):
                self.fresh_open(path="/squads?project=demo")
                b.wait("import('/core.js').then(c => c.state.ready && c.state.latestId !== null)", timeout=30)
                eid = self.add_event() if event else None
                if event:
                    b.wait("import('/core.js').then(c => c.state.latestId >= %d)" % eid, timeout=15)
                b.js("import('/core.js').then(c => { c.go('/?project=demo'); return 1; })")
                b.wait("%s === 50" % FEED_ROWS, timeout=15)
                if event:
                    b.wait("!!document.querySelector('#activity-list [data-ev=\"%d\"]')" % eid, timeout=10)
                self.assertEqual(self.count(self.api(), "/api/events?limit="), 2 if event else 1, self.api())

    def test_requests_switch_during_a_slow_fetch(self):
        """demo's requests come late; meanwhile the board switches to proj01
        without a render (as the poll's rename follow does) and its task
        list is held back too: demo's answer is dropped, proj01's asked for."""
        b = self.b
        self.fresh_open(hold=[["/api/requests\\?project=demo", 2500],
                              ["/api/tasks\\?project=proj01", 6000]])
        b.wait("window.__asked.some(u => u.indexOf('/api/requests?project=demo') >= 0)", timeout=30)
        b.js("import('/poll.js').then(m => { m.switchProject('proj01', false); return 1; })")
        b.wait("window.__asked.some(u => u.indexOf('/api/requests?project=proj01') >= 0)", timeout=10)
        time.sleep(0.5)
        self.assertEqual(b.js("import('/requests.js').then(m => m.requestRows().map(r => r.project))"), [])
        self.assertEqual(b.js("import('/core.js').then(c => c.state.project)"), "proj01")


if __name__ == "__main__":
    unittest.main()
