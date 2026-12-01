"""What the board asks for once at start (task
board-start-small-duplicate-fetches-prefs-twice).

- /api/prefs?project=: display.js reads the stored display options through
  prefs.js (loadPrefs()), which asks once for every module; display.js and
  prefs.js each asked at start.
- the requests list (requests.js) and the gitlinks chips (the gitlinks
  plugin's code.js): a render while their first fetch was on its way asked
  again. They remember the scope on its way, like runs.js and
  transcript-board.js; the gitlinks chips also count for the board's first
  events cursor when they were asked for before it came.
- /api/themes (33 KB): asked for when the theme gallery or the command menu
  first needs it, or at start when the theme in use has no stylesheet in
  the page's <head> (a theme that was removed: the list says so and the
  default shows, as before).

The Chrome check holds back those answers (and the task list, so the first
events cursor comes late) and renders the board every 50 ms while they are
on their way. Static checks always run; the Chrome checks need
PM_BROWSER_TESTS=1.
"""
import json
import pathlib
import time
import unittest

from tests import board_files
from tests.test_board_first_load import RECORD, spread
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser
from tests.test_theme_picker import open_cmdk

# With localStorage "test-slow" set: these answers come 1.5 s late, and the
# board renders every 50 ms for 5 s once its modules ran.
SLOW = """(() => {
  var slow = false;
  try { slow = !!localStorage.getItem('test-slow'); } catch (e) { /* blocked */ }
  window.__renders = 0;
  if (!slow) return;
  var HOLD = [/\\/api\\/prefs\\?project=/, /\\/api\\/requests\\?/, /\\/api\\/x\\/gitlinks\\//, /\\/api\\/tasks\\?/];
  var real = window.fetch;
  window.fetch = function (url) {
    var p = real.apply(this, arguments), u = String(url && url.url || url);
    if (!HOLD.some(function (r) { return r.test(u); })) return p;
    return p.then(function (res) { return new Promise(function (ok) { setTimeout(function () { ok(res); }, 1500); }); });
  };
  document.addEventListener('DOMContentLoaded', function () {
    import('/core.js').then(function (core) {
      var end = Date.now() + 5000;
      var t = setInterval(function () {
        if (Date.now() > end) { clearInterval(t); return; }
        if (core.ui.render) { core.ui.render(); window.__renders++; }
      }, 50);
    });
  });
})();"""


class StartFetchOnceSource(unittest.TestCase):
    def test_display_reads_prefs_through_prefs_js(self):
        js = board_files.read("display.js")
        self.assertNotIn('api("GET", "/api/prefs"', js)
        self.assertIn("loadPrefs(p)", js)
        self.assertIn("export function loadPrefs", board_files.read("prefs.js"))

    def test_a_render_does_not_ask_again_for_what_is_on_its_way(self):
        js = board_files.read("requests.js")
        body = js[js.index("function render()"):]
        self.assertIn("asking !== state.project", body[:body.index("\n}\n")])
        code = (pathlib.Path(board_files.STATIC).parent / "plugins" / "builtin" / "gitlinks" / "static" / "code.js").read_text()
        body = code[code.index("export function syncCode"):]
        self.assertIn("if (inflight && asking === sk && state.latestId === chipEvents) return;",
                      body[:body.index("\n}\n")])

    def test_themes_listed_when_needed(self):
        js = board_files.read("theme-name.js")
        bind = js[js.index("function bindThemeName"):]
        self.assertNotIn("listThemes()", bind[:bind.index("\n}\n")])
        self.assertIn("!known && !linked(id)", js)
        cmds = board_files.read("theme-commands.js")
        bind = cmds[cmds.index("function bindThemeCommands"):]
        self.assertNotIn("listThemes()", bind[:bind.index("\n}\n")])


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class StartFetchOnceInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=300, prepare=spread)
        cls.b.cdp.call("Page.addScriptToEvaluateOnNewDocument", source=RECORD)
        cls.b.cdp.call("Page.addScriptToEvaluateOnNewDocument", source=SLOW)

    def api(self, since=0):
        got = json.loads(self.b.js("JSON.stringify(window.__reqs || [])"))
        return ["/" + u.split("//", 1)[-1].split("/", 1)[-1] for u, _ in got[since:]
                if "/api/" in u and "/api/events?since=" not in u]

    def count(self, paths, prefix):
        return sum(1 for p in paths if p.startswith(prefix))

    def first_load(self, slow, theme=None):
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo", rendered=False)
        b.js("(() => { localStorage.removeItem('pm-prefs'); localStorage.removeItem('pm-local-board:display');"
             " localStorage.removeItem('test-slow'); localStorage.removeItem('pm-theme-name');"
             + (" localStorage.setItem('test-slow', '1');" if slow else "")
             + (" localStorage.setItem('pm-theme-name', %s);" % json.dumps(theme) if theme else "")
             + " return 1; })()")
        b.open("/?project=demo", rendered=False)
        b.wait("!!document.querySelector('#board .card .runs')", timeout=30)
        # Everything held back has come, and the renders have stopped.
        b.wait("(window.__reqs || []).some(r => r[0].indexOf('/api/x/gitlinks/') >= 0)"
               " && (window.__reqs || []).some(r => r[0].indexOf('/api/requests?') >= 0)", timeout=30)
        time.sleep(6 if slow else 3)
        return self.api()

    def tearDown(self):
        from pmtool import db, prefs
        self.b.js("(() => { localStorage.removeItem('test-slow'); localStorage.removeItem('pm-theme-name');"
                  " return 1; })()")
        conn = db.connect(self.b.db_path)  # the theme a test's page saved as the shared default
        try:
            prefs.unset_pref(conn, "global", "board.theme-name")
            conn.commit()
        finally:
            conn.close()

    def test_each_once_while_renders_happen_during_the_first_fetch(self):
        paths = self.first_load(slow=True)
        self.assertGreater(self.b.js("window.__renders"), 20)  # the renders did happen
        for once in ("/api/prefs?project=demo", "/api/requests?", "/api/x/gitlinks/"):
            self.assertEqual(self.count(paths, once), 1, (once, paths))
        self.assertEqual(self.count(paths, "/api/themes"), 0, paths)

    def test_quiet_first_load_and_the_command_menu(self):
        b = self.b
        paths = self.first_load(slow=False)
        for once in ("/api/prefs?project=demo", "/api/requests?", "/api/x/gitlinks/"):
            self.assertEqual(self.count(paths, once), 1, (once, paths))
        self.assertEqual(self.count(paths, "/api/themes"), 0, paths)
        # The command menu, opened with the keyboard: its theme rows come.
        seen = len(json.loads(b.js("JSON.stringify(window.__reqs)")))
        open_cmdk(b)
        rows = "[...document.querySelectorAll('#cmdk-list [role=option] .cmdk-label')].map(n => n.textContent)"
        b.wait("%s.indexOf('Theme: next') >= 0" % rows, timeout=10)
        self.assertIn("Theme: show all themes", b.js(rows))
        self.assertEqual(self.count(self.api(seen), "/api/themes"), 1)
        b.key("Escape")

    def test_a_linked_theme_applies_without_the_list(self):
        paths = self.first_load(slow=False, theme="nord")
        self.assertEqual(self.b.js("document.documentElement.getAttribute('data-theme-name')"), "nord")
        self.assertEqual(self.count(paths, "/api/themes"), 0, paths)

    def test_a_removed_theme_asks_for_the_list_and_shows_the_default(self):
        paths = self.first_load(slow=False, theme="gone-theme")
        self.b.wait("!document.documentElement.hasAttribute('data-theme-name')", timeout=10)
        self.assertEqual(self.count(paths, "/api/themes"), 1, paths)


if __name__ == "__main__":
    unittest.main()
