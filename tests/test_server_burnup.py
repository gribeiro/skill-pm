"""``GET /api/x/burnup`` and the board's burn-up graph: the built-in
plugin ``burnup`` (pmtool/plugins/builtin/burnup/, its module served as
/x/burnup/burnup.js)."""

import json
import re

from pmtool import burnup, db
from tests.test_server import ServerTestCase

# Served by the built-in plugin while it is mounted (default).
JS = "/x/burnup/burnup.js"
CSS = "/x/burnup/burnup.css"


class TestBurnupEndpoint(ServerTestCase):
    def setUp(self):
        super().setUp()
        conn = db.connect()
        db.add_sprint(conn, "alpha", "S1")
        db.add_sprint(conn, "alpha", "S2")
        db.update_task(conn, "alpha", "api", sprint="S1")
        db.start_sprint(conn, "alpha", "S1")
        db.update_task(conn, "alpha", "api", status="in_progress")
        db.update_task(conn, "alpha", "ui", sprint="S1")
        db.close_sprint(conn, "alpha", "S1", carry_to="S2")
        db.start_sprint(conn, "alpha", "S2")
        conn.close()

    def expected(self, sprint):
        conn = db.connect()
        try:
            return json.loads(json.dumps(burnup.burnup(conn, "alpha",
                                                       sprint)))
        finally:
            conn.close()

    def test_named_closed_sprint(self):
        data = self.get("/api/x/burnup?project=alpha&sprint=S1")
        self.assertEqual(data, self.expected("S1"))
        self.assertEqual((data["sprint"], data["status"]), ("S1", "closed"))
        # Both tasks were carried to S2 at close, and still count for S1.
        self.assertEqual(data["totals"],
                         {"scope": 2, "started": 1, "completed": 0})
        self.assertIsNotNone(data["ideal"])
        self.assertEqual(self.get("/api/x/burnup?project=alpha&sprint=%20S1"),
                         data)

    def test_default_is_the_active_sprint(self):
        for q in ("", "&sprint=", "&sprint=%20"):
            data = self.get("/api/x/burnup?project=alpha" + q)
            self.assertEqual((data["sprint"], data["status"]),
                             ("S2", "active"))
            self.assertEqual(data["points"][-1]["scope"], 2)
            self.assertEqual(set(data["points"][0]),
                             {"t", "scope", "started", "completed"})
            self.assertIn(data["unit"], ("minute", "hour", "day"))

    def test_errors(self):
        for q, status in (("", 400), ("?project=ghost", 404),
                          ("?project=alpha&sprint=nope", 404),
                          ("?project=alpha&sprint=all", 400),
                          ("?project=beta", 400)):
            with self.subTest(q=q):
                data = self.get("/api/x/burnup" + q, status=status)
                self.assertIn("error", data)
        self.get("/api/x/burnup/alpha", status=404)

    def test_post_is_not_allowed(self):
        resp, _ = self.request("POST", "/api/x/burnup?project=alpha", body={},
                               headers={"Content-Type": "application/json"})
        self.assertIn(resp.status, (404, 405))


class TestBurnupStatic(ServerTestCase):
    def test_section_sits_in_the_sprint_strip_and_starts_hidden(self):
        _, html = self.request("GET", "/")
        strip = re.search(rb'<section class="sprint-strip".*?</section>\s*'
                          rb'<section class="needs-strip"', html, re.S)
        self.assertIsNotNone(strip)
        m = re.search(rb'<section[^>]*\bid="burnup"[^>]*>', strip.group(0))
        self.assertIsNotNone(m)
        self.assertIn(b"hidden", m.group(0))
        self.assertIn(b'id="burnup-summary"', strip.group(0))
        # The fold toggle is a real button that says what it controls.
        b = re.search(rb'<button[^>]*\bid="burnup-toggle"[^>]*>', html)
        self.assertIsNotNone(b)
        # Folded until opened (pass-2.md section 7).
        self.assertIn(b'aria-expanded="false"', b.group(0))
        self.assertIn(b'aria-controls="burnup-body"', b.group(0))

    def test_module_exports_and_wiring(self):
        _, js = self.request("GET", JS)
        for name in (b"renderBurnup", b"onEvents", b"bindBurnup",
                     b"summary", b"mount"):
            self.assertIn(b"export function " + name, js)
        self.assertIn(b'board.api("GET", "?project="', js)
        # Inline SVG from DOM calls, with a text alternative and a table.
        self.assertIn(b"createElementNS(SVG", js)
        self.assertIn(b'"aria-labelledby": "burnup-summary"', js)
        # The table sits in an .sr-only box: an .sr-only table keeps its
        # rows' height and stretched the page (board-main-scroll-empty-space).
        self.assertIn(b'var box = el("div", "sr-only"), t = el("table");', js)
        self.assertNotIn(b'el("table", "sr-only")', js)
        # The fold choice is a pref (prefs.js), the same in every browser;
        # folded until the user opens it (pass-2.md section 7).
        self.assertIn(b'getPref(PREF_KEY, false) === true', js)
        self.assertIn(b"setPref(PREF_KEY, open)", js)
        self.assertNotIn(b"localStorage", js)
        # The legend tells the lines apart by dash, not only by colour.
        self.assertRegex(js, rb'key: "started", label: "Started", '
                             rb'dash: "[0-9 ]+"')
        # sprint.js calls the plugins' sprint strip hook, if plugins.js is
        # there; burnup.js registers its renderer, fold toggle and events.
        _, sprint = self.request("GET", "/sprint.js")
        self.assertNotIn(b"/burnup.js", sprint)
        self.assertIn(b"if (ui.renderSprintPlugins) "
                      b"ui.renderSprintPlugins(sc.sprint, inSquad);", sprint)
        _, js = self.request("GET", JS)
        self.assertIn(b"board.sprintStrip(renderBurnup);", js)
        self.assertIn(b"board.onEvents(onEvents);", js)
        self.assertIn(b"var unbind = bindBurnup();", js)

    def test_series_lines_use_contrast_checked_tokens(self):
        css = self.request("GET", CSS)[1]
        for cls, token in ((b"scope", b"muted"), (b"started", b"focus"),
                           (b"completed", b"accent"), (b"ideal", b"border")):
            self.assertRegex(css, rb"\.burnup \.line\." + cls +
                             rb" \{ stroke: var\(--" + token + rb"\)")
