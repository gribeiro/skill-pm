"""Card peek (board-peek): peek.js (hold Space on a focused card, a needs-you
row, or with the mouse resting on a card) and peek-content.js (what it
shows, no DOM).

The wiring is pinned statically; with Node installed, the content builder
runs for real. The key handling was checked in headless Chrome with real
key events (see the task's report); that check starts Chrome, so it is not
part of the suite."""
import json
import os
import re
import shutil
import subprocess
import tempfile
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
        self.assertIn("announce(peekSummary(modelOf(t)));", js)

    def test_one_fetch_cached_and_aborted(self):
        js = self.js
        self.assertIn('fetch("/api/comments/" + enc(t.project) + "/" + enc(t.slug)', js)
        self.assertIn("new AbortController()", js)
        self.assertIn("inflight.ctrl.abort()", js)
        self.assertIn("fetchTimer = setTimeout(load, FETCH_MS);", js)
        # Nothing to fetch for a task with no runs and no comments.
        self.assertIn("if (!(t.comment_count > 0) && rk && !rk[1]) return null;", js)

    def test_not_a_menu_for_the_auto_reload(self):
        # stale.js holds a reload while a role="menu"/"listbox" or a
        # :popover-open is shown; the peek is neither, so it doesn't.
        js = self.js
        self.assertNotIn("role", js)
        self.assertNotIn("popover", js.replace("the popover", ""))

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
        with open(os.path.join(os.path.dirname(__file__), "..", "README.md"), encoding="utf-8") as f:
            self.assertIn("- **Peek** (the idea of Linear's): hold `Space`", f.read())


NODE_RUN = r"""
import { duration, firstLines, lastComment, latestRun, peekModel, peekSig, peekSummary } from "./content.mjs";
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
                             "model": "opus", "elapsed": "12m", "verdict": ""})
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


if __name__ == "__main__":
    unittest.main()
