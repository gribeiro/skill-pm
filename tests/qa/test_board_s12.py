"""QA of Sprint 12's board core in a real (headless) browser.

Run from the repo root:

    python3 -m unittest discover -s tests/qa -t . -p test_board_s12.py

Like tests/qa/test_board_s11.py: every test drives headless Chrome over
the DevTools protocol through ``scripts/qa/board_qa.py`` (a throwaway
PM_DB, ``pmtool.server.BoardServer`` on a free port, the fake assistant),
seeded by ``scripts/qa/s12_core_seed.py`` (Sprint 11's seed plus a
``metrics`` project with five closed sprints, a ``solo`` project with one,
the blog with none). The real DB and the live board on 8765 are never
opened and no model is called. The module skips when Chrome is not
installed.

Covers board-insights, header-tablet-widths, tablet-header-leftovers,
insights-milestones-leftovers (its board items: the Insights link, kept
range/grouping, the cycle-time outlier, "Most rework"),
requests-count-stops-at-50, carried-over-reopened-duplicates,
peek-follow-ups, the Sprint 11 bugs fixed in Sprint 12
(qa-bug-header-inbox-word-1280, qa-bug-squads-direct-load-no-inbox), board
writes with the page token (no 403 in any UI flow), and a sweep of every
core surface at 390/1024/1440 x both themes (``s12_core_sweep``).

Tests marked ``@unittest.expectedFailure`` are open bugs filed by this QA
task (qa-s12-board-core); each names its slug. Both filed here
(qa-bug-insights-one-plural-wording, qa-bug-search-row-wraps-with-long-label)
were fixed in board-fixes-s12 (merged 3040580) and their markers removed by
qa-s13-board (docs/qa/sprint-13/board.md). Report:
docs/qa/sprint-12/board-core.md.
"""

import contextlib
import json
import pathlib
import re
import sys
import tempfile
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "qa"))

import board_qa as qa  # noqa: E402
import s12_core_peek_suite as peek_suite  # noqa: E402
import s12_core_seed as seed  # noqa: E402
import s12_core_sweep as sweep  # noqa: E402

CHROME = qa.chrome_path()
P = qa.PROJECT
WT = [(w, th) for w in (390, 1024, 1440) for th in ("light", "dark")]
TABLET = (641, 700, 768, 820, 900, 1023)
SHOTS = pathlib.Path(tempfile.gettempdir()) / "pm-qa-s12-core-shots"

# Every non-GET fetch the page makes and its HTTP status, from before the
# board's first module runs (Page.addScriptToEvaluateOnNewDocument).
WRITES_JS = r"""
(function () {
  window.__qaWrites = [];
  var f = window.fetch;
  window.fetch = function (input, init) {
    var m = ((init && init.method) || (input && input.method) || 'GET').toUpperCase();
    var u = typeof input === 'string' ? input : (input && input.url) || String(input);
    var p = f.apply(this, arguments);
    if (m !== 'GET' && m !== 'HEAD') {
      p.then(function (r) { window.__qaWrites.push({ m: m, u: u, s: r.status }); },
             function (e) { window.__qaWrites.push({ m: m, u: u, s: 0, e: String(e) }); });
    }
    return p;
  };
})();
"""

PEEK = """(function(){var p=document.getElementById('card-peek');
  if(!p||p.hidden||!__qa.shown(p))return null;var r=p.getBoundingClientRect();
  return {text:p.innerText, aria:p.getAttribute('aria-hidden'),
          left:r.left, top:r.top, right:r.right, bottom:r.bottom}})()"""

MARKS = """Array.from(document.querySelectorAll('.ins-panel')).map(p=>({chart:p.dataset.chart,
  finding:(p.querySelector('.ins-finding')||{}).textContent||'',
  marks:Array.from(p.querySelectorAll('.ins-mark')).map(m=>m.getAttribute('aria-label')),
  numbers:p.querySelector('.ins-numbers')?p.querySelector('.ins-numbers').innerText:null,
  svg:p.querySelectorAll('svg.ins-svg').length, over:Array.from(p.querySelectorAll('.over-val')).map(n=>n.textContent)}))"""

PAST_RIGHT = ("(function(){var bar=document.querySelector('header.top .bar');var r=bar.getBoundingClientRect();"
              "return Array.from(bar.children).filter(__qa.shown).filter(n=>n.getBoundingClientRect().right>"
              "Math.min(r.right,innerWidth)+1).map(n=>n.id||n.className)})()")

SMALL_TARGETS = ("Array.from(document.querySelectorAll('header.top .bar :is(button, a, select, input)'))"
                 ".filter(n=>__qa.shown(n)&&n.getBoundingClientRect().width>2&&!n.closest('h1'))"
                 ".filter(n=>n.getBoundingClientRect().height<43.5).map(n=>n.id||n.className||n.textContent.trim())")


def setUpModule():
    if CHROME is None:
        raise unittest.SkipTest("Chrome is not installed: browser QA skipped")


# ---------------------------------------------------------------- the Insights page's formats
# (static/insights-geom.js dur/durShort/pct/spreadText, to read the API's
# numbers the way the page writes them)

def dur(s):
    if s is None:
        return "–"
    s = max(0, int(round(s)))
    if s < 60:
        return "%ds" % s
    m, s = divmod(s, 60)
    if m < 60:
        return "%dm %ds" % (m, s) if s else "%dm" % m
    h, m = divmod(m, 60)
    if h < 24:
        return "%dh %dm" % (h, m)
    return "%dd %dh" % (h // 24, h % 24)


def dur_short(s):
    if s is None:
        return "–"
    s = int(round(s))
    if s < 60:
        return "%ds" % s
    m = int(round(s / 60.0))
    if m < 60:
        return "%dm" % m
    h, m = divmod(m, 60)
    if h >= 48:
        return ("%dd %dh" % (h // 24, h % 24)) if h % 24 else "%dd" % (h // 24)
    return "%dh %dm" % (h, m) if m else "%dh" % h


def pct(r):
    return "–" if r is None else "%d%%" % int(r * 100 + 0.5)


def spread_text(c):
    if not c or not c.get("n"):
        return "no done tasks"
    if c["n"] == 1:
        return dur(c["median"]) + " (1 task)"
    t = "median " + dur(c["median"])
    if c.get("q1") is not None:
        t += ", middle half %s–%s" % (dur_short(c["q1"]), dur_short(c["q3"]))
    return t + ", range %s–%s (n=%d)" % (dur_short(c["min"]), dur_short(c["max"]), c["n"])


# ---------------------------------------------------------------- base

class S12Case(unittest.TestCase):
    """One seeded board + Chrome for the whole class."""

    seed_fn = staticmethod(seed.seed_s12)
    b = None

    @classmethod
    def setUpClass(cls):
        if CHROME is None:
            raise unittest.SkipTest("Chrome is not installed")
        cls.b = qa.Board(seed_fn=cls.seed_fn, shots=SHOTS)
        cls.b.__enter__()
        try:
            cls.b.cdp.call("Page.addScriptToEvaluateOnNewDocument", source=WRITES_JS)
            sweep.enable_console(cls.b)
            cls.prepare(cls.b)
        except BaseException:
            cls.tearDownClass()
            raise

    @classmethod
    def prepare(cls, b):
        pass

    @classmethod
    def tearDownClass(cls):
        if cls.b is not None:
            cls.b.__exit__(None, None, None)
            cls.b = None

    def fresh(self, path="/", width=1440, theme="light", touch=None, height=None, project=P):
        b = self.b
        b.open("/", width=width, theme=theme, touch=touch, clear=True, height=height)
        if path != "/" or project != P:
            b.open(path, project=project)
        b.wait("document.querySelector('.card') || document.querySelector('.inbox-view') "
               "|| document.querySelector('.ins-panel') || document.querySelector('.ins-status')"
               "|| document.querySelector('.squads-view, #squads-grid .squad, .squad')", quiet=True)
        sweep.console_errors(b)
        return b

    def blur(self):
        self.b.js("document.activeElement && document.activeElement.blur(); true")

    def until(self, fn, want, timeout=6):
        end = time.time() + timeout
        while True:
            got = fn()
            if got == want or time.time() > end:
                return got
            time.sleep(0.15)

    def no_page_errors(self):
        self.assertEqual(self.b.js("window.__qaErrors || []"), [])
        self.assertEqual(sweep.console_errors(self.b), [])

    def assertNoOverflow(self, what=""):
        o = self.b.js("__qa.overflow()")
        self.assertLessEqual(o["page"], o["width"] + 1,
                             "%s overflows: %r" % (what, o["offenders"][:4]))

    def header_ok(self, what):
        b = self.b
        rows = b.js("__qa.rows('header.top .bar')")
        self.assertEqual(rows["rows"], 1, "%s: header wraps %r" % (what, rows))
        self.assertNoOverflow(what)
        self.assertEqual(b.js("__qa.overlaps('header.top .bar')"), [], what)
        self.assertEqual(b.js(PAST_RIGHT), [], "%s: header items past the right edge" % what)

    def pick_project(self, value):
        self.b.js("var s=document.getElementById('project');s.value=%s;"
                  "s.dispatchEvent(new Event('change',{bubbles:true}));true" % json.dumps(value))
        self.b.settle(0.8)


def rect_of(b, sel):
    return b.js("(function(){var n=document.querySelector(%s);if(!n)return null;"
                "var r=n.getBoundingClientRect();return {left:r.left,top:r.top,right:r.right,bottom:r.bottom,"
                "w:r.width,h:r.height}})()" % json.dumps(sel))


# ====================================================================== board-insights

class Insights(S12Case):
    """board-insights: the page against the API and pm stats, widths and
    themes, empty and one-sprint states, keyboard and a11y basics."""

    def open_insights(self, project=seed.METRICS, width=1440, theme="light", touch=None):
        b = self.fresh("/insights", width=width, theme=theme, touch=touch, project=project)
        b.wait("document.querySelector('.ins-panel') || /No closed sprints|Pick a project/.test("
               "(document.querySelector('.ins-status')||{}).textContent||'')", timeout=10)
        b.settle(0.6)
        return b

    def set_range(self, r):
        b = self.b
        b.click('.ins-range button[data-range="%s"]' % r)
        b.wait("document.querySelector('.ins-range button[data-range=\"%s\"]').getAttribute('aria-pressed')==='true'" % r)
        b.wait("!/Loading/.test(document.querySelector('.ins-status').textContent)")
        b.settle(0.6)

    def test_charts_match_the_api_and_pm_stats(self):
        from pmtool import stats
        b = self.open_insights()
        st, d = b.api("GET", "/api/insights?project=%s&range=all" % seed.METRICS)
        self.assertEqual(st, 200)
        names = [s["name"] for s in d["sprints"]]
        self.assertEqual(names, seed.METRIC_SPRINTS)
        self.assertEqual(b.text(".ins-sub"), "All 5 closed sprints: Sprint 1 to Sprint 5")  # pass 2: the header names the project
        got = {p["chart"]: p for p in b.js(MARKS)}
        self.assertEqual(sorted(got), sorted(["cycle", "done", "first-pass", "models", "slowest",
                                              "breakdown", "qa", "squads"]))
        # Tasks done per sprint (stacked by priority)
        self.assertEqual(got["done"]["marks"], [
            "%s: %d done (P0 %d, P1 %d, P2 %d)" % (s["name"], s["done"], s["done_by_priority"]["P0"],
                                                 s["done_by_priority"]["P1"], s["done_by_priority"]["P2"])
            for s in d["sprints"]])
        # Cycle time per sprint
        self.assertEqual(got["cycle"]["marks"], ["%s: %s" % (s["name"], spread_text(s["cycle"])) for s in d["sprints"]])
        # First-pass rate per sprint
        self.assertEqual(got["first-pass"]["marks"], [
            "%s: %s first pass (%d of %d)" % (s["name"], pct(s["first_pass"]["rate"]), s["first_pass"]["ok"],
                                             s["first_pass"]["n"]) for s in d["sprints"]])
        # Runs by model
        self.assertEqual(got["models"]["marks"], [
            "%s: %d finished runs, %d ok, %d failed, %d abandoned" % (m["model"], m["finished"], m["ok"],
                                                                     m["failed"], m["abandoned"])
            for m in d["models"] if m["runs"] and m["finished"] >= 3])
        # Slowest tasks: the API's, in its order
        self.assertEqual([m.split(" (")[0] for m in got["slowest"]["marks"]], [t["slug"] for t in d["slowest"]])
        # every chart drew an SVG (5 sprints >= CHART_MIN)
        for k in ("cycle", "done", "first-pass", "models", "slowest", "qa"):
            self.assertEqual(got[k]["svg"], 1, k)
        # KPIs
        kpi = b.js("Array.from(document.querySelectorAll('.ins-kpi')).map(k=>k.innerText.split('\\n'))")
        t = d["totals"]
        self.assertEqual(kpi[0][:2], ["Done", str(t["done"])])
        self.assertEqual(kpi[1][:2], ["Median cycle time", dur(t["cycle"]["median"])])
        self.assertEqual(kpi[2][:2], ["First-pass rate", pct(t["first_pass"]["rate"])])
        self.assertEqual(kpi[3][1], pct(t["runs"]["ok"] / float(t["runs"]["finished"])))
        # pm stats --sprint all ("*"): the closed sprints' done counts and runs agree
        with contextlib.closing(b.conn()) as c:
            s = stats.stats(c, seed.METRICS, "*")
        closed = [g for g in s["sprints"] if g["status"] == "closed"]
        self.assertEqual([(g["name"], g["done"]) for g in closed], [(x["name"], x["done"]) for x in d["sprints"]])
        self.assertEqual(sum(g["done"] for g in closed), t["done"])
        self.assertEqual(sum(g["ok_runs"] for g in closed), t["runs"]["ok"])
        self.assertEqual(sum(g["finished_runs"] for g in closed), t["runs"]["finished"])
        self.assertEqual(sum(g["duplicates"] for g in closed), t["duplicates"])
        # The "Show table" of Tasks done = the API, row by row
        b.click('[data-chart="done"] .ins-table-toggle')
        rows = b.js("Array.from(document.querySelectorAll('[data-chart=\"done\"] .ins-table tbody tr'))"
                    ".map(r=>Array.from(r.children).map(c=>c.textContent))")
        self.assertEqual([r[:5] for r in rows], [[x["name"], str(x["done"]), str(x["done_by_priority"]["P0"]),
                                                  str(x["done_by_priority"]["P1"]), str(x["done_by_priority"]["P2"])]
                                                 for x in d["sprints"]])
        b.shot("insights-1440-light")
        self.no_page_errors()

    def test_widths_and_themes(self):
        for w, th in WT:
            with self.subTest(width=w, theme=th):
                b = self.open_insights(width=w, theme=th)
                b.wait("document.querySelectorAll('.ins-panel svg.ins-svg').length >= 6", timeout=8)
                self.assertNoOverflow("Insights")
                if w >= 1024:
                    self.header_ok("Insights %d %s" % (w, th))
                # every figure inside its panel
                out = b.js("Array.from(document.querySelectorAll('.ins-panel')).filter(p=>{var r=p.getBoundingClientRect();"
                           "return Array.from(p.querySelectorAll('svg.ins-svg')).some(s=>s.getBoundingClientRect().right>r.right+1)})"
                           ".map(p=>p.dataset.chart)")
                self.assertEqual(out, [], "charts wider than their panel")
                self.assertEqual(b.js("__qa.contrast('#insights-view')"), [])
                # the whole page, scrolled: contrast below the fold too
                b.js("window.scrollTo(0, document.scrollingElement.scrollHeight);true")
                b.settle(0.3)
                self.assertEqual(b.js("__qa.contrast('#insights-view')"), [])
                b.js("window.scrollTo(0,0);true")
                b.shot("insights-%d-%s" % (w, th))
                self.no_page_errors()

    def test_empty_one_sprint_two_sprints_and_all_projects(self):
        # the blog: no closed sprint
        b = self.open_insights(project=qa.OTHER_PROJECT)
        self.assertEqual(b.text(".ins-status"), "No closed sprints yet: Insights fill in once a sprint is closed.")
        self.assertEqual(b.js("document.querySelectorAll('.ins-panel').length"), 0)
        self.assertIn("No closed sprints yet", b.text(".ins-sub"))
        b.shot("insights-empty-1440-light")
        # solo: one closed sprint, numbers and no charts
        b = self.open_insights(project=seed.SOLO, theme="dark")
        self.assertEqual(b.text(".ins-sub"), "All 1 closed sprint: First")
        got = {p["chart"]: p for p in b.js(MARKS)}
        self.assertTrue(all(p["svg"] == 0 for p in got.values()), got)
        self.assertIn("2 done", got["done"]["numbers"])
        self.assertIn("median 5h 0m, range 3h–7h (n=2)", got["cycle"]["numbers"])
        self.assertEqual(b.js("__qa.contrast('#insights-view')"), [])
        b.shot("insights-one-sprint-1440-dark")
        # the shop: two closed sprints, still numbers (fewer than 3)
        b = self.open_insights(project=P)
        got = {p["chart"]: p for p in b.js(MARKS)}
        self.assertEqual(got["done"]["svg"], 0)
        self.assertEqual(got["done"]["numbers"], "Sprint 1\n4 done\nSprint 2\n3 done")
        # All projects: asks for one
        self.pick_project("")
        b.wait("/Pick a project/.test(document.querySelector('.ins-status').textContent)")
        self.assertEqual(b.js("document.querySelectorAll('.ins-panel').length"), 0)
        self.no_page_errors()

    def test_keyboard_and_a11y(self):
        b = self.fresh(width=1440)
        self.blur()
        # G then N from the board
        b.key("g")
        b.key("n")
        b.wait("location.pathname === '/insights'")
        self.assertEqual(b.active()["id"], "insights-title")
        self.assertRegex(b.js("document.title"), r"^(\(\d+\) )?Insights · ServicePM$")
        self.pick_project(seed.METRICS)
        b.wait("document.querySelectorAll('.ins-panel svg.ins-svg').length >= 6", timeout=8)
        # the range is a group of toggle buttons
        self.assertEqual(b.js("document.querySelector('.ins-range').getAttribute('role')"), "group")
        self.assertEqual(b.js("Array.from(document.querySelectorAll('.ins-range button')).map(n=>n.getAttribute('aria-pressed'))"),
                         ["false", "false", "true"])
        # each figure: a named group, one Tab stop
        figs = b.js("Array.from(document.querySelectorAll('svg.ins-svg')).map(s=>({role:s.getAttribute('role'),"
                    "name:(document.getElementById(s.getAttribute('aria-labelledby'))||{}).textContent,"
                    "desc:!!document.getElementById(s.getAttribute('aria-describedby')),"
                    "stops:s.querySelectorAll('[tabindex=\"0\"]').length, marks:s.querySelectorAll('.ins-mark').length}))")
        self.assertGreaterEqual(len(figs), 6)
        for f in figs:
            self.assertEqual((f["role"], f["stops"], f["desc"]), ("group", 1, True), f)
            self.assertTrue(f["name"], f)
        # Tab through the page: every figure is reached once, plus the Show table buttons
        b.js("document.getElementById('insights-title').focus();true")
        seen = []
        for _ in range(60):
            b.key("Tab")
            a = b.js("(function(){var a=document.activeElement;var p=a.closest&&a.closest('.ins-panel');"
                     "return {mark:a.classList&&a.classList.contains('ins-mark'),chart:p?p.dataset.chart:null,"
                     "text:(a.getAttribute('aria-label')||a.textContent||'').trim().slice(0,40),tag:a.tagName}})()")
            if a["chart"] is None and any(s["mark"] for s in seen):
                break  # past the last panel: the page wraps to the header
            seen.append(a)
        mark_charts = [a["chart"] for a in seen if a["mark"]]
        self.assertEqual(sorted(mark_charts), sorted(set(mark_charts)), "a figure has more than one Tab stop: %r" % mark_charts)
        self.assertTrue({"cycle", "done", "first-pass", "models", "slowest", "qa"} <= set(mark_charts), mark_charts)
        self.assertTrue(any(a["text"] == "Show table" for a in seen))
        # arrows move between a figure's marks; the tooltip says the value
        b.js("document.querySelector('[data-chart=\"done\"] .ins-mark[tabindex=\"0\"]').focus();true")
        first = b.active()
        b.key("ArrowRight")
        second = b.js("document.activeElement.getAttribute('aria-label')")
        self.assertTrue(second.startswith("Sprint 2:"), second)
        tip = b.js("(function(){var t=document.querySelector('.ins-tip');return t&&!t.hidden?t.textContent:null})()")
        self.assertEqual(tip, second)
        b.key("End")
        self.assertTrue(b.js("document.activeElement.getAttribute('aria-label')").startswith("Sprint 5:"))
        b.key("Home")
        self.assertTrue(b.js("document.activeElement.getAttribute('aria-label')").startswith("Sprint 1:"))
        self.assertEqual(b.js("document.querySelectorAll('[data-chart=\"done\"] .ins-mark[tabindex=\"0\"]').length"), 1)
        del first
        # Show table: a disclosure with a real table
        b.js("document.querySelector('[data-chart=\"cycle\"] .ins-table-toggle').focus();true")
        b.key("Enter")
        self.assertEqual(b.js("document.querySelector('[data-chart=\"cycle\"] .ins-table-toggle').getAttribute('aria-expanded')"), "true")
        self.assertTrue(b.visible('[data-chart="cycle"] .ins-table'))
        self.assertEqual(b.js("document.querySelectorAll('[data-chart=\"cycle\"] .ins-table th[scope=\"row\"]').length"), 5)
        b.shot("insights-keyboard-1440-light")
        # the command menu has "Go to Insights" (from the board)
        b.open("/")
        b.focus_card("payment-retry")
        b.key("k", "ctrl")
        b.wait("document.getElementById('cmdk').open")
        b.type("insights")
        b.settle(0.3)
        self.assertIn("Go to Insights", b.js("document.getElementById('cmdk').innerText"))
        b.key("Escape")
        # and the sprint strip's "Compare sprints in Insights"
        self.assertTrue(b.js("!!document.querySelector('#sprint-strip .ins-facts-link[href^=\"/insights\"]')"))
        self.no_page_errors()

    # qa-bug-insights-one-plural-wording (filed by qa-s12-board-core; fixed
    # in board-fixes-s12, d82fa51, merged 3040580; re-tested by qa-s13-board)
    def test_one_is_singular(self):
        # The seed's metrics project has one duplicate and one QA bug in
        # Sprint 2: the Done KPI says "of 21 tasks, 1 duplicates left out"
        # and the QA chart's mark (its name and tooltip) "Sprint 2: 1 QA
        # bugs, 1 fixed" (insights-view.js kpis(), qaPanel()).
        b = self.open_insights()
        b.js("document.querySelectorAll('[data-chart=\"qa\"] .ins-mark')[1].focus();true")
        b.settle(0.3)
        b.into_view('[data-chart="qa"]')
        b.shot("insights-qa-tooltip-1440-light")
        kpi = b.text(".ins-kpi .ins-kpi-sub")
        qa_mark = b.js("document.querySelectorAll('[data-chart=\"qa\"] .ins-mark')[1].getAttribute('aria-label')")
        self.assertNotIn("1 duplicates", kpi)
        self.assertNotIn(": 1 QA bugs", qa_mark)

    # -- insights-milestones-leftovers (3): range and grouping kept across reloads

    def test_range_and_grouping_kept_across_reloads(self):
        b = self.open_insights()
        try:
            self.set_range("3")
            self.assertEqual(b.text(".ins-sub"), "The last 3 closed sprints: Sprint 3 to Sprint 5")
            self.assertEqual(len(b.js(MARKS)[1]["marks"]), 3)
            b.click('[data-chart="breakdown"] .ins-by button[data-by="priority"]')
            b.wait("document.querySelector('[data-chart=\"breakdown\"] .ins-by button[data-by=\"priority\"]').getAttribute('aria-pressed')==='true'")
            b.settle(1.0)  # the pref save
            b.reload()
            b.wait("document.querySelector('.ins-panel')", timeout=10)
            b.settle(0.6)
            self.assertEqual(b.js("document.querySelector('.ins-range [aria-pressed=\"true\"]').dataset.range"), "3")
            self.assertEqual(b.js("document.querySelector('.ins-by [aria-pressed=\"true\"]').dataset.by"), "priority")
            self.assertIn("The last 3 closed sprints", b.text(".ins-sub"))
            # (server side: the global pref board.insights)
            st, prefs = b.api("GET", "/api/prefs")
            self.assertEqual(st, 200)
            self.assertIn('"range": "3"', json.dumps(prefs))
        finally:
            b.api("PUT", "/api/prefs", {"scope": "global", "key": "board.insights", "value": None})

    # -- insights-milestones-leftovers (4): one slow task doesn't squash the boxes

    def test_cycle_outlier_is_an_arrow(self):
        b = self.open_insights()
        got = {p["chart"]: p for p in b.js(MARKS)}
        self.assertEqual(got["cycle"]["over"], ["20d"])
        ticks = b.js("Array.from(document.querySelectorAll('[data-chart=\"cycle\"] .axis text')).map(t=>t.textContent)")
        self.assertNotIn("20d", ticks)
        boxes = b.js("Array.from(document.querySelectorAll('[data-chart=\"cycle\"] rect.box')).map(r=>r.getBBox().height)")
        self.assertTrue(boxes and min(boxes) >= 8, "boxes squashed: %r" % boxes)

    # -- insights-milestones-leftovers (5): "Most rework" never names the no-label group

    def test_most_rework_names_a_real_group(self):
        b = self.open_insights()
        for by in ("label", "priority", "template", "model", "squad"):
            with self.subTest(by=by):
                b.click('[data-chart="breakdown"] .ins-by button[data-by="%s"]' % by)
                b.settle(0.4)
                f = b.text('[data-chart="breakdown"] .ins-finding')
                self.assertNotRegex(f, r"\((no label|none|no run|no template|no squad)\)", f)
        b.click('[data-chart="breakdown"] .ins-by button[data-by="label"]')
        # the seed's unlabelled tasks have the most rework; the finding names ux
        self.assertEqual(b.text('[data-chart="breakdown"] .ins-finding'), "Most rework: ux, 17% (1 of 6 done tasks).")


# ====================================================================== insights-milestones-leftovers (1)

class InsightsLink(S12Case):
    """Where the header shows the Insights link (direction.md, "View links
    first"; insights-link-same-rule): last in the views, under the rule
    for view links: where it shows it is in the same place on every view,
    where it gives way (the Board at 1024 px with the widest counts) no
    other link moves and every step was taken; on /insights it always
    shows; the row stays one row everywhere."""

    seed_fn = staticmethod(qa.seed_s11)

    @classmethod
    def prepare(cls, b):
        with contextlib.closing(b.conn()) as c:
            qa.add_counts(c, waiting=100, triage=100, requests=100)

    LINKS = """[...document.querySelectorAll('header.top nav.views > a')].map(a =>
      [a.id || a.textContent.trim(), a.getClientRects().length ? Math.round(a.getBoundingClientRect().left) : null])"""

    def test_where_the_link_shows(self):
        for touch in (False, True):
            for w in (1024, 1280, 1440, 1600, 1920):
                for th in ("light", "dark"):
                    with self.subTest(touch=touch, width=w, theme=th):
                        b = self.fresh(width=w, theme=th, touch=touch)
                        board = dict(b.js(self.LINKS))
                        self.assertEqual(b.js(self.LINKS)[-1][0], "nav-insights")  # last in the views
                        self.header_ok("Insights link %d touch=%s" % (w, touch))
                        if board["nav-insights"] is None:
                            # It gave way only once every step was taken.
                            self.assertIn("pickers", b.js("document.querySelector('header.top .bar').dataset.room || ''"))
                        if w >= 1280:
                            self.assertIsNotNone(board["nav-insights"], "room for it from 1280 px")
                        b = self.fresh("/insights", width=w, theme=th, touch=touch)
                        got = dict(b.js(self.LINKS))
                        self.assertIsNotNone(got["nav-insights"])
                        self.header_ok("on /insights %d touch=%s" % (w, touch))
                        # Every link the Board shows is in the same place here.
                        for k, left in board.items():
                            if left is not None:
                                self.assertLessEqual(abs(got[k] - left), 3, (k, got, board))
        # on a phone it is a row of the Filters disclosure
        b = self.fresh(width=390)
        b.click("#filters-toggle")
        b.settle(0.3)
        self.assertTrue(b.visible("#insights-open"))
        self.no_page_errors()


# ====================================================================== header-tablet-widths

class TabletHeader(S12Case):
    """header-tablet-widths: 641-1023 px, mouse and touch, light and dark,
    worst-case counts (real data, three digits) and long project, squad and
    sprint names, on /, a squad's board, /squads, /inbox, /triage and
    /settings."""

    seed_fn = staticmethod(qa.seed_s11)

    @classmethod
    def prepare(cls, b):
        with contextlib.closing(b.conn()) as c:
            for proj, sprint in ((P, "Sprint 3"), (qa.LONG_PROJECT, qa.LONG_SPRINT)):
                qa.add_counts(c, waiting=120, triage=110, requests=105, project=proj, sprint=sprint)

    PAGES = ("/", "/squad/" + qa.LONG_SQUAD, "/squads", "/inbox", "/triage", "/settings")

    def counts(self):
        return self.b.js("Object.fromEntries(['needs','inbox-open','triage-open','requests-toggle'].map(i=>{"
                         "var n=document.getElementById(i)||document.querySelector('.'+i);var c=n&&n.querySelector('.count');"
                         "return [i, c&&!c.hidden&&__qa.shown(n)?c.textContent.trim():null]}))")

    def test_one_row_no_overflow(self):
        for w in TABLET:
            for touch in (False, True):
                for th in ("light", "dark"):
                    for path in self.PAGES:
                        with self.subTest(width=w, touch=touch, theme=th, path=path):
                            b = self.fresh(path, width=w, theme=th, touch=touch, project=qa.LONG_PROJECT)
                            b.settle(0.5)
                            what = "%s %d %s%s" % (path, w, th, " touch" if touch else "")
                            self.header_ok(what)
                            self.assertTrue(b.visible("#filters-toggle"), what)
                            # the worst case is on screen: a three-digit count
                            c = self.counts()
                            self.assertTrue(any(v and len(v) >= 3 for v in c.values()), "%s: %r" % (what, c))
                            self.assertEqual(b.js("__qa.clipped('header.top .bar')"), [], what)
                            if touch:
                                self.assertEqual(b.js(SMALL_TARGETS), [], "%s: touch targets under 44 px" % what)
                            if path in ("/", "/settings") and th == "light" or (path == "/" and w in (641, 1023)):
                                b.shot("tablet-%s-%d-%s-%s" % (path.strip("/").split("/")[0] or "board", w, th,
                                                               "touch" if touch else "mouse"))
                            self.assertEqual(b.js("window.__qaErrors || []"), [], what)

    def test_long_names_in_the_open_filters(self):
        for w in TABLET:
            for touch in (False, True):
                with self.subTest(width=w, touch=touch):
                    b = self.fresh("/squad/" + qa.LONG_SQUAD, width=w, theme="dark" if touch else "light",
                                   touch=touch, project=qa.LONG_PROJECT)
                    b.click("#filters-toggle")
                    b.wait("document.getElementById('filters-toggle').getAttribute('aria-expanded') === 'true'")
                    b.settle(0.3)
                    self.assertNoOverflow("open Filters")
                    self.assertEqual(b.js("__qa.rows('header.top .bar')")["rows"] >= 1, True)
                    info = b.js("""['project-combo','squad-combo'].map(id=>{var n=document.getElementById(id);
                      if(!n||!__qa.shown(n))return null;var s=getComputedStyle(n);
                      return {id:id,to:s.textOverflow,cut:n.scrollWidth>n.clientWidth+1,value:n.value,
                              title:n.title||n.closest('[title]')&&n.closest('[title]').title,
                              right:n.getBoundingClientRect().right}})""")
                    proj = info[0]
                    self.assertIsNotNone(proj, info)
                    self.assertEqual(proj["value"], qa.LONG_PROJECT)
                    self.assertEqual(proj["to"], "ellipsis", proj)
                    self.assertLessEqual(proj["right"], w + 1)
                    if proj["cut"]:
                        self.assertEqual(proj["title"], qa.LONG_PROJECT, "no tooltip with the whole name: %r" % proj)
                    sq = info[1]
                    self.assertIsNotNone(sq)
                    self.assertEqual(sq["to"], "ellipsis", sq)
                    wide = b.js("Array.from(document.querySelectorAll('header.top .bar *')).filter(__qa.shown)"
                                ".filter(n=>n.getBoundingClientRect().right>innerWidth+1).map(n=>n.id||n.tagName)")
                    self.assertEqual(wide, [], "Filters band past the window")
                    if w in (641, 768, 1023):
                        b.shot("tablet-filters-open-%d-%s" % (w, "touch" if touch else "mouse"))

    def test_long_project_name_is_cut_with_an_ellipsis(self):
        # at least one width where the name doesn't fit: it is cut, with
        # an ellipsis and the whole name as the tooltip
        b = self.fresh(width=641, project=qa.LONG_PROJECT)
        b.click("#filters-toggle")
        b.settle(0.3)
        n = b.js("(function(){var n=document.getElementById('project-combo');var s=getComputedStyle(n);"
                 "return {cut:n.scrollWidth>n.clientWidth+1,to:s.textOverflow,ws:s.whiteSpace,ov:s.overflow,title:n.title}})()")
        self.assertTrue(n["cut"], n)
        self.assertEqual(n["to"], "ellipsis")
        self.assertEqual(n["title"], qa.LONG_PROJECT)

    def test_direction_md_states_the_rule(self):
        doc = (ROOT / "docs" / "design" / "direction.md").read_text(encoding="utf-8")
        self.assertIn("From 641 to 1023 px", doc)
        self.assertRegex(doc, r"one row and never wider than the window")
        self.assertIn("| 768-1023 |", doc)
        self.assertIn("| 641-767 |", doc)
        self.assertRegex(doc, r"A long name in a picker ends in an ellipsis")


# ====================================================================== tablet-header-leftovers

class TabletLeftovers(S12Case):
    """tablet-header-leftovers (done in board-leftovers-5; board-leftovers-6
    for the links' order): the Project picker is a combobox; the Filters
    disclosure's focus order follows what is seen; the search row's two
    deliberate lines at 641-839 px (899 on touch)."""

    seed_fn = staticmethod(qa.seed_s11)

    def test_project_picker_is_a_searchable_combobox(self):
        b = self.fresh(width=1440)
        n = b.js("(function(){var i=document.getElementById('project-combo');return i?{role:i.getAttribute('role'),"
                 "ctl:i.getAttribute('aria-controls'),native:__qa.shown(document.getElementById('project'))}:null})()")
        self.assertIsNotNone(n)
        self.assertEqual(n["role"], "combobox")
        self.assertFalse(n["native"], "the native select still shows")
        b.click("#project-combo")
        b.type("customer")
        b.settle(0.4)
        opts = b.js("Array.from(document.querySelectorAll('#%s [role=option]')).filter(__qa.shown).map(o=>o.textContent.trim())"
                    % n["ctl"])
        self.assertIn("All projects", opts[0])
        self.assertEqual([o for o in opts[1:]], [qa.LONG_PROJECT], opts)
        b.key("ArrowDown")
        b.key("Enter")
        b.wait("document.getElementById('project').value === %s" % json.dumps(qa.LONG_PROJECT))
        b.settle(0.6)
        c = b.js("(function(){var n=document.getElementById('project-combo');var s=getComputedStyle(n);"
                 "return {to:s.textOverflow,cut:n.scrollWidth>n.clientWidth+1,title:n.title}})()")
        self.assertEqual(c["to"], "ellipsis")
        if c["cut"]:
            self.assertEqual(c["title"], qa.LONG_PROJECT)
        b.shot("project-combo-1440-light")
        self.no_page_errors()

    def tab_order(self, n=14):
        seq = []
        for _ in range(n):
            self.b.key("Tab")
            seq.append(self.b.js("(function(){var a=document.activeElement;return a.id||(a.className||'').split(' ')[0]||a.tagName})()"))
        return seq

    def test_filters_focus_order(self):
        for w, touch in ((900, False), (768, True), (700, False), (641, True)):
            with self.subTest(width=w, touch=touch):
                b = self.fresh(width=w, touch=touch)
                # Needs you, then Filters
                ids = b.js("Array.from(document.querySelectorAll('header.top .bar :is(button,a,input,select)'))"
                           ".filter(n=>__qa.shown(n)&&n.tabIndex>=0).map(n=>n.id)")
                self.assertLess(ids.index("needs"), ids.index("filters-toggle"), ids)
                b.click("#filters-toggle")
                b.wait("document.getElementById('filters-toggle').getAttribute('aria-expanded') === 'true'")
                b.settle(0.3)
                b.js("document.getElementById('filters-toggle').focus();true")
                seq = self.tab_order()
                pick = [i for i, s in enumerate(seq) if s in ("project-combo", "squad-combo", "sprint-combo", "closed-toggle")]
                self.assertTrue(pick, seq)
                links = [i for i, s in enumerate(seq) if s in ("inbox-open", "triage-open", "settings-open", "cmdk-open")]
                if w < 768:
                    self.assertTrue(links, "no folded page link after Filters: %r" % seq)
                    self.assertLess(max(links), min(pick), "links after the pickers: %r" % seq)
                    # and they show in that order: links above or before the pickers
                    lr = rect_of(b, "#inbox-open")
                    pr = rect_of(b, "#project-combo")
                    self.assertTrue(lr["top"] < pr["top"] - 1 or (abs(lr["top"] - pr["top"]) < 2 and lr["left"] < pr["left"]),
                                    (lr, pr))
                else:
                    self.assertEqual(min(pick), 0, "Tab from Filters doesn't reach the pickers first: %r" % seq)
                # the pickers show below the row
                self.assertGreater(rect_of(b, "#project-combo")["top"], rect_of(b, "#filters-toggle")["bottom"] - 1)
                if w in (700, 900):
                    b.shot("filters-order-%d-%s" % (w, "touch" if touch else "mouse"))
                b.key("Escape")

    ROW_LINES = """(function(){var row=document.getElementById('filter-row');
      var kids=Array.from(row.children).filter(n=>__qa.shown(n)&&n.getBoundingClientRect().width>2);
      return kids.map(n=>{var r=n.getBoundingClientRect();return {id:n.id||n.className.split(' ')[0]||n.tagName,
        top:Math.round(r.top),bottom:Math.round(r.bottom),right:Math.round(r.right)}})})()"""

    def lines(self):
        kids = self.b.js(self.ROW_LINES)
        out = []
        for k in sorted(kids, key=lambda k: k["top"]):
            for line in out:
                if abs(line[0]["top"] - k["top"]) < 12:
                    line.append(k)
                    break
            else:
                out.append([k])
        return [[k["id"] for k in line] for line in out], kids

    def check_row(self, cases, project=P):
        for w, touch, two in cases:
            for th in ("light", "dark"):
                with self.subTest(width=w, touch=touch, theme=th, project=project):
                    b = self.fresh(width=w, theme=th, touch=touch, project=project)
                    lines, kids = self.lines()
                    tag = "search-row-%s-%d-%s-%s" % (project, w, th, "touch" if touch else "mouse")
                    if th == "light":
                        b.shot(tag)
                    self.assertTrue(all(k["right"] <= w + 1 for k in kids), kids)
                    self.assertNoOverflow("filter row")
                    if two:
                        self.assertEqual(len(lines), 2, lines)
                        self.assertEqual(sorted(lines[0]), sorted(["views-ctl", "filter-q"]), lines)
                        self.assertIn("display-btn", lines[1], lines)
                        self.assertGreaterEqual(len(lines[1]), 3, "the second line holds the chips, Label and Display: %r" % lines)
                    else:
                        self.assertEqual(len(lines), 1, "%s: %r" % (tag, lines))

    def test_search_row_two_deliberate_lines(self):
        # 641-839 px (641-899 on touch): two lines by design, the second
        # with the chips, Label and Display (the shop has labels)
        # (641-656 px on touch with the shop's long label: in
        # test_search_row_one_line_from_840_long_label below)
        self.check_row(((641, False, True), (700, False, True), (768, False, True), (820, False, True),
                        (839, False, True), (660, True, True), (768, True, True), (860, True, True),
                        (899, True, True)))

    def test_search_row_one_line_from_840_short_labels(self):
        # the blog's tasks have no label: one line from 840 px (900 touch)
        self.check_row(((840, False, False), (904, False, False), (1023, False, False),
                        (900, True, False), (1023, True, False)), project=qa.OTHER_PROJECT)

    # qa-bug-search-row-wraps-with-long-label (filed by qa-s12-board-core;
    # fixed in board-fixes-s12, 0836344, merged 3040580: the Label select is
    # capped; re-tested by qa-s13-board)
    def test_search_row_one_line_from_840_long_label(self):
        # The shop has a 29-character label (labels may have 32), so the
        # Label select is 233 px wide: at 840-944 px with a mouse and
        # 900-1022 px on touch the row wraps and Display (at 840 Label too)
        # drops alone onto a second line, the leftover item (3) the
        # two-line layout was meant to end; direction.md says one line from
        # 840 px (900 on touch). And at 641-656 px on touch the deliberate
        # second line wraps too: Display alone on a third line.
        # (every case is measured and shot first, so a failure lists them all)
        bad = []
        for w, touch, two in ((904, False, False), (840, False, False), (936, False, False), (960, True, False),
                              (900, True, False), (1016, True, False), (641, True, True)):
            for th in ("light", "dark"):
                b = self.fresh(width=w, theme=th, touch=touch)
                lines, _ = self.lines()
                if th == "light":
                    b.shot("search-row-%s-%d-%s-%s" % (P, w, th, "touch" if touch else "mouse"))
                if len(lines) != (2 if two else 1):
                    bad.append((w, "touch" if touch else "mouse", th, lines))
        self.assertEqual(bad, [])

    def test_board_shots_sizes_chrome(self):
        # item (4): Chrome's default (~756 px) is inside the fold, so the
        # screenshot script starts Chrome at 1280 x 800
        text = (ROOT / "scripts" / "board_shots.py").read_text(encoding="utf-8")
        self.assertRegex(text, r"--window-size=1280,800")


# ====================================================================== requests-count-stops-at-50

class RequestsCount(S12Case):
    """requests-count-stops-at-50: with 112 failed requests the header's
    Requests count is 112, as the Inbox counts them, and the panel says how
    many older ones it doesn't list."""

    seed_fn = staticmethod(qa.seed_s10)

    @classmethod
    def prepare(cls, b):
        with contextlib.closing(b.conn()) as c:
            qa.add_counts(c, requests=112)

    def test_header_count_matches_the_inbox(self):
        # (the Inbox's items come in pages of 50; its counts are totals)
        st, data = self.b.api("GET", "/api/inbox?project=%s&limit=500" % P)
        self.assertEqual(st, 200)
        self.assertFalse(data.get("more"), "more than one page of Inbox items")
        inbox_requests = len([i for i in data["items"] if i.get("section") == "waiting" and i["key"].startswith("request:")])
        self.assertEqual(inbox_requests, 112)
        st, reqs = self.b.api("GET", "/api/requests?project=%s" % P)
        self.assertEqual((reqs.get("older") or {}).get("count"), 62, "older: %r" % reqs.get("older"))
        for w, th in ((1440, "light"), (1440, "dark"), (1024, "light"), (1024, "dark"), (820, "light")):
            with self.subTest(width=w, theme=th):
                b = self.fresh(width=w, theme=th)
                b.wait("document.querySelector('#requests-toggle .count') && "
                       "!document.querySelector('#requests-toggle .count').hidden", timeout=8)
                self.assertEqual(b.text("#requests-toggle .count"), "112")
                self.assertIn("112 need you", b.js("document.getElementById('requests-toggle').getAttribute('aria-label')"))
                badge = int(b.text("#inbox-open .count"))
                self.assertEqual(badge, data["waiting"])
                self.assertEqual(badge - inbox_requests, len([i for i in data["items"] if i.get("section") == "waiting"
                                                              and not i["key"].startswith("request:")]))
                b.click("#requests-toggle")
                b.wait("document.querySelector('.requests-older')")
                older = b.text(".requests-older")
                self.assertEqual(older, "62 older requests not listed (62 need you). pm request list shows them all.")
                self.assertEqual(b.js("document.querySelectorAll('#requests-panel .req-row').length"), 50)
                if w == 1440:
                    b.shot("requests-112-1440-%s" % th)
                self.header_ok("Requests 112")
                b.key("Escape")
                self.no_page_errors()
        # the phone: the Ask the PM button carries it
        b = self.fresh(width=390)
        self.assertEqual(b.js("document.querySelector('#new-task-fab .count').textContent"), "112")


# ====================================================================== carried-over-reopened-duplicates

class CarriedOverDuplicate(S12Case):
    """carried-over-reopened-duplicates: a closed sprint's strip counts a
    carried task that is a reopened duplicate, like the burn-up."""

    seed_fn = staticmethod(qa.seed)

    @classmethod
    def prepare(cls, b):
        from pmtool import db
        with contextlib.closing(b.conn()) as c:
            db.update_task(c, P, "cart-count-badge", status="backlog")  # reopened duplicate
            db.close_sprint(c, P, "Sprint 3", carry_to="Sprint 4")
            db.start_sprint(c, P, "Sprint 4")

    def test_strip_counts_the_reopened_duplicate(self):
        from pmtool import db
        b = self.b
        t = b.task("cart-count-badge")
        self.assertEqual((t["status"], t["sprint"]), ("backlog", "Sprint 4"))
        self.assertTrue(t["duplicate_of"], "the reopened duplicate lost its duplicate_of: the case isn't tested")
        with contextlib.closing(b.conn()) as c:
            s = db.get_sprint(c, P, "Sprint 3")
        retro = s["retro"] if isinstance(s["retro"], dict) else json.loads(s["retro"])
        carried = retro["carried"]
        self.assertIn("cart-count-badge", carried)
        here = [b.task(r["slug"]) for r in b.sql("SELECT slug FROM tasks WHERE project=? AND sprint='Sprint 3'", (P,))]
        done_here = [t for t in here if not (t["duplicate_of"] and t["status"] == "done")]
        want_total = len(done_here) + len(carried)
        for w, th in ((1440, "light"), (1024, "dark"), (390, "light")):
            with self.subTest(width=w, theme=th):
                b = self.fresh(width=w, theme=th)
                if w < 641:
                    b.click("#filters-toggle")
                    b.settle(0.3)
                b.click("#closed-toggle")
                b.settle(0.4)
                b.js("var s=document.getElementById('sprint');s.value='s:Sprint 3';"
                     "s.dispatchEvent(new Event('change',{bubbles:true}));true")
                b.wait("/Sprint 3/.test(document.getElementById('sprint-name').textContent)")
                b.settle(0.8)
                strip = re.search(r"(\d+)/(\d+) done", b.text("#sprint-strip"))
                self.assertIsNotNone(strip, b.text("#sprint-strip"))
                self.assertEqual(int(strip.group(2)), want_total, (strip.group(0), carried))
                legend = re.search(r"(\d+)\s*carried over", b.js("document.getElementById('sprint-legend').innerText"))
                self.assertIsNotNone(legend, b.js("document.getElementById('sprint-legend').innerText"))
                self.assertEqual(int(legend.group(1)), len(carried))
                if w >= 1024:
                    b.wait("!document.getElementById('burnup').hidden")
                    burn = re.search(r"(\d+) of (\d+) done", b.text("#burnup-summary"))
                    self.assertEqual(strip.groups(), burn.groups(), (strip.group(0), burn.group(0)))
                b.shot("carried-strip-%d-%s" % (w, th))
                self.no_page_errors()


# ====================================================================== peek-follow-ups

class PeekFollowUps(S12Case):
    """peek-follow-ups: the pinned peek (I), Esc, the shortcuts dialog, the
    card menu's Peek, a running run's time ticking, and its Chrome checks
    in the PM_BROWSER_TESTS suite."""

    seed_fn = staticmethod(qa.seed)

    def peek_now(self):
        return self.b.js(PEEK)

    def test_i_pins_and_toggles(self):
        for w, th in ((1440, "light"), (1024, "dark")):
            with self.subTest(width=w, theme=th):
                b = self.fresh(width=w, theme=th)
                b.focus_card("shipping-rates-api")
                b.key("i")
                b.wait("!!(%s)" % PEEK, timeout=3)
                time.sleep(1.5)  # no key held: it stays
                peek = self.peek_now()
                self.assertIsNotNone(peek, "the pinned peek closed on its own")
                self.assertIn("Shipping rates from the carrier API", peek["text"])
                self.assertRegex(peek["text"], r"I\s+or\s+Esc\s+to close")
                self.assertEqual(b.active()["dataId"], b.tid("shipping-rates-api"))
                self.assertFalse(b.js("document.getElementById('detail').open"))
                b.shot("pinned-peek-%d-%s" % (w, th))
                # arrows move it and it stays pinned
                b.key("ArrowDown")
                b.settle(0.6)
                moved = self.peek_now()
                self.assertIsNotNone(moved)
                self.assertNotIn("Shipping rates from the carrier API", moved["text"].split("\n")[0])
                # I again closes it, I opens it again
                b.key("i")
                self.assertIsNone(self.until(self.peek_now, None, 2))
                b.key("i")
                b.wait("!!(%s)" % PEEK, timeout=3)
                # Esc closes it; focus stays on the card, nothing else closed
                b.key("Escape")
                self.assertIsNone(self.until(self.peek_now, None, 2))
                self.assertTrue(b.active()["dataId"])
                self.assertFalse(b.js("document.getElementById('detail').open"))
                self.no_page_errors()

    def test_click_closes_and_card_menu_offers_peek(self):
        b = self.fresh()
        b.focus_card("invoice-pdf")
        b.key("F10", "shift")
        b.wait("!document.getElementById('quick-menu').hidden")
        acts = b.js("Array.from(document.querySelectorAll('#quick-menu [role^=menuitem]')).map(n=>[n.dataset.act,n.textContent.trim()])")
        self.assertIn("peek", [a[0] for a in acts], acts)
        b.click('#quick-menu [data-act="peek"]')
        b.wait("!!(%s)" % PEEK, timeout=3)
        time.sleep(1.0)
        self.assertIsNotNone(self.peek_now())
        b.mouse(5, 300)  # a click elsewhere
        self.assertIsNone(self.until(self.peek_now, None, 2))
        self.no_page_errors()

    def test_listed_in_the_shortcuts_dialog(self):
        b = self.fresh()
        self.blur()
        b.key("?", "shift")
        b.wait("document.getElementById('shortcuts').open")
        text = b.js("document.getElementById('shortcuts').innerText")
        self.assertRegex(text, r"(?s)\bI\b.{0,5}Pin the peek")
        b.shot("shortcuts-peek-1440-light")
        b.key("Escape")

    def test_not_on_touch_or_phone(self):
        for w, touch in ((390, None), (1024, True)):
            with self.subTest(width=w, touch=touch):
                b = self.fresh(width=w, touch=touch)
                if w < 641:
                    b.click('.lane-tab[data-status="review"]')
                    b.settle(0.4)
                b.focus_card("shipping-rates-api")
                b.key("i")
                time.sleep(1.0)
                self.assertIsNone(self.peek_now())

    def test_running_time_ticks_while_open(self):
        from pmtool import db, runs
        b = self.b
        real = db.now
        t0 = time.time() - 50
        db.now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0))
        try:
            with contextlib.closing(b.conn()) as c:
                runs.start_run(c, P, "stock-alerts", model="opus")
        finally:
            db.now = real
        b = self.fresh()
        b.focus_card("stock-alerts")
        b.key("i")
        b.wait("!!document.querySelector('#card-peek [data-since]')", timeout=6)
        first = b.text("#card-peek [data-since]")
        self.assertEqual(first, "<1m")
        b.wait("document.querySelector('#card-peek [data-since]').textContent === '1m'", timeout=45)
        self.assertIsNotNone(self.peek_now(), "the peek closed while waiting")
        self.assertIn("Run 1 running, opus, 1m", self.peek_now()["text"])  # pass 2: gaps, not " · "
        # the card's own run chip says the same
        self.assertIn("1m", b.text(b.card_sel("stock-alerts", part="[data-since]")))
        b.key("Escape")
        self.no_page_errors()

    def test_chrome_checks_are_in_the_browser_suite(self):
        src = (ROOT / "tests" / "test_board_peek.py").read_text(encoding="utf-8")
        self.assertIn('@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")\nclass TestPinnedPeekInChrome', src)
        for name in ("test_i_pins_arrows_move_it_and_say_each_card", "test_escape_click_and_focus_leaving_close_it",
                     "test_running_time_ticks_and_stops_when_closed", "test_tap_opens_the_card_and_hold_peeks"):
            self.assertIn("def %s(" % name, src)
        # and they pass with PM_BROWSER_TESTS=1 (temp PM_DB / PM_HOME; the
        # suite serves its own temp DBs). HOME is kept: under a temp HOME
        # headless Chrome on macOS never answers Page.navigate (every Chrome
        # test of the module times out, the board is never reached), with
        # this suite and with ours alike; an environment matter, not the
        # board's.
        rc, out = peek_suite.run(temp_home=False)
        self.assertEqual(rc, 0, out[-3000:])
        self.assertRegex(out, r"test_running_time_ticks_and_stops_when_closed \(.*\) \.\.\. ok")
        self.assertRegex(out, r"test_i_pins_arrows_move_it_and_say_each_card \(.*\) \.\.\. ok")
        self.assertNotRegex(out, r"InChrome\.\w+\) \.\.\. skipped")


# ====================================================================== Sprint 11 bugs fixed in Sprint 12

class S11BugsRetest(S12Case):
    seed_fn = staticmethod(qa.seed_s10)

    def words(self):
        return self.b.js("""(function(){function on(sel){var l=document.querySelector(sel);
          return !!l&&__qa.shown(l)&&l.getBoundingClientRect().width>2}
          return {triage:on('.triage-open .triage-open-text'), inbox:on('#inbox-open .inbox-label'),
                  requests:on('#requests-toggle .requests-label')}})()""")

    def test_header_words_agree(self):
        # qa-bug-header-inbox-word-1280 (fixed in qa-fixes-s11-a, 50a0db3)
        for w, touch, want in ((1280, False, False), (1366, False, False), (1439, False, False),
                               (1440, False, True), (1440, True, False), (1599, True, False), (1600, True, True)):
            for th in ("light", "dark"):
                with self.subTest(width=w, touch=touch, theme=th):
                    b = self.fresh(width=w, theme=th, touch=touch)
                    got = self.words()
                    self.assertEqual(got, {"triage": want, "inbox": want, "requests": want}, got)
                    self.header_ok("words %d" % w)
                    if th == "light" and w in (1280, 1440):
                        b.shot("header-words-%d-%s" % (w, "touch" if touch else "mouse"))

    def test_squads_direct_load_has_the_page_buttons(self):
        # qa-bug-squads-direct-load-no-inbox (fixed in board-leftovers-5, 5fbc9c3)
        ids = ("inbox-open", "triage-open", "requests-toggle")
        for w, th in WT:
            with self.subTest(width=w, theme=th):
                b = self.fresh(width=w, theme=th)
                b.click("#nav-squads")
                b.wait("location.pathname.indexOf('/squads') === 0")
                b.settle(1.0)
                if w < 641:
                    b.click("#filters-toggle")
                    b.settle(0.3)
                via_tab = {i: b.visible("#" + i) for i in ids}
                b.open("/squads")
                b.settle(2.0)
                if w < 641:
                    b.click("#filters-toggle")
                    b.settle(0.3)
                direct = {i: b.visible("#" + i) for i in ids}
                self.assertEqual(direct, via_tab, "header buttons on a direct load of /squads")
                self.assertTrue(direct["inbox-open"])
                if w >= 641:
                    self.assertEqual(direct, {i: True for i in ids})
                b.shot("squads-direct-%d-%s" % (w, th))
                self.no_page_errors()


# ====================================================================== writes with the page token

class WritesWithToken(S12Case):
    """Every board write from the core pages carries the page token: drag,
    quick edit, bulk edit, comment, the Ask box, the New task form, a view,
    Insights' range (a pref). No 403 (or any failed write) in any flow."""

    seed_fn = staticmethod(qa.seed)

    def writes(self):
        return self.b.js("window.__qaWrites || []")

    def assertWritesOk(self, what, at_least=1):
        w = self.writes()
        self.assertGreaterEqual(len(w), at_least, "%s: no write seen" % what)
        bad = [x for x in w if not (200 <= x["s"] < 300)]
        self.assertEqual(bad, [], "%s: failed writes %r" % (what, bad))
        errs = [e for e in sweep.console_errors(self.b) if "403" in e or "Forbidden" in e]
        self.assertEqual(errs, [], what)
        return w

    def test_drag_quick_edit_bulk(self):
        b = self.fresh()
        # drag a Backlog card into In progress
        b.set_order("manual")
        dst = b.lane_ids("in_progress")
        got = b.drag(b.handle_sel("newsletter-signup"), lambda: b.card_point(dst[0], "top"))
        self.assertTrue(got["started"], "the drag didn't start")
        self.assertEqual(self.until(lambda: b.task("newsletter-signup")["status"], "in_progress"), "in_progress")
        self.assertWritesOk("drag")
        # quick edit: P then 1
        b.focus_card("stock-alerts")
        b.key("p")
        b.wait("!document.getElementById('quick-menu').hidden")
        b.key("1")
        b.wait("!document.getElementById('undo-toast').hidden")
        self.assertEqual(b.task("stock-alerts")["priority"], "P0")
        b.key("z", "ctrl")
        b.settle(0.8)
        self.assertEqual(b.task("stock-alerts")["priority"], "P2")
        self.assertWritesOk("quick edit and undo", 2)
        # bulk: two cards, priority P1
        b.focus_card("checkout-coupon-field")
        b.key("x")
        b.focus_card("stock-alerts")
        b.key("x")
        b.wait("!document.getElementById('bulk-bar').hidden")
        b.key("p")
        b.wait("!document.getElementById('quick-menu').hidden || !document.getElementById('bulk-menu').hidden")
        b.key("2")
        end = time.time() + 5
        while time.time() < end and b.task("checkout-coupon-field")["priority"] != "P1":
            time.sleep(0.1)
        self.assertEqual((b.task("checkout-coupon-field")["priority"], b.task("stock-alerts")["priority"]), ("P1", "P1"))
        b.key("Escape")
        self.assertWritesOk("bulk")
        self.no_page_errors()

    def test_comment_ask_new_task_view_pref(self):
        b = self.fresh()
        # a comment from the sheet
        b.click(b.card_sel("invoice-pdf"))
        b.wait("document.getElementById('detail').open")
        b.wait("!!document.getElementById('comment-new')")
        b.js("document.getElementById('comment-new').focus();true")
        b.type("Looks good on A4, QA comment")
        b.click("#comment-form button[type=submit]")
        b.wait("document.getElementById('detail-thread').innerText.indexOf('QA comment') >= 0", timeout=8)
        self.assertTrue(b.sql("SELECT id FROM comments WHERE body LIKE '%QA comment%'"))
        b.key("Escape")
        b.wait("!document.getElementById('detail').open")
        self.assertWritesOk("comment")
        # the Ask box (fake assistant)
        self.blur()
        b.key("c")
        b.wait("document.getElementById('ask').open")
        b.type("Add a returns page for QA")
        b.click("#ask-send")
        b.wait("document.getElementById('ask-result-h')", timeout=20)
        self.assertTrue(b.sql("SELECT id FROM requests WHERE body = 'Add a returns page for QA'"))
        b.key("Escape")
        b.wait("!document.getElementById('ask').open")
        self.assertWritesOk("ask box")
        # the New task form
        b.click('.lane[data-status="backlog"] .lane-add')
        b.wait("document.getElementById('create').open")
        b.type("QA token check task")
        b.key("Enter", "ctrl")
        b.wait("!document.getElementById('create').open")
        self.assertIsNotNone(b.task("qa-token-check-task"))
        self.assertWritesOk("new task")
        # save a view (Views menu)
        st, views = b.api("GET", "/api/views/%s" % P)
        before = len(views.get("views", views) if isinstance(views, dict) else views)
        self.blur()
        b.key("v")
        b.wait("!document.getElementById('views-pop').hidden")
        save = b.js("(function(){var n=Array.from(document.querySelectorAll('#views-pop button')).find(n=>/^Save/.test(n.textContent.trim()));"
                    "if(!n)return false;n.click();return true})()")
        self.assertTrue(save, "no 'Save current view…' in the Views menu")
        b.settle(0.3)
        b.type("QA view")
        b.key("Enter")
        b.settle(0.8)
        st, views = b.api("GET", "/api/views/%s" % P)
        after = len(views.get("views", views) if isinstance(views, dict) else views)
        self.assertEqual(after, before + 1)
        self.assertWritesOk("save a view")
        b.key("Escape")
        # Insights: the range is a pref write
        b.open("/insights")
        b.wait("document.querySelector('.ins-range')")
        b.click('.ins-range button[data-range="3"]')
        b.settle(1.2)
        b.click('.ins-range button[data-range="all"]')
        b.settle(1.2)
        w = self.assertWritesOk("Insights range")
        self.assertTrue(any("/api/prefs" in x["u"] for x in w), w)
        self.no_page_errors()


# ====================================================================== sweep

class CoreSweep(unittest.TestCase):
    """Every core surface (Sprints 9-12) at 390/1024/1440 x light/dark:
    no page overflow, header one row from 1024 px, overlays inside the
    window, no clipped header text, no window or console error (403s
    included), text contrast (scripts/qa/s12_core_sweep.py)."""

    def test_every_surface(self):
        if CHROME is None:
            self.skipTest("Chrome is not installed")
        out = SHOTS / "sweep"
        with qa.Board(shots=out, seed_fn=seed.seed_s12) as b:
            sweep.prepare(b)
            res = sweep.run(b, out, log=lambda *a: None)
        self.assertEqual(len(res), len(sweep.ALL_SURFACES) * 6)
        bad = ["%s %d %s: %s" % (r["surface"], r["width"], r["theme"], "; ".join(r["issues"])) for r in res if r["issues"]]
        self.assertEqual(bad, [], "\n".join(bad))


if __name__ == "__main__":
    unittest.main()
