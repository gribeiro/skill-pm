"""What the board asks for on its first load (task
board-first-load-reads-too-much).

Measured on a seeded 300-task board over six sprints (headless Chrome,
every response counted on the server; scratch script, not in the repo):
first load 37 API requests and 629 KB -> 34 and 449 KB; one task event on
the board 265 KB -> 137 KB; a sprint switch unchanged (4 requests, 8.5 KB,
no /api/tasks). What went:

- the Inbox's items (130 KB, at start and after every poll that brought
  events) while the Inbox doesn't show: inbox.js asks for one item and
  keeps the counts (``readable``, new in GET /api/inbox, says whether
  "Inbox: mark all read" has anything to do), and the items when the page
  opens, or when the header button is pointed at or focused;
- a second /api/stats (51 KB) and a second /api/transcripts/<project>:
  every board render while the first was on its way asked again.

Static checks always run; the Chrome checks need PM_BROWSER_TESTS=1.
"""
import json
import time
import unittest

from pmtool import comments, db, inbox_feed, runs
from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser
from tests.test_inbox import FeedTestCase, P
from tests.test_server import ServerTestCase

# API requests on first load of the 300-task board below, the events
# polls (/api/events?since=) left out: 28, measured on 2026-12-01 at a load
# average of 13 to 25 (nothing at start is known to ask twice under load any
# more). History: 34 to 36 before board-first-load-reads-too-much (Inbox
# items, a second /api/stats and /api/transcripts); 31 to 33 after it, when
# requests.js and the gitlinks plugin asked again on a render while their
# first ask was on its way and /api/prefs?project= was asked by display.js
# and prefs.js each; 29 after board-start-small-duplicate-fetches-prefs-twice
# fixed those; 28 since board-start-leftovers-theme-name-preload-fetches,
# where the poll's starting cursor and the Activity feed share one
# /api/events?limit=50 (first-events.js). A feature that adds a request at
# start raises it on purpose, with its reason.
FIRST_LOAD_MAX = 28
INBOX_OFF_PAGE_MAX = 10000   # bytes of one /api/inbox while it doesn't show


class InboxReadableTest(FeedTestCase):
    def test_readable_counts_what_mark_all_read_reads(self):
        db.update_task(self.conn, P, "login", status="review", owner="you")
        comments.add_comment(self.conn, P, "docs", "A note", author="pm")
        db.add_task(self.conn, P, "bug", "A bug", labels=["qa", "bug"])
        db.add_task(self.conn, P, "bug2", "Another bug", labels=["qa", "bug"])
        full = inbox_feed.inbox(self.conn, P, limit=200)
        want = sum(1 for i in full["items"]
                   if i["unread"] and i["section"] != inbox_feed.WAITING)
        self.assertEqual(want, 2)  # the two QA bugs, not the review
        self.assertEqual(full["readable"], want)
        one = inbox_feed.inbox(self.conn, P, limit=1)
        self.assertEqual(len(one["items"]), 1)
        for k in ("readable", "waiting", "unread", "snoozed", "summary"):
            self.assertEqual(one[k], full[k], k)


class InboxReadableRouteTest(ServerTestCase):
    def test_the_route_gives_readable_with_any_limit(self):
        conn = db.connect()
        db.update_task(conn, "alpha", "api", status="review", owner="you")
        db.add_task(conn, "alpha", "bug", "A bug", labels=["qa", "bug"])
        conn.close()
        full = self.get("/api/inbox?project=alpha")
        one = self.get("/api/inbox?project=alpha&limit=1")
        self.assertEqual((full["readable"], full["waiting"]), (1, 1))
        self.assertEqual(len(one["items"]), 1)
        self.assertEqual((one["readable"], one["waiting"], one["unread"]),
                         (full["readable"], full["waiting"], full["unread"]))
        self.post("/api/inbox/read", {"project": "alpha", "all": True})
        self.assertEqual(self.get("/api/inbox?project=alpha&limit=1")
                         ["readable"], 0)


class FirstLoadSource(unittest.TestCase):
    def test_inbox_asks_for_its_items_only_where_they_show(self):
        js = board_files.read("inbox.js")
        self.assertIn('all ? LIMIT : 1', js)
        self.assertIn('state.view === "inbox"', js)
        self.assertIn("data.readable > 0", js)
        self.assertIn("when: canReadAll", js)

    def test_a_render_does_not_ask_again_for_what_is_on_its_way(self):
        js = board_files.read("runs.js")
        body = js[js.index("export function syncRuns"):]
        self.assertIn("!(inflight && asking === sk)", body[:body.index("\n}\n")])
        js = board_files.read("transcript-board.js")
        body = js[js.index("function decorate"):]
        self.assertIn("!(inflight && asking === scopeKey())", body[:body.index("\n}\n")])


def spread(conn):
    """Three more sprints, and every fourth task moved into one of them."""
    for name in ("S4", "S5", "S6"):
        db.add_sprint(conn, "demo", name, goal=name)
    slugs = [r[0] for r in conn.execute(
        "SELECT slug FROM tasks WHERE project = 'demo' ORDER BY slug")]
    for i, slug in enumerate(slugs):
        if i % 4 == 1:
            db.update_task(conn, "demo", slug, sprint=("S4", "S5", "S6")[i % 3])
    runs.start_run(conn, "demo", slugs[1], model="opus")
    conn.commit()


# Every fetch the page makes, from its first script on: [url, body bytes].
RECORD = """(() => {
  window.__reqs = [];
  new PerformanceObserver(function (l) {
    l.getEntries().forEach(function (e) {
      if (e.initiatorType === 'fetch') window.__reqs.push([e.name, e.encodedBodySize]);
    });
  }).observe({ type: 'resource', buffered: true });
})();"""


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class FirstLoadInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=300, prepare=spread)
        cls.b.cdp.call("Page.addScriptToEvaluateOnNewDocument", source=RECORD)

    def api(self, since=0):
        got = self.b.js("JSON.stringify(window.__reqs || [])")
        out = []
        for url, size in json.loads(got)[since:]:
            path = url.split("//", 1)[-1].split("/", 1)[-1]
            if path.startswith("api/") and not path.startswith("api/events?since="):
                out.append(("/" + path, size))
        return out

    def count(self, reqs, prefix):
        return sum(1 for p, _ in reqs if p.startswith(prefix))

    def test_first_load_sprint_switch_and_the_inbox(self):
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo")
        b.wait("!!document.querySelector('#board .card .runs')", timeout=30)
        time.sleep(3)  # what loads after the first render (stats, needs, inbox...)
        first = self.api()
        paths = [p for p, _ in first]
        self.assertLessEqual(len(first), FIRST_LOAD_MAX, "\n".join(paths))
        for once in ("/api/tasks?", "/api/stats?", "/api/transcripts/", "/api/inbox?",
                     "/api/squads?", "/api/needs"):
            self.assertEqual(self.count(first, once), 1, (once, paths))
        inbox = [(p, n) for p, n in first if p.startswith("/api/inbox?")][0]
        self.assertIn("limit=1", inbox[0])
        self.assertLess(inbox[1], INBOX_OFF_PAGE_MAX)
        # The header still counts what waits on you, and the command menu
        # still offers "Inbox: mark all read" when there is something to read.
        self.assertTrue(b.js("import('/inbox.js').then(m => m.inboxData().waiting > 0"
                             " && m.canReadAll())"))

        # A sprint switch filters what is in memory: no task list again.
        seen = len(json.loads(b.js("JSON.stringify(window.__reqs)")))
        b.js("(() => { var s = document.getElementById('sprint');"
             " s.value = 's:S5'; s.dispatchEvent(new Event('change', {bubbles: true})); })()")
        b.wait("document.querySelectorAll('#board .card').length < 60")
        time.sleep(2)
        switch = self.api(seen)
        self.assertEqual(self.count(switch, "/api/tasks"), 0, switch)
        self.assertLessEqual(len(switch), 3, switch)

        # Opening the Inbox brings its items, as before.
        seen = len(json.loads(b.js("JSON.stringify(window.__reqs)")))
        b.js("document.getElementById('inbox-open').click()")
        b.wait("location.pathname === '/inbox'")
        b.wait("document.querySelectorAll('#inbox-view .inbox-row').length > 1", timeout=10)
        self.assertNotIn("Loading", b.js("document.querySelector('.inbox-sub').textContent"))
        opened = self.api(seen)
        self.assertTrue(any(p.startswith("/api/inbox?") and "limit=200" in p for p, _ in opened),
                        opened)
        self.assertTrue(b.js("import('/inbox.js').then(m => m.canReadAll())"))
        b.shot("first-load-inbox")


if __name__ == "__main__":
    unittest.main()
