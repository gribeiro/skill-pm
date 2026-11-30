"""The Roadmap page says whether the PM saw the run order you changed
(roadmap-shows-pm-saw-order; static/roadmap-pm-order.js, docs/roadmap.md
section 16, "On the board"): "The PM hasn't seen the new order yet (since
...)" with the request wait lines in the order's words, then "The PM saw
the new order at ...: <note>" once the PM ran pm roadmap ack --order,
without a reload; a later move makes it wait again. The note is the PM's
text: set as text. The Activity sentence of that ack names the order, not
a goal.

Static and wording checks always run (the wording ones need node); the
Chrome checks need PM_BROWSER_TESTS=1 (and Chrome) and drive the page with
real mouse and key events; PM_SHOTS_DIR=<dir> keeps their screenshots."""
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest import mock

from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser
from tests.test_roadmap_move_board import PROJECT, seed

read = board_files.read
NODE = shutil.which("node")
MODULE = "roadmap-pm-order.js"
CSS = "css/809-roadmap-pm-order.css"


class TestStatic(unittest.TestCase):
    def test_module_is_served_small_and_hooked(self):
        self.assertIn(MODULE, board_files.MODULES)
        js = read(MODULE)
        self.assertTrue(js.startswith("// PM local board: "))
        self.assertLessEqual(len(js.splitlines()), 400)
        self.assertIn("roadmap-pm-order", board_files.features())
        self.assertIn("paintPmOrder(heads.planned, d);", read("roadmap-list.js"))

    def test_the_note_is_text(self):
        """The note is the PM's text: never parsed as markup."""
        js = read(MODULE)
        for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "DOMParser"):
            self.assertNotIn(bad, js)

    def test_words(self):
        js = read(MODULE)
        for text in ('"The PM hasn\'t seen the new order yet"', '"The PM saw the new order"',
                     '"No PM session has checked since you changed the order"',
                     '"No PM session is running, so nobody will see the new order until you start one: "'):
            self.assertIn(text, js)
        # The wait lines take the order's words (request-wait.js).
        self.assertIn("w = r.words || words(r.goals)", read("request-wait.js"))

    def test_stylesheet_tokens_only(self):
        from pmtool import board_assets
        self.assertIn("/" + CSS, board_assets.stylesheets())
        css = read(CSS)
        self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b")
        self.assertNotRegex(css, r"rgba?\(|hsla?\(")
        self.assertNotRegex(css, r"font-size:\s*\d")
        self.assertNotRegex(css, r"border-radius:\s*\d")
        self.assertEqual(css.count("{"), css.count("}"))

    def test_feed_sentence_names_the_order(self):
        js = read("roadmap-feed.js")
        self.assertIn('if (d.action === "ack" && d.order) return [who(d.by) + " saw the roadmap\'s new order"', js)

    def test_changelog(self):
        from tests.changelog_entry import entry
        text = entry("roadmap-shows-pm-saw-order")
        self.assertIn("Roadmap", text)
        self.assertIn("--out-of-order", text)


RUN = r"""
import { orderWords, clock } from "./roadmap-pm-order.mjs";
import { waitTexts } from "./request-wait.mjs";
import { feedSentence } from "./feed.mjs";
var now = Date.parse("2026-11-29T21:43:00"), m = 60000;
function at(min) { return new Date(now - min * m).toISOString(); }
var waiting = { state: "waiting", pm_waiting: { since: at(12) }, pm_ack: null, next_sprint: "Sprint 25" };
var ack = { at: at(3), note: "Sprint 25 starts after Sprint 20 <b>now</b>", next_sprint: "Sprint 25" };
var seen = { state: "seen", pm_waiting: null, pm_ack: ack, next_sprint: "Sprint 25" };
var sprints = [{ name: "Sprint 20", status: "active" }, { name: "Sprint 25", status: "planned" }];
var r = { pm_heard: "waiting", pm_waiting: { since: at(12) }, words: null };
var WORDS = await import("./roadmap-pm-order.mjs").then(function (mod) { return mod.WORDS_FOR_TESTS; });
function lines(extra) { return waitTexts(Object.assign({}, r, { words: WORDS }, extra), now); }
console.log(JSON.stringify({
  waiting: orderWords(waiting, sprints, now),
  seen: orderWords(seen, sprints, now),
  bare: orderWords({ state: "seen", pm_ack: { at: at(3), note: "", next_sprint: null } }, sprints, now),
  closed: orderWords(seen, [{ name: "Sprint 25", status: "closed" }], now),
  unchanged: orderWords({ state: "unchanged", pm_waiting: null, pm_ack: null }, sprints, now),
  none: orderWords(null, sprints, now),
  other_day: clock(new Date(now - 2 * 24 * 60 * m).toISOString(), now),
  gone: lines({ pm_session: { state: "gone", why: "none", last_seen: null } }),
  not_yet: lines({ pm_checked: at(30), pm_session: { state: "waiting", last_seen: at(40) } }),
  checked: lines({ pm_checked: at(2), pm_session: { state: "running", last_seen: at(2) } }),
  feed: feedSentence({ action: "ack", order: true, by: "pm", title: "Teams", note: "Sprint 25 starts next" }),
  feed_goal: feedSentence({ action: "ack", by: "pm", title: "Teams", note: "Planning it" })
}));
"""


@unittest.skipUnless(NODE, "node is not installed")
class Wordings(unittest.TestCase):
    """The words, from the modules themselves (node, with stub imports)."""

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp)
        core = ("export var state = { sprints: [] };\nexport function el() {}\nexport function api() {}\n"
                "export function enc(s) { return s; }\nexport function feature() {}\n"
                "export var sentences = {};\n"
                "export function eventKind(k, o) { sentences[k] = o.sentence; }\n")

        def local(name):
            return (read(name).replace('from "/core.js"', 'from "./core.mjs"')
                    .replace('from "/keys.js"', 'from "./keys.mjs"')
                    .replace('from "/request-wait.js"', 'from "./request-wait.mjs"'))

        mod = local(MODULE) + "\nexport var WORDS_FOR_TESTS = WORDS;\n"
        files = {"core.mjs": core, "keys.mjs": "export function announce() {}\n",
                 "request-wait.mjs": local("request-wait.js"), "roadmap-pm-order.mjs": mod,
                 "roadmap-feed.mjs": local("roadmap-feed.js"),
                 "feed.mjs": 'import "./roadmap-feed.mjs";\nimport { sentences } from "./core.mjs";\n'
                             'export function feedSentence(d) { return sentences.roadmap_item(d)[0]; }\n',
                 "run.mjs": RUN}
        for name, text in files.items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")], cwd=tmp, capture_output=True, text=True,
                             timeout=30, env=dict(os.environ, TZ="Europe/Lisbon", LANG="en_GB.UTF-8", LC_ALL="en_GB.UTF-8"))
        if res.returncode:
            raise AssertionError(res.stderr)
        cls.out = json.loads(res.stdout)

    def test_waiting(self):
        w = self.out["waiting"]
        self.assertEqual(w["seen"], "no")
        self.assertRegex(w["text"], r"^The PM hasn't seen the new order yet \(since 21:31\)$")

    def test_seen_with_the_note_as_written(self):
        w = self.out["seen"]
        self.assertEqual(w["seen"], "yes")
        self.assertRegex(w["text"], r"^The PM saw the new order at 21:40: Sprint 25 starts after Sprint 20 <b>now</b>$")
        self.assertEqual(self.out["bare"]["text"], "The PM saw the new order at 21:40")

    def test_nothing_to_say(self):
        self.assertIsNone(self.out["closed"])     # the sprint it named has closed
        self.assertIsNone(self.out["unchanged"])  # moves it never saw were undone
        self.assertIsNone(self.out["none"])       # no move changed the order
        self.assertRegex(self.out["other_day"], r"^27 Nov, 21:43$")

    def test_wait_lines_in_the_orders_words(self):
        o = self.out
        self.assertEqual(o["gone"], {
            "wait": "Waiting for the PM for 12 min", "check": "",
            "note": "No PM session is running, so nobody will see the new order until you start one: "
                    "run /pm in your agent in this project", "alert": True})
        self.assertEqual(o["not_yet"]["check"], "No PM session has checked since you changed the order")
        self.assertEqual(o["not_yet"]["note"],
                         "A PM session is running and waiting for requests: it sees the new order within a minute")
        self.assertEqual(o["checked"]["check"], "The PM last checked 2 min ago")

    def test_feed(self):
        self.assertEqual(self.out["feed"], "The PM saw the roadmap's new order: Sprint 25 starts next")
        self.assertEqual(self.out["feed_goal"], "The PM saw the roadmap goal “Teams”: Planning it")


# ------------------------------------------------------------ Chrome

@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class PmOrderChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from pmtool import hosts
        p = mock.patch.dict(os.environ, {hosts.ENABLE_ENV: "1"})  # the PM's presence is known
        p.start()
        cls.addClassCleanup(p.stop)
        cls.b = Browser(cls, n_tasks=4, prepare=seed)

    def conn(self):
        from pmtool import db
        c = db.connect(self.b.db_path)
        self.addCleanup(c.close)
        return c

    def item(self, title):
        from pmtool import roadmap as rm
        return [i for i in rm.view(self.conn(), PROJECT)["items"] if i["title"] == title][0]

    def sel(self, title, inner=""):
        return '.rm-item[data-id="%d"] %s' % (self.item(title)["id"], inner)

    def load(self, w=1440, h=900, touch=False, mode="light"):
        b = self.b
        b.size(w, h, touch=touch)
        b.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": mode}])
        b.open("/roadmap?project=" + PROJECT, rendered=False)
        b.wait("document.querySelectorAll('.rm-group[data-group=planned] .rm-item').length === 8", 30)
        return b

    def drag(self, grip_sel, target_sel):
        b = self.b
        b.js("document.querySelector(%s).scrollIntoView({block: 'center'}), 1" % json.dumps(grip_sel))
        x, y = b.center(grip_sel)
        ty = b.js("document.querySelector(%s).getBoundingClientRect().top" % json.dumps(target_sel)) + 4
        b.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        b.cdp.call("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button="left", clickCount=1)
        for i in range(1, 9):
            b.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y + (ty - y) * i / 8, button="left",
                       buttons=1)
        b.cdp.call("Input.dispatchMouseEvent", type="mouseReleased", x=x, y=ty, button="left", clickCount=1)

    def text(self):
        return self.b.js("(() => { const n = document.querySelector('.rm-group[data-group=planned] .rm-pm-order');"
                         " return n ? n.innerText : ''; })()")

    def until(self, fn, timeout=20):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            v = fn()
            if v:
                return v
            time.sleep(0.1)
        self.fail("timed out")

    def ack(self, note):
        from pmtool import roadmap_order_pm as rop
        _, wrote = rop.ack(self.conn(), PROJECT, note=note, by="pm")
        self.assertTrue(wrote)

    def test_waiting_seen_then_waiting_again(self):
        b = self.load()
        self.assertEqual(self.text(), "")  # nothing moved yet: nothing said
        # Offline board (Sprint 27) dragged above Teams (Sprint 26).
        self.drag(self.sel("Offline board", ".rm-grip"), self.sel("Teams", ".rm-card"))
        self.until(lambda: "The PM hasn't seen the new order yet (since " in self.text())
        # No PM session holds the role: the alert says nobody will see it.
        self.until(lambda: "No PM session is running, so nobody will see the new order" in self.text())
        self.assertEqual(b.js("document.querySelector('.rm-pm-order .rm-pm').dataset.seen"), "no")
        # Above the list, in the group you drag in.
        self.assertTrue(b.js("(() => { const g = document.querySelector('.rm-group[data-group=planned]');"
                             " const box = g.querySelector('.rm-pm-order'), list = g.querySelector('.rm-list');"
                             " return !!(box.compareDocumentPosition(list) & Node.DOCUMENT_POSITION_FOLLOWING); })()"))
        b.shot("pm-order-waiting-1440-light")
        # The PM acknowledges; the page follows without a reload.
        b.js("window.__same = 1")
        self.ack("Sprint 27 starts after Sprint 20 <img src=x onerror=alert(1)>")
        self.until(lambda: "The PM saw the new order at " in self.text())
        t = self.text()
        self.assertIn(": Sprint 27 starts after Sprint 20 <img src=x onerror=alert(1)>", t)
        self.assertFalse(b.js("!!document.querySelector('.rm-pm-order img')"))
        self.assertEqual(b.js("window.__same"), 1)
        self.assertNotIn("No PM session", t)
        b.wait("document.getElementById('announcer').textContent.indexOf('The PM saw the new order') === 0", 10)
        b.js("document.querySelector('.rm-pm-order').scrollIntoView({block: 'center'}), 1")
        b.shot("pm-order-seen-1440-light")
        # A later move: it waits again.
        self.drag(self.sel("Teams", ".rm-grip"), self.sel("Offline board", ".rm-card"))
        self.until(lambda: "The PM hasn't seen the new order yet" in self.text())

    def test_widths_light_and_dark(self):
        b = self.load()
        from pmtool import roadmap_order as ro
        # A move of yours (in the store, as the board's route does): the
        # new order waits on the PM, whatever ran before in this class.
        ro.move(self.conn(), PROJECT, self.item("Insights v2")["id"], by_step=-1)
        for w, h, touch in ((1440, 900, False), (1024, 800, False), (390, 844, True)):
            for mode in ("light", "dark"):
                with self.subTest(w=w, mode=mode):
                    self.load(w, h, touch=touch, mode=mode)
                    self.until(lambda: "The PM hasn't seen the new order yet" in self.text())
                    self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"))
                    b.js("document.querySelector('.rm-pm-order').scrollIntoView({block: 'center'}), 1")
                    b.shot("pm-order-waiting-%d-%s" % (w, mode))
        self.ack("Sprint 23 starts after Sprint 20")
        for mode in ("light", "dark"):
            self.load(390, 844, touch=True, mode=mode)
            self.until(lambda: "The PM saw the new order at " in self.text())
            self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"))
            b.js("document.querySelector('.rm-pm-order').scrollIntoView({block: 'center'}), 1")
            b.shot("pm-order-seen-390-%s" % mode)


if __name__ == "__main__":
    unittest.main()
