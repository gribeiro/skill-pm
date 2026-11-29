"""Design pass on Settings and the theme gallery (docs/design/pass-2.md,
task design-settings-gallery): gallery descriptions end at a word, never
mid-word; Settings > Board puts the mode first and the gallery last; the
switches that make the PM act on its own carry a marked effect line; the
Plugins rows don't repeat their switch as a fact.

The Chrome class sweeps 390 to 1600 px in light and dark, in the default
theme and in two themes whose page font changes the measure (Greenbar,
monospace; Sightline, larger text). Set PM_BROWSER_TESTS=1 to run it."""
import json
import time
import unittest

from pmtool import themes
from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser


class TestSources(unittest.TestCase):
    def test_gallery_ends_descriptions_at_a_word(self):
        g = board_files.read("theme-gallery.js")
        # The visible line is clamped in JS, the whole text stays readable.
        self.assertIn('var full = el("span", "tg-desc-full", r.description || "");', g)
        self.assertIn("full.hidden = true;", g)
        self.assertIn('c.setAttribute("aria-describedby", did + " " + cid);', g)
        self.assertIn('desc.setAttribute("aria-hidden", "true");', g)
        self.assertIn("c.append(mini(), top, desc, credit, full);", g)
        self.assertIn("function clampDesc(node, text)", g)
        css = board_files.read("css/710-theme-gallery.css")
        self.assertIn("-webkit-line-clamp: 2", css)   # the fallback until measured

    def test_board_section_order(self):
        sb = board_files.read("settings-board.js")
        self.assertIn('mode.field.className = "settings-field tg-mode";', sb)
        self.assertIn("mode.field, density.field, simple, closed, rail, optionBox, keys);", sb)
        self.assertIn("if (theme.field) box.append(theme.field);", sb)
        # The header's mode switch gives way on a crowded row: the help no
        # longer sends you there.
        self.assertNotIn("Also in the header", sb)

    def test_effect_lines_are_marked(self):
        self.assertIn('f.effect ? "small settings-help settings-effect"', board_files.read("settings-project.js"))
        self.assertIn('"small settings-help settings-effect"', board_files.read("settings-qa.js"))
        css = board_files.read("css/210-settings.css")
        self.assertIn(".settings-effect { color: var(--fg);", css)
        self.assertIn("/* contrast: border on card ui: the rule beside a switch's effect line */", css)

    def test_plugins_rows(self):
        js = board_files.read("plugins-settings.js")
        self.assertNotIn('fact(dl, "Enabled"', js)
        self.assertIn('el("code", "mono", "pm plugin add PATH")', js)


# Each card's visible description: the whole text, or whole words then "…",
# and nothing cut by the CSS clamp under it.
CHECK = r"""(() => [...document.querySelectorAll('.tg-card')].map(c => {
  const d = c.querySelector('.tg-desc'), full = c.querySelector('.tg-desc-full').textContent, t = d.textContent;
  let ok = t === full;
  if (!ok && t.endsWith('…')) {
    const stem = t.slice(0, -1);
    const next = full.charAt(stem.length);
    ok = full.startsWith(stem) && stem.length > 0 && (next === '' || /[\s,;:.(–-]/.test(next));
  }
  return [c.dataset.themeId, ok, d.scrollHeight <= d.clientHeight + 1, t];
}))()"""


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestGalleryWordsInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=10)
        cls.b.open("/?project=demo")
        cls.ids = [r["id"] for r in themes.listing()]

    def tearDown(self):
        self.b.js("window.pmTheme && window.pmTheme.chooseName('default'), 1")

    def bad(self, timeout=5.0):
        """The cards whose line doesn't end at a word or is cut, once the
        fonts are in and the gallery has refitted. Polled on those two
        conditions (a refit runs in the next frame, or 500 ms after a font
        arrives) instead of a fixed 650 ms per check (54 checks per sweep);
        cards still wrong after ``timeout`` are returned."""
        end = time.monotonic() + timeout
        while True:
            loaded = self.b.js("document.fonts.status === 'loaded'")
            rows = json.loads(self.b.js("JSON.stringify(%s)" % CHECK))
            wrong = [r for r in rows if not (r[1] and r[2])]
            every = [r[0] for r in rows] == self.ids
            if (loaded and every and not wrong) or time.monotonic() > end:
                break
            time.sleep(0.1)
        self.assertEqual([r[0] for r in rows], self.ids)
        return wrong

    def test_no_mid_word_ending_from_390_to_1600(self):
        b = self.b
        for theme in ("default", "greenbar", "sightline"):
            b.js("window.pmTheme.chooseName('%s'), 1" % theme)
            for w in (390, 480, 641, 768, 900, 1024, 1280, 1440, 1600):
                for scheme in ("light", "dark"):
                    with self.subTest(theme=theme, width=w, mode=scheme):
                        b.size(w, 900, touch=w <= 640)
                        b.cdp.call("Emulation.setEmulatedMedia",
                                   features=[{"name": "prefers-color-scheme", "value": scheme}])
                        # Loaded, the cards drawn, then bad() waits for the
                        # fonts and the refit: the page's own conditions.
                        b.open("/settings/board?project=demo", rendered=False)
                        b.wait("document.querySelectorAll('.tg-card').length > 0")
                        self.assertEqual(self.bad(), [])
                        self.assertEqual(b.js("document.documentElement.scrollWidth - document.documentElement.clientWidth"), 0)

    def test_resize_in_place_reclamps(self):
        b = self.b
        b.size(1440, 900)
        b.open("/settings/board?project=demo")
        b.wait("document.querySelectorAll('.tg-card').length > 0")
        self.assertEqual(self.bad(), [])
        b.size(700, 900)          # no reload: the ResizeObserver
        self.assertEqual(self.bad(), [])
        b.js("window.pmTheme.chooseName('sightline'), 1")   # the page font changes
        self.assertEqual(self.bad(), [])


if __name__ == "__main__":
    unittest.main()
