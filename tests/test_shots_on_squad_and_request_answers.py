"""Images on your answers to a squad lead's round of questions and to the
request assistant's questions (task shots-on-squad-and-request-answers;
docs/spikes/needs-you-images.md, sections 2.3, 2.4, 5, 7 and 10 item 5):
``needs_ask.answer`` with ``images`` on ``squad:NAME`` and ``request:ID``
(pmtool/answer_images.py), the two answers routes' ``images``, ``pm squad
answer --image PATH``, what the lead and the assistant read, deletion with
the squad or the request, and the read-only setup item taking none. The
Chrome checks need PM_BROWSER_TESTS=1 (and Chrome); screenshots go to
PM_SHOTS_DIR=<dir>. No real ``claude`` is started: the assistant's resume is
caught (or, in RequestResumeWithFakeAssistant, read from the fake binary of
tests/fake_assistant.py)."""

import json
import os
import re
import time
import unittest
from unittest import mock

from pmtool import (answer_images, assistant, db, image_delivery as idl,
                    images, needs_ask as na, requests_store as rs,
                    squad_claim, squad_messages as sm, squad_type_use,
                    squads)
from tests import image_fixtures as fx
from tests.test_image_delivery import LAYOUT, LEAD, PM, USER, Base
from tests.test_images_routes import ImagesServerCase
from tests.test_request_assistant import CLICase

P = "alpha"
CARDS = [{"selected": ["Cards"], "other": ""}]


def fence_of(text):
    """The fence ``text`` names in ``(N backticks)``, and what is inside
    it."""
    n = int(re.search(r"\((\d+) backticks\)", text).group(1))
    f = "`" * n
    start = text.index(f + "text\n") + len(f) + 5
    end = text.index("\n" + f + "\n", start)
    return f, text[start:end], text[end + len(f) + 2:]


def waiting_request(conn, project=P, body="Tidy the inbox"):
    """A request whose assistant asked a round (LAYOUT) and waits on you,
    with no assistant run (as tests/test_needs_ask.py makes one)."""
    rid = assistant.submit(conn, project, body, assistant=False)[
        "request"]["id"]
    assistant._say(conn, project, rid, "assistant", {
        "kind": "questions", "round": 1, "questions":
        assistant.clean_questions(LAYOUT)["questions"]})
    conn.execute("UPDATE requests SET status = 'working' WHERE id = ?",
                 (rid,))
    conn.commit()
    return rid


class AnswerImagesBase(Base):
    def setUp(self):
        super().setUp()
        k = mock.patch("pmtool.squad_reach.kick", return_value="none")
        k.start()
        self.addCleanup(k.stop)
        sm.ask(self.c, P, "web", LAYOUT, by=sm.LEAD)

    def draft(self, key, w=4, h=3, data=None, project=P):
        return images.add_draft(self.c, project, key,
                                data if data is not None else fx.png(w, h))

    def rows(self):
        return [dict(r) for r in self.c.execute(
            "SELECT * FROM images ORDER BY position, id")]

    def event_of(self, kind, message):
        eid = answer_images.message_event(self.c, P, kind, message)
        return db._event_data(self.c.execute(
            "SELECT data FROM events WHERE id = ?", (eid,)).fetchone()[0])


class SquadRoundAnswerImages(AnswerImagesBase):
    """A lead's round, answered with images: the row ties, what the lead
    reads, the refusals, deletion with the squad."""

    def answer(self, ids, files=()):
        return na.answer(self.c, P, "squad:web", CARDS, images=ids,
                         files=files)

    def test_drafts_tie_to_the_answer_message(self):
        a, b = self.draft("squad:web", 4, 3), self.draft("squad:web", 2, 5)
        out = self.answer([b["id"], a["id"]])
        self.assertEqual([i["id"] for i in out["images"]], [b["id"], a["id"]])
        msg = sm.view(self.c, P, "web")["messages"][-1]
        self.assertEqual((msg["id"], msg["kind"], msg["author"]),
                         (out["message"], "answer", "you"))
        self.assertEqual([(r["id"], r["owner"], r["state"], r["draft_key"],
                           r["squad_message_id"], r["request_message_id"],
                           r["event_id"], r["task_id"], r["position"],
                           r["author"]) for r in self.rows()],
                         [(b["id"], "squad_answer", "attached", None,
                           out["message"], None, None, None, 0, "you"),
                          (a["id"], "squad_answer", "attached", None,
                           out["message"], None, None, None, 1, "you")])
        self.assertEqual(self.event_of("squad_message", out["message"])[
            "images"], [b["id"], a["id"]])
        self.assertEqual(images.drafts(self.c, P, "squad:web"), [])
        self.assertEqual(images.where(self.c, self.rows()[0]),
                         "squad web round 1")
        self.assertIsNone(sm.view(self.c, P, "web")["question"])
        # Sent: an attached image stays with it.
        with self.assertRaises(images.Refused) as e:
            images.remove_draft(self.c, P, a["id"])
        self.assertEqual(str(e.exception), images.ATTACHED_STAYS)

    def test_what_the_lead_reads(self):
        d = self.draft("squad:web", 1440, 900)
        out = self.answer([d["id"]])
        path = out["images"][0]["path"]
        self.assertEqual(path, os.path.join(self.home, "images",
                                            d["id"] + ".png"))
        line = "    image: %s (PNG, 1440 x 900, %s)" % (
            path, images.fmt_size(d["bytes"]))
        # pm squad thread, as the lead: inside the fence, the sentence after.
        text = self.ok_as(LEAD, "squad", "thread", "web", "--no-mark")
        f, inside, after = fence_of(text)
        self.assertIn("you answered round 1 (", inside)
        self.assertIn("    Layout: Cards\n" + line, inside)
        self.assertTrue(after.startswith(idl.SENTENCE + "\n"), after)
        # Its unread read and the wake/launch prompt: the same line inside
        # the fence, the sentence in the head line.
        for text in (self.ok_as(LEAD, "squad", "thread", "web", "--unread",
                                "--no-mark"),
                     sm.for_prompt(self.c, P, "web", mark=False)["text"],
                     squad_claim.take(self.c, P, "web")["text"]):
            with self.subTest(text=text[:60]):
                f, inside, _ = fence_of(text)
                self.assertIn("answers to your questions, round 1:\n"
                              "    Layout: Cards or a list? -> Cards\n" +
                              line, inside)
                self.assertIn(idl.SENTENCE, text.split("\n")[0])
        # --json: the answer message carries the agent shape.
        j = json.loads(self.ok_as(LEAD, "--json", "squad", "thread", "web",
                                  "--no-mark"))
        m = [m for m in j["messages"] if m["id"] == out["message"]][0]
        self.assertEqual(m["images"], out["images"])
        self.assertEqual(set(m["images"][0]), {
            "id", "path", "type", "width", "height", "bytes", "missing",
            "removed"})
        # A missing file is said, never an error.
        os.unlink(path)
        self.assertIn("    image: %s (missing: no longer on this computer)"
                      % path, self.ok_as(LEAD, "squad", "thread", "web",
                                         "--no-mark"))

    def test_deleting_the_squad_takes_its_images(self):
        d = self.draft("squad:web")
        out = self.answer([d["id"]])
        path = out["images"][0]["path"]
        squads.remove_squad(self.c, P, "web", force=True)
        self.assertEqual(self.rows(), [])
        self.assertTrue(os.path.isfile(path))  # never inside a transaction
        images.sweep(self.c, apply=True, now=time.time() + 3600)
        self.assertFalse(os.path.exists(path))

    def refused(self, ids, words, files=()):
        before = self.rows()
        with self.assertRaises(images.Refused) as e:
            self.answer(ids, files)
        self.assertEqual(str(e.exception), words)
        # Nothing was answered: the round still waits, no answer message.
        v = sm.view(self.c, P, "web")
        self.assertIsNotNone(v["question"])
        self.assertEqual([m["kind"] for m in v["messages"]], ["question"])
        self.assertEqual(self.rows(), before)

    def test_refusals_roll_the_answer_back(self):
        mine = self.draft("squad:web", 1, 1)
        other_key = self.draft("task:rev", 2, 1)
        db.add_task(self.c, "beta", "b1", "Beta's", owner="you")
        other_project = self.draft("task:b1", 3, 1, project="beta")
        for ids in ([mine["id"], other_key["id"]], [other_project["id"]],
                    ["nope"], ["0" * 32], [mine["id"], mine["id"]]):
            with self.subTest(ids=ids):
                self.refused(ids, images.NOT_A_DRAFT)
        self.refused([mine["id"]] * 7, images.TOO_MANY)
        files = idl.store_user_files(self.c, [self.pic("%d.png" % i,
                                                       fx.png(i + 5, 2))
                                              for i in range(6)])
        self.refused([mine["id"]], images.TOO_MANY, files)
        idl.discard(files)
        # Still a draft of the round, and it can go now.
        out = self.answer([mine["id"]])
        self.assertEqual(len(out["images"]), 1)

    def test_no_images_is_as_before(self):
        out = self.answer(None)
        self.assertEqual(out["images"], [])
        self.assertNotIn("images", self.event_of("squad_message",
                                                 out["message"]))
        text = sm.for_prompt(self.c, P, "web", mark=False)["text"]
        self.assertNotIn("image", text)



class SquadAnswerImageFlag(AnswerImagesBase):
    """pm squad answer NAME --data JSON --image PATH: the user at a
    terminal, with pm task answer --image's path rules and words."""

    DATA = json.dumps({"answers": CARDS})

    def answer(self, *paths, env=USER):
        argv = ["squad", "answer", "web", "--data", self.DATA]
        for p in paths:
            argv += ["--image", p]
        return self.as_(env, *argv)

    def test_attaches_each_file_in_order(self):
        a, b = self.pic("a.png"), self.pic("b.gif", fx.gif(30, 20))
        rc, out, err = self.answer(a, b)
        self.assertEqual(rc, 0, err)
        m = sm.view(self.c, P, "web")["messages"][-1]
        self.assertIn("answered round 1 of questions from squad web (message "
                      "%d) (2 images)" % m["id"], out)
        self.assertEqual([(r["type"], r["owner"], r["author"], r["position"],
                           r["squad_message_id"]) for r in self.rows()],
                         [("png", "squad_answer", "you", 0, m["id"]),
                          ("gif", "squad_answer", "you", 1, m["id"])])
        with open(a, "rb") as f, open(images.path_of(self.rows()[0]),
                                      "rb") as g:
            self.assertEqual(f.read(), g.read())
        self.assertIn("image: %s (GIF, 30 x 20" % images.path_of(
            self.rows()[1]), self.ok_as(LEAD, "squad", "thread", "web"))

    def test_json_receipt(self):
        a = self.pic("a.png")
        d = json.loads(self.ok_as(USER, "--json", "squad", "answer", "web",
                                  "--data", self.DATA, "--image", a))
        self.assertEqual(len(d["images"]), 1)
        self.assertTrue(os.path.isfile(d["images"][0]["path"]))
        self.assertEqual(d["message"]["kind"], "answer")

    def refused(self, *paths, env=USER):
        before = self.stored()
        rc, out, err = self.answer(*paths, env=env)
        self.assertEqual(rc, 2, out + err)
        self.assertEqual(self.stored(), before)  # nothing left behind
        self.assertEqual(self.rows(), [])
        self.assertIsNotNone(sm.view(self.c, P, "web")["question"])
        return err.strip()

    def test_each_refusal_in_pm_task_answers_words(self):
        home_file = os.path.join(self.home, "shot.png")
        with open(home_file, "wb") as f:
            f.write(fx.png(2, 2))
        link = os.path.join(self.files, "link.png")
        os.symlink(home_file, link)
        nope = os.path.join(self.files, "nope.png")
        svg = self.pic("logo.png", fx.SVG)
        a, b = self.pic("a.png"), self.pic("b.png")
        seven = [self.pic("%d.png" % i, fx.png(i + 1, 2)) for i in range(7)]
        cases = [
            ((home_file,), "pm: error: --image %s: that file is in pm's data "
             "home (%s), and nothing there is attached. Save the image in "
             "your repository, a worktree or the temp folder and attach "
             "that." % (home_file, self.home)),
            ((link,), "pm: error: --image %s: that file is in pm's data home "
             "(%s), and nothing there is attached. Save the image in your "
             "repository, a worktree or the temp folder and attach that."
             % (link, self.home)),
            ((self.files,), "pm: error: --image %s isn't a file." % self.files),
            ((nope,), "pm: error: --image %s can't be read: No such file or "
             "directory" % nope),
            ((svg,), "pm: error: %s is an SVG image, and SVG isn't accepted "
             "because it can carry scripts. Export it as PNG and add that."
             % svg),
            (tuple(seven), "pm: error: --image given 7 times: an answer "
             "carries at most 6 images."),
            ((a, b), "pm: error: --image %s: %s" % (b, images.DUPLICATE)),
        ]
        for paths, words in cases:
            with self.subTest(words=words[:60]):
                self.assertEqual(self.refused(*paths), words)
        with mock.patch.object(images, "PROJECT_MAX_BYTES", 10):
            self.assertIn("Project alpha already holds", self.refused(a))

    def test_an_agent_is_refused_before_any_file_is_read(self):
        a = self.pic("a.png")
        for env in (PM, LEAD):
            with self.subTest(env=env.get("PM_AGENT", "pm")):
                err = self.refused(a, env=env)
                self.assertIn("`pm squad answer` is for you", err)

    def test_no_open_round_and_nothing_is_kept(self):
        self.ok_as(USER, "squad", "answer", "web", "--data", self.DATA)
        before = self.stored()
        rc, out, err = self.answer(self.pic("a.png"))
        self.assertEqual(rc, 2, out + err)
        self.assertIn("has no question waiting on an answer", err)
        self.assertEqual(self.stored(), before)


class RequestAnswerImages(AnswerImagesBase):
    """The assistant's round on a request, answered with images: the row
    ties, the resume message, pm request show, refusals, deletion."""

    def setUp(self):
        super().setUp()
        self.rid = waiting_request(self.c)
        self.key = "request:%d" % self.rid
        r = mock.patch.object(assistant, "_resume")
        self.resume = r.start()
        self.addCleanup(r.stop)

    def answer(self, ids, files=()):
        return na.answer(self.c, P, self.key, CARDS, images=ids, files=files)

    def prompt(self):
        self.assertEqual(self.resume.call_count, 1)
        args = self.resume.call_args[0]
        self.assertEqual(args[:4], (self.c, P, self.rid, "answers"))
        return args[4]

    def test_drafts_tie_to_the_answers_message_and_the_resume_names_them(self):
        a = self.draft(self.key, 1440, 900)
        b = self.draft(self.key, data=fx.jpeg(800, 600))
        out = self.answer([a["id"], b["id"]])
        msgs = [m for m in assistant._messages(self.c, P, self.rid)
                if m["kind"] == "answers"]
        self.assertEqual(out["message"], msgs[0]["id"])
        self.assertEqual([(r["id"], r["owner"], r["state"], r["draft_key"],
                           r["request_message_id"], r["squad_message_id"],
                           r["event_id"], r["position"]) for r in self.rows()],
                         [(a["id"], "request_answer", "attached", None,
                           out["message"], None, None, 0),
                          (b["id"], "request_answer", "attached", None,
                           out["message"], None, None, 1)])
        self.assertEqual(self.event_of("request_message", out["message"])[
            "images"], [a["id"], b["id"]])
        self.assertEqual(images.where(self.c, self.rows()[0]),
                         "request #%d" % self.rid)
        # The assistant's resume message: each path inside the fence,
        # the sentence after it.
        text = self.prompt()
        f, inside, after = fence_of(text)
        paths = [i["path"] for i in out["images"]]
        self.assertEqual(inside, (
            "- Layout: Cards or a list? -> Cards\n"
            "  image: %s (PNG, 1440 x 900, %s)\n"
            "  image: %s (JPEG, 800 x 600, %s)" % (
                paths[0], images.fmt_size(a["bytes"]),
                paths[1], images.fmt_size(b["bytes"]))))
        self.assertTrue(all(os.path.isabs(p) for p in paths))
        self.assertTrue(after.startswith(idl.SENTENCE + "\n\nContinue: "),
                        after)
        self.assertTrue(text.startswith("The user answered your questions "
                                        "(round 1 of 2), as reference data"))

    def test_pm_request_show(self):
        out = self.answer([self.draft(self.key, 10, 20)["id"]])
        path = out["images"][0]["path"]
        text = self.ok_as(PM, "request", "show", str(self.rid))
        f, inside, after = fence_of(text)
        self.assertIn("  you answered Layout: Cards\n    image: %s (PNG, 10 x "
                      "20, " % path, inside)
        self.assertEqual(after.strip(), idl.SENTENCE)
        d = json.loads(self.ok_as(PM, "--json", "request", "show",
                                  str(self.rid)))
        m = [m for m in d["messages"] if m["kind"] == "answers"][0]
        self.assertEqual(m["images"], out["images"])
        self.assertTrue(all("images" not in x for x in d["messages"]
                            if x["kind"] != "answers"))
        self.assertIn(path, self.ok_as(USER, "request", "show",
                                       str(self.rid)))

    def test_deleting_the_request_takes_its_images(self):
        out = self.answer([self.draft(self.key)["id"]])
        rs.delete_request(self.c, P, self.rid)
        self.assertEqual(self.rows(), [])
        images.sweep(self.c, apply=True, now=time.time() + 3600)
        self.assertFalse(os.path.exists(out["images"][0]["path"]))

    def test_refusals_roll_the_answer_back(self):
        mine = self.draft(self.key, 1, 1)
        squads_draft = self.draft("squad:web", 2, 1)
        for ids, words in (([mine["id"], squads_draft["id"]],
                            images.NOT_A_DRAFT),
                           (["0" * 32], images.NOT_A_DRAFT),
                           ([mine["id"]] * 7, images.TOO_MANY)):
            with self.subTest(ids=ids[:2]):
                with self.assertRaises(images.Refused) as e:
                    self.answer(ids)
                self.assertEqual(str(e.exception), words)
                self.assertFalse(self.resume.called)
                self.assertEqual(
                    [m["kind"] for m in assistant._messages(self.c, P,
                                                            self.rid)],
                    ["questions"])
                self.assertEqual(assistant.view(self.c, P, self.rid)[
                    "phase"], "waiting")
                self.assertEqual([r["id"] for r in images.drafts(
                    self.c, P, self.key)], [mine["id"]])

    def test_a_terminal_file_on_a_request_answer(self):
        files = idl.store_user_files(self.c, [self.pic("t.png")])
        out = self.answer(None, files)
        self.assertEqual([(r["owner"], r["author"], r["request_message_id"])
                          for r in self.rows()],
                         [("request_answer", "you", out["message"])])
        self.assertIn("  image: " + out["images"][0]["path"], self.prompt())

    def test_no_images_still_fenced_without_the_sentence(self):
        out = self.answer(None)
        self.assertEqual(out["images"], [])
        text = self.prompt()
        f, inside, after = fence_of(text)
        self.assertEqual(inside, "- Layout: Cards or a list? -> Cards")
        self.assertNotIn(idl.SENTENCE, text)
        self.assertNotIn("images", self.event_of("request_message",
                                                 out["message"]))


class RequestResumeWithFakeAssistant(CLICase):
    """End to end with tests/fake_assistant.py as ``claude``: the
    assistant asks, you answer on the board's path with a draft, the
    resumed session's prompt (its argv, as the fake records it) names the
    image's path inside the fence."""

    def setUp(self):
        super().setUp()
        # The database's folder is the pm home: its images go there.
        env = mock.patch.dict(os.environ, {"PM_HOME": self.tmp})
        env.start()
        self.addCleanup(env.stop)

    def test_the_resumed_assistant_reads_the_path(self):
        rid = self.add("rename a lane [ask]")
        self.assertEqual(self.settle("demo", rid)["phase"], "waiting")
        conn = db.connect()
        self.addCleanup(conn.close)
        d = images.add_draft(conn, "demo", "request:%d" % rid,
                             fx.png(1440, 900))
        out = na.answer(conn, "demo", "request:%d" % rid, [
            {"selected": ["Review"]}, {"selected": ["Board"]}],
            images=[d["id"]])
        path = out["images"][0]["path"]
        self.assertEqual(path, os.path.join(self.tmp, "images",
                                            d["id"] + ".png"))
        v = self.settle("demo", rid)
        self.assertEqual(v["phase"], "done", v["failure"])
        argv = self.records()[-1]["argv"]
        prompt = argv[argv.index("-p") + 1]
        f, inside, after = fence_of(prompt + "\n")
        self.assertIn("- Lane: Which lane should be renamed? -> Review\n",
                      inside)
        self.assertIn("  image: %s (PNG, 1440 x 900, %s)" % (
            path, images.fmt_size(d["bytes"])), inside)
        self.assertTrue(after.startswith(idl.SENTENCE), after)
        self.assertEqual(images.of_request_message(conn, out["message"])[0][
            "owner"], "request_answer")


class SetupTakesNoImages(ImagesServerCase):
    """The read-only setup item: no images on it, no upload for it, and
    an answer to it is refused before any image is looked at."""

    def setUp(self):
        super().setUp()
        squad_type_use._CACHE.clear()
        conn = db.connect()
        try:
            squads.add_squad(conn, "alpha", "far", goal="Find out")
            squad_type_use.set_type(conn, "alpha", "far", "research")
        finally:
            conn.close()

    def test_setup_item_takes_none(self):
        d = self.get("/api/needs?project=alpha")
        (item,) = [i for i in d["items"] if i["kind"] == "setup"]
        self.assertTrue(item["read_only"])
        self.assertNotIn("images", item)
        self.assertEqual(self.refusal(fx.png(2, 2), 400, key="setup:far"),
                         images.SETUP_KEY)
        a = self.upload(fx.png(3, 3))["image"]  # a task's draft
        resp, data = self.request("POST", "/api/needs/alpha/answer", body={
            "key": "setup:far", "answers": [{"selected": ["x"]}],
            "images": [a["id"]]})
        self.assertEqual(resp.status, 400, data)
        self.assertIn("run `pm squad grant far web` yourself",
                      json.loads(data)["error"])
        conn = db.connect()
        self.addCleanup(conn.close)
        self.assertEqual(images.get(conn, "alpha", a["id"])["state"], "draft")


class SquadAndRequestAnswerRoutes(ImagesServerCase):
    """POST /api/squads/<p>/<name>/answers, POST /api/requests/<p>/<id>/
    answers and POST /api/needs/<p>/answer with `images`."""

    def setUp(self):
        super().setUp()
        conn = db.connect()
        try:
            squads.add_squad(conn, "alpha", "web", goal="front end")
            sm.ask(conn, "alpha", "web", LAYOUT, by=sm.LEAD)
            self.rid = waiting_request(conn, "alpha")
        finally:
            conn.close()
        for target, value in (("pmtool.squad_reach.kick", "none"),):
            k = mock.patch(target, return_value=value)
            k.start()
            self.addCleanup(k.stop)
        r = mock.patch.object(assistant, "_resume")
        self.resume = r.start()
        self.addCleanup(r.stop)

    def post(self, path, body, status):
        resp, data = self.request("POST", path, body=body)
        self.assertEqual(resp.status, status, data)
        return json.loads(data)

    def conn(self):
        c = db.connect()
        self.addCleanup(c.close)
        return c

    def test_squad_answers_route(self):
        a = self.upload(fx.png(4, 3), key="squad:web")["image"]
        b = self.upload(fx.gif(2, 2), key="squad:web")["image"]
        path = "/api/squads/alpha/web/answers"
        for bad, words in (("x", answer_images.NOT_IDS),
                           ([1], answer_images.NOT_IDS),
                           (["0" * 32], images.NOT_A_DRAFT),
                           ([a["id"]] * 7, images.TOO_MANY)):
            with self.subTest(bad=bad):
                out = self.post(path, {"answers": CARDS, "images": bad}, 400)
                self.assertEqual(out["error"], words)
        self.assertIsNotNone(sm.view(self.conn(), "alpha", "web")["question"])
        out = self.post(path, {"answers": CARDS, "images": [b["id"], a["id"]]},
                        201)
        self.assertEqual(out["images"], 2)
        self.assertNotIn(self._tmp.name, json.dumps(out))  # never a path
        rows = images.of_squad_message(self.conn(), out["message"]["id"])
        self.assertEqual([(r["id"], r["owner"]) for r in rows],
                         [(b["id"], "squad_answer"), (a["id"], "squad_answer")])
        self.assertEqual(self.get("/api/images/alpha?key=squad:web")["images"],
                         [])
        # No Undo for a squad round's answer (section 2.4): the images
        # stay with it.
        out = self.post("/api/needs/alpha/undo", {"key": "squad:web"}, 400)
        self.assertEqual(out["error"], "key must be task:SLUG")
        self.assertEqual({r["state"] for r in rows}, {"attached"})

    def test_request_answers_route(self):
        key = "request:%d" % self.rid
        a = self.upload(fx.png(4, 3), key=key)["image"]
        path = "/api/requests/alpha/%d/answers" % self.rid
        out = self.post(path, {"answers": CARDS, "images": ["0" * 32]}, 400)
        self.assertEqual(out["error"], images.NOT_A_DRAFT)
        self.assertFalse(self.resume.called)
        self.post(path, {"answers": CARDS, "images": "x"}, 400)
        v = self.post(path, {"answers": CARDS, "images": [a["id"]]}, 200)
        self.assertNotIn(self._tmp.name, json.dumps(v))
        rows = self.conn().execute(
            "SELECT owner, request_message_id FROM images").fetchall()
        self.assertEqual([tuple(r) for r in rows],
                         [("request_answer", [m["id"] for m in v["messages"]
                                              if m["kind"] == "answers"][0])])
        self.assertIn("  image: ", self.resume.call_args[0][4])

    def test_needs_answer_route_counts_them(self):
        s = self.upload(fx.png(4, 3), key="squad:web")["image"]
        r1 = self.upload(fx.png(5, 3), key="request:%d" % self.rid)["image"]
        r2 = self.upload(fx.png(6, 3), key="request:%d" % self.rid)["image"]
        out = self.post("/api/needs/alpha/answer", {
            "key": "squad:web", "answers": CARDS, "images": [s["id"]]}, 200)
        self.assertEqual((out["answer"]["images"], out["answer"]["kind"],
                          out["answer"]["lead"]), (1, "squad", "none"))
        self.assertNotIn(self._tmp.name, json.dumps(out))
        out = self.post("/api/needs/alpha/answer", {
            "key": "request:%d" % self.rid, "answers": CARDS,
            "images": [r2["id"], r1["id"]]}, 200)
        self.assertEqual((out["answer"]["images"], out["answer"]["kind"]),
                         (2, "request"))
        self.assertNotIn(self._tmp.name, json.dumps(out))
        # The round is answered (the request's own wait ends with the
        # assistant's next run, caught here).
        self.assertEqual([i["key"] for i in out["needs"]["items"]
                          if i["kind"] == "squad"], [])
        self.assertTrue(self.resume.called)


# ------------------------------------------------------------ Chrome

from tests.test_board_leftovers_3 import BROWSER  # noqa: E402
from tests.test_board_leftovers_4 import Browser  # noqa: E402

DEMO = "demo"


def seed(conn):
    """A squad lead's round and a request's round waiting on you in the
    demo; the demo's own needs-you tasks closed."""
    for t in db.list_tasks(conn, DEMO):
        if db.needs_you(t):
            db.update_task(conn, DEMO, t["slug"], status="done")
    if squads.get_squad(conn, DEMO, "shots") is None:
        squads.add_squad(conn, DEMO, "shots", goal="Screenshots")
    sm.ask(conn, DEMO, "shots", LAYOUT, by=sm.LEAD)
    waiting_request(conn, DEMO, "Make the export page dark")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class SquadAndRequestImagesInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = b = Browser(cls, n_tasks=6, prepare=seed)
        env = mock.patch.dict(os.environ, {
            "PM_HOME": os.path.dirname(os.path.realpath(str(b.db_path)))})
        env.start()
        cls.addClassCleanup(env.stop)
        for target in ("pmtool.squad_reach.kick",):
            k = mock.patch(target, return_value="none")
            k.start()
            cls.addClassCleanup(k.stop)
        r = mock.patch.object(assistant, "_resume")
        cls.resume = r.start()
        cls.addClassCleanup(r.stop)
        cls.files = {}
        for name, data in (("a.png", fx.png(320, 200, (47, 107, 79))),
                           ("b.png", fx.png(200, 300, (31, 95, 191))),
                           ("c.png", fx.png(640, 360, (180, 53, 42)))):
            path = os.path.join(b.tmp, name)
            with open(path, "wb") as f:
                f.write(data)
            cls.files[name] = path
        b.cdp.call("Emulation.setFocusEmulationEnabled", enabled=True)
        c = db.connect(b.db_path)
        try:
            cls.rid = [r["id"] for r in rs.list_requests(c, DEMO, "working")
                       if r["body"] == "Make the export page dark"][0]
        finally:
            c.close()

    def conn(self):
        c = db.connect(self.b.db_path)
        self.addCleanup(c.close)
        return c

    def load(self, w, mode="light"):
        b = self.b
        b.size(w, 900, touch=w == 390)
        b.cdp.call("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": mode}])
        b.open("/?project=" + DEMO)
        b.wait("document.querySelectorAll('#needs-list .needs-q').length >= 1",
               10)

    def form(self, key):
        return '#needs-list li.is-open form[data-key="%s"]' % key

    def open_row(self, key):
        b, sel = self.b, '.needs-row[data-key="%s"]' % key
        for _ in range(5):
            b.wait("!!document.querySelector(%s)" % json.dumps(sel), 10)
            b.js("document.querySelector(%s).focus(), 1" % json.dumps(sel))
            b.key("Enter")
            try:
                b.wait("!!document.querySelector(%s)"
                       % json.dumps(self.form(key)), 2)
                return
            except AssertionError:
                continue
        self.fail("the question %s didn't open" % key)

    def ready(self, form, n):
        self.b.wait("document.querySelectorAll(%s).length === %d && "
                    "!document.querySelector(%s)" % (
                        json.dumps(form + ' .img-tile[data-state="ready"]'), n,
                        json.dumps(form + ' .img-tile[data-state="uploading"]')),
                    10)

    def choose(self, path, form):
        """"Add image" by keyboard, then the file in the chooser."""
        b = self.b
        b.cdp.call("Page.setInterceptFileChooserDialog", enabled=True)
        b.js("document.querySelector(%s).focus(), 1"
             % json.dumps(form + " .img-add"))
        ev = b.call_until("Input.dispatchKeyEvent", "Page.fileChooserOpened",
                          type="keyDown", key="Enter", code="Enter",
                          windowsVirtualKeyCode=13, text="\r")
        b.cdp.call("Input.dispatchKeyEvent", type="keyUp", key="Enter",
                   code="Enter", windowsVirtualKeyCode=13)
        self.assertIsNotNone(ev, "no file chooser opened")
        b.cdp.call("DOM.setFileInputFiles", files=[path],
                   backendNodeId=ev["backendNodeId"])
        b.cdp.call("Page.setInterceptFileChooserDialog", enabled=False)

    def drop(self, path, form):
        b = self.b
        b.js("document.querySelector(%s).scrollIntoView({block: 'center'}), 1"
             % json.dumps(form))
        x, y = b.center(form)
        data = {"items": [], "files": [path], "dragOperationsMask": 1}
        for t in ("dragEnter", "dragOver", "drop"):
            b.cdp.call("Input.dispatchDragEvent", type=t, x=x, y=y, data=data)

    def no_overflow(self, what):
        self.assertFalse(self.b.js("document.documentElement.scrollWidth > "
                                   "innerWidth"), "overflow: " + what)

    def answer_with_two(self, key, name):
        """Pick the first choice, add two images (choose, drop), look at
        it at 390 and 1440, then send."""
        b, form = self.b, self.form(key)
        self.load(1440)
        self.open_row(key)
        b.key("1")  # the first choice ("Cards")
        self.assertEqual(b.js("document.querySelector(%s).value" % json.dumps(
            form + " input[name]:checked")), "Cards")
        self.assertIn("Images aren't checked for secrets", b.js(
            "document.querySelector(%s).innerText" % json.dumps(form)))
        self.choose(self.files["a.png"], form)
        self.ready(form, 1)
        self.drop(self.files["b.png"], form)
        self.ready(form, 2)
        ids = b.js("[...document.querySelectorAll(%s)].map(n => n.dataset.id)"
                   % json.dumps(form + " .img-tile"))
        self.assertEqual([i["id"] for i in images.drafts(self.conn(), DEMO,
                                                         key)], ids)
        b.js("document.querySelector(%s).scrollIntoView({block: 'start'}), 1"
             % json.dumps(form))
        self.no_overflow("1440 " + key)
        b.shot("shots-answers-%s-1440" % name)
        # A phone: the drafts and the choice come back after a reload.
        self.load(390)
        self.open_row(key)
        self.ready(form, 2)
        self.assertEqual(b.js("document.querySelector(%s).value" % json.dumps(
            form + " input[name]:checked")), "Cards")
        b.js("document.querySelector(%s).scrollIntoView({block: 'start'}), 1"
             % json.dumps(form))
        self.no_overflow("390 " + key)
        h = b.js("[...document.querySelectorAll(%s)].map(n => "
                 "n.getBoundingClientRect().height)" % json.dumps(
                     form + " .img-remove, " + form + " .img-add"))
        self.assertTrue(all(x >= 44 for x in h), h)
        b.shot("shots-answers-%s-390" % name)
        # Send: the row goes, the announcement counts the images.
        go = form + " .needs-send"
        self.assertEqual(b.js("document.querySelector(%s).textContent"
                              % json.dumps(go)), "Send answer")
        b.js("document.querySelector(%s).scrollIntoView({block: 'center'}), 1"
             % json.dumps(go))
        b.click(*b.center(go))
        b.wait("document.getElementById('announcer').textContent.indexOf("
               "'Sent: Cards, 2 images.') === 0", 8)
        if key.startswith("squad:"):
            # The round is answered: its row goes. (A request's row goes
            # once the assistant runs again; its resume is caught here.)
            b.wait("!document.querySelector(%s)" % json.dumps(
                '.needs-row[data-key="%s"]' % key), 8)
        return ids

    def test_1_squad_round(self):
        ids = self.answer_with_two("squad:shots", "squad")
        c = self.conn()
        msg = sm.view(c, DEMO, "shots")["messages"][-1]
        self.assertEqual(msg["kind"], "answer")
        self.assertEqual([(r["id"], r["owner"]) for r in
                          images.of_squad_message(c, msg["id"])],
                         [(i, "squad_answer") for i in ids])
        self.b.shot("shots-answers-squad-sent-390")

    def test_2_request(self):
        key = "request:%d" % self.rid
        ids = self.answer_with_two(key, "request")
        c = self.conn()
        m = [m for m in assistant._messages(c, DEMO, self.rid)
             if m["kind"] == "answers"][0]
        self.assertEqual([(r["id"], r["owner"]) for r in
                          images.of_request_message(c, m["id"])],
                         [(i, "request_answer") for i in ids])
        self.assertIn("  image: ", self.resume.call_args[0][4])


if __name__ == "__main__":
    unittest.main()
