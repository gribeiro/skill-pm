"""No board-only element shows on a page that is not the board
(qa-bug-plugin-board-panel-shows-on-squads).

QA saw a plugin's board panel (a section its ``board.onRender`` hook puts in
``main .wrap`` above the lanes) at the top of the Squads list from about
15 s on, pushing the page head down 20 px. Every other page (/inbox,
/triage, /insights, /roadmap, /settings, plugin pages) hides every child of
``main .wrap`` but its own with ``html.view-<page> main .wrap > :not(...)``;
/squads hid a fixed list of the board's parts (530-squads-header.css), so an
element the list did not name (a plugin's panel, the next part someone adds)
showed there once a render ran: the plugins load after the first render, and
the next render on /squads is the full refetch.

The static check holds every page's rule to the same shape: hide everything
but the page's own section (and the two notes that belong to every page).
The Chrome checks (PM_BROWSER_TESTS=1) mount a plugin with a board panel in
a temp PM_HOME, open each page, run the slow poll path (the full refetch,
made due at once on polls sped up to 100 ms) and assert, from the DOM, that
the page's own section is the only visible child of ``main .wrap`` and that
its top did not move."""
import json
import os
import pathlib
import re
import shutil
import tempfile
import time
import unittest

from tests.board_files import served

ROOT = pathlib.Path(__file__).resolve().parent.parent

# Children of main .wrap any page may show: the "No projects yet" note and
# the plugin failure banner (both hidden by their attribute when not needed).
SHARED = {"#empty", "#plugins-banner"}


def page_rules(css):
    """{view: [the selectors main .wrap's children are hidden by]}."""
    out = {}
    for view, sel in re.findall(r"html\.view-([a-z-]+) main \.wrap > ([^,{]+)", css):
        out.setdefault(view, []).append(sel.strip())
    return out


class TestEveryPageHidesAllButItsOwn(unittest.TestCase):
    def test_rules_hide_everything_but_the_page(self):
        rules = page_rules(served("app.css"))
        for view in ("squads", "inbox", "triage", "insights", "roadmap", "settings", "plugin"):
            self.assertIn(view, rules, "no html.view-%s main .wrap rule" % view)
        for view, sels in rules.items():
            with self.subTest(view=view):
                for sel in sels:
                    # A list of what to hide misses whatever is added later.
                    self.assertTrue(sel.startswith(":not("), "html.view-%s main .wrap > %s" % (view, sel))
                    kept = re.findall(r":not\(([^)]*)\)", sel)
                    self.assertEqual("".join(":not(%s)" % k for k in kept), sel)
                    self.assertTrue(set(kept) - SHARED, "html.view-%s keeps no section of its own" % view)


BROWSER = os.environ.get("PM_BROWSER_TESTS") == "1"

PANEL_JS = r"""export function mount(board) {
  window.__panelMounted = true;
  board.onRender(function () {
    var wrap = document.querySelector("main .wrap"), lay = document.querySelector("main .board-layout");
    if (wrap && lay && !wrap.querySelector(".test-board-panel")) {
      var s = board.el("section", "test-board-panel", "Plugin panel above the lanes");
      s.style.minHeight = "40px";
      wrap.insertBefore(s, lay);
    }
  });
  board.page({ path: "/panelpage", title: "Panel page", render: function (box) {
    box.replaceChildren(board.el("p", null, "A plugin page"));
  } });
}
"""
MANIFEST = {"manifest": 1, "name": "testpanel", "version": "1.0.0",
            "description": "Test: a board panel above the lanes and a page.",
            "pm": ">=0.2.0", "api": 1, "entry": "plugin.py",
            "provides": {"static": ["panel.js"], "pages": ["/panelpage"]}}

# Polls every 100 ms instead of 2 s (poll.js POLL_MS).
INIT = r"""(() => {
  const st = window.setTimeout.bind(window);
  window.setTimeout = (f, ms, ...a) => st(f, ms === 2000 ? 100 : ms, ...a);
})();"""

# main .wrap's children that have a box, and where each starts.
SHOWN = r"""(() => [...document.querySelectorAll('main .wrap > *')].filter(e => {
  if (!e.getClientRects().length) return false;
  const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0;
}).map(e => ({ name: e.id ? '#' + e.id : '.' + [...e.classList].join('.'),
               top: Math.round(e.getBoundingClientRect().top + scrollY) })))()"""

# (path, the one child of main .wrap that shows there)
PAGES = (("/squads", "#squads-view"), ("/inbox", "#inbox-view"), ("/triage", "#triage-view"),
         ("/insights", "#insights-view"), ("/roadmap", "#roadmap-view"),
         ("/settings", "#settings-view"), ("/settings/plugins", "#settings-view"),
         ("/panelpage", ".plugin-page.page"))


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestBoardOnlyOffOtherViewsInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from unittest import mock
        from pmtool.plugins import kernel as kernel_mod
        from tests.test_board_leftovers_4 import Browser
        home = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, home, True)
        env = {k: v for k, v in os.environ.items() if k != "PM_NO_PLUGINS"}
        env["PM_HOME"] = home
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        cls.addClassCleanup(patch.stop)
        kernel_mod.reset()
        cls.addClassCleanup(kernel_mod.reset)
        root = pathlib.Path(home) / "plugins" / "testpanel"
        (root / "static").mkdir(parents=True)
        (root / "pm-plugin.json").write_text(json.dumps(MANIFEST))
        (root / "plugin.py").write_text("def setup(api):\n    pass\n")
        (root / "static" / "panel.js").write_text(PANEL_JS)

        def prepare(conn):
            from pmtool.plugins import manifest as manifest_mod, state as state_mod
            os.environ["PM_DB"] = conn.execute("PRAGMA database_list").fetchone()[2]
            state_mod.enable(conn, manifest_mod.load(str(root), "user"))
        cls.b = Browser(cls, n_tasks=10, prepare=prepare)
        cls.b.cdp.call("Page.addScriptToEvaluateOnNewDocument", source=INIT)

    def slow_poll(self):
        """Open, wait for the plugin, then make the full refetch due and wait
        for the render it brings (the panel's hook runs on every render)."""
        b = self.b
        b.wait("window.__panelMounted === true", 10)
        b.js("import('/poll.js').then(m => { m.timing.fullMs = 0; return 1; })")
        b.wait("!!document.querySelector('main .wrap > .test-board-panel')", 10)
        time.sleep(0.6)  # a few more polls, each one a full refetch now

    def test_the_panel_shows_on_the_board(self):
        # The fixture works: on the board the plugin's panel is there.
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo")
        self.slow_poll()
        self.assertIn(".test-board-panel", [s["name"] for s in b.js(SHOWN)])

    def test_only_the_page_shows_after_the_slow_poll(self):
        b = self.b
        shots = os.environ.get("PM_SHOTS_DIR")
        for w in (1024, 1440):
            for path, own in PAGES:
                with self.subTest(width=w, path=path):
                    b.size(w, 900)
                    b.open(path + "?project=demo")
                    b.wait("window.__panelMounted === true", 10)
                    b.wait("(() => { const s = %s; return s.length === 1 && s[0].name === %s; })()"
                           % (SHOWN, json.dumps(own)), 10)
                    before = b.js(SHOWN)
                    self.slow_poll()
                    after = b.js(SHOWN)
                    if shots:
                        b.shot("board-only-off%s-%d" % (path.replace("/", "-"), w))
                    self.assertEqual([s["name"] for s in after], [own], "visible in main .wrap on " + path)
                    self.assertEqual(after[0]["top"], before[0]["top"], "the page head moved on " + path)


if __name__ == "__main__":
    unittest.main()
