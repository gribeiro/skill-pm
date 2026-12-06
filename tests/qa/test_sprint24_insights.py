"""Sprint 24 Insights mock and active-run checks in isolated Chrome."""
from pathlib import Path
import unittest
from unittest import mock

from pmtool import insights_run
from tests.test_board_leftovers_4 import BROWSER, Browser
from tests.test_insights_page import prepare


MOCKS = Path(__file__).resolve().parents[2] / "docs" / "design" / "mocks"


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class Sprint24InsightsAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.browser = Browser(cls, n_tasks=20, prepare=prepare)

    def test_mock_states_at_phone_tablet_and_desktop(self):
        states = {
            "insights": {
                "today": "Insights",
                "rich": "What keeps going wrong",
                "none": "Nothing stands out",
                "acted": "What keeps going wrong",
            },
            "insights-2": {
                "real": "Work passes review",
                "none": "Write insights now",
                "running": "The analyst is reading the project",
                "failed": "The analyst stopped before it finished",
                "acted": "You marked this wrong",
                "dialogue": "Up to 5 questions per insight",
            },
        }
        browser = self.browser
        for design, cases in states.items():
            page = (MOCKS / design / "index.html").as_uri()
            for width in (390, 1024, 1440):
                browser.size(width, 900, touch=(width == 390))
                for theme in ("light", "dark"):
                    for state, words in cases.items():
                        with self.subTest(design=design, state=state, width=width, theme=theme):
                            browser.cdp.navigate(f"{page}#state={state}&mode={theme}")
                            browser.wait(f"document.getElementById('mock-state').value === '{state}'")
                            self.assertIn(words, browser.js(
                                "document.getElementById('insights-view').innerText"))
                            self.assertLessEqual(browser.js(
                                "document.documentElement.scrollWidth"), width)
                            if width in (390, 1440):
                                browser.shot(f"mock-{design}-{state}-{width}-{theme}")

    def test_reading_with_and_without_previous_insights(self):
        browser = self.browser
        # The fixture writes a running row without starting a process. Keep
        # the launch grace open while asserting what a running row renders.
        with mock.patch.object(insights_run, "GRACE_S", float("inf")):
            for width in (390, 1024, 1440):
                browser.size(width, 900, touch=(width == 390))
                for theme in ("light", "dark"):
                    browser.cdp.call("Emulation.setEmulatedMedia", features=[
                        {"name": "prefers-color-scheme", "value": theme}])
                    for project, prior in (("first", False), ("reading", True)):
                        with self.subTest(project=project, width=width, theme=theme):
                            browser.open("/insights?project=" + project, rendered=False)
                            drawing = "document.getElementById('insights-view').innerText"
                            browser.wait(drawing + ".includes('QA reports, 4 of 7.')", 15)
                            words = browser.js(drawing)
                            self.assertIn("The analyst is reading the project", words)
                            self.assertEqual("Work passes review" in words, prior)
                            self.assertEqual("the new ones replace them when it finishes" in words, prior)
                            self.assertLessEqual(browser.js(
                                "document.documentElement.scrollWidth"), width)
                            browser.shot(f"active-{project}-{width}-{theme}")

    def test_all_projects_prompts_for_one_project(self):
        browser = self.browser
        for width in (390, 1024, 1440):
            browser.size(width, 900, touch=(width == 390))
            for theme in ("light", "dark"):
                with self.subTest(width=width, theme=theme):
                    browser.cdp.call("Emulation.setEmulatedMedia", features=[
                        {"name": "prefers-color-scheme", "value": theme}])
                    browser.open("/insights?project=demo", rendered=False)
                    browser.js("import('/core.js').then(m => { m.switchProject(m.ALL, false); m.ui.render(); })")
                    browser.wait("document.querySelector('.ins-status').textContent.includes("
                                 "'Insights are per project. Pick one in the Project menu.')", 15)
                    self.assertTrue(browser.js("document.querySelector('.ins-list').hidden"))
                    self.assertLessEqual(browser.js(
                        "document.documentElement.scrollWidth"), width)
