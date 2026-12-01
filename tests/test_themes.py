"""The theme mechanism (docs/design/themes.md): theme files in
static/themes/, their contract (pmtool/themes.py), GET /api/themes, the
page linking every theme, theme.js applying data-theme-name before the
first paint, theme-name.js (the pref and the commands), the contrast check
over every theme, and the rule that keeps every stylesheet on tokens.

Static checks always run; the Chrome checks (no flash on reload in light,
dark and system modes; switching from the command menu) need
PM_BROWSER_TESTS=1 (and Chrome)."""
import importlib.util
import json
import os
import pathlib
import re
import shutil
import tempfile
import time
import unittest

from pmtool import board_assets, themes
from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser
from tests.test_server import ServerTestCase

ROOT = pathlib.Path(__file__).resolve().parent.parent
DOC = ROOT / "docs" / "design" / "themes.md"

_spec = importlib.util.spec_from_file_location("contrast_check", ROOT / "scripts" / "contrast_check.py")
cc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cc)

SAMPLE = "harbor"


def theme_css(tid, extra="", drop=(), manifest=None):
    """A theme file for ``tid``: harbor's tokens, minus ``drop``, plus
    ``extra`` inside the block."""
    css = themes.read(SAMPLE).replace('"%s"' % SAMPLE, '"%s"' % tid).replace(
        "id: " + SAMPLE, "id: " + tid)
    for name in drop:
        css = re.sub(r"\n\s*--%s:[^;]*;" % re.escape(name), "", css)
    if manifest is not None:
        css = re.sub(r"\A/\* theme.*?\*/", manifest, css, flags=re.S)
    return css.replace("\n}\n", "\n" + extra + "\n}\n") if extra else css


class TestThemeFiles(unittest.TestCase):
    def test_every_theme_keeps_the_contract(self):
        ids = themes.theme_ids()
        self.assertIn(SAMPLE, ids)
        for tid in ids:
            with self.subTest(theme=tid):
                self.assertEqual(themes.problems(tid), [])

    def test_ids_and_names_are_unique(self):
        rows = [themes.manifest(themes.read(t)) for t in themes.theme_ids()]
        names = [r.get("name", "").lower() for r in rows] + [themes.DEFAULT_MANIFEST["name"].lower()]
        self.assertEqual(len(names), len(set(names)), names)

    def test_the_sample_sets_fonts_radius_and_shadows_too(self):
        toks = themes.tokens(themes.read(SAMPLE), SAMPLE)
        for name in ("font-heading", "radius-md", "shadow-2"):
            self.assertIn(name, toks)
        self.assertEqual(set(themes.REQUIRED) - set(toks), set())

    def test_problems_name_the_theme_and_the_token(self):
        cases = [
            (theme_css("x1", drop=["muted"]), "required token --muted is missing"),
            (theme_css("x1", extra="  --space-2: 10px;"), "--space-2 is not a token a theme may set"),
            (theme_css("x1", extra="  --text-md: 20px;"), "--text-md: must be 13-15px"),
            (theme_css("x1", extra="  --tracking-caps: 0.2em;"), "--tracking-caps: must be 0-0.1em"),
            (theme_css("x1", extra="  --font-body: \"Inter\";"), "end the stack with a generic family"),
            # pass 2: labels are never upper-cased (their accessible names).
            (theme_css("x1", extra="  --label-caps: uppercase;"), "--label-caps: must be one of: normal, all-small-caps"),
            (theme_css("x1", extra="  --label-tracking: 0.2em;"), "--label-tracking: must be 0-0.1em"),
            (theme_css("x1", extra="  --font-figures: \"Inter\";"), "end the stack with a generic family"),
            (theme_css("x1", extra="  --radius-md: 30px;"), "--radius-md: must be 0 or 0-12px"),
            (theme_css("x1", extra="  --shadow-1: 0 1px 2px #000000;"), "light-dark()"),
            (theme_css("x1").replace("--bg: light-dark(#f1f4f7, #10161e);", "--bg: #f1f4f7;"),
             "--bg: must be light-dark(#rrggbb, #rrggbb)"),
            (theme_css("x1") + "\n.card { border-width: 3px; }\n", "only :root[data-theme-name=\"x1\"]"),
            (theme_css("x1").replace("id: x1", "id: other"), "manifest id 'other' is not the file name"),
            (theme_css("x1", manifest="/* a theme */"), "no manifest"),
            (theme_css("x1", manifest="/* theme\n   id: x1\n   name: X\n*/"), "manifest field 'author' is missing"),
            (theme_css("x1") + '\n@font-face { font-family: "F"; src: url("https://example.com/f.woff2"); }\n',
             'src must be url("/themes/fonts/x1-<name>.woff2")'),
        ]
        for css, want in cases:
            with self.subTest(want=want):
                got = themes.problems("x1", css)
                self.assertTrue(any(want in p and p.startswith("themes/x1.css: ") for p in got), got)
        self.assertEqual(themes.problems("x1", theme_css("x1")), [])
        self.assertEqual(themes.problems("x1", theme_css("x1", extra="  --label-caps: all-small-caps;\n"
                                                         "  --label-tracking: 0.06em;\n  --font-figures: ui-monospace, monospace;")), [])
        self.assertTrue(themes.problems("default", theme_css("default")))
        self.assertTrue(themes.problems("Bad_Id", theme_css("Bad_Id")))

    def test_bundled_fonts(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        fonts = os.path.join(tmp, "themes", "fonts")
        os.makedirs(fonts)
        face = ('\n@font-face { font-family: "Serif X"; font-display: swap;'
                ' src: url("/themes/fonts/x1-serif.woff2") format("woff2"); }\n')
        css = theme_css("x1", extra='  --font-heading: "Serif X", ui-serif, serif;') + face
        self.assertIn("themes/x1.css: font file themes/fonts/x1-serif.woff2 is missing",
                      themes.problems("x1", css, tmp))
        with open(os.path.join(fonts, "x1-serif.woff2"), "wb") as f:
            f.write(b"\0" * (themes.FONT_FILE_MAX + 1))
        got = themes.problems("x1", css, tmp)
        self.assertTrue(any("is 100 KB (max 100 KB)" in p for p in got), got)
        self.assertTrue(any("need their licence" in p for p in got), got)
        with open(os.path.join(fonts, "x1-serif.woff2"), "wb") as f:
            f.write(b"\0" * 1000)
        with open(os.path.join(fonts, "x1-OFL.txt"), "w") as f:
            f.write("SIL Open Font License 1.1")
        self.assertEqual(themes.problems("x1", css, tmp), [])
        self.assertEqual(themes.font_faces(css), [("Serif X", ["x1-serif.woff2"])])


class TestListing(unittest.TestCase):
    def test_default_first_then_by_name_with_previews(self):
        rows = themes.listing()
        self.assertEqual(rows[0]["id"], "default")
        self.assertEqual(rows[0]["preview"]["light"]["bg"], "#f3f4f1")
        self.assertEqual(rows[0]["preview"]["dark"]["bg"], "#151a17")
        names = [r["name"].lower() for r in rows[1:]]
        self.assertEqual(names, sorted(names))
        h = [r for r in rows if r["id"] == SAMPLE][0]
        self.assertEqual(h["preview"]["light"]["bg"], "#f1f4f7")
        self.assertEqual(set(h["preview"]["dark"]), set(themes.PREVIEW))
        for key in ("name", "author", "licence", "credit", "description", "fonts"):
            self.assertIn(key, h)

    def test_a_broken_theme_is_left_out(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        static = board_assets.STATIC_DIR
        shutil.copy(os.path.join(static, "app.css"), tmp)
        shutil.copytree(os.path.join(static, "css"), os.path.join(tmp, "css"))
        os.makedirs(os.path.join(tmp, "themes"))
        for tid, css in (("good", theme_css("good")), ("bad", theme_css("bad", drop=["bg"]))):
            with open(os.path.join(tmp, "themes", tid + ".css"), "w") as f:
                f.write(css)
        self.assertEqual([r["id"] for r in themes.listing(tmp)], ["default", "good"])
        self.assertEqual(board_assets.theme_stylesheets(tmp), ["/themes/bad.css", "/themes/good.css"])


class TestServed(ServerTestCase):
    def test_every_theme_is_linked_after_the_feature_stylesheets(self):
        _, html = self.request("GET", "/")
        head = html[:html.index(b"</head>")].decode()
        links = re.findall(r'<link rel="stylesheet" href="([^"]+)">', head)
        self.assertEqual(links[0], "/app.css")
        theme_links = ["/themes/%s.css" % t for t in themes.theme_ids()]
        self.assertEqual(links[-len(theme_links):], theme_links)
        self.assertTrue(all(u.startswith("/css/") for u in links[1:-len(theme_links)]))
        # theme.js (which sets the attribute) runs before any of them.
        self.assertLess(head.index("/theme.js"), head.index("/app.css"))
        resp, body = self.request("GET", "/themes/%s.css" % SAMPLE)
        self.assertEqual(resp.status, 200)
        self.assertRegex(resp.getheader("Content-Type"), r"^text/css")

    def test_api_lists_the_themes(self):
        resp, body = self.request("GET", "/api/themes")
        self.assertEqual(resp.status, 200)
        data = json.loads(body)
        self.assertEqual(data["default"], "default")
        self.assertEqual(data["attribute"], "data-theme-name")
        self.assertEqual([t["id"] for t in data["themes"]], [t["id"] for t in themes.listing()])


class TestThemeJs(unittest.TestCase):
    def setUp(self):
        self.js = board_files.read("theme.js")

    def test_attribute_and_storage(self):
        js = self.js
        self.assertIn('root.setAttribute("data-theme-name", v)', js)
        self.assertIn('root.removeAttribute("data-theme-name")', js)
        self.assertIn('var NAME_KEY = "pm-theme-name", NAME_PREF = "board.theme-name";', js)
        self.assertIn("var NAME_RE = /^[a-z][a-z0-9-]{1,31}$/;", js)
        # The order: the project's own pick, this device's, the shared default.
        self.assertIn("function boardName() { return ownName() || nameShared || cachedName() || \"default\"; }", js)
        self.assertIn("function loadName() { return projectPick() || boardName(); }", js)
        # Applied at once (before the first paint), not only on DOMContentLoaded.
        self.assertIn("  apply(load());\n  applyName(loadName());\n", js)
        self.assertEqual(themes.ID_RE.pattern.strip("^$"), "[a-z][a-z0-9-]{1,31}")

    def test_theme_name_module(self):
        js = board_files.read("theme-name.js")
        self.assertIn('export var THEME_NAME_PREF = "board.theme-name";', js)
        self.assertIn('api("GET", "/api/themes")', js)
        self.assertNotIn("registerCommand", js)  # the commands: theme-commands.js
        cmds = board_files.read("theme-commands.js")
        self.assertIn('title: "Theme: " + r.name, group: "Theme"', cmds)
        for name in ("listThemes", "currentTheme", "chooseTheme", "onThemeChange"):
            self.assertRegex(js, r"export function %s\(" % name)
        self.assertIn("theme-name", board_files.features())
        self.assertEqual(board_files.features()["theme-name"][1], 670)


class TestContrastOverThemes(unittest.TestCase):
    def test_every_theme_in_both_modes(self):
        rows, probs = cc.check_themes(cc.page_css())
        self.assertEqual(probs, [])
        seen = {(r[0], r[1]) for r in rows}
        for tid in ["default"] + themes.theme_ids():
            self.assertIn((tid, "light"), seen)
            self.assertIn((tid, "dark"), seen)
        self.assertEqual([cc.fmt(r) for r in rows if not r[6]], [])
        kinds = {(r[2], r[3], r[8]) for r in rows}
        for need in (("focus", "lane-drop", "on"), ("fg", "progress-soft", "on"),
                     ("accent-fg", "accent", "on"), ("card", "you", "on"),
                     ("focus", "you", "vs"), ("p0", "p1", "vs"), ("live", "error", "vs")):
            self.assertIn(need, kinds)

    def test_a_failure_names_theme_mode_tokens_and_value(self):
        pal = cc.themes(cc.page_css())
        pal["dark"] = dict(pal["dark"], muted="#3a3f3c", you="#8ab4fe")
        rows = cc.check_palette("weak", pal, cc.PAIRS)
        bad = [cc.fmt(r) for r in rows if not r[6]]
        self.assertTrue(any(re.match(r"FAIL weak\s+dark\s+--muted\s+on --lane\s+\d\.\d\d:1 \(min 4\.5\)", b)
                            for b in bad), bad)
        self.assertTrue(any(re.match(r"FAIL weak\s+dark\s+--focus\s+vs --you\s+ΔE\s+\d+\.\d \(min 15\)", b)
                            for b in bad), bad)
        self.assertFalse(any(" light " in b for b in bad))

    def test_delta_e(self):
        # CIEDE2000 reference pair (Sharma et al. 2005, pair 1 is in Lab;
        # here: sRGB sanity checks).
        self.assertEqual(cc.delta_e("#123456", "#123456"), 0.0)
        self.assertAlmostEqual(cc.delta_e("#000000", "#ffffff"), 100.0, delta=0.1)
        self.assertGreater(cc.delta_e("#1f5fbf", "#7a3fb0"), cc.MIN_DELTA_E)

    def test_one_theme_from_the_command_line(self):
        import subprocess
        import sys
        proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "contrast_check.py"), "--theme", SAMPLE],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(all(" %s " % SAMPLE in line for line in proc.stdout.splitlines()
                            if line.startswith(("ok ", "FAIL "))))
        self.assertIn(", 0 under the threshold (1 themes)", proc.stdout)


# ------------------------------------------------------------ tokens only

STRIP = re.compile(r"var\(--[\w-]+\)")
COLOUR = re.compile(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch)\(|"
                    r"\b(?:white|black|red|green|blue|gray|grey|silver|orange|yellow|purple|navy|teal)\b")
LENGTH = re.compile(r"(?<![\w.-])(?:\d*\.)?\d+(?:px|rem)\b")


def declarations(css):
    """[(line, property, value)] outside custom-property definitions."""
    text = re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m.group(0)), css, flags=re.S)
    for m in re.finditer(r"(?<![\w-])([a-z-]+)\s*:\s*([^;{}]+)", text):
        prop, value = m.group(1), m.group(2).strip()
        if prop.startswith("--"):
            continue
        yield text[:m.start()].count("\n") + 1, prop, value


def literal(prop, value):
    """Why ``prop: value`` bypasses the theme tokens, or None."""
    rest = STRIP.sub("", value)
    if prop in ("font-family",) and rest.strip() not in ("", "inherit"):
        return "a font family"
    if prop == "font" and "var(--font-" not in value and value != "inherit":
        return "a font family"
    if prop == "font-size" and LENGTH.search(rest):
        return "a font size"
    if (prop.endswith("radius") or prop in ("rx", "ry")) and LENGTH.search(rest):
        return "a corner radius"
    if prop == "box-shadow" and re.search(r"(?<![\w.-])(?:\d*\.)?[1-9]\d*(?:px|rem)?\b", rest):
        return "a shadow"
    if prop not in ("white-space",) and COLOUR.search(rest):
        return "a colour"
    return None


class TestStylesheetsUseTokens(unittest.TestCase):
    """No stylesheet writes a colour, font family, font size, corner
    radius or shadow by hand: those are tokens, so a theme reaches every
    surface. Custom properties (the tokens themselves) are exempt."""

    def files(self):
        static = pathlib.Path(board_assets.STATIC_DIR)
        out = [static / "app.css"] + [static / u.lstrip("/") for u in board_assets.stylesheets()]
        out += sorted((ROOT / "pmtool" / "plugins").glob("builtin/*/static/*.css"))
        return out

    def test_no_literals(self):
        bad = []
        for path in self.files():
            for line, prop, value in declarations(path.read_text(encoding="utf-8")):
                why = literal(prop, value)
                if why:
                    bad.append("%s:%d: %s: %s (%s)" % (path.name, line, prop, value, why))
        self.assertEqual(bad, [], "\n".join(bad))

    def test_the_rule_catches_literals(self):
        for prop, value in (("color", "#fff"), ("background", "rgb(0 0 0 / 0.5)"), ("border-color", "white"),
                            ("font-family", "Georgia, serif"), ("font-size", "12px"),
                            ("border-radius", "2px"), ("rx", "4px"), ("box-shadow", "0 0 0 2px var(--bg)"),
                            ("font", "13px sans-serif")):
            self.assertIsNotNone(literal(prop, value), (prop, value))
        for prop, value in (("color", "var(--fg)"), ("font-size", "var(--text-xs)"), ("font-size", "0.92em"),
                            ("border-radius", "0 var(--radius) var(--radius) 0"), ("border-radius", "50%"),
                            ("box-shadow", "inset var(--bar-current-w) 0 0 var(--focus)"),
                            ("box-shadow", "inset 0 0 0 var(--border-width) var(--border)"),
                            ("font", "inherit"), ("white-space", "nowrap"), ("border", "0")):
            self.assertIsNone(literal(prop, value), (prop, value))


# ------------------------------------------------------------ docs

class TestDocs(unittest.TestCase):
    def test_themes_md_lists_every_token_and_the_command(self):
        doc = DOC.read_text(encoding="utf-8")
        for name in themes.ALLOWED:
            self.assertIn("`--%s`" % name, doc)
        for field in themes.MANIFEST_REQUIRED + themes.MANIFEST_OPTIONAL:
            self.assertIn("`%s`" % field, doc)
        self.assertIn("scripts/theme_check.py <id>", doc)
        self.assertIn("PM_THEME=<id> PM_BROWSER_TESTS=1", doc)
        self.assertIn("data-theme-name", doc)
        self.assertIn("board.theme-name", doc)
        self.assertIn("MIN_DELTA_E", doc)

    def test_linked_from_the_references(self):
        for name in ("README_AGENTS.md", "CONTRIBUTING.md", "docs/design/direction.md",
                     "docs/plugins/authoring.md"):
            self.assertIn("themes.md", (ROOT / name).read_text(encoding="utf-8"), name)


# ------------------------------------------------------------ Chrome

PAINT = ("window.__paint = null; new PerformanceObserver(() => { if (window.__paint === null)"
         " window.__paint = { name: document.documentElement.getAttribute('data-theme-name'),"
         " bg: getComputedStyle(document.documentElement).getPropertyValue('--bg').trim(),"
         " scheme: getComputedStyle(document.documentElement).colorScheme,"
         " body: document.body ? getComputedStyle(document.body).backgroundColor : null }; })"
         ".observe({ type: 'paint', buffered: true });")


def hex_rgb(h):
    return "rgb(%d, %d, %d)" % tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestThemeInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=10)
        cls.b.size(1280, 800)
        cls.b.cdp.call("Page.addScriptToEvaluateOnNewDocument", source=PAINT)
        cls.cols = themes.colours(themes.tokens(themes.read(SAMPLE), SAMPLE))

    def reload_with_slow_modules(self, scheme):
        """Reload with app.js held back (a loaded machine: the modules come
        after the first paint) and the OS in ``scheme``; returns what the
        first paint had."""
        b = self.b
        b.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": scheme}])
        b.cdp.call("Fetch.enable", patterns=[{"urlPattern": "*/app.js*", "requestStage": "Request"}])
        cdp, paused = b.cdp, None
        try:
            cdp.next_id += 1
            cdp.ws.send_text(json.dumps({"id": cdp.next_id, "method": "Page.navigate",
                                         "params": {"url": b.url.rstrip("/") + "/?project=demo"}}))
            end = time.monotonic() + 15
            while paused is None and time.monotonic() < end:
                msg = json.loads(cdp.ws.recv_text())
                if msg.get("method") == "Fetch.requestPaused":
                    paused = msg["params"]
            self.assertIsNotNone(paused, "app.js was never requested")
            painted = b.wait("window.__paint", 5)
            self.assertTrue(b.js("!document.getElementById('board').children.length"))
        finally:
            if paused:
                cdp.call("Fetch.continueRequest", requestId=paused["requestId"])
            cdp.call("Fetch.disable")
        b.wait("document.getElementById('board').children.length > 0", 10)
        return painted

    def test_no_flash_on_reload_in_every_mode(self):
        b = self.b
        b.open("/?project=demo")
        b.js("window.pmTheme.chooseName(%r), 1" % SAMPLE)
        for mode, scheme, want in (("system", "light", "light"), ("system", "dark", "dark"),
                                   ("light", "dark", "light"), ("dark", "light", "dark")):
            with self.subTest(mode=mode, os=scheme):
                b.js("document.querySelector('[data-theme-choice=%s]').click(), 1" % mode)
                painted = self.reload_with_slow_modules(scheme)
                self.assertEqual(painted["name"], SAMPLE)
                self.assertEqual(painted["scheme"], "light dark" if mode == "system" else mode)
                self.assertEqual(painted["body"], hex_rgb(self.cols[want]["bg"]))
                # And it stays: nothing switches it back once the modules run.
                time.sleep(0.5)
                self.assertEqual(b.js("document.documentElement.getAttribute('data-theme-name')"), SAMPLE)
        b.js("document.querySelector('[data-theme-choice=system]').click(), 1")
        # The default theme: no attribute at the first paint either.
        b.js("window.pmTheme.chooseName('default'), 1")
        painted = self.reload_with_slow_modules("light")
        self.assertIsNone(painted["name"])
        self.assertEqual(painted["body"], hex_rgb("#f3f4f1"))
        b.cdp.call("Emulation.setEmulatedMedia", features=[])

    def test_switch_from_the_command_menu_saves_the_shared_default(self):
        from pmtool import db, prefs
        b = self.b
        b.open("/?project=demo")
        b.js("window.pmTheme.chooseName('default'), 1")
        b.js("document.querySelector('[data-theme-choice=light]').click(), 1")
        self.addCleanup(b.js, "document.querySelector('[data-theme-choice=system]').click(), 1")
        b.wait("import('/theme-name.js').then(m => m.listThemes()).then(l => l.length >= 2)")
        b.js("document.getElementById('cmdk-open').click(), 1")
        b.wait("document.getElementById('cmdk').open")
        b.js("(() => { const q = document.getElementById('cmdk-q'); q.value = 'harbor';"
             " q.dispatchEvent(new Event('input', {bubbles: true})); return 1; })()")
        b.wait("[...document.querySelectorAll('#cmdk-list [role=option]')]"
               ".some(n => n.textContent.indexOf('Theme: Harbor') >= 0)")
        b.key("Enter")
        b.wait("document.documentElement.getAttribute('data-theme-name') === %r" % SAMPLE)
        self.assertEqual(b.js("getComputedStyle(document.body).backgroundColor"),
                         hex_rgb(self.cols["light"]["bg"]))
        end = time.monotonic() + 5
        while time.monotonic() < end:
            conn = db.connect(b.db_path)
            try:
                saved = prefs.get_prefs(conn).get("board.theme-name")
            finally:
                conn.close()
            if saved == SAMPLE:
                break
            time.sleep(0.1)
        self.assertEqual(saved, SAMPLE)
        b.shot("theme-harbor-from-command-menu")
        # The default theme is a command too.
        b.js("document.getElementById('cmdk-open').click(), 1")
        b.wait("document.getElementById('cmdk').open")
        b.js("(() => { const q = document.getElementById('cmdk-q'); q.value = 'skillpm theme';"
             " q.dispatchEvent(new Event('input', {bubbles: true})); return 1; })()")
        b.wait("[...document.querySelectorAll('#cmdk-list [role=option]')]"
               ".some(n => n.textContent.indexOf('Theme: SkillPM') >= 0)")
        b.key("Enter")
        b.wait("!document.documentElement.hasAttribute('data-theme-name')")

    def test_an_unknown_pick_shows_the_default(self):
        b = self.b
        b.open("/?project=demo")
        b.js("window.pmTheme.chooseName('gone-theme'), 1")
        b.open("/?project=demo")
        b.wait("!document.documentElement.hasAttribute('data-theme-name')")
        # The pick itself is kept (a newer board may have that theme).
        self.assertEqual(b.js("window.pmTheme.ownName()"), "gone-theme")
        b.js("window.pmTheme.chooseName('default'), 1")


if __name__ == "__main__":
    unittest.main()
