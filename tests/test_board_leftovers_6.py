"""Board leftovers from Sprint 12 (board-leftovers-6), one class per item;
see changes/board-leftovers-6.md. Static and node checks always run; the
Chrome checks need PM_BROWSER_TESTS=1 (and Chrome), and every one sets its
window size first."""
import json
import os
import unittest

from tests import board_files
from tests.test_board_leftovers_5 import NODE, run_node

read = board_files.read


# --------------------------------------------- durShort: days from 48 hours

@unittest.skipUnless(NODE, "node is not installed")
class TestDurShortDays(unittest.TestCase):
    """Insights' coarse durations (axis ticks, findings, tables) said
    "216h" for nine days; from 48 hours on they are days."""

    def test_values(self):
        run = ('import { durShort } from "./g.mjs";\n'
               "const h = 3600;\n"
               "console.log(JSON.stringify([durShort(2460), durShort(7500), durShort(47 * h + 1800),"
               " durShort(48 * h), durShort(216 * h), durShort(60 * h + 900), durShort(30 * 24 * h)]));\n")
        out = run_node({"g.mjs": read("insights-geom.js"), "run.mjs": run}, "run.mjs")
        self.assertEqual(out, ["41m", "2h 5m", "47h 30m", "2d", "9d", "2d 12h", "30d"])


# ------------------------------------ pm serve --status: the short check only

from tests.test_serve_ensure import EnsureTestCase  # noqa: E402


class TestStatusShortCheckOnly(EnsureTestCase):
    """`pm serve --status` on a recorded server that doesn't answer took up
    to BUSY_PROBE_TIMEOUT (10 s) more: it ran --ensure's second, longer
    check. It now makes the short check only and says the server isn't
    answering; --ensure keeps the long check."""

    def test_hung_server(self):
        import time
        from unittest import mock
        from pmtool import server
        first = self.ensure()
        calls = []

        def hung(host, port, timeout=None):
            calls.append(timeout)
            return False
        t0 = time.monotonic()
        with mock.patch.object(server, "_healthy", hung):
            st = self.j("serve", "--status")
        self.assertLess(time.monotonic() - t0, 8)
        self.assertEqual(calls, [None])
        self.assertEqual((st["running"], st["answering"], st["pid"], st["url"]),
                         (True, False, first["pid"], first["url"]))
        self.assertTrue(os.path.exists(self.state_file))  # kept for --ensure
        # --ensure still gives it the long check before giving up on it.
        calls.clear()
        with mock.patch.object(server, "_healthy", hung):
            server.running_server()
        self.assertEqual(calls, [None, server.BUSY_PROBE_TIMEOUT])

    def test_answering_and_gone(self):
        first = self.ensure()
        st = self.j("serve", "--status")
        self.assertEqual((st["running"], st["answering"], st["pid"]), (True, True, first["pid"]))
        self.j("serve", "--stop")
        st = self.j("serve", "--status")
        self.assertEqual((st["running"], st["answering"]), (False, False))

    def test_text(self):
        from unittest import mock
        from pmtool import server
        self.ensure()
        with mock.patch.object(server, "_healthy", lambda *a, **k: False):
            data, text = server.cmd_serve(mock.Mock(json=False), mock.Mock(
                ensure=False, stop=False, status=True))
        self.assertIn("is not answering (busy or hung)", text)


# ------------- pm request close on a waiting request: one feed row, not two

from tests.test_board_leftovers_4 import NODE as NODE4, ev, run_feed  # noqa: E402


@unittest.skipUnless(NODE4, "node is not installed")
class TestRequestCloseIsOneRow(unittest.TestCase):
    """pm request close on a request still waiting on the PM writes a PM
    message "Closed as planned." so the request stops waiting; the feed
    showed it as "The PM replied to request N" next to "Request N closed
    as planned", and the Inbox item said "The PM replied". The message is
    marked via: "close" and left to the close's own row."""

    def close_events(self):
        from pmtool import cli, db, requests_store
        import tempfile
        tmp = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, tmp, True)
        os.environ["PM_DB"] = os.path.join(tmp, "pm.db")
        self.addCleanup(os.environ.pop, "PM_DB", None)
        conn = db.connect(os.environ["PM_DB"])
        self.addCleanup(conn.close)
        db.upsert_project(conn, "demo")
        r = requests_store.add_request(conn, "demo", "Add a size guide")
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["--project", "demo", "request", "close", str(r["id"]),
                                       "--status", "planned"]), 0)
        evs = [e for e in db.list_events(conn, "demo", limit=20) if e["kind"].startswith("request_")]
        return r, sorted(evs, key=lambda e: e["id"]), conn

    def test_one_row_and_the_inbox_agrees(self):
        from pmtool import inbox_feed
        r, evs, conn = self.close_events()
        msg = [e for e in evs if e["kind"] == "request_message"]
        self.assertEqual(len(msg), 1)
        self.assertEqual((msg[0]["data"]["author"], msg[0]["data"]["via"]), ("pm", "close"))
        rows = run_feed([ev(i + 1, e["kind"], e["data"]) for i, e in enumerate(evs)])
        shown = [r_[2] for r_ in rows if r_[1]]
        self.assertEqual(shown, ["You asked the PM: Add a size guide", "Request %d closed as planned" % r["id"]])
        self.assertNotIn("The PM replied to request %d" % r["id"], [r_[2] for r_ in rows])
        # Words agree when shown anywhere (the Inbox's twin).
        for i, e in enumerate(evs):
            if e["kind"] == "request_add":  # not a kind the Inbox words
                continue
            feed = [x[2] for x in rows if x[0] == i + 1][0]
            self.assertEqual(inbox_feed.sentence(e, None), feed)
        # The Inbox makes no "The PM replied" item of it.
        self.assertIsNone(inbox_feed.classify(msg[0], None, {}))

    def test_a_real_reply_still_shows(self):
        rows = run_feed([ev(1, "request_message", {"request": 4, "author": "pm", "message": 1, "preview": "Planned."})])
        self.assertEqual([(r_[1], r_[2]) for r_ in rows], [(True, "The PM replied to request 4")])


# ------------------------- below 768 px: the folded page links before the pickers

from tests.test_board_leftovers_3 import BROWSER  # noqa: E402
from tests.test_board_leftovers_4 import Browser  # noqa: E402

# Tab from the Filters button until focus leaves the header: what it reaches.
TAB_NAMES = """(() => { const a = document.activeElement; if (!a || !a.closest('header.top')) return null;
  const l = a.closest('label.filter'); return l ? (l.id || l.htmlFor) : (a.id || a.className); })()"""


class TestLinksLeadStatic(unittest.TestCase):
    def test_source(self):
        js = read("filters-order.js")
        self.assertIn('LINKS_QUERY = "(max-width: 767px)"', js)
        self.assertIn('attributeFilter: ["class"]', js)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestFoldedLinksTabOrderInChrome(unittest.TestCase):
    """Below 768 px the open Filters band shows the folded page links
    (Inbox, Settings, ...) before the pickers; Tab now reaches them in that
    order too. Closed, every link is back in its place in the row."""

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=10)

    def order(self, w, touch=False):
        b = self.b
        b.size(w, 900, touch=touch)
        b.open("/?project=demo")
        b.wait("!document.getElementById('filters-toggle').hidden")
        before = b.js("[...document.querySelector('header.top .bar').children].map(n => n.id || n.className)")
        b.js("document.getElementById('filters-toggle').focus(), 1")
        b.key("Enter")
        b.wait("document.getElementById('filters-toggle').getAttribute('aria-expanded') === 'true'")
        got = []
        for _ in range(25):
            b.key("Tab")
            n = b.js(TAB_NAMES)
            if n is None:
                break
            got.append(n)
        # Visual order of what was reached: by top, then left.
        seen = b.js("""(() => { const out = []; for (const n of document.querySelectorAll('header.top .bar > *')) {
          const r = n.getBoundingClientRect(); if (r.width < 2 || getComputedStyle(n).display === 'none') continue;
          out.push([Math.round(r.top / 8), r.left, n.id || n.htmlFor || n.className]); }
          return out.sort((a, b) => a[0] - b[0] || a[1] - b[1]).map(x => x[2]); })()""")
        b.js("document.getElementById('filters-toggle').focus(), 1")
        b.key("Enter")
        b.wait("document.getElementById('filters-toggle').getAttribute('aria-expanded') === 'false'")
        after = b.js("[...document.querySelector('header.top .bar').children].map(n => n.id || n.className)")
        return got, seen, before, after

    def test_links_before_pickers(self):
        for w, touch in ((700, False), (700, True), (390, False)):
            with self.subTest(width=w, touch=touch):
                got, seen, before, after = self.order(w, touch)
                self.assertIn("inbox-open", got, got)
                project = [i for i, n in enumerate(got) if n == "project"]
                self.assertTrue(project, got)
                self.assertLess(got.index("inbox-open"), project[0], got)
                self.assertLess(seen.index("inbox-open"), seen.index("project"), seen)
                self.assertEqual(before, after)
                self.b.shot("tab-order-%d%s" % (w, "-touch" if touch else ""))

    def test_wider_keeps_the_row_order(self):
        got, seen, before, after = self.order(900)
        self.assertEqual(before, after)
        self.assertEqual(got[0], "project")  # the pickers follow Filters
