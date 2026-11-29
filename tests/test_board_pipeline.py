"""The board's pipeline (docs/design/pass-2.md, task design-board-pipeline):
the sprint band as the strip's floor, in the lanes' order, with counts
inside its segments; the strip sticking with only the band in sight while
the lanes scroll; the burn-up folded until opened; three Needs you rows;
no "Review"/"Blocked" badge under a lane of that name; the empty board's
invitation; "In progress" on the phone's lane tab.

The static checks always run. The Chrome checks run with
PM_BROWSER_TESTS=1 on the seeded demo board of scripts/surface_shots.py
(scripts/theme_audit.py's served_board(): a temp DB and home, headless
Chrome), which also has an empty project."""
import contextlib
import json
import os
import pathlib
import sys
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
STATIC = ROOT / "pmtool" / "static"


def read(rel):
    return (STATIC / rel).read_text(encoding="utf-8")


class TestPipelineStatic(unittest.TestCase):
    def test_band_follows_the_lanes_order(self):
        css = read("css/020-sprint.css")
        for status, n in (("backlog", 0), ("in_progress", 1), ("review", 2), ("blocked", 3), ("done", 4)):
            with self.subTest(status=status):
                self.assertRegex(css, r"\.sprint-bar \.seg\.%s[^{]*\{ order: %d; \}" % (status, n))

    def test_segments_carry_their_words(self):
        js = read("sprint.js")
        self.assertIn('var s = el("span", "seg-label");', js)
        self.assertIn('s.append(segLabel(n, LABEL[k]));', js)
        # Rebuilt only when a count changed.
        self.assertIn("if (sig === barSig && bar.childNodes.length === segs.length) return;", js)
        css = read("css/020-sprint.css")
        for name in ("seg-backlog", "seg-progress", "seg-review", "seg-blocked", "seg-done"):
            with self.subTest(container=name):
                self.assertIn("container: %s / inline-size;" % name, css)
                self.assertIn("@container %s (max-width:" % name, css)

    def test_strip_sticks_with_the_band_in_sight(self):
        js = read("sprint.js")
        self.assertIn('strip.style.setProperty("--strip-h", h + "px");', js)
        self.assertIn("bind: bindStick", js)
        css = read("css/020-sprint.css")
        self.assertIn("top: calc(var(--top-h, 64px) + var(--band-pin) - var(--strip-h, 100vh));", css)
        self.assertIn(":root:not([data-simple]) main .wrap:has(> .sprint-strip:not([hidden]))", css)

    def test_burnup_starts_folded(self):
        js = (ROOT / "pmtool/plugins/builtin/burnup/static/burnup.js").read_text(encoding="utf-8")
        self.assertIn("return getPref(PREF_KEY, false) === true;", js)
        self.assertIn('id="burnup-toggle" aria-expanded="false"', read("index.html"))

    def test_lane_badge_hidden_only_in_its_own_lane(self):
        css = read("css/040-board.css")
        self.assertIn('#board:not([data-layout="list"]) > .lane.review > .card .head > .needs-badge[data-reason="review"]', css)
        self.assertIn('#board:not([data-layout="list"]) > .lane.blocked > .card .head > .needs-badge[data-reason="blocked"] { display: none; }', css)

    def test_invitation_copy(self):
        js = read("board-invite.js")
        self.assertIn('el("h2", null, "No tasks yet")', js)
        self.assertIn('"Ask the PM for the first ones, or write one yourself."', js)
        self.assertIn('el("button", "primary", "Ask the PM")', js)
        self.assertIn('el("button", null, "New task")', js)
        css = read("css/380-board-invite.css")
        self.assertIn(":root:not([data-simple]) .board-layout:has(> .board-invite:not([hidden])) > #board { display: none; }", css)

    def test_phone_tab_uses_the_lane_name(self):
        self.assertIn('in_progress: "In progress"', read("phone.js"))
        self.assertNotIn('"Doing"', read("phone.js"))


if os.environ.get("PM_BROWSER_TESTS") == "1":
    sys.path.insert(0, str(ROOT / "scripts"))
    import surface_shots  # noqa: E402  (adds the empty project to the demo seed)
    import theme_audit as ta  # noqa: E402

    H = {}

    def setUpModule():
        st = contextlib.ExitStack()
        H["stack"] = st
        cdp, base = st.enter_context(ta.served_board(n_tasks=30, hello=False))
        H["pg"] = ta.Page(cdp, base)
        H["cdp"] = cdp

    def tearDownModule():
        H["stack"].close()

    def size(w, h=900, mobile=False):
        H["cdp"].call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=mobile)
        H["cdp"].call("Emulation.setTouchEmulationEnabled", enabled=mobile)
        time.sleep(0.3)

    def board(w=1440, h=900, mobile=False):
        size(w, h, mobile)
        ta._board(H["pg"])
        time.sleep(0.3)

    def empty(w=1440, h=900, mobile=False):
        size(w, h, mobile)
        surface_shots._empty(H["pg"])
        H["pg"].wait("!document.getElementById('board-invite')?.hidden", 5)

    ORDER = ["backlog", "in_progress", "review", "blocked", "done"]
    LEFTS = ("(() => { const o = {}; for (const s of %s) {"
             " const g = document.querySelector('#sprint-bar .seg.' + s);"
             " const l = document.querySelector('#board > .lane.' + s);"
             " o[s] = [g ? g.getBoundingClientRect().left : null, l ? l.getBoundingClientRect().left : null]; }"
             " return o; })()" % json.dumps(ORDER))

    class TestPipelineInChrome(unittest.TestCase):
        def setUp(self):
            # A test below turns Simple view on in the page only.
            H["pg"].js("(() => { document.documentElement.removeAttribute('data-simple'); return 1; })()")

        def test_lanes_start_in_the_first_screen(self):
            board()
            top = H["pg"].js("Math.round(document.getElementById('board').getBoundingClientRect().top + scrollY)")
            self.assertLess(top, 500)

        def test_band_and_lanes_read_in_one_order(self):
            board()
            lefts = H["pg"].js(LEFTS)
            bands = [lefts[s][0] for s in ORDER]
            lanes = [lefts[s][1] for s in ORDER]
            self.assertNotIn(None, bands)
            self.assertEqual(bands, sorted(bands))
            self.assertEqual(lanes, sorted(lanes))
            # Every segment's words show at 1440 on the demo board.
            shown = H["pg"].js("[...document.querySelectorAll('#sprint-bar .seg-name')]"
                               ".every(n => n.getClientRects().length > 0)")
            self.assertTrue(shown)

        def test_band_stays_in_sight_while_the_lanes_scroll(self):
            board()
            H["pg"].js("(() => { scrollTo(0, 600); return 1; })()")
            time.sleep(0.4)
            m = H["pg"].js("(() => { const b = document.getElementById('sprint-bar').getBoundingClientRect();"
                           " const top = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--top-h'));"
                           " return [b.top, b.bottom, top, scrollY]; })()")
            self.assertGreater(m[3], 0)
            self.assertGreaterEqual(m[0], m[2])
            self.assertLessEqual(m[1], m[2] + 40)

        def test_burnup_folded_then_kept_open(self):
            board()
            pg = H["pg"]
            self.assertEqual(pg.js("document.getElementById('burnup-toggle').getAttribute('aria-expanded')"), "false")
            self.assertTrue(pg.js("document.getElementById('burnup-body').hidden"))
            pg.click_sel("#burnup-toggle")
            pg.wait("!document.getElementById('burnup-body').hidden")
            time.sleep(0.8)  # the pref's PUT
            board()
            pg.wait("!document.getElementById('burnup-body').hidden")
            pg.click_sel("#burnup-toggle")
            pg.wait("document.getElementById('burnup-body').hidden")
            time.sleep(0.8)

        def test_needs_strip_shows_three_rows(self):
            board()
            n = H["pg"].js("document.querySelectorAll('.needs-list > li:not([hidden])').length")
            self.assertEqual(n, 3)

        def test_no_status_badge_under_its_own_lane(self):
            board()
            pg = H["pg"]
            self.assertFalse(pg.js("[...document.querySelectorAll('#board > .lane.review .needs-badge[data-reason=review],"
                                   " #board > .lane.blocked .needs-badge[data-reason=blocked]')]"
                                   ".some(n => n.getClientRects().length > 0)"))
            # The Needs you strip keeps saying why.
            self.assertTrue(pg.js("[...document.querySelectorAll('.needs-strip .needs-badge')]"
                                  ".some(n => n.getClientRects().length > 0)"))

        def test_no_horizontal_overflow(self):
            for w in (390, 641, 800, 1023, 1024, 1280, 1440, 1600):
                for mode in ("light", "dark"):
                    with self.subTest(width=w, mode=mode):
                        H["cdp"].call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": mode}])
                        board(w, 900, w <= 640)
                        self.assertLessEqual(H["pg"].js("document.documentElement.scrollWidth"), w)
            H["cdp"].call("Emulation.setEmulatedMedia", features=[])

        def test_empty_project_invites(self):
            pg = H["pg"]
            for w, mobile in ((1440, False), (390, True)):
                with self.subTest(width=w):
                    empty(w, 900, mobile)
                    self.assertIn("No tasks yet", pg.js("document.getElementById('board-invite').innerText"))
                    self.assertFalse(pg.js("document.getElementById('board').getClientRects().length > 0"))
                    self.assertLessEqual(pg.js("document.documentElement.scrollWidth"), w)
            size(1440)
            surface_shots._empty(pg)
            pg.wait("!document.getElementById('board-invite').hidden", 5)
            # A poll's render keeps the focused button.
            pg.js("(() => { document.getElementById('board-invite-create').focus(); return 1; })()")
            pg.js("import('/board.js').then(m => (m.render(), 1))")
            time.sleep(0.3)
            self.assertEqual(pg.js("document.activeElement.id"), "board-invite-create")
            pg.click_sel("#board-invite-ask")
            pg.wait("document.getElementById('ask').open", 5)
            pg.press("Escape", "Escape", 27)
            pg.wait("!document.getElementById('ask').open", 5)
            time.sleep(0.3)
            pg.click_sel("#board-invite-create")
            pg.wait("document.getElementById('create').open", 5)
            pg.press("Escape", "Escape", 27)
            pg.wait("!document.getElementById('create').open", 5)

        def test_simple_view_keeps_lanes_and_no_pin(self):
            pg = H["pg"]
            empty()
            pg.js("(() => { document.documentElement.setAttribute('data-simple', ''); return 1; })()")
            time.sleep(0.2)
            self.assertFalse(pg.js("document.getElementById('board-invite').getClientRects().length > 0"))
            self.assertTrue(pg.js("document.getElementById('board').getClientRects().length > 0"))
            board()
            pg.js("(() => { document.documentElement.setAttribute('data-simple', ''); return 1; })()")
            time.sleep(0.2)
            self.assertEqual(pg.js("getComputedStyle(document.getElementById('sprint-strip')).position"), "static")


if __name__ == "__main__":
    unittest.main()
