"""The board's transcript viewer (static/transcript.js), its entry points
(static/transcript-board.js) and row builders (static/transcript-items.js).

The behaviour in a browser (a fixture file growing while the viewer is
open, auto-scroll and Jump to latest, filters, J/K/Enter/Esc, the card
button, T, the sheet section, 390/1024/1440 px in both themes) was checked
in headless Chrome; these pin the wiring and, when Node is installed, run
the row builders against a fake DOM with script and onerror payloads."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from tests import board_files

NODE = shutil.which("node")
MODULES = ("transcript.js", "transcript-board.js", "transcript-items.js")


def read(name):
    return board_files.served(name)


class TestWiring(unittest.TestCase):
    def test_features_registered(self):
        f = board_files.features()
        self.assertEqual(f["transcript"][:2], ("transcript.js", 220))
        self.assertEqual(f["transcript-board"][:2], ("transcript-board.js", 225))
        text = f["transcript-board"][2]
        for hook in ("bind: ", "onEvents: ", "render: ", "taskFetched: "):
            self.assertIn(hook, text)
        for name in MODULES:
            self.assertIn(name, board_files.MODULES)
            self.assertTrue(read(name).startswith("// PM local board: "))

    def test_no_html_sinks(self):
        # Transcript text is untrusted: no HTML parsing anywhere.
        for name in MODULES:
            code = read(name)
            for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML",
                         "document.write", "createContextualFragment",
                         "DOMParser", "eval(", "new Function"):
                with self.subTest(module=name, sink=sink):
                    self.assertNotIn(sink, code)

    def test_event_kind_and_command(self):
        board = read("transcript-board.js")
        self.assertIn('eventKind("run_transcript", { task: true,', board)
        self.assertIn('title: "View transcript"', board)
        self.assertIn('registerCommand(', board)

    def test_shortcuts_listed(self):
        html = read("index.html")
        d = html[html.index('<dialog id="shortcuts"'):]
        d = d[:d.index("</dialog>")]
        card = d[d.index("<h3>On a card"):]
        self.assertIn("<kbd>T</kbd>", card[:card.index("<h3>", 4)])
        viewer = d[d.index("<h3>Transcript viewer"):]
        for k in ("J", "K", "Enter", "Esc", "/", "Home", "End"):
            self.assertIn("<kbd>%s</kbd>" % k, viewer)
        # Every key the viewer handles is in the dialog.
        labels = {"ArrowDown": "&darr;", "ArrowUp": "&uarr;", "j": "J", "k": "K",
                  "t": "T"}
        for name in ("transcript.js", "transcript-board.js"):
            for k in set(re.findall(r'\bk(?:ey)? === "([^"]+)"', read(name))):
                with self.subTest(module=name, key=k):
                    self.assertIn("<kbd>%s</kbd>" % labels.get(k, k), d)

    def test_css(self):
        css = read("app.css")
        self.assertIn("dialog.tx-dialog {", css)
        self.assertIn("height: 100%", css[css.index("dialog.tx-dialog {"):])
        touch = css[css.index(".run-chip.tx-chip, .tx-actions button"):]
        self.assertIn("min-height: 44px", touch[:200])
        own = board_files.read("css/220-transcript.css")
        self.assertNotRegex(own, r"#[0-9a-fA-F]{3,8}\b")
        self.assertNotIn("rgb(", own)

    def test_viewer_polls_with_a_cursor_and_backs_off(self):
        code = read("transcript.js")
        self.assertIn('"&after=" + enc(cur.next)', code)
        self.assertIn("FAST = 2000, SLOW = 20000", code)
        self.assertIn("Math.min(SLOW, (cur.delay || FAST) * 1.6)", code)
        self.assertIn('"Jump to latest"', code)
        self.assertIn("WINDOW = 200", code)


# A fake DOM for transcript-items.js: elements keep text and children, and
# any HTML sink throws.
CORE = r"""
class Node {
  constructor(tag) { this.tagName = tag.toUpperCase(); this.children = []; this._text = "";
    this.dataset = {}; this.attrs = {}; this.hidden = false; this.className = ""; }
  set textContent(v) { this._text = String(v); this.children = []; }
  get textContent() { return this._text + this.children.map(function (c) { return typeof c === "string" ? c : c.textContent; }).join(""); }
  set innerHTML(v) { throw new Error("innerHTML used"); }
  insertAdjacentHTML() { throw new Error("insertAdjacentHTML used"); }
  append() { for (var i = 0; i < arguments.length; i++) this.children.push(arguments[i]); }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  all() { var out = []; this.children.forEach(function (c) { if (typeof c !== "string") { out.push(c); out = out.concat(c.all()); } }); return out; }
  querySelector(sel) {
    var m = /^\[data-act="(\w+)"\]$/.exec(sel), cls = /^\.([\w-]+)$/.exec(sel);
    return this.all().filter(function (n) {
      return m ? n.dataset.act === m[1] : cls ? (" " + n.className + " ").indexOf(" " + cls[1] + " ") >= 0 : false;
    })[0] || null;
  }
}
export function el(tag, cls, text) {
  var n = new Node(tag);
  if (cls) n.className = cls;
  if (text !== undefined && text !== null) n.textContent = String(text);
  return n;
}
"""
RUN = r"""
const T = await import("./items.mjs");
const fix = JSON.parse(process.argv[2]);
const m = T.model();
T.addItems(m, fix.items);
const out = { entries: m.entries.map(function (e) { return [e.item.kind, !!e.result, e.error]; }) };
out.tools = m.entries.filter(function (e) { return T.passes(e, { only: "tools" }); }).length;
out.errors = m.entries.filter(function (e) { return T.passes(e, { only: "errors" }); }).length;
out.search = m.entries.filter(function (e) { return T.passes(e, { q: "CHECK.sh" }); }).length;
out.rows = m.entries.map(function (e) {
  var li = T.row(e, {});
  T.toggle(li, e, true);
  return { text: li.textContent, label: li.getAttribute("aria-label"), kind: li.dataset.kind };
});
out.counts = T.countsText({ messages: 1, tool_calls: 2, errors: 0 });
out.copy = T.copyText(m.entries[1]);
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node is not installed")
class TestItemsInNode(unittest.TestCase):
    def run_items(self, items):
        with tempfile.TemporaryDirectory() as d:
            src = board_files.read("transcript-items.js").replace('"/core.js"', '"./core.mjs"')
            for name, text in (("core.mjs", CORE), ("items.mjs", src), ("run.mjs", RUN)):
                with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                    f.write(text)
            r = subprocess.run([NODE, os.path.join(d, "run.mjs"), json.dumps({"items": items})],
                               capture_output=True, text=True, timeout=30, cwd=d)
            self.assertEqual(r.returncode, 0, r.stderr)
            return json.loads(r.stdout)

    def items(self):
        base = {"ts": "2026-11-26T10:00:00Z", "size": 10, "truncated": False, "sub": False,
                "tool": None, "ref": None}
        return [
            dict(base, i=0, kind="text", role="assistant", text="Hello <script>alert(1)</script>"),
            dict(base, i=1, kind="tool_call", role="assistant", text="scripts/check.sh", ref="t1",
                 tool={"name": "Bash", "summary": "scripts/check.sh"}),
            dict(base, i=2, kind="error", role="tool", ref="t1", truncated=True, size=99999,
                 text="<img src=x onerror=alert(1)>", tool={"name": "Bash", "summary": ""}),
            dict(base, i=3, kind="final", role="assistant", text="All done"),
        ]

    def test_pairs_filters_and_renders_text_only(self):
        out = self.run_items(self.items())
        # The failed result joined its call.
        self.assertEqual(out["entries"], [["text", False, False], ["tool_call", True, True],
                                          ["final", False, False]])
        self.assertEqual((out["tools"], out["errors"], out["search"]), (1, 1, 1))
        rows = out["rows"]
        self.assertIn("Hello <script>alert(1)</script>", rows[0]["text"])
        self.assertIn("Bash · scripts/check.sh", rows[1]["text"])
        self.assertIn("Failed", rows[1]["text"])
        self.assertIn("Output (failed)", rows[1]["text"])
        self.assertIn("<img src=x onerror=alert(1)>", rows[1]["text"])
        self.assertIn("Cut to fit: 99,999 characters", rows[1]["text"])
        self.assertTrue(rows[1]["label"].startswith("Failed: Bash · scripts/check.sh"))
        self.assertIn("Final report", rows[2]["text"])
        self.assertEqual(out["counts"], "1 message · 2 tool calls · 0 errors")
        self.assertIn("Output:\n<img src=x onerror=alert(1)>", out["copy"])


if __name__ == "__main__":
    unittest.main()
