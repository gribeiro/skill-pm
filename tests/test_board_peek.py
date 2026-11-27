"""Card peek (board-peek, peek-follow-ups): peek.js (hold Space on a focused
card, a needs-you row, or with the mouse resting on a card), peek-pin.js (I
or the card menu's "Peek" pins it) and peek-content.js (what it shows, no
DOM).

The wiring is pinned statically; with Node installed, the content builder
runs for real. The key handling runs in headless Chrome with real key and
mouse events with PM_BROWSER_TESTS=1 (and Chrome): TestPeekInChrome and
TestPinnedPeekInChrome."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

from tests import board_files

NODE = shutil.which("node")


def own_css():
    return board_files.read("css/520-peek.css")


class TestWiring(unittest.TestCase):
    def setUp(self):
        self.js = board_files.read("peek.js")

    def test_feature_and_hooks(self):
        f = board_files.features()
        self.assertEqual(f["peek"][:2], ("peek.js", 520))
        self.assertIn("render: renderPeek", f["peek"][2])
        # The builder has no imports and no feature(): Node can load it.
        content = board_files.read("peek-content.js")
        self.assertNotIn("import ", content)
        self.assertTrue(content.startswith("// PM local board:"))
        self.assertTrue(self.js.startswith("// PM local board:"))
        # The DOM for a model lives in peek-view.js.
        self.assertIn("export function buildPeek(m, t)", board_files.read("peek-view.js"))
        self.assertIn('import { buildPeek } from "/peek-view.js";', self.js)

    def test_space_hold_and_tap(self):
        js = self.js
        self.assertIn("export var HOLD_MS = 200, HOVER_MS = 300, FETCH_MS = 150", js)
        # Capture listeners for keydown and keyup; Esc stops there.
        self.assertIn('window.addEventListener("keydown", onKeyDown, true);', js)
        self.assertIn('window.addEventListener("keyup", onKeyUp, true);', js)
        self.assertIn("e.stopImmediatePropagation(); // Esc closes the peek only", js)
        # The keydown's default is prevented (no button activation, no
        # scroll); a tap then clicks the card title, as Space did.
        self.assertIn("e.preventDefault(); // no button activation, no page scroll", js)
        self.assertIn("if (b) b.click();", js)
        # Never while typing, in a dialog, with a modifier, or on touch.
        self.assertIn("typing(e.target) || typing(document.activeElement)", js)
        self.assertIn('document.querySelector("dialog[open]")', js)
        self.assertIn("e.ctrlKey || e.metaKey || e.altKey", js)
        self.assertIn('var CAN = "(hover: hover) and (pointer: fine)", PHONE = "(max-width: 640px)";', js)

    def test_cards_rows_and_focus(self):
        js = self.js
        # Board cards (lanes, swimlane rows, the list) and needs-you rows.
        self.assertIn('n.classList.contains("card-title") && boardEl.contains(n)', js)
        self.assertIn('n.classList.contains("needs-row") && strip && strip.contains(n)', js)
        # It follows focus and never takes it.
        self.assertIn('document.addEventListener("focusin", onFocusIn);', js)
        self.assertNotIn(".focus()", js.replace("b.focus({ preventScroll: true })", ""))
        self.assertIn('pop.setAttribute("aria-hidden", "true");', js)
        self.assertIn("announce(peekSummary(modelOf(t)) + tail);", js)

    def test_one_fetch_cached_and_aborted(self):
        js = self.js
        self.assertIn('fetch("/api/comments/" + enc(t.project) + "/" + enc(t.slug)', js)
        self.assertIn("new AbortController()", js)
        self.assertIn("inflight.ctrl.abort()", js)
        self.assertIn("fetchTimer = setTimeout(load, FETCH_MS);", js)
        # Nothing to fetch for a task with no runs and no comments.
        self.assertIn("if (!(t.comment_count > 0) && rk && !rk[1]) return null;", js)

    def test_only_a_pinned_peek_holds_the_auto_reload(self):
        # stale.js holds a reload while a role="menu"/"listbox" or a
        # :popover-open is shown. A held peek is neither (it lasts as long
        # as the key); a pinned one is a manual popover, so the reload waits
        # and the Reload note shows instead.
        js = self.js
        self.assertNotIn("role", js)
        self.assertIn('pop.setAttribute("popover", "manual");', js)
        self.assertIn("pop.showPopover();", js)
        self.assertIn('pop.removeAttribute("popover");', js)
        self.assertEqual(js.count("showPopover()"), 1)
        self.assertIn(":popover-open:not(.refresh-ready)", board_files.read("stale.js"))
        self.assertIn(".peek[popover] { inset: auto; margin: 0; height: auto; }", own_css())

    def test_pin_key_and_card_menu(self):
        pin = board_files.read("peek-pin.js")
        f = board_files.features()
        self.assertEqual(f["peek-pin"][:2], ("peek-pin.js", 521))
        self.assertIn('if (e.key !== "i" && e.key !== "I") return;', pin)
        # No modifier, not while typing or in a dialog, not after G (go-keys
        # prevents its default), toggles.
        self.assertIn("e.defaultPrevented || e.isComposing || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey", pin)
        self.assertIn('document.querySelector("dialog[open]")', pin)
        self.assertIn("if (peekPinned()) { e.preventDefault(); unpinPeek(true); return; }", pin)
        # The card menu's entry, only where the peek is offered.
        self.assertIn('act: "peek", hint: "I",', pin)
        self.assertIn("when: function () { return peekOn(); },", pin)
        # A pinned peek survives the key's release and the window's blur,
        # and re-says each new card, debounced.
        js = self.js
        self.assertIn("if (h.fired || h.moved) { if (!pinned) close(); return; } // a pinned peek stays", js)
        self.assertIn("else if (moved && pinned) saySoon(", js)
        self.assertIn("PIN_SAY_MS = 400", js)

    def test_elapsed_ticks_with_the_chips(self):
        # No timer of its own: runs.js's tickRuns() moves [data-since]
        # labels everywhere in the page, the peek's included.
        view = board_files.read("peek-view.js")
        self.assertIn("t0.dataset.since = r.started;", view)
        self.assertIn('(root || document).querySelectorAll("[data-since]")', board_files.read("runs.js"))
        self.assertNotIn("setInterval", self.js + view)

    def test_css(self):
        css = own_css()
        m = re.search(r"(?m)^\.peek \{([^}]*)\}", css)
        body = m.group(1)
        for want in ("position: fixed", "pointer-events: none", "z-index: var(--z-menu)",
                     "box-shadow: var(--shadow-3)", "border-radius: var(--radius)",
                     "background: var(--card)"):
            self.assertIn(want, body)
        self.assertIn(".peek[hidden] { display: none; }", css)
        # Motion only without reduced motion.
        self.assertRegex(css, r"@media \(prefers-reduced-motion: no-preference\) \{\s*\.peek:not\(\[hidden\]\) \{ animation:")
        self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b|rgba?\(")
        self.assertIn("/* contrast: muted on card text:", css)

    def test_shortcuts_and_docs(self):
        html = board_files.served("index.html")
        self.assertIn("<dt>Hold <kbd>Space</kbd></dt><dd>Peek at the card:", html)
        self.assertIn("<dt>Hold <kbd>Space</kbd></dt><dd>Peek at the task, as on a card</dd>", html)
        self.assertIn("<dt><kbd>I</kbd></dt><dd>Pin the peek, without holding a key:", html)
        self.assertIn("<dt><kbd>I</kbd></dt><dd>Pin the peek, as on a card</dd>", html)
        with open(os.path.join(os.path.dirname(__file__), "..", "README_AGENTS.md"), encoding="utf-8") as f:
            readme = f.read()
        self.assertIn("- **Peek** (the idea of Linear's): hold `Space`", readme)
        self.assertIn("press `I` to pin it", readme)


NODE_RUN = r"""
import { duration, firstLines, lastComment, latestRun, peekModel, peekSig, peekSummary, since } from "./content.mjs";
const LABEL = { backlog: "Backlog", in_progress: "In progress", review: "Review", blocked: "Blocked", done: "Done" };
const now = Date.parse("2026-11-27T10:00:00Z");
const tasks = [
  { id: "p--a", project: "p", slug: "a", title: "Alpha", status: "in_progress", priority: "P0", owner: "worker",
    sprint: "S1", labels: ["bug", "ux"], notes: "Waiting on the API.", parent: "par", depends_on: ["b", "gone"],
    progress: { done: 1, total: 3 }, comment_count: 2,
    detail: "\n\nFirst line\n\n\n\nSecond line   \n" + Array.from({ length: 20 }, (_, i) => "row " + i).join("\n") },
  { id: "p--b", project: "p", slug: "b", title: "Beta", status: "blocked" },
  { id: "p--par", project: "p", slug: "par", title: "The parent", status: "review" },
  { id: "q--b", project: "q", slug: "b", title: "Other project", status: "done" },
  { id: "p--c", project: "p", slug: "c", title: "", status: "backlog", priority: "P2", owner: "you" }
];
const runs = [
  { run: 1, started: "2026-11-27T08:00:00Z", finished: "2026-11-27T08:30:00Z", outcome: "failed", seconds: 1800, model: "sonnet", verdict: null },
  { run: 2, started: "2026-11-27T09:48:00Z", finished: null, outcome: null, seconds: null, model: "opus", verdict: null }
];
const done = [{ run: 1, started: "x", finished: "y", outcome: "ok", seconds: 200, model: "", verdict: "approve" }];
const comments = [{ author: "you", body: "old" }, { author: "pm", body: "\n  Looks good.  \nMore here" }];
const out = {};
out.loading = peekModel(tasks[0], { tasks, statusLabel: LABEL, extra: null, now });
out.full = peekModel(tasks[0], { tasks, statusLabel: LABEL, extra: { runs, comments }, now });
out.none = peekModel(tasks[4], { tasks, statusLabel: LABEL, now });
out.failed = peekModel(tasks[4], { tasks, statusLabel: LABEL, extra: { error: true }, now });
out.summary = peekSummary(out.full);
out.summaryNone = peekSummary(out.none);
out.lines = firstLines("a\n\n\nb\n" + "x".repeat(200), 12);
out.cut = firstLines("1\n2\n3\n4", 3);
out.blankCut = firstLines("1\n\n2", 2);
out.empty = firstLines("", 12);
out.since = [since(30), since(125), since(3 * 3600 + 7 * 60 + 59), since(NaN)];
out.pinned = peekModel(tasks[4], { tasks, statusLabel: LABEL, now, pinned: true }).pinned;
out.sigPinned = peekSig(peekModel(tasks[4], { tasks, statusLabel: LABEL, now, pinned: true })) !== peekSig(out.none);
out.durations = [duration(45), duration(200), duration(3600 * 2 + 14 * 60), duration(90000), duration(null)];
out.doneRun = latestRun(done, now);
out.noRun = latestRun([], now);
out.noComment = lastComment([]);
out.unknownAuthor = lastComment([{ author: "bot", body: "hi" }]);
// The signature ignores a running run's moving time but not anything else.
const later = peekModel(tasks[0], { tasks, statusLabel: LABEL, extra: { runs, comments }, now: now + 60000 });
out.sigSameLater = peekSig(later) === peekSig(out.full);
out.sigDiffNotes = peekSig(peekModel(Object.assign({}, tasks[0], { notes: "x" }), { tasks, statusLabel: LABEL, extra: { runs, comments }, now })) !== peekSig(out.full);
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node is not installed")
class TestContentBuilder(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp)
        with open(os.path.join(tmp, "content.mjs"), "w", encoding="utf-8") as f:
            f.write(board_files.read("peek-content.js"))
        with open(os.path.join(tmp, "run.mjs"), "w", encoding="utf-8") as f:
            f.write(NODE_RUN)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")], capture_output=True, text=True, timeout=60)
        if res.returncode:
            raise AssertionError(res.stderr)
        cls.out = json.loads(res.stdout)

    def test_fields_from_the_payload(self):
        m = self.out["full"]
        self.assertEqual((m["title"], m["slug"], m["statusLabel"], m["priority"], m["owner"], m["sprint"]),
                         ("Alpha", "a", "In progress", "P0", "worker", "S1"))
        self.assertEqual(m["labels"], ["bug", "ux"])
        self.assertEqual(m["notes"], "Waiting on the API.")
        self.assertEqual(m["parent"], {"slug": "par", "title": "The parent", "statusLabel": "Review"})
        self.assertEqual(m["progress"], {"done": 1, "total": 3})
        # Dependencies in the same project only; one the page lacks says so.
        self.assertEqual(m["deps"], [{"slug": "b", "status": "blocked", "statusLabel": "Blocked"},
                                     {"slug": "gone", "status": "", "statusLabel": "not on the board"}])

    def test_detail_first_twelve_lines(self):
        d = self.out["full"]["detail"]
        self.assertEqual(len(d["lines"]), 12)
        self.assertEqual(d["lines"][:4], ["First line", "", "Second line", "row 0"])
        self.assertTrue(d["more"])
        self.assertEqual(self.out["lines"]["lines"][:3], ["a", "", "b"])
        self.assertEqual(len(self.out["lines"]["lines"][3]), 160)
        self.assertTrue(self.out["lines"]["lines"][3].endswith("…"))
        self.assertEqual(self.out["cut"], {"lines": ["1", "2", "3"], "more": True})
        self.assertEqual(self.out["blankCut"], {"lines": ["1"], "more": True})
        self.assertEqual(self.out["empty"], {"lines": [], "more": False})

    def test_latest_run_and_comment(self):
        r = self.out["full"]["run"]
        self.assertEqual(r, {"run": 2, "open": True, "state": "running", "failed": False,
                             "model": "opus", "elapsed": "12m", "verdict": "",
                             "started": "2026-11-27T09:48:00Z"})
        self.assertEqual(self.out["doneRun"]["started"], "")
        self.assertEqual(self.out["doneRun"]["state"], "finished")
        self.assertEqual(self.out["doneRun"]["elapsed"], "3m 20s")
        self.assertEqual(self.out["doneRun"]["verdict"], "approve")
        self.assertIsNone(self.out["noRun"])
        self.assertEqual(self.out["full"]["comment"], {"author": "PM", "line": "Looks good."})
        self.assertIsNone(self.out["noComment"])
        self.assertEqual(self.out["unknownAuthor"]["author"], "bot")

    def test_loading_nothing_and_failed(self):
        self.assertTrue(self.out["loading"]["loading"])
        self.assertIsNone(self.out["loading"]["run"])
        n = self.out["none"]
        self.assertFalse(n["loading"])
        self.assertEqual((n["title"], n["statusLabel"], n["parent"], n["progress"], n["deps"]),
                         ("Untitled task", "Backlog", None, None, []))
        self.assertTrue(self.out["failed"]["failed"])

    def test_durations(self):
        self.assertEqual(self.out["durations"], ["45s", "3m 20s", "2h 14m", "1d 1h", ""])
        # An open run's time is coarse, as runs.js's elapsed() that ticks it.
        self.assertEqual(self.out["since"], ["<1m", "2m", "3h 7m", ""])

    def test_pinned(self):
        self.assertTrue(self.out["pinned"])
        self.assertFalse(self.out["none"]["pinned"])
        self.assertTrue(self.out["sigPinned"])

    def test_summary(self):
        s = self.out["summary"]
        self.assertTrue(s.startswith("Alpha (a). In progress, P0, owner worker, sprint S1, labels bug, ux. "
                                     "Part of The parent. 1 of 3 sub-tasks done. "
                                     "Depends on b (Blocked), gone (not on the board). "
                                     "Notes: Waiting on the API. Detail: First line Second line row 0"), s)
        self.assertIn("Latest run 2 running, opus, for 12m. Last comment by PM: Looks good. Enter opens it.", s)
        self.assertNotIn("..", s)
        self.assertEqual(self.out["summaryNone"], "Untitled task (c). Backlog, P2, owner you. Enter opens it.")

    def test_signature(self):
        self.assertTrue(self.out["sigSameLater"])
        self.assertTrue(self.out["sigDiffNotes"])



# ------------------------------------------------------------ Chrome

from tests.test_board_leftovers_3 import BROWSER, Browser as _Browser  # noqa: E402

TARGET = {}
VK = {"ArrowDown": 40, "ArrowUp": 38, "ArrowLeft": 37, "ArrowRight": 39, "Escape": 27, "Enter": 13, "Tab": 9}

STATE = """(() => { const p = document.getElementById('card-peek'); const a = document.activeElement;
 const sheet = document.getElementById('detail');
 const r = p && !p.hidden ? p.getBoundingClientRect() : null;
 const c = a && a.closest && a.closest('.card, .needs-row');
 const cr = c ? c.getBoundingClientRect() : null;
 const overlap = r && cr ? !(r.right <= cr.left || r.left >= cr.right || r.bottom <= cr.top || r.top >= cr.bottom) : null;
 return { shown: !!r, text: r ? p.innerText : '', side: p ? p.dataset.side || '' : '',
   inView: r ? r.left >= 0 && r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight : null,
   pinned: !!(p && p.matches('[popover]:popover-open')),
   focus: a && (a.dataset.id || a.id || a.tagName), sheet: sheet.open, overlap: overlap,
   vw: document.documentElement.clientWidth, scrollW: document.documentElement.scrollWidth,
   said: (window.__said || []).slice() };})()"""

# Every non-empty text the polite announcer takes, in order.
LISTEN = """(() => { window.__said = []; const n = document.getElementById('announcer');
 new MutationObserver(() => { if (n.textContent) window.__said.push(n.textContent); })
   .observe(n, { childList: true, characterData: true, subtree: true }); return 1; })()"""


def prepare_peek(conn):
    from pmtool import comments, db, relations, runs
    tasks = db.list_tasks(conn, "demo")
    inprog = [t for t in tasks if t["status"] == "in_progress" and t.get("sprint") == "Board polish"]
    target = inprog[0]["slug"]
    TARGET["slug"] = target
    db.update_task(conn, "demo", target, notes="Waiting on the API change; then wire the chip.")
    conn.execute("UPDATE tasks SET detail=? WHERE project=? AND slug=?",
                 ("\n".join("Line %d of the detail: what to build and why." % i for i in range(1, 16)),
                  "demo", target))
    conn.commit()
    comments.add_comment(conn, "demo", target, "First comment", author="you")
    comments.add_comment(conn, "demo", target, "Looks good so far.\nSecond line here.", author="pm")
    for k in [t["slug"] for t in tasks if t["status"] == "backlog" and t.get("sprint") == "Board polish"][:3]:
        relations.set_parent(conn, "demo", k, target)
    try:
        runs.start_run(conn, "demo", target, model="opus")
    except ValueError:
        pass  # the demo data already has an open run on it


class Browser(_Browser):
    """The board_leftovers_3 page driver plus held keys, modifiers, the mouse
    and media emulation."""

    def size(self, w, h, touch=False):
        self.cdp.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=touch)
        self.cdp.call("Emulation.setTouchEmulationEnabled", enabled=touch, maxTouchPoints=5 if touch else 1)

    def media(self, **features):
        self.cdp.call("Emulation.setEmulatedMedia",
                      features=[{"name": k.replace("_", "-"), "value": v} for k, v in features.items()])

    def load(self, path="/"):
        self.open(path)
        self.wait("!!document.querySelector('#board .card')", 10)
        self.js(LISTEN)

    def raw(self, typ, k, mods=0, repeat=False):
        p = {"type": typ, "key": k, "modifiers": mods, "autoRepeat": repeat}
        if k == " ":
            p.update(code="Space", windowsVirtualKeyCode=32)
            if typ == "keyDown":
                p["text"] = " "
        elif k in VK:
            p.update(code=k, windowsVirtualKeyCode=VK[k])
            if k == "Enter" and typ == "keyDown":
                p["text"] = "\r"
            elif typ == "keyDown":
                p["type"] = "rawKeyDown"
        else:
            p.update(code="Key" + k.upper(), windowsVirtualKeyCode=ord(k.upper()))
            if typ == "keyDown" and not mods & 6:
                p["text"] = k.upper() if mods & 8 else k
            elif typ == "keyDown":
                p["type"] = "rawKeyDown"
        self.cdp.call("Input.dispatchKeyEvent", **p)

    def press(self, k, mods=0):
        self.raw("keyDown", k, mods)
        self.raw("keyUp", k, mods)

    def hold(self, ms=450):
        """Space down, auto-repeats as a real keyboard sends them, for `ms`."""
        self.raw("keyDown", " ")
        end = time.monotonic() + ms / 1000
        time.sleep(0.12)
        while time.monotonic() < end:
            self.raw("keyDown", " ", repeat=True)
            time.sleep(0.05)

    def release(self):
        self.raw("keyUp", " ")

    def mouse(self, x, y):
        self.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)

    def state(self):
        return self.js(STATE)

    def focus_card(self, slug=None):
        self.js("(() => { const c = document.querySelector('#board .card[data-slug=\"%s\"] .card-title');"
                " c.focus(); c.scrollIntoView({block: 'nearest'}); return 1; })()" % (slug or TARGET["slug"]))

    def peek_shown(self):
        return self.wait("(() => { const p = document.getElementById('card-peek'); return !!p && !p.hidden; })()")

    def peek_gone(self):
        return self.wait("(() => { const p = document.getElementById('card-peek'); return !p || p.hidden; })()")

    def close_all(self):
        self.press("Escape")
        self.js("(() => { const d = document.getElementById('detail'); if (d.open) d.close(); return 1; })()")
        self.js("window.__said = []; 1")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestPeekInChrome(unittest.TestCase):
    """Holding Space, with real key and mouse events (was the board-peek
    task's scratch driver)."""

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=40, prepare=prepare_peek)

    def setUp(self):
        self.b.size(1440, 900)
        self.b.media(prefers_color_scheme="light", prefers_reduced_motion="no-preference")
        self.b.load("/")

    def test_tap_opens_the_card_and_hold_peeks(self):
        b = self.b
        b.focus_card()
        b.raw("keyDown", " ")
        time.sleep(0.05)
        b.release()
        b.wait("document.getElementById('detail').open")
        self.assertFalse(b.state()["shown"])
        b.press("Escape")
        b.wait("!document.getElementById('detail').open")
        b.focus_card()
        b.raw("keyDown", " ")
        time.sleep(0.1)
        self.assertFalse(b.state()["shown"], "not before 200 ms")
        b.hold(500)
        b.peek_shown()
        b.wait("document.getElementById('card-peek').innerText.indexOf('Looks good so far.') >= 0")
        s = b.state()
        self.assertIs(s["overlap"], False)
        self.assertTrue(s["inView"])
        self.assertFalse(s["pinned"])
        self.assertEqual(s["focus"], "demo--" + TARGET["slug"] if "--" in s["focus"] else s["focus"])
        for want in ("Waiting on the API change", "Line 1 of the detail", "Run ", "running", "opus",
                     "PM: Looks good so far.", "0 of 3 done", "Enter to open"):
            self.assertIn(want, s["text"])
        self.assertNotIn("to close", s["text"])
        b.wait("window.__said.length === 1")
        self.assertIn("Last comment by PM: Looks good so far. Enter opens it.", b.state()["said"][0])
        b.shot("peek-1440-light")
        # The arrows move it; no new announcement while held.
        b.press("ArrowDown")
        time.sleep(0.4)
        s2 = b.state()
        self.assertTrue(s2["shown"])
        self.assertNotEqual(s2["focus"], s["focus"])
        self.assertNotEqual(s2["text"], s["text"])
        b.press("ArrowRight")
        time.sleep(0.4)
        s3 = b.state()
        self.assertTrue(s3["shown"])
        self.assertNotEqual(s3["focus"], s2["focus"])
        self.assertEqual(len(s3["said"]), 1)
        b.release()
        b.peek_gone()
        time.sleep(0.2)
        self.assertFalse(b.state()["sheet"], "letting go after a hold doesn't open the card")

    def test_escape_and_enter(self):
        b = self.b
        b.focus_card()
        b.hold(350)
        b.peek_shown()
        b.press("Escape")
        b.peek_gone()
        b.release()
        time.sleep(0.3)
        self.assertFalse(b.state()["sheet"])
        b.hold(350)
        b.peek_shown()
        b.press("Enter")
        b.wait("document.getElementById('detail').open")
        b.release()
        self.assertFalse(b.state()["shown"])

    def test_card_keys_still_work(self):
        b = self.b
        b.focus_card()
        b.press("x")
        b.wait("document.querySelectorAll('.card.bulk-selected').length === 1")
        b.press("Escape")
        b.hold(350)
        b.peek_shown()
        b.press("s")
        b.wait("!document.getElementById('quick-menu').hidden")
        self.assertFalse(b.state()["shown"], "a menu takes the focus: the peek closes")
        b.release()
        b.press("Escape")

    def test_a_render_keeps_the_node(self):
        b = self.b
        b.focus_card()
        b.hold(500)
        b.peek_shown()
        b.js("window.__n = document.getElementById('card-peek').firstChild; 1")
        b.js("import('/core.js').then(m => { m.ui.render(); m.ui.render(); return 1; })")
        time.sleep(0.3)
        self.assertTrue(b.js("document.getElementById('card-peek').firstChild === window.__n"
                             " && !document.getElementById('card-peek').hidden"))
        b.release()

    def test_fast_arrows_fetch_once(self):
        b = self.b
        b.js("window.__f = []; const of = window.fetch; window.fetch = function (u) {"
             " window.__f.push(String(u)); return of.apply(this, arguments); }; 1")
        b.focus_card()
        b.raw("keyDown", " ")
        time.sleep(0.3)
        for k in ["ArrowLeft", "ArrowDown", "ArrowRight", "ArrowRight", "ArrowDown", "ArrowUp", "ArrowLeft", "ArrowDown"]:
            b.press(k)
            time.sleep(0.03)
        time.sleep(0.6)
        self.assertTrue(b.state()["shown"])
        self.assertLessEqual(len(b.js("window.__f.filter(u => u.indexOf('/api/comments/') >= 0)")), 1)
        b.release()

    def test_mouse_resting_on_a_card(self):
        b = self.b
        b.js("document.activeElement && document.activeElement.blur(); 1")
        x, y = b.js("(() => { const r = document.querySelector('#board .card[data-slug=\"%s\"]')"
                    ".getBoundingClientRect(); return [r.left + r.width / 2, r.top + 10]; })()" % TARGET["slug"])
        b.mouse(x, y)
        time.sleep(0.45)
        b.hold(400)
        b.peek_shown()
        b.press("ArrowDown")
        time.sleep(0.4)
        s = b.state()
        self.assertTrue(s["shown"])
        self.assertTrue(b.js("document.activeElement.classList.contains('card-title')"))
        b.release()
        b.peek_gone()

    def test_list_layout_and_needs_rows(self):
        b = self.b
        b.press("b", 4 if sys.platform == "darwin" else 2)
        b.wait("document.getElementById('board').dataset.layout === 'list'")
        b.focus_card()
        b.hold(450)
        b.peek_shown()
        s = b.state()
        self.assertIs(s["overlap"], False)
        b.shot("peek-list-1440-light")
        b.release()
        b.press("b", 4 if sys.platform == "darwin" else 2)
        b.wait("document.getElementById('board').dataset.layout !== 'list'")
        if b.js("(() => { const r = document.querySelector('#needs-strip .needs-row');"
                " if (!r) return false; r.focus(); return true; })()"):
            b.hold(450)
            b.peek_shown()
            self.assertIs(b.state()["overlap"], False)
            b.release()

    def test_widths_themes_and_reduced_motion(self):
        b = self.b
        for w in (1024, 1440):
            for theme in ("light", "dark"):
                b.size(w, 900)
                b.media(prefers_color_scheme=theme, prefers_reduced_motion="no-preference")
                b.load("/")
                b.focus_card()
                b.hold(600)
                b.peek_shown()
                s = b.state()
                self.assertIs(s["overlap"], False, (w, theme))
                self.assertTrue(s["inView"], (w, theme))
                self.assertLessEqual(s["scrollW"], s["vw"])
                b.shot("peek-%d-%s" % (w, theme))
                b.release()
        b.media(prefers_reduced_motion="reduce")
        b.focus_card()
        b.hold(350)
        b.peek_shown()
        self.assertEqual(b.js("getComputedStyle(document.getElementById('card-peek')).animationName"), "none")
        b.release()

    def test_not_on_phones(self):
        b = self.b
        try:
            for theme in ("light", "dark"):
                b.size(390, 844, touch=True)
                b.media(prefers_color_scheme=theme)
                b.load("/")
                b.js("document.querySelector('.card .card-title').focus(); 1")
                b.hold(500)
                s = b.state()
                self.assertFalse(s["shown"])
                b.release()
                b.press("i")
                time.sleep(0.2)
                s = b.state()
                self.assertFalse(s["shown"], "no pinned peek either")
                self.assertLessEqual(s["scrollW"], s["vw"])
                b.shot("phone-390-" + theme)
                b.close_all()
        finally:
            b.size(1440, 900)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestPinnedPeekInChrome(unittest.TestCase):
    """I pins the peek; the card menu's Peek does too; it ticks."""

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=40, prepare=prepare_peek)

    def setUp(self):
        self.b.size(1440, 900)
        self.b.media(prefers_color_scheme="light", prefers_reduced_motion="no-preference")
        self.b.load("/")

    def test_i_pins_arrows_move_it_and_say_each_card(self):
        b = self.b
        b.focus_card()
        b.press("i")
        b.peek_shown()
        b.wait("window.__said.length === 1", 3)
        s = b.state()
        self.assertTrue(s["pinned"], "a manual popover while pinned")
        self.assertTrue(b.js("document.querySelector(':popover-open') === document.getElementById('card-peek')"))
        self.assertIn("I or Esc to close", s["text"])
        self.assertTrue(s["said"][0].endswith("Pinned: the arrow keys move it, I or Escape closes it."))
        self.assertIs(s["overlap"], False)
        self.assertTrue(s["inView"])
        self.assertEqual(b.js("document.activeElement.dataset.slug || document.activeElement.closest('.card').dataset.slug"),
                         TARGET["slug"], "focus stays on the card")
        b.shot("peek-pinned-1440-light")
        time.sleep(0.6)
        self.assertTrue(b.state()["shown"], "stays without a held key")
        # Fast arrows: it follows, and only the card it stops on is said.
        for k in ("ArrowDown", "ArrowDown", "ArrowRight"):
            b.press(k)
            time.sleep(0.05)
        s2 = b.state()
        self.assertTrue(s2["shown"])
        self.assertNotEqual(s2["focus"], s["focus"])
        b.wait("window.__said.length === 2", 3)
        time.sleep(0.8)
        s3 = b.state()
        self.assertEqual(len(s3["said"]), 2, s3["said"])
        title = b.js("document.activeElement.closest('.card').querySelector('.card-title').textContent.trim()")
        self.assertTrue(s3["said"][1].startswith(title[:20]), (title, s3["said"][1]))
        self.assertIs(s3["overlap"], False)
        b.shot("peek-pinned-moved-1440-light")
        # I again closes it.
        b.press("i")
        b.peek_gone()
        self.assertFalse(b.state()["pinned"])
        b.wait("window.__said[window.__said.length - 1] === 'Peek closed'")

    def test_escape_click_and_focus_leaving_close_it(self):
        b = self.b
        b.focus_card()
        b.press("i")
        b.peek_shown()
        b.press("Escape")
        b.peek_gone()
        self.assertEqual(b.js("document.querySelectorAll(':popover-open').length"), 0)
        # Focus leaving the cards (the search field).
        b.focus_card()
        b.press("i")
        b.peek_shown()
        b.js("document.getElementById('filter-q').focus(); 1")
        b.peek_gone()
        # A click anywhere.
        b.focus_card()
        b.press("i")
        b.peek_shown()
        b.click(5, 890)
        b.peek_gone()

    def test_space_hold_over_a_pinned_peek(self):
        b = self.b
        b.focus_card()
        b.press("i")
        b.peek_shown()
        b.hold(400)
        b.press("ArrowDown")
        time.sleep(0.3)
        b.release()
        time.sleep(0.3)
        s = b.state()
        self.assertTrue(s["shown"], "letting go of Space leaves the pin")
        self.assertTrue(s["pinned"])
        self.assertFalse(s["sheet"])
        # A tap still opens the card, which ends the pin.
        b.raw("keyDown", " ")
        time.sleep(0.05)
        b.release()
        b.wait("document.getElementById('detail').open")
        b.peek_gone()

    def test_g_then_i_still_goes_to_the_inbox(self):
        b = self.b
        b.focus_card()
        b.press("g")
        b.press("i")
        b.wait("location.pathname === '/inbox'")
        self.assertFalse(b.state()["shown"])

    def test_card_menu_peek_for_the_mouse(self):
        b = self.b
        x, y = b.center('#board .card[data-slug="%s"] .card-title' % TARGET["slug"])
        b.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        for t in ("mousePressed", "mouseReleased"):
            b.cdp.call("Input.dispatchMouseEvent", type=t, x=x, y=y, button="right", clickCount=1)
        b.wait("!document.getElementById('quick-menu').hidden")
        items = b.js("[...document.querySelectorAll('#quick-menu [role=menuitem]')]"
                     ".map(n => [n.dataset.act, n.textContent])")
        self.assertIn("peek", [i[0] for i in items])
        self.assertTrue([i[1] for i in items if i[0] == "peek"][0].endswith("PeekI"), items)
        b.shot("card-menu-peek")
        mx, my = b.js("(() => { const n = [...document.querySelectorAll('#quick-menu [role=menuitem]')]"
                      ".filter(n => n.dataset.act === 'peek')[0]; const r = n.getBoundingClientRect();"
                      " return [r.left + r.width / 2, r.top + r.height / 2]; })()")
        b.click(mx, my)
        b.peek_shown()
        s = b.state()
        self.assertTrue(s["pinned"])
        self.assertIn("I or Esc to close", s["text"])
        # A click closes it again.
        b.click(5, 890)
        b.peek_gone()

    def test_no_card_menu_peek_on_touch(self):
        b = self.b
        try:
            b.size(390, 844, touch=True)
            b.load("/")
            self.assertFalse(b.js("import('/peek.js').then(m => m.peekOn())"))
            b.js("import('/quick.js').then(m => m.openQuick && m.openQuick("
                 "document.querySelector('#board .card').dataset.id, 'card'))")
            time.sleep(0.3)
            acts = b.js("[...document.querySelectorAll('#quick-menu [data-act]')].map(n => n.dataset.act)")
            self.assertNotIn("peek", acts)
        finally:
            b.close_all()
            b.size(1440, 900)

    def test_running_time_ticks_and_stops_when_closed(self):
        b = self.b
        b.focus_card()
        b.press("i")
        b.peek_shown()
        b.wait("!!document.querySelector('#card-peek [data-since]')")
        before = b.js("document.querySelector('#card-peek [data-since]').textContent")
        # runs.js's tickRuns() (every 15 s) moves it: an hour later, as it would.
        b.js("(() => { const d = Date.now; Date.now = () => d() + 3600000; return 1; })()")
        b.js("import('/runs.js').then(m => { m.tickRuns(); return 1; })")
        after = b.js("document.querySelector('#card-peek [data-since]').textContent")
        self.assertNotEqual(before, after)
        self.assertRegex(after, r"^1h ")
        b.press("Escape")
        b.peek_gone()
        self.assertEqual(b.js("document.querySelectorAll('#card-peek [data-since]').length"), 0)


if __name__ == "__main__":
    unittest.main()
