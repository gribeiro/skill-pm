"""The Roadmap's design pass (design-roadmap-requests; docs/design/pass-2.md,
section 6): whether the PM has seen each approved goal, planned goals that
read as settled, no label over the vision, no dotted meta lines, and a
dialogue whose long replies read as paragraphs and lists, with the latest
exchange in view and the next step said. Static and node checks always
run; the Chrome checks need PM_BROWSER_TESTS=1."""
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest

from tests import board_files
from tests.test_roadmap_view import PROJECT, RoadmapChrome
from tests.test_board_leftovers_4 import Browser

NODE = shutil.which("node")
read = board_files.read

OWNER_LONG = """I read the vision and the board. Here is how I would order the next sprints:

1. Phone layout polish: every view usable at 390 px.
2. Offline reading: the board opens from a cached copy.
3. Shared boards: two people on one board.

Goals 1 and 2 come from your vision; 3 is my suggestion.

For you to decide:
- Should shared boards wait until offline works?
- Is GitHub import worth a sprint now?"""


class TestStatic(unittest.TestCase):
    def test_no_dotted_meta_in_page_text(self):
        # " · " joins only document titles (pass 2, A4).
        for name in ("roadmap.js", "roadmap-rows.js", "roadmap-list.js", "roadmap-dialogue.js",
                     "roadmap-thread.js", "requests.js"):
            with self.subTest(name=name):
                lines = [ln for ln in read(name).splitlines()
                         if " · " in ln and "document.title" not in ln and not ln.lstrip().startswith("//")]
                self.assertEqual(lines, [])
        view = read("ask-view.js")
        self.assertNotIn('"#" + r.id + " · "', view)
        self.assertIn('"req-meta meta-line"', view)

    def test_no_label_over_the_vision(self):
        js = read("roadmap.js")
        self.assertNotIn('"rm-sec-title", "Vision"', js)
        self.assertIn('visionSec.setAttribute("aria-label", "Vision");', js)
        self.assertIn('"Edit the vision"', js)

    def test_planned_rows_read_settled(self):
        rows = read("roadmap-rows.js")
        self.assertIn('open.textContent = "Open on the board";', rows)
        self.assertNotIn('"Planned"), now', rows)  # no "Planned" badge

    def test_request_wait_names_stay(self):
        # squad-msg-board imports these from request-wait.js.
        js = read("request-wait.js")
        for name in ("export function span(", "export function waitTexts(", "export function waitLines(",
                     "export function isWaiting(", "export function replyText("):
            self.assertIn(name, js)

    def test_stylesheet(self):
        css = read("css/800-roadmap.css")
        self.assertEqual(css.count("{"), css.count("}"))
        for sel in (".rm-pm[data-seen=\"yes\"] .rm-pm-mark", ".rm-group:has(.rm-wait.is-alert)", ".rm-next",
                    "ul.rm-msg-list", ".rm-sr"):
            self.assertIn(sel, css)


PARSE = r"""
import { msgBody } from "./roadmap-thread.mjs";
function node(tag, cls, text) {
  var n = { tagName: tag.toUpperCase(), cls: cls || "", text: text === undefined ? "" : String(text), kids: [] };
  n.append = function () { for (var i = 0; i < arguments.length; i++) {
    var a = arguments[i]; if (typeof a === "string") n.text += a; else n.kids.push(a); } };
  Object.defineProperty(n, "lastChild", { get: function () { return n.kids[n.kids.length - 1]; } });
  return n;
}
globalThis.__el = node;
function plain(n) {
  if (n.tagName === "P") return [n.cls, n.text];
  return [n.tagName.toLowerCase() + (n.start ? ":" + n.start : ""), n.kids.map(function (k) { return k.text; })];
}
var out = {
  long: msgBody(%s).map(plain),
  plain: msgBody("One line.\nA second line.").map(plain),
  cont: msgBody("- First item\n  goes on\n- Second").map(plain),
  later: msgBody("3) Third\n4) Fourth").map(plain),
  html: msgBody("<b>not bold</b>").map(plain),
};
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node is not installed")
class TestMessageBody(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp)
        files = {
            "core.mjs": "export function el(t, c, x) { return globalThis.__el(t, c, x); }\n",
            "request-wait.mjs": "export function since() { return 'just now'; }\n",
            "meta-line.mjs": read("meta-line.js").replace('from "/core.js"', 'from "./core.mjs"'),
            "roadmap-thread.mjs": read("roadmap-thread.js").replace('from "/core.js"', 'from "./core.mjs"')
                                                         .replace('from "/request-wait.js"', 'from "./request-wait.mjs"')
                                                         .replace('from "/meta-line.js"', 'from "./meta-line.mjs"'),
            "run.mjs": PARSE % json.dumps(OWNER_LONG),
        }
        for name, text in files.items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")], cwd=tmp, capture_output=True, text=True,
                             timeout=30)
        if res.returncode:
            raise AssertionError(res.stderr)
        cls.out = json.loads(res.stdout)

    def test_paragraphs_lists_and_the_lead_in(self):
        self.assertEqual(self.out["long"], [
            ["rm-msg-p", "I read the vision and the board. Here is how I would order the next sprints:"],
            ["ol", ["Phone layout polish: every view usable at 390 px.",
                    "Offline reading: the board opens from a cached copy.",
                    "Shared boards: two people on one board."]],
            ["rm-msg-p", "Goals 1 and 2 come from your vision; 3 is my suggestion."],
            ["rm-msg-p rm-msg-lead", "For you to decide:"],
            ["ul", ["Should shared boards wait until offline works?", "Is GitHub import worth a sprint now?"]],
        ])

    def test_plain_text_stays_one_paragraph(self):
        self.assertEqual(self.out["plain"], [["rm-msg-p", "One line.\nA second line."]])
        self.assertEqual(self.out["html"], [["rm-msg-p", "<b>not bold</b>"]])

    def test_items_go_on_and_numbers_keep_their_start(self):
        self.assertEqual(self.out["cont"], [["ul", ["First item\ngoes on", "Second"]]])
        self.assertEqual(self.out["later"], [["ol:3", ["Third", "Fourth"]]])


# ------------------------------------------------------------ Chrome


def seed(conn):
    """A roadmap after two rounds: four messages (one long), two goals
    approved (one seen by the PM), one planned, two proposed."""
    from pmtool import db
    from pmtool import roadmap as rm
    p = PROJECT
    rm.set_vision(conn, p, "The board works offline and on phones.", by=rm.YOU)
    rm.say(conn, p, "Phones first, please.", by=rm.YOU)
    rm.say(conn, p, OWNER_LONG, by=rm.OWNER)
    rm.say(conn, p, "Shared boards after offline.", by=rm.YOU)
    rm.say(conn, p, "Done: shared boards moved after offline.\n\n- Shared boards is now last.", by=rm.OWNER)
    ids = [rm.add_item(conn, p, t, goal="Goal of " + t, by=rm.OWNER)["id"]
           for t in ("Phone layout polish", "Offline reading", "Faster first load", "Shared boards", "Import")]
    rm.approve(conn, p, ids[:3], by=rm.YOU)
    db.add_sprint(conn, p, "Phones", goal="Phone layout polish")
    rm.mark_planned(conn, p, ids[0], "Phones")
    rm.ack(conn, p, [ids[1]], note="Planning this after Phones.")


class TestDesignInChrome(RoadmapChrome):
    @classmethod
    def setUpClass(cls):
        cls.fake_owner()
        cls.b = Browser(cls, n_tasks=8, prepare=seed)

    def test_seen_or_not_settled_and_no_dots(self):
        b = self.load()
        seen = b.js("[...document.querySelectorAll('.rm-group[data-group=approved] .rm-pm')]"
                    ".map(n => [n.dataset.seen, n.querySelector('.rm-pm-text').textContent])")
        self.assertEqual(seen, [["yes", "Seen by the PM: Planning this after Phones."],
                                ["no", "Not seen by the PM yet"]])
        whens = b.js("[...document.querySelectorAll('.rm-group[data-group=approved] .rm-pm-when')].map(n => n.textContent)")
        self.assertEqual(len(whens), 2)
        self.assertRegex(whens[0], r"^(just now|\d.* ago)$")
        self.assertRegex(whens[1], r"^approved (just now|\d.* ago)$")
        planned = b.js("document.querySelector('.rm-group[data-group=planned] .rm-item[data-key=\"s:Phones\"]')"
                       ".innerText")
        self.assertIn("Sprint Phones", planned)
        self.assertIn("Open on the board", planned)
        self.assertNotIn("Planned", planned.replace("Phone layout polish", ""))
        self.assertEqual(b.js("document.querySelector('.rm-group[data-group=planned] .rm-item[data-key=\"s:Phones\"] .goal-open')"
                              ".getAttribute('aria-label')"), "Open sprint Phones on the board")
        self.assertEqual(b.js("[...document.querySelectorAll('#roadmap-view h3, #roadmap-view h4')]"
                              ".filter(h => h.textContent === 'Vision').length"), 0)
        self.assertEqual(b.js("document.querySelector('.rm-vision').getAttribute('aria-label')"), "Vision")
        self.assertNotIn(" · ", b.js("document.getElementById('roadmap-view').innerText"))
        b.shot("roadmap-design-1440")

    def test_latest_exchange_lists_and_the_next_step(self):
        b = self.load()
        # The latest exchange: your message and the owner's reply; two folded.
        self.assertEqual(b.js("document.querySelectorAll('#rm-dialogue .rm-msg').length"), 2)
        self.assertEqual(b.js("document.getElementById('rm-unfold').textContent"), "Show 2 earlier messages")
        self.click("#rm-unfold")
        b.wait("document.querySelectorAll('#rm-dialogue .rm-msg').length === 4")
        self.assertTrue(b.js("document.activeElement.classList.contains('rm-msg')"))
        long = "document.querySelectorAll('#rm-dialogue .rm-msg')[1]"
        self.assertEqual(b.js(long + ".querySelectorAll('ol.rm-msg-list > li').length"), 3)
        self.assertEqual(b.js(long + ".querySelector('.rm-msg-lead').textContent"), "For you to decide:")
        # A poll keeps it unfolded.
        from pmtool import roadmap as rm
        rm.say(self.conn(), PROJECT, "One more thing.", by=rm.YOU)
        b.wait("document.querySelectorAll('#rm-dialogue .rm-msg').length === 5", 10)
        # The next step: two proposed goals wait for your review.
        self.assertEqual(b.js("document.querySelector('.rm-next-text').textContent"),
                         "2 proposed goals wait for your review: approve, edit or remove each one.")
        self.click("#rm-review")
        b.wait("document.activeElement.id === 'rm-g-proposed'")
        time.sleep(0.6)
        self.assertTrue(b.js("(r => r.top >= 0 && r.top < innerHeight)(document.getElementById('rm-g-proposed')"
                             ".getBoundingClientRect())"))

    def test_phone_width(self):
        b = self.b
        for mode in ("light", "dark"):
            with self.subTest(mode=mode):
                b.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": mode}])
                self.load(390, 844)
                self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"))
                small = b.js("[...document.querySelectorAll('#rm-review, #rm-unfold, .rm-group .goal-open')]"
                             ".filter(n => n.getClientRects().length && n.getBoundingClientRect().height < 44)"
                             ".map(n => n.id || n.className)")
                self.assertEqual(small, [])


if __name__ == "__main__":
    unittest.main()
