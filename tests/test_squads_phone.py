"""The Squads list and a squad's page on a phone (squads-phone;
docs/design/squads.md sections 3.4, 9, 10 and 18 task 5): at 640 px and
under one column per row (name, state and since, sentence, goal, sprint,
meta, actions), the state's action growing to the row's free width, every
control 44 px tall on a touch screen and the element under its own
centre; the squad page's actions on their own line under the title; the
empty states; the refused commands' names reachable by a tap.

- Static: the phone rules are in the stylesheets, the refused commands
  are a button with aria-expanded.
- Chrome (PM_BROWSER_TESTS=1), one Chrome, on the store of
  tests/squads_rows_seed.py (one squad per state) plus a project with no
  squads, one whose squads are all archived and a squad whose lead had a
  command refused: no horizontal overflow at 360, 390 and 640 px, light
  and dark, in every state (Show archived on, the Stop and Archive
  confirms open, a refusal in place, the cap note), on the list and on
  the squads' pages; touch emulation as tests/test_board_leftovers_4.py.
  PM_SHOTS_DIR=<dir> keeps the screenshots. No real claude is started.
"""

import json
import time
import unittest
from unittest import mock

from pmtool import db, squad_archive, squad_messages, squads
from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_squads_list_rows import NO_OVERFLOW, ROW, _SeededChrome

read = board_files.read
LIST_CSS = "css/876-squads-list.css"
HEAD_CSS = "css/877-squad-page-head.css"
PHONE = (360, 390, 640)


class SquadsPhoneStaticTest(unittest.TestCase):
    def test_phone_rules(self):
        css = read(LIST_CSS)
        phone = css[css.index("@media (max-width: 640px)"):]
        self.assertIn(".sq-acts > .sq-act { flex: 1 1 auto; }", phone)
        head = read(HEAD_CSS)
        phone = head[head.index("@media (max-width: 640px)"):]
        self.assertIn("#crumb .sq-head-acts > .sq-act { flex: 1 1 auto; }", phone)
        for c in (css, head):
            self.assertNotRegex(c, r"#[0-9a-fA-F]{3,8}\b")
            self.assertEqual(c.count("{"), c.count("}"))

    def test_refused_commands_are_a_disclosure(self):
        js = read("squad-page-head.js")
        self.assertIn('setAttribute("aria-expanded"', js)
        self.assertIn("sq-refused", js)
        self.assertLessEqual(len(js.splitlines()), 400)


# ---------------------------------------------------------------- Chrome

DENIED = {"tool_name": "Bash", "tool_use_id": "u1", "tool_input": {"command": "rm -rf build"}}


def _extra(conn, tmp, procs, real_seed):
    """The seed, plus: project ``none`` (no squads), ``allarch`` (two
    squads, both archived) and, in ``every``, squad ``refuse`` whose lead
    had a command refused."""
    from tests import squads_rows_seed as srs
    from tests import test_squads_page_data as tpd
    real_seed(conn, tmp, procs)
    db.upsert_project(conn, "none")
    db.upsert_project(conn, "allarch")
    for n in ("alpha", "beta"):
        squads.add_squad(conn, "allarch", n, goal="Goal of " + n)
        squad_archive.archive(conn, "allarch", n, yes=True, caller=squad_messages.board_caller())
    s = srs._seeder(conn, tmp, procs)
    with mock.patch.object(tpd, "P", "every"):
        srs.squad(s, "refuse", "Refused commands")
        srs._lead(s, "refuse", 3600, exit={}, results=[tpd.result(cost=2.5, denials=[DENIED])])


# Every control of the Squads view or the squad's head that is shown:
# its height and whether it is the element under its own centre (after
# scrolling it to the middle of the screen, above the floating Ask the PM).
TARGETS = r"""(async (root) => {
  const out = [];
  const nodes = [...document.querySelectorAll(root)].filter(n => n.getClientRects().length && !n.closest('[hidden]'));
  for (const n of nodes) {
    n.scrollIntoView({block: 'center'});
    await new Promise(r => requestAnimationFrame(() => r()));
    const r = n.getBoundingClientRect();
    const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    out.push({ name: (n.getAttribute('aria-label') || n.textContent).replace(/\s+/g, ' ').trim(),
               h: Math.round(r.height), w: Math.round(r.width), hit: !!hit && (hit === n || n.contains(hit)),
               at: hit ? hit.tagName + '.' + hit.className + ' ' + (n.closest('[data-squad]') || {dataset: {}}).dataset.squad : null });
  }
  return out; })(%s)"""

# Nothing wider than the screen: the page, and each element of the view.
WIDE = r"""(() => { const W = window.innerWidth;
  return [...document.querySelectorAll('#squads-view *, #crumb *, #sq-head-panel *, #goal *')]
    .filter(n => n.getClientRects().length && n.getBoundingClientRect().right > W + 0.5)
    .map(n => n.tagName + '.' + n.className).slice(0, 5); })()"""

BUTTONS = ("#squads-view button:not(.task-link), #squads-view .sq-arch-toggle, "
           "#crumb button, #sq-head-panel button:not(.task-link)")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class SquadsPhoneChromeTest(_SeededChrome):
    @classmethod
    def setUpClass(cls):
        from tests import squads_rows_seed as srs
        real = srs.seed
        with mock.patch.object(srs, "seed", lambda c, t, p: _extra(c, t, p, real)):
            super().setUpClass()

    # ---------------------------------------------------------- helpers

    def phone(self, w, scheme="light"):
        self.b.size(w, 844, True)
        self.b.media(scheme)

    def list_page(self, project, w, scheme="light"):
        self.phone(w, scheme)
        b = self.b
        b.open("/squads?project=" + project)
        b.wait("document.getElementById('squads-summary').textContent.length > 0 || "
               "!document.getElementById('squads-empty').hidden || "
               "!!(document.getElementById('sq-arch-all') && !document.getElementById('sq-arch-all').hidden)", 15)
        if project == "demo":
            b.wait("document.querySelector('%s').dataset.state === 'waiting'" % (ROW % "design"), 10)
        time.sleep(0.3)
        return b

    def squad_page(self, name, project, w, scheme="light"):
        self.phone(w, scheme)
        b = self.b
        b.open("/squad/%s?project=%s" % (name, project))
        b.wait("!!document.getElementById('sq-head-panel') && !document.getElementById('sq-head-panel').hidden"
               " && !!document.querySelector('#crumb .sq-head-acts .sq-crumb-btn')", 15)
        if name == "design":
            b.wait("document.getElementById('sq-head-panel').dataset.state === 'waiting'", 10)
        time.sleep(0.3)
        return b

    def flat(self, tag):
        self.assertTrue(self.b.js(NO_OVERFLOW), tag)
        self.assertEqual(self.b.js(WIDE), [], tag)

    def targets(self, sel=BUTTONS, tag=""):
        got = self.b.js(TARGETS % json.dumps(sel))
        self.assertTrue(got, tag)
        for t in got:
            self.assertGreaterEqual(t["h"], 44, (tag, t))
            self.assertTrue(t["hit"], (tag, t))
        return got

    def toggle_archived(self):
        self.b.js("document.getElementById('sq-arch-toggle').click(), 1")
        time.sleep(0.4)

    # ---------------------------------------------------------- the list

    def test_1_list_every_state_no_overflow(self):
        for scheme in ("light", "dark"):
            for w in PHONE:
                for project in ("demo", "every", "none", "allarch"):
                    with self.subTest(project=project, w=w, scheme=scheme):
                        self.list_page(project, w, scheme)
                        self.flat((project, w, scheme))
                        if w == 390:
                            self.b.shot("squads-phone-%s-%d-%s" % (project, w, scheme))
                with self.subTest(project="demo, Show archived", w=w, scheme=scheme):
                    self.list_page("demo", w, scheme)
                    self.toggle_archived()
                    self.b.wait("!!document.querySelector('.sq-arch-card')", 8)
                    self.flat(("archived", w, scheme))
                    if w == 390:
                        self.b.shot("squads-phone-archived-%d-%s" % (w, scheme))
                    self.toggle_archived()
                with self.subTest(project="demo, confirms open", w=w, scheme=scheme):
                    b = self.list_page("demo", w, scheme)
                    self.click(ROW % "plugins" + " .sq-stop")
                    b.wait("!!document.querySelector('%s .sq-stop-confirm')" % (ROW % "plugins"), 5)
                    self.click(ROW % "theory" + " .sq-arch-btn")
                    b.wait("!!document.querySelector('%s .sq-arch-confirm:not([hidden])')" % (ROW % "theory"), 8)
                    self.flat(("confirms", w, scheme))
                    if w == 390:
                        self.b.shot("squads-phone-confirms-%d-%s" % (w, scheme))

    def test_2_list_targets_and_hit_testing(self):
        for project in ("demo", "every"):
            with self.subTest(project=project):
                self.list_page(project, 390)
                names = [t["name"] for t in self.targets(tag=project)]
                if project == "every":   # the cap note's Copy
                    self.assertIn("Copy the command pm squad resume turns --max-turns 800", names)
        # The confirms' buttons too, and a refusal in place.
        b = self.list_page("demo", 390)
        # Links: the name and "1 task needs you" at least 24 px (before
        # the Start below, whose toast covers the page's foot a while).
        for t in self.b.js(TARGETS % json.dumps("#squads-grid .sq-name a, #squads-grid .sq-needs")):
            self.assertGreaterEqual(t["h"], 24, t)
            self.assertTrue(t["hit"], t)
        self.click(ROW % "plugins" + " .sq-stop")
        b.wait("!!document.querySelector('%s .sq-stop-confirm')" % (ROW % "plugins"), 5)
        got = self.targets(ROW % "plugins" + " .sq-stop-confirm button", "stop confirm")
        self.assertEqual([t["name"] for t in got], ["Cancel", "Stop the lead"])
        b.key("Escape")
        self.click(ROW % "theory" + " .sq-arch-btn")
        b.wait("!!document.querySelector('%s .sq-arch-confirm:not([hidden]) .sq-arch-acts button')"
               % (ROW % "theory"), 8)
        got = self.targets(ROW % "theory" + " .sq-arch-confirm button", "archive confirm")
        self.assertEqual([t["name"] for t in got][0], "Cancel")
        b.key("Escape")
        self.click(ROW % "mobile" + " .sq-act")
        b.wait("!!document.querySelector('%s .sq-act-note.sq-bad')" % (ROW % "mobile"), 15)
        self.flat("refusal")
        self.b.shot("squads-phone-refused-390")

    def test_3_list_row_layout(self):
        b = self.list_page("demo", 390)
        got = b.js(r"""(() => { const out = {};
          for (const r of document.querySelectorAll('#squads-grid .sq-row:not(.supervisor)')) {
            const mid = s => { const b = r.querySelector(s).getBoundingClientRect(); return Math.round(b.top + b.height / 2); };
            const top = s => { const n = r.querySelector(s); return n && n.getClientRects().length ? Math.round(n.getBoundingClientRect().top) : null; };
            const acts = r.querySelector('.sq-acts'), bs = [...acts.querySelectorAll(':scope > button')];
            const ar = acts.getBoundingClientRect();
            const lines = new Set(bs.map(x => Math.round(x.getBoundingClientRect().top))).size;
            const used = bs.reduce((s, x) => s + x.getBoundingClientRect().width, 0) + 8 * (bs.length - 1);
            const act = r.querySelector('.sq-acts > .sq-act');
            out[r.dataset.squad] = { order: ['.sq-name', '.sq-state', '.sq-say', '.sq-goal', '.sq-sprint', '.sq-meta', '.sq-acts'].map(top),
              lines, fill: Math.round(ar.width - used), act: act ? Math.round(act.getBoundingClientRect().width) : 0,
              word: mid('.sq-word'), since: r.querySelector('.sq-since').textContent ? mid('.sq-since') : null };
          }
          return out; })()""")
        for name, v in got.items():
            with self.subTest(squad=name):
                order = [x for x in v["order"] if x is not None]
                self.assertEqual(order, sorted(order), (name, v))     # name, state, sentence, goal, ... actions
                if v["since"] is not None:                              # state and since on one line
                    self.assertLess(abs(v["word"] - v["since"]), 6, v)
                self.assertEqual(v["lines"], 1, v)                      # the actions on one line at 390
                if v["act"]:
                    self.assertLessEqual(v["fill"], 2, v)               # the state's action takes the free width
        self.assertGreater(got["design"]["act"], 120)

    def test_4_empty_states(self):
        b = self.list_page("none", 390)
        self.assertEqual(b.js("document.querySelector('#squads-empty h3').textContent"), "No squads yet")
        self.assertTrue(b.js("document.getElementById('squads-grid').hidden"))
        self.targets("#squads-ask", "ask")
        self.flat("none")
        self.click("#squads-ask")
        b.wait("document.getElementById('ask') && document.getElementById('ask').open", 8)
        self.assertIn("Should part of this project be a squad?",
                      b.js("document.querySelector('#ask textarea') ? document.querySelector('#ask textarea').value : ''"))
        self.b.shot("squads-phone-ask-390")
        b.key("Escape")
        b.wait("!document.getElementById('ask').open", 5)
        # All archived: the words, and Show archived within reach.
        b = self.list_page("allarch", 390)
        self.assertEqual(b.js("document.querySelector('#sq-arch-all h2').textContent"),
                         "All 2 squads in this project are archived")
        self.assertTrue(b.js("document.getElementById('squads-empty').hidden"))
        self.targets("#squads-view .sq-arch-toggle", "toggle")
        self.click("#sq-arch-toggle")
        b.wait("document.querySelectorAll('.sq-arch-card').length === 2", 8)
        self.flat("allarch shown")
        self.targets("#squads-grid .sq-arch-card button", "restore")
        self.b.shot("squads-phone-allarch-shown-390")
        self.click("#sq-arch-toggle")
        b.wait("!document.querySelector('.sq-arch-card')", 8)

    # ---------------------------------------------------------- the squad's page

    SQUADS = (("demo", "design"), ("demo", "docs"), ("demo", "mobile"), ("demo", "plugins"), ("demo", "qa"),
              ("demo", "release"), ("demo", "theory"), ("every", "broke"), ("every", "far"), ("every", "money"),
              ("every", "start"), ("every", "stopping"), ("every", "turns"), ("every", "wake"),
              ("every", "refuse"))

    def test_5_squad_pages_no_overflow(self):
        for scheme in ("light", "dark"):
            for w in PHONE:
                for project, name in self.SQUADS:
                    with self.subTest(squad=name, w=w, scheme=scheme):
                        self.squad_page(name, project, w, scheme)
                        self.flat((name, w, scheme))
                        if w == 390 and name in ("qa", "design", "plugins", "turns", "refuse"):
                            self.b.shot("squad-phone-%s-%d-%s" % (name, w, scheme))
                with self.subTest(squad="plugins, Stop confirm", w=w, scheme=scheme):
                    b = self.squad_page("plugins", "demo", w, scheme)
                    self.click("#crumb .sq-stop")
                    b.wait("!!document.querySelector('#sq-head-panel .sq-stop-confirm')", 5)
                    self.flat(("stop confirm", w, scheme))
                    self.targets("#sq-head-panel .sq-stop-confirm button", "head stop confirm")
                    b.key("Escape")
                    self.click("#crumb .sq-arch-btn")
                    b.wait("!!document.querySelector('#sq-head-panel .sq-arch-confirm:not([hidden])')", 8)
                    self.flat(("archive confirm", w, scheme))
                    if w == 390:
                        self.b.shot("squad-phone-archive-confirm-%d-%s" % (w, scheme))
            with self.subTest(squad="spike (archived)", scheme=scheme):
                self.phone(390, scheme)
                self.b.open("/squad/spike?project=demo")
                self.b.wait("document.getElementById('sq-arch-banner') && "
                            "!document.getElementById('sq-arch-banner').hidden", 15)
                time.sleep(0.3)
                self.flat("spike")

    def test_6_squad_head_layout(self):
        for project, name in (("demo", "qa"), ("demo", "design"), ("demo", "plugins"), ("demo", "theory"),
                              ("every", "turns")):
            with self.subTest(squad=name):
                b = self.squad_page(name, project, 390)
                v = b.js(r"""(() => { const c = document.getElementById('crumb'), acts = c.querySelector('.sq-head-acts');
                  const name = document.getElementById('crumb-name').getBoundingClientRect();
                  const word = document.getElementById('sq-head-word').getBoundingClientRect();
                  const ar = acts.getBoundingClientRect(), bs = [...acts.querySelectorAll(':scope > button')];
                  const used = bs.reduce((s, x) => s + x.getBoundingClientRect().width, 0) + 8 * (bs.length - 1);
                  const p = document.getElementById('sq-head-panel'), ps = getComputedStyle(p);
                  const f = p.querySelector('.sq-head-facts').getBoundingClientRect(), pr = p.getBoundingClientRect();
                  return { below: ar.top >= Math.max(name.bottom, word.bottom) - 1, word: Math.abs(word.top - name.top) < 24,
                           lines: new Set(bs.map(x => Math.round(x.getBoundingClientRect().top))).size,
                           fill: Math.round(ar.width - used), left: Math.round(ar.left), act: !!acts.querySelector('.sq-act'),
                           pad: ps.paddingLeft, facts: f.right <= pr.right + 0.5, width: Math.round(ar.width),
                           crumb: Math.round(c.getBoundingClientRect().width) }; })()""")
                self.assertTrue(v["below"], v)           # the actions on their own line
                self.assertTrue(v["word"], v)            # the badge beside the name
                self.assertEqual(v["lines"], 1, v)
                self.assertLessEqual(abs(v["width"] - v["crumb"]), 1, v)
                if v["act"]:
                    self.assertLessEqual(v["fill"], 2, v)   # the state's action grows
                self.assertEqual(v["pad"], "12px", v)
                self.assertTrue(v["facts"], v)
                self.targets("#crumb .sq-head-acts > button", name)
        # The board below is still usable: a card's Move is a target.
        self.squad_page("qa", "demo", 390)
        self.targets("#board .card button.move", "board")
        self.flat("board")

    def test_7_refused_commands_by_touch(self):
        b = self.squad_page("refuse", "every", 390)
        sel = "#sq-head-panel .sq-refused"
        self.assertEqual(b.js("document.querySelector(%s).textContent" % json.dumps(sel)), "1 command refused")
        self.assertEqual(b.js("document.querySelector(%s).getAttribute('aria-expanded')" % json.dumps(sel)), "false")
        self.targets(sel, "refused")
        b.js("document.querySelector(%s).scrollIntoView({block: 'center'}), 1" % json.dumps(sel))
        x, y = b.center(sel)
        b.cdp.call("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": x, "y": y}])
        b.cdp.call("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
        b.wait("document.querySelector(%s).getAttribute('aria-expanded') === 'true'" % json.dumps(sel), 5)
        shown = "(n => n && n.getClientRects().length ? n.textContent : null)(document.querySelector('.sq-refused-list'))"
        self.assertEqual(b.js(shown), "Refused: Bash(rm -rf build)")
        self.flat("refused open")
        b.shot("squad-phone-refused-open-390")
        # A poll keeps it open.
        self.refresh()
        time.sleep(1.0)
        self.assertEqual(b.js(shown), "Refused: Bash(rm -rf build)")
        b.js("document.querySelector(%s).focus(), 1" % json.dumps(sel))
        b.key("Enter")
        b.wait("document.querySelector(%s).getAttribute('aria-expanded') === 'false'" % json.dumps(sel), 5)
        self.assertIsNone(b.js(shown))

    def test_8_refused_commands_look_the_same_above_640(self):
        # At 1440 with a mouse the button is drawn as the span it replaced:
        # the panel's pixels are the same with the old span put back.
        self.b.size(1440, 900)
        self.b.media("light")
        b = self.b
        b.open("/squad/refuse?project=every")
        b.wait("!!document.querySelector('#sq-head-panel .sq-refused')", 15)
        time.sleep(0.5)

        def panel():
            r = b.js("(r => [r.left, r.top, r.width, r.height])(document.getElementById('sq-head-panel')"
                     ".getBoundingClientRect())")
            return b.cdp.call("Page.captureScreenshot", format="png", clip={
                "x": r[0], "y": r[1], "width": r[2], "height": r[3], "scale": 1})["data"]
        now = panel()
        b.js("(n => { const s = document.createElement('span'); s.textContent = n.textContent; s.title = n.title;"
             " n.replaceWith(s); return 1; })(document.querySelector('#sq-head-panel .sq-refused'))")
        time.sleep(0.2)
        self.assertEqual(panel(), now)


if __name__ == "__main__":
    unittest.main()
