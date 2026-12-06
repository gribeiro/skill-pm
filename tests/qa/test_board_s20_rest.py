"""Independent Sprint 20 board checks with a disposable server and real input."""

import json
import os
from pathlib import Path
import sys
import unittest

from pmtool import kb, triage

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "qa"))
from board_qa import Board, OTHER_PROJECT, PROJECT, seed  # noqa: E402


def prepare(conn):
    facts = seed(conn)
    kb.add_entry(conn, PROJECT, "qa-page", "Packing guide", kind="page",
                 summary="How to pack an order.", body="Wrap each order.")
    for project, label in ((PROJECT, "Shop"), (OTHER_PROJECT, "Blog")):
        triage.add_item(conn, project, f"QA {label} finding", "Check the details.",
                        source="worker")
    return facts


@unittest.skipUnless(os.environ.get("PM_BROWSER_TESTS") == "1", "requires headless Chrome")
class Sprint20RemainingBoard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.board = Board(offline=True, seed_fn=prepare,
                          shots=os.environ.get("QA_SHOTS_DIR"))
        cls.board.__enter__()
        cls.addClassCleanup(cls.board.__exit__, None, None, None)

    def visible(self, selector):
        return "!!document.querySelector(%s)?.getClientRects().length" % json.dumps(selector)

    def shot(self, name):
        if os.environ.get("QA_SHOTS_DIR"):
            self.board.shot(f"{name}-{self.board.width}-{self.board.theme}")

    def test_activity_tracks_the_board_layout_and_sprint_stats_keep_their_values(self):
        b = self.board
        for mode in ("light", "dark"):
            for path in ("/", "/squad/web", "/squads", "/roadmap",
                         "/insights", "/kb", "/inbox", "/triage", "/settings"):
                b.open(path, 390, mode)
                for width in (390, 1024, 1440):
                    with self.subTest(mode=mode, width=width, path=path):
                        if width != b.width:
                            b.viewport(width, mode)
                            b.settle()
                        on_board = path in ("/", "/squad/web")
                        if on_board:
                            has_toggle = b.js(self.visible("#activity-toggle"))
                            if has_toggle:
                                b.click("#activity-toggle")
                            b.wait(self.visible("#activity"))
                            self.assertTrue(b.js("""
                                (() => {
                                  const rail = document.querySelector('#activity');
                                  const {left, right, width} = rail.getBoundingClientRect();
                                  return width > 100 && right > 0 && left < innerWidth;
                                })()
                            """))
                            if has_toggle:
                                b.key("Escape")
                            if width == 390 and not b.js(self.visible("#sprint-stats")):
                                b.click("#sprint-toggle")
                            b.wait(self.visible("#sprint-stats .sprint-stat-list"))
                            stats = b.js("document.querySelector('#sprint-stats').innerText")
                            self.assertIn("avg cycle", stats)
                            self.assertNotIn("Sprint stats", stats)
                            self.assertEqual("Whole sprint, all squads" in stats,
                                             path == "/squad/web")
                            self.shot("squad-stats" if path == "/squad/web" else "board-stats")
                        else:
                            self.assertFalse(b.js(self.visible("#activity-toggle")))
                        if width == 390:
                            self.assertEqual(
                                b.js(self.visible("#new-task-fab")),
                                path not in ("/inbox", "/triage", "/settings"))
                        self.assertLessEqual(b.js("document.documentElement.scrollWidth"),
                                             b.js("innerWidth"))

    def test_filters_foot_and_escape_return_focus(self):
        b = self.board
        for mode in ("light", "dark"):
            with self.subTest(mode=mode):
                b.open("/", 390, mode)
                b.click("#filters-toggle")
                b.wait(self.visible("#filters-close"))
                self.assertLess(b.js("document.querySelector('header.top').offsetHeight"),
                                b.js("innerHeight"))
                self.shot("filters-open")
                b.click("#filters-close")
                self.assertEqual(b.active()["id"], "filters-toggle")
                self.assertFalse(b.js(self.visible("#filters-close")))
                b.key("Enter")
                b.wait(self.visible("#filters-close"))
                b.click("#activity-toggle")
                b.key("Escape")
                self.assertFalse(b.js("document.querySelector('#activity').classList.contains('open')"))
                self.assertTrue(b.js(self.visible("#filters-close")))
                b.js("document.querySelector('#filters-toggle').focus()")
                b.key("Escape")
                self.assertEqual(b.active()["id"], "filters-toggle")
                self.assertFalse(b.js(self.visible("#filters-close")))

    def test_triage_switch_clears_visible_rows_while_the_next_project_loads(self):
        b = self.board
        b.open("/triage", 1024, "light")
        rows = "document.querySelector('.triage-list').innerText"
        b.wait(f"{rows}.includes('QA Shop finding')")
        b.js("""(() => {
          const original = window.fetch;
          window.qaTriageRequests = 0;
          window.fetch = function (resource, ...args) {
            if (new URL(resource, location.href).pathname !== '/api/triage/blog') {
              return original.call(this, resource, ...args);
            }
            window.qaTriageRequests++;
            return new Promise(resolve => {
              window.qaReleaseTriage = () => resolve(original.call(this, resource, ...args));
            });
          };
        })()""")
        try:
            b.js("""(() => {
              const picker = document.querySelector('#project');
              picker.value = 'blog';
              picker.dispatchEvent(new Event('change', {bubbles: true}));
            })()""")
            b.wait("window.qaTriageRequests > 0")
            self.assertNotIn("QA Shop finding", b.js(rows))
            b.viewport(1440, "light")
            self.assertEqual(b.js("window.qaTriageRequests"), 1)
            b.js("window.qaReleaseTriage()")
            b.wait(f"{rows}.includes('QA Blog finding')")
            self.assertNotIn("QA Shop finding", b.js(rows))
        finally:
            # Leaving this document drops the temporary fetch wrapper.
            b.cdp.call("Page.navigate", url="about:blank")

    def test_knowledge_entry_keeps_the_page_head_and_primary_links_still_align(self):
        b = self.board
        for mode in ("light", "dark"):
            for width in (390, 1024, 1440):
                with self.subTest(mode=mode, width=width):
                    b.open("/kb", width, mode)
                    heading = ".page:has(.kb-entry) .page-head-sub"
                    b.wait(self.visible(".plugin-page .page-head-sub"))
                    b.open(f"/kb?project={PROJECT}#entry=qa-page", width, mode, project=None)
                    b.wait(self.visible("#kb-entry-title"))
                    self.assertEqual(b.js("document.querySelector('#kb-entry-title').textContent"),
                                     "Packing guide")
                    b.wait(self.visible(heading))
                    self.assertTrue(b.js(f"document.querySelector({json.dumps(heading)}).innerText.trim()"))
                    self.shot("knowledge-entry")
                    if width == 1440:
                        positions = """Object.fromEntries([...document.querySelectorAll('nav.views > a')]
                            .filter(a => a.id && a.getClientRects().length)
                            .map(a => [a.id, a.getBoundingClientRect().left]))"""
                        kb_links = b.js(positions)
                        b.open("/squads", width, mode)
                        squads_links = b.js(positions)
                        shared = kb_links.keys() & squads_links.keys()
                        self.assertGreaterEqual(len(shared), 3)
                        for link in shared:
                            self.assertAlmostEqual(kb_links[link], squads_links[link],
                                                   delta=1, msg=link)
