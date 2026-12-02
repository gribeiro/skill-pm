"""What the Needs you strip reads (task
api-needs-sends-125-kb-full-questions-for-every).

Measured on the 300-task board of tests/test_board_first_load.py (99 tasks
waiting on you, 7 of them in the active sprint; headless Chrome, every
response counted on the server; scratch script, not in the repo), GET
/api/needs, requests and bytes:

    first load                        1, 125 KB  ->  1, 11.6 KB
    one task event (a status change)  1, 125 KB  ->  1, 12.6 KB
    one comment                       1, 125 KB  ->  none
    a sprint switch                   none       ->  1, 12.6 KB
    "Show all" pointed at, pressed    none       ->  1, 15 KB, then none

And the answer and undo POSTs (task
needs-answer-and-undo-responses-still-return-the), whose ``needs`` is the
same brief read when the body names ``rows``: answer 124.2 KB -> 12.2 KB,
undo 125.3 KB -> 11.7 KB.

The strip asks for the questions of the rows it shows (``rows=``, its first
3 task rows and 2 more in case some turn out kept) plus ``waiting``, every
waiting task's id and ``updated``, which the counts and the freshness check
need; the other rows' questions come when "Show all" is pointed at, focused
or pressed. A poll refetches only for the event kinds that can change what
waits on you (needs-ask-data.js's NEEDS_KINDS). Static checks always run;
the Chrome check needs PM_BROWSER_TESTS=1.
"""
import json
import re
import time
import unittest

from pmtool import comments, db, needs_ask as na, squad_messages as sm
from tests import board_files
from tests.test_board_first_load import RECORD, spread
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser
from tests.test_needs_ask import LAYOUT, P, Base

STRIP_MAX = 15000  # bytes of the strip's /api/needs on the 300-task board
WRITE_MAX = 20000  # bytes of an answer's or undo's response there


class NeedsStripViewRoute(Base):
    def test_rows_keep_the_counts_and_drop_the_other_questions(self):
        sm.ask(self.c, P, "web", LAYOUT)
        full = self.get("/api/needs?project=" + P)
        rev = db.task_id(P, "rev")
        brief = self.get("/api/needs?project=%s&rows=%s" % (P, rev))
        self.assertTrue(brief["brief"])
        self.assertNotIn("brief", full)
        for k in ("count", "kept", "answered", "project"):
            self.assertEqual(brief[k], full[k], k)
        # The asked-for task's question, whole, and the squad's round.
        self.assertEqual([i["key"] for i in brief["items"]], ["task:rev", "squad:web"])
        self.assertEqual(brief["items"][0], [i for i in full["items"] if i["key"] == "task:rev"][0])
        self.assertEqual(brief["waiting"], {i["task"]["id"]: i["task"]["updated"]
                                            for i in full["items"] if i["task"]})
        self.assertEqual(len(brief["waiting"]), 6)
        # rows= with nothing: counts only; every project, too.
        none = self.get("/api/needs?rows=")
        self.assertEqual([i["key"] for i in none["items"]], ["squad:web"])
        self.assertEqual(none["count"], 7)
        self.assertEqual(na.strip_view(na.items(self.c, P), [])["waiting"], brief["waiting"])


    def test_answer_and_undo_send_back_the_rows_asked_for(self):
        sm.ask(self.c, P, "web", LAYOUT)
        na.ask(self.c, P, "mine", LAYOUT)
        plain = db.task_id(P, "plain")
        d = self.post("/api/needs/%s/answer" % P, {
            "key": "task:mine", "answers": [{"selected": ["Cards"]}], "rows": [plain, ""]})
        full = self.get("/api/needs?project=" + P)
        self.assertEqual(d["answer"]["key"], "task:mine")
        self.assertTrue(d["needs"]["brief"])
        self.assertEqual([i["key"] for i in d["needs"]["items"]], ["task:plain", "squad:web"])
        self.assertEqual(d["needs"], na.strip_view(full, [plain]))
        self.assertEqual(d["needs"]["answered"][0]["key"], "task:mine")
        # Undo with no rows: the counts and the answers, no task's question.
        u = self.post("/api/needs/%s/undo" % P, {"key": "task:mine", "rows": []})
        self.assertEqual([i["key"] for i in u["needs"]["items"]], ["squad:web"])
        self.assertEqual(u["needs"]["answered"], [])
        self.assertIn(db.task_id(P, "mine"), u["needs"]["waiting"])
        # Without rows (an older page, an agent): the full read, as before.
        na.answer(self.c, P, "task:mine", [{"selected": ["Cards"]}])
        u = self.post("/api/needs/%s/undo" % P, {"key": "task:mine"})
        self.assertNotIn("brief", u["needs"])
        self.assertEqual(u["needs"], self.get("/api/needs?project=" + P))


def needs_kinds():
    js = board_files.read("needs-ask-data.js")
    return re.compile(re.search(r"export var NEEDS_KINDS = /(.+)/;", js).group(1))


class NeedsStripSource(unittest.TestCase):
    def test_a_poll_refetches_for_the_kinds_that_change_it(self):
        rx = needs_kinds()
        for kind in ("status", "update", "task_add", "task_delete", "review", "merge",
                     "merge_batch", "run_finish", "request_add", "request_message",
                     "request_update", "squad", "squad_message", "squad_grant",
                     "squad_type_accepted", "squad_archive", "project_rename") + na.EVENT_KINDS:
            self.assertTrue(rx.match(kind), kind)
        for kind in ("comment_add", "comment_edit", "comment_delete", "run_alive", "run_start",
                     "run_transcript", "inbox_read", "inbox_seen", "pref_set", "view_add",
                     "favourite_add", "kb_add", "kb_read", "insight_run", "lan_action",
                     "task_rank", "sprint_update", "relation_add"):
            self.assertFalse(rx.match(kind), kind)
        js = board_files.read("needs-ask-data.js")
        body = js[js.index("function onEvents"):]
        self.assertIn("NEEDS_KINDS.test(", body[:body.index("\n}\n")])

    def test_the_strip_names_its_rows_and_show_all_asks_ahead(self):
        js = board_files.read("needs.js")
        self.assertIn("stripRows(function (all)", js)
        self.assertIn('more.addEventListener("pointerenter", soon)', js)
        self.assertIn('more.addEventListener("focus", soon)', js)
        data = board_files.read("needs-ask-data.js")
        self.assertIn('q.push("rows=" + rows.map(enc).join(","))', data)
        # The answer and the undo name the same rows.
        self.assertIn('withRows({ key: item.key, answers: answers', data)
        self.assertIn('"/undo", withRows({ key: receipt.key })', data)


def visible_questions(b):
    return b.js("[...document.querySelectorAll('#needs-list > li:not([hidden])')]"
                ".map(li => (li.querySelector('.needs-row-ask') || {}).textContent || '')")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class NeedsStripReadsInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=300, prepare=spread)
        cls.b.cdp.call("Page.addScriptToEvaluateOnNewDocument", source=RECORD)

    def needs(self, since=0):
        got = json.loads(self.b.js("JSON.stringify(window.__reqs || [])"))
        return [(u.split("//", 1)[-1].split("/", 1)[-1], n) for u, n in got[since:]
                if "/api/needs" in u]

    def seen(self):
        return len(json.loads(self.b.js("JSON.stringify(window.__reqs || [])")))

    def settle(self, s=3):
        time.sleep(s)  # past the debounce and a poll or two

    def test_one_small_read_then_the_list_when_it_opens(self):
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo")
        b.js("sessionStorage.removeItem('pm-needs-expanded'), 1")
        b.open("/?project=demo")
        b.wait("document.querySelectorAll('#needs-list > li:not([hidden]) .needs-q').length === 3", 20)
        self.settle()
        first = self.needs()
        self.assertEqual(len(first), 1, first)
        self.assertIn("rows=", first[0][0])
        self.assertLess(first[0][1], STRIP_MAX, first)
        # The counts are the full read's: the active sprint's waiting tasks.
        conn = db.connect(b.db_path)
        self.addCleanup(conn.close)
        sprint = db.active_sprint(conn, "demo")["name"]
        full = na.items(conn, "demo")
        want = sum(1 for i in full["items"] if i["task"] and i["task"]["sprint"] == sprint)
        self.assertGreater(want, 3)
        self.assertEqual(b.js("document.getElementById('needs-count').textContent"), str(want))
        self.assertEqual(b.js("document.querySelector('#needs-strip .needs-strip-title .count').textContent"),
                         str(want))
        self.assertTrue(all("The PM asks:" in q for q in visible_questions(b)), visible_questions(b))
        b.shot("needs-strip-1440")

        # A comment: no refetch. A task of the board moved: one.
        mark = self.seen()
        slug = conn.execute("SELECT slug FROM tasks WHERE project = 'demo' AND status = 'backlog'"
                            " AND sprint = ? LIMIT 1", (sprint,)).fetchone()[0]
        comments.add_comment(conn, "demo", slug, "A note", author="pm")
        conn.commit()
        self.settle(6)  # a poll or two brings the comment_add event
        self.assertEqual(self.needs(mark), [])
        mark = self.seen()
        db.update_task(conn, "demo", slug, status="blocked", owner="you", notes="Which one?")
        conn.commit()
        b.wait("document.getElementById('needs-count').textContent === '%d'" % (want + 1), 20)
        self.settle()
        moved = self.needs(mark)
        self.assertEqual(len(moved), 1, moved)
        self.assertLess(moved[0][1], STRIP_MAX, moved)

        # "Show all" pointed at: every row's question, once; pressed: no wait.
        mark = self.seen()
        b.js("document.getElementById('needs-more').scrollIntoView({block: 'center'}), 1")
        x, y = b.center("#needs-more")
        b.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        self.settle(2)
        self.assertEqual(len(self.needs(mark)), 1, self.needs(mark))
        b.click(x, y)
        b.wait("document.querySelectorAll('#needs-list > li:not([hidden])').length === %d" % (want + 1))
        qs = visible_questions(b)
        self.assertTrue(all("asks:" in q for q in qs), qs)
        self.settle()
        self.assertEqual(len(self.needs(mark)), 1, self.needs(mark))
        b.shot("needs-strip-open-1440")

        # At phone width: the same rows, then the open list.
        b.click(*b.center("#needs-more"))
        b.size(390, 844)
        b.open("/?project=demo")
        b.wait("document.querySelectorAll('#needs-list > li:not([hidden]) .needs-q').length === 3", 20)
        self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"))
        b.shot("needs-strip-390")
        b.js("document.getElementById('needs-more').scrollIntoView({block: 'center'}), 1")
        b.click(*b.center("#needs-more"))
        b.wait("document.querySelectorAll('#needs-list > li:not([hidden]) .needs-q').length === %d"
               % (want + 1), 10)
        self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"))
        b.shot("needs-strip-open-390")
        b.click(*b.center("#needs-more"))

    def test_an_answer_and_its_undo_send_back_the_strip_rows(self):
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo")
        b.js("sessionStorage.removeItem('pm-needs-expanded'), 1")
        b.open("/?project=demo")
        b.wait("document.querySelectorAll('#needs-list > li:not([hidden]) .needs-q').length === 3", 20)
        self.settle()
        mark = self.seen()
        # As the row's Send answer does (the flow itself: test_board_needs).
        b.js("import('/needs-ask-data.js').then(m => { var it = m.data.items.find(i => i.task);"
             " window.__key = it.key; return m.sendAnswer(it, [{selected: [it.questions[0].options[1].label],"
             " other: ''}]).then(a => { window.__ans = a; }); }), 1")
        b.wait("!!window.__ans", 10)
        b.wait("document.querySelectorAll('#needs-list > li:not([hidden]) .needs-q').length === 3", 10)
        b.js("import('/needs-ask-data.js').then(m => m.undoAnswer(m.data.answered.find("
             "r => r.key === window.__key)).then(d => { window.__undo = d; })), 1")
        b.wait("!!window.__undo", 10)
        b.wait("document.querySelectorAll('#needs-list > li:not([hidden]) .needs-q').length === 3", 10)
        self.settle(1)
        posts = [(u, n) for u, n in self.needs(mark) if u.endswith(("/answer", "/undo"))]
        self.assertEqual([u.rsplit("/", 1)[1] for u, n in posts], ["answer", "undo"], posts)
        for u, n in posts:
            self.assertLess(n, WRITE_MAX, posts)
        self.assertTrue(all("The PM asks:" in q for q in visible_questions(b)), visible_questions(b))


if __name__ == "__main__":
    unittest.main()
