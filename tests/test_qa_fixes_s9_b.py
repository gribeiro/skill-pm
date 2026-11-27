"""Regression tests for the second batch of Sprint 9 QA bugs
(task qa-fixes-s9-b): relation messages and rules, the transcript tail
for a task without runs, one Activity row per board quick edit, and the
board server staying quiet when a browser drops a connection."""
import contextlib
import http.client
import io
import json
import os
import socket
import struct
import threading
import time
import unittest
from unittest import mock

from pmtool import db, relations, server
from tests.test_server import ServerTestCase


class RelCase(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "p")
        for s in ("d1", "d2", "par", "c1", "c2", "c3", "orig"):
            db.add_task(self.conn, "p", s, s.upper())

    def t(self, slug):
        return db.get_task(self.conn, "p", slug)

    def events(self, slug, kind):
        return [e["data"] for e in db.list_events(
            self.conn, "p", task_id=db.task_id("p", slug))
            if e["kind"] == kind]


class TestReverseDuplicateMessage(RelCase):
    """qa-bug-relate-reverse-duplicate-message"""

    def test_reverse_duplicate_names_the_cycle(self):
        relations.relate(self.conn, "p", "d1", "duplicate", "d2")
        with self.assertRaises(ValueError) as cm:
            relations.relate(self.conn, "p", "d2", "duplicate", "d1")
        msg = str(cm.exception)
        self.assertNotIn("d2 a duplicate of d2", msg)
        self.assertEqual(msg, "d1 is already a duplicate of d2, so d2 can't "
                              "be a duplicate of d1 (that would be a cycle)")
        self.assertEqual(self.t("d2")["status"], "backlog")

    def test_chain_still_suggests_the_original(self):
        relations.relate(self.conn, "p", "d1", "duplicate", "d2")
        with self.assertRaises(ValueError) as cm:
            relations.relate(self.conn, "p", "orig", "duplicate", "d1")
        self.assertIn("mark orig a duplicate of d2 instead",
                      str(cm.exception))


class TestDuplicateParent(RelCase):
    """marking-a-parent-with-open-sub-tasks-a-duplicate"""

    def setUp(self):
        super().setUp()
        for c in ("c1", "c2", "c3"):
            relations.set_parent(self.conn, "p", c, "par")
        db.update_task(self.conn, "p", "c3", status="done")

    def test_refused_without_force_naming_open_children(self):
        with self.assertRaises(ValueError) as cm:
            relations.relate(self.conn, "p", "par", "duplicate", "orig")
        msg = str(cm.exception)
        self.assertIn("par has 2 open sub-tasks (c1, c2)", msg)
        self.assertIn("--force", msg)
        self.assertNotIn("c3", msg)
        self.assertEqual(self.t("par")["status"], "backlog")
        self.assertEqual(self.t("c1")["parent"], "par")
        self.assertIsNone(self.t("par")["duplicate_of"])

    def test_force_makes_open_children_top_level(self):
        t = relations.relate(self.conn, "p", "par", "duplicate", "orig",
                             force=True, source="local-board")
        self.assertEqual((t["status"], t["duplicate_of"]), ("done", "orig"))
        for c in ("c1", "c2"):
            self.assertIsNone(self.t(c)["parent"])
            self.assertEqual(self.events(c, "parent_set")[0], {
                "parent": None, "old": "par",
                "reason": "parent marked duplicate", "other": "orig",
                "source": "local-board"})
        # A done sub-task stays where it was, as history.
        self.assertEqual(self.t("c3")["parent"], "par")
        self.assertEqual([c["slug"] for c in t["children"]], ["c3"])

    def test_blockers_list_it(self):
        self.assertEqual(
            relations.duplicate_blockers(self.conn, "p", self.t("par")),
            ["par has 2 open sub-tasks (c1, c2), which would become "
             "top-level tasks"])


class TestDuplicateParentRoute(ServerTestCase):
    def test_409_then_force(self):
        self.post("/api/relations/alpha/ui/parent", {"parent": "api"})
        orig = "orig"
        rc, _, err = self.pm("-p", "alpha", "task", "add", orig, "Original")
        self.assertEqual(rc, 0, err)
        resp, data = self.request("POST", "/api/relations/alpha/api",
                                  body={"kind": "duplicate", "other": orig})
        self.assertEqual(resp.status, 409, data)
        self.assertEqual(json.loads(data)["blockers"], [
            "api has 1 open sub-task (ui), which would become a top-level "
            "task"])
        t = self.post("/api/relations/alpha/api", {
            "kind": "duplicate", "other": orig, "force": True})
        self.assertEqual(t["status"], "done")
        self.assertIsNone(self.get("/api/tasks/alpha/ui")["task"]["parent"])


class TestDuplicateParentFeed(unittest.TestCase):
    def test_feed_sentence(self):
        from tests import board_files
        js = board_files.read("relations.js")
        self.assertIn('d.reason === "parent marked duplicate"', js)
        self.assertIn(" was marked a duplicate of ", js)


class TestDroppedConnections(ServerTestCase):
    """board-server-prints-full-tracebacks-when-a-brows: a browser that
    drops a request is a normal disconnect, not a traceback; real errors
    still print one."""

    def stderr_of(self, fn):
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            fn()
            # The handler thread can finish after the client: wait for it
            # (a fixed pause was too short on a loaded machine).
            deadline = time.monotonic() + 30
            while any("process_request_thread" in t.name and t.is_alive()
                      for t in threading.enumerate()):
                self.assertLess(time.monotonic(), deadline, "handler stuck")
                time.sleep(0.01)
        return buf.getvalue()

    def raw_get(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        self.addCleanup(conn.close)
        try:
            conn.request("GET", "/api/projects", headers={"Host": self.host})
            conn.getresponse().read()
        except (http.client.HTTPException, OSError):
            pass

    def test_broken_pipe_while_writing_the_reply(self):
        with mock.patch.object(server.BoardHandler, "_send", side_effect=
                               BrokenPipeError(32, "Broken pipe")):
            err = self.stderr_of(self.raw_get)
        self.assertNotIn("Traceback", err)
        self.assertNotIn("BrokenPipeError", err)
        self.get("/api/projects")  # still serving

    def test_reset_while_reading_the_request(self):
        with mock.patch.object(server.BoardHandler, "handle_one_request",
                               side_effect=ConnectionResetError(
                                   54, "Connection reset by peer")):
            err = self.stderr_of(self.raw_get)
        self.assertEqual(err, "")

    def test_real_errors_still_print(self):
        with mock.patch.object(server.BoardHandler, "handle_one_request",
                               side_effect=RuntimeError("boom")):
            err = self.stderr_of(self.raw_get)
        self.assertIn("Traceback", err)
        self.assertIn("RuntimeError: boom", err)

    def test_real_drop_mid_reply(self):
        conn = db.connect(self.dbfile)
        for i in range(200):
            db.add_task(conn, "alpha", "big%d" % i, "T" * 200,
                        detail="x" * 2000)
        conn.close()

        def drop():
            for _ in range(4):
                s = socket.create_connection(("127.0.0.1", self.port))
                s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024)
                s.sendall(("GET /api/tasks?project=alpha HTTP/1.1\r\n"
                           "Host: %s\r\n\r\n" % self.host).encode())
                time.sleep(0.05)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER,
                             struct.pack("ii", 1, 0))
                s.close()
        err = self.stderr_of(drop)
        self.assertNotIn("Traceback", err)


class TestBoardEditOneRow(ServerTestCase):
    """activity-shows-two-rows-for-every-board-quick-ed: the edit's own
    update/status event says ``via: "board_edit"``, so the feed shows the
    board_edit row only; ``pm log`` keeps both."""

    def events(self):
        return self.get("/api/events?project=alpha&limit=10")["events"]

    def test_update_is_marked(self):
        self.post("/api/tasks/alpha/ui", {"priority": "P0"})
        ev = self.events()
        self.assertEqual([e["kind"] for e in ev[-2:]],
                         ["update", "board_edit"])
        self.assertEqual(ev[-2]["data"], {
            "changes": {"priority": {"old": "P1", "new": "P0"}},
            "via": "board_edit"})
        self.assertNotIn("via", ev[-1]["data"])

    def test_status_edit_too(self):
        self.post("/api/tasks/alpha/ui", {"status": "in_progress"})
        st = [e for e in self.events() if e["kind"] == "status"]
        self.assertEqual(st[-1]["data"], {"from": "backlog",
                                         "to": "in_progress",
                                         "via": "board_edit"})

    def test_cli_update_is_not_marked(self):
        rc, _, err = self.pm("-p", "alpha", "task", "update", "ui",
                             "--priority", "P2")
        self.assertEqual(rc, 0, err)
        upd = [e for e in self.events() if e["kind"] == "update"]
        self.assertNotIn("via", upd[-1]["data"])

    def test_feed_rule(self):
        from tests import board_files
        js = board_files.read("feed-rows.js")
        self.assertIn('eventKind("update", { feed: notBoardEditTwin })', js)
        self.assertIn('eventKind("status", { feed: notBoardEditTwin })', js)


BROWSER = os.environ.get("PM_BROWSER_TESTS") == "1"
FETCH_LOG = ("(() => { window.__log = []; var f = window.fetch;"
             " window.fetch = function (u, o) { return f(u, o).then(function (r)"
             " { window.__log.push([String(u), r.status]); return r; }); }; })()")


class TestSheetTranscriptWiring(unittest.TestCase):
    def test_sheet_skips_tasks_without_runs(self):
        from tests import board_files
        js = board_files.read("transcript-board.js")
        body = js[js.index("function syncSheet"):js.index("function runsSig")]
        # The Runs table is hidden for a task without runs: no request then.
        self.assertLess(body.index("wrap.hidden"), body.index("/api/transcript/"))


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestSheetTranscriptInChrome(unittest.TestCase):
    """detail-sheet-logs-a-404-console-error-for-every: a task without
    runs doesn't ask for a transcript; one with runs still does."""

    @classmethod
    def setUpClass(cls):
        from tests.test_board_leftovers_3 import Browser
        cls.b = Browser(cls)
        cls.b.size(1280, 900)
        conn = db.connect(cls.b.db_path)
        try:
            from pmtool import runs
            slugs = sorted(t["slug"] for t in db.list_tasks(conn, "demo"))
            cls.with_runs = [s for s in slugs
                             if runs.list_runs(conn, "demo", s)]
            cls.without = [s for s in slugs if s not in cls.with_runs]
        finally:
            conn.close()

    def open_sheet(self, slug):
        b = self.b
        b.open("/?project=demo")
        b.js(FETCH_LOG)
        b.js("import('/core.js').then(c => c.ui.openDetail(c.state.tasks"
             ".filter(t => t.slug === %r)[0].id))" % slug)
        b.wait("document.getElementById('detail').open")
        b.wait("window.__log.some(e => e[0].indexOf('/api/tasks/demo/%s')"
               " >= 0)" % slug)
        time.sleep(0.8)
        return b.js("window.__log")

    def test_no_runs_no_request(self):
        self.assertTrue(self.without and self.with_runs)
        log = self.open_sheet(self.without[0])
        self.assertEqual([e for e in log if "/api/transcript/" in e[0]], [])
        self.assertEqual([e for e in log if e[1] >= 400], [])
        self.assertTrue(self.b.js(
            "document.getElementById('detail-transcript-wrap').hidden"))
        self.b.key("Escape")

    def test_task_with_runs_still_asks(self):
        log = self.open_sheet(self.with_runs[0])
        tx = [e for e in log if "/api/transcript/" in e[0]]
        self.assertTrue(tx, log)
        self.assertEqual({e[1] for e in tx}, {200})
        self.b.wait("!document.getElementById('detail-transcript-wrap')"
                    ".hidden")
        self.b.key("Escape")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestBoardEditFeedInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.test_board_leftovers_3 import Browser
        cls.b = Browser(cls)
        cls.b.size(1440, 900)

    def test_one_row_per_quick_edit(self):
        b = self.b
        b.open("/?project=demo")
        b.wait("document.querySelectorAll('#activity-list li').length > 1")
        slug, title = b.js("import('/core.js').then(c => { var t = c.state"
                           ".tasks.filter(t => t.status !== 'done' &&"
                           " t.priority !== 'P0')[0]; return [t.slug,"
                           " t.title]; })")
        b.js("import('/core.js').then(c => c.api('POST', '/api/tasks/demo/"
             "%s', {priority: 'P0'}))" % slug)
        b.wait("[...document.querySelectorAll('#activity-list li')].some("
               "li => li.textContent.indexOf('You edited') >= 0 &&"
               " li.textContent.indexOf(%r) >= 0)" % title, timeout=10)
        time.sleep(0.5)
        rows = b.js("[...document.querySelectorAll('#activity-list li')]"
                    ".map(li => li.textContent).filter(t => t.indexOf(%r)"
                    " >= 0 && t.indexOf('P0') >= 0)" % title)
        b.shot("feed-one-row")
        self.assertEqual(len(rows), 1, rows)
        self.assertIn("You edited", rows[0])


class TestSquadStripCss(unittest.TestCase):
    def test_folded_strip_hides_scope_words_visually(self):
        from tests import board_files
        css = board_files.css()
        i = css.index(".sprint-strip.compact #sprint-scope")
        self.assertIn("clip: rect(0 0 0 0)", css[i:i + 300])


def strip_prepare(conn):
    from pmtool import sprint_updates
    sprint_updates.add_sprint_update(conn, "demo", "Board polish", "at-risk",
                                     "Slipping a bit")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestSquadStripInChrome(unittest.TestCase):
    """qa-bug-squad-strip-sprint-name-390: the folded strip on
    /squad/web at 390 px shows the sprint name, light and dark."""

    @classmethod
    def setUpClass(cls):
        from tests.test_board_leftovers_3 import Browser
        cls.b = Browser(cls, prepare=strip_prepare)

    def strip(self, path, theme):
        b = self.b
        b.cdp.call("Emulation.setDeviceMetricsOverride", width=390,
                   height=844, deviceScaleFactor=1, mobile=True)
        b.cdp.call("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": theme}])
        b.open(path)
        b.wait("document.getElementById('sprint-name').textContent.length"
               " > 0 && document.getElementById('sprint-strip').classList"
               ".contains('compact')")
        time.sleep(0.3)
        b.shot("strip-%s-390-%s" % (path.split("?")[0].strip("/")
                                    .replace("/", "-") or "board", theme))
        return b.js("(() => { const e = document.getElementById("
                    "'sprint-name'); return [e.clientWidth, e.scrollWidth,"
                    " document.documentElement.scrollWidth]; })()")

    def test_squad_strip_name_readable(self):
        for theme in ("light", "dark"):
            with self.subTest(theme=theme):
                w, sw, page = self.strip("/squad/web?project=demo", theme)
                self.assertGreaterEqual(w / float(sw), 0.5, (w, sw))
                self.assertLessEqual(page, 390)

    def test_open_strip_still_says_in_this_squad(self):
        b = self.b
        self.strip("/squad/web?project=demo", "light")
        b.js("document.querySelector('.sprint-toggle').click()")
        b.wait("!document.getElementById('sprint-strip').classList"
               ".contains('compact')")
        self.assertEqual(b.js("document.getElementById('sprint-scope')"
                              ".getBoundingClientRect().width > 20"), True)


if __name__ == "__main__":
    unittest.main()
