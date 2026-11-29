"""Moving Roadmap goals on the board (roadmap-reorder-board;
docs/roadmap.md, section 15, "On the board"): the grip, the keys and the
Move menu for every goal that has not started, the preview and the
warning confirm, Undo, the fixed goals, the refusals, the "not by number"
line, the board's sprint picker after a move, and the phone.

Static checks always run. The Chrome checks need PM_BROWSER_TESTS=1 (and
Chrome) and drive the page with real key, mouse and touch events, one
class per Chrome; PM_SHOTS_DIR=<dir> keeps their screenshots.
"""
import json
import time
import unittest

from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser
from tests.test_roadmap_view import arrow, key

read = board_files.read
MODULES = ("roadmap-move.js", "roadmap-move-rows.js", "roadmap-move-menu.js", "roadmap-move-confirm.js")
PROJECT = "skillpm"
TITLES = ["Board polish", "Header and phone", "Squads page revamp", "Knowledge base search", "Insights v2",
          "Roadmap reorder", "Real Codex and Antigravity runs", "Teams", "Offline board"]


def seed(conn, project=PROJECT):
    """This project's shape: goals 1..9 planned as Sprints 19..27 with two
    tasks each, Sprint 19 closed, Sprint 20 active; one approved and one
    proposed goal. Sprint 25's "Codex runner" depends on Sprint 22's
    "Search index", so moving Sprint 25 ahead of Sprint 22 warns."""
    from pmtool import db, roadmap as rm
    db.upsert_project(conn, project, goal="SkillPM")
    ids = []
    for n, title in enumerate(TITLES, 1):
        name = "Sprint %d" % (18 + n)
        db.add_sprint(conn, project, name, goal=title)
        it = rm.add_item(conn, project, title, goal="The goal of " + title.lower() + ".")
        ids.append(it["id"])
        rm.approve(conn, project, [it["id"]])
        for k in (1, 2):
            db.add_task(conn, project, "s%d-t%d" % (18 + n, k), "%s, part %d" % (title, k), sprint=name)
        rm.mark_planned(conn, project, it["id"], name, by=rm.PM)
    db.add_task(conn, project, "search-index", "Search index", sprint="Sprint 22")
    db.add_task(conn, project, "codex-runner", "Codex runner", sprint="Sprint 25", depends_on=["search-index"])
    db.start_sprint(conn, project, "Sprint 19")
    db.close_sprint(conn, project, "Sprint 19")
    db.start_sprint(conn, project, "Sprint 20")
    a = rm.add_item(conn, project, "Shared boards", goal="Two people, one board.", by=rm.OWNER)
    rm.approve(conn, project, [a["id"]])
    rm.add_item(conn, project, "Faster first load", goal="Under a second.", by=rm.OWNER)


class TestStatic(unittest.TestCase):
    def test_modules_are_served_and_small(self):
        for name in MODULES + ("roadmap-list.js", "roadmap-rows.js", "roadmap-order.js", "roadmap-data.js"):
            with self.subTest(name=name):
                self.assertIn(name, board_files.MODULES)
                js = read(name)
                self.assertTrue(js.startswith("// PM local board: "), name)
                self.assertLessEqual(len(js.splitlines()), 400, name)

    def test_stylesheet_tokens_only_and_below_900(self):
        from pmtool import board_assets
        self.assertIn("/css/805-roadmap-move.css", board_assets.stylesheets())
        css = read("css/805-roadmap-move.css")
        self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b")
        self.assertNotRegex(css, r"rgba?\(|hsla?\(")
        self.assertNotRegex(css, r"font-size:\s*\d")
        self.assertNotRegex(css, r"border-radius:\s*\d")
        self.assertEqual(css.count("{"), css.count("}"))

    def test_words(self):
        js = read("roadmap-move-rows.js")
        self.assertIn('" is running: its goal cannot be moved"', js)
        for label in ("Move to top", "Move up", "Move down", "Move to position…"):
            self.assertIn('"%s"' % label, read("roadmap-move-menu.js"))
        self.assertIn('"Sprints run in this order, not by number"', read("roadmap-list.js"))
        self.assertIn('"Move anyway"', read("roadmap-move-confirm.js"))
        for name in MODULES:
            code = "\n".join(l for l in read(name).lower().splitlines() if not l.lstrip().startswith("//"))
            self.assertNotRegex(code, r'"[^"\n]*\bsafe\b[^"\n]*"', name)

    def test_shortcuts_and_changelog(self):
        html = read("shortcuts/800-roadmap.html")
        self.assertIn("its sprint moves with it", html)
        import os
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "changes",
                            "roadmap-reorder-board.md")
        with open(path, encoding="utf-8") as f:
            self.assertIn("Roadmap", f.read())


# ------------------------------------------------------------ Chrome

@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class MoveChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=4, prepare=seed)

    def conn(self):
        from pmtool import db
        c = db.connect(self.b.db_path)
        self.addCleanup(c.close)
        return c

    def sprints(self, status=None):
        from pmtool import db
        return [s["name"] for s in db.list_sprints(self.conn(), PROJECT) if status is None or s["status"] == status]

    def item(self, title):
        from pmtool import roadmap as rm
        return [i for i in rm.view(self.conn(), PROJECT)["items"] if i["title"] == title][0]

    def load(self, w=1440, h=900, touch=False):
        b = self.b
        b.size(w, h, touch=touch)
        b.open("/roadmap?project=" + PROJECT, rendered=False)
        b.wait("!!document.querySelector('#roadmap-view:not([hidden]) .rm-group[data-group=planned] .rm-item')", 30)
        b.wait("document.querySelectorAll('.rm-group[data-group=planned] .rm-item').length === 8", 30)
        return b

    def sel(self, title, inner=""):
        return '.rm-item[data-id="%d"] %s' % (self.item(title)["id"], inner)

    def click(self, sel):
        self.b.js("document.querySelector(%s).scrollIntoView({block: 'center'}), 1" % json.dumps(sel))
        time.sleep(0.05)
        self.b.click(*self.b.center(sel))

    def shown(self):
        """The planned group's titles, as painted."""
        return self.b.js("[...document.querySelectorAll('.rm-group[data-group=planned] .rm-item .rm-title')]"
                         ".map(n => n.textContent)")

    def until(self, fn, timeout=15):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            v = fn()
            if v:
                return v
            time.sleep(0.1)
        self.fail("timed out")

    def toast(self):
        return self.b.js("document.getElementById('undo-toast').hidden ? '' : document.getElementById('undo-text').textContent")

    def drag(self, grip_sel, target_sel, below=False):
        b = self.b
        b.js("document.querySelector(%s).scrollIntoView({block: 'center'}), 1" % json.dumps(grip_sel))
        x, y = b.center(grip_sel)
        r = b.js("(() => { const r = document.querySelector(%s).getBoundingClientRect(); return [r.top, r.bottom]; })()"
                 % json.dumps(target_sel))
        ty = r[1] - 4 if below else r[0] + 4
        b.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        b.cdp.call("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button="left", clickCount=1)
        for i in range(1, 9):
            b.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y + (ty - y) * i / 8, button="left",
                       buttons=1)
        line = b.js("!document.querySelector('.rm-drop-line').hidden")
        b.cdp.call("Input.dispatchMouseEvent", type="mouseReleased", x=x, y=ty, button="left", clickCount=1)
        return line

    def undo(self):
        """Ctrl+Z (Cmd on a Mac reads the same: undo.js takes either)."""
        self.b.js("document.querySelector('#roadmap-title').focus(), 1")
        key(self.b, "z", code="KeyZ", vk=90, mods=2)


class TestDragAndUndoInChrome(MoveChrome):
    def test_drag_without_warning_then_undo(self):
        b = self.load()
        before = self.sprints()
        self.assertEqual(self.shown()[:3], ["Header and phone", "Squads page revamp", "Knowledge base search"])
        # Offline board (Sprint 27) dragged above Teams (Sprint 26): no dependency, applies at once.
        self.assertTrue(self.drag(self.sel("Offline board", ".rm-grip"), self.sel("Teams", ".rm-card")))
        self.until(lambda: self.sprints()[-1] == "Sprint 26")
        b.wait("document.getElementById('undo-text').textContent.indexOf('Moved “Offline board” ahead of “Teams”') === 0", 10)
        text = self.toast()
        self.assertIn("Sprint 27 runs before Sprint 26", text)
        self.assertNotIn("safe", text.lower())
        self.assertNotIn("no dependency", text)
        self.until(lambda: self.shown()[-2:] == ["Offline board", "Teams"])
        b.wait("document.activeElement.classList.contains('rm-grip') && document.activeElement.closest('.rm-item')"
               ".querySelector('.rm-title').textContent === 'Offline board'")
        # The not-by-number line appears.
        b.wait("!document.querySelector('.rm-order-note').hidden")
        b.shot("move-toast-1440-light")
        self.click("#undo-btn")
        self.until(lambda: self.sprints() == before)
        self.until(lambda: self.shown()[-2:] == ["Teams", "Offline board"])
        b.wait("document.querySelector('.rm-order-note').hidden", 10)
        b.wait("document.getElementById('undo-text').textContent.indexOf('Put back the order') === 0")


class TestWarningInChrome(MoveChrome):
    def test_cancel_then_move_anyway(self):
        b = self.load()
        before = self.sprints()
        # Real Codex and Antigravity runs (Sprint 25) to the top: it would run before Sprint 22, which it builds on.
        self.click(self.sel("Real Codex and Antigravity runs", ".rm-move"))
        b.wait("!document.getElementById('rm-move-menu').hidden")
        b.js("[...document.querySelectorAll('#rm-move-menu [role=menuitem]')].filter(n => n.textContent === 'Move to top')[0].click()")
        b.wait("!!document.querySelector('.rm-move-confirm')", 10)
        text = b.js("document.querySelector('.rm-move-confirm').innerText")
        self.assertIn("Sprint 25 would run before work it builds on", text)
        self.assertIn("“Codex runner” (Sprint 25) depends on “Search index” (Sprint 22)", text)
        self.assertIn("Next sprint: Sprint 25", text)
        self.assertEqual(b.js("document.activeElement.id"), "rm-move-msg")
        b.shot("move-warning-1440-light")
        key(b, "Escape", vk=27)  # Esc cancels, as Cancel does
        b.wait("!document.querySelector('.rm-move-confirm')")
        self.assertEqual(self.sprints(), before)
        # Again, then Move anyway.
        self.click(self.sel("Real Codex and Antigravity runs", ".rm-move"))
        b.js("[...document.querySelectorAll('#rm-move-menu [role=menuitem]')].filter(n => n.textContent === 'Move to top')[0].click()")
        b.wait("!!document.querySelector('.rm-move-confirm .rm-move-cancel')", 10)
        self.click(".rm-move-confirm .rm-move-cancel")
        b.wait("!document.querySelector('.rm-move-confirm')")
        self.assertEqual(self.sprints(), before)
        self.click(self.sel("Real Codex and Antigravity runs", ".rm-move"))
        b.js("[...document.querySelectorAll('#rm-move-menu [role=menuitem]')].filter(n => n.textContent === 'Move to top')[0].click()")
        b.wait("!!document.querySelector('.rm-move-confirm .rm-move-go')", 10)
        self.click(".rm-move-confirm .rm-move-go")
        self.until(lambda: self.sprints("planned")[0] == "Sprint 25")
        b.wait("document.getElementById('undo-text').textContent.indexOf('Next sprint: Sprint 25') >= 0", 10)
        self.until(lambda: self.shown()[1] == "Real Codex and Antigravity runs")


class TestKeyboardAndMenuInChrome(MoveChrome):
    def test_1_keyboard(self):
        b = self.load()
        b.js("document.querySelector(%s).focus(), 1" % json.dumps(self.sel("Teams", ".rm-grip")))
        arrow(b, False)  # down: Teams (26) after Offline board (27)
        self.until(lambda: self.sprints()[-1] == "Sprint 26")
        b.wait("document.activeElement.classList.contains('rm-grip')")
        self.assertEqual(b.js("document.activeElement.closest('.rm-item').querySelector('.rm-title').textContent"), "Teams")
        b.wait("document.getElementById('announcer').textContent.indexOf("
               "'Moved “Teams” to position 8 of 8 in Planned') === 0", 10)
        arrow(b, True)  # and back up
        self.until(lambda: self.sprints()[-1] == "Sprint 27")
        # Alt+Up from another button of the goal.
        b.js("document.querySelector(%s).focus(), 1" % json.dumps(self.sel("Teams", ".rm-move")))
        arrow(b, True, mods=1)
        self.until(lambda: self.sprints()[-3:] == ["Sprint 26", "Sprint 25", "Sprint 27"])
        self.undo()
        self.until(lambda: self.sprints()[-3:] == ["Sprint 25", "Sprint 26", "Sprint 27"])

    def menu(self, title, label):
        b = self.b
        self.click(self.sel(title, ".rm-move"))
        b.wait("!document.getElementById('rm-move-menu').hidden")
        b.js("[...document.querySelectorAll('#rm-move-menu [role=menuitem]')].filter(n => n.textContent === %s)[0].click()"
             % json.dumps(label))

    def test_2_menu_items(self):
        b = self.load()
        start = self.sprints("planned")
        self.menu("Insights v2", "Move up")  # Sprint 23 before Sprint 22: Codex runner is in 25, no warning
        self.until(lambda: self.sprints("planned")[1:3] == ["Sprint 23", "Sprint 22"])
        self.menu("Insights v2", "Move down")
        self.until(lambda: self.sprints("planned") == start)
        self.menu("Teams", "Move to top")
        self.until(lambda: self.sprints("planned")[0] == "Sprint 26")
        b.wait("document.getElementById('undo-text').textContent.indexOf('Next sprint: Sprint 26') >= 0", 10)
        self.undo()
        self.until(lambda: self.sprints("planned") == start)
        # Move to position…: Offline board to 3 (the page's numbers: 1 is Sprint 20).
        self.menu("Offline board", "Move to position…")
        b.wait("document.activeElement.type === 'number'")
        b.js("document.activeElement.value = '3', 1")
        key(b, "Enter", vk=13, text="\r")
        self.until(lambda: self.sprints("planned")[1] == "Sprint 27")
        self.assertEqual(self.shown()[2], "Offline board")
        # A proposed goal's menu moves it in its group: the top is disabled for the only one.
        self.click(self.sel("Faster first load", ".rm-move"))
        b.wait("!document.getElementById('rm-move-menu').hidden")
        self.assertEqual(b.js("[...document.querySelectorAll('#rm-move-menu [aria-disabled=true]')].map(n => n.textContent)"),
                         ["Move to top", "Move up", "Move down", "Move to position…"])
        key(b, "Escape", vk=27)
        b.wait("document.getElementById('rm-move-menu').hidden && document.activeElement.classList.contains('rm-move')")


class TestFixedInChrome(MoveChrome):
    def test_fixed_goals(self):
        b = self.load()
        active = ".rm-group[data-group=planned] .rm-item.is-fixed"
        self.assertEqual(b.js("document.querySelectorAll(%s).length" % json.dumps(active)), 1)
        row = "document.querySelector(%s)" % json.dumps(active)
        self.assertEqual(b.js(row + ".querySelector('.rm-title').textContent"), "Header and phone")
        self.assertFalse(b.js(row + ".querySelector('.rm-grip, .rm-move') !== null"))
        why = "Sprint 20 is running: its goal cannot be moved"
        self.assertEqual(b.js(row + ".querySelector('.rm-fixed').getAttribute('aria-label')"), why)
        self.assertEqual(b.js(row + ".title"), why)
        # The closed sprint's goal, in Done.
        b.js("document.querySelector('.rm-done').open = true, 1")
        self.assertIn("Sprint 19 is closed: its goal cannot be moved", b.js("document.querySelector('.rm-done').innerText"))
        # A drag never offers a place above the running sprint.
        sel = self.sel("Squads page revamp", ".rm-grip")
        b.js("document.querySelector(%s).scrollIntoView({block: 'center'}), 1" % json.dumps(sel))
        x, y = b.center(sel)
        top = b.js(row + ".getBoundingClientRect().top")
        b.cdp.call("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button="left", clickCount=1)
        for i in range(1, 6):
            b.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y + (top - 20 - y) * i / 5, button="left", buttons=1)
        line = b.js("document.querySelector('.rm-drop-line').getBoundingClientRect().top")
        self.assertGreater(line, b.js(row + ".getBoundingClientRect().bottom") - 2)
        key(b, "Escape", vk=27)
        b.cdp.call("Input.dispatchMouseEvent", type="mouseReleased", x=x, y=top - 20, button="left", clickCount=1)
        b.shot("move-fixed-1440-light")


class TestRefusalsInChrome(MoveChrome):
    def test_1_lost_race(self):
        """A 409: the page reloads the roadmap and says so in place."""
        b = self.load()
        b.js("window.__fetch = window.fetch; window.fetch = function (u, o) {"
             " if (String(u).indexOf('/move') > 0 && String(u).indexOf('preview') < 0) {"
             " window.fetch = window.__fetch; return Promise.resolve(new Response("
             "JSON.stringify({error: 'the roadmap changed: try again'}), {status: 409,"
             " headers: {'Content-Type': 'application/json'}})); }"
             " return window.__fetch(u, o); }, 1")
        before = self.sprints()
        b.js("document.querySelector(%s).focus(), 1" % json.dumps(self.sel("Teams", ".rm-grip")))
        arrow(b, False)
        b.wait("!!document.querySelector('.rm-move-err')", 10)
        self.assertIn("Someone else changed the roadmap", b.js("document.querySelector('.rm-move-err').textContent"))
        self.assertEqual(self.sprints(), before)

    def test_2_undo_refused(self):
        from pmtool import db
        b = self.load()
        b.js("document.querySelector(%s).focus(), 1" % json.dumps(self.sel("Teams", ".rm-grip")))
        arrow(b, False)
        self.until(lambda: self.sprints()[-1] == "Sprint 26")
        b.wait("!document.getElementById('undo-btn').hidden", 10)
        db.add_sprint(self.conn(), PROJECT, "Hardening")  # changes the order since the move
        self.click("#undo-btn")
        b.wait("document.getElementById('undo-text').textContent.indexOf('Can\\u2019t undo the move') === 0 ||"
               " document.getElementById('undo-text').textContent.indexOf(\"Can't undo the move\") === 0", 10)
        self.assertIn("Hardening was added", self.toast())
        self.assertEqual(self.sprints()[-2], "Sprint 27")


class TestNotByNumberAndBoardInChrome(MoveChrome):
    def test_line_and_the_board_picker(self):
        b = self.load()
        self.assertTrue(b.js("document.querySelector('.rm-order-note').hidden"))
        b.js("document.querySelector(%s).focus(), 1" % json.dumps(self.sel("Offline board", ".rm-grip")))
        arrow(b, True, mods=8)  # Shift+Up on the grip: to the top
        self.until(lambda: self.sprints("planned")[0] == "Sprint 27")
        b.wait("!document.querySelector('.rm-order-note').hidden", 10)
        self.assertEqual(b.js("document.querySelector('.rm-order-note').textContent"), "Sprints run in this order, not by number")
        self.assertIn("Runs next", b.js("document.querySelector(%s).innerText" % json.dumps(self.sel("Offline board"))))
        # The board's sprint picker follows, without a reload.
        b.js("document.getElementById('nav-board').click(), 1")
        b.wait("!document.getElementById('sprint-wrap').hidden", 10)
        opts = b.js("[...document.getElementById('sprint').options].map(o => o.textContent)")
        self.assertLess(opts.index("Sprint 27"), opts.index("Sprint 21"))


class TestPhoneInChrome(MoveChrome):
    def test_phone_buttons_dark(self):
        b = self.b
        b.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": "dark"}])
        self.addCleanup(b.cdp.call, "Emulation.setEmulatedMedia", features=[])
        self.load(390, 844, touch=True)
        sel = self.sel("Teams")
        self.assertFalse(b.js("!!document.querySelector(%s).offsetParent" % json.dumps(self.sel("Teams", ".rm-grip"))))
        self.assertTrue(b.js("!!document.querySelector(%s).offsetParent" % json.dumps(self.sel("Teams", ".rm-step-down"))))
        h = b.js("document.querySelector(%s).getBoundingClientRect().height" % json.dumps(self.sel("Teams", ".rm-step-down")))
        self.assertGreaterEqual(h, 44)
        self.click(self.sel("Teams", ".rm-step-down"))
        self.until(lambda: self.sprints()[-1] == "Sprint 26")
        self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"))
        b.wait("document.activeElement.classList.contains('rm-step-down')")
        self.assertIn("Teams", b.js("document.activeElement.getAttribute('aria-label')"))
        b.js("document.querySelector(%s).scrollIntoView({block: 'center'}), 1" % json.dumps(sel))
        b.shot("move-phone-390-dark")


class TestWidthsInChrome(MoveChrome):
    def test_widths_light_and_dark(self):
        b = self.b
        for w, h in ((1440, 900), (1024, 800), (390, 844)):
            for mode in ("light", "dark"):
                with self.subTest(w=w, mode=mode):
                    b.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": mode}])
                    self.load(w, h)
                    self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"))
                    b.shot("move-%d-%s" % (w, mode))
        b.cdp.call("Emulation.setEmulatedMedia", features=[])


if __name__ == "__main__":
    unittest.main()
