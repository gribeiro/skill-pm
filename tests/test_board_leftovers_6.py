"""Board leftovers from Sprint 12 (board-leftovers-6), one class per item;
see changes/board-leftovers-6.md. Static and node checks always run; the
Chrome checks need PM_BROWSER_TESTS=1 (and Chrome), and every one sets its
window size first."""
import json
import os
import time
import unittest

from tests import board_files, width_bands

read = board_files.read


# --------------------------------------------- durShort: days from 48 hours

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


# --------------------------------------------------- milestones: reordering

from tests.test_cli import CLITestCase  # noqa: E402
from tests.test_server import ServerTestCase  # noqa: E402


def names(conn, project="p"):
    from pmtool import milestones as ms
    return [m["name"] for m in ms.list_milestones(conn, project)]


class TestMoveMilestone(unittest.TestCase):
    """move_milestone(): the existing `position` column, no migration."""

    def setUp(self):
        from pmtool import db, milestones as ms
        self.conn = db.connect(":memory:")
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "p")
        for n in ("A", "B", "C", "D"):
            ms.add_milestone(self.conn, "p", n, writer="user")

    def test_before_after_top_bottom(self):
        from pmtool import db, milestones as ms
        m = ms.move_milestone(self.conn, "p", "C", before="A")
        self.assertTrue(m["moved"])
        self.assertEqual(names(self.conn), ["C", "A", "B", "D"])
        ms.move_milestone(self.conn, "p", "C", after="d")  # names as everywhere: case-insensitive
        self.assertEqual(names(self.conn), ["A", "B", "D", "C"])
        ms.move_milestone(self.conn, "p", "D", top=True)
        self.assertEqual(names(self.conn), ["D", "A", "B", "C"])
        ms.move_milestone(self.conn, "p", "D", bottom=True)
        self.assertEqual(names(self.conn), ["A", "B", "C", "D"])
        self.assertEqual([m["position"] for m in ms.list_milestones(self.conn, "p")], [1, 2, 3, 4])
        ev = [e for e in db.list_events(self.conn, "p", limit=20) if e["kind"] == "milestone_move"]
        self.assertEqual(ev[0]["data"], {"milestone": "D", "bottom": True, "position": 4})
        self.assertEqual(ev[-1]["data"], {"milestone": "C", "before": "A", "position": 1})

    def test_already_there_writes_nothing(self):
        from pmtool import db, milestones as ms
        n = len(db.list_events(self.conn, "p", limit=50))
        self.assertFalse(ms.move_milestone(self.conn, "p", "B", after="A")["moved"])
        self.assertFalse(ms.move_milestone(self.conn, "p", "A", top=True)["moved"])
        self.assertEqual(len(db.list_events(self.conn, "p", limit=50)), n)

    def test_refusals(self):
        from pmtool import milestones as ms
        with self.assertRaises(ValueError):
            ms.move_milestone(self.conn, "p", "A")
        with self.assertRaises(ValueError):
            ms.move_milestone(self.conn, "p", "A", before="B", top=True)
        with self.assertRaises(ValueError):
            ms.move_milestone(self.conn, "p", "A", before="A")
        with self.assertRaises(KeyError):
            ms.move_milestone(self.conn, "p", "A", before="Nope")
        with self.assertRaises(KeyError):
            ms.move_milestone(self.conn, "p", "Nope", top=True)

    def test_open_ones_stay_first(self):
        from pmtool import milestones as ms
        ms.close_milestone(self.conn, "p", "A")
        self.assertEqual(names(self.conn), ["B", "C", "D", "A"])
        ms.move_milestone(self.conn, "p", "A", top=True)
        self.assertEqual(names(self.conn), ["B", "C", "D", "A"])  # still after the open ones
        ms.move_milestone(self.conn, "p", "D", before="B")
        self.assertEqual(names(self.conn), ["D", "B", "C", "A"])

    def test_registered_for_masking(self):
        from pmtool import secret_columns, text_mask
        self.assertIn("pmtool.milestones.move_milestone", text_mask.WRITERS)
        self.assertIn("move_milestone", str(secret_columns.COLUMNS["milestones"]["position"]))


class TestMilestoneMoveCLI(CLITestCase):
    def test_move(self):
        G = ("-p", "demo")
        for n in ("Launch", "Beta", "GA"):
            self.ok(*G, "milestone", "add", n)
        out = self.ok(*G, "milestone", "move", "GA", "--before", "Launch")
        self.assertEqual(out.strip(), "moved milestone GA before Launch; order: GA, Launch, Beta")
        data = self.j(*G, "milestone", "move", "GA", "--bottom")
        self.assertEqual((data["moved"], data["milestones"]), (True, ["Launch", "Beta", "GA"]))
        out = self.ok(*G, "milestone", "move", "GA", "--bottom")
        self.assertEqual(out.strip(), "milestone GA: already there")
        self.pm_fail(*G, "milestone", "move", "GA")  # where to: required
        self.pm_fail(*G, "milestone", "move", "GA", "--before", "Nope")


class TestMilestoneMoveAPI(ServerTestCase):
    def setUp(self):
        super().setUp()
        from pmtool import db, milestones as ms
        conn = db.connect()
        self.addCleanup(conn.close)
        db.upsert_project(conn, "alpha")
        self.ids = [ms.add_milestone(conn, "alpha", n, writer="user")["id"] for n in ("A", "B", "C")]

    def test_move(self):
        a, b, c = self.ids
        out = self.post("/api/milestones/alpha/%d/move" % c, {"before": a})
        self.assertTrue(out["moved"])
        self.assertEqual([m["name"] for m in out["milestones"]], ["C", "A", "B"])
        out = self.post("/api/milestones/alpha/%d/move" % c, {"after": b})
        self.assertEqual([m["name"] for m in out["milestones"]], ["A", "B", "C"])
        out = self.post("/api/milestones/alpha/%d/move" % c, {"bottom": True})
        self.assertFalse(out["moved"])
        for body, status in (({}, 400), ({"before": "A"}, 400), ({"before": 999}, 404),
                             ({"top": "yes"}, 400), ({"where": 1}, 400), ({"before": a, "top": True}, 400)):
            with self.subTest(body=body):
                resp, data = self.request("POST", "/api/milestones/alpha/%d/move" % c, body=body)
                self.assertEqual(resp.status, status, data)
                self.assertIn("error", json.loads(data))


def prepare_milestones(conn):
    from pmtool import milestones as ms
    for n in ("Launch", "Beta", "GA"):
        ms.add_milestone(conn, "demo", n, writer="user")


ROW_NAMES = "[...document.querySelectorAll('.ms-list .ms-row-name')].map(n => n.textContent)"
FOCUSED = """(() => { const a = document.activeElement, li = a && a.closest('.ms-row');
  return li ? [li.querySelector('.ms-row-name').textContent, a.dataset.action] : null; })()"""


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestMilestoneMoveInChrome(unittest.TestCase):
    """Settings > Milestones: Move up and Move down, by keyboard; focus
    stays with the milestone and survives the next poll."""

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=5, prepare=prepare_milestones)

    def test_keyboard(self):
        b = self.b
        for w in (1440, 390):
            with self.subTest(width=w):
                b.size(w, 900)
                b.open("/settings/milestones?project=demo")
                b.wait("document.querySelectorAll('.ms-list .ms-row').length === 3")
                start = b.js(ROW_NAMES)
                first = start[0]
                # The first row has no Move up, the last no Move down.
                acts = b.js("[...document.querySelectorAll('.ms-list .ms-row')].map(li =>"
                            " [...li.querySelectorAll('.ms-row-view [data-action]')].map(x => x.dataset.action).join(' '))")
                self.assertNotIn("up", acts[0].split())
                self.assertIn("down", acts[0].split())
                self.assertNotIn("down", acts[2].split())
                b.js("document.querySelector('.ms-list .ms-row [data-action=\"down\"]').focus(), 1")
                b.key("Enter")
                b.wait("%s[0] !== %s" % (ROW_NAMES, json.dumps(first)))
                self.assertEqual(b.js(ROW_NAMES), [start[1], first, start[2]])
                self.assertEqual(b.js(FOCUSED), [first, "down"])
                b.key("Enter")  # again: now last, so focus moves to its Move up
                b.wait("%s[2] === %s" % (ROW_NAMES, json.dumps(first)))
                self.assertEqual(b.js(FOCUSED), [first, "up"])
                if w == 1440:
                    b.shot("milestones-moved-%d" % w)
                b.js("window.dispatchEvent(new Event('focus')), 1")
                time.sleep(2.5)  # a poll or two
                self.assertEqual(b.js(FOCUSED), [first, "up"])
                self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"))
                # Back where it was, for the next width.
                b.key("Enter")
                b.wait("%s[1] === %s" % (ROW_NAMES, json.dumps(first)))
                b.key("Enter")
                b.wait("%s[0] === %s" % (ROW_NAMES, json.dumps(first)))


# ------------------------------------------- plugin pages and header links

from tests.test_plugin_board import BoardPluginTestCase  # noqa: E402
from tests.test_plugin_cli import PluginCLITestCase  # noqa: E402

PAGE_JS = 'export function mount(board) { board.page({ path: "/stats-x", title: "X", render: function () {} }); }\n'


class TestPageManifest(unittest.TestCase):
    def test_validates_pages(self):
        from pmtool.plugins import manifest
        errors, warnings = [], []
        manifest._check_provides({"pages": ["/ok", "/also-ok", "nope", "/Up", "/a/b", "/ok"]}, "/nowhere",
                                 errors, warnings)
        self.assertEqual(len([e for e in errors if "is not a page path" in e]), 3, errors)
        self.assertIn("provides.pages has duplicates", errors)
        self.assertEqual(warnings, [])

    def test_builtin_paths(self):
        from pmtool.plugins import pages
        b = pages.builtin_paths()
        for p in ("/", "/inbox", "/insights", "/settings", "/squads", "/squad", "/triage", "/api", "/x", "/css"):
            self.assertIn(p, b)
        self.assertNotIn("/hello", b)

    def test_the_example_declares_its_page(self):
        from pmtool.plugins import manifest, pages
        m = manifest.load(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                       "examples", "plugins", "hello"))
        self.assertEqual(m.provides["pages"], ["/hello"])
        self.assertEqual(pages.clashes(m), [])
        js = open(os.path.join(m.root, "static", "hello.js")).read()
        self.assertIn('board.page({ path: "/hello", title: "Hello"', js)
        self.assertIn('board.navLink({ title: "Hello", href: "/hello" })', js)


class TestPluginPagesServed(BoardPluginTestCase):
    """A mounted plugin's declared page serves the board (index.html) like
    /insights; a page of a plugin that is off, an undeclared one and one
    that is the board's own path are not (404 / the board's own)."""

    def make(self, name, pages_, enable=True):
        root = self.plugin(name, provides={"static": ["p.js"], "pages": pages_},
                           files={"static/p.js": PAGE_JS})
        if enable:
            self.enable(root)
        return root

    def test_served_and_listed(self):
        resp, body = self.request("GET", "/stats-x")
        self.assertEqual(resp.status, 404)
        self.make("pagey", ["/stats-x", "/inbox"])
        for path in ("/stats-x", "/stats-x/", "/stats-x?project=alpha"):
            with self.subTest(path=path):
                resp, body = self.request("GET", path)
                self.assertEqual(resp.status, 200, body)
                self.assertTrue(resp.getheader("Content-Type").startswith("text/html"))
                self.assertIn(b'<nav class="views"', body)
        self.assertEqual(self.request("GET", "/stats-y")[0].status, 404)
        self.assertEqual(self.request("GET", "/stats-x/more")[0].status, 404)
        rows = self.rows()
        self.assertEqual(rows["pagey"]["pages"], ["/stats-x"])  # /inbox is the board's
        self.disable("pagey")
        self.assertEqual(self.request("GET", "/stats-x")[0].status, 404)

    def test_first_plugin_keeps_a_shared_page(self):
        self.make("aaa", ["/shared"])
        self.make("bbb", ["/shared", "/own"])
        rows = self.rows()
        self.assertEqual((rows["aaa"]["pages"], rows["bbb"]["pages"]), (["/shared"], ["/own"]))

    def test_safe_mode_serves_none(self):
        self.make("pagey", ["/stats-x"])
        self.assertEqual(self.request("GET", "/stats-x")[0].status, 200)
        from unittest import mock
        with mock.patch.dict(os.environ, {"PM_NO_PLUGINS": "1"}):
            self.assertEqual(self.request("GET", "/stats-x")[0].status, 404)


class TestDoctorPageClash(PluginCLITestCase):
    def test_clash(self):
        from tests.test_plugin_support import make_plugin
        make_plugin(self.user, "pagey", provides={"static": ["p.js"], "pages": ["/inbox", "/mine"]},
                    files={"static/p.js": PAGE_JS})
        make_plugin(self.user, "pagez", provides={"static": ["p.js"], "pages": ["/mine"]},
                    files={"static/p.js": PAGE_JS})
        self.pmj("enable", "pagey")
        self.pmj("enable", "pagez")
        data = self.pmj("doctor", rc=1)
        clash = sorted(p["message"] for p in data["problems"] if p["kind"] == "page_clash")
        self.assertEqual(clash, ["page /inbox is the board's own; it is not served (pick another path)",
                                 "page /mine is also plugin pagey's; pagey keeps it"], data["problems"])
        rc, out, _ = self.pm("doctor")
        self.assertIn("problem: pagey (user): page_clash: page /inbox is the board's own", out)


class TestPluginPagesStatic(unittest.TestCase):
    def test_wiring(self):
        js = read("plugins.js")
        self.assertIn("page: function (s)", js)
        self.assertIn("navLink: function (s)", js)
        self.assertLessEqual(len(js.splitlines()), 400)
        pp = read("plugin-pages.js")
        self.assertIn('document.documentElement.classList.toggle("view-plugin"', pp)
        self.assertIn('"Go to " + str(p.spec.title)', pp)
        css = board_files.css()
        self.assertIn("html.view-plugin main .wrap > :not(.plugin-page):not(#plugins-banner)", css)
        self.assertIn("html.view-plugin #filter-row", css)
        route = read("route.js")
        self.assertIn("export function dropPageRoute(view)", route)


from tests.test_board_leftovers_4 import BIG_COUNTS, HEADER_ROWS  # noqa: E402

LINK_SHOWN = "(() => { const a = document.querySelector('header.top a.plugin-nav[data-plugin=hello]'); return !!(a && a.offsetParent); })()"
REFIT = "window.dispatchEvent(new Event('resize')), new Promise(r => requestAnimationFrame(() => requestAnimationFrame(() => r(1))))"


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestHelloPageInChrome(unittest.TestCase):
    """The example plugin's page and header link on a real board."""

    @classmethod
    def setUpClass(cls):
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
        cls.b = Browser(cls, n_tasks=10, prepare=prepare)

    def load(self, w, path, touch=False, scheme="light"):
        b = self.b
        b.size(w, 900, touch=touch)
        b.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": scheme}])
        b.open(path + ("&" if "?" in path else "?") + "project=demo")
        b.wait("!!document.querySelector('header.top a.plugin-nav[data-plugin=hello]')", 10)
        b.js(BIG_COUNTS)
        b.js(REFIT)

    def test_opened_directly(self):
        b = self.b
        for w, scheme in ((1440, "light"), (390, "dark")):
            with self.subTest(width=w):
                self.load(w, "/hello", scheme=scheme)
                b.wait("(() => { const s = document.querySelector('.plugin-page[data-plugin=\"hello\"]');"
                       " return s && !s.hidden && !!s.offsetParent; })()", 10)
                self.assertEqual(b.js("document.querySelector('.plugin-page[data-plugin=hello] h2').textContent"), "Hello")
                self.assertTrue(b.js("document.title").endswith("Hello · SkillPM"))
                self.assertTrue(b.js("document.documentElement.classList.contains('view-plugin')"))
                # The floating Ask the PM button stays on a plugin page (a
                # project's work is in view: s20-header-and-phone).
                for sel in ("#board", "#filter-row", "#sprint-strip"):
                    self.assertFalse(b.js("(() => { const n = document.querySelector(%s); return !!(n && n.offsetParent); })()"
                                          % json.dumps(sel)), sel)
                self.assertIn("greeted", b.js("document.querySelector('.plugin-page[data-plugin=hello] .plugin-page-body').textContent"))
                self.assertEqual(b.js(HEADER_ROWS)["overflow"], False)
                b.shot("hello-page-%d-%s" % (w, scheme))

    def resize(self, w):
        """The loaded page at another width of the same JavaScript band
        (tests/width_bands.py), then what load() does after loading: the
        widest counts and a refit."""
        b = self.b
        width_bands.resize(b, w)
        b.js(BIG_COUNTS)
        b.js(REFIT)

    def test_link_follows_the_width_rules(self):
        # A fresh load at the first width of each JavaScript band, a resize
        # for the others in it (tests/width_bands.py): 30 loads, not 72.
        # The link-hiding below is undone by REFIT (fit() starts again from
        # no step and clears plugin-nav-nofit), so each width starts as a
        # load would leave it.
        b = self.b
        seen = {}
        widths = (390, 641, 700, 768, 900, 1023, 1024, 1280, 1440, 1600, 1700, 1920)
        for touch in (False, True):
            for path in ("/", "/hello", "/squads"):
                for w, fresh in width_bands.steps(widths):
                    with self.subTest(touch=touch, width=w, path=path):
                        if fresh:
                            self.load(w, path, touch)
                        else:
                            self.resize(w)
                        rows = b.js(HEADER_ROWS)
                        b.js("document.querySelectorAll('header.top a.plugin-nav').forEach(a => a.classList.add('plugin-nav-nofit')), 1")
                        without = b.js(HEADER_ROWS)
                        b.js(REFIT)
                        self.assertEqual(rows, b.js(HEADER_ROWS))
                        self.assertEqual(rows["rows"], without["rows"])  # never a second row
                        self.assertFalse(rows["overflow"])
                        seen[(touch, w, path)] = b.js(LINK_SHOWN)
        # It shows where there is room (wide windows, the tablet fold). From
        # 1024 px the row's later items give way for it, so it is the same
        # on the Board as on Squads (header-and-shortcut-help-leftovers;
        # it was hidden on the crowded 1024-1599 px Board row before).
        self.assertTrue(seen[(False, 1920, "/")], seen)
        for touch in (False, True):
            for w in (1024, 1280, 1440, 1600, 1700, 1920):
                self.assertEqual(seen[(touch, w, "/")], seen[(touch, w, "/squads")], (touch, w))

    def test_command_menu_and_back(self):
        b = self.b
        self.load(1280, "/")
        b.js("document.activeElement && document.activeElement.blur(), 1")
        b.js("document.getElementById('cmdk-open').click(), 1")
        b.wait("!!document.querySelector('dialog[open]')")
        b.js("(() => { const i = document.querySelector('dialog[open] input'); i.value = 'go to hello';"
             " i.dispatchEvent(new Event('input', {bubbles: true})); return 1; })()")
        b.wait("[...document.querySelectorAll('dialog[open] [role=option]')].some(o => o.textContent.includes('Go to Hello'))")
        b.key("Enter")
        b.wait("location.pathname === '/hello'")
        b.wait("document.activeElement && document.activeElement.textContent === 'Hello'")
        b.js("document.getElementById('nav-board').click(), 1")
        b.wait("location.pathname === '/' && !document.documentElement.classList.contains('view-plugin')")
        self.assertTrue(b.js("!!document.getElementById('board').offsetParent"))
