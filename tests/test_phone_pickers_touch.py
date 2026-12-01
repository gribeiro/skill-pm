"""The phone Filters pickers are 44 px tall on a touch screen
(css/884-phone-pickers-touch.css; phone-filters-pickers-44-on-touch).

With a coarse pointer --control-h is 44 px, but in the open Filters
disclosure the Project, Squad and Sprint comboboxes kept min-height: 40px
(450-sprint-combobox.css; 090-phone.css for the native selects). The rule, light
and dark: on a touch screen at 360 and 390 px each picker is at least 44 px
tall; with a mouse at 390 px and at 1024 px (touch or not) nothing changes
(the heights and the header are the same with the new rule taken out); no
horizontal overflow. The static check always runs; the Chrome check needs
PM_BROWSER_TESTS=1 (and Chrome)."""
import os
import re
import unittest

from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_header_pin import SIZES, enter, make_browser

CSS = "css/884-phone-pickers-touch.css"
QUERY = "(max-width: 640px) and (pointer: coarse)"
# Each is a combobox (project-picker.js, sprint-picker.js) over a hidden select.
PICKERS = (("Project", 'label.filter[for="project"] .combo-input'),
           ("Squad", 'label.filter[for="squad"] .combo-input'),
           ("Sprint", "#sprint-wrap .combo-input"))

# The pickers' heights (null when one does not show), the header's height,
# the pointer the page sees and whether the page overflows sideways.
MEASURE = """(() => {
  const h = sel => { const n = document.querySelector(sel);
    return n && n.getClientRects().length ? Math.round(n.getBoundingClientRect().height * 10) / 10 : null; };
  const d = document.documentElement;
  return {pickers: {%s}, header: Math.round(document.querySelector('header.top').getBoundingClientRect().height),
          coarse: matchMedia('(pointer: coarse)').matches, overflowX: d.scrollWidth > d.clientWidth};
})()""" % ", ".join("%r: h(%r)" % p for p in PICKERS)

# Take this file's rule out of the page (as on main) and say whether it
# was found.
DROP = """(() => {
  const walk = list => { for (const s of list) { let rules; try { rules = s.cssRules; } catch (e) { continue; }
    for (let i = rules.length - 1; i >= 0; i--) { const r = rules[i];
      if (r.styleSheet && walk([r.styleSheet])) return true;
      if (r.media && r.conditionText === %r && r.cssText.includes('--control-h-touch')
          && r.cssText.includes('.combo-input')) { s.deleteRule(i); return true; } } }
    return false; };
  return walk(document.styleSheets);
})()""" % QUERY


class TestPhonePickersTouchStatic(unittest.TestCase):
    def test_rule(self):
        css = board_files.read(CSS)
        m = re.search(re.escape("@media %s {" % QUERY) + r"(.*?)\n\}", css, re.S)
        self.assertTrue(m, "no %s block" % QUERY)
        body = m.group(1)
        for sel in (".filters-open label.filter select", ".filters-open label.filter .combo-input"):
            self.assertIn(sel, body)
        self.assertIn("min-height: var(--control-h-touch)", body)

    def test_loads_after_the_40px_rules(self):
        names = sorted(os.listdir(os.path.join(os.path.dirname(board_files.__file__), os.pardir,
                                               "pmtool", "static", "css")))
        mine = names.index(os.path.basename(CSS))
        for other in ("090-phone.css", "450-sprint-combobox.css", "880-phone-filters.css"):
            self.assertLess(names.index(other), mine, other)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestPhonePickersTouchInChrome(unittest.TestCase):
    """Touch at 360 and 390 px, a mouse at 390 px, and 1024 px both ways."""

    @classmethod
    def setUpClass(cls):
        cls.b = make_browser(cls)

    def measure(self, size, scheme, name):
        m = enter(self.b, size, "open", scheme)
        key = "%dx%d touch=%s %s" % (size[0], size[1], size[3], scheme)
        if size[0] <= 640:
            self.assertTrue(m["open"], key)
        self.b.js("window.scrollTo(0, 0), 1")
        self.b.shot(name)
        got = self.b.js(MEASURE)
        self.assertEqual(got["coarse"], size[3], "%s: the page's pointer" % key)
        self.assertFalse(got["overflowX"], "%s: horizontal overflow" % key)
        return key, got

    def without_rule(self, key):
        self.assertTrue(self.b.js(DROP), "%s: the rule of %s is not in the page" % (key, CSS))
        return self.b.js(MEASURE)

    def test_touch_pickers_are_44px(self):
        for size in (SIZES[0], SIZES[1]):
            for scheme in ("light", "dark"):
                key, got = self.measure(size, scheme, "phone-pickers-touch-%d-%s" % (size[0], scheme))
                for name, _ in PICKERS:
                    h = got["pickers"][name]
                    self.assertIsNotNone(h, "%s: %s picker not shown" % (key, name))
                    self.assertGreaterEqual(h, 44, "%s: %s picker %s px tall" % (key, name, h))
                # The rule is what does it: without it they are 40 px again.
                old = self.without_rule(key)
                self.assertLess(min(old["pickers"].values()), 44, "%s: %r" % (key, old))

    def test_mouse_and_1024_unchanged(self):
        mouse_phone = (390, 844, True, False, 508)
        cases = ((mouse_phone, "phone-pickers-mouse-390"),
                 ((1024, 768, False, True, 450), "phone-pickers-1024-touch"),
                 ((1024, 768, False, False, 450), "phone-pickers-1024-mouse"))
        for size, shot in cases:
            for scheme in ("light", "dark"):
                key, got = self.measure(size, scheme, "%s-%s" % (shot, scheme))
                if size is mouse_phone:
                    for name, _ in PICKERS:
                        self.assertEqual(got["pickers"][name], 40, "%s: %s picker" % (key, name))
                old = self.without_rule(key)
                self.assertEqual(got["pickers"], old["pickers"], key)
                self.assertEqual(got["header"], old["header"], key)


if __name__ == "__main__":
    unittest.main()
