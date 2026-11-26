"""The board's static files: the page script is split into ES modules."""
import json
import os
import re
import unittest

from pmtool import server
from tests.test_server import ServerTestCase

MODULES = ("app.js", "core.js", "board.js", "detail.js", "squads.js",
           "needs.js",
           "runs.js",
           "sprint.js")
# Classic scripts loaded with their own tag, outside the module graph.
SCRIPTS = ("stale.js",)
MAX_LINES = 400
IMPORT_RE = re.compile(rb'^import\b[^;]*?\bfrom\s+"([^"]+)";', re.M | re.S)


class TestBoardModules(ServerTestCase):
    def test_each_module_is_served_as_javascript(self):
        for name in MODULES:
            for method in ("GET", "HEAD"):
                with self.subTest(module=name, method=method):
                    resp, data = self.request(method, "/" + name)
                    self.assertEqual(resp.status, 200)
                    ctype = resp.getheader("Content-Type")
                    # Module scripts are refused without a JavaScript type.
                    self.assertRegex(ctype, r"^(text|application)/javascript"
                                            r"; charset=utf-8$")
                    self.assertEqual(resp.getheader("X-Content-Type-Options"),
                                     "nosniff")
                    if method == "GET":
                        self.assertTrue(data)
                        self.assertNotIn(b"innerHTML", data)

    def test_index_references_every_module(self):
        _, html = self.request("GET", "/")
        self.assertIn(b'<script type="module" src="/app.js"></script>', html)
        for name in MODULES[1:]:
            self.assertIn(('<link rel="modulepreload" href="/%s">' % name)
                          .encode(), html)
        # Every script in static/ is referenced, with an absolute path so the
        # page also works under /squad/<name>.
        on_disk = sorted(f for f in os.listdir(server.STATIC_DIR)
                         if f.endswith(".js"))
        self.assertEqual(on_disk, sorted(MODULES + SCRIPTS))
        refs = re.findall(rb'(?:src|href)="([^"]+\.js)"', html)
        self.assertEqual(sorted(r.decode() for r in refs),
                         sorted("/" + m for m in MODULES + SCRIPTS))

    def test_imports_resolve_to_served_modules(self):
        seen = set()
        for name in MODULES:
            _, js = self.request("GET", "/" + name)
            for target in IMPORT_RE.findall(js):
                with self.subTest(module=name, imports=target):
                    self.assertTrue(target.startswith(b"/"), target)
                    resp, _ = self.request("GET", target.decode())
                    self.assertEqual(resp.status, 200)
                    seen.add(target.decode().lstrip("/"))
        # app.js imports every other module, and nothing imports app.js.
        self.assertEqual(seen, set(MODULES[1:]))

    def test_modules_stay_small(self):
        for name in MODULES + SCRIPTS:
            with open(os.path.join(server.STATIC_DIR, name),
                      encoding="utf-8") as f:
                lines = f.read().count("\n")
            with self.subTest(module=name, lines=lines):
                self.assertLessEqual(lines, MAX_LINES)


class TestNeedsYouStrip(ServerTestCase):
    def test_strip_container_sits_above_the_lanes_and_starts_hidden(self):
        _, html = self.request("GET", "/")
        m = re.search(rb'<section[^>]*\bid="needs-strip"[^>]*>', html)
        self.assertIsNotNone(m)
        self.assertIn(b"hidden", m.group(0))
        self.assertIn(b'aria-labelledby="needs-strip-title"', m.group(0))
        self.assertLess(html.index(b'id="needs-strip"'),
                        html.index(b'id="board"'))

    def test_needs_module_exports_and_wiring(self):
        _, js = self.request("GET", "/needs.js")
        for name in (b"needsReason", b"byNeedsRank", b"renderNeedsStrip"):
            self.assertIn(b"export function " + name, js)
        for reason in (b'"Blocked"', b'"Review"', b'"Assigned to you"'):
            self.assertIn(reason, js)
        # The strip rows are real buttons that open the detail sheet.
        self.assertIn(b'el("button", "needs-row")', js)
        _, board = self.request("GET", "/board.js")
        self.assertIn(b'from "/needs.js"', board)
        self.assertIn(b"renderNeedsStrip(", board)

    def test_rank_matches_the_cli(self):
        from pmtool import cli
        _, js = self.request("GET", "/needs.js")
        m = re.search(rb"var RANK = \{([^}]*)\}", js)
        self.assertIsNotNone(m)
        rank = {k.decode(): int(v) for k, v in
                re.findall(rb"(\w+):\s*(\d+)", m.group(1))}
        self.assertEqual(rank, cli._NEEDS_YOU_RANK)

    def test_needs_you_rule_matches_the_cli(self):
        _, js = self.request("GET", "/core.js")
        m = re.search(rb"export function needsYou\(t\) \{(.*?)\n\}", js,
                      re.S)
        self.assertIsNotNone(m)
        body = m.group(1)
        for part in (b'"done"', b'"blocked"', b'"review"', b'"you"'):
            self.assertIn(part, body)


class TestRunBadges(ServerTestCase):
    def test_runs_module_exports(self):
        _, js = self.request("GET", "/runs.js")
        for name in (b"syncRuns", b"onEvents", b"runChips", b"runLabel",
                     b"showRuns", b"isRunEvent", b"bindRuns"):
            with self.subTest(export=name):
                self.assertIn(b"export function " + name + b"(", js)
        self.assertIn(b'"/api/stats?project="', js)
        # Refetch on the event kinds that change runs, rework or scope.
        for kind in (b"run_start", b"run_finish", b"status", b"sprint_"):
            self.assertIn(kind, js)
        for text in ('"running · run "'.encode("utf-8"),
                     b'"last run failed"', b'"rework "'):
            self.assertIn(text, js)

    def test_hooks_are_wired(self):
        _, core = self.request("GET", "/core.js")
        self.assertIn(b"if (ui.onEvents) ui.onEvents(events);", core)
        _, app = self.request("GET", "/app.js")
        self.assertIn(b"onEvents: onEvents", app)
        self.assertIn(b"bindRuns();", app)
        _, board = self.request("GET", "/board.js")
        for part in (b'from "/runs.js"', b"syncRuns();", b"runChips(t)",
                     b"runLabel(t)"):
            self.assertIn(part, board)
        _, detail = self.request("GET", "/detail.js")
        for part in (b'from "/runs.js"', b"showRuns(null);",
                     b"!isRunEvent(ev)", b"data.runs"):
            self.assertIn(part, detail)

    def test_sheet_has_a_hidden_runs_section_before_events(self):
        _, html = self.request("GET", "/")
        m = re.search(rb'<section[^>]*\bid="detail-runs-wrap"[^>]*>', html)
        self.assertIsNotNone(m)
        self.assertIn(b" hidden", m.group(0))
        self.assertIn(b'id="detail-runs"', html)
        self.assertLess(html.index(b'id="detail-runs-wrap"'),
                        html.index(b"Recent events"))


class TestSprintStrip(ServerTestCase):
    def test_strip_sits_before_the_needs_strip_and_starts_hidden(self):
        _, html = self.request("GET", "/")
        m = re.search(rb'<section[^>]*\bid="sprint-strip"[^>]*>', html)
        self.assertIsNotNone(m)
        self.assertIn(b" hidden", m.group(0))
        self.assertLess(html.index(b'id="sprint-strip"'),
                        html.index(b'id="needs-strip"'))
        for part in (b'id="sprint-done"', b'id="sprint-bar"',
                     b'id="sprint-legend"', b'id="sprint-stats"',
                     b'id="sprint-retro"'):
            self.assertIn(part, html)

    def test_one_aria_live_region_holding_the_done_text(self):
        _, html = self.request("GET", "/")
        self.assertEqual(re.findall(rb'<[^>]*\baria-live=[^>]*>', html),
                         [b'<span id="sprint-done" aria-live="polite">'])
        # The header summary stays for /squads only, and is not live.
        self.assertIn(b'<span class="summary" id="summary" hidden></span>',
                      html)
        for name in MODULES + SCRIPTS:
            _, js = self.request("GET", "/" + name)
            with self.subTest(module=name):
                self.assertNotIn(b"aria-live", js)
        _, board = self.request("GET", "/board.js")
        self.assertNotIn(b'$("summary")', board)

    def test_stats_come_from_runs_js_not_a_second_fetch(self):
        _, runs = self.request("GET", "/runs.js")
        self.assertIn(b"export function statsPayload(project)", runs)
        _, js = self.request("GET", "/sprint.js")
        self.assertIn(b'from "/runs.js"', js)
        self.assertIn(b"statsPayload(state.project)", js)
        self.assertNotIn(b"api(", js)
        self.assertNotIn(b"fetch(", js)
        self.assertIn(b"export function renderSprint(tasks, hide)", js)
        _, app = self.request("GET", "/app.js")
        self.assertIn(b"renderSprint: renderSprint", app)
        _, board = self.request("GET", "/board.js")
        self.assertEqual(board.count(b"ui.renderSprint("), 1)

    def test_fields_read_by_the_strip_exist_in_the_api(self):
        from pmtool import db
        conn = db.connect()
        db.add_sprint(conn, "alpha", "S1", goal="first")
        db.add_sprint(conn, "alpha", "S2")
        db.start_sprint(conn, "alpha", "S1")
        db.update_task(conn, "alpha", "api", sprint="S1")
        db.close_sprint(conn, "alpha", "S1")
        conn.close()
        _, js = self.request("GET", "/sprint.js")
        _, data = self.request("GET", "/api/sprints?project=alpha")
        s1 = [s for s in json.loads(data)["sprints"] if s["name"] == "S1"][0]
        self.assertEqual(s1["status"], "closed")
        self.assertTrue(s1["closed"])
        for key in ("carried", "carried_to", "blocked", "cycle_time_avg_s",
                    "rework"):
            with self.subTest(retro=key):
                self.assertIn(key, s1["retro"])
                self.assertIn(("r." + key).encode(), js)
        _, data = self.request("GET", "/api/stats?project=alpha&sprint=S1")
        totals = json.loads(data)["totals"]
        for key in ("avg_cycle_seconds", "success_rate", "rework_rate",
                    "ok_runs", "finished_runs", "reworked", "done", "total"):
            with self.subTest(totals=key):
                self.assertIn(key, totals)
                self.assertIn(("t." + key).encode(), js)

    def test_css_block_follows_the_header_rules(self):
        with open(os.path.join(server.STATIC_DIR, "app.css"),
                  encoding="utf-8") as f:
            css = f.read()
        start = css.index("/* Sprint strip")
        self.assertLess(css.index("/* Header */"), start)
        self.assertLess(start, css.index("/* Board */"))


if __name__ == "__main__":
    unittest.main()
