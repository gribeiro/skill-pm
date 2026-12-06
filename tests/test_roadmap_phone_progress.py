"""The floating phone action leaves planned Roadmap progress readable."""
import unittest

from pmtool import db, roadmap
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser

PROJECT = "qa-extra"


def seed(conn):
    db.upsert_project(conn, PROJECT)
    for sprint, title, goal, count in (
        ("Sprint 2", "Header and phone", "The goal of header and phone.", 4),
        ("Sprint 3", "Squads page revamp with a goal title long enough to wrap on a phone and still keep its grip",
         "The goal of squads page revamp with a goal title long enough to wrap on a phone and still keep its grip.", 2),
    ):
        db.add_sprint(conn, PROJECT, sprint)
        item = roadmap.add_item(conn, PROJECT, title, goal=goal)
        roadmap.approve(conn, PROJECT, [item["id"]])
        for i in range(count):
            db.add_task(conn, PROJECT, f"task-{sprint[-1]}-{i}", f"Task {i + 1}", sprint=sprint)
        roadmap.mark_planned(conn, PROJECT, item["id"], sprint)
    db.start_sprint(conn, PROJECT, "Sprint 2")


PROGRESS = """(() => {
  const card = [...document.querySelectorAll('.rm-item.is-planned .rm-card')]
    .find(card => card.querySelector('.rm-title').textContent.startsWith('Squads page revamp'));
  const meta = [...card.querySelectorAll('.rm-meta > *')].find(n => n.textContent === '0/2 tasks done');
  const range = document.createRange();
  range.selectNodeContents(meta);
  const text = [...range.getClientRects()];
  const fab = document.getElementById('new-task-fab').getBoundingClientRect();
  return {
    visible: text.length > 0 && text.every(r => r.width > 0 && r.top >= 0 && r.bottom <= innerHeight),
    overlaps: text.some(r => r.left < fab.right && r.right > fab.left && r.top < fab.bottom && r.bottom > fab.top),
    text: text.map(r => r.toJSON()),
    fab: fab.toJSON(),
  };
})()"""


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestRoadmapPhoneProgress(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, prepare=seed)

    def test_progress_is_readable_at_initial_scroll(self):
        b = self.b
        b.cdp.call("Emulation.setDeviceMetricsOverride", width=390, height=844,
                   deviceScaleFactor=1, mobile=True)
        b.cdp.call("Emulation.setTouchEmulationEnabled", enabled=True)
        pages = (
            ("board", "/", ".board-layout"),
            ("roadmap", "/roadmap", "#roadmap-view .rm-item.is-planned"),
            ("inbox", "/inbox", "#inbox-view"),
            ("skills", "/skills", "#skills-view"),
        )
        for theme in ("light", "dark"):
            b.cdp.call("Emulation.setEmulatedMedia",
                       features=[{"name": "prefers-color-scheme", "value": theme}])
            for name, path, selector in pages:
                with self.subTest(page=name, theme=theme):
                    b.open(f"{path}?project={PROJECT}")
                    b.wait(f"!!document.querySelector({selector!r})?.getClientRects().length")
                    self.assertEqual(b.js("[innerWidth, innerHeight, scrollY]"), [390, 844, 0])
                    self.assertEqual(b.js("matchMedia('(prefers-color-scheme: dark)').matches"), theme == "dark")
                    self.assertLessEqual(b.js("document.documentElement.scrollWidth"), 390)
                    b.shot(f"{name}-390-{theme}")
                    visible = b.js("document.getElementById('new-task-fab').checkVisibility({visibilityProperty: true})")
                    self.assertEqual(visible, name != "inbox")
                    if name == "roadmap":
                        progress = b.js(PROGRESS)
                        self.assertTrue(progress["visible"], progress)
                        self.assertFalse(progress["overlaps"], progress)
                        b.click(*b.center("#new-task-fab"))
                        b.wait("document.getElementById('ask').open")
                        b.key("Escape")
                        b.wait("!document.getElementById('ask').open")
