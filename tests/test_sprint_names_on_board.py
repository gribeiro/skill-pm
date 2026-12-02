"""The board shows a stored sprint name or goal without its control
characters and bidi controls (sprint-names-in-error-text-and-qa-plan).

One JS helper, ``sprintText()`` in static/sprint-label.js (as
pmtool/sprint_text.py's ``one_line()`` in the CLI; ``sprintLabel()`` uses
it), at every place that shows a sprint's name or goal. The modules a
node test loads alone keep an inline copy, checked here to be the same;
feed.js puts every sentence part through ``bare()`` (same characters,
spaces kept). The Chrome check (PM_BROWSER_TESTS=1) writes names and goals
with a right-to-left override straight into the temp database (the door
refuses them since 2026-12-01) and reads what the pages show."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import unicodedata
import unittest

from pmtool import sprint_text
from tests import board_files
from tests.test_board_leftovers_3 import BROWSER

NODE = shutil.which("node")
RLO, LRE, RLI = "‮", "‪", "⁧"
INLINE = ("sprint.js", "detail.js", "squad-state.js", "peek-content.js",
          "sprint-updates.js", "bulk-model.js", "sprint-picker.js")
IMPORTS = ("board.js", "create.js", "milestone-sprints.js", "roadmap-rows.js",
           "triage-pane.js", "triage-forms.js", "ask-view.js")


def helper_line():
    js = board_files.read("sprint-label.js")
    return re.search(r"^export function sprintText\(text\) \{\n  (return .*)$", js, re.M).group(1)


class SprintTextSources(unittest.TestCase):
    def test_inline_copies_are_the_helper(self):
        want = helper_line().replace("text", "s").replace(
            ".replace(UNSAFE,", ".replace(/%s/g," % self.unsafe())
        for name in INLINE:
            with self.subTest(module=name):
                js = board_files.read(name)
                self.assertIn("function sprintText(s) { %s }" % want, js)
                self.assertNotIn('from "/sprint-label.js"', js)

    def unsafe(self):
        js = board_files.read("sprint-label.js")
        return json.loads(re.search(r'UNSAFE_SOURCE = ("[^"]*");', js).group(1))

    def test_feed_strips_the_same_characters(self):
        js = board_files.read("feed.js")
        self.assertIn("export function bare(s) { return String(s).replace(/%s/g, \"\")"
                      % self.unsafe(), js)
        self.assertIn("document.createTextNode(bare(p))", js)
        self.assertIn("return bare(typeof p === \"string\" ? p : p.title)", js)

    def test_other_sites_import_the_helper(self):
        for name in IMPORTS:
            with self.subTest(module=name):
                self.assertRegex(board_files.read(name),
                                 r'import \{ (sprintLabel, )?sprintText \} from "/sprint-label.js";')
        self.assertRegex(board_files.read("bulk-write.js"), r"sprintText, summary, taskName\n\} from \"/bulk-model.js\"")

    def test_same_bidi_set_as_the_cli(self):
        js_set = set()
        for a, b in re.findall(r"\\u([0-9a-f]{4})(?:-\\u([0-9a-f]{4}))?", self.unsafe()):
            for c in range(int(a, 16), int(b or a, 16) + 1):
                js_set.add(chr(c))
        self.assertTrue(sprint_text.BIDI <= js_set)
        # The rest: the control characters one_line() removes (the ones
        # Python calls whitespace become a space on both sides).
        self.assertEqual(js_set - sprint_text.BIDI,
                         {chr(c) for c in range(0x100)
                          if unicodedata.category(chr(c)) == "Cc" and not chr(c).isspace()})


SAMPLES = ["Boa" + RLO + "rd polish" + LRE, "goal " + RLI + "x\n  y" + RLO + "end",
           "S\x1b[31m2\x07", "tab\there", "  Sprint 3  ", "été \U0001F469‍\U0001F4BB", "",
           "a b\u0085c\x1cd"]


@unittest.skipUnless(NODE, "node is not installed")
class SprintTextInNode(unittest.TestCase):
    def test_same_as_one_line(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        with open(os.path.join(tmp, "l.mjs"), "w", encoding="utf-8") as f:
            f.write(board_files.read("sprint-label.js"))
        with open(os.path.join(tmp, "run.mjs"), "w", encoding="utf-8") as f:
            f.write('const L = await import("./l.mjs");\nconst xs = JSON.parse(process.argv[2]);\n'
                    "console.log(JSON.stringify([xs.map(L.sprintText), xs.map(x => L.sprintLabel(x, true))]));\n")
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs"), json.dumps(SAMPLES)],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(res.returncode, 0, res.stderr)
        shown, labels = json.loads(res.stdout)
        self.assertEqual(shown, [sprint_text.one_line(x) for x in SAMPLES])
        self.assertEqual(labels[0], "sprint Board polish")
        self.assertEqual(labels[4], "Sprint 3")


# Every text node, title and aria-label holding a control character (other
# than tab and line breaks) or a bidi control.
SCAN = r"""(function () {
  var re = /[\u0000-\u0008\u000e-\u001f\u007f-\u009f؜‎‏‪-‮⁦-⁩]/;
  var out = [];
  function where(n) { return n.tagName.toLowerCase() + (n.id ? "#" + n.id : "") + "." + String(n.className || ""); }
  var w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (w.nextNode()) if (re.test(w.currentNode.data)) out.push("text in " + where(w.currentNode.parentElement));
  document.querySelectorAll("*").forEach(function (e) {
    ["title", "aria-label", "aria-description", "placeholder"].forEach(function (a) {
      var v = e.getAttribute(a); if (v && re.test(v)) out.push(a + " of " + where(e)); });
    if ((e.tagName === "INPUT" || e.tagName === "TEXTAREA") && re.test(e.value || "")) out.push("value of " + where(e));
  });
  return out;
})()"""


def _prepare(conn):
    """The demo data, a roadmap, every sprint in a milestone, then each
    sprint renamed (its tasks moved along) to a name and goal holding bidi
    controls, written with sqlite as a database from before 2026-12-01
    holds them; a feed event names one too."""
    import importlib.util
    from pmtool import db, milestones
    spec = importlib.util.spec_from_file_location(
        "board_shots_seed", os.path.join(os.path.dirname(os.path.dirname(__file__)), "scripts", "board_shots.py"))
    shots = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(shots)
    shots.seed_roadmap(conn, "demo")
    m = milestones.add_milestone(conn, "demo", "M1", goal="First release")
    with conn:
        conn.execute("UPDATE sprints SET milestone_id = ? WHERE project = 'demo'", (m["id"],))
        for s in db.list_sprints(conn, "demo"):
            new = s["name"][:3] + RLO + s["name"][3:] + LRE
            conn.execute("UPDATE sprints SET name = ?, goal = ? WHERE id = ?",
                         (new, "Goal " + RLI + (s["goal"] or "none") + RLO + " end", s["id"]))
            conn.execute("UPDATE tasks SET sprint = ? WHERE project = 'demo' AND sprint = ?",
                         (new, s["name"]))
    active = db.active_sprint(conn, "demo")
    db.log_event(conn, "demo", "sprint_start", None, {"sprint": active["name"]})


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class SprintNamesBidiInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.test_board_leftovers_4 import Browser
        cls.b = Browser(cls, n_tasks=16, prepare=_prepare)

    def shot(self, name):
        if os.environ.get("PM_SHOTS_DIR"):
            time.sleep(0.4)
            self.b.shot(name)

    def scan(self, page):
        found = self.b.js(SCAN)
        self.assertEqual(found, [], page)

    def test_pages_show_no_bidi_control(self):
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo")
        b.wait("document.getElementById('sprint-name').textContent.length > 0", timeout=10)
        self.assertEqual(b.js("document.getElementById('sprint-name').textContent"), "Board polish")
        self.assertEqual(b.js("document.getElementById('sprint-goal').textContent"),
                         "Goal: Goal Board polish work end")
        self.assertIn("Board polish (active)",
                      b.js("[...document.querySelectorAll('#sprint option')].map(o => o.textContent)"))
        # The option values keep the stored name: picking still works.
        self.assertIn("s:Boa" + RLO + "rd polish" + LRE,
                      b.js("[...document.querySelectorAll('#sprint option')].map(o => o.value)"))
        # The Activity feed's sentence for the sprint_start event.
        b.js("var t = document.getElementById('activity-toggle'); if (t && t.getAttribute('aria-expanded') !== 'true') t.click();")
        b.wait("[...document.querySelectorAll('#activity-list li')].some(li => li.textContent.indexOf('started') >= 0)",
               timeout=10)
        self.assertTrue(b.js("[...document.querySelectorAll('#activity-list li')]"
                             ".some(li => li.textContent.indexOf('Board polish started') >= 0)"))
        self.scan("/")
        self.shot("sprint-bidi-board-1440")
        # The sprint picker open (the combobox's list).
        b.js("document.getElementById('sprint-combo').focus()")
        b.cdp.call("Input.dispatchKeyEvent", type="keyDown", key="ArrowDown", code="ArrowDown",
                   windowsVirtualKeyCode=40)
        b.cdp.call("Input.dispatchKeyEvent", type="keyUp", key="ArrowDown", code="ArrowDown",
                   windowsVirtualKeyCode=40)
        time.sleep(0.4)
        self.scan("/ picker open")
        self.shot("sprint-bidi-picker-1440")
        b.js("document.activeElement.blur()")
        for page in ("/roadmap", "/settings/milestones", "/squads", "/insights"):
            with self.subTest(page=page):
                b.open(page + "?project=demo")
                time.sleep(1.5)
                self.scan(page)
                self.shot("sprint-bidi" + page.replace("/", "-") + "-1440")
        b.open("/roadmap?project=demo")
        b.wait("document.querySelectorAll('.rm-item.is-planned').length > 0", timeout=10)
        titles = b.js("[...document.querySelectorAll('.rm-item.is-planned .rm-title')].map(n => n.textContent)")
        self.assertIn("Goal Board polish work end", titles)
        self.assertIn("Open sprint Board polish on the board",
                      b.js("[...document.querySelectorAll('.goal-open')].map(n => n.getAttribute('aria-label'))"))
        b.size(390, 844, touch=True)
        b.open("/?project=demo")
        time.sleep(1.5)
        self.scan("/ at 390")
        self.assertTrue(b.js("document.documentElement.scrollWidth <= window.innerWidth"))
        self.shot("sprint-bidi-board-390")
        b.size(1440, 900)


if __name__ == "__main__":
    unittest.main()
