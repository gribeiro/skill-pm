"""Settings leftovers from the Settings design pass (s20-small-design,
leftovers-roadmap-settings):

7. Settings > Project is in four groups, each with a heading: What the PM
   works from, Branches and merging, Workers and the PM, Archive.
8. "Connected" says no host is connected instead of showing nothing (the
   empty list's signature matched the cleared one, so it was never drawn).
9. Settings > Data says where the data is once when PM_DB or PM_HOME is
   set ("Set by PM_DB ...", no "Chosen because: PM_DB is set" under it).
10. "Show keyboard shortcuts" is in Settings > Board, not Server.
11. A theme card's credit stays within two lines.

Static checks always run; the Chrome checks need PM_BROWSER_TESTS=1 (and
Chrome); PM_SHOTS_DIR=<dir> keeps their screenshots."""
import os
import time
import unittest
from unittest import mock

from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser

read = board_files.read
GROUPS = ["What the PM works from", "Branches and merging", "Workers and the PM", "Archive"]


class TestStatic(unittest.TestCase):
    def test_project_groups(self):
        js = read("settings-project.js")
        for g in GROUPS:
            self.assertIn('group: "%s"' % g, js)
        self.assertIn("/css/880-settings-groups.css", board_files.board_assets.stylesheets())

    def test_connected_empty_list_is_drawn(self):
        self.assertIn('var sig = "n" + c.connected.map(', read("hosts-pm.js"))

    def test_keys_button_on_board_section(self):
        js = read("settings-board.js")
        board = js[js.index("function buildBoard("):js.index("function renderBoard(")]
        server = js[js.index("function buildServer("):js.index("function showServer(")]
        self.assertIn('"Show keyboard shortcuts"', board)
        self.assertNotIn("keyboard", server)

    def test_credit_clamped(self):
        self.assertIn("-webkit-line-clamp: 2;", read("css/890-theme-credit.css"))


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestSettingsInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=10)
        # The in-process server reads its environment for Settings > Data.
        env = mock.patch.dict(os.environ, {"PM_DB": str(cls.b.db_path)})
        env.start()
        cls.addClassCleanup(env.stop)

    def visit(self, path, ready, w=1440):
        b = self.b
        if w == 390:
            b.cdp.call("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=1, mobile=True)
        else:
            b.size(w, 900)
        b.open(path)
        b.wait(ready, 10)
        time.sleep(0.5)

    def test_project_in_groups_and_connected_says_none(self):
        self.visit("/settings/project?project=demo", "!!document.querySelector('.settings-group')")
        got = self.b.js("""[...document.querySelectorAll('.settings-group')].map(g => ({
            title: g.querySelector('.settings-group-title').textContent,
            named: g.getAttribute('aria-labelledby') === g.querySelector('.settings-group-title').id,
            fields: g.querySelectorAll(':scope > .settings-field').length }))""")
        self.assertEqual([g["title"] for g in got], GROUPS)
        self.assertTrue(all(g["named"] and g["fields"] for g in got), got)
        self.b.wait("document.querySelector('.hosts-pm-list li') !== null", 10)
        self.assertRegex(self.b.js("document.querySelector('.hosts-pm-list').textContent"),
                         r"^No host session ran pm here in the last \d+ minutes\.$")
        self.b.shot("s20-settings-project")

    def test_data_says_where_once(self):
        self.visit("/settings/data?project=demo", "!!document.querySelector('.settings-home-facts dt')")
        facts = self.b.js("[...document.querySelectorAll('.settings-home-facts dt')].map(n => [n.textContent, "
                          "n.nextElementSibling.textContent])")
        names = [f[0] for f in facts]
        self.assertNotIn("Chosen because", names)
        self.assertIn(["Where", "Set by PM_DB in the server's environment."], facts)

    def test_keys_on_board_and_credits_two_lines(self):
        for w in (390, 1440):
            with self.subTest(w=w):
                self.visit("/settings/board?project=demo", "!!document.querySelector('.tg-card .tg-credit')", w)
                self.assertTrue(self.b.js("[...document.querySelectorAll('#settings-board button, "
                                          "[data-section=\"board\"] button, .settings-keys button')]"
                                          ".some(n => n.textContent === 'Show keyboard shortcuts')"))
                lines = self.b.js("""Math.max(...[...document.querySelectorAll('.tg-credit')].map(n =>
                    Math.round(n.getBoundingClientRect().height / parseFloat(getComputedStyle(n).lineHeight))))""")
                self.assertLessEqual(lines, 2)
                self.b.shot("s20-settings-board-%d" % w)
        self.visit("/settings/server?project=demo", "!!document.querySelector('.settings-facts dt')")
        self.assertFalse(self.b.js("[...document.querySelectorAll('button')].some(n => n.offsetParent && "
                                   "n.textContent === 'Show keyboard shortcuts')"))


if __name__ == "__main__":
    unittest.main()
