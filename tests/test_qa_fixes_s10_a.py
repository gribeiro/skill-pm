"""Sprint 10 QA fixes, first batch (qa-fixes-s10-a).

* qa-bug-auto-refresh-idle-blocked-by-sprint-combo: stale.js counts only
  text the user typed as unsaved, never text a script put in a field (the
  Sprint combobox's label, the search from the URL, a restored draft).
* qa-bug-reload-button-inert-under-sheet: the "new version" note sits in the
  top-most modal dialog while one is open, so its Reload button works.
* qa-bug-inbox-limit-not-validated: ``pm inbox --limit`` must be at least 1,
  and the text output never says "Nothing is waiting on you." while the
  header counts waiting items.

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


class TestNoteWiring(unittest.TestCase):
    def test_note_is_a_popover_that_follows_the_top_modal(self):
        js = read("stale.js")
        self.assertIn('note.setAttribute("popover", "manual")', js)
        self.assertIn("note.showPopover()", js)
        self.assertIn('d.matches(":modal")', js)
        self.assertIn('attributeFilter: ["open"]', js)
        self.assertIn("host.appendChild(note)", js)
        self.assertNotIn("document.body.appendChild(note)", js)
        # Its own popover is not an open menu.
        self.assertIn(":popover-open:not(.refresh-ready)", js)
        self.assertIn("Reloading now loses the text you typed.", js)

    def test_popover_centring_is_reset(self):
        css = read("css/240-board-auto-refresh.css")
        self.assertRegex(css, r"\.refresh-ready \{[^}]*inset: auto; margin: 0;[^}]*left: var\(--space-4\)")

    def test_drafts_kept_in_storage_are_marked(self):
        self.assertIn('box.dataset.draft = "kept"', read("comments.js"))
        self.assertIn('text.dataset.draft = "kept"', read("ask.js"))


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
        self.assertIn("Reloading now loses the text you typed.", self.note_text())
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


OPENERS = {
    "detail": "import('/state.js').then(s => import('/detail.js').then(m => m.openDetail(s.state.tasks[0].id)))",
    "cmdk": "import('/cmdk.js').then(m => m.openCmdk())",
    "create": "import('/create.js').then(m => m.openCreate())",
    "ask": "import('/ask.js').then(m => m.openAsk())",
    "shortcuts": "import('/keys.js').then(m => m.showHelp())",
    "transcript": "import('/state.js').then(s => import('/transcript.js').then(m => m.openTranscript(s.state.tasks[0])))",
}

HIT = """(function () { var b = document.querySelector('.refresh-ready button'), r = b.getBoundingClientRect();
  return document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2) === b; })()"""


class TestReloadButtonOverModals(ChromeCase):
    def open_modal(self, name):
        b = self.b
        b.js(OPENERS[name])
        b.wait("(function () { var d = document.getElementById(%r); return d && d.open; })()" % name)
        b.js("document.getElementById(%r).addEventListener('close', function () {"
             " sessionStorage.setItem('qa-closed', '1'); })" % name)
        time.sleep(0.2)

    def check_modal(self, name, keyboard=False):
        b = self.b
        self.fresh()
        self.open_modal(name)
        focus = b.js("document.activeElement && (document.activeElement.id || document.activeElement.className)")
        self.new_build()
        self.wait_note()
        self.assertEqual(b.js("document.querySelector('.refresh-ready').parentNode.id"), name)
        self.assertTrue(b.js("document.querySelector('.refresh-ready').matches(':popover-open')"))
        self.assertTrue(b.js(HIT), "the Reload button is covered")
        self.assertEqual(b.js("document.activeElement && (document.activeElement.id || document.activeElement.className)"),
                         focus, "the note took the focus")
        b.shot("qa-s10a-note-over-" + name)
        self.assert_not_reloaded(0.8)
        if keyboard:
            for _ in range(80):
                b.key("Tab")
                if b.js("document.activeElement === document.querySelector('.refresh-ready button')"):
                    break
            else:
                self.fail("Tab never reaches the Reload button in " + name)
            b.key("Enter")
        else:
            b.click(*b.center(".refresh-ready button"))
        self.wait_reloaded()
        self.assertIsNone(b.js("sessionStorage.getItem('qa-closed')"), "the click closed the dialog first")

    def test_detail_sheet(self):
        self.check_modal("detail")

    def test_detail_sheet_by_keyboard(self):
        self.check_modal("detail", keyboard=True)

    def test_command_menu(self):
        self.check_modal("cmdk")

    def test_new_task(self):
        self.check_modal("create")

    def test_new_task_by_keyboard(self):
        self.check_modal("create", keyboard=True)

    def test_ask_box(self):
        self.check_modal("ask")

    def test_shortcuts(self):
        self.check_modal("shortcuts", keyboard=True)

    def test_transcript_viewer(self):
        self.check_modal("transcript")

    def test_phone_width_light(self):
        b = self.b
        b.size(390, 844)
        b.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": "light"}])
        try:
            self.fresh()
            self.open_modal("detail")
            self.new_build()
            self.wait_note()
            self.assertTrue(b.js(HIT))
            r = b.js("(function () { var r = document.querySelector('.refresh-ready').getBoundingClientRect();"
                     " return [r.left, r.right, r.height]; })()")
            self.assertGreaterEqual(r[0], 0)
            self.assertLessEqual(r[1], 390)
            b.shot("qa-s10a-note-over-detail-390-light")
            b.click(*b.center(".refresh-ready button"))
            self.wait_reloaded()
        finally:
            b.size(1440, 900)
            b.cdp.call("Emulation.setEmulatedMedia", features=[])

    def test_note_follows_dialogs_and_warns_about_typed_text(self):
        b = self.b
        self.fresh()
        self.probe_field()
        b.click(*b.center("#qa-probe"))
        self.type("x")
        b.js("document.activeElement.blur()")
        self.new_build()
        self.wait_note()
        self.assertEqual(b.js("document.querySelector('.refresh-ready').parentNode.tagName"), "BODY")
        b.js("document.getElementById('qa-probe').remove()")
        self.open_modal("detail")
        b.wait("document.querySelector('.refresh-ready').parentNode.id === 'detail'")
        self.assertTrue(b.js(HIT))
        self.assertNotIn("loses", self.note_text())
        # Unsaved notes in the sheet: the note says what a reload loses.
        b.click(*b.center("#detail-notes"))
        self.type(" more")
        b.wait("document.querySelector('.refresh-ready').textContent.indexOf('loses the text you typed') !== -1")
        b.shot("qa-s10a-note-sheet-typed")
        # A comment draft is kept across a reload: no warning for it.
        self.backspace(5)
        b.js("document.getElementById('comment-new').scrollIntoView()")
        b.click(*b.center("#comment-new"))
        self.type("a comment draft")
        time.sleep(0.4)
        self.assertNotIn("loses", self.note_text())
        b.key("Escape")
        b.wait("!document.getElementById('detail').open")
        b.wait("document.querySelector('.refresh-ready') === null || "
               "document.querySelector('.refresh-ready').parentNode.tagName === 'BODY' || window.__mark === undefined")
        self.wait_reloaded()
        b.js("import('/state.js').then(s => import('/detail.js').then(m => m.openDetail(s.state.tasks[0].id)))")
        b.wait("document.getElementById('comment-new').value === 'a comment draft'")


# ------------------------------------------------------------ pm inbox

from tests.test_cli import CLITestCase  # noqa: E402


class TestInboxLimitAndWaitingLine(CLITestCase):
    A = ("-p", "demo")

    def setUp(self):
        super().setUp()
        for slug in ("r1", "r2"):
            self.ok(*self.A, "task", "add", slug, slug.upper())
            self.ok(*self.A, "task", "move", slug, "review", "--owner", "you")

    def fail_with(self, *argv):
        rc, out, err = self.run_pm(*argv)
        self.assertEqual(rc, 2, out + err)
        self.assertEqual(err, "pm: error: --limit must be at least 1\n")
        return out

    def test_limit_must_be_at_least_one(self):
        for n in ("0", "-1"):
            self.assertEqual(self.fail_with(*self.A, "inbox", "--limit", n), "")
            out = self.fail_with("--json", *self.A, "inbox", "--limit", n)
            self.assertEqual(json.loads(out), {"error": "--limit must be at least 1"})
        d = self.j(*self.A, "inbox", "--limit", "1")
        self.assertEqual(([i["key"] for i in d["items"]], d["more"]), (["task:r2"], True))

    def test_more_than_the_limit_says_so(self):
        out = self.ok(*self.A, "inbox", "--limit", "1")
        self.assertIn("Waiting on you (2):", out)
        self.assertIn("More items than shown: raise --limit (now 1).", out)
        self.assertNotIn("More items", self.ok(*self.A, "inbox"))

    def test_waiting_line_agrees_with_the_header(self):
        out = self.ok(*self.A, "inbox")
        self.assertIn("2 waiting on you, 2 unread", out)
        self.assertNotIn("Nothing is waiting", out)
        self.ok(*self.A, "inbox", "read", "task:r1")
        out = self.ok(*self.A, "inbox", "--unread")
        self.assertIn("2 waiting on you, 1 unread", out)
        self.assertIn("Waiting on you (1 unread):", out)
        self.ok(*self.A, "inbox", "read", "task:r2")
        out = self.ok(*self.A, "inbox", "--unread")
        self.assertIn("2 waiting on you, 0 unread", out)
        self.assertIn("2 items wait on you, already read: run pm inbox without --unread to see them.", out)
        self.assertNotIn("Nothing is waiting", out)
        # Snoozed away: nothing waits, and the header says 0.
        for slug in ("r1", "r2"):
            self.ok(*self.A, "inbox", "snooze", "task:" + slug, "--until-change")
        out = self.ok(*self.A, "inbox")
        self.assertIn("0 waiting on you, 0 unread, 2 snoozed", out)
        self.assertIn("Nothing is waiting on you.", out)
        out = self.ok(*self.A, "inbox", "--snoozed")
        self.assertNotIn("Nothing is waiting", out)
        self.assertNotIn("already read", out)


if __name__ == "__main__":
    unittest.main()
