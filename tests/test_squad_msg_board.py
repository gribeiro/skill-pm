"""A squad's message thread on the board (squad-msg-board): the side sheet
(squad-thread.js, squad-thread-form.js, squad-thread-data.js), its entry
points (squad-thread-entry.js: the squad card, the crumb, the leads'
questions under Needs you) and GET /api/squads/<p>/<name>/delivery
(pmtool/routes/squad_delivery.py). Static and API checks always run; the
Chrome checks need PM_BROWSER_TESTS=1 (and Chrome) and drive the page with
real key and mouse events; PM_SHOTS_DIR=<dir> keeps their screenshots."""
import json
import os
import time
import uuid
import unittest
from unittest import mock

from pmtool import db, squad_messages as sm, squads
from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser
from tests.test_server import ServerTestCase

read = board_files.read
MODULES = ("squad-thread.js", "squad-thread-data.js", "squad-thread-form.js", "squad-thread-entry.js")
CSS = "css/810-squad-messages.css"
QUESTION = {"questions": [{"header": "Footer", "question": "Keep the old footer links?",
                           "options": [{"label": "Keep", "description": "as they are"},
                                       {"label": "Drop"}]}]}


class TestStatic(unittest.TestCase):
    def test_modules_are_served_and_small(self):
        for name in MODULES:
            with self.subTest(name=name):
                self.assertIn(name, board_files.MODULES)
                js = read(name)
                self.assertTrue(js.startswith("// PM local board: "), name)
                self.assertLessEqual(len(js.splitlines()), 400, name)
        feats = board_files.features()
        for name in ("squad-thread", "squad-thread-form", "squad-thread-entry"):
            self.assertIn(name, feats)

    def test_wait_words_come_from_request_wait(self):
        self.assertIn('import { span } from "/request-wait.js";', read("squad-thread-data.js"))
        js = read("squad-thread-data.js")
        for text in ('"Waiting for the lead for "', '"The lead last checked "', '"Read by the lead"',
                     '"Not read by the lead yet"', "can't be reached"):
            self.assertIn(text, js)

    def test_squads_js_is_untouched(self):
        self.assertNotIn("sq-card-btn", read("squads.js"))

    def test_stylesheet_uses_tokens_only(self):
        from pmtool import board_assets
        self.assertIn("/" + CSS, board_assets.stylesheets())
        css = read(CSS)
        self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b")
        self.assertNotRegex(css, r"rgba?\(|hsla?\(")
        self.assertNotRegex(css, r"font-size:\s*\d")
        self.assertNotRegex(css, r"border-radius:\s*[1-9]\d*(px|r?em)")
        self.assertNotRegex(css, r"text-transform:\s*uppercase")
        self.assertEqual(css.count("{"), css.count("}"))

    def test_changelog_fragment(self):
        from tests.changelog_entry import entry
        self.assertIn("squad", entry("squad-msg-board"))


class TestDeliveryApi(ServerTestCase):
    def setUp(self):
        super().setUp()
        conn = db.connect()
        self.addCleanup(conn.close)
        squads.add_squad(conn, "alpha", "web", goal="w")
        self.conn = conn

    def test_marks_times_and_lead_state(self):
        base = "/api/squads/alpha/web/delivery"
        d = self.get(base)
        self.assertEqual((d["squad"], d["reads"], d["read_at"]),
                         ("web", {"you": 0, "pm": 0, "lead": 0}, {"you": None, "pm": None, "lead": None}))
        self.assertEqual(d["lead"], {"state": "idle", "alive": False, "status": "idle"})
        sm.say(self.conn, "alpha", "web", "Do the nav first", by=sm.YOU)
        sm.mark_read(self.conn, "alpha", "web", sm.LEAD)
        d = self.get(base)
        self.assertEqual(d["reads"]["lead"], 1)
        self.assertRegex(d["read_at"]["lead"], r"^\d{4}-\d\d-\d\dT")
        self.assertIsNone(d["read_at"]["you"])
        # A GET never marks: your mark is still 0.
        self.assertEqual(self.get("/api/squads/alpha/web/messages")["reads"]["you"], 0)
        squads.update_squad(self.conn, "alpha", "web", lead_pid=4242, status="running")
        with mock.patch.object(squads, "lead_check", return_value=(True, True)):
            self.assertEqual(self.get(base)["lead"]["state"], "running")
        with mock.patch.object(squads, "lead_check", return_value=(False, True)):
            self.assertEqual(self.get(base)["lead"]["state"], "stopped")

    def test_a_write_says_what_it_did_for_the_lead(self):
        d = self.post("/api/squads/alpha/web/messages", {"body": "Do the nav first"}, 201)
        self.assertEqual((d["lead"], d["thread"]["lead"]), ("none", "none"))
        sm.ask(self.conn, "alpha", "web", QUESTION)
        d = self.post("/api/squads/alpha/web/answers", {"answers": [{"selected": ["Drop"], "other": ""}]}, 201)
        self.assertEqual(d["lead"], "none")
        self.assertNotIn("lead", self.post("/api/squads/alpha/web/read", {}))

    def test_errors(self):
        self.assertEqual(self.request("GET", "/api/squads/alpha/nope/delivery")[0].status, 404)
        self.assertEqual(self.request("GET", "/api/squads/nope/web/delivery")[0].status, 404)


# ------------------------------------------------------------ Chrome

PROJECT = "demo"


def seed(conn):
    """Squad web: you, the PM and the lead wrote; the lead read up to the
    PM's message and asks you a question. Squad core: one PM note."""
    p = PROJECT
    sm.say(conn, p, "web", "Do the nav before the footer.", by=sm.YOU)
    sm.say(conn, p, "web", "The user wants this sprint closed by Friday.", by=sm.PM)
    sm.mark_read(conn, p, "web", sm.LEAD)
    sm.say(conn, p, "web", "OK: nav first, footer after.", by=sm.LEAD)
    sm.ask(conn, p, "web", QUESTION)
    sm.say(conn, p, "core", "Keep the CLI output stable.", by=sm.PM)


def key(b, k, code=None, vk=0, mods=0, text=None):
    params = dict(key=k, code=code or k, windowsVirtualKeyCode=vk, modifiers=mods)
    down = dict(params, type="keyDown")
    if text:
        down["text"] = text
    b.cdp.call("Input.dispatchKeyEvent", **down)
    b.cdp.call("Input.dispatchKeyEvent", type="keyUp", **params)


def ctrl_enter(b):
    key(b, "Enter", vk=13, mods=2, text="\r")


def typed(b, text):
    b.cdp.call("Input.insertText", text=text)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class SquadThreadChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=16, prepare=seed)

    def conn(self):
        c = db.connect(self.b.db_path)
        self.addCleanup(c.close)
        return c

    def thread(self, name="web"):
        return sm.view(self.conn(), PROJECT, name)

    def load(self, path="/squads", w=1440, h=900):
        b = self.b
        b.size(w, h)
        b.open(path + ("&" if "?" in path else "?") + "project=" + PROJECT)
        b.wait("!!document.querySelector('.sq-btn:not([hidden]), #sq-asks:not([hidden])') || "
               "(!!document.getElementById('board').children.length && location.pathname === '/')", 8)
        time.sleep(0.2)
        return b

    def click(self, sel):
        self.b.js("document.querySelector(%s).scrollIntoView({block: 'center'}), 1" % json.dumps(sel))
        time.sleep(0.05)
        self.b.click(*self.b.center(sel))

    def sheet_text(self):
        return self.b.js("document.getElementById('sq-thread').innerText")

    def close_sheet(self):
        key(self.b, "Escape", vk=27)
        self.b.wait("!document.getElementById('sq-thread').open")


class TestThreadInChrome(SquadThreadChrome):
    def test_1_card_counts_open_read_and_receipts(self):
        b = self.load()
        card = '.squad-card[data-squad="web"] .sq-card-btn'
        # Unread on Messages only; the lead's question is the row's state
        # (squads-list-rows: "Waiting for you", with Answer), not a badge here.
        self.assertEqual(b.js("document.querySelector(%s).innerText.replace(/\\s+/g, ' ').trim()" % json.dumps(card)),
                         "Messages 3 new")
        self.assertEqual(b.js("document.querySelector(%s).getAttribute('aria-label')" % json.dumps(card)),
                         "Messages with squad web, 3 new")
        self.assertEqual(b.js("document.querySelector('.squad-card[data-squad=\"web\"] .sq-word').textContent"),
                         "Waiting for you")
        self.assertEqual(b.js("document.querySelector('.squad-card[data-squad=\"web\"] .sq-act').textContent"),
                         "Answer")
        b.shot("squads-card-1440")
        self.click(card)
        b.wait("document.getElementById('sq-thread').open && !!document.querySelector('#sq-msgs .sq-msg[data-id]')")
        text = self.sheet_text()
        for want in ("Messages with squad web", "Do the nav before the footer.", "OK: nav first, footer after.",
                     "The lead asks you", "Keep the old footer links?", "The lead has read every message",
                     "The lead last checked", "Not started"):
            self.assertIn(want, text)
        receipts = b.js("[...document.querySelectorAll('#sq-msgs .sq-receipt')].map(n => n.textContent)")
        self.assertEqual(receipts, ["Read by the lead", "Read by the lead"])
        # Opened with a question waiting: focus is on its first choice.
        b.wait("document.activeElement.name === 'sq-q0'")
        # Open and scrolled to its end: read for you.
        end = time.monotonic() + 5
        while self.thread()["reads"]["you"] != 4 and time.monotonic() < end:
            time.sleep(0.1)
        self.assertEqual(self.thread()["reads"]["you"], 4)
        time.sleep(0.4)
        b.shot("thread-1440")
        self.close_sheet()
        # Focus goes back to the card's button; its count is gone.
        self.assertEqual(b.js("document.activeElement.dataset.squad"), "web")
        b.wait("document.querySelector(%s).innerText.indexOf('new') < 0" % json.dumps(card))

    def test_2_write_then_a_lead_reply_arrives_by_poll(self):
        b = self.load()
        self.click('.squad-card[data-squad="core"] .sq-card-btn')
        b.wait("document.activeElement.id === 'sq-say'")
        typed(b, "Also: no new colours.")
        ctrl_enter(b)
        b.wait("document.getElementById('sq-say').value === ''")
        t = self.thread("core")
        self.assertEqual((t["messages"][-1]["body"], t["messages"][-1]["author"]), ("Also: no new colours.", "you"))
        b.wait("[...document.querySelectorAll('#sq-msgs .sq-receipt')].pop().textContent === 'Not read by the lead yet'")
        self.assertIn("Waiting for the lead for less than a minute", self.sheet_text())
        self.assertIn("The lead hasn't checked the thread yet", self.sheet_text())
        # The lead reads it and replies (as pm squad thread / say would).
        c = self.conn()
        sm.mark_read(c, PROJECT, "core", sm.LEAD)
        sm.say(c, PROJECT, "core", "Understood: no new colours.", by=sm.LEAD)
        b.wait("document.getElementById('sq-thread').innerText.indexOf('Understood: no new colours.') >= 0", 10)
        b.wait("[...document.querySelectorAll('#sq-msgs .sq-receipt')].pop().textContent === 'Read by the lead'", 5)
        b.wait("document.getElementById('announcer').textContent === 'The lead of squad core replied'", 3)
        self.assertIn("The lead has read every message", self.sheet_text())
        self.assertIn("The lead last checked just now", self.sheet_text())
        self.close_sheet()

    def test_3_answer_the_question_by_keyboard_from_the_board(self):
        # The lead's question is a row of Needs you (needs-you-simple-ask),
        # answered there in place; no separate "Squad leads ask you" strip.
        b = self.load("/")
        sel = '.needs-row[data-key="squad:web"]'
        b.wait("!!document.querySelector(%s)" % json.dumps(sel), 8)
        if b.js("!!document.getElementById('needs-more') && document.getElementById('needs-more')"
                ".getAttribute('aria-expanded') === 'false'"):
            self.click("#needs-more")  # "Show all N": the lead's row is after the tasks
        self.assertFalse(b.js("!!document.getElementById('sq-asks')"))
        self.assertIn("The lead of squad web asks: Keep the old footer links?",
                      b.js("document.getElementById('needs-strip').innerText"))
        b.shot("board-asks-1440")
        b.js("document.querySelector(%s).focus(), 1" % json.dumps(sel))
        key(b, "2", code="Digit2", vk=50, text="2")
        b.wait("document.activeElement.classList.contains('needs-send')")
        self.assertEqual(b.js("document.querySelector('.is-open input:checked').value"), "Drop")
        key(b, "Enter", vk=13, text="\r")
        b.wait("!document.querySelector(%s)" % json.dumps(sel), 8)
        t = self.thread()
        self.assertEqual(t["messages"][-1]["kind"], "answer")
        self.assertEqual(t["messages"][-1]["data"]["answers"][0]["selected"], ["Drop"])
        self.assertIsNone(t["question"])

    def test_4_typed_text_and_focus_survive_polls(self):
        b = self.load("/squad/web")
        self.click(".sq-crumb-btn")
        b.wait("document.getElementById('sq-thread').open")
        b.js("document.getElementById('sq-say').focus(), 1")
        typed(b, "half a thou")
        sm.say(self.conn(), PROJECT, "web", "Another lead note.", by=sm.LEAD)
        b.wait("document.getElementById('sq-thread').innerText.indexOf('Another lead note.') >= 0", 10)
        self.assertEqual(b.js("document.activeElement.id"), "sq-say")
        typed(b, "ght")
        self.assertEqual(b.js("document.activeElement.value"), "half a thought")
        # The draft is kept when the sheet closes and opens again.
        self.close_sheet()
        self.click(".sq-crumb-btn")
        b.wait("document.getElementById('sq-thread').open")
        self.assertEqual(b.js("document.getElementById('sq-say').value"), "half a thought")
        b.js("document.getElementById('sq-say').value = ''; sessionStorage.clear(), 1")
        self.close_sheet()

    def launched(self, name, status):
        """Squad `name` as if its lead had been launched (a session id and
        a pid that is no claude), back to never launched afterwards."""
        squads.update_squad(self.conn(), PROJECT, name, lead_session=str(uuid.uuid4()), lead_pid=4242,
                            status=status)
        self.addCleanup(lambda: squads.update_squad(self.conn(), PROJECT, name, lead_session=None,
                                                    lead_pid=None, status="idle"))

    def test_5_lead_states_from_the_thread(self):
        """The thread's own `lead` and `notices` (docs/squad-messages.md
        12.5): running, stopped, a woken notice in its place."""
        self.launched("web", "running")
        b = self.load("/squad/web")
        with mock.patch.object(squads, "lead_check", return_value=(True, True)):
            self.assertEqual(self.thread_lead("web"), "running")
            self.click(".sq-crumb-btn")
            b.wait("document.getElementById('sq-lead').innerText.indexOf('Running') >= 0", 5)
            self.assertIn("The lead is running and reads new messages between tasks.", self.sheet_text())
            self.close_sheet()
        squads.update_squad(self.conn(), PROJECT, "web", status="stopped")
        with mock.patch.object(squads, "lead_check", return_value=(False, True)):
            c = self.conn()
            last = sm.view(c, PROJECT, "web")["last_id"]
            sq = squads.get_squad(c, PROJECT, "web")
            db.log_event(c, PROJECT, "squad_wake", None, {"squad": "web", "squad_id": sq["id"], "ok": True, "by": "you",
                                                          "first": last, "upto": last, "after": last})
            self.assertEqual(self.thread_lead("web"), "stopped")
            self.click(".sq-crumb-btn")
            b.wait("document.getElementById('sq-lead').innerText.indexOf('Stopped') >= 0", 5)
            self.assertIn("The lead is stopped: your next message wakes it up to read the thread.", self.sheet_text())
            b.wait("!!document.querySelector('.sq-notice[data-kind=\"woken\"]')", 5)
            self.assertEqual(b.js("document.querySelector('.sq-notice[data-kind=\"woken\"] .sq-notice-text')"
                                  ".textContent"), "Woke the lead with message #%d." % last)
            self.assertEqual(b.js("document.querySelector('.sq-notice').previousElementSibling.dataset.id"), str(last))
            self.close_sheet()

    def test_6_sending_wakes_a_stopped_lead_that_cant_be_reached(self):
        """A board message to a stopped lead starts pm squad wake (the
        POST's `lead` is "waking"); with no claude to resume (PM_CLAUDE_BIN
        is a missing file, never a real claude), the wake fails and the
        thread says the lead can't be reached, with its notice."""
        import subprocess
        from pmtool import squad_runtime
        self.launched("core", "stopped")
        # The lead's last run was in a git checkout, as a launched lead's
        # is (pm squad wake resumes it there).
        repo = os.path.join(self.b.tmp, "core-repo")
        os.makedirs(repo, exist_ok=True)
        subprocess.run(["git", "init", "-q", repo], check=True)
        subprocess.run(["git", "-C", repo, "-c", "user.email=t@example.invalid", "-c", "user.name=t", "commit", "-q",
                        "--allow-empty", "-m", "init"], check=True)
        squad_runtime.write_state(PROJECT, "core", {"cwd": repo})
        self.addCleanup(squad_runtime.write_state, PROJECT, "core", {})
        b = self.load("/squad/core")
        missing = os.path.join(self.b.tmp, "no-claude-here")
        with mock.patch.dict(os.environ, {"PM_CLAUDE_BIN": missing}):
            self.click(".sq-crumb-btn")
            b.wait("document.activeElement.id === 'sq-say'")
            typed(b, "Wake up and read this.")
            ctrl_enter(b)
            b.wait("document.getElementById('announcer').textContent.indexOf('being woken up') >= 0", 5)
            self.assertEqual(b.js("document.getElementById('announcer').textContent"),
                             "Sent to squad core: its lead had stopped and is being woken up to read it")
            b.wait("document.getElementById('sq-lead').innerText.indexOf(\"Can't be reached\") >= 0", 30)
        self.assertTrue(b.js("!!document.querySelector('#sq-lead .req-wait.is-alert')"))
        b.wait("!!document.querySelector('.sq-notice[data-kind=\"wake_failed\"]')", 5)
        note = b.js("document.querySelector('.sq-notice[data-kind=\"wake_failed\"] .sq-notice-text').textContent")
        self.assertTrue(note.startswith("The lead could not be woken: "), note)
        self.assertIn("The lead could not be woken, so nobody has read your messages yet. Your next message tries "
                      "again, or run pm squad wake core.", b.js("document.getElementById('sq-lead').innerText"))
        self.assertIn("Waiting for the lead for less than a minute", self.sheet_text())
        self.assertEqual([m["body"] for m in self.thread("core")["messages"]][-1], "Wake up and read this.")
        time.sleep(0.4)
        b.shot("thread-unreachable-1440")
        self.close_sheet()

    def thread_lead(self, name):
        from pmtool import squad_reach
        c = self.conn()
        return squad_reach.extend(c, PROJECT, sm.view(c, PROJECT, name))["lead"]


class TestWidthsInChrome(SquadThreadChrome):
    def test_three_widths_light_and_dark(self):
        b = self.b
        for w, h in ((1440, 900), (1024, 800), (390, 844)):
            for mode in ("light", "dark"):
                with self.subTest(w=w, mode=mode):
                    b.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": mode}])
                    self.load("/squads", w, h)
                    self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"))
                    b.shot("squads-%d-%s" % (w, mode))
                    self.click('.squad-card[data-squad="web"] .sq-card-btn')
                    b.wait("document.getElementById('sq-thread').open && !!document.querySelector('#sq-msgs .sq-msg')")
                    time.sleep(0.3)
                    wide = b.js("[...document.querySelectorAll('#sq-thread *')].filter(n => "
                                "n.getBoundingClientRect().right > innerWidth + 1 && n.getClientRects().length)"
                                ".map(n => n.className)")
                    self.assertEqual(wide, [])
                    small = b.js("[...document.querySelectorAll('#sq-thread button, #sq-thread textarea')]"
                                 ".filter(n => n.getClientRects().length && n.getBoundingClientRect().height < 24)"
                                 ".map(n => n.textContent)")
                    self.assertEqual(small, [])
                    b.shot("thread-%d-%s" % (w, mode))
                    self.close_sheet()
                    self.load("/", w, h)
                    self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"))
                    b.shot("board-%d-%s" % (w, mode))
        b.cdp.call("Emulation.setEmulatedMedia", features=[])


class TestThemesInChrome(SquadThreadChrome):
    """Every theme (its fonts, sizes, corners): the sheet and the card
    button fit 1440 and 390 with no overflow and 24 px targets."""

    def test_every_theme(self):
        from pmtool import themes
        b = self.b
        for tid in themes.theme_ids():
            for w, h in ((1440, 900), (390, 844)):
                with self.subTest(theme=tid, w=w):
                    b.size(w, h)
                    b.open("/squads?project=" + PROJECT)
                    b.js("localStorage.setItem('pm-theme-name', %s), 1" % json.dumps(tid))
                    self.load("/squads", w, h)
                    self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"))
                    self.click('.squad-card[data-squad="web"] .sq-card-btn')
                    b.wait("document.getElementById('sq-thread').open && !!document.querySelector('#sq-msgs .sq-msg[data-id]')")
                    time.sleep(0.35)  # the sheet's slide-in
                    wide = b.js("[...document.querySelectorAll('#sq-thread *')].filter(n => "
                                "n.getBoundingClientRect().right > innerWidth + 1 && n.getClientRects().length)"
                                ".map(n => n.className)")
                    self.assertEqual(wide, [])
                    small = b.js("[...document.querySelectorAll('#sq-thread button, #sq-thread textarea, .sq-btn')]"
                                 ".filter(n => n.getClientRects().length && n.getBoundingClientRect().height < 24)"
                                 ".map(n => n.textContent)")
                    self.assertEqual(small, [])
                    if tid in ("greenbar", "solarized") and w == 390:
                        b.shot("theme-%s-%d" % (tid, w))
                    self.close_sheet()
        b.js("localStorage.removeItem('pm-theme-name'), 1")


if __name__ == "__main__":
    unittest.main()
