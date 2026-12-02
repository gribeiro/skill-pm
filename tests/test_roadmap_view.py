"""The board's Roadmap view (roadmap-view): /roadmap, the "Plan future
sprints" mode (docs/roadmap.md). Static checks always run; the Chrome
checks need PM_BROWSER_TESTS=1 (and Chrome) and drive the page with real
key and mouse events; PM_SHOTS_DIR=<dir> keeps their screenshots."""
import json
import re
import time
import unittest

from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import BIG_COUNTS, HEADER_ROWS, Browser

read = board_files.read
MODULES = ("roadmap.js", "roadmap-data.js", "roadmap-list.js", "roadmap-rows.js", "roadmap-forms.js",
           "roadmap-order.js", "roadmap-dialogue.js", "roadmap-feed.js")


class TestStatic(unittest.TestCase):
    def test_modules_are_served_and_small(self):
        for name in MODULES:
            with self.subTest(name=name):
                self.assertIn(name, board_files.MODULES)
                js = read(name)
                self.assertTrue(js.startswith("// PM local board: "), name)
                self.assertLessEqual(len(js.splitlines()), 400, name)
        feats = board_files.features()
        for name in ("roadmap", "roadmap-list", "roadmap-dialogue", "roadmap-feed"):
            self.assertIn(name, feats)

    def test_page_route_link_key_and_commands(self):
        from pmtool import board_assets
        js = read("roadmap.js")
        self.assertIn('pageRoute("roadmap", "/roadmap");', js)
        self.assertIn("/roadmap", board_assets.page_routes())
        self.assertIn('goKey("r", "Roadmap", openRoadmap);', js)
        self.assertIn('board.after(link)', js)  # next to Board
        for title in ('"Go to Roadmap"', '"Plan future sprints"', '"Approve all proposed goals"'):
            self.assertIn("title: " + title, js)
        others = [n for n in board_files.MODULES if n != "roadmap.js" and 'goKey("r"' in read(n)]
        self.assertEqual(others, [])

    def test_shortcuts_help(self):
        html = board_files.page()
        self.assertRegex(html, r"<kbd>G</kbd> then <kbd>R</kbd></dt><dd>Open the Roadmap")
        self.assertIn("Alt</kbd> + <kbd>&uarr;</kbd>", read("shortcuts/800-roadmap.html"))

    def test_stylesheet_uses_tokens_only(self):
        from pmtool import board_assets
        self.assertIn("/css/800-roadmap.css", board_assets.stylesheets())
        css = read("css/800-roadmap.css")
        self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b")
        self.assertNotRegex(css, r"rgba?\(|hsla?\(")
        self.assertNotRegex(css, r"font-size:\s*\d")
        self.assertNotRegex(css, r"border-radius:\s*\d")
        self.assertEqual(css.count("{"), css.count("}"))

    def test_feed_sentences(self):
        js = read("roadmap-feed.js")
        for kind in ("roadmap_vision", "roadmap_message", "roadmap_item"):
            self.assertIn('eventKind("%s"' % kind, js)

    def test_changelog_fragment(self):
        from tests.changelog_entry import entry
        self.assertIn("Roadmap", entry("roadmap-view"))


# ------------------------------------------------------------ Chrome

PROJECT = "demo"


def seed(conn, vision=True):
    """A roadmap mid-dialogue: a vision, one exchange, a pending question,
    goals in every state but planned."""
    from pmtool import roadmap as rm
    p = PROJECT
    if not vision:
        return
    rm.set_vision(conn, p, "The board works offline and on phones.", by=rm.YOU)
    rm.say(conn, p, "Phones first, please.", by=rm.YOU)
    rm.say(conn, p, "Understood: phone work first, offline next.", by=rm.OWNER)
    a = rm.add_item(conn, p, "Phone layout polish", goal="Every view at 390 px.", rationale="Phones first.",
                    by=rm.OWNER)
    rm.add_item(conn, p, "Offline board", goal="Read without the server.", by=rm.OWNER)
    rm.add_item(conn, p, "Shared boards", goal="Two people, one board.", by=rm.OWNER)
    rm.add_item(conn, p, "Faster first load", by=rm.YOU)
    rm.approve(conn, p, [a["id"]], by=rm.YOU)
    rm.ask(conn, p, {"questions": [{"header": "Teams", "question": "How many people share a board?",
                                    "options": [{"label": "Two or three"}, {"label": "Up to ten"}]}]}, by=rm.OWNER)


def key(b, k, code=None, vk=0, mods=0, text=None):
    """A real key press through CDP. mods: 1 Alt, 2 Ctrl, 4 Meta, 8 Shift."""
    params = dict(key=k, code=code or k, windowsVirtualKeyCode=vk, modifiers=mods)
    down = dict(params, type="keyDown")
    if text:
        down["text"] = text
    b.cdp.call("Input.dispatchKeyEvent", **down)
    b.cdp.call("Input.dispatchKeyEvent", type="keyUp", **params)


def arrow(b, up, mods=0):
    key(b, "ArrowUp" if up else "ArrowDown", vk=38 if up else 40, mods=mods)


def ctrl_enter(b):
    key(b, "Enter", vk=13, mods=2, text="\r")


def typed(b, text):
    b.cdp.call("Input.insertText", text=text)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class RoadmapChrome(unittest.TestCase):
    VISION = True

    @classmethod
    def setUpClass(cls):
        cls.fake_owner()
        cls.b = Browser(cls, n_tasks=16, prepare=lambda c: seed(c, cls.VISION))

    @classmethod
    def fake_owner(cls):
        """POST .../run starts tests/fake_owner.py, never a real claude
        (roadmap-owner-run's fake, as tests/test_roadmap_run.py sets it)."""
        import os
        import shutil
        import subprocess
        import sys
        import tempfile
        from unittest import mock
        from tests import serve_procs
        from tests.test_roadmap import MARKERS
        from tests.test_roadmap_run import FAKE, killpg
        from pmtool import squad_runtime
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp, True)
        os.makedirs(os.path.join(tmp, "bin"))
        fake = os.path.join(tmp, "bin", "claude")
        with open(FAKE) as src, open(fake, "w") as dst:
            dst.write("#!%s\n" % sys.executable + src.read().split("\n", 1)[1])
        os.chmod(fake, 0o755)
        env = mock.patch.dict(os.environ, {"PM_HOME": os.path.join(tmp, "home"), "PM_CLAUDE_BIN": fake,
                                           "FAKE_OWNER_MODE": "", "FAKE_OWNER_DELAY": "1"})
        env.start()
        cls.addClassCleanup(env.stop)
        for k in MARKERS:
            os.environ.pop(k, None)

        def end_runs():
            """Every owner run ends with the class, also when a test or
            setUpClass failed. This runs after the board server's
            shutdown, but its request threads are daemons, and one still
            settling a run can start the next (a nudge, a queued message).
            So: no run can start any more (the fake is gone from the
            environment; env.stop puts it back after this), the runs this
            process started go with their process groups, then every
            process still naming ``tmp`` or working in it (a wrapper's
            watchdog, a fake's pm call, a run another process started) is
            stopped by pid until a look finds none."""
            os.environ["PM_CLAUDE_BIN"] = os.path.join(tmp, "ended", "claude")
            for pid, proc in list(squad_runtime._CHILDREN.items()):
                if proc.poll() is None:
                    killpg(pid)
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    pass   # stopped by its folder below
                squad_runtime._CHILDREN.pop(pid, None)
            serve_procs.stop_in(tmp)
        cls.addClassCleanup(end_runs)

    def conn(self):
        from pmtool import db
        c = db.connect(self.b.db_path)
        self.addCleanup(c.close)
        return c

    def roadmap(self):
        from pmtool import roadmap as rm
        return rm.view(self.conn(), PROJECT)

    def item(self, title):
        return [i for i in self.roadmap()["items"] if i["title"] == title][0]

    def load(self, w=1440, h=900):
        b = self.b
        b.size(w, h)
        b.open("/roadmap?project=" + PROJECT)
        b.wait("!!document.querySelector('#roadmap-view:not([hidden]) .rm-layout:not([hidden])')", 8)
        time.sleep(0.3)
        return b

    def click(self, sel):
        self.b.js("document.querySelector(%s).scrollIntoView({block: 'center'}), 1" % json.dumps(sel))
        time.sleep(0.05)
        self.b.click(*self.b.center(sel))

    def row(self, title):
        return ("[...document.querySelectorAll('.rm-item[data-id]')].filter(n => n.querySelector('.rm-title')"
                ".textContent === %s)[0]" % json.dumps(title))

    def row_sel(self, title, inner=""):
        iid = self.item(title)["id"]
        return '.rm-item[data-id="%d"] %s' % (iid, inner)


class TestVisionInChrome(RoadmapChrome):
    VISION = False

    def test_empty_state_then_write_a_vision(self):
        b = self.load()
        self.assertIn("Plan the next sprints with a product owner", b.js("document.querySelector('.rm-empty').innerText"))
        self.assertIn("Ask the PM", b.js("document.querySelector('.rm-empty').innerText"))
        b.shot("roadmap-empty-1440")
        # "Plan future sprints" with no vision: asks for one first.
        self.click("#rm-plan")
        b.wait("document.activeElement.id === 'rm-vision-box'")
        self.assertIn("Write the vision first", b.js("document.getElementById('rm-vision-err').textContent"))
        typed(b, "Offline first, then phones.")
        ctrl_enter(b)
        b.wait("document.getElementById('rm-vision-text').textContent === 'Offline first, then phones.'")
        self.assertEqual(self.roadmap()["vision"], "Offline first, then phones.")
        self.assertTrue(b.js("document.querySelector('.rm-empty').hidden"))
        # Edit it again, Esc keeps the saved text.
        self.click("#rm-vision-edit")
        b.wait("document.activeElement.id === 'rm-vision-box'")
        typed(b, " More")
        key(b, "Escape", vk=27)
        b.wait("!document.querySelector('.rm-vision-form') || document.querySelector('.rm-vision-form').hidden")
        self.assertEqual(self.roadmap()["vision"], "Offline first, then phones.")


class TestDialogueInChrome(RoadmapChrome):
    def test_answer_the_round_then_an_owner_reply_arrives(self):
        from pmtool import roadmap as rm
        b = self.load()
        self.assertIn("The product owner has a question", b.js("document.getElementById('rm-dialogue').innerText"))
        self.click("#rm-dialogue .ask-q input[value='Two or three']")
        self.click("#rm-answer")
        b.wait("!document.querySelector('#rm-dialogue .rm-q-form')")
        msgs = self.roadmap()["messages"]
        self.assertEqual(msgs[-1]["kind"], "answers")
        self.assertEqual(msgs[-1]["data"]["answers"][0]["selected"], ["Two or three"])
        # Write a message: typed, Ctrl+Enter sends.
        self.click("#rm-say")
        typed(b, "Also keep it cheap.")
        ctrl_enter(b)
        b.wait("document.getElementById('rm-say').value === ''")
        self.assertEqual(self.roadmap()["messages"][-1]["body"], "Also keep it cheap.")
        # The owner replies (seeded as the run would): the poll shows it.
        rm.say(self.conn(), PROJECT, "Noted: two or three people, low cost.", by=rm.OWNER)
        b.wait("document.getElementById('rm-dialogue').innerText.indexOf('Noted: two or three people') >= 0", 10)
        b.shot("roadmap-dialogue-1440")

    def test_running_and_failed_with_retry(self):
        b = self.load()
        set_run = ("import('/roadmap-data.js').then(m => { m.rm.data.run = %s; "
                   "return import('/core.js').then(c => { c.ui.render(); return true; }); })")
        b.wait(set_run % json.dumps({"state": "running", "started": "2026-11-28T00:00:00Z", "error": None, "can_retry": False,
                                         "activity": "Reading the project…", "queued": True}))
        b.wait("(document.querySelector('#rm-run .rm-run-text') || {}).textContent.indexOf('The product owner is working') === 0")
        b.shot("roadmap-running-1440")
        b.wait(set_run % json.dumps({"state": "failed", "started": None, "error": "The run hit its time limit.",
                                     "can_retry": True}))
        b.wait("!!document.getElementById('rm-retry')")
        text = b.js("document.getElementById('rm-run').innerText")
        self.assertIn("The run hit its time limit.", text)
        self.assertIn("Your vision, messages and goals are saved.", text)
        b.shot("roadmap-failed-1440")
        self.click("#rm-retry")
        # This server may have no run to start (before roadmap-owner-run):
        # the page says so instead of failing.
        b.wait("!document.querySelector('.rm-unavailable').hidden || !document.getElementById('rm-retry')", 5)


class TestOwnerRunInChrome(RoadmapChrome):
    VISION = False

    def test_plan_future_sprints_runs_the_owner(self):
        """With the owner run's route (roadmap-owner-run) and its fake:
        "Plan future sprints" starts it, the page shows it working, then
        its goals and reply arrive with the poll."""
        from pmtool import roadmap as rm
        rm.set_vision(self.conn(), PROJECT, "Phones first, then offline.", by=rm.YOU)
        b = self.load()
        self.click("#rm-plan")
        b.wait("document.querySelectorAll('.rm-group[data-group=proposed] .rm-item').length >= 2", 30)
        b.wait("[...document.querySelectorAll('#rm-dialogue .rm-msg[data-author=owner]')].length >= 1", 30)
        self.assertTrue(all(i["proposed_by"] == "owner" for i in self.roadmap()["items"]))
        b.wait("!document.querySelector('#rm-run .rm-run-status')", 30)  # idle again
        b.shot("roadmap-owner-ran-1440")


class TestReviewInChrome(RoadmapChrome):
    def order(self):
        return [i["title"] for i in self.roadmap()["items"] if i["state"] == "proposed"]

    def test_1_edit(self):
        b = self.load()
        self.click(self.row_sel("Shared boards", ".rm-edit"))
        b.wait("document.activeElement.classList.contains('rm-in-title')")
        typed(b, "Shared boards for teams")  # the title is selected: replaced
        key(b, "Enter", vk=13, text="\r")
        b.wait("document.activeElement.classList.contains('rm-edit')")
        it = self.item("Shared boards for teams")
        self.assertEqual(it["edited_by"], "you")
        self.assertEqual(it["goal"], "Two people, one board.")

    def test_2_reorder_by_keyboard(self):
        b = self.load()
        start = self.order()
        last = start[-1]
        b.js("document.querySelector(%s).focus(), 1" % json.dumps(self.row_sel(last, ".rm-grip")))
        arrow(b, True)
        b.wait("1")
        for _ in range(40):
            if self.order() != start:
                break
            time.sleep(0.05)
        self.assertEqual(self.order()[-2], last)
        b.wait("document.activeElement.classList.contains('rm-grip')")
        # Alt+Shift+Up from anywhere on the goal: to the top of its group.
        b.js("document.querySelector(%s).focus(), 1" % json.dumps(self.row_sel(last, ".rm-edit")))
        arrow(b, True, mods=1 | 8)
        for _ in range(40):
            if self.order()[0] == last:
                break
            time.sleep(0.05)
        self.assertEqual(self.order()[0], last)

    def test_3_reorder_by_drag(self):
        b = self.load()
        start = self.order()
        first, target = start[0], start[-1]
        sel = self.row_sel(first, ".rm-grip")
        b.js("document.querySelector(%s).scrollIntoView({block: 'center'}), 1" % json.dumps(sel))
        x, y = b.center(sel)
        tx, ty = b.center(self.row_sel(target, ".rm-card"))
        b.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        b.cdp.call("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button="left", clickCount=1)
        for i in range(1, 9):
            b.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y + (ty + 20 - y) * i / 8, button="left",
                       buttons=1)
        self.assertTrue(b.js("!document.querySelector('.rm-drop-line').hidden"))
        b.shot("roadmap-drag-1440")
        b.cdp.call("Input.dispatchMouseEvent", type="mouseReleased", x=tx, y=ty + 20, button="left", clickCount=1)
        for _ in range(40):
            if self.order()[-1] == first:
                break
            time.sleep(0.05)
        self.assertEqual(self.order()[-1], first)

    def test_4_remove_and_undo(self):
        b = self.load()
        before = self.order()
        victim = before[1]
        self.click(self.row_sel(victim, ".rm-remove"))
        b.wait("document.getElementById('undo-text').textContent.indexOf('Removed') === 0")
        self.assertEqual(self.item(victim)["state"], "removed")
        b.wait("!!document.querySelector('.rm-removed:not([hidden])')")
        self.click("#undo-btn")
        for _ in range(60):
            if self.order() == before:
                break
            time.sleep(0.05)
        self.assertEqual(self.order(), before)  # back in its place

    def test_5_approve_then_approve_all(self):
        b = self.load()
        one = self.order()[0]
        self.click(self.row_sel(one, ".rm-approve"))
        b.wait("document.activeElement.classList.contains('rm-unapprove')")
        self.assertEqual(self.item(one)["state"], "approved")
        # In the "Waiting for the PM to plan" group (no badge on the card),
        # saying whether the PM has seen it.
        self.assertEqual(b.js(self.row(one) + ".closest('.rm-group').dataset.group"), "approved")
        self.assertIn("Not seen by the PM yet", b.js(self.row(one) + ".innerText"))
        n = len(self.order())
        self.assertEqual(b.js("document.getElementById('rm-approve-all').textContent"), "Approve all %d" % n)
        self.click("#rm-approve-all")
        for _ in range(40):
            if not self.order():
                break
            time.sleep(0.05)
        self.assertEqual(self.order(), [])
        b.wait("document.getElementById('undo-text').textContent.indexOf('Approved') === 0")
        b.shot("roadmap-approved-1440")

    def test_6_planned_state(self):
        from pmtool import roadmap as rm
        b = self.load()
        it = [i for i in self.roadmap()["items"] if i["state"] == "approved"][0]
        rm.mark_planned(self.conn(), PROJECT, it["id"], "Later", by=rm.YOU)
        b.wait("[...document.querySelectorAll('.rm-group[data-group=planned] .rm-item')].some(n => "
               "n.innerText.indexOf(%s) >= 0 && n.innerText.indexOf('Sprint Later') >= 0)" % json.dumps(it["title"]), 10)
        self.assertTrue(b.js("!!document.querySelector('.rm-group[data-group=planned] .goal-open')"))


class TestPollWhileTypingInChrome(RoadmapChrome):
    def test_typed_text_and_focus_survive_polls(self):
        from pmtool import roadmap as rm
        b = self.load()
        # The edit form of one goal.
        self.click(self.row_sel("Offline board", ".rm-edit"))
        b.wait("document.activeElement.classList.contains('rm-in-title')")
        key(b, "End", vk=35)
        typed(b, " and sync")
        rm.add_item(self.conn(), PROJECT, "A goal from the owner", by=rm.OWNER)
        b.wait("document.body.innerText.indexOf('A goal from the owner') >= 0", 10)
        self.assertEqual(b.js("document.activeElement.value"), "Offline board and sync")
        key(b, "Escape", vk=27)
        # The message box.
        self.click("#rm-say")
        typed(b, "half a thou")
        rm.say(self.conn(), PROJECT, "Another owner note.", by=rm.OWNER)
        b.wait("document.getElementById('rm-dialogue').innerText.indexOf('Another owner note.') >= 0", 10)
        self.assertEqual(b.js("document.activeElement.id"), "rm-say")
        self.assertEqual(b.js("document.activeElement.value"), "half a thou")
        typed(b, "ght")
        self.assertEqual(b.js("document.activeElement.value"), "half a thought")


class TestWidthsInChrome(RoadmapChrome):
    def test_three_widths_light_and_dark(self):
        b = self.b
        for w, h in ((1440, 900), (1024, 800), (390, 844)):
            for mode in ("light", "dark"):
                with self.subTest(w=w, mode=mode):
                    b.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": mode}])
                    self.load(w, h)
                    self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"))
                    wide = b.js("[...document.querySelectorAll('#roadmap-view *')].filter(n => "
                                "n.getBoundingClientRect().right > innerWidth + 1 && n.getClientRects().length)"
                                ".map(n => n.className)")
                    self.assertEqual(wide, [])
                    side = b.js("(() => { const a = document.getElementById('rm-dialogue').getBoundingClientRect(),"
                                " m = document.querySelector('.rm-main').getBoundingClientRect(); return a.left >= m.right; })()")
                    self.assertEqual(side, w >= 1024)
                    b.shot("roadmap-%d-%s" % (w, mode))
        b.cdp.call("Emulation.setEmulatedMedia", features=[])


class TestHeaderInChrome(RoadmapChrome):
    """One header row on every view with the Roadmap link in it, at the
    widths the header tests check, mouse and touch, widest counts."""

    def test_one_row_everywhere(self):
        b = self.b
        shown = "(n => !!n && n.getClientRects().length > 0)(document.getElementById('nav-roadmap'))"
        for touch in (False, True):
            for w in (641, 768, 1024, 1280, 1366, 1440, 1600, 1720, 1840, 1920):
                for path in ("/", "/squads", "/inbox", "/insights", "/roadmap"):
                    with self.subTest(touch=touch, w=w, path=path):
                        b.size(w, 900, touch=touch)
                        b.open(path + "?project=" + PROJECT)
                        b.js(BIG_COUNTS)
                        time.sleep(0.1)
                        self.assertEqual(b.js(HEADER_ROWS), {"rows": 1, "overflow": False})
                        # From 1024 px on every view (the header's rule for view
                        # links, nav-room.js); below, on its own page.
                        self.assertEqual(b.js(shown), path == "/roadmap" or w >= 1024)
        # Simple view leaves room for it from 1024 px.
        b.size(1024, 900)
        b.open("/?project=" + PROJECT)
        b.js("document.documentElement.setAttribute('data-simple', ''), 1")
        b.js(BIG_COUNTS)
        self.assertTrue(b.js(shown))
        self.assertEqual(b.js(HEADER_ROWS), {"rows": 1, "overflow": False})
        b.js("document.documentElement.removeAttribute('data-simple'), 1")
        b.size(390, 844, touch=True)
        for path in ("/", "/roadmap"):
            b.open(path + "?project=" + PROJECT)
            self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"))
            self.assertEqual(b.js(shown), path == "/roadmap")


if __name__ == "__main__":
    unittest.main()
