"""The board's static files: the page script is split into ES modules."""
import json
import os
import re
import unittest

from pmtool import server
from tests import board_files
from tests.test_server import ServerTestCase

# Worked out from static/ like the server does (tests/board_files.py).
MODULES, SCRIPTS = board_files.MODULES, board_files.SCRIPTS
MAX_LINES = 400
# Imports and re-exports (core.js is a facade of `export { ... } from`).
IMPORT_RE = re.compile(rb'^(?:import\b|export\s*\{)[^;]*?\bfrom\s+"([^"]+)";',
                       re.M | re.S)
# Imports for their side effects only: app.js's `import "/modules.js";`.
BARE_IMPORT_RE = re.compile(rb'^import\s+"([^"]+)";', re.M)
GENERATED = "modules.js"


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
                         sorted("/" + m for m in MODULES + SCRIPTS
                                + (GENERATED,)))

    def test_imports_resolve_to_served_modules(self):
        seen = set()
        for name in MODULES + (GENERATED,):
            _, js = self.request("GET", "/" + name)
            targets = IMPORT_RE.findall(js) + BARE_IMPORT_RE.findall(js)
            if name == GENERATED:
                # The server's /modules.js imports every module but app.js.
                self.assertEqual(sorted(t.decode().lstrip("/")
                                        for t in targets),
                                 sorted(MODULES[1:]))
            for target in targets:
                with self.subTest(module=name, imports=target):
                    self.assertTrue(target.startswith(b"/"), target)
                    resp, _ = self.request("GET", target.decode())
                    self.assertEqual(resp.status, 200)
                    seen.add(target.decode().lstrip("/"))
        # Every module is reached (app.js -> modules.js -> the rest), and
        # nothing imports app.js.
        self.assertEqual(seen, set(MODULES[1:]) | {GENERATED})

    def test_modules_stay_small(self):
        for name in MODULES + SCRIPTS:
            with open(os.path.join(server.STATIC_DIR, name),
                      encoding="utf-8") as f:
                lines = f.read().count("\n")
            with self.subTest(module=name, lines=lines):
                self.assertLessEqual(lines, MAX_LINES)


class TestFeatureRegistry(unittest.TestCase):
    """Modules wire themselves with feature() (state.js); app.js runs the
    hooks in `order`. The features that app.js used to wire by hand keep
    their old relative order (new ones may slot in between)."""

    def subsequence(self, names, expected):
        got = [n for n in names if n in expected]
        self.assertEqual(got, list(expected))

    def test_bind_order(self):
        self.subsequence(board_files.chain(), (
            "board", "closed", "squads", "detail", "runs", "feed", "filter",
            "keys", "phone", "cmdk", "undo", "quick", "create"))

    def test_hook_chains(self):
        self.subsequence(board_files.chain("onEvents"),
                         ("runs", "feed", "detail"))
        self.subsequence(board_files.chain("render"),
                         ("board", "feed", "filter"))
        self.assertIn("runs", board_files.chain("taskFetched"))

    def test_app_js_wires_through_the_registry(self):
        app = board_files.read("app.js")
        self.assertIn('import "/modules.js";', app)
        self.assertIn('features("bind").forEach', app)
        for key in ("onEvents", "render", "taskFetched"):
            self.assertIn('%s: chain("%s")' % (key, key), app)
        # No feature module is imported by name (they register themselves).
        self.assertEqual(re.findall(r'from "/([\w-]+)\.js"', app),
                         ["core", "reconcile"])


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
        _, js = self.request("GET", "/state.js")
        m = re.search(rb"export function needsYou\(t\) \{(.*?)\n\}", js,
                      re.S)
        self.assertIsNotNone(m)
        body = m.group(1)
        for part in (b'"done"', b'"blocked"', b't.owner === "you"',
                     b"isEscalation(t)"):
            self.assertIn(part, body)
        # In review only when owned by you: no rule of its own for review
        # (needs-you-count-follows-owner-rule).
        self.assertNotIn(b'"review"', body)
        m = re.search(rb"export function isEscalation\(t\) \{(.*?)\n\}", js,
                      re.S)
        self.assertIsNotNone(m)
        for part in (b'"blocked"', b'"pm"'):
            self.assertIn(part, m.group(1))

    def test_escalation_badge_on_cards_and_in_the_sheet(self):
        _, js = self.request("GET", "/needs.js")
        self.assertIn(b"export function escalationBadge(t)", js)
        self.assertIn(b'"Escalation: waiting on the PM"', js)
        self.assertIn(b'el("span", "escalation-badge", "Escalation")', js)
        _, board = self.request("GET", "/board.js")
        self.assertIn(b"escalationBadge(t)", board)
        _, detail = self.request("GET", "/detail.js")
        self.assertIn(b"ESCALATION_TITLE", detail)
        self.assertIn(b'"escalation"', detail)
        css = self.board_css()
        self.assertIn(b'.needs-badge[data-reason="escalation"]', css)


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
        for text in (b'"Run " + i.run + ","',  # pass 2: no " · " in page text
                     b'"Last run failed"', b'"Rework "'):  # sentence case
            self.assertIn(text, js)

    def test_hooks_are_wired(self):
        _, poll = self.request("GET", "/poll.js")
        self.assertIn(b"if (ui.onEvents) ui.onEvents(events);", poll)
        # runs.js and the Activity feed both get each poll's events.
        self.assertEqual(board_files.chain("onEvents")[:2], ["runs", "feed"])
        self.assertIn("bind: bindRuns", board_files.features()["runs"][2])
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
        # The visible count updates at once; sprint.js copies it into a
        # hidden live region, at most once every 10 s.
        self.assertEqual(re.findall(rb'<[^>]*\baria-live=[^>]*>', html),
                         [b'<span class="sr-only" id="sprint-live" aria-live="polite">'])
        self.assertIn(b'<span id="sprint-done"></span>', html)
        _, sprint = self.request("GET", "/sprint.js")
        self.assertIn(b"LIVE_MS = 10000", sprint)
        self.assertIn(b'var live = $("sprint-live");', sprint)
        # /squads's summary is its page head's sentence (it left the header
        # row in design-page-heads-meta), and is not live.
        self.assertIn(b'<p class="page-head-sub" id="squads-summary"></p>', html)
        self.assertNotIn(b'id="summary"', html)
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
        self.assertIn("ui: { renderSprint: renderSprint }",
                      board_files.features()["sprint"][2])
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
        css = board_files.css()
        start = css.index("/* Sprint strip")
        self.assertLess(css.index("/* Header */"), start)
        self.assertLess(start, css.index("/* Board */"))


class TestActivityFeed(ServerTestCase):
    def test_feed_module_exports(self):
        _, js = self.request("GET", "/feed.js")
        for name in (b"describeEvent", b"eventParts", b"sentence", b"plain",
                     b"isAlert", b"onEvents", b"renderFeed", b"bindFeed"):
            with self.subTest(export=name):
                self.assertIn(b"export function " + name + b"(", js)
        # The first page is one fetch of the latest 50, shared with the
        # poll's starting cursor (first-events.js); then only the poll.
        self.assertIn(b"ui.firstEvents(p).then(", js)
        self.assertIn(b"var LIMIT = 50;", js)
        self.assertEqual(js.count(b'api("GET"'), 0)
        _, first = self.request("GET", "/first-events.js")
        self.assertIn(b'"/api/events?limit=" + FIRST_LIMIT', first)
        self.assertIn(b"export var FIRST_LIMIT = 50;", first)
        self.assertIn(b'"local-board"', js)
        self.assertIn(b'"Push failed"', js)

    def test_every_logged_kind_has_a_sentence(self):
        # Kinds the Python side logs with a literal name.
        pat = re.compile(r'(?:log_event|_log)\(\s*[\w.]+,\s*[\w.]+,\s*'
                         r'"([a-z_]+)"\s*,', re.S)
        kinds = set()
        pkg = os.path.dirname(server.STATIC_DIR)
        for dirpath, dirnames, files in os.walk(pkg):  # routes/ too
            dirnames[:] = [d for d in dirnames if d != "static"]
            for f in files:
                if f.endswith(".py"):
                    with open(os.path.join(dirpath, f), encoding="utf-8") as fh:
                        kinds.update(pat.findall(fh.read()))
        # Built from a variable: squad_runtime's "squad_" + kind, runs.py.
        kinds.update({"squad_launch", "squad_resume", "squad_exit",
                      "squad_stop", "run_start", "run_finish"})
        self.assertIn("board_edit", kinds)
        self.assertIn("push_failed", kinds)
        _, js = self.request("GET", "/feed.js")
        # Or registered with a sentence from a feature's own module, or
        # declared quiet there (no feed row: feed-quiet.js).
        registered = set()
        for name in MODULES:
            registered.update(re.findall(
                r'eventKind\("([a-z_]+)",[^;]*?\b(?:sentence:|quiet: true\b)',
                re.sub(r"(?m)^\s*//.*$", "", board_files.read(name)), re.S))
        for kind in sorted(kinds):
            with self.subTest(kind=kind):
                self.assertTrue(('case "%s":' % kind).encode() in js
                                or kind in registered, kind)

    def test_sheet_uses_the_feed_sentences(self):
        _, detail = self.request("GET", "/detail.js")
        self.assertIn(b'from "/feed.js"', detail)
        self.assertIn(b"sentence(", detail)
        self.assertNotIn(b"function describeEvent", detail)
        feed = board_files.features()["feed"][2]
        for part in ("bindFeed(ui.openDetail);", "render: renderFeed"):
            self.assertIn(part, feed)
        self.assertIn("openDetail: openDetail", board_files.features()["detail"][2])

    def test_panel_markup(self):
        _, html = self.request("GET", "/")
        m = re.search(rb'<button[^>]*\bid="activity-toggle"[^>]*>', html)
        self.assertIsNotNone(m)
        self.assertIn(b'aria-expanded="false"', m.group(0))
        self.assertIn(b'aria-controls="activity"', m.group(0))
        self.assertLess(html.index(b'id="needs"'),
                        html.index(b'id="activity-toggle"'))
        board = html.index(b'id="board"')
        aside = html.index(b'<aside class="activity" id="activity"')
        self.assertLess(board, aside)
        self.assertLess(aside, html.index(b'id="squads-view"'))
        self.assertIn(b'id="activity-list"', html)
        self.assertIn(b'id="activity-close"', html)


if __name__ == "__main__":
    unittest.main()
