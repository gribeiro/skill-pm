"""Screenshots sprint acceptance checks with a disposable board and CLI."""

import base64
import contextlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import tempfile
import unittest
from unittest.mock import patch

from pmtool import cli, db, squads, squad_type_use
from scripts.qa import board_qa
from tests.image_fixtures import gif, jpeg, png, webp_vp8x
from tests.test_lan import LanCase, SECRET_PROJECT

proc_guard = board_qa.proc_guard
ROOT = Path(__file__).resolve().parents[2]
PROJECT = cli.detect_project(str(ROOT)) or "shotsqa"
PM = {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "screenshots-qa"}
LEAD = {"PM_AGENT": "1", "PM_SQUAD": "layout"}
QUESTION = json.dumps({"questions": [{
    "header": "Preview", "question": "Which layout should we use?",
    "options": [{"label": "Cards"}, {"label": "Table"}],
}]})
ANSWER = {"answers": [{"selected": ["Cards"]}]}
WRONG = b"<!doctype html><title>not an image</title>"


def run(argv, actor=None, cwd=ROOT):
    env = {key: os.environ[key] for key in
           ("PATH", "HOME", "PM_HOME", "PM_DB", "TMPDIR") if key in os.environ}
    env.update(PM_INSIGHTS_AUTO="0", PM_CLAUDE_BIN="/nonexistent/claude",
               PM_NO_PLUGINS="1", PM_SECRETS="file", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_CONFIG_NOSYSTEM="1")
    env.update(actor or {})
    proc = proc_guard.popen(argv, cwd=cwd, env=env, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        out, err = proc.communicate(timeout=45)
        return proc.returncode, out, err
    finally:
        proc_guard.stop(proc)
        proc_guard.stop(proc.qa_watchdog)


class ScreenshotsImageHTTP(LanCase):
    """Exercise the real loopback and network listeners on ephemeral ports."""

    def test_formats_refusals_and_boundary_values(self):
        with contextlib.closing(db.connect()) as conn:
            db.update_task(conn, SECRET_PROJECT, "aardvark", owner="you")
        port = self.srv.port
        write = {"Content-Type": "application/octet-stream",
                 "X-PM-Token": self.srv.write_token}
        collection = "/api/images/%s?key=task:aardvark" % SECRET_PROJECT

        def post(data, status, words=None):
            response, raw = self.request("POST", collection, data,
                                         headers=write, port=port)
            self.assertEqual(response.status, status, raw)
            result = json.loads(raw)
            if words:
                self.assertIn(words, result["error"])
            return result

        for data, words, status in (
            (b"", "is empty", 400),
            (WRONG, "isn't a PNG, JPEG, WebP or GIF", 400),
            (b"<svg xmlns='http://www.w3.org/2000/svg'/>", "SVG isn't accepted", 400),
            (b"\xef\xbb\xbf<svg/>", "SVG isn't accepted", 400),
            (b"\0\0\0\x18ftypheic" + bytes(24), "isn't a PNG", 400),
            (b"\x89PNG\r\n\x1a\n", "cut short or damaged", 400),
            (gif(16385, 1), "16384", 400),
            (gif(8000, 5001), "40 megapixels", 400),
            (gif(1, 1).ljust(8388609, b"\0"), "at most 8 MB", 413),
        ):
            with self.subTest(words=words):
                post(data, status, words)
        urls = []
        for data, kind in (
            (png(9, 7), "png"), (jpeg(9, 7), "jpeg"), (webp_vp8x(9, 7), "webp"),
            (gif(16384, 1), "gif"), (gif(8000, 5000), "gif"),
            (gif(1, 1).ljust(8388608, b"\0"), "gif"),
        ):
            with self.subTest(kind=kind, size=len(data)):
                image = post(data, 201)["image"]
                self.assertEqual(image["type"], kind)
                self.assertEqual(image["bytes"], len(data))
                urls.append(image["url"])
        post(gif(1, 1), 409, "at most 6 images")
        response, _ = self.request("DELETE", urls[-1], headers=write, port=port)
        self.assertEqual(response.status, 200)
        response, _ = self.request("GET", urls[-1], port=port)
        self.assertEqual(response.status, 404)

    def test_access_cache_quota_and_removal_with_task(self):
        with contextlib.closing(db.connect()) as conn:
            db.update_task(conn, SECRET_PROJECT, "aardvark", owner="you")
        port = self.srv.port
        write = {"Content-Type": "application/octet-stream",
                 "X-PM-Token": self.srv.write_token}
        collection = "/api/images/%s?key=task:aardvark" % SECRET_PROJECT
        data = png(19, 14)
        response, raw = self.request("POST", collection, data, headers=write,
                                     port=port)
        self.assertEqual(response.status, 201, raw)
        image = json.loads(raw)["image"]
        url = image["url"]
        response, _ = self.request("GET", url)
        self.assertEqual(response.status, 401)
        response, raw = self.request("GET", url, cookie=self.cookie())
        self.assertEqual((response.status, raw), (200, data))
        self.assertEqual(response.getheader("X-Content-Type-Options"), "nosniff")
        self.assertEqual(response.getheader("Content-Type"), "image/png")
        response, raw = self.request("GET", url, port=port, headers={
            "If-None-Match": response.getheader("ETag")})
        self.assertEqual((response.status, raw), (304, b""))
        response, _ = self.request("POST", collection, data, port=port)
        self.assertEqual(response.status, 403)

        # Set the first row's recorded usage near the quota. This exercises
        # the real allocation check without writing half a GiB to disk.
        with contextlib.closing(db.connect()) as conn:
            conn.execute("UPDATE images SET bytes = ? WHERE id = ?",
                         (536870912 - len(png(19, 14, (204, 192, 180))), image["id"]))
            conn.commit()
        response, raw = self.request("POST", collection, png(19, 14, (204, 192, 180)), headers=write,
                                     port=port)
        self.assertEqual(response.status, 201, raw)
        response, raw = self.request("POST", collection, png(20, 14), headers=write,
                                     port=port)
        self.assertEqual(response.status, 409, raw)
        self.assertIn("512 MB", json.loads(raw)["error"])

        path = Path(self.tmp, "images", image["id"] + ".png")
        self.assertTrue(path.is_file())
        code, out, err = run([str(ROOT / "bin/pm"), "-p", SECRET_PROJECT,
                              "task", "drop", "aardvark", "--yes"])
        self.assertEqual(code, 0, out + err)
        response, _ = self.request("GET", url, port=port)
        self.assertEqual(response.status, 404)
        # Task deletion drops the row. The advertised sweep reclaims bytes
        # after the orphan grace period. Advance only the fixture's mtime.
        old = time.time() - 11 * 60
        if path.exists():
            os.utime(path, (old, old))
        code, out, err = run([str(ROOT / "bin/pm"), "-p", SECRET_PROJECT,
                              "gc", "--apply"])
        self.assertEqual(code, 0, out + err)
        self.assertFalse(path.exists())
        with contextlib.closing(db.connect()) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM images").fetchone()[0], 0)


class ScreenshotsNamedRunner(unittest.TestCase):
    def test_named_jobs_are_reported_and_serial_override_is_explained(self):
        args = [sys.executable, "scripts/run_tests.py", "test_stylesheet_numbers",
                "test_sprint_names_in_messages", "--jobs", "2"]
        code, out, err = run(args)
        self.assertEqual(code, 0, out + err)
        self.assertRegex(out, r"(?i)\b2 (?:jobs|workers)\b")
        code, out, err = run([*args, "--serial"])
        self.assertEqual(code, 0, out + err)
        self.assertIn("--serial was given, so --jobs 2 is not used", out)


def seed(conn):
    db.upsert_project(conn, PROJECT, goal="Verify screenshot delivery")
    db.add_sprint(conn, PROJECT, "Screenshots")
    db.start_sprint(conn, PROJECT, "Screenshots")
    db.add_task(conn, PROJECT, "preview", "Review the navigation preview", sprint="Screenshots")
    db.add_task(conn, PROJECT, "layout-review", "Review the layout change",
                owner="you", sprint="Screenshots")
    db.update_task(conn, PROJECT, "layout-review", status="review", owner="you",
                   branch="pm/layout-review")
    db.add_task(conn, PROJECT, "domain", "Renew the preview domain", owner="you",
                sprint="Screenshots")
    db.add_task(conn, PROJECT, "blocked", "Choose a palette", sprint="Screenshots")
    db.update_task(conn, PROJECT, "blocked", owner="you", status="blocked",
                   notes="Which palette should we use?")
    db.add_task(conn, PROJECT, "decision", "Choose mobile navigation", owner="you",
                detail="From squad layout: Tabs or menu?", sprint="Screenshots")
    squads.add_squad(conn, PROJECT, "layout", goal="Choose the layout")
    db.add_task(conn, PROJECT, "squad-preview", "Review the squad preview",
                squad="layout", sprint="Screenshots")
    squads.add_squad(conn, PROJECT, "research", goal="Check research setup")
    squad_type_use.set_type(conn, PROJECT, "research", "research")
    conn.commit()


@unittest.skipUnless(os.environ.get("PM_BROWSER_TESTS") == "1",
                     "set PM_BROWSER_TESTS=1 for the real Chrome acceptance checks")
class ScreenshotsChrome(unittest.TestCase):
    def setUp(self):
        self.board = board_qa.Board(offline=True, seed_fn=seed,
                                    shots=os.environ.get("PM_SHOTS_DIR"))
        watch = proc_guard.watch
        watchers = contextlib.ExitStack()
        self.addCleanup(watchers.close)

        def watched(*args, **kwargs):
            watcher = watch(*args, **kwargs)
            watchers.callback(proc_guard.stop, watcher)
            return watcher

        self.addCleanup(self.board.stop)
        with patch.object(proc_guard, "watch", side_effect=watched):
            self.board.start()
        self.board._setenv("PM_HOME", str(self.board.db_path.parent))
        files = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="pm-shots-input-")))
        self.files = []
        for i, color in enumerate(((0, 130, 170), (210, 75, 50), (110, 60, 165),
                                   (50, 135, 90), (220, 150, 25), (40, 70, 110),
                                   (40, 75, 200))):
            path = files / ("capture-%d.png" % i)
            path.write_bytes(png(160 + i, 90, color))
            self.files.append(str(path))
        self.bad = files / "wrong.png"
        self.bad.write_bytes(WRONG)
        self.pm("request", "add", "Check the export page", "--no-assistant")
        with contextlib.closing(self.board.conn()) as conn:
            self.rid = conn.execute("SELECT max(id) FROM requests").fetchone()[0]
            conn.execute("UPDATE requests SET status = 'working' WHERE id = ?", (self.rid,))
            conn.commit()
        self.request_key = "request:%d" % self.rid

    def pm(self, *args, actor=None, json_=False, refusal=None):
        argv = [str(ROOT / "bin/pm"), "-p", PROJECT, "--repo", str(ROOT)]
        if json_:
            argv.append("--json")
        code, out, err = run([*argv, *args], actor=actor, cwd=self.board.tmp)
        if refusal:
            if code != 2 or refusal not in out + err:
                raise AssertionError((args, code, out, err))
        elif code != 0:
            raise AssertionError((args, code, out, err))
        return json.loads(out) if json_ else out

    def find(self, selector):
        return "document.querySelector(%s)" % json.dumps(selector)

    def tab_to(self, selector, keys=60, backwards=False):
        target = self.find(selector)
        for _ in range(keys):
            if self.board.js("document.activeElement === " + target):
                return
            self.board.key("Tab", *(("shift",) if backwards else ()))
        self.fail("Tab could not reach %s: %r" % (selector, self.board.active()))

    def focus_row(self, key):
        b = self.board
        row_id = PROJECT + "--" + key[5:] if key.startswith("task:") else key
        row = '.needs-row[data-id="%s"]' % row_id
        b.wait(self.find(row))
        if not b.js("!!" + self.find("li:not([hidden]) > " + row)):
            more = ".needs-more"
            self.tab_to(more)
            b.key("Enter")
            b.wait(self.find("li:not([hidden]) > " + row))
        self.tab_to(".needs-row[tabindex='0']")
        b.key("Home")
        for _ in range(12):
            if b.js("document.activeElement === " + self.find(row)):
                b.wait(self.find(row) + ".dataset.key === " + json.dumps(key))
                return
            b.key("ArrowDown")
        self.fail("Needs you arrow navigation missed %s: %r" % (key, b.active()))

    def open_by_keys(self, key, choice=None):
        self.focus_row(key)
        self.board.key(choice or "Enter")
        form = 'form[data-key="%s"]' % key
        self.board.wait(self.find(form))
        return form

    def load(self, width=1440, mode="light", path="/"):
        self.board.open(path, width=width, theme=mode, project=PROJECT)
        self.board.wait(self.find(".needs-row"))

    def choose(self, form, files, hold=False):
        b = self.board
        b.cdp.call("Page.setInterceptFileChooserDialog", enabled=True)
        self.tab_to(form + " .img-add")
        try:
            b.key("Enter")
            chooser = b.cdp.wait_event("Page.fileChooserOpened")
            self.assertIsNotNone(chooser)
            if hold:
                b.cdp.call("Fetch.enable", patterns=[
                    {"urlPattern": "*/api/images/%s?key=*" % PROJECT}])
            b.cdp.call("DOM.setFileInputFiles", files=files,
                       backendNodeId=chooser["backendNodeId"])
            if hold:
                paused = b.cdp.wait_event("Fetch.requestPaused")
                self.assertIsNotNone(paused)
                try:
                    b.wait(self.find(form + ' .img-tile[data-state="uploading"]'))
                    self.assertEqual(b.js(self.find(form + " .needs-send") +
                                          ".textContent"), "Adding images…")
                    self.assertTrue(b.js(self.find(form + " .needs-send") + ".disabled"))
                    b.into_view(form + " .needs-send")
                    b.shot("task-uploading")
                finally:
                    b.cdp.call("Fetch.continueRequest", requestId=paused["requestId"])
        finally:
            if hold:
                b.cdp.call("Fetch.disable")
            b.cdp.call("Page.setInterceptFileChooserDialog", enabled=False)

    def drop(self, form, paths):
        b = self.board
        b.into_view(form + " .img-add")
        rect = b.rect(form + " .img-add")
        point = {"x": rect["left"] + 8, "y": rect["top"] + 8}
        data = {"items": [], "files": paths, "dragOperationsMask": 1}
        for event in ("dragEnter", "dragOver", "drop"):
            b.cdp.call("Input.dispatchDragEvent", type=event, data=data, **point)

    def ready(self, form, count):
        selector = form + " .img-tile[data-state='ready']"
        self.board.wait("document.querySelectorAll(%s).length === %d" %
                        (json.dumps(selector), count))
        return self.board.js("[...document.querySelectorAll(%s)].map(n => n.dataset.id)" %
                             json.dumps(selector))

    def poll(self, slug):
        self.pm("task", "add", slug, "Poll marker " + slug)
        with contextlib.closing(self.board.conn()) as conn:
            cursor = conn.execute("SELECT max(id) FROM events").fetchone()[0]
        self.board.js("import('/core.js').then(m => { window.qaState = m.state; return true; })")
        self.board.wait("window.qaState.latestId >= %d" % cursor, timeout=15)

    def ask_specs(self):
        return (
            ("task:preview", ("task", "ask", "preview"), PM),
            ("squad:layout", ("squad", "ask", "layout"), LEAD),
            (self.request_key, ("request", "ask", str(self.rid)),
             {"PM_AGENT": "1", "PM_REQUEST": PROJECT + ":" + str(self.rid)}),
        )

    def ask(self, argv, actor, files, **kwargs):
        images = [word for path in files for word in ("--image", str(path))]
        return self.pm(*argv, "--data", QUESTION, *images, actor=actor, **kwargs)

    def test_1_question_cli_refusals_and_keyboard_matrix(self):
        b = self.board
        forbidden = Path(os.environ["PM_HOME"], "private.png")
        forbidden.write_bytes(Path(self.files[0]).read_bytes())
        svg = self.bad.parent / "wrong.svg"
        svg.write_text("<svg/>")
        fifo = self.bad.parent / "pipe.png"
        os.mkfifo(fifo)
        alias = self.bad.parent / "alias.png"
        alias.symlink_to(forbidden)
        outside = self.bad.parent / "outside.png"
        outside.symlink_to("/bin/ls")
        for key, argv, actor in self.ask_specs():
            for paths, error in (
                ([forbidden], "pm's data home"),
                ([alias], "pm's data home"),
                (["/bin/ls"], "an agent attaches only files"),
                ([outside], "an agent attaches only files"),
                ([fifo], "isn't a file"),
                ([self.bad], "isn't a PNG"),
                ([svg], "SVG isn't accepted"),
                ([self.files[0]] * 7, "at most 6"),
            ):
                with self.subTest(key=key, error=error):
                    result = self.ask(argv, actor, paths, refusal=error, json_=True)
                    self.assertIn(error, result["error"])
            status, items = b.api("GET", "/api/needs?project=" + PROJECT)
            self.assertEqual(status, 200)
            self.assertNotIn(key, [item["key"] for item in items["items"]])
            result = self.ask(argv, actor, self.files[:2], json_=True)
            self.assertEqual([im["width"] for im in result["images"]], [160, 161])
            self.assertEqual(Path(result["images"][0]["path"]).read_bytes(),
                             Path(self.files[0]).read_bytes())

        for width in (390, 1024, 1440):
            for mode in ("light", "dark"):
                self.load(width, mode)
                for key, _, _ in self.ask_specs():
                    with self.subTest(width=width, mode=mode, key=key):
                        form = self.open_by_keys(key)
                        link = form + " .q-shot-link"
                        self.tab_to(link)
                        b.wait(self.find(link + " img") + ".naturalWidth === 160")
                        self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"))
                        self.assertTrue(b.js(self.find(link) + ".matches(':focus-visible')"))
                        ax = b.cdp.call("Accessibility.getFullAXTree")["nodes"]
                        self.assertTrue(any(
                            n.get("role", {}).get("value") == "link" and
                            "opens full size in a new tab" in n.get("name", {}).get("value", "")
                            for n in ax))
                        name = key.split(":")[0]
                        b.shot("question-%s-%d-%s" % (name, width, mode))
                        if width == 1440 and mode == "light":
                            b.js("window.qaThumb = " + self.find(link))
                            self.poll("thumb-poll-" + name)
                            self.assertTrue(b.js("window.qaThumb === " + self.find(link)))
                        if width == 1440 and mode == "light" and name == "task":
                            seen = {t["targetId"] for t in
                                    b.cdp.call("Target.getTargets")["targetInfos"]}
                            url = b.js(self.find(link) + ".href")
                            b.key("Enter")
                            deadline = time.monotonic() + 5
                            opened = None
                            while time.monotonic() < deadline and not opened:
                                targets = b.cdp.call("Target.getTargets")["targetInfos"]
                                opened = next((t for t in targets if t["targetId"] not in seen
                                               and t["url"] == url), None)
                                if not opened:
                                    time.sleep(0.05)
                            self.assertIsNotNone(opened, targets)
                            b.cdp.call("Target.closeTarget", targetId=opened["targetId"])
                            b.cdp.call("Page.bringToFront")
                        b.key("Escape")
                self.load(width, mode, path="/squad/layout")
                self.open_by_keys("squad:layout")
                b.shot("squad-board-%d-%s" % (width, mode))
                b.open("/squads", width=width, theme=mode, project=PROJECT)
                self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"))
                b.shot("squads-%d-%s" % (width, mode))

    def test_2_task_answer_poll_focus_and_cli(self):
        b = self.board
        self.load()
        form = self.open_by_keys("task:layout-review", choice="2")
        b.wait("document.activeElement.matches('input.ask-other')")
        b.type("The side panel overlaps the preview")
        data = base64.b64encode(Path(self.files[0]).read_bytes()).decode()
        b.js("navigator.clipboard.write([new ClipboardItem({'image/png': new Blob("
             "[Uint8Array.from(atob(%s), c => c.charCodeAt(0))], {type:'image/png'})})])"
             ".then(() => true)" % json.dumps(data))
        b.cdp.call("Input.dispatchKeyEvent", type="keyDown", key="v", code="KeyV",
                   windowsVirtualKeyCode=86, modifiers=4, commands=["paste"])
        b.key_up("v", "meta")
        self.ready(form, 1)
        b.shot("task-pasted")
        self.drop(form, [self.files[1]])
        self.ready(form, 2)
        b.shot("task-dropped")
        self.choose(form, [self.files[2]], hold=True)
        ids = self.ready(form, 3)
        b.shot("task-ready")
        for number in range(3):
            self.poll("answer-poll-%d" % number)
            self.assertEqual(self.ready(form, 3), ids)
            self.assertEqual(b.js(self.find(form + " input:checked") + ".value"),
                             "Send it back")
            self.assertEqual(b.js(self.find(form + " .needs-opt-text:not([hidden]) input") +
                                  ".value"), "The side panel overlaps the preview")
        send = form + " .needs-send"
        self.tab_to(send)
        b.key("Enter")
        undo = '.needs-sent-row[data-key="task:layout-review"] .needs-undo'
        b.wait("document.activeElement === " + self.find(undo))
        self.assertIn("(3 images)", b.js(self.find(undo) + ".parentElement.parentElement.innerText"))
        self.poll("focus-on-receipt")
        self.assertTrue(b.js("document.activeElement === " + self.find(undo)))
        b.shot("task-sent-focus")
        b.key(" ")
        row = '.needs-row[data-key="task:layout-review"]'
        b.wait("document.activeElement === " + self.find(row), timeout=15)
        self.poll("focus-on-reopened")
        self.assertTrue(b.js("document.activeElement === " + self.find(row)))
        b.shot("task-undo-focus")
        b.key("Enter")
        self.assertEqual(self.ready(form, 3), ids)
        b.into_view(form + " .img-add")
        b.shot("task-undone")
        _, argv, actor = self.ask_specs()[0]
        self.ask(argv, actor, self.files[:2])
        pending = self.pm("task", "answer", "preview", "--choice", "Cards",
                          "--image", self.files[4], json_=True)
        self.assertTrue(pending)
        text = self.pm("task", "answers", "--no-mark", actor=PM)
        result = self.pm("task", "answers", "--no-mark", actor=PM, json_=True)
        reply = next(row for row in result["answers"] if row["task"] == "preview")
        self.assertEqual(len(reply["question_images"]), 2)
        actual = reply["images"][0]["path"]
        self.assertEqual(Path(actual).read_bytes(), Path(self.files[4]).read_bytes())
        self.assertRegex(text, r"(?s)```text.*" + re.escape(actual) + r".*```")
        self.assertIn("file-reading tool", text)
        Path(actual).unlink()
        self.assertIn("missing", self.pm("task", "answers", "--no-mark", actor=PM))
        self.pm("task", "answer", "domain", "--choice", "Done",
                "--image", str(self.bad), refusal="isn't a PNG")
        repo_image = ROOT / "docs/design/shots/readme/board-desk-light.png"
        self.assertIn("with 1 image", self.ask(("task", "ask", "squad-preview"),
                                               LEAD, [repo_image]))

    def test_3_squad_request_delivery_and_read_only_setup(self):
        b = self.board
        for key, argv, actor in self.ask_specs()[1:]:
            self.ask(argv, actor, self.files[:2])
            with self.subTest(key=key):
                self.load(390, "dark")
                form = self.open_by_keys(key, choice="1")
                self.tab_to(form + " .img-add", backwards=True)
                self.choose(form, self.files[3:5])
                ids = self.ready(form, 2)
                b.into_view(form + " .img-add")
                b.shot(key.split(":")[0] + "-answer-390-dark")
                self.tab_to(form + " .needs-send")
                with patch("pmtool.assistant._resume") as resume:
                    b.key("Enter")
                    b.wait("document.querySelector('#announcer').textContent.includes('2 images')")
                    if key == self.request_key:
                        self.assertTrue(resume.called)
                        message = resume.call_args.args[4]
                        self.assertIn("file-reading tool", message)
                        for image_id in ids:
                            self.assertIn(image_id + ".png", message)
                if key == "squad:layout":
                    text = self.pm("squad", "thread", "layout", "--no-mark", actor=LEAD)
                    out = self.pm("squad", "thread", "layout", "--no-mark", actor=LEAD,
                                  json_=True)
                    self.assertEqual(out["caller"], "lead")
                    answer = next(m for m in out["messages"] if m["kind"] == "answer")
                    self.assertEqual([im["id"] for im in answer["images"]], ids)
                    for im in answer["images"]:
                        self.assertIn(im["path"], text)
                        self.assertTrue(Path(im["path"]).is_file())
                else:
                    out = self.pm("request", "show", str(self.rid), json_=True)
                    answer = next(m for m in out["messages"] if m["kind"] == "answers")
                    self.assertEqual([im["id"] for im in answer["images"]], ids)

        status, result = b.api("GET", "/api/needs?project=" + PROJECT)
        self.assertEqual(status, 200)
        setup = next(item for item in result["items"] if item["key"] == "setup:research")
        self.assertTrue(setup["read_only"])
        self.assertNotIn("images", setup)
        status, result = b.api("POST", "/api/needs/%s/answer" % PROJECT,
                               dict(ANSWER, key=setup["key"], images=["0" * 32]))
        self.assertEqual(status, 400)
        self.assertIn("pm squad grant research web", result["error"])
        self.load(390)
        self.focus_row("setup:research")
        setup_row = self.find('.needs-row[data-key="setup:research"]')
        b.js(setup_row + ".closest('li').scrollIntoView({block:'center'})")
        self.assertIn("pm squad grant research web",
                      b.js(setup_row + ".closest('li').innerText"))
        self.assertFalse(b.js("!!" + self.find('form[data-key="setup:research"]')))
        b.shot("setup-390-light")

    def test_4_phone_hit_targets_and_limit_message(self):
        b = self.board
        for mode in ("light", "dark"):
            with self.subTest(mode=mode):
                self.load(390, mode)
                form = self.open_by_keys("task:domain")
                if mode == "light":
                    self.choose(form, self.files[:7] + [str(self.bad)])
                self.ready(form, 6)
                if mode == "light":
                    b.wait(self.find(form) + ".innerText.includes('2 of the 8 files')")
                    self.assertIn("isn't a PNG, JPEG, WebP or GIF",
                                  b.js(self.find(form) + ".innerText"))
                    b.into_view(form + " .needs-send")
                    b.shot("limit-mixed-batch")
                targets = ", ".join((form + " .img-add", form + " .img-remove",
                                     form + " .img-tile", form + " .needs-send",
                                     "#needs-list > li:not([hidden]) > .needs-row"))
                count = b.js("document.querySelectorAll(%s).length" % json.dumps(targets))
                self.assertGreater(count, 12)
                for index in range(count):
                    node = "document.querySelectorAll(%s)[%d]" % (json.dumps(targets), index)
                    b.js(node + ".scrollIntoView({block:'end'})")
                    b.js("new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
                    hit = b.js("""(() => { const target = %s.getBoundingClientRect();
                        const fab = document.querySelector('#new-task-fab');
                        const f = fab.getBoundingClientRect();
                        return getComputedStyle(fab).visibility === 'visible' &&
                            target.left < f.right && target.right > f.left &&
                            target.top < f.bottom && target.bottom > f.top; })()""" % node)
                    self.assertFalse(hit, (mode, index, b.js(node + ".outerHTML.slice(0, 200)")))
                b.js(self.find(form + " .needs-send") + ".scrollIntoView({block:'end'})")
                b.wait("getComputedStyle(document.querySelector('#new-task-fab')).visibility === 'hidden'")
                b.shot("phone-controls-" + mode)
                b.click(form + ' label:has(input[value="Keep it"])')
                self.assertEqual(b.js(self.find(form + " input:checked") + ".value"), "Keep it")
                self.tab_to(form + " .needs-send")
                b.key("Enter")
                b.wait(self.find(form) + ".innerText.includes('sends nothing')")
                self.assertNotIn("at most 6 images", b.js(self.find(form) + ".innerText"))
                b.shot("keep-it-" + mode)


    def test_5_answer_images_on_each_builtin_question(self):
        b = self.board
        cases = {"layout-review": "review", "blocked": "blocked",
                 "decision": "escalation", "domain": "yours"}
        for slug, kind in cases.items():
            code, result = b.api("GET", "/api/needs?project=" + PROJECT)
            self.assertEqual(code, 200)
            row = next(i for i in result["items"] if i["key"] == "task:" + slug)
            self.assertEqual(row["kind"], kind)
            self.load(1024)
            form = self.open_by_keys(row["key"])
            self.assertFalse(b.js("!!" + self.find(form + " .q-shots")))
            self.choose(form, [self.files[0]])
            self.ready(form, 1)
        for width in (390, 1024, 1440):
            for mode in ("light", "dark"):
                self.load(width, mode)
                for slug, kind in cases.items():
                    with self.subTest(width=width, mode=mode, kind=kind):
                        form = self.open_by_keys("task:" + slug)
                        self.ready(form, 1)
                        self.tab_to(form + " .img-add")
                        self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"))
                        self.assertTrue(b.js(self.find(form + " .img-add") + ".matches(':focus-visible')"))
                        b.shot("answer-%s-%d-%s" % (kind, width, mode))
                        b.key("Escape")
