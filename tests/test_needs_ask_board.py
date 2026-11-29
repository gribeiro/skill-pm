"""Needs you as questions on the board (needs-you-simple-ask): the strip's
rows (needs.js, needs-rows.js), the question form (needs-ask.js) and its
data (needs-ask-data.js). Static checks always run; the Chrome checks need
PM_BROWSER_TESTS=1 (and Chrome) and drive the page with real key and mouse
events at 390, 1024 and 1440 px, light and dark; PM_SHOTS_DIR=<dir> keeps
their screenshots. The rules behind it are in tests/test_needs_ask.py."""
import json
import os
import time
import unittest
from unittest import mock

from pmtool import assistant, db, needs_ask as na, squad_messages as sm
from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser

read = board_files.read
MODULES = ("needs.js", "needs-rows.js", "needs-ask.js", "needs-ask-data.js")
CSS = "css/830-needs-ask.css"
P = "demo"
LAYOUT = {"questions": [{"header": "Layout", "question": "Cards or a list for the inbox?",
                         "options": [{"label": "Cards", "description": "Like the board: one card per item"},
                                     {"label": "List", "description": "Denser: one line per item"}]}]}
FOOTER = {"questions": [{"header": "Footer", "question": "Keep the old footer links?",
                         "options": [{"label": "Keep", "description": "As they are"},
                                     {"label": "Drop", "description": "Remove them"}]}]}


class TestStatic(unittest.TestCase):
    def test_modules_are_served_and_small(self):
        feats = board_files.features()
        for name in MODULES:
            with self.subTest(name=name):
                self.assertIn(name, board_files.MODULES)
                js = read(name)
                self.assertTrue(js.startswith("// PM local board: "), name)
                self.assertLessEqual(len(js.splitlines()), 400, name)
        for name in ("needs-ask", "needs-ask-data"):
            self.assertIn(name, feats)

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

    def test_words_from_the_users_side(self):
        js = read("needs-rows.js") + read("needs-ask.js")
        for text in ('" asks:"', '"Send answer"', '"Keep the work"', '"Not read yet"', '"Undo"',
                     "Nothing is sent until you press Send answer.", "Nothing else needs you."):
            self.assertIn(text, js)

    def test_shortcuts_and_lead_strip_gone(self):
        page = board_files.served("index.html")
        self.assertIn("Pick that choice (on a row, it opens the question with it picked)", page)
        self.assertNotIn("paintAsks", read("squad-thread-entry.js"))

    def test_changelog_fragment(self):
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "changes",
                            "needs-you-simple-ask.md")
        with open(path, encoding="utf-8") as f:
            self.assertIn("Needs you", f.read())


# ------------------------------------------------------------ Chrome

def seed(conn):
    """One item of every kind, in the active sprint; the demo's own
    needs-you tasks are closed so the list is exactly these."""
    S = db.active_sprint(conn, P)["name"]
    for t in db.list_tasks(conn, P):
        if db.needs_you(t):
            db.update_task(conn, P, t["slug"], status="done")
    db.add_task(conn, P, "n-rev", "Merge the nav", sprint=S, priority="P0")
    db.update_task(conn, P, "n-rev", status="review", owner="you", branch="pm/n-rev")
    db.add_task(conn, P, "n-drop", "Old export", sprint=S, priority="P2")
    db.update_task(conn, P, "n-drop", status="review", owner="you", branch="pm/n-drop")
    db.add_task(conn, P, "n-blk", "Accent colour", sprint=S, priority="P1")
    db.update_task(conn, P, "n-blk", status="blocked", owner="you", notes="Violet or green for the accent?")
    db.add_task(conn, P, "n-mine", "Renew the domain", sprint=S, priority="P2", owner="you")
    db.add_task(conn, P, "n-ask", "Inbox layout", sprint=S, priority="P1")
    na.ask(conn, P, "n-ask", LAYOUT)
    db.add_task(conn, P, "n-esc", "web-xs-auth: login flow", sprint=S, priority="P1", owner="you",
                detail="From squad web: password or magic link?")
    sm.ask(conn, P, "web", FOOTER)
    rid = assistant.submit(conn, P, "Tidy the inbox", assistant=False)["request"]["id"]
    assistant._say(conn, P, rid, "assistant", {"kind": "questions", "round": 1,
                                               "questions": assistant.clean_questions(LAYOUT)["questions"]})
    conn.execute("UPDATE requests SET status = 'working' WHERE id = ?", (rid,))
    conn.commit()


def key(b, k, vk=0, text=None, code=None):
    params = dict(key=k, code=code or k, windowsVirtualKeyCode=vk, modifiers=0)
    down = dict(params, type="keyDown")
    if text:
        down["text"] = text
    b.cdp.call("Input.dispatchKeyEvent", **down)
    b.cdp.call("Input.dispatchKeyEvent", type="keyUp", **params)


def digit(b, n):
    key(b, str(n), vk=48 + n, text=str(n), code="Digit%d" % n)


def enter(b):
    key(b, "Enter", vk=13, text="\r")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestNeedsAskInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=6, prepare=seed)

    def conn(self):
        c = db.connect(self.b.db_path)
        self.addCleanup(c.close)
        return c

    def task(self, slug):
        return db.get_task(self.conn(), P, slug)

    def load(self, w, mode):
        b = self.b
        b.size(w, 900)
        b.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": mode}])
        b.open("/?project=" + P)
        b.js("sessionStorage.setItem('pm-needs-expanded', '1'), 1")
        b.open("/?project=" + P)
        b.wait("document.querySelectorAll('#needs-list .needs-q').length >= 1", 10)
        time.sleep(0.3)
        self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"), "overflow at %d %s" % (w, mode))
        return b

    def row(self, slug):
        return '.needs-row[data-id="%s--%s"]' % (P, slug)

    def click(self, sel):
        self.b.js("document.querySelector(%s).scrollIntoView({block: 'center'}), 1" % json.dumps(sel))
        time.sleep(0.05)
        self.b.click(*self.b.center(sel))

    def shot(self, name):
        self.b.shot(name)

    def gone(self, slug):
        self.b.wait("!document.querySelector(%s)" % json.dumps(self.row(slug)), 8)

    def keys(self):
        return self.b.js("[...document.querySelectorAll('#needs-list > li > .needs-row')].map(n => n.dataset.key || n.dataset.id)")

    def test_1_every_kind_reads_as_a_question_and_the_header_counts_them(self):
        b = self.load(1440, "light")
        text = b.js("document.getElementById('needs-strip').innerText")
        for want in ("The PM asks: Violet or green for the accent?", "The PM asks: Merge this?",
                     "The PM asks: Cards or a list for the inbox?", "The PM asks: This is yours: what next?",
                     "The PM asks: Squad web needs a decision: web-xs-auth: login flow",
                     "Squad web's lead asks: Keep the old footer links?",
                     "The assistant, on your request #1 asks: Cards or a list for the inbox?"):
            self.assertIn(want, text)
        n = len(self.keys())
        self.assertEqual(n, 8)
        self.assertEqual(b.js("document.getElementById('needs-count').textContent"), "8")
        self.assertEqual(b.js("document.querySelector('#needs-strip .count').textContent"), "8")
        self.shot("needs-1440-light")

    def test_2_review_merge_it_by_number_and_enter_then_undo_by_mouse(self):
        b = self.load(1024, "dark")
        b.js("document.querySelector(%s).focus(), 1" % json.dumps(self.row("n-rev")))
        digit(b, 1)
        b.wait("document.activeElement.classList.contains('needs-send')")
        self.assertEqual(b.js("document.querySelector('.is-open .needs-said').textContent"), "The PM merges it.")
        self.shot("needs-1024-dark-open")
        enter(b)
        self.gone("n-rev")
        t = self.task("n-rev")
        self.assertEqual((t["status"], t["owner"]), ("review", "pm"))
        b.wait("document.querySelector('.needs-sent') && document.querySelector('.needs-sent').innerText"
               ".indexOf('Sent to the PM: Merge it on Merge the nav. Not read yet') >= 0", 5)
        b.wait("document.getElementById('needs-count').textContent === '7'")
        self.shot("needs-1024-dark-sent")
        self.click('.needs-sent-row[data-key="task:n-rev"] .needs-undo')
        b.wait("!!document.querySelector(%s)" % json.dumps(self.row("n-rev")), 8)
        self.assertEqual(self.task("n-rev")["owner"], "you")

    def test_3_blocked_answer_by_mouse_with_words_at_390(self):
        b = self.load(390, "light")
        self.click('.needs-row[data-id="%s--n-blk"] ~ .needs-line .needs-choice' % P)
        b.wait("document.activeElement.classList.contains('ask-other')")
        b.cdp.call("Input.insertText", text="Violet")
        self.shot("needs-390-light-open")
        self.click(".is-open .needs-send")
        self.gone("n-blk")
        t = self.task("n-blk")
        self.assertEqual((t["status"], t["owner"]), ("backlog", "pm"))
        self.assertIn("Your answer: Violet", t["notes"])

    def test_4_yours_keep_it_by_keys_at_390_dark(self):
        b = self.load(390, "dark")
        b.js("document.querySelector(%s).focus(), 1" % json.dumps(self.row("n-mine")))
        enter(b)  # opens the question
        b.wait("document.activeElement.type === 'radio'")
        digit(b, 3)
        enter(b)
        self.gone("n-mine")
        self.assertEqual(self.task("n-mine")["owner"], "you")
        self.shot("needs-390-dark")

    def test_5_structured_ask_and_escalation_at_1440_dark(self):
        b = self.load(1440, "dark")
        self.click('.needs-row[data-id="%s--n-ask"] ~ .needs-line .needs-choice:nth-child(2)' % P)
        b.wait("document.activeElement.classList.contains('needs-send')")
        self.assertEqual(b.js("document.querySelector('.is-open input:checked').value"), "List")
        self.click(".is-open .needs-send")
        self.gone("n-ask")
        self.assertIn("Your answer to “Cards or a list for the inbox?”: List", self.task("n-ask")["notes"])
        b.js("document.querySelector(%s).focus(), 1" % json.dumps(self.row("n-esc")))
        digit(b, 2)
        b.wait("document.activeElement.classList.contains('needs-send')")
        enter(b)
        self.gone("n-esc")
        self.assertEqual(self.task("n-esc")["owner"], "pm")
        self.shot("needs-1440-dark")

    def test_6_drop_the_work_asks_first_at_1024_light(self):
        b = self.load(1024, "light")
        b.js("document.querySelector(%s).focus(), 1" % json.dumps(self.row("n-drop")))
        digit(b, 3)
        enter(b)
        b.wait("!document.querySelector('.is-open .needs-confirm').hidden")
        self.assertIn("Drop the unmerged work on pm/n-drop?", b.js("document.querySelector('.is-open .needs-confirm').innerText"))
        self.assertEqual(b.js("document.activeElement.textContent"), "Keep the work")
        self.shot("needs-1024-light-confirm")
        enter(b)
        b.wait("document.querySelector('.is-open .needs-confirm').hidden")
        self.assertEqual(self.task("n-drop")["owner"], "you")
        b.js("document.querySelector('.is-open .needs-send').focus(), 1")
        enter(b)
        b.wait("!document.querySelector('.is-open .needs-confirm').hidden")
        self.click(".is-open .needs-confirm .danger")
        self.gone("n-drop")
        self.assertEqual(na.unread_for_pm(self.conn(), P)[-1]["choice"], "Drop the work")

    def test_7_a_poll_while_choosing_keeps_the_choice_text_and_focus(self):
        b = self.load(1440, "light")
        sel = '.needs-row[data-key="squad:web"]'
        b.js("document.querySelector(%s).focus(), 1" % json.dumps(sel))
        digit(b, 3)  # Other: focus goes to its box
        b.wait("document.activeElement.classList.contains('ask-other')")
        b.cdp.call("Input.insertText", text="Keep two of")
        db.add_task(self.conn(), P, "n-new", "Arrived during the answer", priority="P2",
                    sprint=db.active_sprint(self.conn(), P)["name"])
        b.wait("document.getElementById('board').innerText.indexOf('Arrived during the answer') >= 0", 15)
        time.sleep(0.5)
        self.assertTrue(b.js("document.activeElement.classList.contains('ask-other')"))
        b.cdp.call("Input.insertText", text=" them")
        self.assertEqual(b.js("document.activeElement.value"), "Keep two of them")
        with mock.patch("pmtool.squad_reach.kick", return_value="none"):
            enter(b)
            b.wait("!document.querySelector(%s)" % json.dumps(sel), 8)
        q = sm.view(self.conn(), P, "web")
        self.assertIsNone(q["question"])
        self.assertEqual(q["messages"][-1]["data"]["answers"][0]["other"], "Keep two of them")

    def test_8_request_question_at_1024_dark(self):
        b = self.load(1024, "dark")
        sel = '.needs-row[data-key="request:1"]'
        b.js("document.querySelector(%s).focus(), 1" % json.dumps(sel))
        def started(conn, project, rid, *a, **k):
            # As a resumed run does: the request is the assistant's again,
            # running, not waiting on you.
            conn.execute("UPDATE requests SET status = 'new' WHERE id = ?", (rid,))
        with mock.patch.object(assistant, "_resume", side_effect=started) as resume:
            digit(b, 1)
            enter(b)
            b.wait("!document.querySelector(%s)" % json.dumps(sel), 8)
        self.assertTrue(resume.called)

    def test_9_answered_everything(self):
        b = self.load(1440, "light")
        c = self.conn()
        for i in na.items(c, P)["items"]:
            if i["kind"] in ("squad", "request"):
                continue
            q = i["questions"][0]
            label = [o for o in q["options"] if not o.get("open") and not o.get("confirm")][0]
            other = "ok" if label.get("text") == "required" else ""
            na.answer(c, P, i["key"], [{"selected": [label["label"]] if i["kind"] != "ask" else ["List"],
                                        "other": other}])
        for i in na.items(c, P)["items"]:
            if i["kind"] == "squad":
                sm.answer(c, P, i["squad"], [{"selected": ["Keep"], "other": ""}])
            elif i["kind"] == "request":
                c.execute("UPDATE requests SET status = 'planned'")
                c.commit()
        b.wait("document.getElementById('needs-strip').innerText.indexOf('Nothing else needs you.') >= 0", 15)
        self.assertEqual(b.js("document.getElementById('needs-count').textContent"), "0")
        self.shot("needs-1440-light-done")


if __name__ == "__main__":
    unittest.main()
