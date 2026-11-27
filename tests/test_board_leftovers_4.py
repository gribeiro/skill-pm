"""Small board fixes (board-leftovers-4), one class per item; see
changes/board-leftovers-4.md. Static checks always run; the Chrome checks
need PM_BROWSER_TESTS=1 (and Chrome)."""
import json
import re
import time
import unittest

from tests import board_files
from tests.test_board_leftovers_3 import BROWSER, Browser as _Browser

read = board_files.read


class Browser(_Browser):
    """The board_leftovers_3 page driver plus touch emulation."""

    def size(self, w, h, touch=False):
        self.cdp.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1,
                      mobile=False)
        self.cdp.call("Emulation.setTouchEmulationEnabled", enabled=touch, maxTouchPoints=5 if touch else 1)

    def shown_order(self, selector):
        return self.js("[...document.querySelectorAll(%s)].filter(n => n.offsetParent && !n.hidden)"
                       ".map(n => n.textContent.trim())" % json.dumps(selector))


class TestModelFormButtonOrder(unittest.TestCase):
    """Settings > Models: the primary button comes last in the form's actions
    and in the API key row."""

    def test_source_order(self):
        js = read("settings-model-build.js")
        self.assertIn('acts.append(test, btn("Close", h.close), save);', js)
        self.assertIn('.after(cancelK, saveK);', js)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestModelFormInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        def prepare(conn):
            from pmtool import models
            models.add_model(conn, "local", "openai-compatible", "gpt-x", base_url="http://127.0.0.1:9/v1")
            models.set_key_state(conn, "local", True, "abcd")
        cls.b = Browser(cls, n_tasks=10, prepare=prepare)

    def test_primary_last(self):
        b = self.b
        b.size(1440, 900)
        b.open("/settings/models?project=demo")
        b.wait("!!document.getElementById('model-add')")
        b.js("document.getElementById('model-add').click()")
        b.wait("!!document.querySelector('.mf-actions .primary')")
        self.assertEqual(b.shown_order(".mf-actions button"), ["Close", "Add model"])
        b.js("[...document.querySelectorAll('.mf-actions button')].filter(n => n.textContent === 'Close')[0].click()")
        b.js("document.querySelector('[data-k=\"edit:local\"]').click()")
        b.wait("document.querySelector('.mf-actions .primary').textContent === 'Save changes'")
        self.assertEqual(b.shown_order(".mf-actions button"), ["Test", "Close", "Save changes"])
        # The API key row: Replace opens it with Cancel, then Save key.
        b.js("[...document.querySelectorAll('.mf-key-hint button')].filter(n => n.textContent === 'Replace')[0].click()")
        b.wait("!document.querySelector('#mf-key').closest('.settings-field').hidden")
        self.assertEqual(b.shown_order(".mf-keybox .settings-field button"), ["Cancel", "Save key"])
        b.shot("model-form-buttons")


if __name__ == "__main__":
    unittest.main()
