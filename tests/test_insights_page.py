"""The Insights page, second design (insights-page-2;
docs/design/insights-2.md): the analyst's insights above the findings,
from GET /api/insights/<project>/current and GET /api/insights/findings.

Static checks always run: the modules and stylesheets, the old page gone
(its modules and GET /api/insights), the mock's five insights valid in the
store's shape. The Chrome checks need PM_BROWSER_TESTS=1 (and Chrome);
PM_SHOTS_DIR=<dir> keeps their screenshots. They seed one project per
state of the design's section 5.5 through the store's own functions
(tests/insights_page_seed.py; no analyst exists yet) and drive the page
with real key and mouse events at 390, 1024 and 1440 px, light and dark.
Where the routes that change an insight (insights-reactions) are not in
this pm, the checks that need them add stand-ins that keep to their
contract (docs/insights-store.md, section 12.5) for the test only."""
import json
import os
import re
import time
import unittest
from unittest import mock

from pmtool import db, insights_run, insights_store as st, routes
from tests import board_files, insights_page_seed as seed
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser
from tests.test_server import ServerTestCase

read = board_files.read
MODULES = ("insights.js", "insights-run.js", "insights-cards.js", "insights-receipts.js", "insights-react.js",
           "insights-trend.js", "insights-findings.js", "insights-traces.js")
GONE = ("insights-view.js", "insights-charts.js", "insights-geom.js", "insights-over.js")
CSS = ("css/540-insights.css", "css/545-insights-2.css")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestStatic(unittest.TestCase):
    def test_modules_are_served_small_and_safe(self):
        feats = board_files.features()
        self.assertEqual(feats["insights"][:2], ("insights.js", 540))
        for name in MODULES:
            with self.subTest(name=name):
                self.assertIn(name, board_files.MODULES)
                js = read(name)
                self.assertTrue(js.startswith("// PM local board: "), name)
                self.assertLessEqual(len(js.splitlines()), 400, name)
                self.assertNotRegex(js, r"\.(innerHTML|outerHTML)\s*=|insertAdjacentHTML", name)
                self.assertRegex(js, r"feature\(\{ name: \"insights", name)
        for name in GONE:
            self.assertNotIn(name, board_files.MODULES)
            self.assertFalse(os.path.exists(os.path.join(ROOT, "pmtool", "static", name)), name)

    def test_stylesheets_use_tokens_only(self):
        from pmtool import board_assets
        for name in CSS:
            with self.subTest(css=name):
                self.assertIn("/" + name, board_assets.stylesheets())
                css = read(name)
                self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b")
                self.assertNotRegex(css, r"rgba?\(|hsla?\(")
                self.assertNotRegex(css, r"text-transform:\s*uppercase")
                self.assertEqual(css.count("{"), css.count("}"))
                self.assertIn("contrast:", css)
        self.assertNotIn(".ins-svg", board_files.css())
        self.assertNotIn(".ins-kpi", board_files.css())

    def test_ways_in_and_the_strip_link(self):
        src = read("insights.js")
        self.assertIn('pageRoute("insights", "/insights");', src)
        self.assertIn('goKey("n", "Insights"', src)
        self.assertIn('id: "go:insights"', src)
        self.assertIn('link.dataset.navFit = "end";', src)
        self.assertIn('"See what stands out in Insights"', src)
        self.assertNotIn("Compare sprints", src)
        for name in board_files.MODULES:
            if name != "insights.js":
                self.assertIsNone(re.search(r'goKey\("n"', read(name)), name)

    def test_the_page_words(self):
        js = "".join(read(n) for n in MODULES)
        for text in ("the analyst, an AI, drew on ", "Every figure links to where it comes from.",
                     "None yet.", "Write insights now", "Look again", "The analyst is reading the project",
                     "The insights below are from ", "the new ones replace them when it finishes.",
                     "The analyst stopped before it finished: ", "Nothing it wrote was kept.", "Try again",
                     "The analyst found nothing worth a conclusion on ", "Rests on ", "Also on ",
                     '"Why. "', '"What to change. "', "Evidence (", "Dismiss", "This is wrong", "Undo",
                     "Written by the analyst from these records; pm checked that each figure is in its receipt "
                     "before the insight was shown.", "What is wrong with it?", "Why dismiss it?",
                     "You dismissed this on ", "You marked this wrong on ", "Filed as ",
                     "Insights are per project. Pick one in the Project menu.",
                     "Insights can't be written from this board yet",
                     "They are facts, not conclusions; the insights above cite them.",
                     "and N more".replace("N", '" + rest.length + "'), "Nothing stands out "):
            self.assertIn(text, js)

    def test_findings_join_claim_and_detail_from_the_fields(self):
        js = read("insights-findings.js")
        self.assertIn('rest = f.claim ? (f.detail ? "; " + f.detail : ".") : ""', js)
        self.assertNotIn('indexOf("; ")', js)

    def test_mock_insights_are_valid_store_insights(self):
        items = seed.mock_insights()
        self.assertEqual([i["key"] for i in items], [
            "review-passes-what-qa-fails", "latest-fixes-unchecked", "masking-by-form-never-converges",
            "pm-signals-unread", "merge-conflicts-flat"])
        for i in items:
            st.clean_insight(i)

    def test_changelog_fragment(self):
        from tests.changelog_entry import entry
        self.assertIn("GET /api/insights", entry("insights-page-2"))


class TestRoutes(ServerTestCase):
    def test_page_served_and_old_route_gone(self):
        resp, html = self.request("GET", "/insights?project=alpha")
        self.assertEqual(resp.status, 200)
        self.assertIn(b'id="nav-board"', html)
        self.assertIn("error", self.get("/api/insights?project=alpha", status=404))
        self.assertIn("findings", self.get("/api/insights/findings?project=alpha"))
        cur = self.get("/api/insights/alpha/current")
        self.assertIsNone(cur["run"])


# ------------------------------------------------------------ Chrome

STATES = ("demo", "acted", "none", "first", "reading", "failed", "nothing", "react", "none-off")


def prepare(conn):
    seed.findings(conn, "demo")
    seed.done_run(conn, "demo")
    for p in STATES[1:]:
        db.upsert_project(conn, p, goal="g")
        db.add_sprint(conn, p, "Sprint 1", goal="first")
        db.start_sprint(conn, p, "Sprint 1")
        for i in range(6):
            db.add_task(conn, p, "t%d-%s" % (i, p), "Task %d" % i, sprint="Sprint 1")
        seed.findings(conn, p)
    seed.acted(conn, "acted", seed.done_run(conn, "acted"))
    seed.running_run(conn, "first")
    seed.done_run(conn, "reading")
    seed.running_run(conn, "reading")
    seed.done_run(conn, "failed")
    seed.failed_run(conn, "failed")
    seed.done_run(conn, "nothing", items=[])
    seed.done_run(conn, "react")
    from pmtool import prefs
    prefs.set_pref(conn, "project", "assistant.enabled", False, project="none-off")
    conn.commit()


# What each state shows (docs/design/insights-2.md, 5.5), and what it doesn't.
EXPECT = {
    "demo": (["5 conclusions the analyst, an AI, drew on ", "Every figure links to where it comes from.",
              "Work passes review, then fails QA", "Rests on sprint figures, 4 QA reports",
              "Why. QA's reports give the reason", "What to change. Have the merge check", "Findings"],
             ["None yet.", "The analyst is reading"]),
    "acted": (["Filed as merge-runs-area-qa on ", "Backlog", "Added as the convention conv-change-method",
               "You marked this wrong on ", "You dismissed this on ", "Your reason: “Not now"], []),
    # Nothing written yet, on a pm with the analyst's run route (this one):
    # the box offers the run. Without the route, or with the assistant off,
    # the button is off and the box says why (test_8).
    "none": (["Conclusions about how this project goes, written by an AI analyst from the project's own records. None yet.",
              "The analyst reads this project's sprints", "Write insights now",
              "It runs by itself when a sprint closes.", "Findings"],
             ["Look again", "Insights can't be written from this board yet", "which is off for this project"]),
    "first": (["None yet.", "The analyst is reading the project: QA reports, 4 of 7.",
               "Its insights show here when it finishes.", "Findings"], ["Write insights now"]),
    "reading": (["The analyst is reading the project: QA reports, 4 of 7.", "The insights below are from ",
                 "the new ones replace them when it finishes.", "Work passes review"], []),
    "failed": (["The analyst stopped before it finished: it reached its limit of 40 turns.",
                "Nothing it wrote was kept. The insights below are from ", "Try again", "Work passes review"], []),
    "nothing": (["The analyst found nothing worth a conclusion on ", "Findings"], ["None yet.", "Write insights now"]),
}
READY = ("(() => { const v = document.getElementById('insights-view'); return !!v && !v.hidden &&"
         " v.dataset.caps === 'known' && !/Loading/.test(document.querySelector('.ins-status').textContent) &&"
         " !!document.querySelector('.ins-sub').textContent && document.querySelectorAll('.fnd').length > 0; })()")


def key(b, k, vk, text=""):
    for t in ("keyDown", "keyUp"):
        p = dict(type=t, key=k, code=k, windowsVirtualKeyCode=vk, modifiers=0)
        if t == "keyDown" and text:
            p["text"] = text
        b.cdp.call("Input.dispatchKeyEvent", **p)


def enter(b):
    key(b, "Enter", 13, "\r")


# Stand-ins for the routes of insights-reactions, to the contract of
# docs/insights-store.md, 12.5, when this pm has none (test only).
def _stub_react(req):
    p, iid, body = req.params["project"], int(req.params["insight"]), req.body
    if body.get("kind") in ("dismissed", "wrong") and not (body.get("text") or "").strip():
        raise routes.HTTPError(400, "say why", field="text")
    with req.conn:
        ins = st.add_reaction(req.conn, p, iid, body["kind"], body.get("text", ""),
                              ref="analyst-corrections" if body["kind"] == "wrong" else None)
    return {"insight": ins, "corrections": None, "kept": ins["acted"]}


def _stub_draft(req):
    p, iid, n = req.params["project"], int(req.params["insight"]), int(req.params["n"])
    a = st.get_insight(req.conn, p, iid)["actions"][n]
    return {"insight": iid, "action": n, "kind": a["kind"], "label": a["label"],
            "fields": {"slug": db.slugify(a["title"]), "title": a["title"], "detail": a.get("detail", ""),
                       "priority": a.get("priority", "P1"), "labels": a.get("labels", []), "sprint": None}}


def _stub_act(req):
    p, iid, n, f = req.params["project"], int(req.params["insight"]), int(req.params["n"]), req.body
    with req.conn:
        slug = db.slugify(f.get("slug") or f["title"])
        db.add_task(req.conn, p, slug, f["title"], detail=f.get("detail", ""), priority=f.get("priority", "P1"))
        ins = st.add_reaction(req.conn, p, iid, "acted", action=n, ref=slug)
    return 201, {"insight": ins, "made": {"kind": "task", "slug": slug, "status": "backlog"}}, None


STUBS = (("POST", "insights/<project>/<insight>/react", _stub_react),
         ("GET", "insights/<project>/<insight>/actions/<n>", _stub_draft),
         ("POST", "insights/<project>/<insight>/actions/<n>", _stub_act))


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestInsightsPageInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # The seeded running rows have no process: after the launch grace
        # the server would settle them as failed, so a slow sweep saw "its
        # process never ran" where it expects the running banner.
        grace = mock.patch.object(insights_run, "GRACE_S", float("inf"))
        grace.start()
        cls.addClassCleanup(grace.stop)
        cls.b = Browser(cls, n_tasks=20, prepare=prepare)

    def conn(self):
        c = db.connect(self.b.db_path)
        self.addCleanup(c.close)
        return c

    def stubs(self):
        """The reaction routes, when this pm has none."""
        table = routes.table()
        added = []
        for method, path, fn in STUBS:
            if routes.match(method, path.replace("<project>", "x").replace("<insight>", "1")
                            .replace("<n>", "0").split("/")) is None:
                r = routes.Route(method, path, "", "", fn)
                table.append(r)
                added.append(r)
        self.addCleanup(lambda: [table.remove(r) for r in added])

    def load(self, project, w=1440, mode="light", ready=READY):
        b = self.b
        b.size(w, 900)
        b.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": mode}])
        b.open("/insights?project=" + project)
        b.wait(ready, 15)
        time.sleep(0.3)
        return b

    def text(self):
        return self.b.js("document.getElementById('insights-view').innerText")

    def click(self, sel):
        b = self.b
        b.js("document.querySelector(%s).scrollIntoView({block: 'center'}), 1" % json.dumps(sel))
        time.sleep(0.1)
        b.click(*b.center(sel))

    def test_1_every_state_at_every_width_and_mode(self):
        for state, (want, not_want) in EXPECT.items():
            for w in (390, 1024, 1440):
                for mode in ("light", "dark"):
                    with self.subTest(state=state, width=w, mode=mode):
                        b = self.load(state, w, mode)
                        self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"),
                                         "overflow: %s %d %s" % (state, w, mode))
                        text = self.text()
                        for t in want:
                            self.assertIn(t, text)
                        for t in not_want:
                            self.assertNotIn(t, text)
                        self.assertNotRegex(text, r"\)the |\w\)the\b")
                        self.b.shot("insights-%s-%d-%s" % (state, w, mode))

    def test_2_all_projects_asks_for_one(self):
        b = self.load("demo", 1440, "light")
        b.js("import('/core.js').then(m => { m.switchProject(m.ALL, false); m.ui.render(); })")
        b.wait("/Insights are per project. Pick one in the Project menu./.test("
               "document.querySelector('.ins-status').textContent)", 10)
        self.assertTrue(b.js("document.querySelector('.ins-list').hidden"))
        b.shot("insights-all-projects-1440-light")

    def test_3_a_cited_figure_by_keyboard_then_by_mouse(self):
        b = self.load("demo", 1024, "dark")
        sel = '.ins[data-key="review-passes-what-qa-fails"] a.ins-cite[data-rcpt="a4"]'
        b.js("document.querySelector(%s).focus(), 1" % json.dumps(sel))
        enter(b)
        b.wait("document.activeElement && document.activeElement.dataset.rcpt === 'a4'"
               " && document.activeElement.classList.contains('rcpt')")
        art = '.ins[data-key="review-passes-what-qa-fails"]'
        self.assertEqual(b.js("document.querySelector('%s .ins-ev-toggle').getAttribute('aria-expanded')" % art), "true")
        self.assertEqual(b.js("document.querySelector('%s .rcpt[data-hit]').dataset.rcpt" % art), "a4")
        self.assertEqual(b.js("document.querySelector(%s).getAttribute('aria-current')" % json.dumps(sel)), "true")
        self.assertIn("none breaks a delivered done definition", b.js("document.activeElement.innerText"))
        b.shot("insights-receipt-by-keyboard-1024-dark")
        # By mouse, in another insight: its own evidence opens and takes over.
        other = '.ins[data-key="merge-conflicts-flat"] a.ins-cite[data-rcpt="d2"]'
        self.click(other)
        b.wait("document.activeElement && document.activeElement.dataset.rcpt === 'd2'")
        self.assertEqual(b.js("document.querySelectorAll('.rcpt[data-hit]').length"), 1)
        # A receipt that is a finding leads to it, below (all sprints if need be).
        self.click('.ins[data-key="latest-fixes-unchecked"] .ins-ev-toggle')
        fin = '.ins[data-key="latest-fixes-unchecked"] .rcpt[data-rcpt="b1"] .rcpt-where a'
        self.click(fin)
        b.wait("document.activeElement && document.activeElement.classList.contains('fnd')"
               " && document.activeElement.dataset.id === 'came_back:header-overflow-untested-widths'", 8)
        self.assertEqual(b.js("document.activeElement.dataset.hit"), "true")

    def test_4_reading_order_chart_alternative_and_findings(self):
        b = self.load("demo", 1440, "light")
        order = b.js("[...document.querySelector('.ins[data-key=\"review-passes-what-qa-fails\"]').querySelectorAll("
                     "'h3, .ins-src, .ins-facts, .ins-why, .ins-change, .ins-foot button, .trend-chart')]"
                     ".map(n => n.tagName === 'BUTTON' ? 'button' : n.className.split(' ').pop())")
        self.assertEqual(order[:5], ["", "ins-src", "ins-facts", "ins-why", "ins-change"])
        self.assertTrue(order.index("trend-chart") > order.index("ins-change"))
        self.assertEqual(order[-4:], ["button", "button", "button", "button"])
        label = b.js("document.querySelector('.ins[data-key=\"review-passes-what-qa-fails\"] .trend-chart')"
                     ".getAttribute('aria-label')")
        self.assertIn("Bugs QA filed: S9 1.6, S10 1.7, S11 6.5", label)
        self.assertEqual(b.js("document.querySelectorAll('.ins-cite').length >= 30"), True)
        # Findings: claim and detail from the fields, joined by "; ".
        claims = b.js("[...document.querySelectorAll('.fnd-claim')].map(p => p.textContent)")
        self.assertTrue(claims)
        for c in claims:
            self.assertRegex(c, r"\); the latest, on \d+ \w+, ")
        # A long task list folds and opens in place, focus on its first link.
        more = '.fnd[data-id="came_back:header-overflow-untested-widths"] .fnd-more'
        self.assertEqual(b.js("document.querySelector(%s).textContent" % json.dumps(more)), "and 3 more")
        self.click(more)
        b.wait("document.activeElement.tagName === 'A' && !!document.activeElement.closest('.fnd-more-list')")
        self.assertEqual(b.js("document.querySelector(%s).getAttribute('aria-expanded')" % json.dumps(more)), "true")
        focused = b.js("document.activeElement.textContent")
        # The engine says something new (a poll): the list stays open and
        # the focus stays on the same link.
        from pmtool import kb
        c = self.conn()
        kb.add_attempt(c, "demo", "header-overflow-untested-widths", "Attempt 11", outcome="failed", observed="QA")
        b.wait("/has needed 11 attempts/.test(document.querySelector('.fnd[data-id=\"came_back:"
               "header-overflow-untested-widths\"]').textContent)", 20)
        self.assertEqual(b.js("document.querySelector(%s).getAttribute('aria-expanded')" % json.dumps(more)), "true")
        self.assertEqual(b.js("document.activeElement.textContent"), focused)

    def test_5_controls_off_with_the_reason_without_the_routes(self):
        if routes.match("POST", ["insights", "x", "1", "react"]) is not None:
            self.skipTest("this pm has the reaction routes")
        b = self.load("demo", 1440, "light")
        b.wait("document.querySelector('.ins-dismiss').disabled")
        self.assertIn("This board shows the insights but can't change them yet",
                      b.js("document.getElementById('ins-off').textContent"))
        self.assertIn("ins-off", b.js("document.querySelector('.ins-dismiss').getAttribute('aria-describedby')"))
        self.assertTrue(b.js("document.getElementById('ins-again').disabled"))

    def box_state(self):
        return self.b.js("({ off: document.querySelector('.ins-empty .primary').disabled,"
                         " text: document.getElementById('insights-view').innerText })")

    def test_8_nothing_written_yet_with_the_run_off(self):
        # The run route is there (this pm): Write insights now is on.
        self.load("none")
        got = self.box_state()
        self.assertFalse(got["off"])
        # The assistant off for the project: off, and the box says why.
        self.load("none-off")
        got = self.box_state()
        self.assertTrue(got["off"])
        self.assertIn("The analyst uses the assistant, which is off for this project", got["text"])
        self.assertNotIn("Insights can't be written from this board yet", got["text"])
        # A pm without the run route (older than insights-analyst-run): off,
        # with the reason. The route is taken out of the table for this test.
        table = routes.table()
        gone = [r for r in table if re.search(r"insights/<project>/run$", r.path)]
        self.assertTrue(gone)
        for r in gone:
            table.remove(r)
        self.addCleanup(table.extend, gone)
        self.load("none")
        got = self.box_state()
        self.assertTrue(got["off"])
        self.assertIn("Insights can't be written from this board yet: the analyst that writes them comes with a newer "
                      "version of pm.", got["text"])

    def test_6_dismiss_undo_and_a_poll_keeps_evidence_and_the_typed_reason(self):
        self.stubs()
        b = self.load("react", 1440, "light")
        b.wait("!document.querySelector('.ins-dismiss').disabled", 8)
        ids = {i["key"]: i["id"] for i in st.show(self.conn(), "react")["insights"]}
        a, z = '.ins[data-key="latest-fixes-unchecked"]', '.ins[data-key="review-passes-what-qa-fails"]'
        self.click(a + " .ins-ev-toggle")
        self.click(z + " .ins-wrong")
        b.wait("document.activeElement.tagName === 'TEXTAREA'")
        b.cdp.call("Input.insertText", text="The QA rounds since Sprint 18")
        # A poll brings a reaction to both insights (each is rebuilt).
        c = self.conn()
        db.add_task(c, "react", "qa-s18", "QA of Sprints 18 to 24")
        db.add_task(c, "react", "mrq", "Merge check runs QA")
        st.add_reaction(c, "react", ids["latest-fixes-unchecked"], "acted", action=0, ref="qa-s18")
        st.add_reaction(c, "react", ids["review-passes-what-qa-fails"], "acted", action=0, ref="mrq")
        c.commit()
        b.wait("document.querySelectorAll('.ins-done').length >= 2", 15)
        time.sleep(0.3)
        self.assertEqual(b.js("document.querySelector('%s .ins-ev-toggle').getAttribute('aria-expanded')" % a), "true")
        self.assertFalse(b.js("document.querySelector('%s .ins-ev').hidden" % a))
        self.assertEqual(b.js("document.activeElement.value"), "The QA rounds since Sprint 18")
        self.assertTrue(b.js("!!document.activeElement.closest(%s)" % json.dumps(z)))
        b.shot("insights-poll-kept-1440-light")
        # Send it by keyboard: it folds, with the reason and Undo.
        b.cdp.call("Input.insertText", text=" are not covered.")
        b.js("document.activeElement.closest('form').querySelector('.primary').focus(), 1")
        enter(b)
        b.wait("!!document.querySelector('%s[data-folded=\"wrong\"]')" % z, 10)
        b.wait("document.activeElement.classList.contains('ins-undo')", 5)
        self.assertIn("Saved as a correction in the knowledge base (analyst-corrections): “The QA rounds since Sprint 18 "
                      "are not covered.”", b.js("document.querySelector(%s).innerText" % json.dumps(z)))
        enter(b)
        b.wait("!document.querySelector('%s[data-folded]')" % z, 10)
        self.assertEqual(st.get_insight(self.conn(), "react", ids["review-passes-what-qa-fails"])["state"], "open")

    def test_7_file_a_task_from_an_insight_and_from_a_finding(self):
        self.stubs()
        b = self.load("react", 1024, "light")
        b.wait("!document.querySelector('.ins[data-key=\"pm-signals-unread\"] .ins-act').disabled", 8)
        self.click('.ins[data-key="pm-signals-unread"] .ins-act')
        b.wait("document.getElementById('ins-act') && document.getElementById('ins-act').open", 8)
        self.assertEqual(b.js("document.getElementById('ins-act-title').value"), "Reader-side tests for signals to the PM")
        self.assertEqual(b.js("document.activeElement.id"), "ins-act-title")
        b.shot("insights-act-dialog-1024-light")
        b.js("document.querySelector('#ins-act .primary').focus(), 1")
        enter(b)
        b.wait("document.querySelector('.ins[data-key=\"pm-signals-unread\"] .ins-done') !== null", 10)
        self.assertIn("Filed as reader-side-tests-for-signals-to-the-pm on ",
                      b.js("document.querySelector('.ins[data-key=\"pm-signals-unread\"] .ins-done').textContent"))
        # A finding's File a task: the board's New task dialog, filled in.
        self.click('.fnd[data-id="came_back:board-requests-hidden-from-pm"] .fnd-act button')
        b.wait("document.getElementById('create').open")
        self.assertTrue(b.js("document.getElementById('create-title').value.length > 10"))
        key(b, "Escape", 27)
        time.sleep(0.3)
        if b.js("document.getElementById('create').open"):
            b.js("document.getElementById('create-discard') && document.getElementById('create-discard').click(), 1")
