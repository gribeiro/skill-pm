"""The user's images reaching whoever asked (pmtool/image_delivery.py;
docs/spikes/needs-you-images.md, sections 6 and 7): ``pm task answers``
(text and ``--json``) for the PM, ``needs_pm``'s line, a squad lead's
thread and ``pm next``, a missing or removed file, and ``pm task answer
SLUG ... --image PATH`` for the user at a terminal with its path rules.
Answers with images are made through the Python API (the board's form is
another task's)."""

import json
import os
import re
from unittest import mock

from pmtool import (db, image_delivery as idl, images, needs_ask as na,
                    needs_pm, plugin_trust, ref_fence, squad_messages as sm,
                    squads)
from tests import image_fixtures as fx
from tests.test_cli import CLITestCase

P = "alpha"
NO_AGENT = {k: "" for k in plugin_trust.AGENT_ENVS}
USER = dict(NO_AGENT, PM_SQUAD="", PM_REQUEST="", PM_PARENT_SESSION="")
PM = dict(USER, CLAUDECODE="1")
LEAD = dict(USER, PM_AGENT="1", PM_SQUAD="web")
LAYOUT = {"questions": [{"header": "Layout", "question": "Cards or a list?",
                         "options": [{"label": "Cards", "description": "one "
                                      "card per item"},
                                     {"label": "List", "description": "one "
                                      "line per item"}]}]}
OLD_WHAT = ("the questions as they were asked and the user's answers, "
            "which say what to do with each task within your rules")
ACT = ("Act on each now (pm merge, pm task move ..., a worker with the "
       "user's words).")


class Base(CLITestCase):
    def setUp(self):
        super().setUp()
        # The database is the home's own (images.home_matches), and the
        # user's files are outside it.
        self.home = os.path.join(self.tmp, "pmhome")
        os.makedirs(self.home)
        p = mock.patch.dict(os.environ, dict(
            USER, PM_HOME=self.home, PM_DB=os.path.join(self.home, "pm.db")))
        p.start()
        self.addCleanup(p.stop)
        ref_fence.json_run(False)
        self.addCleanup(ref_fence.json_run, False)
        c = db.connect()
        self.addCleanup(c.close)
        self.c = c
        db.upsert_project(c, P)
        db.upsert_project(c, "beta")
        squads.add_squad(c, P, "web", goal="front end")
        db.add_task(c, P, "rev", "Merge the nav")
        db.update_task(c, P, "rev", status="review", owner="you",
                       branch="pm/rev")
        db.add_task(c, P, "mine", "Renew the domain", owner="you")
        db.add_task(c, P, "wt", "Squad work", squad="web")
        db.update_task(c, P, "wt", status="review", owner="you",
                       branch="pm/wt")
        self.files = os.path.join(self.tmp, "shots")
        os.makedirs(self.files)

    def pic(self, name, data=None):
        p = os.path.join(self.files, name)
        with open(p, "wb") as f:
            f.write(fx.png(1440, 900) if data is None else data)
        return p

    def as_(self, env, *argv):
        with mock.patch.dict(os.environ, env):
            return self.run_pm("-p", P, *argv)

    def ok_as(self, env, *argv):
        rc, out, err = self.as_(env, *argv)
        self.assertEqual(rc, 0, out + err)
        return out

    def refused_as(self, env, *argv):
        rc, out, err = self.as_(env, *argv)
        self.assertEqual(rc, 2, out + err)
        return err

    def answer_with(self, key, answers, *names):
        files = idl.store_user_files(self.c, [self.pic(n) if not
                                              os.path.isabs(n) else n
                                              for n in names])
        return na.answer(self.c, P, key, answers, files=files)

    def stored(self):
        f = images.folder()
        return sorted(os.listdir(f)) if os.path.isdir(f) else []


class PMReadsTheAnswer(Base):
    def send_back(self):
        a = self.pic("a.png")
        b = self.pic("b.jpg", fx.jpeg(800, 600))
        out = self.answer_with("task:rev", [{"selected": ["Send it back"],
                                             "other": "header overlaps"}],
                               a, b)
        return out

    def test_agent_text_names_each_path_inside_the_fence(self):
        out = self.send_back()
        paths = [i["path"] for i in out["images"]]
        for p in paths:
            self.assertTrue(p.startswith(os.path.join(self.home, "images")
                                         + os.sep), p)
            self.assertTrue(os.path.isfile(p))
        text = self.ok_as(PM, "task", "answers")
        f = "````"
        head, rest = text.split("\n", 1)
        self.assertIn(idl.FENCE_WHAT, head)
        self.assertEqual(rest, (
            f + "text\n"
            "task rev:\n"
            "    question: Merge this?\n"
            "    answer: Send it back: header overlaps\n"
            "    images (2):\n"
            "        %s (PNG, 1440 x 900, %s)\n"
            "        %s (JPEG, 800 x 600, %s)\n" % (
                paths[0], images.fmt_size(out["images"][0]["bytes"]),
                paths[1], images.fmt_size(out["images"][1]["bytes"])) +
            f + "\n" + idl.SENTENCE + "\n" + ACT + "\n"))
        # Read exactly as before: one read event, nothing left unread.
        self.assertEqual(na.unread_for_pm(self.c, P), [])
        n = self.c.execute("SELECT COUNT(*) FROM events WHERE kind ="
                           " 'task_answer_read'").fetchone()[0]
        self.assertEqual(n, 1)

    def test_json_has_images_and_question_images(self):
        a = self.pic("q.png", fx.png(10, 20))
        asked = na.ask(self.c, P, "mine", LAYOUT, by=na.PM)
        info = images.write_file(fx.gif(3, 4), a, conn=self.c)
        with db.write_tx(self.c):
            images.add_attached(self.c, P, info, "pm", "task_ask",
                                task_id=db.task_id(P, "mine"),
                                event_id=asked["ask"])
        out = self.answer_with("task:mine", [{"selected": ["List"],
                                              "other": ""}], "c.png")
        d = json.loads(self.ok_as(PM, "--json", "task", "answers",
                                  "--no-mark"))
        row = d["answers"][0]
        self.assertEqual(row["images"], out["images"])
        self.assertEqual(set(row["images"][0]), {
            "id", "path", "type", "width", "height", "bytes", "missing",
            "removed"})
        self.assertEqual([(i["type"], i["width"], i["height"])
                          for i in row["question_images"]],
                         [("gif", 3, 4)])
        self.assertEqual(row["question_images"][0]["path"],
                         os.path.join(self.home, "images",
                                      info["id"] + ".gif"))
        # A lead's needs_pm and the PM's carry the same rows.
        n = needs_pm.check(self.c, P)
        self.assertEqual(n["answers"][0]["images"], out["images"])
        self.assertEqual(len(na.unread_for_pm(self.c, P)), 1)  # --no-mark

    def test_needs_pm_line_counts_them(self):
        self.send_back()
        n = needs_pm.check(self.c, P)
        self.assertIn("task rev: the user answered “Merge this?”: “Send it "
                      "back: header overlaps” (2 images).",
                      needs_pm.summary_line(n, user=False))
        self.assertIn("task rev: the user answered “Merge this?”: Send it "
                      "back: header overlaps (2 images).",
                      needs_pm.summary_line(n, user=True))
        text = self.ok_as(PM, "status")
        self.assertTrue(text.startswith("Waiting on the PM, handle first: "
                                        "task rev: the user answered "
                                        "“Merge this?”: “Send it back: "
                                        "header overlaps” (2 images)."),
                        text[:300])
        d = json.loads(self.ok_as(PM, "--json", "status"))
        self.assertEqual(len(d["needs_pm"]["answers"][0]["images"]), 2)

    def test_the_user_at_a_terminal_reads_paths(self):
        out = self.send_back()
        text = self.ok_as(USER, "task", "answers")
        self.assertEqual(text.split("\n")[:2], [
            "task rev: the user answered “Merge this?”: Send it back: "
            "header overlaps (2 images)",
            "  images: %s, %s" % tuple(i["path"] for i in out["images"])])
        self.assertEqual(len(na.unread_for_pm(self.c, P)), 1)

    def test_a_missing_or_removed_file_is_said_not_an_error(self):
        out = self.send_back()
        os.unlink(out["images"][1]["path"])
        self.c.execute("UPDATE images SET created = '2020-01-01T00:00:00Z'"
                       " WHERE id = ?", (out["images"][0]["id"],))
        self.c.commit()
        images.prune(self.c, P, 1, apply=True)
        text = self.ok_as(PM, "task", "answers", "--no-mark")
        today = db.now()[:10]
        self.assertIn("        %s (removed on %s with pm image prune: no "
                      "longer on this computer)\n" % (
                          out["images"][0]["path"], today), text)
        self.assertIn("        %s (missing: no longer on this computer)\n"
                      % out["images"][1]["path"], text)
        d = json.loads(self.ok_as(PM, "--json", "task", "answers",
                                  "--no-mark"))
        self.assertEqual([(i["missing"], bool(i["removed"]))
                          for i in d["answers"][0]["images"]],
                         [(True, True), (True, False)])
        self.assertIn("(missing)", self.ok_as(USER, "task", "answers"))

    def test_a_symlinked_images_folder_makes_every_file_missing(self):
        out = self.send_back()
        real = images.folder()
        moved = real + "-elsewhere"
        os.rename(real, moved)
        os.symlink(moved, real)
        d = json.loads(self.ok_as(PM, "--json", "task", "answers",
                                  "--no-mark"))
        self.assertTrue(all(i["missing"] for i in d["answers"][0]["images"]))
        self.assertEqual(len(out["images"]), 2)

    def test_another_projects_row_on_the_same_event_is_never_printed(self):
        out = self.send_back()
        info = images.write_file(fx.png(5, 5), "x.png", conn=self.c)
        with db.write_tx(self.c):
            other = images.add_attached(self.c, "beta", info, "you",
                                        "task_answer",
                                        event_id=out["answer"])
        text = self.ok_as(PM, "task", "answers", "--no-mark")
        self.assertNotIn(other["id"], text)
        self.assertIn("images (2):", text)
        d = json.loads(self.ok_as(PM, "--json", "task", "answers"))
        self.assertNotIn(other["id"], json.dumps(d))

    def test_the_fence_closes_after_long_lines(self):
        words = "x" * 900 + " ```````` " + "y" * 80
        out = self.answer_with("task:rev", [{"selected": ["Send it back"],
                                             "other": words}], "a.png")
        text = self.ok_as(PM, "task", "answers", "--no-mark")
        lines = text.split("\n")
        n = int(re.search(r"\((\d+) backticks\)", lines[0]).group(1))
        self.assertEqual(n, 9)
        self.assertEqual(lines[1], "`" * n + "text")
        close = lines.index("`" * n, 2)
        inside = "\n".join(lines[2:close])
        self.assertIn(words, inside)
        self.assertIn(out["images"][0]["path"], inside)
        self.assertEqual(lines[close + 1], idl.SENTENCE)

    def test_no_images_leaves_the_output_as_it_was(self):
        na.answer(self.c, P, "task:rev", [{"selected": ["Send it back"],
                                           "other": "header overlaps"}])
        text = self.ok_as(PM, "task", "answers", "--no-mark")
        body = ("task rev:\n    question: Merge this?\n    answer: Send it "
                "back: header overlaps")
        self.assertEqual(text, ref_fence.wrap(
            "The user's answers to 1 question", body, OLD_WHAT) + "\n" +
            ACT.replace(").", "); nothing was marked read: only the PM's "
                        "own pm task answers does.") + "\n")
        self.assertEqual(self.ok_as(USER, "task", "answers"), (
            "task rev: the user answered “Merge this?”: Send it back: "
            "header overlaps\n" + ACT.replace(
                ").", "); nothing was marked read: only the PM's own pm "
                "task answers does.") + "\n"))
        n = needs_pm.check(self.c, P)
        self.assertNotIn("image", needs_pm.summary_line(n, user=False))
        self.assertEqual(n["answers"][0]["images"], [])


class LeadReadsTheAnswer(Base):
    def setUp(self):
        super().setUp()
        self.ok_as(LEAD, "task", "ask", "wt", "--data", json.dumps(LAYOUT))
        self.out = self.answer_with("task:wt", [{"selected": ["Cards"],
                                                 "other": ""}], "a.png")
        self.path = self.out["images"][0]["path"]
        self.line = "    image: %s (PNG, 1440 x 900, %s)" % (
            self.path, images.fmt_size(self.out["images"][0]["bytes"]))

    def test_the_answer_ties_to_the_threads_message(self):
        row = images.get(self.c, P, self.out["images"][0]["id"])
        self.assertEqual((row["owner"], row["event_id"],
                          row["squad_message_id"]),
                         ("task_answer", self.out["answer"],
                          self.out["message"]))
        ev = json.loads(self.c.execute(
            "SELECT data FROM events WHERE id = ?",
            (self.out["answer"],)).fetchone()[0])
        self.assertEqual(ev["images"], [row["id"]])
        self.assertEqual(na.unread_for_pm(self.c, P), [])  # not the PM's

    def test_pm_next_shows_the_image_line_inside_the_fence(self):
        text = self.ok_as(LEAD, "next")
        self.assertIn(idl.SENTENCE, text.split("\n")[0])
        f = re.search(r"\((\d+) backticks\)", text)
        fence = "`" * int(f.group(1))
        start = text.index(fence + "text\n")
        end = text.index("\n" + fence + "\n", start)
        inside = text[start:end]
        self.assertIn("About task wt (Squad work): Cards or a list? You "
                      "answered: Cards\n" + self.line, inside)

    def test_thread_unread_and_json(self):
        text = self.ok_as(LEAD, "squad", "thread", "web", "--unread",
                          "--no-mark")
        self.assertIn(self.line, text)
        self.assertIn(idl.SENTENCE, text)
        d = json.loads(self.ok_as(LEAD, "--json", "squad", "thread", "web",
                                  "--no-mark"))
        m = [m for m in d["messages"] if m["id"] == self.out["message"]][0]
        self.assertEqual(m["images"], self.out["images"])
        others = [m for m in d["messages"] if m["id"] != self.out["message"]]
        self.assertTrue(all("images" not in m for m in others))
        # The whole thread, fenced for an agent, says it after the fence.
        text = self.ok_as(PM, "squad", "thread", "web", "--no-mark")
        self.assertIn(self.line + "\n````\n" + idl.SENTENCE + "\n", text)
        # The user at a terminal reads the path too.
        self.assertIn(self.path, self.ok_as(USER, "squad", "thread", "web",
                                            "--no-mark"))

    def test_resume_prompt_text(self):
        p = sm.for_prompt(self.c, P, "web", mark=False)
        self.assertIn(self.line, p["text"])
        self.assertIn(idl.SENTENCE, p["text"].split("\n")[0])

    def test_a_missing_file_is_said(self):
        os.unlink(self.path)
        text = self.ok_as(LEAD, "next")
        self.assertIn("    image: %s (missing: no longer on this computer)"
                      % self.path, text)

    def test_a_thread_with_no_images_reads_as_before(self):
        self.c.execute("DELETE FROM images")
        self.c.commit()
        msgs = sm.unread(self.c, P, "web", sm.LEAD)
        before = sm.render(P, "web", [dict(m) for m in msgs])
        p = sm.for_prompt(self.c, P, "web", mark=False)
        self.assertEqual(p["text"], before)
        self.assertNotIn("image", p["text"])
        self.assertTrue(all("images" not in m for m in p["messages"]))


class AnswerWithImageFiles(Base):
    """pm task answer SLUG ... --image PATH: the user at a terminal."""

    def answer(self, *paths, choice="Send it back", env=USER):
        argv = ["task", "answer", "rev", "--choice", choice, "--text", "see"]
        for p in paths:
            argv += ["--image", p]
        return self.as_(env, *argv)

    def test_attaches_each_file_in_order(self):
        a, b = self.pic("a.png"), self.pic("b.webp", fx.webp_vp8x(30, 20))
        rc, out, err = self.answer(a, b)
        self.assertEqual(rc, 0, err)
        self.assertIn("answered rev: Send it back: see (2 images). ", out)
        rows = self.c.execute("SELECT * FROM images ORDER BY position") \
            .fetchall()
        self.assertEqual([(r["type"], r["owner"], r["author"], r["state"],
                           r["position"]) for r in rows],
                         [("png", "task_answer", "you", "attached", 0),
                          ("webp", "task_answer", "you", "attached", 1)])
        with open(a, "rb") as f, open(images.path_of(dict(rows[0])),
                                      "rb") as g:
            self.assertEqual(f.read(), g.read())
        d = json.loads(self.ok_as(PM, "--json", "task", "answers"))
        self.assertEqual([i["type"] for i in d["answers"][0]["images"]],
                         ["png", "webp"])

    def test_json_receipt(self):
        a = self.pic("a.png")
        d = json.loads(self.ok_as(USER, "--json", "task", "answer", "rev",
                                  "--choice", "Merge it", "--image", a))
        self.assertEqual(len(d["images"]), 1)
        self.assertTrue(os.path.isfile(d["images"][0]["path"]))

    def refused(self, *paths, env=USER, choice="Send it back"):
        before = self.stored()
        rc, out, err = self.answer(*paths, choice=choice, env=env)
        self.assertEqual(rc, 2, out + err)
        self.assertEqual(self.stored(), before)  # nothing left behind
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM images")
                         .fetchone()[0], 0)
        t = db.get_task(self.c, P, "rev")
        self.assertEqual((t["status"], t["owner"]), ("review", "you"))
        return err.strip()

    def test_a_file_in_the_pm_home_is_refused(self):
        p = os.path.join(self.home, "shot.png")
        with open(p, "wb") as f:
            f.write(fx.png(2, 2))
        self.assertEqual(self.refused(p), (
            "pm: error: --image %s: that file is in pm's data home (%s), "
            "and nothing there is attached. Save the image in your "
            "repository, a worktree or the temp folder and attach that."
            % (p, self.home)))

    def test_a_file_in_another_pm_home_is_refused(self):
        h = os.path.join(self.tmp, "u")
        old = os.path.join(h, ".claude", "pm")
        os.makedirs(old)
        p = os.path.join(old, "x.png")
        with open(p, "wb") as f:
            f.write(fx.png(2, 2))
        with mock.patch.dict(os.environ, {"HOME": h}):
            err = self.refused(p)
        self.assertIn("that file is in pm's data home (%s)" % old, err)

    def test_a_symlink_into_a_pm_home_is_refused(self):
        p = os.path.join(self.home, "shot.png")
        with open(p, "wb") as f:
            f.write(fx.png(2, 2))
        link = os.path.join(self.files, "link.png")
        os.symlink(p, link)
        self.assertIn("--image %s: that file is in pm's data home (%s)"
                      % (link, self.home), self.refused(link))

    def test_a_folder_is_refused(self):
        self.assertEqual(self.refused(self.files),
                         "pm: error: --image %s isn't a file." % self.files)

    def test_an_unreadable_path_is_refused(self):
        p = os.path.join(self.files, "nope.png")
        self.assertEqual(self.refused(p), "pm: error: --image %s can't be "
                         "read: No such file or directory" % p)

    def test_svg_is_refused_by_name(self):
        p = self.pic("logo.png", fx.SVG)
        self.assertEqual(self.refused(p), (
            "pm: error: %s is an SVG image, and SVG isn't accepted because "
            "it can carry scripts. Export it as PNG and add that." % p))

    def test_a_seventh_image_is_refused(self):
        ps = [self.pic("%d.png" % i, fx.png(i + 1, 2)) for i in range(7)]
        self.assertEqual(self.refused(*ps), "pm: error: --image given 7 "
                         "times: an answer carries at most 6 images.")

    def test_the_same_image_twice_is_refused(self):
        a = self.pic("a.png")
        b = self.pic("b.png")
        self.assertEqual(self.refused(a, b), "pm: error: --image %s: %s"
                         % (b, images.DUPLICATE))

    def test_an_agent_is_refused(self):
        a = self.pic("a.png")
        for env, who in ((PM, "the PM"), (LEAD, "")):
            with self.subTest(who=who or "lead"):
                err = self.refused(a, env=env)
                self.assertIn("`pm task answer` is the user's", err)

    def test_keep_it_takes_no_images(self):
        a = self.pic("a.png")
        before = self.stored()
        rc, out, err = self.as_(USER, "task", "answer", "mine", "--choice",
                                "Keep it", "--image", a)
        self.assertEqual(rc, 2, out + err)
        self.assertIn(idl.KEEP, err)
        self.assertEqual(self.stored(), before)

    def test_image_needs_an_answer(self):
        a = self.pic("a.png")
        err = self.refused_as(USER, "task", "answer", "rev", "--image", a)
        self.assertIn("--image goes with an answer", err)
        err = self.refused_as(USER, "task", "answer", "rev", "--undo",
                              "--image", a)
        self.assertIn("--image goes with an answer, not with --undo", err)

    def test_the_projects_room_is_checked(self):
        a = self.pic("a.png")
        with mock.patch.object(images, "PROJECT_MAX_BYTES", 10):
            err = self.refused(a)
        self.assertIn("Project alpha already holds", err)

