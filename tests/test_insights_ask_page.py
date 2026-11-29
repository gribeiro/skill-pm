"""Asking about an insight on the Insights page (insights-dialogue;
pmtool/static/insights-ask.js, css/546-insights-ask.css;
docs/design/insights-2.md, section 7, the mock's state=dialogue).

Static checks always run: the module is served, small and safe, the
stylesheet uses tokens only, the page's words are there. The Chrome
checks need PM_BROWSER_TESTS=1 (and Chrome); PM_SHOTS_DIR=<dir> keeps
their screenshots. They serve the check's seed (tests/insights_check_
seed.py: the project's records and a repository at one commit) with the
fake analyst's three insights stored as a finished run, and
``PM_CLAUDE_BIN`` pointing at tests/fake_analyst.py, so a question asked
on the page goes through the real route, a real (fake) session and the
real check, and the answer shows by the page's own polling."""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

from pmtool import db, gitlinks, insights_ask as qa, insights_store as st
from tests import board_files, insights_check_seed as seed
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser
from tests.test_insights_page import enter
from tests.test_roadmap import MARKERS

read = board_files.read
HERE = os.path.dirname(os.path.abspath(__file__))
P = seed.PROJECT
KEYS = ("pm-signals-unread", "merge-conflicts-flat", "latest-fixes-unchecked")


class TestStatic(unittest.TestCase):
    def test_module_and_stylesheet(self):
        js = read("insights-ask.js")
        self.assertIn("insights-ask.js", board_files.MODULES)
        self.assertTrue(js.startswith("// PM local board: "))
        self.assertLessEqual(len(js.splitlines()), 400)
        self.assertNotRegex(js, r"\.(innerHTML|outerHTML)\s*=|insertAdjacentHTML")
        from pmtool import board_assets
        self.assertIn("/css/546-insights-ask.css", board_assets.stylesheets())
        css = read("css/546-insights-ask.css")
        self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b")
        self.assertNotRegex(css, r"rgba?\(|hsla?\(|\d+px\s+\d+px\s+\d+px")
        self.assertEqual(css.count("{"), css.count("}"))

    def test_the_words(self):
        js = read("insights-ask.js") + read("insights-ask-feed.js")
        for text in ("Ask about this", "Ask the analyst about this insight", '"Ask"', "Ask again",
                     "Answers cite the same evidence. Up to 5 questions per insight; then file a task or ask the PM.",
                     "The analyst stopped before it answered: ", qa.REFUSED, "What the check found",
                     "questions an insight allows. To dig further, file a task from it or ask the PM.",
                     "Mark it wrong, from my question", "from the same evidence",
                     "Asked about this conclusion before (", "You asked the analyst about "):
            self.assertIn(text, js)


# ------------------------------------------------------------ Chrome

def prepare_for(repo, commit):
    def prepare(conn):
        db.upsert_project(conn, P, goal="SkillPM")
        seed._tasks(conn)
        seed._kb(conn)
        pool = {i["key"]: i for i in seed.fixtures()}
        r = st.start_run(conn, P, sources={"sprints": 10, "qa_reports": 7}, commit=commit)
        for k in KEYS:
            ins = dict(pool[k])
            ins.pop("rank", None)
            st.add_insight(conn, P, r["id"], ins)
        st.finish_run(conn, P, r["id"])
        conn.commit()
    return prepare


READY = ("(() => { const v = document.getElementById('insights-view'); return !!v && !v.hidden &&"
         " v.dataset.caps === 'known' && document.querySelectorAll('.ins').length === 3; })()")
CARD = '.ins[data-key="pm-signals-unread"]'


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestAskInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="ins-ask-page-")
        cls.addClassCleanup(shutil.rmtree, cls.tmp, True)
        env = {k: v for k, v in os.environ.items() if k not in MARKERS + (st.ENV, qa.QUESTION_ENV)}
        bindir = os.path.join(cls.tmp, "bin")
        os.makedirs(bindir)
        fake = os.path.join(bindir, "claude")
        with open(os.path.join(HERE, "fake_analyst.py")) as src, open(fake, "w") as dst:
            dst.write("#!%s\n" % sys.executable + src.read().split("\n", 1)[1])
        os.chmod(fake, 0o755)
        env.update({"PM_HOME": os.path.join(cls.tmp, "home"), "PM_CLAUDE_BIN": fake,
                    "FAKE_CLAUDE_RECORD": os.path.join(cls.tmp, "record.jsonl"), "FAKE_ASK_MODE": "good",
                    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"})
        p = mock.patch.dict(os.environ, env, clear=True)
        p.start()
        cls.addClassCleanup(p.stop)
        cls.repo, commit = seed.make_repo(cls.tmp)
        seed.git(cls.repo, "config", "pm.project", P)
        r = mock.patch.object(gitlinks, "repo_for", lambda conn, project, hint: cls.repo)
        r.start()
        cls.addClassCleanup(r.stop)
        cls.b = Browser(cls, n_tasks=5, prepare=prepare_for(cls.repo, commit))

    def conn(self):
        c = db.connect(self.b.db_path)
        self.addCleanup(c.close)
        return c

    def load(self, w=1440, mode="light"):
        b = self.b
        b.size(w, 900)
        b.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": mode}])
        b.open("/insights?project=" + P)
        b.wait(READY, 20)
        time.sleep(0.3)
        return b

    def ids(self):
        return {i["key"]: i["id"] for i in st.show(self.conn(), P)["insights"]}

    def mode(self, m):
        os.environ["FAKE_ASK_MODE"] = m

    def type_and_send(self, text):
        b = self.b
        b.cdp.call("Input.insertText", text=text)
        enter(b)

    def answered(self, card, n, timeout=40):
        self.b.wait("document.querySelectorAll('%s .ins-msg[data-who=\"analyst\"]:not([data-state=\"running\"])')"
                    ".length >= %d" % (card, n), timeout)
        time.sleep(0.3)

    def test_1_ask_by_keyboard_the_answer_shows_and_its_figure_opens_its_receipt(self):
        b = self.load(1440, "light")
        b.wait("!document.querySelector('%s .ins-ask-open').disabled" % CARD, 8)
        b.js("document.querySelector('%s .ins-ask-open').focus(), 1" % CARD)
        enter(b)
        b.wait("document.activeElement && document.activeElement.classList.contains('ins-ask-input')")
        self.assertTrue(b.js("!!document.activeElement.closest(%s)" % json.dumps(CARD)))
        b.shot("ask-open-1440-light")
        self.type_and_send("Which wait matters most?")
        # Sent: the question shows with the analyst answering, then the
        # page's own polling brings the checked answer.
        b.wait("!!document.querySelector('%s .ins-msg[data-who=\"you\"]')" % CARD, 10)
        self.answered(CARD, 1)
        text = b.js("document.querySelector('%s .ins-talk').innerText" % CARD)
        self.assertIn("Which wait matters most?", text)
        self.assertIn("from the same evidence", text)
        self.assertIn("Yes. The problem", text)
        self.assertIn("4 questions left.", text)
        b.shot("ask-answered-1440-light")
        # Reading order: your question, the answer, then the field.
        order = b.js("[...document.querySelector('%s .ins-talk').querySelectorAll('.ins-msg, input, button')]"
                     ".map(n => n.dataset.who || n.className)" % CARD)
        self.assertEqual(order[:2], ["you", "analyst"])
        self.assertLess(order.index("quiet ins-ask-wrong"), order.index("ins-ask-input"))
        self.assertEqual(order[-1], "ins-ask-send")
        # A cited figure in the answer, by keyboard: the insight's evidence
        # opens on its receipt, which takes the focus.
        cite = '%s .ins-msg[data-who="analyst"] a.ins-cite[data-rcpt="e3"]' % CARD
        b.js("document.querySelector(%s).focus(), 1" % json.dumps(cite))
        enter(b)
        b.wait("document.activeElement && document.activeElement.classList.contains('rcpt')"
               " && document.activeElement.dataset.rcpt === 'e3'")
        self.assertEqual(b.js("document.querySelector('%s .ins-ev-toggle').getAttribute('aria-expanded')" % CARD),
                         "true")
        self.assertEqual(b.js("document.querySelector(%s).getAttribute('aria-current')" % json.dumps(cite)), "true")
        b.shot("ask-receipt-1440-light")
        # An answer that brought its own receipt: its figure opens it under
        # the answer.
        self.mode("new")
        b.js("document.querySelector('%s .ins-ask-input').focus(), 1" % CARD)
        self.type_and_send("Where is the median from?")
        self.answered(CARD, 2)
        own = '%s .ins-msg[data-who="analyst"] a.ins-cite[data-rcpt="n1"]' % CARD
        b.js("document.querySelector(%s).focus(), 1" % json.dumps(own))
        enter(b)
        b.wait("document.activeElement && document.activeElement.dataset.rcpt === 'n1'"
               " && !!document.activeElement.closest('.ins-msg-ev')")
        self.assertEqual(b.js("document.activeElement.closest('.ins-msg').querySelector('.ins-msg-ev-toggle')"
                              ".getAttribute('aria-expanded')"), "true")
        b.shot("ask-own-receipt-1440-light")
        self.mode("good")

    def test_2_a_typed_question_survives_a_poll(self):
        b = self.load(1024, "dark")
        card = '.ins[data-key="merge-conflicts-flat"]'
        b.js("document.querySelector('%s .ins-ask-open').focus(), 1" % card)
        enter(b)
        b.wait("document.activeElement && document.activeElement.classList.contains('ins-ask-input')")
        b.cdp.call("Input.insertText", text="Is the README_AGENTS.md")
        # A poll that rebuilds this insight (an action taken on it).
        c = self.conn()
        db.add_task(c, P, "fragments-for-agents", "README_AGENTS.md rows from fragments")
        st.add_reaction(c, P, self.ids()["merge-conflicts-flat"], "acted", action=0, ref="fragments-for-agents")
        c.commit()
        b.wait("!!document.querySelector('%s .ins-done')" % card, 15)
        time.sleep(0.3)
        self.assertEqual(b.js("document.activeElement.className"), "ins-ask-input")
        self.assertEqual(b.js("document.activeElement.value"), "Is the README_AGENTS.md")
        self.assertTrue(b.js("!!document.activeElement.closest(%s)" % json.dumps(card)))
        b.cdp.call("Input.insertText", text=" share falling?")
        self.assertEqual(b.js("document.activeElement.value"), "Is the README_AGENTS.md share falling?")
        b.shot("ask-poll-kept-1024-dark")

    def test_3_failures_ask_again_and_mark_it_wrong(self):
        b = self.load(1440, "dark")
        card = '.ins[data-key="latest-fixes-unchecked"]'
        self.mode("crash")
        b.js("document.querySelector('%s .ins-ask-open').focus(), 1" % card)
        enter(b)
        b.wait("document.activeElement && document.activeElement.classList.contains('ins-ask-input')")
        self.type_and_send("Were these checked later?")
        self.answered(card, 1)
        text = b.js("document.querySelector('%s .ins-talk').innerText" % card)
        self.assertIn("The analyst stopped before it answered: it stopped with an error: exit status 3", text)
        self.assertTrue(b.js("!!document.querySelector('%s .ins-ask-again')" % card))
        b.shot("ask-stopped-1440-dark")
        # Ask again: the same question, now refused twice by the check.
        self.mode("rogue")
        b.js("document.querySelector('%s .ins-ask-again').focus(), 1" % card)
        enter(b)
        self.answered(card, 2)
        text = b.js("document.querySelector('%s .ins-talk').innerText" % card)
        self.assertIn(qa.REFUSED, text)
        self.assertIn("What the check found", text)
        b.shot("ask-refused-1440-dark")
        # One click to say the insight is wrong, from your own question.
        b.js("document.querySelector('%s .ins-ask-wrong').focus(), 1" % card)
        enter(b)
        b.wait("document.activeElement.tagName === 'TEXTAREA'")
        self.assertEqual(b.js("document.activeElement.value"), "Were these checked later?")
        self.assertTrue(b.js("!!document.activeElement.closest('.ins-why-form')"))
        b.shot("ask-mark-wrong-1440-dark")
        b.key("Escape")
        self.mode("good")

    def test_4_every_width_and_mode_and_the_cap(self):
        c = self.conn()
        iid = self.ids()["pm-signals-unread"]
        ins = st.get_insight(c, P, iid)
        # Fill the thread up to the cap (as answered questions).
        while len(st.get_insight(c, P, iid)["thread"]) < qa.MAX_QUESTIONS:
            q = qa.add_question(c, P, iid, "Question %d about the waits?" % (
                len(st.get_insight(c, P, iid)["thread"]) + 1))
            qa.store_answer(c, P, q["id"], {"text": "The {{median of 17 minutes|e3}} is the one that matters.",
                                            "receipts": []})
        c.commit()
        self.assertEqual(ins["key"], "pm-signals-unread")
        for w in (390, 1024, 1440):
            for mode in ("light", "dark"):
                with self.subTest(width=w, mode=mode):
                    b = self.load(w, mode)
                    b.wait("!!document.querySelector('%s .ins-ask-cap')" % CARD, 10)
                    self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"),
                                     "overflow at %d %s" % (w, mode))
                    self.assertIn("You have asked the 5 questions an insight allows.",
                                  b.js("document.querySelector('%s .ins-talk').innerText" % CARD))
                    self.assertFalse(b.js("!!document.querySelector('%s .ins-ask-input')" % CARD))
                    b.js("document.querySelector('%s .ins-talk').scrollIntoView({block: 'start'}), 1" % CARD)
                    time.sleep(0.2)
                    b.shot("ask-thread-%d-%s" % (w, mode))


if __name__ == "__main__":
    unittest.main()
