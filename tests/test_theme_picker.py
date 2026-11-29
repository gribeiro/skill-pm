"""The theme gallery (Settings > Board, theme-gallery.js), its try-before-
you-pick preview (theme-preview.js), the command menu's theme and mode rows
(theme-commands.js, cmdk.js), the "theme" / "mode" wording, the preview
style in GET /api/themes and the CLI's check of board.theme-name.

Static checks always run; the Chrome checks need PM_BROWSER_TESTS=1 (and
Chrome). PM_SHOTS_DIR=<dir> keeps their screenshots."""
import json
import os
import re
import shutil
import tempfile
import time
import unittest

from pmtool import board_assets, themes
from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser
from tests.test_cli import CLITestCase
from tests.test_themes import PAINT, hex_rgb, theme_css

SAMPLE = "harbor"


def static_with(n):
    """A temp static dir with app.css, css/ and ``n`` generated themes
    (t01 ... tNN, named "Theme 01" ...)."""
    tmp = tempfile.mkdtemp()
    static = board_assets.STATIC_DIR
    shutil.copy(os.path.join(static, "app.css"), tmp)
    shutil.copytree(os.path.join(static, "css"), os.path.join(tmp, "css"))
    os.makedirs(os.path.join(tmp, "themes"))
    for i in range(1, n + 1):
        tid = "t%02d" % i
        css = theme_css(tid).replace("name: Harbor", "name: Theme %02d" % i)
        with open(os.path.join(tmp, "themes", tid + ".css"), "w") as f:
            f.write(css)
    return tmp


class TestPreviewStyle(unittest.TestCase):
    def test_fonts_and_corners_with_the_defaults_filled_in(self):
        rows = {r["id"]: r for r in themes.listing()}
        d, h = rows["default"]["preview"]["style"], rows[SAMPLE]["preview"]["style"]
        self.assertEqual(set(d), set(themes.PREVIEW_STYLE))
        self.assertTrue(d["font-body"].endswith('"Segoe UI Emoji"') or "sans-serif" in d["font-body"])
        self.assertEqual(d["font-heading"], d["font-body"])  # headings inherit the body font
        self.assertEqual((d["radius-md"], d["radius-lg"]), ("6px", "8px"))
        toks = themes.tokens(themes.read(SAMPLE), SAMPLE)
        self.assertEqual(h["font-heading"], toks["font-heading"])
        self.assertEqual(h["font-body"], d["font-body"])
        self.assertEqual((h["radius-md"], h["radius-lg"]), (toks["radius-md"], toks["radius-lg"]))
        # The colours are unchanged: light and dark hold PREVIEW only.
        self.assertEqual(set(rows[SAMPLE]["preview"]), {"light", "dark", "style"})

    def test_one_theme_and_forty(self):
        for n in (0, 40):
            with self.subTest(themes=n):
                tmp = static_with(n)
                self.addCleanup(shutil.rmtree, tmp, True)
                rows = themes.listing(tmp)
                self.assertEqual(len(rows), n + 1)
                self.assertEqual(rows[0]["id"], "default")
                self.assertEqual([r["name"] for r in rows[1:]], ["Theme %02d" % i for i in range(1, n + 1)])
                self.assertTrue(all(r["preview"]["style"]["radius-md"] for r in rows))
                self.assertEqual(themes.check_choice("default", tmp), "default")
                if n:
                    self.assertEqual(themes.check_choice("t40", tmp), "t40")
                with self.assertRaises(ValueError):
                    themes.check_choice(SAMPLE, tmp)


class TestPrefsCli(CLITestCase):
    def test_board_theme_name_must_be_a_listed_theme(self):
        rc, out, err = self.run_pm("prefs", "set", "--global", "board.theme-name", "no-such-theme")
        self.assertEqual(rc, 2)
        self.assertIn('unknown theme "no-such-theme"; the themes are: default, ', err)
        self.assertIn(SAMPLE, err)
        rc, out, err = self.run_pm("prefs", "set", "--global", "board.theme-name", "42")
        self.assertEqual(rc, 2)
        self.assertIn("unknown theme 42;", err)
        self.assertIn('board.theme-name = "%s"  (global)' % SAMPLE,
                      self.ok("prefs", "set", "--global", "board.theme-name", SAMPLE))
        self.ok("prefs", "set", "--global", "board.theme-name", "default")
        # Other prefs are untouched by the check.
        self.ok("prefs", "set", "--global", "board.theme", "anything")


class TestWiring(unittest.TestCase):
    def test_modules_and_orders(self):
        feats = board_files.features()
        for name, order in (("theme-preview", 710), ("theme-gallery", 711), ("theme-commands", 712)):
            self.assertEqual(feats[name][1], order, name)
        sb = board_files.read("settings-board.js")
        self.assertIn('ui: { themeGallery: themeGallery }', board_files.read("theme-gallery.js"))
        self.assertIn('var mode = segmented("Mode", "set-mode", MODES, "data-theme-choice", modeNow());', sb)
        # The mode is the section's first field on its own (the header's
        # switch gives way first on a crowded row); the gallery comes last.
        self.assertIn("var theme = { field: ui.themeGallery ? ui.themeGallery() : null };", sb)
        self.assertIn("mode.field, density.field, simple, closed, rail, optionBox, keys);", sb)
        self.assertIn("if (theme.field) box.append(theme.field);", sb)
        g = board_files.read("theme-gallery.js")
        for want in ('grid.setAttribute("role", "radiogroup");', 'c.setAttribute("role", "radio");',
                     'e.key === "Enter" || e.key === " "'):
            self.assertIn(want, g)
        # A preview is applied without saving, and never by a pick.
        p = re.sub(r"//[^\n]*", "", board_files.read("theme-preview.js"))
        self.assertIn("t.applyName(id);", p)
        self.assertNotIn("chooseName", p)
        self.assertNotIn("chooseTheme(", p)
        self.assertNotIn("setPref", p)

    def test_theme_and_mode_wording(self):
        html = board_files.served("index.html")
        self.assertIn('<span class="theme-label" id="theme-label">Mode</span>', html)
        for m in ("System", "Light", "Dark"):
            self.assertIn('aria-label="%s mode"' % m, html)
        self.assertNotIn(" theme\" title=", html)
        cmdk = board_files.read("cmdk.js")
        self.assertIn('title: "Mode: " + m[1], group: "Mode"', cmdk)
        self.assertNotIn('"Use the " + v + " theme"', cmdk)
        cmds = board_files.read("theme-commands.js")
        for t in ('"Theme: next"', '"Theme: previous"', '"Theme: show all themes"', '"Theme: " + r.name'):
            self.assertIn(t, cmds)
        self.assertNotIn("Use the", board_files.read("theme-name.js"))

    def test_shortcuts_section(self):
        html = board_files.served("index.html")
        self.assertIn("Theme gallery (Settings &gt; Board)", html)
        self.assertIn("Stop trying it: back to the theme in use", html)


# ------------------------------------------------------------ Chrome

def fake_themes(n):
    """A script for Page.addScriptToEvaluateOnNewDocument: GET /api/themes
    answers the real default plus ``n`` made-up themes (the gallery draws
    from the API only; their ids have no stylesheet)."""
    return ("(() => { const real = window.fetch.bind(window); window.fetch = (u, o) =>"
            " String(u).indexOf('/api/themes') === 0 ? real(u, o).then(r => r.json()).then(d => {"
            " const base = d.themes[0]; d.themes = [base].concat(Array.from({length: %d}, (_, i) => Object.assign({},"
            " base, {id: 'fake-' + i, name: 'Fake ' + String(i).padStart(2, '0'), author: 'Test',"
            " credit: '', description: 'A made-up theme number ' + i + '.'})));"
            " return new Response(JSON.stringify(d), {headers: {'Content-Type': 'application/json'}}); })"
            " : real(u, o); })();" % n)


def open_cmdk(b):
    """Open the command menu with a real Ctrl+K, as a person does: headless
    Chrome sometimes ignores a script click on the menu button right after
    the menu closed (no user activation; conv-chrome-real-key-events)."""
    time.sleep(0.3)  # let the last close settle (focus goes back)
    for t in ("keyDown", "keyUp"):
        b.cdp.call("Input.dispatchKeyEvent", type=t, key="k", code="KeyK",
                   windowsVirtualKeyCode=75, modifiers=2)  # Ctrl
    b.wait("document.getElementById('cmdk').open")


def press(b, key, vk):
    """A key with no text (arrows, Home, End)."""
    for t in ("keyDown", "keyUp"):
        b.cdp.call("Input.dispatchKeyEvent", type=t, key=key, code=key, windowsVirtualKeyCode=vk)


CHECKED = "document.querySelector('.tg-card[aria-checked=true]').dataset.themeId"
NAME = "(document.documentElement.getAttribute('data-theme-name') || 'default')"
SAVED = "localStorage.getItem('pm-theme-name')"
SHOW_EVERY_CARD = """(async () => { const frame = () => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
  for (const c of document.querySelectorAll('.tg-card')) { c.scrollIntoView({block: 'nearest'}); await frame(); }
  window.scrollTo(0, 0); return 1; })()"""


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestGalleryInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=10)
        cls.rows = themes.listing()
        cls.b.open("/?project=demo")

    def setUp(self):
        self.b.size(1280, 900)
        self.media("light")

    def tearDown(self):
        b = self.b
        b.js("window.pmTheme && window.pmTheme.chooseName('default'), 1")
        b.js("document.querySelector('[data-theme-choice=system]') &&"
             " document.querySelector('[data-theme-choice=system]').click(), 1")

    def media(self, scheme):
        self.b.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": scheme}])

    def gallery(self, path="/settings/board?project=demo"):
        b = self.b
        b.open(path)
        b.wait("document.querySelectorAll('.tg-card').length > 0 && !!document.querySelector('.tg-card[aria-checked=true]')")

    def saved_pref(self):
        from pmtool import db, prefs
        conn = db.connect(self.b.db_path)
        try:
            return prefs.get_prefs(conn).get("board.theme-name")
        finally:
            conn.close()

    def test_layout_colours_and_targets_at_three_widths(self):
        b = self.b
        b.js("window.pmTheme.chooseName('default'), 1")
        for w, h, touch in ((390, 844, True), (1024, 768, False), (1440, 900, False)):
            for scheme in ("light", "dark"):
                with self.subTest(width=w, mode=scheme):
                    b.size(w, h, touch=touch)
                    self.media(scheme)
                    self.gallery()
                    self.assertEqual(b.js("document.documentElement.scrollWidth - document.documentElement.clientWidth"), 0)
                    # A card takes its bundled font once it has been on screen
                    # (theme-gallery.js): bring each one into view first.
                    b.js(SHOW_EVERY_CARD)
                    got = b.js("JSON.stringify([...document.querySelectorAll('.tg-card')].map(c => [c.dataset.themeId,"
                               " getComputedStyle(c.querySelector('.tg-mini')).backgroundColor,"
                               " getComputedStyle(c.querySelector('.tg-m-btn')).backgroundColor,"
                               " getComputedStyle(c.querySelector('.tg-m-p0')).backgroundColor,"
                               " getComputedStyle(c.querySelector('.tg-name')).fontFamily,"
                               " c.getBoundingClientRect().right <= document.documentElement.clientWidth]))")
                    got = json.loads(got)
                    self.assertEqual([g[0] for g in got], [r["id"] for r in self.rows])
                    for (tid, bg, accent, p0, font, inside), r in zip(got, self.rows):
                        pv = r["preview"][scheme]
                        self.assertEqual((bg, accent, p0), (hex_rgb(pv["bg"]), hex_rgb(pv["accent"]), hex_rgb(pv["p0"])), tid)
                        # Chrome normalises some names in the stack; the first family is the theme's.
                        first = r["preview"]["style"]["font-heading"].split(",")[0].strip()
                        self.assertTrue(font.startswith(first), (tid, font))
                        self.assertTrue(inside, tid)
                    if touch:
                        small = b.js("[...document.querySelectorAll('.tg-card, #settings-board [data-theme-choice]')]"
                                     ".filter(n => n.getBoundingClientRect().height < 44).length")
                        self.assertEqual(small, 0)
                    b.js("document.querySelector('.tg-field').scrollIntoView(), 1")
                    b.shot("theme-gallery-%d-%s" % (w, scheme))

    def test_radio_group_keys_preview_and_pick(self):
        b = self.b
        b.js("window.pmTheme.chooseName('default'), 1")
        self.gallery()
        self.assertEqual(b.js("document.querySelector('.tg-grid').getAttribute('role')"), "radiogroup")
        self.assertEqual(b.js("document.querySelector('.tg-grid').getAttribute('aria-labelledby')"), "set-theme-name-label")
        self.assertEqual(b.js("document.querySelectorAll('.tg-card[role=radio][aria-checked=true]').length"), 1)
        self.assertEqual(b.js("[...document.querySelectorAll('.tg-card')].filter(c => c.tabIndex === 0).length"), 1)
        self.assertEqual(b.js(CHECKED), "default")
        before_pref = self.saved_pref()
        b.js("document.querySelector('.tg-card[aria-checked=true]').focus(), 1")
        press(b, "ArrowRight", 39)
        second = self.rows[1]["id"]
        self.assertEqual(b.js("document.activeElement.dataset.themeId"), second)
        # Resting on it tries it on the page, without saving anything.
        b.wait("%s === %r" % (NAME, second), 3)
        self.assertEqual(b.js(CHECKED), "default")
        self.assertEqual(b.js("document.querySelector('.tg-card[data-trying]').dataset.themeId"), second)
        self.assertIn("Trying ", b.js("document.querySelector('.tg-status').textContent"))
        self.assertIn(b.js(SAVED), (None, "default"))
        b.shot("theme-gallery-trying")
        # Esc goes back.
        b.key("Escape")
        b.wait("%s === 'default'" % NAME, 3)
        self.assertEqual(b.js("document.querySelector('.tg-status').textContent"), "")
        self.assertEqual(self.saved_pref(), before_pref)
        # Enter picks: applied, checked, saved here and as the shared default.
        b.key("Enter")
        b.wait("%s === %r && %s === %r" % (NAME, second, CHECKED, second), 3)
        self.assertEqual(b.js(SAVED), second)
        end = time.monotonic() + 5
        while self.saved_pref() != second and time.monotonic() < end:
            time.sleep(0.1)
        self.assertEqual(self.saved_pref(), second)
        # A reload: the pick at the first paint (no flash), and still checked.
        b.cdp.call("Page.addScriptToEvaluateOnNewDocument", source=PAINT)
        self.gallery()
        painted = b.wait("window.__paint")
        self.assertEqual(painted["name"], second)
        self.assertEqual(painted["body"], hex_rgb(self.rows[1]["preview"]["light"]["bg"]))
        self.assertEqual(b.js(CHECKED), second)

    def test_hover_tries_and_leaving_goes_back(self):
        b = self.b
        b.js("window.pmTheme.chooseName('default'), 1")
        self.gallery()
        b.js("document.querySelector('.tg-field').scrollIntoView(), 1")
        target = self.rows[1]["id"]
        x, y = b.center(".tg-card[data-theme-id=%s]" % target)
        b.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        b.wait("%s === %r" % (NAME, target), 3)
        b.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=2, y=y)
        b.wait("%s === 'default'" % NAME, 3)
        # Trying, then leaving Settings: back, nothing saved.
        b.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        b.wait("%s === %r" % (NAME, target), 3)
        b.js("history.back(), 1")
        b.wait("%s === 'default'" % NAME, 3)
        self.assertIn(b.js(SAVED), (None, "default"))

    def test_another_tab_follows(self):
        b = self.b
        b.js("window.pmTheme.chooseName('default'), 1")
        self.gallery()
        target = self.rows[-1]["id"]
        # Another tab (the page may not be framed: a window of its own).
        b.cdp.call("Runtime.evaluate", expression="window.__tab2 = window.open('/settings/board?project=demo'), 1",
                   userGesture=True)
        self.addCleanup(b.js, "window.__tab2 && window.__tab2.close(), 1")
        b.wait("(() => { const d = window.__tab2 && window.__tab2.document;"
               " return !!d && d.querySelectorAll('.tg-card').length > 1; })()", 15)
        b.js("window.__tab2.document.querySelector('.tg-card[data-theme-id=%s]').click(), 1" % target)
        b.wait("%s === %r && %s === %r" % (NAME, target, CHECKED, target), 5)

    def test_mode_switch_repaints_the_cards(self):
        b = self.b
        self.gallery()
        b.js("document.querySelector('#settings-board [data-theme-choice=dark]').click(), 1")
        want = hex_rgb(self.rows[0]["preview"]["dark"]["bg"])
        b.wait("getComputedStyle(document.querySelector('.tg-mini')).backgroundColor === %r" % want, 3)
        self.assertEqual(b.js("document.querySelector('#theme-switch [data-theme-choice=dark]').getAttribute('aria-pressed')"), "true")

    def test_command_menu_rows(self):
        b = self.b
        b.js("window.pmTheme.chooseName('default'), 1")
        b.open("/?project=demo")
        b.wait("import('/theme-name.js').then(m => m.listThemes()).then(l => l.length >= 2)")
        open_cmdk(b)
        rows = "[...document.querySelectorAll('#cmdk-list [role=option] .cmdk-label')].map(n => n.textContent)"
        shown = b.js(rows)
        for t in ("Theme: next", "Theme: previous", "Theme: show all themes", "Mode: Light", "Mode: Dark"):
            self.assertIn(t, shown)
        self.assertNotIn("Theme: Harbor", shown)
        self.assertFalse([t for t in shown if t.startswith("Use the")], shown)
        b.js("(() => { const q = document.getElementById('cmdk-q'); q.value = 'theme';"
             " q.dispatchEvent(new Event('input', {bubbles: true})); return 1; })()")
        b.wait("%s.indexOf('Theme: Harbor') >= 0" % rows)
        b.js("(() => { const q = document.getElementById('cmdk-q'); q.value = 'theme next';"
             " q.dispatchEvent(new Event('input', {bubbles: true})); return 1; })()")
        b.wait("%s[0] === 'Theme: next'" % rows)
        b.key("Enter")
        b.wait("%s === %r" % (NAME, self.rows[1]["id"]))
        self.assertEqual(b.js(SAVED), self.rows[1]["id"])
        # "show all themes" lands on the gallery, on the theme in use.
        open_cmdk(b)
        b.js("(() => { const q = document.getElementById('cmdk-q'); q.value = 'show all themes';"
             " q.dispatchEvent(new Event('input', {bubbles: true})); return 1; })()")
        b.wait("%s[0] === 'Theme: show all themes'" % rows)
        b.key("Enter")
        b.wait("document.activeElement && document.activeElement.dataset.themeId === %r" % self.rows[1]["id"], 5)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestGalleryScaleInChrome(unittest.TestCase):
    """One theme (the default only) and forty, from a faked listing."""

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=4)

    def run_with(self, n, w, h, touch=False):
        b = self.b
        ident = b.cdp.call("Page.addScriptToEvaluateOnNewDocument", source=fake_themes(n))["identifier"]
        try:
            b.size(w, h, touch=touch)
            b.open("/settings/board?project=demo")
            b.wait("document.querySelectorAll('.tg-card').length === %d" % (n + 1), 10)
            self.assertEqual(b.js("document.documentElement.scrollWidth - document.documentElement.clientWidth"), 0)
            self.assertEqual(b.js("document.querySelectorAll('.tg-card[aria-checked=true]').length"), 1)
            # Keys reach the last card and back.
            b.js("document.querySelector('.tg-card[aria-checked=true]').focus(), 1")
            press(b, "End", 35)
            self.assertEqual(b.js("document.activeElement.dataset.themeId"), "fake-%d" % (n - 1) if n else "default")
            press(b, "Home", 36)
            self.assertEqual(b.js("document.activeElement.dataset.themeId"), "default")
            b.key("Escape")
            b.js("document.querySelector('.tg-field').scrollIntoView(), 1")
            b.shot("theme-gallery-%d-themes-%d" % (n + 1, w))
        finally:
            b.cdp.call("Page.removeScriptToEvaluateOnNewDocument", identifier=ident)

    def test_one_theme(self):
        self.run_with(0, 1024, 768)

    def test_forty_themes(self):
        self.run_with(39, 1440, 900)
        self.run_with(39, 390, 844, touch=True)


if __name__ == "__main__":
    unittest.main()
