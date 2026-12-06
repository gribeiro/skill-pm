"""Phone pages keep their last row clear of the floating Ask the PM button."""
from contextlib import ExitStack
import tempfile
import unittest
from unittest.mock import patch

from pmtool import db, roadmap, skills, squad_messages, squad_type_use, squads, text_mask, triage
from tests.test_board_leftovers_3 import BROWSER, Browser

PROJECT = "skillpm"
COMMAND = "pm squad grant research web"


def seed(conn):
    db.upsert_project(conn, PROJECT, goal="Verify screenshot delivery")
    db.add_sprint(conn, PROJECT, "Screenshots")
    db.start_sprint(conn, PROJECT, "Screenshots")
    squads.add_squad(conn, PROJECT, "layout", goal="Choose the layout")
    db.add_task(conn, PROJECT, "squad-preview", "Review the squad preview",
                squad="layout", sprint="Screenshots")
    squad_messages.ask(conn, PROJECT, "layout", {"questions": [{
        "header": "Preview", "question": "Which layout should we use?",
        "options": [{"label": "Cards"}, {"label": "Table"}],
    }]})
    squads.add_squad(conn, PROJECT, "research", goal="Check research setup")
    squad_type_use.set_type(conn, PROJECT, "research", "research")
    roadmap.add_item(conn, "demo", "Make the board easier to use on a phone")
    triage.add_item(conn, "demo", "Keep terminal commands readable", "Check the Squads overview.")
    skills.add(conn, "demo", {"slug": "review", "title": "Review the sprint",
                             "instructions": "Summarize the sprint's progress."}, writer=text_mask.USER)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestPhoneFabPageEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        stack = ExitStack()
        cls.addClassCleanup(stack.close)
        checkout = stack.enter_context(tempfile.TemporaryDirectory())
        stack.enter_context(patch("pmtool.routes.squads.project_repo", return_value=checkout))
        cls.b = Browser(cls, prepare=seed)
        cls.b.cdp.call("Emulation.setDeviceMetricsOverride", width=390, height=844,
                       deviceScaleFactor=1, mobile=True)
        cls.b.cdp.call("Emulation.setTouchEmulationEnabled", enabled=True)

    def load(self, path, theme, project=PROJECT):
        self.b.cdp.call("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": theme}])
        self.b.open(f"{path}?project={project}")
        self.assertEqual(self.b.js("[innerWidth, innerHeight, scrollY]"), [390, 844, 0])
        self.assertEqual(self.b.js("matchMedia('(prefers-color-scheme: dark)').matches"), theme == "dark")
        self.assertLessEqual(self.b.js("document.documentElement.scrollWidth"), 390)

    def settle_button(self):
        self.b.js("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
        self.b.wait("document.getElementById('new-task-fab').getAnimations().length === 0")

    def setup_text(self):
        return self.b.js("""(() => {
          const command = [...document.querySelectorAll('#squads-view code')]
            .find(n => n.textContent === %r);
          const range = document.createRange();
          const note = command.closest('p');
          range.selectNodeContents(note.firstChild);
          const explanation = [...range.getClientRects()];
          range.selectNodeContents(command);
          const lines = [...range.getClientRects()];
          const fab = document.getElementById('new-task-fab');
          const rect = fab.getBoundingClientRect();
          const overlaps = r => r.left < rect.right && r.right > rect.left &&
            r.top < rect.bottom && r.bottom > rect.top;
          return {
            readable: lines.length > 0 && lines.every(r => r.top >= 0 && r.bottom <= innerHeight),
            covered: fab.checkVisibility({visibilityProperty: true}) &&
              [...explanation, ...lines].some(overlaps),
            lines: lines.map(r => r.toJSON()), button: rect.toJSON()
          };
        })()""" % COMMAND)

    def test_squads_setup_text_is_clear(self):
        b = self.b
        for theme in ("light", "dark"):
            with self.subTest(theme=theme, scroll="top"):
                self.load("/squads", theme)
                b.wait("[...document.querySelectorAll('#squads-view code')].some(n => n.textContent === %r)" % COMMAND)
                self.settle_button()
                b.shot(f"squads-390-{theme}-initial")
                got = self.setup_text()
                self.assertFalse(got["covered"], got)
            with self.subTest(theme=theme, scroll="command"):
                # Put the command where QA saw it, a few pixels above the
                # button's lower edge. The note above it must also stay clear.
                b.js("""(() => {
                  const command = [...document.querySelectorAll('#squads-view code')]
                    .find(n => n.textContent === %r);
                  scrollBy(0, command.getBoundingClientRect().bottom - (innerHeight - 20));
                })()""" % COMMAND)
                self.settle_button()
                b.shot(f"squads-390-{theme}-command")
                got = self.setup_text()
                self.assertTrue(got["readable"], got)
                self.assertFalse(got["covered"], got)

    def test_end_of_each_phone_page(self):
        b = self.b
        pages = (
            ("squads", "/squads", "#squads-grid .sq-type-note", True, PROJECT),
            ("board", "/", "#board .card", True, "demo"),
            ("roadmap", "/roadmap", "#roadmap-view .rm-item", True, "demo"),
            ("inbox", "/inbox", "#inbox-view", False, "demo"),
            ("triage", "/triage", "#triage-view", False, "demo"),
            ("insights", "/insights", "#insights-view", True, "demo"),
            ("skills", "/skills", "#skills-view .skills-card", True, "demo"),
        )
        for theme in ("light", "dark"):
            for name, path, selector, has_fab, project in pages:
                with self.subTest(page=name, theme=theme):
                    self.load(path, theme, project)
                    b.wait(f"!!document.querySelector({selector!r})?.getClientRects().length")
                    self.settle_button()
                    b.shot(f"{name}-390-{theme}-top")
                    b.js("scrollTo(0, document.scrollingElement.scrollHeight)")
                    self.settle_button()
                    b.shot(f"{name}-390-{theme}-end")
                    got = b.js("""(() => {
                      const wrap = document.querySelector('main > .wrap');
                      const fab = document.getElementById('new-task-fab');
                      const contentEnd = wrap.getBoundingClientRect().bottom -
                        parseFloat(getComputedStyle(wrap).paddingBottom);
                      return {
                        atEnd: Math.abs(scrollY - (document.scrollingElement.scrollHeight - innerHeight)) <= 1,
                        button: fab.checkVisibility({visibilityProperty: true}),
                        gap: fab.getBoundingClientRect().top - contentEnd,
                      };
                    })()""")
                    self.assertTrue(got["atEnd"], got)
                    self.assertEqual(got["button"], has_fab, got)
                    if has_fab:
                        self.assertGreaterEqual(got["gap"], 8, got)
                    if name == "squads":
                        b.click(*b.center("#new-task-fab"))
                        b.wait("document.getElementById('ask').open")
                        b.key("Escape")
                        b.wait("!document.getElementById('ask').open")
