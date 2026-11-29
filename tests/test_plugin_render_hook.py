"""A plugin's board.onRender hook added after the board rendered runs once
for the board already drawn (qa-bug-plugin-render-hook-waits-for-next-render).

Plugins load after the board's first render, so a hook a plugin's mount()
registers used to wait for the next render: 15 to 35 s on a quiet project
(the next full refetch), with the plugin's panel and header button missing
meanwhile. plugins.js now runs such a hook once, after mount() returns,
unless a render ran it first or it was dropped; never before the first
render; a hook that throws shows in the plugin banner like any other.

The node checks load the real plugins.js with its imports stubbed; the
Chrome check (PM_BROWSER_TESTS=1) mounts a plugin whose module loads 1.5 s
late, on a board whose polls are stopped, so no render follows the mount."""
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import time
import unittest

from tests.board_files import read

NODE = shutil.which("node")

STUBS = {
    "core.js": r"""
export var state = {};
export var boardEl = { querySelectorAll: () => [] };
export function $() { return null; }
export function el() { return {}; }
export function enc(s) { return encodeURIComponent(s); }
export function findTask() { return null; }
export function feature(f) { globalThis.__feature = f; }
export function api() { return Promise.resolve(globalThis.__list); }
""",
    "cmdk.js": "export function registerCommand() {}\n",
    "plugins-chips.js": "export function placeChips() {}\n",
    "keys.js": "export function typing() { return false; }\n",
    "go-keys.js": "export function dropGoKey() {}\nexport function goKey() {}\nexport function goKeyTaken() { return false; }\n",
    "plugin-pages.js": "export function addNavLink() { return () => {}; }\nexport function addPage() { return () => {}; }\n",
}

# Each plugin counts its hook's runs in __runs[name], and its mount() ends
# by adding its name to __mounted (what the run waits for).
PLUGINS = {
    # registers a hook; nothing else
    "plain": ("export function mount(board) { board.onRender(() => { __runs.plain = (__runs.plain || 0) + 1; });"
              " __mounted.add('plain'); }\n"),
    # a render follows the registration before mount() returns
    "followed": ("export function mount(board) {\n"
                 "  board.onRender(() => { __runs.followed = (__runs.followed || 0) + 1; });\n"
                 "  __feature.render();\n  __mounted.add('followed');\n}\n"),
    # drops its hook at once
    "dropped": ("export function mount(board) {\n"
                "  board.onRender(() => { __runs.dropped = (__runs.dropped || 0) + 1; })();\n"
                "  __mounted.add('dropped');\n}\n"),
    # a hook that throws
    "broken": ("export function mount(board) {\n"
               "  board.onRender(() => { __runs.broken = (__runs.broken || 0) + 1; throw new Error('boom'); });\n"
               "  __mounted.add('broken');\n}\n"),
}

RUN = r"""
globalThis.window = { addEventListener() {}, console: console };
globalThis.document = { querySelector: () => null, head: { append() {} }, hidden: false };
globalThis.__runs = {};
globalThis.__mounted = new Set();
const errors = [];
console.error = (msg) => errors.push(String(msg));
const dir = process.argv[2];
const P = await import("./plugins.js");
const F = globalThis.__feature;
const rows = [];
// loadPlugins() resolves once the list is applied; the module's import and
// mount() follow on their own. Wait for that mount() to have returned (a
// fixed 50 ms missed it on a loaded machine: {'plain': 1} for "followed");
// the catch-up runs in a microtask queued by then, before the next tick.
const tick = () => new Promise((r) => setTimeout(r, 5));
async function mount(name) {
  rows.push({ name, status: "mounted", version: "1", modules: ["file://" + dir + "/" + name + ".mjs"] });
  globalThis.__list = { plugins: rows.slice() };
  await P.loadPlugins();
  const end = Date.now() + 20000;
  while (!__mounted.has(name)) {
    if (Date.now() > end) throw new Error(name + " did not mount within 20 s");
    await tick();
  }
  await tick();
  return Object.assign({}, __runs);
}
const out = {};
out.beforeFirstRender = await mount("plain");        // no render yet: not run
F.render();
out.afterFirstRender = Object.assign({}, __runs);    // the render runs it
out.followed = await mount("followed");              // a render ran it: once, not twice
out.dropped = await mount("dropped");                // dropped before the catch-up
out.broken = await mount("broken");                  // contained, reported
out.errors = errors;
F.render();
out.nextRender = Object.assign({}, __runs);
console.log(JSON.stringify(out));
"""


def run_node():
    tmp = tempfile.mkdtemp()
    try:
        files = dict(STUBS)
        files["plugins.js"] = read("plugins.js").replace('from "/', 'from "./')
        files["run.mjs"] = RUN
        files["package.json"] = '{"type": "module"}'
        for name, text in PLUGINS.items():
            files[name + ".mjs"] = text
        for name, text in files.items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs"), tmp], capture_output=True,
                             text=True, timeout=30)
        if res.returncode:
            raise AssertionError(res.stderr)
        return json.loads(res.stdout)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@unittest.skipUnless(NODE, "node is not installed")
class TestRenderHookCatchUp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = run_node()

    def test_not_before_the_first_render(self):
        self.assertEqual(self.out["beforeFirstRender"], {})
        self.assertEqual(self.out["afterFirstRender"], {"plain": 1})

    def test_once_for_the_board_already_drawn(self):
        # "followed" ran once, from the render inside its mount(), not again
        # from the catch-up; "plain" did not run again.
        self.assertEqual(self.out["followed"], {"plain": 2, "followed": 1})

    def test_not_after_off(self):
        self.assertNotIn("dropped", self.out["dropped"])

    def test_an_error_is_contained(self):
        self.assertEqual(self.out["broken"].get("broken"), 1)
        self.assertTrue(any("plugin broken: onRender failed" in e for e in self.out["errors"]),
                        self.out["errors"])

    def test_every_render_after(self):
        self.assertEqual(self.out["nextRender"], {"plain": 3, "followed": 2, "broken": 2})


BROWSER = os.environ.get("PM_BROWSER_TESTS") == "1"

# The module loads 1.5 s late (after the board's renders), then its mount()
# adds a panel above the lanes from an onRender hook.
PANEL_JS = r"""await new Promise((r) => setTimeout(r, 1500));
export function mount(board) {
  window.__mountedAt = performance.now();
  window.__hookRuns = 0;
  board.onRender(function () {
    window.__hookRuns++;
    var wrap = document.querySelector("main .wrap"), lay = document.querySelector("main .board-layout");
    if (wrap && lay && !wrap.querySelector(".test-late-panel")) {
      if (!window.__panelAt) window.__panelAt = performance.now();
      wrap.insertBefore(board.el("section", "test-late-panel", "Late plugin panel"), lay);
    }
  });
}
"""
MANIFEST = {"manifest": 1, "name": "latepanel", "version": "1.0.0",
            "description": "Test: a board panel from a module that loads late.",
            "pm": ">=0.2.0", "api": 1, "entry": "plugin.py",
            "provides": {"static": ["panel.js"]}}

# Stop the polls (poll.js POLL_MS, 2 s) so no render follows the first ones.
INIT = r"""(() => {
  const st = window.setTimeout.bind(window);
  window.setTimeout = (f, ms, ...a) => st(f, ms === 2000 ? 600000 : ms, ...a);
})();"""


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestRenderHookInChrome(unittest.TestCase):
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
        root = pathlib.Path(home) / "plugins" / "latepanel"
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

    def test_panel_within_a_second_of_the_mount(self):
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo")
        b.wait("!!window.__mountedAt", 15)
        time.sleep(1)
        got = b.js("({ panel: !!document.querySelector('main .wrap > .test-late-panel'),"
                   " after: window.__panelAt ? Math.round(window.__panelAt - window.__mountedAt) : null,"
                   " runs: window.__hookRuns })")
        if os.environ.get("PM_SHOTS_DIR"):
            b.shot("plugin-render-hook-late-panel")
        self.assertTrue(got["panel"], got)
        self.assertLess(got["after"], 1000, got)
        self.assertEqual(got["runs"], 1, got)


if __name__ == "__main__":
    unittest.main()
