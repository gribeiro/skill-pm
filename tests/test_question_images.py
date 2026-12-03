"""Images on questions (pmtool/question_images.py; docs/spikes/
needs-you-images.md, sections 2.3, 5.4, 5.5 and 6): ``--image PATH`` on
``pm task ask``, ``pm squad ask`` and ``pm request ask``, the path rules
an agent's file must pass (a security boundary: this is how an agent puts
a file in front of the user), each refusal's words, nothing left behind
when the ask fails, the ``images`` of each Needs-you item, and the board's
thumbnails (question-images.js) in Chrome with PM_BROWSER_TESTS=1."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

from pmtool import (assistant, cli, db, gitlinks, images, needs_ask as na,
                    question_images as qi, squad_messages as sm, squads)
from tests import board_files
from tests import image_fixtures as fx
from tests.test_squad_messages import ACTORS, clean_env

P = "demo"
Q = {"questions": [{"header": "Layout", "question": "Which header?",
                    "options": [{"label": "Tall", "description": "as now"},
                                {"label": "Short", "description": "one "
                                 "line"}]}]}
QJ = json.dumps(Q)
GIT_ENV = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_TERMINAL_PROMPT": "0", "GIT_AUTHOR_NAME": "t",
           "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.invalid"}


def git(cwd, *args):
    subprocess.run(["git"] + list(args), cwd=cwd, check=True,
                   capture_output=True, timeout=60,
                   env=dict(os.environ, **GIT_ENV))


class QuestionImagesBase(unittest.TestCase):
    """A temp world: ``HOME`` (with the three pm home names under it), a pm
    home holding the database, the project's repository with a worktree,
    a folder standing for the temp folder, and one elsewhere."""

    @classmethod
    def setUpClass(cls):
        # One repository with a worktree for the class (git calls cost).
        cls._ctmp = tempfile.TemporaryDirectory()
        cls.ctmp = os.path.realpath(cls._ctmp.name)
        cls.addClassCleanup(cls._ctmp.cleanup)
        repo = os.path.join(cls.ctmp, "repo")
        os.makedirs(repo)
        git(repo, "init", "-q", "-b", "main")
        git(repo, "config", "pm.project", P)
        with open(os.path.join(repo, "README"), "w") as f:
            f.write("x\n")
        git(repo, "add", "README")
        git(repo, "commit", "-q", "-m", "init")
        git(repo, "worktree", "add", "-q", os.path.join(cls.ctmp, "wt"),
            "-b", "pm/x")

    def setUp(self):
        gitlinks.clear_cache()
        self.addCleanup(gitlinks.clear_cache)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = t = os.path.realpath(tmp.name)
        self.home = os.path.join(t, "home")
        self.pmhome = os.path.join(t, "pmhome")
        self.zone = os.path.join(t, "tmpzone")     # "the temp folder"
        self.elsewhere = os.path.join(t, "elsewhere")
        self.repo = os.path.join(self.ctmp, "repo")
        self.wt = os.path.join(self.ctmp, "wt")
        for d in (self.home, self.pmhome, self.zone, self.elsewhere):
            os.makedirs(d)
        self.dbfile = os.path.join(self.pmhome, "pm.db")
        self.env = dict(clean_env(), HOME=self.home, PM_HOME=self.pmhome,
                        PM_DB=self.dbfile, **GIT_ENV)
        p = mock.patch.dict(os.environ, self.env, clear=True)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(qi, "temp_roots", return_value=[self.zone])
        p.start()
        self.addCleanup(p.stop)
        cwd = os.getcwd()
        os.chdir(self.elsewhere)
        self.addCleanup(os.chdir, cwd)
        self.conn = db.connect(self.dbfile)
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, P, goal="g")
        db.add_task(self.conn, P, "x", "The header")
        squads.add_squad(self.conn, P, "web", goal="the web app")
        self.mine = []  # files this test wrote into the repository

    def put(self, folder, name, data=None):
        p = os.path.join(folder, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(fx.png(8, 6) if data is None else data)
        if p.startswith(self.ctmp):
            self.mine.append(p)
            self.addCleanup(lambda: os.path.lexists(p) and os.unlink(p))
        return p

    def run_as(self, who, *argv):
        env = dict(self.env, **(ACTORS[who] if isinstance(who, str) else who))
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True), \
                contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = cli.main(["-p", P, "--repo", self.repo] + list(argv))
        return rc, out.getvalue(), err.getvalue()

    def ok(self, who, *argv):
        rc, out, err = self.run_as(who, *argv)
        self.assertEqual(rc, 0, "pm %s as %s: %s" % (argv, who, err))
        return out

    def refused(self, who, *argv):
        rc, out, err = self.run_as(who, *argv)
        self.assertEqual(rc, 2, out + err)
        self.assertTrue(err.startswith("pm: error: "), err)
        self.assertNotIn("Traceback", err)
        return err[len("pm: error: "):].strip()

    def ask(self, *paths, who="pm", json_=False):
        argv = (["--json"] if json_ else []) + ["task", "ask", "x", "--data",
                                                 QJ]
        for p in paths:
            argv += ["--image", p]
        return argv

    def rows(self):
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM images ORDER BY position")]

    def stored(self):
        f = os.path.join(self.pmhome, "images")
        return sorted(os.listdir(f)) if os.path.isdir(f) else []

    def nothing_left(self):
        self.assertEqual(self.rows(), [])
        self.assertEqual(self.stored(), [])
        self.assertIsNone(self.conn.execute(
            "SELECT 1 FROM events WHERE kind = 'task_ask'").fetchone())


# ---------------------------------------------------------------- rules

class QuestionImageRefusals(QuestionImagesBase):
    def refuse(self, path, words, who="pm"):
        got = self.refused(who, *self.ask(path))
        self.assertEqual(got, words)
        self.nothing_left()

    def test_a_file_under_the_pm_home(self):
        p = self.put(self.pmhome, "shot.png")
        self.refuse(p, qi.in_home(p, self.pmhome))
        self.assertEqual(
            qi.in_home(p, self.pmhome),
            "--image %s: that file is in pm's data home (%s), and nothing "
            "there is attached. Save the image in your repository, a "
            "worktree or the temp folder and attach that." % (p, self.pmhome))
        # The database itself, and a stored image, are refused the same way.
        self.refuse(self.dbfile, qi.in_home(self.dbfile, self.pmhome))

    def test_a_file_under_each_home_name_even_for_the_user(self):
        for parts in ((".skillpm",), (".servicepm",), (".claude", "pm")):
            h = os.path.join(self.home, *parts)
            p = self.put(h, "shot.png")
            with self.subTest(home=h):
                self.refuse(p, qi.in_home(p, h))
                rc, out, err = self.run_as("user", "request", "ask", "1",
                                           "--data", QJ, "--image", p)
                self.assertIn(qi.in_home(p, h), err)

    def test_a_home_reached_through_a_link_or_dots(self):
        target = self.put(self.pmhome, "shot.png")
        link = os.path.join(self.zone, "ok.png")
        os.symlink(target, link)
        self.refuse(link, qi.in_home(link, self.pmhome))
        dotted = os.path.join(self.zone, "..", "pmhome", "shot.png")
        self.refuse(dotted, qi.in_home(dotted, self.pmhome))

    def test_an_agent_and_another_folder(self):
        p = self.put(self.elsewhere, "shot.png")
        words = ("--image %s: an agent attaches only files in this "
                 "project's repository (%s), one of its worktrees or the "
                 "temp folder (%s). Save your screenshot there and attach "
                 "that." % (p, self.repo, self.zone))
        self.refuse(p, words)
        self.assertEqual(qi.outside(p, self.repo, self.zone), words)
        # Every agent: a lead, the assistant too.
        self.ok("pm", "task", "update", "x", "--squad", "web")
        self.assertIn(qi.outside(p, self.repo, self.zone), self.refused(
            "lead", "squad", "ask", "web", "--data", QJ, "--image", p))

    def test_a_link_out_of_the_repository(self):
        out = self.put(self.elsewhere, "shot.png")
        link = os.path.join(self.repo, "shot-link.png")
        os.symlink(out, link)
        self.addCleanup(os.unlink, link)
        self.refuse(link, qi.outside(link, self.repo, self.zone))

    def test_a_fifo_is_never_opened(self):
        fifo = os.path.join(self.zone, "pipe.png")
        os.mkfifo(fifo)
        done = []
        th = threading.Thread(target=lambda: done.append(
            self.refused("pm", *self.ask(fifo))), daemon=True)
        th.start()
        th.join(30)
        self.assertFalse(th.is_alive(), "reading a FIFO blocked")
        self.assertEqual(done, [qi.not_a_file(fifo)])
        self.assertEqual(qi.not_a_file(fifo), "--image %s isn't a file."
                         % fifo)
        self.nothing_left()

    def test_a_directory_and_a_device(self):
        d = os.path.join(self.zone, "folder.png")
        os.makedirs(d)
        self.refuse(d, qi.not_a_file(d))
        # A device is outside every allowed folder for an agent; the user
        # gets "isn't a file" without it being opened.
        with self.assertRaises(ValueError) as cm:
            qi.load(self.conn, P, ["/dev/zero"], environ=self.env)
        self.assertEqual(str(cm.exception), qi.not_a_file("/dev/zero"))

    def test_a_missing_file(self):
        p = os.path.join(self.zone, "nope.png")
        self.refuse(p, "--image %s can't be read: No such file or directory"
                    % p)

    def test_seven_images(self):
        p = self.put(self.zone, "a.png")
        got = self.refused("pm", *self.ask(*[p] * 7))
        self.assertEqual(got, "--image given 7 times: a question carries at "
                         "most 6 images.")
        self.nothing_left()

    def test_an_svg_and_html_named_png(self):
        svg = self.put(self.zone, "shot.svg", fx.SVG)
        self.refuse(svg, "%s is an SVG image, and SVG isn't accepted because "
                    "it can carry scripts. Export it as PNG and add that."
                    % svg)
        html = self.put(self.zone, "page.png", fx.HTML)
        self.refuse(html, "%s isn't a PNG, JPEG, WebP or GIF image (pm looks "
                    "at what is in the file, not its name), so it wasn't "
                    "added." % html)

    def test_an_oversized_file_is_refused_before_it_is_read(self):
        big = os.path.join(self.zone, "big.png")
        with open(big, "wb") as f:
            f.write(fx.png_header(10, 10))
            f.truncate(2 * 1024 ** 3)  # sparse: 2 GB, nothing on disk
        opened = []
        real_open = os.open
        with mock.patch("os.open", side_effect=lambda p, *a, **k: opened.append(
                str(p)) or real_open(p, *a, **k)):
            self.refuse(big, "%s is 2048.0 MB; an image can be at most 8 MB. "
                        "Crop it or save it as JPEG, then add it again." % big)
        self.assertNotIn(big, opened)

    def test_a_read_never_takes_more_than_the_cap(self):
        p = self.put(self.zone, "a.png")
        real_read, asked = os.read, []

        def grow(fd, n):  # a file that grows after it was judged
            asked.append(n)
            return b"\x00" * n
        with mock.patch("os.read", side_effect=grow):
            with self.assertRaises(images.Refused):
                qi._read(p, p)
        self.assertEqual(sum(asked), images.MAX_BYTES + 1)

    def test_one_bad_path_and_nothing_is_written(self):
        good = self.put(self.zone, "a.png")
        bad = self.put(self.zone, "b.svg", fx.SVG)
        self.refused("pm", *self.ask(good, bad))
        self.nothing_left()


class QuestionImageAcceptance(QuestionImagesBase):
    def test_a_file_in_a_worktree_and_one_in_the_temp_folder(self):
        a = self.put(self.wt, "shots/a.png", fx.png(16, 9))
        b = self.put(self.zone, "b.png", fx.png(4, 3, (0, 0, 255)))
        out = json.loads(self.ok("pm", *self.ask(a, b, json_=True)))
        self.assertEqual([i["width"] for i in out["images"]], [16, 4])
        for i in out["images"]:
            self.assertEqual(set(i), {"id", "path", "type", "width", "height",
                                      "bytes", "missing", "removed"})
            self.assertEqual(os.path.dirname(i["path"]),
                             os.path.join(self.pmhome, "images"))
            self.assertFalse(i["missing"])
        rows = self.rows()
        self.assertEqual([(r["owner"], r["state"], r["author"], r["position"],
                           r["event_id"], r["task_id"]) for r in rows],
                         [("task_ask", "attached", "pm", n, out["ask"],
                           "demo--x") for n in (0, 1)])
        with open(rows[0]["id"] and images.path_of(rows[0]), "rb") as f:
            self.assertEqual(f.read(), fx.png(16, 9))
        ev = db._event_data(self.conn.execute(
            "SELECT data FROM events WHERE id = ?", (out["ask"],)
        ).fetchone()[0])
        self.assertEqual(ev["images"], [r["id"] for r in rows])

    def test_the_text_says_how_many(self):
        a = self.put(self.repo, "a.png")
        self.assertIn("asked the user about x with 1 image; it waits on them "
                      "in Needs you.", self.ok("pm", *self.ask(a)))
        out = self.ok("pm", *self.ask(a, a))
        self.assertIn("asked the user about x with 2 images;", out)
        out = self.ok("pm", *self.ask())
        self.assertIn("asked the user about x; it waits on them", out)

    def test_the_user_at_a_terminal_any_file_but_the_homes(self):
        rid = assistant.submit(self.conn, P, "Tidy the inbox",
                               assistant=False)["request"]["id"]
        p = self.put(self.elsewhere, "Screenshot.png")
        out = json.loads(self.ok("user", "--json", "request", "ask", str(rid),
                                 "--data", QJ, "--image", p))
        self.assertEqual(len(out["images"]), 1)
        got = qi.load(self.conn, P, [p], environ=self.env)
        self.assertEqual(got, [(p, fx.png(8, 6))])

    def test_squad_ask(self):
        p = self.put(self.wt, "s.png")
        out = self.ok("lead", "squad", "ask", "web", "--data", QJ,
                      "--image", p, "--image", p)
        self.assertRegex(out, r"asked round 1 of questions in the thread of "
                         r"squad web \(message \d+\) with 2 images; go on")
        m = sm.view(self.conn, P, "web")["messages"][-1]
        rows = self.rows()
        self.assertEqual([(r["owner"], r["author"], r["squad_message_id"])
                          for r in rows],
                         [("squad_question", "lead", m["id"])] * 2)
        ev = self.conn.execute(
            "SELECT data FROM events WHERE kind = 'squad_message' ORDER BY id"
            " DESC").fetchone()[0]
        self.assertEqual(json.loads(ev)["images"], [r["id"] for r in rows])

    def test_request_ask(self):
        rid = assistant.submit(self.conn, P, "Tidy the inbox",
                               assistant=False)["request"]["id"]
        p = self.put(self.zone, "r.png")
        out = json.loads(self.ok({"PM_AGENT": "1", "PM_REQUEST": "demo:%d"
                                  % rid}, "--json", "request", "ask",
                                 str(rid), "--data", QJ, "--image", p))
        self.assertEqual(len(out["images"]), 1)
        r = self.rows()[0]
        self.assertEqual((r["owner"], r["author"], r["request_message_id"]),
                         ("request_question", "assistant", out["message"]))
        text = self.ok({"PM_AGENT": "1", "PM_REQUEST": "demo:%d" % rid},
                       "request", "ask", str(rid), "--data", QJ)
        self.assertIn("recorded round 2 of questions on request #%d; end "
                      "your turn now" % rid, text)


class QuestionImageFailedAsk(QuestionImagesBase):
    def test_a_refused_ask_removes_the_files(self):
        p = self.put(self.zone, "a.png")
        db.update_task(self.conn, P, "x", status="done")
        got = self.refused("pm", *self.ask(p))
        self.assertIn("task x is done", got)
        self.nothing_left()

    def test_a_second_round_while_one_waits(self):
        p = self.put(self.zone, "a.png")
        self.ok("lead", "squad", "ask", "web", "--data", QJ, "--image", p)
        before = (self.rows(), self.stored())
        got = self.refused("lead", "squad", "ask", "web", "--data", QJ,
                           "--image", p)
        self.assertIn("still waits on the user's answers", got)
        self.assertEqual((self.rows(), self.stored()), before)

    def test_a_failing_row_insert_rolls_back_the_question(self):
        p = self.put(self.zone, "a.png")
        with mock.patch.object(images, "_check_room", side_effect=images.Refused(
                "Project demo already holds 511.9 MB of images", 409)):
            got = self.refused("pm", *self.ask(p))
        self.assertIn("already holds", got)
        self.nothing_left()
        self.assertNotEqual(db.get_task(self.conn, P, "x")["owner"], "you")


# ---------------------------------------------------------------- Needs you

class QuestionImageNeedsItems(QuestionImagesBase):
    def test_each_kind_carries_its_question_images(self):
        a = self.put(self.zone, "a.png")
        self.ok("pm", *self.ask(a, a))
        db.add_task(self.conn, P, "rev", "Merge it")
        db.update_task(self.conn, P, "rev", status="review", owner="you",
                       branch="pm/rev")
        self.ok("lead", "squad", "ask", "web", "--data", QJ, "--image", a)
        rid = assistant.submit(self.conn, P, "Tidy", assistant=False)[
            "request"]["id"]
        renv = {"PM_AGENT": "1", "PM_REQUEST": "demo:%d" % rid}
        self.ok(renv, "request", "ask", str(rid), "--data", QJ, "--image", a)
        self.conn.execute("UPDATE requests SET status = 'working'")
        self.conn.commit()
        with mock.patch.object(assistant, "reconcile"):
            got = {i["key"]: i["images"] for i in na.items(self.conn, P)[
                "items"]}
        self.assertEqual(len(got["task:x"]), 2)
        self.assertEqual(got["task:rev"], [])
        self.assertEqual(len(got["squad:web"]), 1)
        self.assertEqual(len(got["request:%d" % rid]), 1)
        one = got["task:x"][0]
        self.assertEqual(set(one), {"id", "url", "type", "width", "height",
                                    "bytes", "missing", "state", "key"})
        self.assertEqual(one["url"], "/api/images/demo/" + one["id"])
        self.assertEqual((one["state"], one["key"], one["missing"]),
                         ("attached", None, False))
        # A new round of the request without images shows none.
        self.conn.execute("UPDATE requests SET status = 'new'")
        self.conn.commit()
        self.ok(renv, "request", "ask", str(rid), "--data", QJ)
        self.conn.execute("UPDATE requests SET status = 'working'")
        self.conn.commit()
        with mock.patch.object(assistant, "reconcile"):
            got = {i["key"]: i["images"] for i in na.items(self.conn, P)[
                "items"]}
        self.assertEqual(got["request:%d" % rid], [])
        # A file gone by hand is "missing", never an error.
        os.unlink(images.path_of(self.rows()[0]))
        got = {i["key"]: i["images"] for i in na.items(self.conn, P)["items"]}
        self.assertTrue(got["task:x"][0]["missing"])

    def test_a_new_question_replaces_the_old_ones_images(self):
        a = self.put(self.zone, "a.png")
        self.ok("pm", *self.ask(a))
        self.ok("pm", *self.ask())
        item = na.find(self.conn, P, "task:x")
        self.assertEqual(item["images"], [])


# ---------------------------------------------------------------- the board

class QuestionImagesStatic(unittest.TestCase):
    def test_module_stylesheet_and_hooks(self):
        from pmtool import board_assets
        js = board_files.read("question-images.js")
        self.assertTrue(js.startswith("// PM local board: "))
        self.assertLessEqual(len(js.splitlines()), 400)
        self.assertIn("question-images.js", board_files.MODULES)
        self.assertIn("question-images", board_files.features())
        for words in ('"Images with this question"', '"Image missing"',
                      '", opens full size in a new tab"', '" from "'):
            self.assertIn(words, js)
        self.assertIn("ui.questionImages(item)",
                      board_files.read("needs-ask.js"))
        self.assertIn("ui.questionImagesNote(item)",
                      board_files.read("needs-rows.js"))
        css_name = "css/871-question-images.css"
        self.assertIn("/" + css_name, board_assets.stylesheets())
        css = board_files.read(css_name)
        self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b")
        self.assertNotRegex(css, r"rgba?\(|hsla?\(|box-shadow")
        self.assertNotRegex(css, r"font-size:\s*\d")
        self.assertNotRegex(css, r"border-radius:\s*[1-9]")
        self.assertNotRegex(css, r"transition|animation")
        self.assertEqual(css.count("{"), css.count("}"))

    def test_changelog_fragment(self):
        from tests.changelog_entry import entry
        self.assertIn("--image", entry("shots-on-questions"))


from tests.test_board_leftovers_3 import BROWSER  # noqa: E402
from tests.test_board_leftovers_4 import Browser  # noqa: E402


def big_png(w, h, colours):
    """A real PNG of ``w`` x ``h`` in horizontal bands of ``colours``
    (looks like something in a screenshot, stays small)."""
    import struct
    import zlib
    rows = []
    for y in range(h):
        c = colours[y * len(colours) // h]
        rows.append(b"\x00" + bytes(c) * w)
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return (fx.PNG_SIG + fx._chunk(b"IHDR", ihdr) +
            fx._chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) +
            fx._chunk(b"IEND", b""))


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestQuestionImagesInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        env = mock.patch.dict(os.environ, {})
        env.start()
        cls.addClassCleanup(env.stop)

        def prepare(conn):
            home = os.path.dirname(images.db_file(conn))
            os.environ["PM_HOME"] = home
            S = db.active_sprint(conn, P)["name"]
            for t in db.list_tasks(conn, P):
                if db.needs_you(t):
                    db.update_task(conn, P, t["slug"], status="done")
            db.add_task(conn, P, "q-hdr", "Header height", sprint=S,
                        priority="P1")
            src = tempfile.mkdtemp()
            cls.addClassCleanup(shutil.rmtree, src, True)
            files = []
            for i, (w, h, cs) in enumerate((
                    (1440, 900, [(31, 95, 191), (240, 240, 235),
                                 (240, 240, 235), (217, 221, 212)]),
                    (390, 844, [(130, 60, 200), (250, 250, 250),
                                (250, 250, 250)]),
                    (800, 200, [(30, 140, 90), (220, 220, 220)]))):
                p = os.path.join(src, "shot-%d.png" % i)
                with open(p, "wb") as f:
                    f.write(big_png(w, h, cs))
                files.append(os.path.realpath(p))
            agent = dict(os.environ, CLAUDECODE="1")
            with mock.patch.object(qi, "temp_roots",
                                   return_value=[os.path.dirname(files[0])]):
                out, shots = qi.ask_with(
                    conn, P, files, "pm", "task_ask",
                    lambda: na.ask(conn, P, "q-hdr", Q),
                    lambda o: {"task_id": o["task"]["id"],
                               "event_id": o["ask"], "event": o["ask"]},
                    environ=agent)
            os.unlink(shots[2]["path"])  # shown as "Image missing"
            cls.ids = [s["id"] for s in shots]
        cls.b = Browser(cls, n_tasks=6, prepare=prepare)

    def load(self, w, mode, touch=False, closed=None):
        b = self.b
        b.size(w, 900, touch)
        b.cdp.call("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": mode}])
        b.open("/?project=" + P)
        b.wait("!!document.querySelector('#needs-list .q-shots-note')", 15)
        self.assertEqual(b.js("document.querySelector('#needs-list "
                              ".q-shots-note').textContent"), "3 images")
        self.assertFalse(b.js("document.documentElement.scrollWidth > "
                              "innerWidth"), "overflow at %d %s" % (w, mode))
        if closed:
            self.shot(closed)
        sel = '.needs-row[data-id="%s--q-hdr"]' % P
        b.js("document.querySelector(%s).focus(), 1" % json.dumps(sel))
        b.key("Enter")
        b.wait("!!document.querySelector('.is-open .q-shots .q-shot-img')"
               " && [...document.querySelectorAll('.is-open .q-shot-img')]"
               ".every(i => i.complete && i.naturalWidth > 0)", 15)
        time.sleep(0.2)
        self.assertFalse(b.js("document.documentElement.scrollWidth > "
                              "innerWidth"), "overflow at %d %s" % (w, mode))
        return b

    def shot(self, name):
        self.b.shot("question-images-" + name)

    def names(self):
        return self.b.js(
            "[...document.querySelectorAll('.is-open .q-shot > *')]"
            ".map(n => n.getAttribute('aria-label'))")

    def test_1_thumbnails_at_1440_light_survive_a_poll(self):
        b = self.load(1440, "light", closed="1440-light-closed")
        self.assertEqual(b.js("document.querySelector('.is-open .q-shots')"
                              ".getAttribute('aria-label')"),
                         "Images with this question")
        self.assertEqual(self.names(), [
            "Image 1 of 3 from the PM: PNG, 1440 by 900, opens full size in "
            "a new tab",
            "Image 2 of 3 from the PM: PNG, 390 by 844, opens full size in a "
            "new tab",
            "Image 3 of 3 from the PM: PNG, 800 by 200, missing"])
        self.assertEqual(b.js("document.querySelector('.is-open "
                              ".q-shot-missing').textContent"),
                         "Image missing")
        box = b.js("(() => { const r = document.querySelector('.is-open "
                   ".q-shot-link').getBoundingClientRect(); return [r.width,"
                   " r.height]; })()")
        self.assertEqual(box[1], 96)
        # Under the question, before its choices.
        self.assertTrue(b.js(
            "(() => { const s = document.querySelector('.is-open .q-shots'),"
            " f = document.querySelector('.is-open fieldset.ask-q');"
            " return !!(s.compareDocumentPosition(f) &"
            " Node.DOCUMENT_POSITION_FOLLOWING); })()"))
        self.shot("1440-light")
        # A poll that changes the board keeps the open question and the
        # very same thumbnail nodes (no flicker, no refetch).
        b.js("document.querySelector('.is-open .q-shot-img').dataset.mark ="
             " 'kept', 1")
        c = db.connect(self.b.db_path)
        try:
            db.add_task(c, P, "q-new", "Arrived during the look",
                        priority="P2", sprint=db.active_sprint(c, P)["name"])
        finally:
            c.close()
        b.wait("document.getElementById('board').innerText.indexOf("
               "'Arrived during the look') >= 0", 15)
        time.sleep(0.6)
        self.assertEqual(b.js("(document.querySelector('.is-open "
                              ".q-shot-img') || {}).dataset.mark"), "kept")

    def test_2_a_thumbnail_opens_full_size_in_a_new_tab(self):
        b = self.load(1024, "light")
        sel = ".is-open .q-shot-link"
        b.js("document.querySelector(%s).scrollIntoView({block: 'center'}), 1"
             % json.dumps(sel))
        href = b.js("document.querySelector(%s).href" % json.dumps(sel))
        self.assertTrue(href.endswith("/api/images/demo/" + self.ids[0]))
        self.assertEqual(b.js("document.querySelector(%s).target"
                              % json.dumps(sel)), "_blank")
        b.click(*b.center(sel))
        end, tab = time.monotonic() + 15, None
        while time.monotonic() < end and tab is None:
            for t in b.cdp.call("Target.getTargets")["targetInfos"]:
                if t["type"] == "page" and t["url"] == href:
                    tab = t
            time.sleep(0.1)
        self.assertIsNotNone(tab, "no new tab with the image")
        b.cdp.call("Target.closeTarget", targetId=tab["targetId"])
        self.assertEqual(b.js(
            "fetch(%s).then(r => r.headers.get('content-type'))"
            % json.dumps(href)), "image/png")
        self.shot("1024-light")

    def test_3_keyboard_reaches_each_thumbnail(self):
        b = self.load(1440, "dark")
        b.js("document.querySelector('.is-open fieldset.ask-q input')"
             ".focus(), 1")
        b.key("Tab", shift=True)
        self.assertEqual(b.js("document.activeElement.className"),
                         "q-shot-link")
        self.assertTrue(b.js("document.activeElement.getAttribute("
                             "'aria-label').startsWith('Image 2 of 3')"))
        b.key("Tab", shift=True)
        self.assertTrue(b.js("document.activeElement.getAttribute("
                             "'aria-label').startsWith('Image 1 of 3')"))
        outline = b.js("getComputedStyle(document.activeElement)"
                       ".outlineStyle")
        self.assertEqual(outline, "solid")
        self.shot("1440-dark-focus")

    def test_4_phone_390_dark_and_light(self):
        for mode in ("dark", "light"):
            b = self.load(390, mode, touch=True, closed="390-%s-closed" % mode)
            boxes = b.js("[...document.querySelectorAll('.is-open .q-shot >"
                         " *')].map(n => { const r = n.getBoundingClientRect();"
                         " return [r.left, r.right, r.width, r.height]; })")
            for left, right, w, h in boxes:
                self.assertGreaterEqual(w, 44)
                self.assertGreaterEqual(h, 44)
                self.assertGreaterEqual(left, 0)
                self.assertLessEqual(right, 390)
            self.assertEqual(boxes[0][3], 66)
            self.shot("390-" + mode)
