"""Sprint 10 QA fixes, first batch (qa-fixes-s10-a).

* qa-bug-auto-refresh-idle-blocked-by-sprint-combo: stale.js counts only
  text the user typed as unsaved, never text a script put in a field (the
  Sprint combobox's label, the search from the URL, a restored draft).

The node and static checks always run; the Chrome checks need
PM_BROWSER_TESTS=1 (and Chrome).
"""
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
import uuid
from unittest import mock

from tests import board_files

read = board_files.read
NODE = shutil.which("node")
BROWSER = os.environ.get("PM_BROWSER_TESTS") == "1"

# ------------------------------------------------------------ stale.js in node

# A small fake DOM: enough for stale.js to load and answer safeReason().
FAKE_DOM = r"""
const vm = require("vm"), fs = require("fs");
const listeners = {};
function on(k, f) { (listeners[k] = listeners[k] || []).push(f); }
function fire(type, target, trusted) {
  const e = { type, target, isTrusted: trusted };
  (listeners[type] || []).forEach(f => f(e));
}
function field(tag, attrs) {
  attrs = attrs || {};
  return {
    nodeType: 1, tagName: tag, type: tag === "INPUT" ? (attrs.type || "text") : undefined, value: "",
    isContentEditable: false, isConnected: true, hidden: false, attrs,
    getClientRects() { return [1]; },
    matches(sel) { return sel.split(",").map(s => s.trim().toUpperCase()).indexOf(this.tagName) !== -1; },
    closest(sel) {
      if (sel.indexOf('role="combobox"') !== -1 && attrs.role === "combobox") return this;
      if (sel.indexOf('data-draft="none"') !== -1 && attrs.draft === "none") return this;
      return null;
    },
    contains(n) { return n === this; }
  };
}
const body = { tagName: "BODY" };
const document = {
  hidden: false, body, activeElement: body,
  querySelector() { return null; }, querySelectorAll() { return []; },
  getElementById() { return null; }, addEventListener: on
};
const window = {
  pmRefreshTiming: { idleMs: 1 }, addEventListener: on, getSelection: () => "",
  fetch: () => new Promise(() => {}),  // never answers: no build, no reload
  sessionStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  location: { origin: "http://x", href: "http://x/", reload() {} }, scrollX: 0, scrollY: 0
};
vm.runInNewContext(fs.readFileSync(process.argv[2], "utf8"),
                   { window, document, setTimeout, clearTimeout, setInterval, clearInterval });
const reason = () => window.pmBoardRefresh.safeReason();
function wait() { const t = Date.now(); while (Date.now() - t < 3) {} }  // past idleMs
// The user types `text` into `f` (trusted beforeinput, then input).
function type(f, text) { fire("beforeinput", f, true); f.value = text; fire("input", f, true); wait(); }
const out = {};
const combo = field("INPUT", { role: "combobox" }), plain = field("INPUT"), notes = field("TEXTAREA");
const search = field("INPUT", { type: "search", draft: "none" }), check = field("INPUT", { type: "checkbox" });
// The page's fields, for any lookup of fields; the page has loaded.
document.querySelectorAll = sel => sel.indexOf("input") === 0 ? [combo, plain, notes, search, check] : [];
fire("DOMContentLoaded", document, true);
combo.value = "Board polish (active)";       // the Sprint combobox fills its box
plain.value = "filled by a script";          // a form filled from the server
notes.value = "a draft restored from storage";
search.value = "from the URL";
fire("input", plain, false);                 // a script's own input event
wait();
out.scriptSet = reason();
type(combo, "Boa"); out.comboTyped = reason();
type(search, "card"); out.searchTyped = reason();
type(check, "on"); out.checkbox = reason();
type(plain, "filled by a script, and then by me"); out.typed = reason();
plain.value = ""; out.cleared = reason();
type(plain, "again"); fire("pm-draft-saved", plain, false); out.saved = reason();
plain.value = "changed by a script after the save"; out.afterSave = reason();
type(notes, "a draft restored from storage"); out.sameText = reason();
type(notes, "a draft restored from storage, and more"); out.notesTyped = reason();
notes.hidden = true; out.hiddenField = reason();
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node is not installed")
class TestTypedTextRule(unittest.TestCase):
    """stale.js's typed(): only what the user typed counts."""

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp)
        run = os.path.join(tmp, "run.js")
        with open(run, "w", encoding="utf-8") as f:
            f.write(FAKE_DOM)
        res = subprocess.run([NODE, run, os.path.join(board_files.STATIC, "stale.js")],
                             capture_output=True, text=True, timeout=30)
        if res.returncode:
            raise AssertionError(res.stderr)
        cls.out = json.loads(res.stdout)

    def test_values_scripts_set_never_block_the_reload(self):
        self.assertEqual(self.out["scriptSet"], "")

    def test_comboboxes_search_and_checkboxes_are_not_drafts(self):
        self.assertEqual(self.out["comboTyped"], "")
        self.assertEqual(self.out["searchTyped"], "")
        self.assertEqual(self.out["checkbox"], "")

    def test_typed_text_blocks_until_cleared_or_saved(self):
        self.assertEqual(self.out["typed"], "typed")
        self.assertEqual(self.out["cleared"], "")
        self.assertEqual(self.out["saved"], "")
        self.assertEqual(self.out["afterSave"], "")

    def test_compared_with_the_text_before_the_first_keystroke(self):
        self.assertEqual(self.out["sameText"], "")
        self.assertEqual(self.out["notesTyped"], "typed")
        self.assertEqual(self.out["hiddenField"], "")


class TestStaticWiring(unittest.TestCase):
    def test_no_load_time_baseline(self):
        js = read("stale.js")
        self.assertNotIn("DOMContentLoaded", js)
        self.assertNotIn("baseline", js)
        self.assertIn('"beforeinput"', js)
        self.assertIn("e.isTrusted", js)
        self.assertIn('"pm-draft-saved"', js)
        self.assertIn('[role="combobox"], [data-draft="none"]', js)

    def test_markers_on_the_fields(self):
        self.assertIn('id="filter-q" data-draft="none"', read("index.html"))
        for name in ("detail.js", "settings-project.js"):
            self.assertIn('new CustomEvent("pm-draft-saved", { bubbles: true })', read(name))


# ------------------------------------------------------------ Chrome

TIMING = "window.pmRefreshTiming = {pollMs: 250, retryMs: 200, idleMs: 700, safeMs: 150};"


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class ChromeCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from pmtool import server
        from tests.test_board_leftovers_3 import Browser
        made = []

        class Recorded(server.BoardServer):
            def __init__(self, *a, **k):
                super().__init__(*a, **k)
                made.append(self)

        with mock.patch.object(server, "BoardServer", Recorded):
            cls.b = Browser(cls)
        cls.srv = made[0]
        cls.b.size(1440, 900)
        cls.b.cdp.call("Page.addScriptToEvaluateOnNewDocument", source=TIMING)

    def fresh(self, path="/"):
        b = self.b
        b.open(path)
        b.wait("!!window.pmBoardRefresh")
        time.sleep(0.4)  # the first poll has seen the build
        b.js("window.__mark = 1; sessionStorage.removeItem('qa-closed')")

    def new_build(self):
        self.srv.build = "qa" + uuid.uuid4().hex[:10]

    def note_text(self):
        return self.b.js("(function () { var n = document.querySelector('.refresh-ready');"
                         " return n ? n.textContent : ''; })()")

    def wait_note(self):
        self.b.wait("!!document.querySelector('.refresh-ready')", timeout=5)

    def wait_reloaded(self, timeout=8):
        self.b.wait("window.__mark === undefined && !!window.pmBoardRefresh", timeout=timeout)
        self.b.shots.wait_rendered(self.b.cdp)

    def assert_not_reloaded(self, secs=1.5):
        time.sleep(secs)
        self.assertEqual(self.b.js("window.__mark"), 1, "the page reloaded")

    def type(self, text):
        for ch in text:
            self.b.cdp.call("Input.dispatchKeyEvent", type="keyDown", key=ch, text=ch)
            self.b.cdp.call("Input.dispatchKeyEvent", type="keyUp", key=ch)

    def backspace(self, n):
        for _ in range(n):
            for t in ("keyDown", "keyUp"):
                self.b.cdp.call("Input.dispatchKeyEvent", type=t, key="Backspace", code="Backspace",
                                windowsVirtualKeyCode=8)

    def probe_field(self):
        """A plain text field on the board, outside any dialog."""
        self.b.js("(function () { var i = document.createElement('input'); i.id = 'qa-probe';"
                  " i.setAttribute('aria-label', 'probe'); i.style.cssText = 'position:fixed;top:200px;left:400px';"
                  " document.body.append(i); })()")


class TestAutoReloadInChrome(ChromeCase):
    def test_idle_board_reloads_with_script_filled_fields(self):
        b = self.b
        self.fresh("/?q=card")
        self.probe_field()
        b.js("var p = document.getElementById('qa-probe'); p.value = 'set by a script';"
             " p.dispatchEvent(new Event('input', {bubbles: true}))")
        self.assertTrue(b.js("document.getElementById('sprint-combo').value"))
        self.assertEqual(b.js("document.getElementById('filter-q').value"), "card")
        time.sleep(0.9)
        self.assertEqual(b.js("window.pmBoardRefresh.safeReason()"), "")
        self.new_build()
        self.wait_reloaded()
        self.assertIn("q=card", b.js("location.search"))
        # Never twice: the reloaded page knows the build.
        b.js("window.__mark = 1")
        self.assert_not_reloaded(2)
        self.assertEqual(self.note_text(), "")

    def test_typed_text_shows_the_note_then_reloads_once_cleared(self):
        b = self.b
        self.fresh()
        self.probe_field()
        b.click(*b.center("#qa-probe"))
        self.type("hello")
        b.js("document.activeElement.blur()")
        self.new_build()
        self.wait_note()
        self.assertEqual(b.js("window.pmBoardRefresh.safeReason()"), "typed")
        b.shot("qa-s10a-note-typed")
        self.assert_not_reloaded()
        b.click(*b.center("#qa-probe"))
        self.backspace(5)
        b.js("document.activeElement.blur()")
        self.wait_reloaded()

    def test_menu_open_shows_the_note_then_reloads_once_closed(self):
        b = self.b
        self.fresh()
        sel = "#board .card [aria-haspopup=menu]"  # the card's move menu
        b.js("document.querySelector(%r).scrollIntoView({block: 'center'})" % sel)
        b.click(*b.center(sel))
        b.wait("window.pmBoardRefresh.safeReason() === 'menu'")
        self.new_build()
        self.wait_note()
        self.assert_not_reloaded()
        b.key("Escape")
        self.wait_reloaded()

    def test_drag_shows_the_note_then_reloads_once_dropped(self):
        b = self.b
        self.fresh()
        # A press on a card that hasn't been released (a drag starting).
        x, y = b.js("(function () { var r = document.querySelector('#board .card').getBoundingClientRect();"
                    " return [r.left + 6, r.bottom - 4]; })()")
        b.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        b.cdp.call("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button="left", clickCount=1)
        self.new_build()
        self.wait_note()
        self.assertEqual(b.js("window.pmBoardRefresh.safeReason()"), "drag")
        self.assert_not_reloaded()
        # Let go away from the card: no click, so no sheet opens.
        b.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y - 200, button="left")
        b.cdp.call("Input.dispatchMouseEvent", type="mouseReleased", x=x, y=y - 200, button="left", clickCount=1)
        # (Moving the mouse with the button down selects text: also unsafe.)
        b.js("document.activeElement && document.activeElement.blur(); getSelection().removeAllRanges()")
        try:
            self.wait_reloaded()
        except AssertionError:
            self.fail("not reloaded: " + str(b.js("window.pmBoardRefresh.safeReason()")))


if __name__ == "__main__":
    unittest.main()
