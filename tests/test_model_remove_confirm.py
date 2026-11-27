"""Settings > Models: the Remove confirm row reads Keep, then Remove (the
confirming, danger button last), like every other confirm in Settings
(qa-bug-models-remove-confirm-order). Chrome checks need PM_BROWSER_TESTS=1."""
import os
import re
import unittest

from tests import board_files

BROWSER = os.environ.get("PM_BROWSER_TESTS") == "1"


def confirm_block(js):
    start = js.index('var c = el("div", "model-confirm");')
    return js[start:js.index("li.append(c);", start)]


class TestConfirmOrderInSource(unittest.TestCase):
    def test_keep_before_remove(self):
        block = confirm_block(board_files.read("settings-models.js"))
        keep = block.index('button("Keep", "no:"')
        remove = block.index('button("Remove", "yes:"')
        self.assertLess(keep, remove)
        self.assertIn('"danger")', block[remove:])

    def test_key_sentence_only_with_a_key(self):
        block = confirm_block(board_files.read("settings-models.js"))
        self.assertIn('(m.has_key ? " Its saved key is deleted too." : "")', block)

    def test_other_settings_confirms_put_the_confirming_button_last(self):
        ms = board_files.read("settings-milestones.js")
        self.assertRegex(ms, r'acts\.append\(action\("Cancel", "cancel-close",[\s\S]*?\}\), yes\);')
        self.assertIn("acts.append(action(\"Cancel\", \"cancel\", function () { closeEditor(id, true); }), save);", ms)
        build = board_files.read("settings-model-build.js")
        self.assertIn("after(cancelK, saveK);", build)
        self.assertIn('acts.append(test, btn("Close", h.close), save);', build)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestConfirmOrderInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.test_board_leftovers_3 import Browser
        cls.b = Browser(cls)
        cls.b.size(1440, 900)

    def test_remove_shows_keep_then_remove(self):
        b = self.b
        b.open("/settings/models?project=demo")
        b.wait("!!document.querySelector('.model-row [data-k^=\"remove:\"]')")
        name = b.js("document.querySelector('.model-row [data-k^=\"remove:\"]').dataset.k.slice(7)")
        b.js("document.querySelector('[data-k=\"remove:%s\"]').focus()" % name)
        b.js("document.querySelector('[data-k=\"remove:%s\"]').click()" % name)
        b.wait("!!document.querySelector('.model-confirm')")
        row = b.js("(() => { const c = document.querySelector('.model-confirm');"
                   " return [c.querySelector('p').textContent,"
                   " [...c.querySelectorAll('button')].map(x => x.textContent + '|' + x.className),"
                   " document.activeElement.textContent]; })()")
        text, buttons, focused = row
        self.assertEqual([x.split("|")[0] for x in buttons], ["Keep", "Remove"])
        self.assertIn("danger", buttons[1])
        self.assertEqual(text, "Remove %s?" % name)  # the seeded models have no key
        self.assertEqual(focused, "Keep")
        b.shot("model-remove-confirm-1440")
        self.assertTrue(re.match(r"^[\w.-]+$", name))
