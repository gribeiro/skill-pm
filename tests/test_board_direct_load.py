"""Direct loads of project-scoped pages in Chrome, from the first frame."""
import unittest

from pmtool import db
from tests.test_board_leftovers_3 import BROWSER, Browser


# Include the built-in plugin page, which registers after the app boots.
PAGES = (
    ("/insights", "#insights-view"),
    ("/roadmap", "#roadmap-view"),
    ("/squads", "#squads-view"),
    ("/kb", ".plugin-page:has(#plugin-page-kb)"),
    ("/skills", "#skills-view"),
    ("/inbox", "#inbox-view"),
    ("/triage", "#triage-view"),
    ("/settings", "#settings-project"),
) + tuple(("/settings/" + section, '.settings-section[data-section="%s"]' % section)
          for section in ("project", "projects", "milestones", "board", "models",
                          "server", "network", "updates", "data", "plugins", "suggested"))

OBSERVE = r"""(() => {
  // Record what Chrome can draw even before the first poll's data arrives.
  const visible = selector => {
    const node = document.querySelector(selector);
    return !!node && node.getClientRects().length > 0;
  };
  const board = ["#filter-row", "#needs", "#activity-toggle", "#activity", "#board .lane"];
  window.directLoad = {
    visible,
    boardSeen: new Set(),
    frames: 0,
  };
  function sample() {
    // Wait for the board styles so unstyled parser states don't count.
    if (document.querySelector('main .wrap') &&
        [...document.querySelectorAll('head link[rel=stylesheet]')].every(link => link.sheet)) {
      window.directLoad.frames++;
      board.filter(visible).forEach(selector => window.directLoad.boardSeen.add(selector));
    }
    requestAnimationFrame(sample);
  }
  requestAnimationFrame(sample);

  // A slow projects request makes the startup window deterministic.
  if (HOLD_PROJECTS) {
    const fetch = window.fetch.bind(window);
    const gate = new Promise(resolve => { window.releaseProjects = resolve; });
    window.fetch = (input, options) => String(input) === "/api/projects"
      ? gate.then(() => fetch(input, options))
      : fetch(input, options);
  }
})();"""


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestDirectPageLoadsInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.browser = Browser(cls, prepare=lambda conn: db.upsert_project(conn, "previous"))
        cls.browser.size(1440, 900)

    def check_load(self, path, selector, reload=False, hold_projects=False):
        browser = self.browser
        expected = path + "?project=" + browser.shots.DEMO_PROJECT
        if reload:
            browser.cdp.call("Page.reload")
        else:
            browser.open(expected, rendered=False)
        browser.wait("window.directLoad?.frames >= 2 && "
                     "performance.getEntriesByType('navigation')[0].type === %r"
                     % ("reload" if reload else "navigate"), 20)
        if hold_projects:
            browser.js("window.releaseProjects()")
        browser.wait("window.directLoad.visible(%r) && "
                     "document.getElementById('live').dataset.state === 'live'" % selector, 20)
        self.assertEqual(browser.js("location.pathname + location.search"), expected)
        self.assertEqual(browser.js("document.getElementById('project').value"),
                         browser.shots.DEMO_PROJECT)
        self.assertEqual(browser.js("[...window.directLoad.boardSeen]"), [])

    def test_pages_open_directly_and_reload_without_showing_the_board(self):
        browser = self.browser
        browser.cdp.call("Emulation.setEmulatedMedia",
                         features=[{"name": "prefers-color-scheme", "value": "light"}])
        script = browser.cdp.call("Page.addScriptToEvaluateOnNewDocument",
                                  source=OBSERVE.replace("HOLD_PROJECTS", "true"))
        self.addCleanup(browser.cdp.call, "Page.removeScriptToEvaluateOnNewDocument",
                        identifier=script["identifier"])
        for path, selector in PAGES:
            browser.cdp.navigate("about:blank")
            browser.cdp.call("Storage.clearDataForOrigin", origin=browser.url.rstrip("/"),
                             storageTypes="local_storage")
            browser.cdp.call("Network.clearBrowserCache")
            for reload in (False, True):
                with self.subTest(path=path, reload=reload):
                    self.check_load(path, selector, reload=reload, hold_projects=True)

    def test_warm_direct_load_from_the_board_keeps_the_explicit_project(self):
        browser = self.browser
        browser.cdp.call("Emulation.setEmulatedMedia",
                         features=[{"name": "prefers-color-scheme", "value": "dark"}])
        browser.open("/?project=demo")
        browser.js("""(() => {
          const project = document.getElementById('project');
          project.value = 'previous';
          project.dispatchEvent(new Event('change', {bubbles: true}));
        })()""")
        browser.wait("JSON.parse(localStorage.getItem('pm-prefs'))?.layers['']['board.last-project'] === 'previous'")
        script = browser.cdp.call("Page.addScriptToEvaluateOnNewDocument",
                                  source=OBSERVE.replace("HOLD_PROJECTS", "false"))
        self.addCleanup(browser.cdp.call, "Page.removeScriptToEvaluateOnNewDocument",
                        identifier=script["identifier"])
        for path, selector in PAGES:
            with self.subTest(path=path):
                browser.open("/?project=previous", rendered=False)
                browser.wait("document.getElementById('project').value === 'previous' && "
                             "document.getElementById('live').dataset.state === 'live'", 20)
                self.check_load(path, selector)
        # The router also restores the board shell for ordinary link navigation.
        browser.wait("window.directLoad.visible('#nav-board')")
        browser.click(*browser.center("#nav-board"))
        browser.wait("location.pathname === '/' && window.directLoad.visible('#board .lane')")
