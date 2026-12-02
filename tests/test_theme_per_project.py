"""A theme per project (docs/design/themes.md, "Theme per project"): the
project's "board.theme-name" pref wins while the board shows that project,
in the order project pick, this device's pick, the shared default.

Static checks and the CLI always run; the theme.js order runs in node when
it is installed; the Chrome checks need PM_BROWSER_TESTS=1 (and Chrome).
PM_SHOTS_DIR=<dir> keeps their screenshots."""
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest

from pmtool import board_assets, themes
from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser
from tests.test_cli import CLITestCase
from tests.test_themes import PAINT, hex_rgb

NODE = shutil.which("node")
A, B, C = "demo", "alpha", "beta"     # Nord, Gruvbox, none of its own
NAME = "(document.documentElement.getAttribute('data-theme-name') || 'default')"


class TestPerProjectWiring(unittest.TestCase):
    def test_theme_js_order_and_first_paint(self):
        js = board_files.read("theme.js")
        self.assertIn("function loadName() { return projectPick() || boardName(); }", js)
        self.assertIn('function boardName() { return ownName() || nameShared || cachedName() || "default"; }', js)
        # The project the first paint uses, read from prefs.js's copy.
        self.assertIn('p = new URLSearchParams(window.location.search).get("project");', js)
        self.assertIn('layers[proj][NAME_PREF]', js)
        # A gone theme gives way to the board's (the theme links in <head>).
        self.assertIn('link[rel="stylesheet"][href^="/themes/"]', js)
        self.assertIn("function listed(v) {", js)
        # Same value: no attribute write, so no mutation and no flicker.
        self.assertIn("else if (now !== v) root.setAttribute(\"data-theme-name\", v);", js)
        for name in ("boardName: boardName", "project: project", "projectName: projectPick", "known: function (ids)"):
            self.assertIn(name, js)
        self.assertLess(js.index("(function firstProject()"), js.index("  apply(load());\n  applyName(loadName());\n"))

    def test_theme_name_module(self):
        js = board_files.read("theme-name.js")
        for name in ("boardTheme", "projectTheme", "shownProject", "chooseTheme"):
            self.assertRegex(js, r"export function %s\(" % name)
        self.assertIn("export function chooseTheme(id, project) {", js)
        self.assertIn("setPref(THEME_NAME_PREF, id || null, project);", js)
        self.assertIn("getPref(THEME_NAME_PREF, null, p)", js)
        # The header's switch, at once; every render after that.
        self.assertIn('var sel = $("project");', js)
        self.assertIn('sel.addEventListener("change", follow);', js)
        self.assertIn('feature({ name: "theme-name", order: 670, bind: bindThemeName, render: follow });', js)
        self.assertIn('announce("Theme: " + nameOf(now) + ", for " + (p ? "project " + p : "all projects"));', js)
        # A project's own pref never lands in the board-wide default.
        self.assertIn("if (!p) { t.sharedName(v); dropUnknown(); return; }", js)
        # Every project's pick is asked for once (GET /api/theme-names, when
        # the project picker is pointed at, touched, focused or typed in), so
        # a switch to a project not shown yet has it at hand; a switch asks
        # again (a stale cached pick) and announces after that answer, once.
        self.assertIn('api("GET", "/api/theme-names")', js)
        self.assertIn('n.id === "project-combo"', js)
        self.assertIn("(p ? refreshPrefs(p) : Promise.resolve())", js)
        self.assertLess(js.index("refreshPrefs(p)"), js.index('announce("Theme: "'))

    def test_gallery_scope_and_commands(self):
        s = board_files.read("theme-scope.js")
        for want in ('group.setAttribute("role", "radiogroup");', 'b.setAttribute("role", "radio");',
                     '"This project (" + p + ")"', '"All projects"', '"Use the board\'s theme"',
                     'e.key === " " || e.key === "Enter"', 'e.key === "ArrowRight"',
                     'announce(p + " now uses the board\'s theme, " + themeName(boardTheme()));'):
            self.assertIn(want, s)
        self.assertEqual(board_files.features()["theme-scope"][1], 709)
        g = board_files.read("theme-gallery.js")
        self.assertIn("field.append(scopeField(), grid, status);", g)
        self.assertIn("chooseTheme(id, p);", g)
        c = board_files.read("theme-commands.js")
        for t in ('"Theme for this project: show all themes"', '"Theme for this project: use the board\'s theme"',
                  '"Theme for this project: " + r.name', '"Theme: next"', '"Theme: " + r.name'):
            self.assertIn(t, c)
        css = board_files.read("css/710-theme-gallery.css")
        self.assertIn('.tg-scope-group .tg-scope-opt[aria-checked="true"]', css)
        self.assertIn(".tg-scope-opt:focus-visible", css)

    def test_prefs_js_forgets_a_gone_project(self):
        js = board_files.read("prefs.js")
        self.assertIn("if (err && err.status === 404) { migrated(p, {}, true); forget(p); return; }", js)
        self.assertIn("delete layers[p];", js)
        self.assertIn("export function refreshPrefs(p) {", js)

    def test_docs(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "docs", "design", "themes.md"), encoding="utf-8") as f:
            doc = f.read()
        self.assertIn("## Theme per project", doc)
        self.assertIn("pm -p NAME prefs set board.theme-name nord", doc)
        self.assertIn("pm -p NAME prefs unset board.theme-name", doc)


# ------------------------------------------------------------ node: theme.js

RUN_THEME_JS = r"""
const vm = require("vm"), fs = require("fs");
const src = fs.readFileSync(process.argv[2], "utf8");
function run(c) {
  const attrs = {}, store = Object.assign({}, c.store || {});
  const root = { getAttribute: k => (k in attrs ? attrs[k] : null), setAttribute: (k, v) => { attrs[k] = String(v); },
                 removeAttribute: k => { delete attrs[k]; }, classList: { add() {} } };
  const links = (c.links || []).map(id => ({ getAttribute: () => "/themes/" + id + ".css" }));
  const ls = c.blocked ? { getItem() { throw new Error("blocked"); }, setItem() { throw new Error("blocked"); } }
                       : { getItem: k => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); } };
  const doc = { documentElement: root, readyState: c.ready ? "complete" : "loading",
                querySelector: () => null, querySelectorAll: q => (q.indexOf("/themes/") >= 0 ? links : []),
                addEventListener() {}, dispatchEvent() {} };
  const win = { localStorage: ls, location: { search: c.search || "" }, addEventListener() {} };
  const ctx = { window: win, document: doc, URLSearchParams, CustomEvent: function () {}, JSON };
  vm.runInNewContext(src, ctx);
  const out = { first: attrs["data-theme-name"] || "default" };
  (c.then || []).forEach(step => { win.pmTheme[step[0]].apply(null, step.slice(1)); });
  out.after = attrs["data-theme-name"] || "default";
  out.board = win.pmTheme.boardName();
  return out;
}
function prefs(global, layers) { return JSON.stringify({ v: 1, layers: Object.assign({ "": global || {} }, layers || {}) }); }
const P = "board.theme-name";
const cases = JSON.parse(process.argv[3]);
const out = {};
Object.keys(cases).forEach(k => {
  const c = cases[k];
  if (c.prefs) c.store = Object.assign({}, c.store || {}, { "pm-prefs": prefs(c.prefs[0], c.prefs[1]) });
  out[k] = run(c);
});
process.stdout.write(JSON.stringify(out));
"""

LAYERS = {A: {"board.theme-name": "nord"}, B: {"board.theme-name": "gruvbox"}, "gone": {"board.theme-name": "no-such"}}
CASES = {
    # The order: the project's pick, this device's pick, the shared default.
    "project_wins": {"search": "?project=demo", "store": {"pm-theme-name": "harbor"},
                     "prefs": [{"board.theme-name": "floe"}, LAYERS]},
    "device_next": {"search": "?project=beta", "store": {"pm-theme-name": "harbor"},
                    "prefs": [{"board.theme-name": "floe"}, LAYERS]},
    "shared_next": {"search": "?project=beta", "prefs": [{"board.theme-name": "floe"}, LAYERS]},
    "nothing": {"search": "?project=beta", "prefs": [{}, LAYERS]},
    "no_cache": {"search": "?project=demo"},
    # All projects (?project= empty) and a page without ?project=.
    "all_projects": {"search": "?project=", "store": {"pm-theme-name": "harbor"}, "prefs": [{}, LAYERS]},
    "last_project": {"search": "", "prefs": [{"board.last-project": "alpha"}, LAYERS]},
    # A gone theme: the board's once the theme links are parsed.
    "gone_at_head": {"search": "?project=gone", "store": {"pm-theme-name": "harbor"}, "prefs": [{}, LAYERS]},
    "gone_after_links": {"search": "?project=gone", "ready": True, "links": ["harbor", "nord"],
                         "store": {"pm-theme-name": "harbor"}, "prefs": [{}, LAYERS]},
    "gone_from_list": {"search": "?project=gone", "store": {"pm-theme-name": "harbor"}, "prefs": [{}, LAYERS],
                       "then": [["known", ["default", "harbor", "nord"]]]},
    "blocked_storage": {"search": "?project=demo", "blocked": True},
    # theme-name.js's calls: a project switch, a board pick under a project with its own.
    "switch": {"search": "?project=demo", "prefs": [{"board.theme-name": "floe"}, LAYERS],
               "then": [["project", "alpha", "gruvbox"], ["project", "beta", None]]},
    "switch_to_all": {"search": "?project=demo", "prefs": [{"board.theme-name": "floe"}, LAYERS],
                      "then": [["project", "", "nord"]]},
    "board_pick_keeps_project": {"search": "?project=demo", "prefs": [{}, LAYERS], "then": [["chooseName", "harbor"]]},
}


@unittest.skipUnless(NODE, "node is not installed")
class TestThemeJsOrderInNode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp, True)
        script = os.path.join(tmp, "run.js")
        with open(script, "w", encoding="utf-8") as f:
            f.write(RUN_THEME_JS)
        res = subprocess.run([NODE, script, os.path.join(board_assets.STATIC_DIR, "theme.js"), json.dumps(CASES)],
                             capture_output=True, text=True, timeout=30)
        if res.returncode:
            raise AssertionError(res.stderr)
        cls.out = json.loads(res.stdout)

    def first(self, k):
        return self.out[k]["first"]

    def test_order(self):
        self.assertEqual(self.first("project_wins"), "nord")
        self.assertEqual(self.first("device_next"), "harbor")
        self.assertEqual(self.first("shared_next"), "floe")
        self.assertEqual(self.first("nothing"), "default")
        self.assertEqual(self.first("no_cache"), "default")

    def test_pages_without_a_project_use_the_board_theme(self):
        self.assertEqual(self.first("all_projects"), "harbor")
        self.assertEqual(self.first("last_project"), "gruvbox")

    def test_a_gone_theme_falls_back_to_the_board_theme(self):
        self.assertEqual(self.first("gone_at_head"), "no-such")  # no list yet: corrected at DOMContentLoaded
        self.assertEqual(self.first("gone_after_links"), "harbor")
        self.assertEqual(self.out["gone_from_list"]["after"], "harbor")

    def test_blocked_storage(self):
        self.assertEqual(self.first("blocked_storage"), "default")

    def test_switches(self):
        self.assertEqual(self.out["switch"]["first"], "nord")
        self.assertEqual(self.out["switch"]["after"], "floe")
        self.assertEqual(self.out["switch_to_all"]["after"], "floe")
        # A board pick under a project with its own: saved, the page keeps the project's.
        self.assertEqual(self.out["board_pick_keeps_project"]["after"], "nord")
        self.assertEqual(self.out["board_pick_keeps_project"]["board"], "harbor")


# ------------------------------------------------------------ CLI

class TestProjectThemeCli(CLITestCase):
    def setUp(self):
        super().setUp()
        for p in ("one", "two"):
            self.ok("-p", p, "project", "set", "--goal", "g")

    def test_set_get_clear_per_project(self):
        self.assertIn('board.theme-name = "nord"  (project)',
                      self.ok("-p", "one", "prefs", "set", "board.theme-name", "nord"))
        self.ok("prefs", "set", "--global", "board.theme-name", "harbor")
        self.assertIn('board.theme-name = "nord"  (project)', self.ok("-p", "one", "prefs", "get", "board.theme-name"))
        self.assertIn('board.theme-name = "harbor"  (global)', self.ok("-p", "two", "prefs", "get", "board.theme-name"))
        got = self.j("-p", "one", "prefs", "get", "board.theme-name")
        self.assertEqual((got["value"], got["source"]), ("nord", "project"))
        self.assertNotIn("shown", got)
        self.assertIn("unset board.theme-name (project)", self.ok("-p", "one", "prefs", "unset", "board.theme-name"))
        self.assertIn('board.theme-name = "harbor"  (global)', self.ok("-p", "one", "prefs", "get", "board.theme-name"))
        self.assertIn("was not set: board.theme-name (project)",
                      self.ok("-p", "one", "prefs", "unset", "board.theme-name"))

    def test_unknown_id_refused_with_the_same_sentence(self):
        out, err = self.pm_fail("-p", "one", "prefs", "set", "board.theme-name", "no-such-theme")
        self.assertIn('unknown theme "no-such-theme"; the themes are: default, ', err)
        self.assertIn("nord", err)
        self.assertIn("(unset)", self.ok("-p", "one", "prefs", "get", "board.theme-name"))

    def test_a_stored_id_that_is_gone(self):
        from pmtool import db, prefs
        conn = db.connect(self.dbfile)
        try:
            prefs.set_pref(conn, "project", "board.theme-name", "gone-theme", "one")
        finally:
            conn.close()
        text = self.ok("-p", "one", "prefs", "get", "board.theme-name")
        self.assertIn('board.theme-name = "gone-theme"  (project)', text)
        self.assertIn("not a theme any more: the board shows this project in the board's theme", text)
        self.assertEqual(self.j("-p", "one", "prefs", "get", "board.theme-name")["shown"], "board")
        self.ok("-p", "one", "prefs", "unset", "board.theme-name")


# ------------------------------------------------------------ Chrome

def prepare(conn):
    from pmtool import db, prefs
    for p in (B, C):
        db.upsert_project(conn, p)
        db.add_task(conn, p, "first-" + p, "First task in " + p)
    prefs.set_pref(conn, "project", "board.theme-name", "nord", A)
    prefs.set_pref(conn, "project", "board.theme-name", "gruvbox", B)


def bg(tid, scheme="light"):
    rows = {r["id"]: r for r in themes.listing()}
    return hex_rgb(rows[tid]["preview"][scheme]["bg"])


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestThemePerProjectInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=8, prepare=prepare)
        cls.b.size(1440, 900)
        cls.b.cdp.call("Page.addScriptToEvaluateOnNewDocument", source=PAINT + DOM_READY)
        cls.b.open("/?project=%s" % A)
        cls.b.wait("%s === 'nord'" % NAME, 10)

    def setUp(self):
        self.b.size(1440, 900)
        self.media("light")

    def media(self, scheme):
        self.b.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": scheme}])

    def switch(self, project):
        b = self.b
        b.js("document.getElementById('project-combo').scrollIntoView({block: 'nearest'}),"
             " document.getElementById('project-combo').focus(), 1")
        b.js("document.getElementById('project-combo').select(), 1")
        for ch in project:
            b.key(ch)
        # Typing in the picker asked for every project's pick (once per
        # page): alpha's is cached before the switch (a person takes longer
        # than these keys).
        b.wait("!!((JSON.parse(localStorage.getItem('pm-prefs') || '{}').layers || {})[%r] || {})"
               "['board.theme-name']" % B, 10)
        b.key("Enter")
        b.wait("document.getElementById('project').value === %r" % project)

    def stored(self, project=None):
        from pmtool import db, prefs
        conn = db.connect(self.b.db_path)
        try:
            return (prefs.list_prefs(conn, "project", project) if project else prefs.list_prefs(conn, "global")).get(
                "board.theme-name")
        finally:
            conn.close()

    def wait_stored(self, want, project=None):
        end = time.monotonic() + 5
        while self.stored(project) != want and time.monotonic() < end:
            time.sleep(0.1)
        self.assertEqual(self.stored(project), want)

    def test_switching_projects_switches_the_theme_without_a_reload(self):
        b = self.b
        b.open("/?project=%s" % A)
        b.wait("%s === 'nord'" % NAME, 10)
        b.js("window.__sameDoc = 1; window.__said = []; (() => { const n = document.getElementById('announcer');"
             " new MutationObserver(() => { if (n.textContent) window.__said.push(n.textContent); })"
             ".observe(n, {subtree: true, childList: true, characterData: true}); })(), 1")
        themes = "window.__said.filter(t => t.startsWith('Theme: ')).length"
        for i, (project, want) in enumerate(((B, "gruvbox"), (C, "default"), (A, "nord"), (B, "gruvbox"))):
            with self.subTest(project=project):
                self.switch(project)
                # At once: before the switch's fetch, in the same document.
                self.assertEqual(b.js(NAME), want)
                self.assertEqual(b.js("getComputedStyle(document.body).backgroundColor"), bg(want))
                self.assertEqual(b.js("window.__sameDoc"), 1)
                b.shot("theme-per-project-switch-%s" % project)
                # announce() speaks 60 ms after its last call (the latest
                # sentence wins): wait for this switch's sentence before
                # the next switch. Without PM_SHOTS_DIR (no screenshot in
                # between) the next switch came first and replaced it.
                b.wait("%s >= %d" % (themes, i + 1), 10)
        said = [t for t in b.js("window.__said") if t.startswith("Theme: ")]
        # Once per switch that changed the theme.
        self.assertEqual(said, ["Theme: Gruvbox, for project alpha", "Theme: SkillPM, for project beta",
                                "Theme: Nord, for project demo", "Theme: Gruvbox, for project alpha"])

    def test_reload_paints_the_project_theme_from_the_first_frame(self):
        b = self.b
        for scheme in ("light", "dark"):
            with self.subTest(mode=scheme):
                b.open("/?project=%s" % A)   # the cache now has demo's pick
                painted = self.reload_with_slow_modules("/?project=%s" % A, scheme)
                self.assertEqual(painted["name"], "nord")
                self.assertEqual(painted["body"], bg("nord", scheme))
                self.assertEqual(b.wait("window.__ready"), "nord")
                time.sleep(0.5)
                self.assertEqual(b.js(NAME), "nord")
        # A project with none: the board's theme from the first frame.
        painted = self.reload_with_slow_modules("/?project=%s" % C, "light")
        self.assertIsNone(painted["name"])
        # All projects: the board's theme.
        painted = self.reload_with_slow_modules("/?project=", "light")
        self.assertIsNone(painted["name"])
        b.cdp.call("Emulation.setEmulatedMedia", features=[])

    def test_a_stale_cache_corrects_itself_once(self):
        b = self.b
        self.media("light")
        b.open("/?project=%s" % A)
        b.wait("%s === 'nord'" % NAME, 10)
        # Another browser changed demo's theme: this one's copy still says Floe.
        b.js("(() => { const c = JSON.parse(localStorage.getItem('pm-prefs')); c.layers[%r]['board.theme-name'] = 'floe';"
             " localStorage.setItem('pm-prefs', JSON.stringify(c)); return 1; })()" % A)
        ident = b.cdp.call("Page.addScriptToEvaluateOnNewDocument", source=(
            "window.__names = []; new MutationObserver(() => window.__names.push("
            "document.documentElement.getAttribute('data-theme-name'))).observe(document,"
            " {subtree: true, attributes: true, attributeFilter: ['data-theme-name']});"))["identifier"]
        try:
            b.open("/?project=%s" % A)
            b.wait("%s === 'nord'" % NAME, 10)
            self.assertEqual(b.wait("window.__ready"), "floe")   # the stale copy, before the modules
            time.sleep(2.5)                                       # a poll or two
            self.assertEqual(b.js("window.__names"), ["floe", "nord"])
        finally:
            b.cdp.call("Page.removeScriptToEvaluateOnNewDocument", identifier=ident)

    def test_a_change_made_elsewhere_to_a_project_not_shown(self):
        """alpha's theme changes in another browser while demo is shown: the
        switch to alpha ends on the new theme and says so once."""
        from pmtool import db, prefs
        b = self.b
        b.open("/?project=%s" % A)
        b.wait("%s === 'nord'" % NAME, 10)
        time.sleep(0.5)
        conn = db.connect(b.db_path)
        try:
            prefs.set_pref(conn, "project", "board.theme-name", "floe", B)
        finally:
            conn.close()
        try:
            b.js("window.__said = []; (() => { const n = document.getElementById('announcer');"
                 " new MutationObserver(() => { if (n.textContent) window.__said.push(n.textContent); })"
                 ".observe(n, {subtree: true, childList: true, characterData: true}); })(), 1")
            self.switch(B)
            b.wait("%s === 'floe'" % NAME, 5)
            time.sleep(1)
            names = {r["id"]: r["name"] for r in themes.listing()}
            said = [t for t in b.js("window.__said") if t.startswith("Theme: ")]
            self.assertEqual(said, ["Theme: %s, for project %s" % (names["floe"], B)])
        finally:
            conn = db.connect(b.db_path)
            try:
                prefs.set_pref(conn, "project", "board.theme-name", "gruvbox", B)
            finally:
                conn.close()
            b.open("/?project=%s" % A)
            b.wait("%s === 'nord'" % NAME, 10)

    def reload_with_slow_modules(self, path, scheme):
        """Navigate with app.js held back (the modules come after the first
        paint) and the OS in ``scheme``; returns what the first paint had."""
        b = self.b
        self.media(scheme)
        b.cdp.call("Fetch.enable", patterns=[{"urlPattern": "*/app.js*", "requestStage": "Request"}])
        cdp, paused = b.cdp, None
        try:
            cdp.next_id += 1
            cdp.ws.send_text(json.dumps({"id": cdp.next_id, "method": "Page.navigate",
                                         "params": {"url": b.url.rstrip("/") + path}}))
            end = time.monotonic() + 15
            while paused is None and time.monotonic() < end:
                msg = json.loads(cdp.ws.recv_text())
                if msg.get("method") == "Fetch.requestPaused":
                    paused = msg["params"]
            self.assertIsNotNone(paused, "app.js was never requested")
            painted = b.wait("window.__paint", 5)
        finally:
            if paused:
                cdp.call("Fetch.continueRequest", requestId=paused["requestId"])
            cdp.call("Fetch.disable")
        b.wait("document.getElementById('board').children.length > 0", 10)
        return painted

    def test_gallery_applies_to_by_keyboard(self):
        b = self.b
        b.open("/settings/board?project=%s" % C)
        b.wait("document.querySelectorAll('.tg-card').length > 1 && !!document.querySelector('.tg-scope')")
        # No own theme: "All projects" first, so a pick changes what it did before.
        self.assertEqual(b.js("document.querySelector('.tg-scope [aria-checked=true]').dataset.scope"), "all")
        self.assertEqual(b.js("document.querySelector('#tg-scope-project-name').textContent"), "This project (%s)" % C)
        self.assertEqual(b.js("document.querySelector('#tg-scope-project-sub').textContent"), "No theme of its own")
        self.assertTrue(b.js("document.querySelector('.tg-scope-clear').hidden"))
        # Tab reaches the checked radio; an arrow moves and chooses.
        b.js("(() => { const k = [...document.querySelectorAll('#settings-board input, #settings-board button')]"
             ".filter(n => n.offsetParent && (document.querySelector('.tg-scope').compareDocumentPosition(n)"
             " & Node.DOCUMENT_POSITION_PRECEDING)); k[k.length - 1].focus(); return 1; })()")
        b.key("Tab")
        self.assertEqual(b.js("document.activeElement.dataset.scope"), "all")
        self.assertEqual(b.js("getComputedStyle(document.activeElement).outlineStyle"), "solid")
        self.press("ArrowLeft", 37)
        self.assertEqual(b.js("document.activeElement.dataset.scope"), "project")
        self.assertEqual(b.js("document.querySelector('.tg-scope [aria-checked=true]').dataset.scope"), "project")
        self.assertEqual(b.js("document.activeElement.tabIndex"), 0)
        # Tab goes on to the cards (the clear button is hidden): pick Floe with Enter.
        b.key("Tab")
        b.wait("!!document.activeElement.closest('.tg-card')")
        b.js("document.querySelector('.tg-card[data-theme-id=floe]').focus(), 1")
        b.key("Escape")
        b.key("Enter")
        b.wait("%s === 'floe'" % NAME)
        self.wait_stored("floe", C)
        self.assertNotEqual(self.stored(), "floe")      # the board's theme is untouched
        self.assertEqual(b.js("document.querySelector('#tg-scope-project-sub').textContent"), "Floe")
        # A poll does not reset the choice, the focus or the scroll.
        y = b.js("window.scrollY")
        b.js("import('/core.js').then(c => c.ui.render()), 1")
        time.sleep(0.3)
        self.assertEqual(b.js("document.querySelector('.tg-scope [aria-checked=true]').dataset.scope"), "project")
        self.assertEqual(b.js("document.activeElement.dataset.themeId"), "floe")
        self.assertEqual(b.js("window.scrollY"), y)
        b.shot("theme-per-project-gallery-1440-light")
        # "Use the board's theme" clears it; focus stays in the field.
        self.assertFalse(b.js("document.querySelector('.tg-scope-clear').hidden"))
        b.js("document.querySelector('.tg-scope-clear').focus(), 1")
        b.key("Enter")
        b.wait("%s === 'default'" % NAME)
        self.wait_stored(None, C)
        b.wait("document.activeElement && document.activeElement.dataset.scope === 'project'")
        self.assertEqual(b.js("document.querySelector('#tg-scope-project-sub').textContent"), "No theme of its own")

    def press(self, key, vk):
        for t in ("keyDown", "keyUp"):
            self.b.cdp.call("Input.dispatchKeyEvent", type=t, key=key, code=key, windowsVirtualKeyCode=vk)

    def test_gallery_try_and_pick_for_this_project(self):
        b = self.b
        b.open("/settings/board?project=%s" % A)
        b.wait("document.querySelectorAll('.tg-card').length > 1 && !!document.querySelector('.tg-scope')")
        # Own theme: "This project" first, Nord checked; the board's theme beside it.
        self.assertEqual(b.js("document.querySelector('.tg-scope [aria-checked=true]').dataset.scope"), "project")
        self.assertEqual(b.js("document.querySelector('.tg-card[aria-checked=true]').dataset.themeId"), "nord")
        self.assertEqual(b.js("document.querySelector('#tg-scope-project-sub').textContent"), "Nord")
        # Try one with the keyboard; Esc goes back to Nord; nothing saved.
        b.js("document.querySelector('.tg-card[aria-checked=true]').focus(), 1")
        self.press("ArrowRight", 39)
        tried = b.wait("document.activeElement.dataset.themeId")
        b.wait("%s === %r" % (NAME, tried), 3)
        b.key("Escape")
        b.wait("%s === 'nord'" % NAME, 3)
        self.assertEqual(self.stored(A), "nord")
        # "All projects": a pick there leaves demo on Nord.
        b.js("document.querySelector('.tg-scope [data-scope=all]').click(), 1")
        board_before = b.js("document.querySelector('.tg-card[aria-checked=true]').dataset.themeId")
        b.js("document.querySelector('.tg-card[data-theme-id=harbor]').click(), 1")
        self.wait_stored("harbor")
        self.assertEqual(b.js(NAME), "nord")
        self.assertEqual(b.js("document.querySelector('.tg-card[aria-checked=true]').dataset.themeId"), "harbor")
        self.assertEqual(b.js("document.querySelector('.tg-card[aria-checked=true] .tg-tag').textContent"), "All projects")
        self.assertEqual(b.js("document.querySelector('#tg-scope-all-sub').textContent"), "Harbor")
        b.js("window.pmTheme.chooseName(%r), 1" % board_before)

    def test_command_menu_rows(self):
        from tests.test_theme_picker import open_cmdk
        b = self.b
        b.open("/?project=%s" % B)
        b.wait("%s === 'gruvbox'" % NAME, 10)
        b.wait("import('/theme-name.js').then(m => m.listThemes()).then(l => l.length >= 2)")
        rows = ("[...document.querySelectorAll('#cmdk-list [role=option]')].map(n =>"
                " [n.querySelector('.cmdk-label').textContent, (n.querySelector('.cmdk-hint') || {}).textContent || ''])")
        open_cmdk(b)
        shown = dict(map(tuple, b.js(rows)))
        self.assertEqual(shown.get("Theme for this project: show all themes"), B)
        self.assertIn("Theme for this project: use the board's theme", shown)
        self.assertIn("Theme: next", shown)
        b.js("(() => { const q = document.getElementById('cmdk-q'); q.value = 'theme for this project nord';"
             " q.dispatchEvent(new Event('input', {bubbles: true})); return 1; })()")
        b.wait("(%s)[0][0] === 'Theme for this project: Nord'" % rows)
        b.key("Enter")
        b.wait("%s === 'nord'" % NAME)
        self.wait_stored("nord", B)
        open_cmdk(b)
        b.js("(() => { const q = document.getElementById('cmdk-q'); q.value = 'use the board';"
             " q.dispatchEvent(new Event('input', {bubbles: true})); return 1; })()")
        b.wait("(%s)[0][0] === \"Theme for this project: use the board's theme\"" % rows)
        b.key("Enter")
        self.wait_stored(None, B)
        b.wait("%s !== 'nord'" % NAME)
        # Esc put focus back where it was; the theme is the board's now.
        self.assertEqual(b.js(NAME), b.js("window.pmTheme.boardName()"))
        open_cmdk(b)
        self.assertNotIn("Theme for this project: use the board's theme", dict(map(tuple, b.js(rows))))
        b.key("Escape")
        b.js("import('/theme-name.js').then(m => m.chooseTheme('gruvbox', %r)), 1" % B)
        self.wait_stored("gruvbox", B)

    def test_layout_at_three_widths(self):
        b = self.b
        for w, h, touch in ((390, 844, True), (1024, 768, False), (1440, 900, False)):
            for scheme in ("light", "dark"):
                with self.subTest(width=w, mode=scheme):
                    b.size(w, h, touch=touch)
                    self.media(scheme)
                    b.open("/settings/board?project=%s" % A)
                    b.wait("document.querySelectorAll('.tg-card').length > 1 && !!document.querySelector('.tg-scope')")
                    self.assertEqual(b.js("document.documentElement.scrollWidth - document.documentElement.clientWidth"), 0)
                    b.js("document.querySelector('.tg-scope').scrollIntoView({block: 'center'}), 1")
                    sizes = b.js("[...document.querySelectorAll('.tg-scope button')].filter(n => !n.hidden)"
                                 ".map(n => { const r = n.getBoundingClientRect(); return [r.width, r.height, r.right <= innerWidth]; })")
                    self.assertEqual(len(sizes), 3)
                    for wd, ht, inside in sizes:
                        self.assertGreaterEqual(ht, 44 if touch else 24)
                        self.assertGreaterEqual(wd, 24)
                        self.assertTrue(inside)
                    # The checked radio and its words are readable (tokens: contrast_check).
                    self.assertEqual(b.js(NAME), "nord")
                    self.assertEqual(b.js("getComputedStyle(document.body).backgroundColor"), bg("nord", scheme))
                    b.shot("theme-per-project-settings-%d-%s" % (w, scheme))
                    b.open("/?project=%s" % A)
                    b.wait("%s === 'nord'" % NAME)
                    self.assertEqual(b.js("document.documentElement.scrollWidth - document.documentElement.clientWidth"), 0)
                    b.shot("theme-per-project-board-%d-%s" % (w, scheme))
        b.cdp.call("Emulation.setEmulatedMedia", features=[])


# The theme at DOMContentLoaded (before the modules, which are deferred).
DOM_READY = (" window.__ready = null; document.addEventListener('DOMContentLoaded', () => {"
             " window.__ready = document.documentElement.getAttribute('data-theme-name') || 'default'; });")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestNoProjectThemeUnchangedInChrome(unittest.TestCase):
    """Someone who never sets a project theme: the same colours as the
    board's theme everywhere, before and after a pick of the board's."""

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=8)
        cls.b.size(1440, 900)

    def test_board_theme_everywhere(self):
        b = self.b
        b.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": "light"}])
        self.addCleanup(b.cdp.call, "Emulation.setEmulatedMedia", features=[])
        for path in ("/?project=demo", "/squads?project=demo", "/settings/board?project=demo", "/?project="):
            with self.subTest(path=path):
                b.open(path)
                self.assertEqual(b.js(NAME), "default")
                self.assertEqual(b.js("getComputedStyle(document.body).backgroundColor"), hex_rgb("#f3f4f1"))
        b.open("/settings/board?project=demo")
        b.wait("document.querySelectorAll('.tg-card').length > 1")
        self.assertEqual(b.js("document.querySelector('.tg-scope [aria-checked=true]').dataset.scope"), "all")
        b.js("document.querySelector('.tg-card[data-theme-id=harbor]').click(), 1")
        b.wait("%s === 'harbor'" % NAME)
        self.assertEqual(b.js("localStorage.getItem('pm-theme-name')"), "harbor")
        b.open("/?project=demo")
        self.assertEqual(b.js(NAME), "harbor")
        b.js("window.pmTheme.chooseName('default'), 1")


if __name__ == "__main__":
    unittest.main()
