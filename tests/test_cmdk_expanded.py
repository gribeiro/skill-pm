"""The command menu's box (#cmdk-q, an ARIA combobox) says
``aria-expanded="true"`` only while the menu is open: closing it (Esc, the
close button, Cmd/Ctrl+K, choosing a row) sets it back to false. The
Chrome check needs PM_BROWSER_TESTS=1."""

import re
import time
import unittest

from tests import board_files
from tests.test_board_leftovers_3 import BROWSER, Browser


class Static(unittest.TestCase):
    def test_closed_in_the_page(self):
        html = board_files.served("index.html")
        box = re.search(r'<input[^>]*id="cmdk-q"[^>]*>', html).group(0)
        self.assertIn('aria-expanded="false"', box)


EXPANDED = "document.getElementById('cmdk-q').getAttribute('aria-expanded')"


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class InChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=8)
        cls.b.size(1024, 768)

    def open_menu(self):
        b = self.b
        time.sleep(0.3)  # let the last close settle (focus goes back)
        # A real key press (user activation), as a person opens it.
        for t in ("keyDown", "keyUp"):
            b.cdp.call("Input.dispatchKeyEvent", type=t, key="k", code="KeyK",
                       windowsVirtualKeyCode=75, modifiers=2)  # Ctrl
        b.wait("document.getElementById('cmdk').open")
        self.assertEqual(b.js(EXPANDED), "true")

    def test_each_way_of_closing(self):
        b = self.b
        b.open("/")
        self.assertEqual(b.js(EXPANDED), "false")
        self.open_menu()
        b.key("Escape")
        b.wait("!document.getElementById('cmdk').open")
        self.assertEqual(b.js(EXPANDED), "false")
        self.open_menu()
        b.click(*b.center("#cmdk-close"))
        b.wait("!document.getElementById('cmdk').open")
        self.assertEqual(b.js(EXPANDED), "false")
        self.open_menu()
        b.js("document.getElementById('cmdk').close(), 1")  # any other close
        b.wait(EXPANDED + " === 'false'")  # the close event comes after
        self.open_menu()
        b.key("Enter")  # runs the first row
        b.wait("!document.getElementById('cmdk').open")
        self.assertEqual(b.js(EXPANDED), "false")


if __name__ == "__main__":
    unittest.main()
