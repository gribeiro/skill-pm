"""New squad on the Squads page, in Chrome (squad-types-board; see
tests/test_squad_new.py for the rest). Runs with PM_BROWSER_TESTS=1.

In a temp store and pm home: project ``newsq`` with no squads, a type of
yours (``grant``) you accepted, one (``draft``) you didn't. With real
mouse and key events: a squad of each built-in type and one of ``grant``
is created; each row appears without a reload and takes the focus; each
squad's page shows its type and, opened, its Done when. Then the
refusals under their field, typed text kept through polls, the command
menu entry, and the dialog at 1440, 1024 and 390 px in both themes (no
overflow; 44 px targets on a phone). PM_SHOTS_DIR=<dir> keeps the
screenshots. No real claude is started (PM_CLAUDE_BIN points nowhere).
"""

import json
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

from pmtool import db, squad_grants, squad_types, squads
from tests import repo_template
from tests.test_board_leftovers_3 import BROWSER
from tests.test_squads_list_rows import NO_OVERFLOW, Page, serve
from tests.test_squad_new import GRANT, user_type

ROW = '#squads-grid .squad-card[data-squad="%s"]'
DIALOG = r"""(() => { const d = document.getElementById('sq-new');
  const val = id => { const n = document.getElementById(id); return n ? n.value : null; };
  const err = id => { const n = document.getElementById(id); return n && !n.hidden ? n.textContent : null; };
  return { open: !!d && d.open, name: val('sq-new-name'), goal: val('sq-new-goal'), scope: val('sq-new-scope'),
    types: d ? [...d.querySelectorAll('.sq-new-list input[type=radio]')].map(r => r.value) : [],
    picked: d && d.querySelector('.sq-new-list input:checked') ? d.querySelector('.sq-new-list input:checked').value : null,
    lines: d ? Object.fromEntries([...d.querySelectorAll('.sq-new-type')].map(l => [l.querySelector('input').value,
      document.getElementById(l.querySelector('input').getAttribute('aria-describedby')).textContent])) : {},
    waiting: d ? d.querySelector('.sq-new-waiting').textContent : null,
    errs: { name: err('sq-new-name-err'), goal: err('sq-new-goal-err'), scope: err('sq-new-scope-err'),
            type: err('sq-new-type-err'), form: err('sq-new-err') },
    invalid: d ? [...d.querySelectorAll('[aria-invalid=true]')].map(n => n.id) : [],
    focus: document.activeElement && (document.activeElement.id || document.activeElement.className),
    buttons: d ? [...d.querySelectorAll('.sq-new-actions button')].map(b => b.textContent) : [],
    marker: window.__sqNewMarker || null }; })()"""
FOCUSED_ROW = "(document.activeElement && document.activeElement.closest('.squad-card') || {}).dataset"
WIDE = r"""(() => { const W = window.innerWidth;
  return [...document.querySelectorAll('#sq-new *, #squads-view *')]
    .filter(n => n.getClientRects().length && n.getBoundingClientRect().right > W + 0.5)
    .map(n => n.tagName + '.' + n.className).slice(0, 5); })()"""
TARGETS = r"""(async () => { const out = [];
  for (const n of [...document.querySelectorAll(document.getElementById('sq-new') && document.getElementById('sq-new').open
                     ? '#sq-new button, #sq-new summary, #sq-new .sq-new-type' : '#sq-new-open')]
                 .filter(n => n.getClientRects().length && !n.closest('[hidden]'))) {
    n.scrollIntoView({block: 'center'});
    await new Promise(r => requestAnimationFrame(() => r()));
    const r = n.getBoundingClientRect(), hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    out.push({ name: (n.getAttribute('aria-label') || n.textContent).trim().slice(0, 40), h: Math.round(r.height),
               hit: !!hit && (hit === n || n.contains(hit)) });
  }
  return out; })()"""
HEADTYPE = r"""(() => { const b = document.getElementById('sq-type-btn'), x = document.getElementById('sq-type-box');
  return { label: b && b.textContent.replace(/\s+/g, ' ').trim(), box: x && !x.hidden ? x.innerText : null,
           heads: x ? [...x.querySelectorAll('h4')].map(h => h.textContent) : [] }; })()"""
KINDS = list(squad_types.BUILTINS) + ["grant"]


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class SquadNewChromeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp, True)
        cls.tmp = tmp
        path = os.path.join(tmp, "pm.db")
        env = mock.patch.dict(os.environ, {"PM_DB": path, "PM_HOME": os.path.join(tmp, "home"),
                                           "PM_NO_PLUGINS": "1", "PM_CLAUDE_BIN": os.path.join(tmp, "no-claude")})
        env.start()
        cls.addClassCleanup(env.stop)
        conn = db.connect(path)
        try:
            db.upsert_project(conn, "newsq")
            squad_grants.accept(conn, "newsq", user_type("grant"))
            user_type("draft", GRANT.replace("Writes a grant", "Drafts a grant"))
        finally:
            conn.close()
        cls.db_path = path
        srv = serve(path, cls.addClassCleanup)
        srv.repo_hint = repo_template.init_repo(os.path.join(tmp, "newsq"))
        cls.b = Page(cls.addClassCleanup, srv.url)
        cls.b.cdp.call("Runtime.enable")
        types, _ = squad_types.load_all(None)
        cls.done_first = {k: types[k]["done_items"][0] for k in KINDS}

    # ------------------------------------------------------------ helpers

    def squads_page(self, w=1440, scheme="light", touch=False):
        b = self.b
        b.size(w, 1000 if w > 500 else 844, touch)
        b.media(scheme)
        b.open("/squads?project=newsq")
        b.wait("!!document.getElementById('sq-new-open') && !document.getElementById('sq-new-open').closest('[hidden]')",
               15)
        b.js("window.__sqNewMarker = 'same page', 1")
        return b

    def click(self, sel):
        self.b.js("document.querySelector(%s).scrollIntoView({block: 'center'}), 1" % json.dumps(sel))
        time.sleep(0.05)
        self.b.click(*self.b.center(sel))

    def type_text(self, text):
        self.b.cdp.call("Input.insertText", text=text)

    def dialog(self):
        return self.b.js(DIALOG)

    def open_dialog(self):
        self.click("#sq-new-open")
        self.b.wait("document.getElementById('sq-new').open && "
                    "document.querySelectorAll('#sq-new .sq-new-list input[type=radio]').length > 0", 10)
        time.sleep(0.1)

    def create(self, name, kind, goal="", scope=None, keyboard=False):
        self.open_dialog()
        d = self.dialog()
        self.assertEqual(d["focus"], "sq-new-name")
        self.type_text(name)
        self.b.key("Tab")
        if goal:
            self.type_text(goal)
        if keyboard:
            # Tab into the radio group (the picked one), arrows to the type.
            self.b.key("Tab")
            want = d["types"].index(kind) - d["types"].index(d["picked"])
            for _ in range(want):
                self.b.cdp.call("Input.dispatchKeyEvent", type="keyDown", key="ArrowDown", code="ArrowDown",
                                windowsVirtualKeyCode=40)
                self.b.cdp.call("Input.dispatchKeyEvent", type="keyUp", key="ArrowDown", code="ArrowDown",
                                windowsVirtualKeyCode=40)
        else:
            self.click('#sq-new label.sq-new-type:has(input[value="%s"])' % kind)
        self.assertEqual(self.dialog()["picked"], kind)
        if scope is not None:
            self.b.js("document.getElementById('sq-new-scope').focus(), document.getElementById('sq-new-scope')"
                      ".select(), 1")
            self.type_text(scope)
        if keyboard:
            self.b.js("document.getElementById('sq-new-create').focus(), 1")
            self.b.key("Enter")
        else:
            self.click("#sq-new-create")

    # ------------------------------------------------------------ tests

    def test_1_a_squad_of_each_type(self):
        b = self.squads_page()
        d = None
        for i, kind in enumerate(KINDS):
            with self.subTest(kind=kind):
                name = "Team " + kind
                self.create(name, kind, goal="Work as a %s squad" % kind, keyboard=i % 2 == 1)
                slug = "team-" + kind
                b.wait("!document.getElementById('sq-new').open", 10)
                b.wait("!!document.querySelector('%s')" % (ROW % slug), 10)
                b.wait("(%s || {}).squad === %s" % (FOCUSED_ROW, json.dumps(slug)), 10)
                d = self.dialog()
                self.assertEqual(d["marker"], "same page")   # no reload
                tag = b.js("(document.querySelector('%s .sq-name .sq-type-word') || {}).textContent || null"
                           % (ROW % slug))
                self.assertEqual(tag, None if kind == "build" else kind)
                self.assertEqual(b.js("document.querySelector('%s .sq-word').textContent" % (ROW % slug)),
                                 "Not started")
                b.wait("document.getElementById('announcer').textContent.indexOf(%s) === 0"
                       % json.dumps("Squad %s created" % slug), 5)
        self.assertEqual(d["types"], ["build", "writing", "research", "design", "qa", "grant"])
        self.assertIn("draft", d["waiting"])
        # The store: each squad with its type and goal, no lead started.
        conn = db.connect(self.db_path)
        try:
            from pmtool import squad_type_use
            stored = squad_type_use.read(conn, "newsq")["types"]
            for kind in KINDS:
                sq = squads.get_squad(conn, "newsq", "team-" + kind)
                self.assertEqual((sq["goal"], sq["status"], sq["lead_pid"]),
                                 ("Work as a %s squad" % kind, "idle", None))
                self.assertEqual(stored["team-" + kind], kind)
            self.assertEqual(squads.get_squad(conn, "newsq", "team-writing")["scope"], ["docs/**"])  # suggested
            self.assertEqual(squads.get_squad(conn, "newsq", "team-grant")["scope"], ["grant/**"])
            self.assertEqual(squads.get_squad(conn, "newsq", "team-build")["scope"], [])
        finally:
            conn.close()
        # Each squad's page: its type, and its Done when once opened.
        for kind in KINDS:
            with self.subTest(page=kind):
                b.open("/squad/team-%s?project=newsq" % kind)
                b.wait("!!document.getElementById('sq-type-btn') && "
                       "!document.getElementById('sq-type-btn').closest('[hidden]')", 15)
                self.assertEqual(b.js(HEADTYPE)["label"], "Type %s ▸" % kind)
                self.click("#sq-type-btn")
                b.wait("!!document.querySelector('#sq-type-box .sq-type-text')", 10)
                h = b.js(HEADTYPE)
                self.assertEqual(h["heads"], ["Lead", "Worker", "Done when"])
                self.assertIn(" ".join(self.done_first[kind].split()), " ".join(h["box"].split()))
                if kind in ("writing", "grant"):
                    b.shot("squad-new-page-%s-1440-light" % kind)

    def test_2_refusals_under_their_field(self):
        b = self.squads_page()
        self.create("Taken", "build")
        b.wait("!!document.querySelector('%s')" % (ROW % "taken"), 10)
        # Name taken: under the name, the field marked, focus on it.
        self.create("taken", "writing")
        b.wait("!!document.getElementById('sq-new-name-err') && !document.getElementById('sq-new-name-err').hidden",
               10)
        d = self.dialog()
        self.assertEqual(d["errs"]["name"], "There is already a squad called taken in this project.")
        self.assertEqual((d["invalid"], d["focus"]), (["sq-new-name"], "sq-new-name"))
        b.shot("squad-new-taken-1440-light")
        # Typing clears it; an empty name is caught before anything is sent.
        b.js("document.getElementById('sq-new-name').select(), 1")
        self.b.cdp.call("Input.dispatchKeyEvent", type="keyDown", key="Backspace", code="Backspace",
                        windowsVirtualKeyCode=8)
        self.b.cdp.call("Input.dispatchKeyEvent", type="keyUp", key="Backspace", code="Backspace",
                        windowsVirtualKeyCode=8)
        self.assertIsNone(self.dialog()["errs"]["name"])
        self.click("#sq-new-create")
        d = self.dialog()
        self.assertEqual(d["errs"]["name"], "Give the squad a name.")
        # A path that looks like a secret: under the paths.
        b.js("document.getElementById('sq-new-name').focus(), 1")
        self.type_text("secretive")
        b.js("document.getElementById('sq-new-scope').focus(), 1")
        self.type_text("sk-ant-api03-" + "a" * 90)
        self.click("#sq-new-create")
        b.wait("!document.getElementById('sq-new-scope-err').hidden", 10)
        d = self.dialog()
        self.assertIn("looks like it contains a secret", d["errs"]["scope"])
        self.assertEqual(d["focus"], "sq-new-scope")
        # A type gone since the list loaded: under the type list.
        b.js("document.getElementById('sq-new-scope').value = '', 1")
        self.click("#sq-new .sq-new-actions button:not(.primary)")   # Cancel keeps the draft
        b.wait("!document.getElementById('sq-new').open", 5)
        self.assertEqual(self.b.js("document.activeElement.id"), "sq-new-open")
        extra = user_type("gone", GRANT.replace("Writes a grant", "Goes away"))
        conn = db.connect(self.db_path)
        try:
            squad_grants.accept(conn, "newsq", extra)
        finally:
            conn.close()
        self.open_dialog()
        self.assertEqual(self.dialog()["name"], "secretive")
        os.remove(extra["path"])
        self.click('#sq-new label.sq-new-type:has(input[value="gone"])')
        self.click("#sq-new-create")
        b.wait("!document.getElementById('sq-new-type-err').hidden", 10)
        d = self.dialog()
        self.assertEqual(d["errs"]["type"], "There is no squad type called gone. Pick one of the types listed.")
        self.assertEqual(d["focus"], "sq-new-t-gone")
        b.shot("squad-new-type-gone-1440-light")
        b.key("Escape")
        b.wait("!document.getElementById('sq-new').open", 5)

    def test_3_typed_text_survives_polls(self):
        b = self.squads_page()
        self.open_dialog()
        self.type_text("Kept Name")
        self.b.key("Tab")
        self.type_text("A goal typed before the polls")
        self.click('#sq-new label.sq-new-type:has(input[value="research"])')
        b.js("document.getElementById('sq-new-goal').focus(), 1")
        conn = db.connect(self.db_path)
        try:
            squads.add_squad(conn, "newsq", "elsewhere", goal="Added from a terminal")
        finally:
            conn.close()
        for _ in range(3):
            b.js("import('/core.js').then(m => m.refresh()), 1")
            time.sleep(0.5)
        b.wait("!!document.querySelector('%s')" % (ROW % "elsewhere"), 10)
        d = self.dialog()
        self.assertTrue(d["open"])
        self.assertEqual((d["name"], d["goal"], d["picked"], d["focus"]),
                         ("Kept Name", "A goal typed before the polls", "research", "sq-new-goal"))
        self.assertEqual(d["scope"], "docs/research/**")
        self.assertIn("pm squad grant kept-name web", b.js("document.querySelector('#sq-new .sq-new-needs')"
                                                           ".textContent"))
        b.key("Escape")
        b.wait("!document.getElementById('sq-new').open", 5)

    def test_4_command_menu(self):
        b = self.squads_page()
        self.click("#cmdk-open")
        b.wait("document.getElementById('cmdk').open", 5)
        self.type_text("New squad")
        time.sleep(0.3)
        b.key("Enter")
        b.wait("document.getElementById('sq-new') && document.getElementById('sq-new').open", 5)
        b.wait("document.activeElement.id === 'sq-new-name'", 5)
        b.key("Escape")
        b.wait("!document.getElementById('sq-new').open", 5)

    def test_5_widths_and_themes(self):
        for w, touch in ((1440, False), (1024, False), (390, True)):
            for scheme in ("light", "dark"):
                with self.subTest(w=w, scheme=scheme):
                    b = self.squads_page(w, scheme, touch)
                    self.assertTrue(b.js(NO_OVERFLOW))
                    if touch:
                        t = b.js(TARGETS)
                        self.assertEqual(len(t), 1)
                        self.assertTrue(t[0]["h"] >= 44 and t[0]["hit"], t)
                    b.shot("squad-new-page-head-%d-%s" % (w, scheme))
                    self.open_dialog()
                    b.js("document.querySelector('#sq-new .sq-new-own').open = true, 1")
                    time.sleep(0.2)
                    self.assertTrue(b.js(NO_OVERFLOW), w)
                    self.assertEqual(b.js(WIDE), [], w)
                    d = self.dialog()
                    self.assertEqual(d["buttons"], ["Cancel", "Create squad"])   # primary last
                    if touch:
                        for t in b.js(TARGETS):
                            self.assertGreaterEqual(t["h"], 44, t)
                            self.assertTrue(t["hit"], t)
                    b.js("document.querySelector('#sq-new .sheet').scrollTop = 0, "
                         "document.getElementById('sq-new').scrollTop = 0, 1")
                    b.shot("squad-new-dialog-%d-%s" % (w, scheme))
                    b.js("document.getElementById('sq-new').scrollTop = 1e6, 1")
                    b.shot("squad-new-dialog-end-%d-%s" % (w, scheme))
                    b.key("Escape")
                    b.wait("!document.getElementById('sq-new').open", 5)
