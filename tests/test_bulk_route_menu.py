"""The selection bar's Model… and Size… menus (pmtool/static/
bulk-route-menu.js): two buttons before Clear and a menu built as the bar's
own; a pick goes to every selected task in one batch. The Chrome checks
(PM_BROWSER_TESTS=1) drive them by keyboard and check the bar's width
rules at 390, 1024 and 1440 px in light and dark."""

import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest

from pmtool import db
from tests import board_files
from tests.test_board_leftovers_4 import BROWSER, Browser

NODE = shutil.which("node")
VIEWS = ((390, 844), (1024, 768), (1440, 900))
BAR = ("(() => { const b = document.getElementById('bulk-bar'), r = b.getBoundingClientRect();"
       " const m = document.getElementById('bulk-route-menu'), k = m.getBoundingClientRect();"
       " const d = document.documentElement;"
       " return {page: d.scrollWidth - window.innerWidth, bar: b.scrollWidth - b.clientWidth,"
       " left: r.left, right: window.innerWidth - r.right,"
       " menu: m.hidden ? null : [k.left, window.innerWidth - k.right, k.top, window.innerHeight - k.bottom],"
       " buttons: [...b.querySelectorAll('.bulk-actions button')].filter(x => !x.hidden).map(x => x.textContent),"
       " small: [...b.querySelectorAll('.bulk-actions button')].filter(x => !x.hidden)"
       ".map(x => x.getBoundingClientRect()).filter(q => q.height < 24 || q.width < 24).length}; })()")


class Static(unittest.TestCase):
    def test_a_feature_of_its_own(self):
        src = board_files.read("bulk-route-menu.js")
        self.assertLessEqual(len(src.splitlines()), 400)
        self.assertIn('feature({ name: "bulk-route-menu", order: 790', src)
        self.assertNotIn("bulk-route", board_files.read("bulk-bar.js"))

    @unittest.skipUnless(NODE, "node not found")
    def test_choices_and_common_value(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        # Only the two pure helpers: cut out of the module, no DOM.
        src = board_files.read("bulk-route-menu.js")
        start = src.index("var SIZES")
        body = src[start:src.index("function tasks()")] + \
            src[src.index("export function choices"):
                src.index("// ------------------------------------------------------------ the buttons")]
        with open(os.path.join(tmp, "m.mjs"), "w") as f:
            f.write(body)
        with open(os.path.join(tmp, "run.mjs"), "w") as f:
            f.write("""import * as m from "./m.mjs";
console.log(JSON.stringify({
  model: m.choices("model", [{name: "opus"}, {name: "haiku"}]),
  size: m.choices("size", []),
  same: m.commonValue("size", [{size: "S"}, {size: "S"}]),
  differ: m.commonValue("model", [{model: "opus"}, {model: null}]),
  unset: m.commonValue("model", [{model: null}, {}])}));
""")
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")],
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["model"], [["", "Use the rules"],
                                        ["opus", "opus"], ["haiku", "haiku"]])
        self.assertEqual([v for v, _ in out["size"]], ["", "S", "M", "L"])
        self.assertEqual((out["same"], out["differ"], out["unset"]),
                         ("S", None, ""))


def _key(b, k, code=None, vk=0):
    for t in ("keyDown", "keyUp"):
        b.cdp.call("Input.dispatchKeyEvent", type=t, key=k, code=code or k,
                   windowsVirtualKeyCode=vk, text="\r" if k == "Enter" and
                   t == "keyDown" else "")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class InChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=12)

    def scheme(self, s):
        self.b.cdp.call("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": s}])

    def select_lane(self):
        b = self.b
        b.open("/")
        b.wait("!!document.querySelector('#bulk-bar .bulk-actions')")
        b.js("import('/bulk-edit.js').then(m => m.selectLane([...document.querySelectorAll('.lane')]"
             ".find(l => l.querySelectorAll('.card').length >= 2))), 1")
        b.wait("!!document.querySelector('.bulk-bar:not([hidden])')")
        b.wait("!document.querySelector('#bulk-bar [data-kind=model]').hidden", timeout=8)
        return b.js("(async () => (await import('/bulk-edit.js')).selectedIds())()")

    def test_width_rules_at_each_width_and_scheme(self):
        b = self.b
        for w, h in VIEWS:
            for s in ("light", "dark"):
                with self.subTest(width=w, scheme=s):
                    b.size(w, h, touch=w == 390)
                    self.scheme(s)
                    self.select_lane()
                    st = b.js(BAR)
                    self.assertEqual(st["buttons"], ["Move to…", "Priority…", "Owner…", "Sprint…",
                                                     "Labels…", "Model…", "Size…", "Clear"])
                    self.assertLessEqual(st["page"], 0, st)
                    self.assertLessEqual(st["bar"], 0, st)
                    self.assertGreaterEqual(min(st["left"], st["right"]), 0, st)
                    self.assertEqual(st["small"], 0, st)
                    b.shot("bulk-route-bar-%d-%s" % (w, s))
                    b.js("document.querySelector('#bulk-bar [data-kind=size]').click(), 1")
                    b.wait("!document.getElementById('bulk-route-menu').hidden")
                    time.sleep(0.2)
                    st = b.js(BAR)
                    self.assertGreaterEqual(min(st["menu"]), -1, st)
                    self.assertLessEqual(st["page"], 0, st)
                    b.shot("bulk-route-size-%d-%s" % (w, s))
                    b.key("Escape")
                    b.wait("document.getElementById('bulk-route-menu').hidden")
                    self.assertEqual(b.js("document.activeElement.dataset.kind"), "size")

    def test_pick_by_keyboard_goes_to_every_selected_task(self):
        b = self.b
        b.size(1440, 900)
        self.scheme("light")
        ids = self.select_lane()
        self.assertGreaterEqual(len(ids), 2)
        b.js("document.querySelector('#bulk-bar [data-kind=model]').focus(), 1")
        _key(b, "Enter", vk=13)
        b.wait("!document.getElementById('bulk-route-menu').hidden")
        self.assertEqual(b.js("document.getElementById('bulk-route-menu').getAttribute('aria-label')"),
                         "Model of %d tasks" % len(ids))
        labels = b.js("[...document.querySelectorAll('#bulk-route-menu [role=menuitemradio]')]"
                      ".map(x => x.textContent.replace('✓', ''))")
        self.assertEqual(labels[0], "Use the rules")
        self.assertIn("haiku", labels)
        # Focus starts on the checked "Use the rules" (no task has a model).
        self.assertEqual(b.js("document.activeElement.dataset.value"), "")
        while b.js("document.activeElement.dataset.value") != "haiku":
            _key(b, "ArrowDown", vk=40)
        _key(b, "Enter", vk=13)
        b.wait("document.getElementById('bulk-route-menu').hidden")
        self.assertEqual(b.js("document.activeElement.dataset.kind"), "model")
        slugs = [i.split("--", 1)[1] for i in ids]

        def stored(field):
            conn = db.connect(b.db_path)
            try:
                return [db.get_task(conn, "demo", s)[field] for s in slugs]
            finally:
                conn.close()
        end = time.monotonic() + 8
        while stored("model") != ["haiku"] * len(slugs) and time.monotonic() < end:
            time.sleep(0.1)
        self.assertEqual(stored("model"), ["haiku"] * len(slugs))
        # Size… with the digit key: 3 is M.
        b.wait("!!document.querySelector('.card[data-id=\"%s\"]')" % ids[0])
        b.js("document.querySelector('#bulk-bar [data-kind=size]').click(), 1")
        b.wait("!document.getElementById('bulk-route-menu').hidden")
        _key(b, "3", code="Digit3", vk=51)
        end = time.monotonic() + 8
        while stored("size") != ["M"] * len(slugs) and time.monotonic() < end:
            time.sleep(0.1)
        self.assertEqual(stored("size"), ["M"] * len(slugs))
        # Reopened after the poll: the common value is checked.
        time.sleep(2.5)
        b.js("document.querySelector('#bulk-bar [data-kind=model]').click(), 1")
        b.wait("!document.getElementById('bulk-route-menu').hidden")
        self.assertEqual(b.js("document.querySelector('#bulk-route-menu [aria-checked=true]').dataset.value"),
                         "haiku")
        b.key("Escape")


if __name__ == "__main__":
    unittest.main()
