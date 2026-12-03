"""Needs you as questions (needs-you-simple-ask; pmtool/needs_ask.py,
needs_ask_cli.py, routes/needs_ask.py; docs/needs-you.md): asking with
``pm task ask``, each built-in question, answering by the CLI and the API,
the state each answer leaves the task in, undo, and delivery to the PM and
to a squad's lead, checked from the reader's side (what the reader's own
command prints, and its exit code). The board's strip is in
tests/test_needs_ask_board.py."""
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

from pmtool import (assistant, db, inbox_feed, needs_ask as na, needs_pm,
                    plugin_trust, squad_messages as sm, squads)
from tests.test_server import ServerTestCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P = "alpha"
LAYOUT = {"questions": [{"header": "Layout", "question": "Cards or a list?",
                         "options": [{"label": "Cards", "description": "one "
                                      "card per item"},
                                     {"label": "List", "description": "one "
                                      "line per item"}]}]}


def env_for(who, dbfile):
    """The environment of a process run by ``who``: the user at a terminal,
    the PM session (a host session; hosts are off on a temp database, so
    it counts as the PM), or the lead of squad web."""
    env = {k: v for k, v in os.environ.items()
           if k not in plugin_trust.AGENT_ENVS and k != "PM_PARENT_SESSION"
           and not k.startswith("PM_WORKER") and k not in ("PM_SQUAD",
                                                           "PM_REQUEST")}
    env["PM_DB"] = dbfile
    if who == "pm":
        env["CLAUDECODE"] = "1"
    elif who == "lead":
        env.update(PM_AGENT="1", PM_SQUAD="web")
    return env


class Base(ServerTestCase):
    def setUp(self):
        super().setUp()
        c = db.connect()
        self.addCleanup(c.close)
        self.c = c
        squads.add_squad(c, P, "web", goal="front end")
        db.add_task(c, P, "rev", "Merge the nav")
        db.update_task(c, P, "rev", status="review", owner="you",
                       branch="pm/rev", notes="LGTM: 3 files, tests 42/42")
        db.add_task(c, P, "plain", "Write the copy")
        db.update_task(c, P, "plain", status="review", owner="you")
        db.add_task(c, P, "blk", "Pick the colours")
        db.update_task(c, P, "blk", status="blocked", owner="you",
                       notes="Violet or green for the accent?")
        db.add_task(c, P, "mine", "Renew the domain", owner="you")
        db.add_task(c, P, "esc", "web-xs-auth: decide the login flow",
                    owner="you", detail="From squad web: password or "
                    "magic link?")
        db.add_task(c, P, "wt", "Squad work", squad="web")
        db.update_task(c, P, "wt", status="review", owner="you",
                       branch="pm/wt")

    def pm(self, who, *argv, rc=None):
        p = subprocess.run([sys.executable, "-m", "pmtool", "-p", P] +
                           list(argv), cwd=ROOT, capture_output=True,
                           text=True, timeout=60,
                           env=env_for(who, self.dbfile))
        if rc is not None:
            self.assertEqual(p.returncode, rc, p.stdout + p.stderr)
        return p

    def item(self, key):
        return na.find(self.c, P, key)

    def task(self, slug):
        return db.get_task(self.c, P, slug)

    def labels(self, key):
        return [o["label"] for o in self.item(key)["questions"][0]["options"]]


class TestBuiltInQuestions(Base):
    def test_review_with_a_branch(self):
        it = self.item("task:rev")
        self.assertEqual((it["kind"], it["question"], it["asker"]["label"]),
                         ("review", "Merge this?", "The PM"))
        self.assertEqual(self.labels("task:rev"), [
            "Merge it", "Send it back", "Look at it first", "Drop the work"])
        o = {x["label"]: x for x in it["questions"][0]["options"]}
        self.assertEqual(o["Merge it"]["description"],
                         "The PM merges pm/rev into main and closes the task.")
        self.assertEqual(o["Send it back"]["text"], "required")
        self.assertTrue(o["Look at it first"]["open"])
        self.assertIn("can't be brought back", o["Drop the work"]["confirm"])
        self.assertTrue(it["questions"][0]["other"])
        self.assertEqual(it["context"], "LGTM: 3 files, tests 42/42")

    def test_review_without_a_branch(self):
        it = self.item("task:plain")
        self.assertEqual(it["question"], "Is this done?")
        self.assertEqual(self.labels("task:plain"),
                         ["Yes, close it", "Not yet", "Look at it first"])

    def test_blocked_reads_its_note_as_the_question(self):
        it = self.item("task:blk")
        self.assertEqual((it["kind"], it["question"]),
                         ("blocked", "Violet or green for the accent?"))
        self.assertEqual(self.labels("task:blk"),
                         ["Answer it", "Hand it back to the PM"])
        self.assertFalse(it["questions"][0]["other"])
        db.update_task(self.c, P, "blk", notes="")
        self.assertEqual(self.item("task:blk")["question"],
                         "It's blocked and the note doesn't say why. What "
                         "next?")

    def test_escalation_from_a_squad(self):
        it = self.item("task:esc")
        self.assertEqual(it["kind"], "escalation")
        self.assertEqual(it["question"], "Squad web needs a decision: "
                         "web-xs-auth: decide the login flow")
        self.assertEqual(it["context"], "From squad web: password or magic "
                         "link?")

    def test_yours(self):
        it = self.item("task:mine")
        self.assertEqual((it["kind"], it["question"]),
                         ("yours", "This is yours: what next?"))
        self.assertEqual(self.labels("task:mine"),
                         ["Done", "Hand it back to the PM", "Keep it"])

    def test_a_squad_task_is_asked_by_its_lead_once_launched(self):
        self.assertEqual(self.item("task:wt")["asker"]["who"], "pm")
        squads.update_squad(self.c, P, "web", lead_session="0" * 8 + "-1111-"
                            "2222-3333-" + "4" * 12)
        it = self.item("task:wt")
        self.assertEqual((it["asker"]["who"], it["asker"]["label"]),
                         ("lead", "The lead of squad web"))
        o = it["questions"][0]["options"][0]
        self.assertEqual(o["said"], "The lead of squad web merges it.")


class TestAsking(Base):
    def test_ask_moves_the_task_to_you_with_the_question(self):
        db.add_task(self.c, P, "lay", "Inbox layout")
        p = self.pm("pm", "task", "ask", "lay", "--data", json.dumps(LAYOUT),
                    rc=0)
        self.assertIn("asked the user about lay", p.stdout)
        t = self.task("lay")
        self.assertEqual((t["status"], t["owner"]), ("blocked", "you"))
        it = self.item("task:lay")
        self.assertEqual((it["kind"], it["question"], it["header"]),
                         ("ask", "Cards or a list?", "Layout"))
        self.assertEqual(self.labels("task:lay"), ["Cards", "List"])
        # In review it stays in review.
        self.pm("pm", "task", "ask", "rev", "--data", json.dumps(LAYOUT),
                rc=0)
        self.assertEqual(self.task("rev")["status"], "review")
        self.assertEqual(self.item("task:rev")["kind"], "ask")

    def test_ask_without_choices_is_refused_with_what_to_give(self):
        for data in (None, "{}", '{"questions": [{"header": "X", '
                     '"question": "Y?"}]}'):
            argv = ["task", "ask", "mine"] + (["--data", data] if data
                                              else [])
            p = self.pm("pm", *argv, rc=2)
            self.assertIn("2 to 4 choices", p.stderr)
            self.assertIn('"options"', p.stderr)
        self.assertEqual(self.task("mine")["status"], "backlog")

    def test_who_may_ask(self):
        p = self.pm("user", "task", "ask", "mine", "--data",
                    json.dumps(LAYOUT), rc=2)
        self.assertIn("pm request add", p.stderr)
        # A lead asks only about its own squad's tasks.
        p = self.pm("lead", "task", "ask", "mine", "--data",
                    json.dumps(LAYOUT), rc=2)
        self.assertIn("isn't in squad web", p.stderr)
        self.pm("lead", "task", "ask", "wt", "--data", json.dumps(LAYOUT),
                rc=0)
        self.assertEqual(self.item("task:wt")["asker"]["label"],
                         "The lead of squad web")
        db.update_task(self.c, P, "mine", status="done")
        with self.assertRaises(ValueError):
            na.ask(self.c, P, "mine", LAYOUT)

    def test_an_ask_closes_when_someone_else_moves_the_task(self):
        na.ask(self.c, P, "mine", LAYOUT)
        db.update_task(self.c, P, "mine", status="in_progress", owner="pm")
        db.update_task(self.c, P, "mine", status="review", owner="you",
                       branch="pm/mine")
        self.assertEqual(self.item("task:mine")["kind"], "review")


class TestAnswering(Base):
    def answer(self, key, label=None, other="", confirm=False, status=200):
        body = {"key": key, "answers": [{"selected": [label] if label else
                                         [], "other": other}]}
        if confirm:
            body["confirm"] = True
        return self.post("/api/needs/%s/answer" % P, body, status)

    def state(self, slug):
        t = self.task(slug)
        return t["status"], t["owner"]

    def test_get_lists_every_kind(self):
        sm.ask(self.c, P, "web", LAYOUT)
        d = self.get("/api/needs?project=" + P)
        kinds = {i["key"]: i["kind"] for i in d["items"]}
        self.assertEqual(kinds, {"task:rev": "review", "task:plain": "review",
                                 "task:blk": "blocked", "task:mine": "yours",
                                 "task:esc": "escalation",
                                 "task:wt": "review", "squad:web": "squad"})
        self.assertEqual(d["count"], 7)
        sq = [i for i in d["items"] if i["kind"] == "squad"][0]
        self.assertEqual(sq["asker"]["label"], "The lead of squad web")
        # Every project when no project is given.
        self.assertEqual(self.get("/api/needs")["count"], 7)
        self.assertEqual(self.request("GET", "/api/needs?project=nope")[0]
                         .status, 404)

    def test_merge_it(self):
        d = self.answer("task:rev", "Merge it")
        self.assertEqual(d["answer"]["said"], "The PM merges it.")
        self.assertEqual(self.state("rev"), ("review", "pm"))
        self.assertIn("Your answer to “Merge this?”: Merge it",
                      self.task("rev")["notes"])
        self.assertNotIn("task:rev", [i["key"] for i in d["needs"]["items"]])
        self.assertIn(self.task("rev")["id"], d["needs"]["kept"])
        r = d["needs"]["answered"][0]
        self.assertEqual((r["key"], r["choice"], r["read"], r["can_undo"]),
                         ("task:rev", "Merge it", False, True))

    def test_send_it_back_needs_words(self):
        e = self.answer("task:rev", "Send it back", status=400)
        self.assertIn("needs your words", e["error"])
        self.answer("task:rev", "Send it back", "Keep the old footer")
        self.assertEqual(self.state("rev"), ("backlog", "pm"))
        self.assertIn("Send it back: Keep the old footer",
                      self.task("rev")["notes"])

    def test_drop_the_work_needs_a_confirmation(self):
        e = self.answer("task:rev", "Drop the work", status=409)
        self.assertIn("Drop the unmerged work on pm/rev?", e["confirm"])
        self.assertEqual(self.state("rev"), ("review", "you"))
        self.answer("task:rev", "Drop the work", confirm=True)
        self.assertEqual(self.state("rev"), ("review", "pm"))
        a = na.unread_for_pm(self.c, P)[0]
        self.assertEqual((a["task"], a["choice"]), ("rev", "Drop the work"))

    def test_look_at_it_first_is_not_an_answer(self):
        e = self.answer("task:rev", "Look at it first", status=400)
        self.assertIn("only opens the task", e["error"])

    def test_other_words(self):
        self.answer("task:rev", None, "Merge after the release")
        self.assertEqual(self.state("rev"), ("review", "pm"))
        self.assertEqual(na.unread_for_pm(self.c, P)[0]["text"],
                         "Merge after the release")

    def test_review_without_a_branch(self):
        self.answer("task:plain", "Yes, close it")
        self.assertEqual(self.task("plain")["status"], "done")

    def test_blocked_answers_unblock(self):
        self.answer("task:blk", "Answer it", "Violet")
        self.assertEqual(self.state("blk"), ("backlog", "pm"))
        self.assertIn("Violet", self.task("blk")["notes"])
        e = self.answer("task:esc", "Answer it", status=400)
        self.assertIn("needs your words", e["error"])
        self.answer("task:esc", "Hand it back to the PM")
        self.assertEqual(self.state("esc"), ("backlog", "pm"))
        # A blocked task's own words are not an "Other" choice.
        db.add_task(self.c, P, "b2", "Another")
        db.update_task(self.c, P, "b2", status="blocked", owner="you")
        self.assertIn("Pick one of the choices",
                      self.answer("task:b2", None, "x", status=400)["error"])

    def test_yours(self):
        self.answer("task:mine", "Hand it back to the PM", "No time")
        self.assertEqual(self.state("mine"), ("backlog", "pm"))
        db.add_task(self.c, P, "m2", "Second", owner="you")
        self.answer("task:m2", "Done")
        self.assertEqual(self.state("m2"), ("done", "you"))

    def test_keep_it_leaves_the_list_until_the_task_changes(self):
        d = self.answer("task:mine", "Keep it")
        self.assertEqual(self.state("mine"), ("backlog", "you"))
        mine = self.task("mine")
        self.assertIn(mine["id"], d["needs"]["kept"])
        self.assertNotIn("task:mine", [i["key"] for i in d["needs"]["items"]])
        self.assertEqual(d["needs"]["answered"], [])  # nothing to deliver
        self.assertEqual(na.unread_for_pm(self.c, P), [])
        keys = [i["key"] for i in inbox_feed.build(self.c, P)[0]]
        self.assertNotIn("task:mine", keys)
        self.assertIn("task:rev", keys)
        db.update_task(self.c, P, "mine", status="in_progress")
        self.assertEqual(self.item("task:mine")["kind"], "yours")

    def test_a_structured_ask(self):
        na.ask(self.c, P, "mine", LAYOUT)
        self.answer("task:mine", "List")
        self.assertEqual(self.state("mine"), ("backlog", "pm"))
        self.assertIn("Your answer to “Cards or a list?”: List",
                      self.task("mine")["notes"])
        a = na.unread_for_pm(self.c, P)[0]
        self.assertEqual(a["answers"][0]["selected"], ["List"])

    def test_a_stale_question_is_refused(self):
        it = self.item("task:rev")
        db.update_task(self.c, P, "rev", notes="changed")
        e = self.post("/api/needs/%s/answer" % P, {
            "key": "task:rev", "answers": [{"selected": ["Merge it"]}],
            "seen": {"ask_id": None, "updated": it["task"]["updated"] + "x"}},
            409)
        self.assertTrue(e["stale"])

    def test_squad_question_and_request_questions(self):
        sm.ask(self.c, P, "web", LAYOUT)
        with mock.patch("pmtool.squad_reach.kick", return_value="none"):
            self.answer("squad:web", "Cards")
        self.assertIsNone(sm.view(self.c, P, "web")["question"])
        rid = assistant.submit(self.c, P, "Tidy the inbox", assistant=False)
        rid = rid["request"]["id"]
        assistant._say(self.c, P, rid, "assistant", {
            "kind": "questions", "round": 1, "questions":
            assistant.clean_questions(LAYOUT)["questions"]})
        self.c.execute("UPDATE requests SET status = 'working' WHERE id = ?",
                       (rid,))
        self.c.commit()
        d = self.get("/api/needs?project=" + P)
        req = [i for i in d["items"] if i["kind"] == "request"]
        self.assertEqual([i["key"] for i in req], ["request:%d" % rid])
        self.assertEqual(req[0]["asker"]["label"],
                         "The assistant, on your request #%d" % rid)
        with mock.patch.object(assistant, "_resume") as resume:
            self.answer("request:%d" % rid, "List")
        self.assertTrue(resume.called)

    def test_cli_shows_then_answers(self):
        p = self.pm("user", "task", "answer", "rev", rc=0)
        self.assertIn("The PM asks about rev (Merge the nav):", p.stdout)
        self.assertIn("1  Merge it: The PM merges pm/rev", p.stdout)
        self.assertIn("pm task answer rev --choice N", p.stdout)
        p = self.pm("user", "task", "answer", "rev", "--choice", "3", rc=2)
        self.assertIn("--confirm", p.stderr)
        p = self.pm("user", "task", "answer", "rev", "--choice", "merge it",
                    rc=0)
        self.assertIn("answered rev: Merge it. The PM merges it.", p.stdout)
        self.assertEqual(self.state("rev"), ("review", "pm"))
        p = self.pm("pm", "task", "answer", "blk", "--choice", "2", rc=2)
        self.assertIn("is the user's", p.stderr)


class TestUndo(Base):
    def test_undo_puts_everything_back(self):
        na.ask(self.c, P, "mine", LAYOUT)
        before = self.task("mine")
        na.answer(self.c, P, "task:mine", [{"selected": ["Cards"]}])
        d = self.post("/api/needs/%s/undo" % P, {"key": "task:mine"})
        t = self.task("mine")
        self.assertEqual((t["status"], t["owner"], t["notes"]),
                         (before["status"], before["owner"], before["notes"]))
        self.assertEqual(self.item("task:mine")["kind"], "ask")
        self.assertEqual(d["needs"]["answered"], [])
        self.assertEqual(na.unread_for_pm(self.c, P), [])

    def test_undo_by_cli(self):
        self.pm("user", "task", "answer", "blk", "--choice", "1", "--text",
                "Violet", rc=0)
        self.pm("user", "task", "answer", "blk", "--undo", rc=0)
        self.assertEqual(self.task("blk")["status"], "blocked")

    def test_no_undo_once_read_or_moved(self):
        na.answer(self.c, P, "task:rev", [{"selected": ["Merge it"]}])
        na.mark_read(self.c, P, na.unread_for_pm(self.c, P))
        e = self.post("/api/needs/%s/undo" % P, {"key": "task:rev"}, 400)
        self.assertIn("has read your answer", e["error"])
        r = self.get("/api/needs?project=" + P)["answered"][0]
        self.assertEqual((r["read"], r["can_undo"]), (True, False))
        na.answer(self.c, P, "task:blk", [{"selected": ["Hand it back to "
                                                         "the PM"]}])
        db.update_task(self.c, P, "blk", status="in_progress")
        e = self.post("/api/needs/%s/undo" % P, {"key": "task:blk"}, 400)
        self.assertIn("changed after you answered", e["error"])
        # Moving the task acted on the answer: it no longer waits on the PM.
        self.assertEqual([a["task"] for a in na.unread_for_pm(self.c, P)], [])


class TestDeliveryToThePM(Base):
    """From the PM's side: its own commands print the answer and exit as
    pm request wait does, until it reads them with pm task answers."""

    def test_wait_status_and_reading(self):
        p = self.pm("pm", "request", "wait", "--timeout", "0")
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.post("/api/needs/%s/answer" % P, {
            "key": "task:rev", "answers": [{"selected": ["Send it back"],
                                            "other": "Rename the button"}]})
        p = self.pm("pm", "request", "wait", "--timeout", "0")
        self.assertEqual(p.returncode, 0, p.stderr)
        # The PM (an agent) reads the question and the answer quoted
        # (tests/test_status_line_fence.py).
        self.assertIn("task rev: the user answered “Merge this?”: “Send it "
                      "back: Rename the button”", p.stdout)
        self.assertIn("pm task answers", p.stdout)
        out = json.loads(self.pm("pm", "request", "wait", "--timeout", "0",
                                 "--json").stdout)
        self.assertEqual(out["needs_pm"]["answers"][0]["task"], "rev")
        # The commands it runs between steps lead with it.
        for argv in (("status",), ("next",)):
            p = self.pm("pm", *argv)
            self.assertTrue(p.stdout.startswith("Waiting on the PM, handle "
                                                "first: task rev: the user "
                                                "answered"), p.stdout[:300])
        # The user reading it marks nothing.
        self.pm("user", "task", "answers", rc=0)
        self.assertEqual(len(na.unread_for_pm(self.c, P)), 1)
        p = self.pm("pm", "task", "answers", rc=0)
        self.assertIn("Rename the button", p.stdout)
        self.assertEqual(na.unread_for_pm(self.c, P), [])
        p = self.pm("pm", "request", "wait", "--timeout", "0")
        self.assertEqual((p.returncode, p.stdout), (1, ""))
        # The board shows it read.
        r = self.get("/api/needs?project=" + P)["answered"][0]
        self.assertTrue(r["read"])

    def test_needs_pm_check_counts_it(self):
        na.answer(self.c, P, "task:mine", [{"selected": ["Done"]}])
        n = needs_pm.check(self.c, P)
        self.assertEqual((n["count"], n["answers"][0]["choice"]),
                         (1, "Done"))
        self.assertIn("Read the user's answers (pm task answers)",
                      needs_pm.summary_line(n))


class TestDeliveryToALead(Base):
    """From the lead's side: the answer to its question arrives in its
    squad's thread, so its own pm next leads with it."""

    def test_lead_asks_and_reads_the_answer(self):
        self.pm("lead", "task", "ask", "wt", "--data", json.dumps(LAYOUT),
                rc=0)
        with mock.patch("pmtool.squad_reach.kick",
                        return_value="none") as kick:
            d = self.post("/api/needs/%s/answer" % P, {
                "key": "task:wt", "answers": [{"selected": ["Cards"],
                                               "other": ""}]})
        self.assertEqual(kick.call_args[0][1:], (P, "web"))
        self.assertEqual(d["answer"]["reader"], "lead")
        self.assertEqual(na.unread_for_pm(self.c, P), [])  # not the PM's
        r = d["needs"]["answered"][0]
        self.assertEqual((r["reader_label"], r["read"]),
                         ("The lead of squad web", False))
        p = self.pm("lead", "next", rc=0)
        self.assertIn("About task wt (Squad work): Cards or a list? You "
                      "answered: Cards", p.stdout)
        # Once the lead has read it the board says so, and it can't be undone.
        r = self.get("/api/needs?project=" + P)["answered"][0]
        self.assertTrue(r["read"])
        self.assertFalse(r["can_undo"])
        self.assertEqual(self.post("/api/needs/%s/undo" % P,
                                   {"key": "task:wt"}, 400)["error"][:8],
                         "the lead")


class TestFeedSentences(unittest.TestCase):
    def test_inbox_and_activity_sentences(self):
        s = inbox_feed.sentence
        self.assertEqual(s({"kind": "task_ask", "data": {
            "by": "pm", "questions": LAYOUT["questions"]}}, "Inbox"),
            "The PM asked you about Inbox: Cards or a list?")
        self.assertEqual(s({"kind": "task_answer", "data": {
            "choice": "Merge it"}}, "Nav"), "You answered on Nav: Merge it")
        self.assertEqual(s({"kind": "task_answer_read", "data": {}}, "Nav"),
                         "The PM read your answer on Nav")
        from tests import board_files
        js = board_files.read("needs-ask-data.js")
        for kind in na.EVENT_KINDS:
            self.assertIn('eventKind("%s"' % kind, js)


if __name__ == "__main__":
    unittest.main()
