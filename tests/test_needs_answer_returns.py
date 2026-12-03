"""An answered question is not asked again (answered-question-asked-again;
pmtool/needs_ask.py, cli._merge_guard, docs/needs-you.md).

2026-11-30: a worker finished a branch, the PM closed its run as ok and
asked the user with ``pm task ask`` ("Accept and merge" / ...). The user
answered "Accept and merge"; the task sat in backlog owned by pm, ``pm
merge`` refused it as "held by the user", the PM moved it to review and the
board asked "Merge this?" a second time. Here: the answer to the PM's own
question puts the task back where it was when asked (status and owner,
its run untouched) so ``pm merge`` works without a move; "Merge this?" is
asked only for a task in review owned by you, and not again for the branch
head the user already said to merge; ``pm merge``'s refusal names the real
reason; and each built-in answer leaves the task where docs/needs-you.md
says, for the PM to act on."""

import contextlib
import json
import os
import time
import unittest
from unittest import mock

from pmtool import db, inbox_feed, needs_ask as na, plugin_trust, runs
from tests.test_board_leftovers_3 import BROWSER
from tests.test_cli import commit, git
from tests.test_squad_merge import SquadMergeTestCase

PROJ = "proj"
CONTRACT = {"questions": [{
    "header": "Contract", "question": "The branch changes the contract "
    "text. Merge it?",
    "options": [{"label": "Accept and merge",
                 "description": "The PM merges the branch as it is"},
                {"label": "Merge the fix, keep the contract text",
                 "description": "A worker reverts the text, then merge"},
                {"label": "Not yet", "description": "It waits"}]}]}


def _env(who):
    """os.environ for a process run by ``who``: the user at a terminal, or
    the PM (a host session; hosts are off on a temp database, so it is the
    PM)."""
    env = {k: v for k, v in os.environ.items()
           if k not in plugin_trust.AGENT_ENVS and k != "PM_PARENT_SESSION"
           and not k.startswith("PM_WORKER") and k not in (
               "PM_SQUAD", "PM_REQUEST", "PM_ROADMAP_RUN")}
    if who == "pm":
        env["CLAUDECODE"] = "1"
    return env


class AnswerStepsCase(SquadMergeTestCase):
    """A repository ``proj`` with tasks whose branches have commits, and
    the user's and the PM's commands run as each."""

    @contextlib.contextmanager
    def as_(self, who):
        with mock.patch.dict(os.environ, _env(who), clear=True):
            yield

    def pm(self, *argv):
        with self.as_("pm"):
            return self.ok(*self.G, *argv)

    def pmj(self, *argv):
        with self.as_("pm"):
            return self.j(*self.G, *argv)

    def user(self, *argv):
        with self.as_("user"):
            return self.ok(*self.G, *argv)

    def refused_as(self, who, *argv):
        with self.as_(who):
            out, err = self.pm_fail("--json", *self.G, *argv)
        return json.loads(out)["error"]

    def conn(self):
        c = db.connect()
        self.addCleanup(c.close)
        return c

    def show(self, slug):
        return self.pmj("task", "show", slug)

    def state(self, slug):
        t = self.show(slug)
        return t["status"], t["owner"]

    def keys(self):
        return [i["key"] for i in na.items(self.conn(), PROJ,
                                             hint=self.repo)["items"]]

    def item(self, slug):
        return na.find(self.conn(), PROJ, "task:" + slug, hint=self.repo)

    def finished(self, slug, files=None):
        """The incident's start: a worker's branch with commits, its run
        closed as ok by the PM, the task still in progress."""
        wt = self.task(slug, files or [slug + ".txt"], squad=None)
        self.pm("run", "start", slug)
        self.pm("run", "finish", slug, "--outcome", "ok", "--no-move",
                "--verdict", "good")
        return wt

    def ask(self, slug, data=CONTRACT):
        self.pm("task", "ask", slug, "--data", json.dumps(data))

    def answer(self, slug, *choice, text=None, confirm=False):
        argv = ["task", "answer", slug]
        for c in choice:
            argv += ["--choice", c]
        if text:
            argv += ["--text", text]
        if confirm:
            argv.append("--confirm")
        return self.user(*argv)


class TestTheIncident(AnswerStepsCase):
    def test_accept_and_merge_then_pm_merge_works(self):
        self.finished("a")
        self.assertEqual(self.state("a"), ("in_progress", "worker"))
        self.ask("a")
        self.assertEqual(self.state("a"), ("blocked", "you"))
        self.assertEqual(self.item("a")["kind"], "ask")
        # An agent can't answer for the user.
        e = self.refused_as("pm", "task", "answer", "a", "--choice", "1")
        self.assertIn("is the user's", e)
        self.assertEqual(self.state("a"), ("blocked", "you"))
        self.answer("a", "Accept and merge")
        # Back where it was when asked, with its finished run.
        self.assertEqual(self.state("a"), ("in_progress", "worker"))
        rs = runs.list_runs(self.conn(), PROJ, "a")
        self.assertEqual([(r["outcome"], r["verdict"]) for r in rs],
                         [("ok", "good")])
        self.assertNotIn("task:a", self.keys())
        # The PM reads the answer and merges, with no move and no --force.
        d = self.pmj("merge", "a")
        self.assertEqual(git(self.repo, "rev-parse", "main"),
                         d["merge_sha"])
        self.assertEqual(self.state("a"), ("done", "worker"))
        self.assertNotIn("task:a", self.keys())

    def test_moved_to_review_by_the_pm_is_not_asked_again(self):
        # What the PM did on 2026-11-30 after the refusal: moved the task
        # to review (owner pm). The board asked "Merge this?" again.
        self.finished("a")
        self.ask("a")
        self.answer("a", "Accept and merge")
        self.pm("task", "move", "a", "review", "--owner", "pm")
        self.assertNotIn("task:a", self.keys())
        keys = [i["key"] for i in inbox_feed.build(self.conn(), PROJ)[0]]
        self.assertNotIn("task:a", keys)
        self.pmj("merge", "a")
        self.assertNotIn("task:a", self.keys())


class TestWhereTheAnswerReturns(AnswerStepsCase):
    """Each status the PM may ask from, and back to it after the answer."""

    def round_trip(self, slug, status, owner, asked=("blocked", "you"),
                   back=None):
        self.pm("task", "move", slug, status, "--owner", owner)
        self.ask(slug)
        self.assertEqual(self.state(slug), asked)
        self.answer(slug, "Not yet")
        self.assertEqual(self.state(slug), back or (status, owner))
        self.assertNotIn("task:" + slug, self.keys())

    def test_in_progress_with_an_open_run(self):
        self.task("a", ["a.txt"], squad=None)
        self.pm("run", "start", "a")
        self.round_trip("a", "in_progress", "worker")
        self.assertTrue(runs.summary(self.conn(), PROJ, "a")["open"])
        self.pmj("merge", "a")  # closes the open run, as before

    def test_in_progress_with_a_finished_run(self):
        self.finished("a")
        self.round_trip("a", "in_progress", "pm")
        self.assertEqual(runs.list_runs(self.conn(), PROJ, "a")[-1]
                         ["outcome"], "ok")
        self.pmj("merge", "a")

    def test_review_owned_by_pm(self):
        self.finished("a")
        self.round_trip("a", "review", "pm", asked=("review", "you"))
        self.pmj("merge", "a")

    def test_review_owned_by_you_goes_to_the_pm(self):
        # The answer goes to the PM: the task is the PM's to act on, not
        # handed back to the user (who would be asked "Merge this?" next).
        self.finished("a")
        self.round_trip("a", "review", "you", asked=("review", "you"),
                        back=("review", "pm"))

    def test_backlog(self):
        self.task("a", ["a.txt"], squad=None)
        self.round_trip("a", "backlog", "pm")
        self.task("b", ["b.txt"], squad=None)
        self.round_trip("b", "backlog", "you", back=("backlog", "pm"))

    def test_blocked_is_unblocked(self):
        self.task("a", ["a.txt"], squad=None)
        self.round_trip("a", "blocked", "worker", back=("backlog", "pm"))
        self.task("b", ["b.txt"], squad=None)
        self.round_trip("b", "blocked", "pm", back=("backlog", "pm"))

    def test_asking_again_keeps_where_it_was(self):
        # A second ask replaces the first; the place to go back to is
        # still the one before the first.
        self.finished("a")
        self.ask("a")
        self.ask("a", {"questions": [{"header": "Name", "question": "Name?",
                                      "options": [{"label": "X"},
                                                  {"label": "Y"}]}]})
        self.answer("a", "X")
        self.assertEqual(self.state("a"), ("in_progress", "worker"))

    def test_the_users_move_wins(self):
        # The user moves the task on the board while the question is open:
        # the question closes (the move is a status/owner event not made by
        # the ask or an answer), and nothing puts the task back.
        self.finished("a")
        self.ask("a")
        self.user("task", "move", "a", "review", "--owner", "you")
        it = self.item("a")
        self.assertEqual((it["kind"], it["question"]),
                         ("review", "Merge this?"))
        self.answer("a", "Merge it")
        self.assertEqual(self.state("a"), ("review", "pm"))
        self.pmj("merge", "a")
        # A note only (no status or owner change) leaves the question open,
        # and the answer still puts the task back.
        self.finished("b")
        self.ask("b")
        self.user("task", "update", "b", "--append-notes", "seen")
        self.assertEqual(self.item("b")["kind"], "ask")
        self.answer("b", "Not yet")
        self.assertEqual(self.state("b"), ("in_progress", "worker"))

    def test_undo_reopens_the_question(self):
        self.finished("a")
        self.ask("a")
        self.answer("a", "Not yet")
        self.user("task", "answer", "a", "--undo")
        self.assertEqual(self.state("a"), ("blocked", "you"))
        self.assertEqual(self.item("a")["kind"], "ask")
        self.answer("a", "Accept and merge")
        self.assertEqual(self.state("a"), ("in_progress", "worker"))


class TestWhenMergeThisIsAsked(AnswerStepsCase):
    def test_only_for_a_task_owned_by_you(self):
        for slug, owner in (("p", "pm"), ("w", "worker"), ("y", "you")):
            self.task(slug, [slug + ".txt"], squad=None)
            self.pm("task", "move", slug, "review", "--owner", owner)
        self.assertEqual([k for k in self.keys() if k.startswith("task:")],
                         ["task:y"])
        # One rule (needs-you-count-follows-owner-rule): in review owned by
        # the PM or a worker doesn't need you at all, so pm status counts
        # only y, and nothing has to be kept out of the board's strip.
        self.assertEqual(sorted(t["slug"] for t in self.pmj("status")["needs_you"]
                                if t["slug"] in "pwy"), ["y"])
        kept = na.items(self.conn(), PROJ, hint=self.repo)["kept"]
        ids = {s: self.show(s)["id"] for s in "pwy"}
        self.assertEqual([i for i in kept if i in ids.values()], [])
        waiting = [i["key"] for i in inbox_feed.build(self.conn(), PROJ)[0]
                   if i["needs_you"]]
        self.assertNotIn("task:p", waiting)
        self.assertNotIn("task:w", waiting)

    def test_not_again_for_the_head_the_user_said_to_merge(self):
        wt = self.finished("a")
        self.ask("a")
        self.answer("a", "Accept and merge")
        # Some other path brings it to review owned by you: the same branch
        # head the user said to merge is not asked about again.
        self.pm("task", "move", "a", "review", "--owner", "you")
        self.assertNotIn("task:a", self.keys())
        # New commits: the old answer doesn't approve them.
        commit(wt, "more.txt", "more\n")
        self.assertIn("task:a", self.keys())
        self.assertEqual(self.item("a")["question"], "Merge this?")

    def test_merge_it_then_back_to_you_is_not_asked_again(self):
        wt = self.finished("a")
        self.pm("task", "move", "a", "review", "--owner", "you")
        self.answer("a", "Merge it")
        self.pm("task", "move", "a", "review", "--owner", "you")
        self.assertNotIn("task:a", self.keys())
        commit(wt, "more.txt", "more\n")
        self.assertIn("task:a", self.keys())

    def test_an_old_merge_answer_lapses(self):
        self.finished("a")
        self.pm("task", "move", "a", "review", "--owner", "you")
        self.answer("a", "Merge it")
        self.pm("task", "move", "a", "review", "--owner", "you")
        later = na.MERGE_ANSWER_MINUTES + 1
        with mock.patch.object(na, "_minutes", return_value=later):
            self.assertIn("task:a", self.keys())

    def test_other_answers_do_not_count_as_merge(self):
        for slug, choice in (("a", "Not yet"),
                             ("b", "Merge the fix, keep the contract text")):
            self.finished(slug)
            self.ask(slug)
            self.answer(slug, choice)
            self.pm("task", "move", slug, "review", "--owner", "you")
        # "Merge the fix, keep the contract text" says to merge too.
        self.assertIn("task:a", self.keys())
        self.assertNotIn("task:b", self.keys())
        self.assertFalse(na.says_merge("Don't merge yet"))
        self.assertFalse(na.says_merge("Not yet"))
        self.assertTrue(na.says_merge("Accept and merge"))
        self.assertTrue(na.says_merge("Merge it"))

    def test_without_a_known_head_it_is_asked(self):
        # A task with no branch in the repository: nothing ties the answer
        # to a state of the work, so it is asked again.
        self.pm("task", "add", "c", "Copy")
        self.pm("task", "move", "c", "review", "--owner", "you", "--branch",
                "pm/none")
        self.answer("c", "Merge it")
        self.pm("task", "move", "c", "review", "--owner", "you")
        self.assertIn("task:c", self.keys())


class TestMergeRefusalSentences(AnswerStepsCase):
    def refused(self, slug):
        return self.refused_as("pm", "merge", slug)

    def test_each_reason(self):
        self.task("y", ["y.txt"], squad=None)
        self.pm("task", "move", "y", "backlog", "--owner", "you")
        e = self.refused("y")
        self.assertIn("task y is owned by you (the user is holding it)", e)
        self.assertIn("--force", e)

        self.task("b", ["b.txt"], squad=None)
        self.pm("task", "move", "b", "backlog", "--owner", "pm")
        e = self.refused("b")
        self.assertIn("task b is in backlog", e)
        self.assertNotIn("holding", e)
        self.assertIn("pm task move b review", e)
        self.assertIn("in_progress", e)
        self.assertIn("--force", e)

        self.task("k", ["k.txt"], squad=None)
        self.pm("task", "move", "k", "blocked", "--owner", "pm", "--note",
                "Waiting on the API key")
        e = self.refused("k")
        self.assertIn("task k is blocked", e)
        self.assertIn("waiting on the PM", e)
        self.assertIn("Waiting on the API key", e)
        self.assertNotIn("holding", e)

        self.task("w", ["w.txt"], squad=None)
        self.pm("task", "move", "w", "blocked", "--owner", "worker")
        e = self.refused("w")
        self.assertIn("task w is blocked, waiting on a worker", e)

        self.pm("merge", "y", "--force")
        e = self.refused("y")
        self.assertIn("task y is already done", e)

    def test_force_is_unchanged(self):
        self.task("b", ["b.txt"], squad=None)
        self.pm("task", "move", "b", "blocked", "--owner", "pm")
        d = self.pmj("merge", "b", "--force")
        self.assertEqual(git(self.repo, "rev-parse", "main"),
                         d["merge_sha"])


class TestEachBuiltInAnswer(AnswerStepsCase):
    """Where each built-in answer leaves the task, that the PM is told,
    and that what the PM then does works or is refused with the real
    reason (docs/needs-you.md, section 1)."""

    def review(self, slug):
        self.finished(slug)
        self.pm("task", "move", slug, "review", "--owner", "you")

    def told(self, slug, words):
        rows = na.unread_for_pm(self.conn(), PROJ)
        self.assertIn((slug, words), [(a["task"], na.answer_words(a))
                                      for a in rows])

    def test_merge_it(self):
        self.review("a")
        self.answer("a", "Merge it")
        self.assertEqual(self.state("a"), ("review", "pm"))
        self.told("a", "Merge it")
        self.pmj("merge", "a")
        self.assertNotIn("task:a", self.keys())

    def test_send_it_back(self):
        self.review("a")
        self.answer("a", "Send it back", text="Rename the button")
        self.assertEqual(self.state("a"), ("backlog", "pm"))
        self.told("a", "Send it back: Rename the button")
        e = self.refused_as("pm", "merge", "a")
        self.assertNotIn("holding", e)
        self.assertNotIn("task:a", self.keys())

    def test_drop_the_work(self):
        self.review("a")
        self.answer("a", "Drop the work", confirm=True)
        self.assertEqual(self.state("a"), ("review", "pm"))
        self.told("a", "Drop the work")
        self.assertNotIn("task:a", self.keys())

    def test_not_yet_and_yes_close_it(self):
        self.pm("task", "add", "n", "Copy")
        self.pm("task", "move", "n", "review", "--owner", "you")
        self.assertEqual(self.item("n")["question"], "Is this done?")
        self.answer("n", "Not yet", text="One more paragraph")
        self.assertEqual(self.state("n"), ("backlog", "pm"))
        self.told("n", "Not yet: One more paragraph")
        self.pm("task", "add", "y", "Copy 2")
        self.pm("task", "move", "y", "review", "--owner", "you")
        self.answer("y", "Yes, close it")
        self.assertEqual(self.state("y")[0], "done")

    def test_hand_it_back(self):
        self.pm("task", "add", "k", "Blocked one")
        self.pm("task", "move", "k", "blocked", "--owner", "you", "--note",
                "Which colour?")
        self.answer("k", "Hand it back to the PM")
        self.assertEqual(self.state("k"), ("backlog", "pm"))
        self.told("k", "Hand it back to the PM")
        self.pm("task", "add", "m", "Mine")
        self.pm("task", "move", "m", "backlog", "--owner", "you")
        self.answer("m", "Hand it back to the PM", text="No time")
        self.assertEqual(self.state("m"), ("backlog", "pm"))
        self.assertNotIn("task:k", self.keys())
        self.assertNotIn("task:m", self.keys())

    def test_done(self):
        self.pm("task", "add", "m", "Mine")
        self.pm("task", "move", "m", "backlog", "--owner", "you")
        self.answer("m", "Done")
        self.assertEqual(self.state("m"), ("done", "you"))
        self.told("m", "Done")


# ------------------------------------------------------------ Chrome

def _chrome_seed(conn):
    """The demo board with its own needs-you tasks closed, then: a task in
    progress the PM asked about (n-ask), one in review owned by you
    (n-you) and one in review owned by the PM (n-pm, never a question)."""
    from tests.test_needs_ask_board import P as DEMO
    S = db.active_sprint(conn, DEMO)["name"]
    for t in db.list_tasks(conn, DEMO):
        if db.needs_you(t):
            db.update_task(conn, DEMO, t["slug"], status="done")
    db.add_task(conn, DEMO, "n-ask", "Contract text", sprint=S, priority="P1")
    db.update_task(conn, DEMO, "n-ask", status="in_progress", owner="worker",
                   branch="pm/n-ask")
    na.ask(conn, DEMO, "n-ask", CONTRACT)
    db.add_task(conn, DEMO, "n-you", "Merge the nav", sprint=S, priority="P2")
    db.update_task(conn, DEMO, "n-you", status="review", owner="you",
                   branch="pm/n-you")
    db.add_task(conn, DEMO, "n-pm", "The PM's to merge", sprint=S,
                priority="P0")
    db.update_task(conn, DEMO, "n-pm", status="review", owner="pm",
                   branch="pm/n-pm")




@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestAnsweredStaysAnsweredInChrome(unittest.TestCase):
    """The Needs you strip at 1440 and 390 px: a task in review owned by
    the PM is not in it; the answered question leaves it and doesn't come
    back when the PM moves the task to review and merges it."""

    @classmethod
    def setUpClass(cls):
        from tests.test_board_leftovers_4 import Browser
        cls.b = Browser(cls, n_tasks=6, prepare=_chrome_seed)

    def conn(self):
        c = db.connect(self.b.db_path)
        self.addCleanup(c.close)
        return c

    def load(self, w):
        b = self.b
        b.size(w, 900)
        b.open("/?project=demo")
        b.js("sessionStorage.setItem('pm-needs-expanded', '1'), 1")
        b.open("/?project=demo")
        b.wait("document.querySelectorAll('#needs-list .needs-q').length "
               ">= 1", 10)
        time.sleep(0.3)
        self.assertFalse(b.js("document.documentElement.scrollWidth > "
                              "innerWidth"), "overflow at %d" % w)
        return b

    def rows(self):
        return self.b.js("[...document.querySelectorAll('#needs-list > li >"
                         " .needs-row')].map(n => n.dataset.id)")

    def test_answer_then_the_pm_merges(self):
        from tests.test_needs_ask_board import digit, enter
        b = self.load(1440)
        self.assertEqual(sorted(self.rows()), ["demo--n-ask", "demo--n-you"])
        self.assertEqual(b.js("document.getElementById('needs-count')"
                              ".textContent"), "2")
        self.assertNotIn("The PM's to merge", b.js(
            "document.getElementById('needs-strip').innerText"))
        b.shot("answered-1440-before")
        sel = '.needs-row[data-id="demo--n-ask"]'
        b.js("document.querySelector(%s).focus(), 1" % json.dumps(sel))
        digit(b, 1)
        b.wait("document.activeElement.classList.contains('needs-send')")
        b.shot("answered-1440-open")
        enter(b)
        b.wait("!document.querySelector(%s)" % json.dumps(sel), 8)
        t = db.get_task(self.conn(), "demo", "n-ask")
        self.assertEqual((t["status"], t["owner"]), ("in_progress", "worker"))
        b.wait("document.querySelector('.needs-sent') && document"
               ".querySelector('.needs-sent').innerText.indexOf('Accept and "
               "merge') >= 0", 5)
        b.shot("answered-1440-sent")
        # The PM moves it to review (owner pm), then merges it: it never
        # comes back.
        db.update_task(self.conn(), "demo", "n-ask", status="review",
                       owner="pm")
        b.wait("document.getElementById('board').innerText.indexOf("
               "'Contract text') >= 0", 10)
        time.sleep(3)  # a poll or two
        self.assertEqual(self.rows(), ["demo--n-you"])
        db.update_task(self.conn(), "demo", "n-ask", status="done")
        time.sleep(3)
        self.assertEqual(self.rows(), ["demo--n-you"])
        b.shot("answered-1440-after-merge")
        self.load(390)
        self.assertEqual(self.rows(), ["demo--n-you"])
        self.assertEqual(b.js("document.getElementById('needs-count')"
                              ".textContent"), "1")
        b.shot("answered-390-after-merge")
