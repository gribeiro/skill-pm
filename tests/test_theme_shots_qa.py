"""Every theme together, as the user sees it (theme-shots-qa).

Without Chrome: the theme manifest's continuation lines, the sweep list of
scripts/theme_check.py, the contact-sheet and theme options of
scripts/board_shots.py, the gallery's deferred fonts.

With Chrome (PM_BROWSER_TESTS=1), kept short: the gallery with all the
real themes at four widths in both modes, the keyboard walk through every
card (each applies and goes back cleanly), the fonts it fetches, and the
rendered-page audit (scripts/theme_audit.py) on a sample of themes and
scenes. The full sweep (every theme, mode and scene, and every layout
sweep per theme) is ``scripts/theme_check.py --all``."""
import contextlib
import importlib.util
import io
import json
import pathlib
import sys
import tempfile
import time
import unittest

from pmtool import themes
from tests.test_board_leftovers_3 import BROWSER, load_shots
from tests.test_board_leftovers_4 import Browser

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"


def load(name):
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestManifest(unittest.TestCase):
    def test_an_indented_line_continues_even_when_it_reads_like_a_field(self):
        css = ("/* theme\n   id: x1\n   name: X\n   credit: Nord by A,\n     https://www.nordtheme.com, palette\n"
               "     from: somewhere\n   description: d\n     more\n*/\n")
        m = themes.manifest(css)
        self.assertEqual(m["credit"], "Nord by A, https://www.nordtheme.com, palette from: somewhere")
        self.assertEqual(m["description"], "d more")
        self.assertNotIn("https", m)
        self.assertNotIn("from", m)

    def test_credits_are_plain_urls(self):
        for tid in themes.theme_ids():
            with self.subTest(theme=tid):
                css = themes.read(tid)
                self.assertNotIn("<http", css)
                self.assertEqual(set(themes.manifest(css)) - set(themes.MANIFEST_REQUIRED + themes.MANIFEST_OPTIONAL),
                                 set())


class TestThemeCheckSweeps(unittest.TestCase):
    def test_the_newer_sweeps_run_per_theme(self):
        tc = load("theme_check")
        for name in ("test_simple_view.TestSimpleViewInChrome", "test_simple_ask.TestOneRowWithSimpleViewInChrome",
                     "test_board_fixes_s13.TestPluginLinkPhoneInChrome", "test_kb_board.TestKBPageInChrome"):
            self.assertIn(name, tc.LAYOUT_SWEEPS)
        for name in tc.LAYOUT_SWEEPS:
            mod, _, cls = name.partition(".")
            text = (ROOT / "tests" / (mod + ".py")).read_text()
            if cls:
                self.assertIn("class %s(" % cls, text, name)

    def test_audit_scenes(self):
        ta = load("theme_audit")
        for s in ("board", "sheet", "peek", "bulk", "cmdk", "shortcuts", "toast", "ask", "simple", "inbox",
                  "triage", "insights", "squads", "kb", "kb-entry", "hello", "settings-board"):
            self.assertIn(s, ta.SCENE_NAMES)


class TestBoardShotsThemes(unittest.TestCase):
    def test_theme_list(self):
        bs = load_shots()
        self.assertEqual(bs.theme_list("all"), [themes.DEFAULT_ID] + themes.theme_ids())
        self.assertEqual(bs.theme_list("nord, fizz"), ["nord", "fizz"])
        with self.assertRaises(bs.ShotError):
            bs.theme_list("nord,nope")

    def test_options(self):
        bs = load_shots()
        a = bs.parse_args(["--out", "x", "--themes", "all", "--pages", "board,insights"])
        self.assertEqual((a.themes, a.pages), ("all", ["board", "insights"]))
        self.assertEqual(bs.parse_args(["--out", "x", "--themes", "all"]).pages, list(bs.THEME_PAGES))
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            bs.parse_args(["--out", "x", "--themes", "all", "--pages", "nope"])

    def test_sheet_page(self):
        bs = load_shots()
        with tempfile.TemporaryDirectory() as tmp:
            for tid in ("default", "nord"):
                (pathlib.Path(tmp) / tid).mkdir()
                for mode in ("light", "dark"):
                    (pathlib.Path(tmp) / tid / ("board-desk-%s.png" % mode)).write_bytes(b"x")
            html, cols, width, n = bs.sheet_html(tmp, ["default", "nord", "fizz"], "board", "desk",
                                                 {"nord": "Nord", "default": "ServicePM"})
        self.assertEqual(n, 4)
        self.assertIn("<b>Nord</b>", html)
        self.assertEqual(html.count("<figure>"), 4)


class TestGalleryFontsStatic(unittest.TestCase):
    def test_bundled_fonts_wait_for_the_card(self):
        js = (ROOT / "pmtool" / "static" / "theme-gallery.js").read_text()
        self.assertIn("new IntersectionObserver", js)
        self.assertIn("unbundled(v, fams)", js)


SHOW_EVERY_CARD = """(async () => { const frame = () => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
  for (const c of document.querySelectorAll('.tg-card')) { c.scrollIntoView({block: 'nearest'}); await frame(); }
  window.scrollTo(0, 0); return 1; })()"""
FONTS_FETCHED = ("performance.getEntriesByType('resource').filter(e => e.name.endsWith('.woff2'))"
                 ".map(e => e.name.split('/').pop())")
NAME = "(document.documentElement.getAttribute('data-theme-name') || 'default')"


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestGalleryEveryThemeInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=6)
        cls.rows = themes.listing()

    def gallery(self, w, h, touch, mode):
        b = self.b
        b.size(w, h, touch=touch)
        b.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": mode}])
        b.open("/settings/board?project=demo")
        b.wait("document.querySelectorAll('.tg-card').length === %d" % len(self.rows), 10)

    def test_every_card_at_four_widths_in_both_modes(self):
        b, bad = self.b, []
        for w, h, touch in ((390, 844, True), (768, 1024, True), (1024, 768, False), (1440, 900, False)):
            for mode in ("light", "dark"):
                self.gallery(w, h, touch, mode)
                if w == 390:
                    # On a phone the cards start below the fold: no theme font yet.
                    self.assertEqual(b.js(FONTS_FETCHED), [], (w, mode))
                b.js(SHOW_EVERY_CARD)
                got = json.loads(b.js("JSON.stringify([...document.querySelectorAll('.tg-card')].map(c => {"
                                      " const r = c.getBoundingClientRect(), n = c.querySelector('.tg-name');"
                                      " return [c.dataset.themeId, getComputedStyle(n).fontFamily,"
                                      " getComputedStyle(c.querySelector('.tg-mini')).backgroundColor,"
                                      " r.left >= 0 && r.right <= document.documentElement.clientWidth,"
                                      " n.scrollWidth <= n.clientWidth + 1, r.height]; }))"))
                if b.js("document.documentElement.scrollWidth > document.documentElement.clientWidth"):
                    bad.append("%d %s: page wider than the window" % (w, mode))
                for (tid, font, bg, inside, fits, hgt), r in zip(got, self.rows):
                    first = r["preview"]["style"]["font-heading"].split(",")[0].strip()
                    if not font.startswith(first):
                        bad.append("%d %s %s: name in %s, not %s" % (w, mode, tid, font, first))
                    pv = r["preview"][mode]["bg"]
                    if bg != "rgb(%d, %d, %d)" % tuple(int(pv[i:i + 2], 16) for i in (1, 3, 5)):
                        bad.append("%d %s %s: preview bg %s, not %s" % (w, mode, tid, bg, pv))
                    if not inside or not fits:
                        bad.append("%d %s %s: card or name clipped" % (w, mode, tid))
                    if touch and hgt < 44:
                        bad.append("%d %s %s: card under 44 px" % (w, mode, tid))
        self.assertEqual(bad, [], "\n".join(bad))

    def test_arrow_through_every_card_and_back(self):
        b = self.b
        self.gallery(1440, 900, False, "light")
        before = b.js("JSON.stringify([[...document.documentElement.attributes].map(a => a.name + '=' + a.value).sort(),"
                      " getComputedStyle(document.body).fontFamily])")
        b.js("document.querySelector('.tg-card[aria-checked=true]').focus(), 1")
        seen = []
        for i, r in enumerate(self.rows):
            if i:
                b.cdp.call("Input.dispatchKeyEvent", type="rawKeyDown", key="ArrowRight", code="ArrowRight",
                           windowsVirtualKeyCode=39)
                b.cdp.call("Input.dispatchKeyEvent", type="keyUp", key="ArrowRight", code="ArrowRight",
                           windowsVirtualKeyCode=39)
            want = r["id"]
            self.assertEqual(b.js("document.activeElement.dataset.themeId"), want)
            if i:  # the theme in use (the first card) is not "tried"
                b.wait("%s === %r" % (NAME, want), 3)
                b.wait("document.querySelector('.tg-status').textContent.startsWith('Trying %s.')"
                       % r["name"].replace("'", "\\'"), 3)
            seen.append(b.js(NAME))
        self.assertEqual(seen, [r["id"] for r in self.rows])
        b.key("Escape")
        b.wait("%s === 'default'" % NAME, 3)
        time.sleep(0.2)
        after = b.js("JSON.stringify([[...document.documentElement.attributes].map(a => a.name + '=' + a.value).sort(),"
                     " getComputedStyle(document.body).fontFamily])")
        self.assertEqual(json.loads(after), json.loads(before))
        self.assertEqual(b.js("document.querySelector('.tg-status').textContent"), "")
        self.assertIn(b.js("localStorage.getItem('pm-theme-name')"), (None, "default"))


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestRenderedSampleInChrome(unittest.TestCase):
    """scripts/theme_audit.py on a sample: the default in light, a bundled-
    font theme in dark, a palette theme in light, over the scenes that mix
    the most tokens. Every theme and scene: scripts/theme_check.py --all."""

    def test_sample(self):
        ta = load("theme_audit")
        if not ta.bs.find_chrome():
            self.skipTest("Chrome not found")
        found = []
        for tid, mode in (("default", "light"), ("sightline", "dark"), ("nord", "light")):
            got, totals = ta.run([tid], [mode], ["board", "sheet", "cmdk", "insights", "kb-entry", "settings-board"],
                                 log=lambda *a: None)
            self.assertGreater(totals.get("text", 0), 500)
            self.assertGreater(totals.get("focus-kinds", 0), 20)
            found += [f for f in got if f["kind"] not in ta.WARN_KINDS]
        self.assertEqual(found, [], "\n".join(ta.fmt(f) for f in found))


if __name__ == "__main__":
    unittest.main()
