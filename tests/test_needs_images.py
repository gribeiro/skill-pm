"""Images on your answers to task items in Needs you (task
shots-on-task-answers; docs/spikes/needs-you-images.md, sections 5.1 to
5.5 and 8): the `images` field of the answer and undo routes
(pmtool/routes/needs_ask.py, pmtool/needs_ask.py), the board's control
(needs-images.js, needs-images-data.js) and its place in the task answer
form (needs-ask.js). Static checks always run; the Chrome checks need
PM_BROWSER_TESTS=1 (and Chrome), drive the page with real paste, drag and
file-chooser events, and keep their screenshots in PM_SHOTS_DIR=<dir>."""
import json
import os
import re
import unittest

from pmtool import db, images, needs_ask as na
from tests import board_files
from tests import image_fixtures as fx
from tests.test_images_routes import OCTET, ImagesServerCase

read = board_files.read
MODULES = ("needs-images.js", "needs-images-data.js")
CSS = "css/891-needs-images.css"


class NeedsImagesStatic(unittest.TestCase):
    def test_modules_are_served_small_and_features(self):
        feats = board_files.features()
        for name in MODULES:
            with self.subTest(name=name):
                self.assertIn(name, board_files.MODULES)
                js = read(name)
                self.assertTrue(js.startswith("// PM local board: "), name)
                self.assertLessEqual(len(js.splitlines()), 400, name)
                self.assertIn(name[:-3], feats)
        for name in ("needs-ask.js", "needs-ask-data.js", "needs-rows.js"):
            self.assertLessEqual(len(read(name).splitlines()), 400, name)

    def test_js_limits_and_words_equal_the_servers(self):
        js = read("needs-images-data.js")

        def const(name):
            m = re.search(r"export var %s = (.+?);[^\n]*\n" % name, js)
            self.assertIsNotNone(m, name)
            return m.group(1)
        self.assertEqual(int(const("MAX_BYTES")), images.MAX_BYTES)
        self.assertEqual(int(const("MAX_COUNT")), images.MAX_COUNT)
        self.assertEqual(json.loads(const("TOO_MANY")), images.TOO_MANY)
        self.assertEqual(json.loads(const("KEEP_NO_IMAGES")), na.KEEP_NO_IMAGES)
        self.assertEqual(json.loads(const("NAME")), images.BOARD_NAME)
        self.assertEqual(set(json.loads(const("LABEL").replace("png:", '"png":').replace(
            "jpeg:", '"jpeg":').replace("webp:", '"webp":').replace("gif:", '"gif":')).items()),
            set(images.LABEL.items()))
        self.assertEqual(sorted(const("ACCEPT").strip('"').split(",")),
                         sorted(images.CONTENT_TYPE.values()))

        def refusal(data):
            try:
                images.check(data)
            except images.Refused as e:
                return str(e)
            except ValueError as e:
                return str(e)
            self.fail("not refused")
        self.assertIn('" is an SVG image, and SVG isn\'t accepted because it can carry scripts. '
                      'Export it as PNG and add that."', js)
        self.assertEqual(refusal(fx.SVG_BOM), images.BOARD_NAME + " is an SVG image, and SVG isn't "
                         "accepted because it can carry scripts. Export it as PNG and add that.")
        self.assertIn('" isn\'t a PNG, JPEG, WebP or GIF image (pm looks at what is in the file, not '
                      'its name), so it wasn\'t added."', js)
        self.assertEqual(refusal(fx.HTML), images.BOARD_NAME + " isn't a PNG, JPEG, WebP or GIF "
                         "image (pm looks at what is in the file, not its name), so it wasn't added.")
        self.assertEqual(refusal(b""), images.BOARD_NAME + " is empty.")
        self.assertIn('" is " + fmtSize(n) + "; an image can be at most 8 MB. Crop it or save it '
                      'as JPEG, then add it again."', js)
        self.assertEqual(images.too_large("This file", 13002342), "This file is 12.4 MB; an image "
                         "can be at most 8 MB. Crop it or save it as JPEG, then add it again.")

    def test_the_words_on_screen(self):
        js = read("needs-images.js")
        for text in ('"Add image"', '"Remove"', '"Images in your answer"', '"Drop to add the image"',
                     '"Image added, "', '"Image removed"', '"Remove image "', '"Adding…"', '"Image missing"',
                     "Images aren't checked for secrets: crop out keys, passwords and personal "
                     "details before you add one."):
            self.assertIn(text, js)
        self.assertIn('"Adding images…"', read("needs-ask.js"))
        # The page's CSP (default-src 'self') shows no blob: or data: image:
        # a thumbnail is always the server's copy.
        self.assertNotIn("readAsDataURL", js + read("needs-images-data.js"))
        self.assertNotIn("createObjectURL", js + read("needs-images-data.js"))

    def test_stylesheet_tokens_only_and_touch_targets(self):
        from pmtool import board_assets
        self.assertIn("/" + CSS, board_assets.stylesheets())
        css = read(CSS)
        self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b")
        self.assertNotRegex(css, r"rgba?\(|hsla?\(")
        self.assertNotRegex(css, r"font-size:\s*\d")
        self.assertNotRegex(css, r"border-radius:\s*[1-9]\d*(px|r?em)")
        self.assertNotRegex(css, r"transition|animation")
        self.assertEqual(css.count("{"), css.count("}"))
        self.assertIn("minmax(88px, 1fr)", css)
        self.assertRegex(css, r"\(pointer: coarse\), \(max-width: 640px\) \{\s*\.img-remove, \.img-add "
                              r"\{ min-height: 44px; \}")

    def test_changelog_fragment(self):
        from tests.changelog_entry import entry
        self.assertIn("image", entry("shots-on-task-answers"))


class NeedsImagesRoutes(ImagesServerCase):
    """POST /api/needs/<p>/answer's `images` and /undo's `images`."""

    def setUp(self):
        super().setUp()
        conn = db.connect()
        db.update_task(conn, "alpha", "ui", owner="you")
        conn.close()

    def answer(self, key, choice, images=None, project="alpha", status=200, other=""):
        body = {"key": key, "answers": [{"selected": [choice], "other": other}]}
        if images is not None:
            body["images"] = images
        resp, data = self.request("POST", "/api/needs/%s/answer" % project, body=body)
        self.assertEqual(resp.status, status, data)
        return json.loads(data)

    def drafts(self, key, project="alpha"):
        return self.get("/api/images/%s?key=%s" % (project, key))["images"]

    def test_send_attaches_the_drafts_and_undo_makes_them_drafts_again(self):
        a = self.upload(fx.png(4, 3))["image"]
        b = self.upload(fx.gif(2, 2))["image"]
        out = self.answer("task:api", "Not yet", [b["id"], a["id"]], other="see the shots")
        self.assertEqual(out["answer"]["images"], 2)
        self.assertEqual(self.drafts("task:api"), [])
        conn = db.connect()
        self.addCleanup(conn.close)
        ev = [e for e in db.list_events(conn, "alpha", limit=50) if e["kind"] == "task_answer"][-1]
        self.assertEqual(ev["data"]["images"], [b["id"], a["id"]])
        rows = images.of_event(conn, ev["id"])
        self.assertEqual([(r["id"], r["owner"], r["position"], r["draft_key"]) for r in rows],
                         [(b["id"], "task_answer", 0, None), (a["id"], "task_answer", 1, None)])
        self.assertEqual(rows[0]["task_id"], db.get_task(conn, "alpha", "api")["id"])
        # The receipt says how many went.
        sent = [r for r in self.get("/api/needs?project=alpha")["answered"] if r["key"] == "task:api"]
        self.assertEqual(sent[0]["images"], 2)
        # An attached image stays with its answer.
        resp, data = self.request("DELETE", "/api/images/alpha/" + a["id"])
        self.assertEqual(resp.status, 409, data)
        # Undo: back as drafts of the reopened question, in their order.
        resp, data = self.request("POST", "/api/needs/alpha/undo", body={"key": "task:api"})
        self.assertEqual(resp.status, 200, data)
        undo = json.loads(data)
        self.assertEqual([(i["id"], i["state"], i["key"]) for i in undo["images"]],
                         [(b["id"], "draft", "task:api"), (a["id"], "draft", "task:api")])
        self.assertEqual(set(undo["images"][0]), {"id", "url", "type", "width", "height", "bytes",
                                                   "missing", "state", "key"})
        self.assertEqual([i["id"] for i in self.drafts("task:api")], [b["id"], a["id"]])
        ev = [e for e in db.list_events(conn, "alpha", limit=50) if e["kind"] == "task_answer_undo"][-1]
        self.assertEqual(ev["data"]["images"], 2)
        # A draft again: Remove works, and the answer can go without it.
        resp, _ = self.request("DELETE", "/api/images/alpha/" + a["id"])
        self.assertEqual(resp.status, 200)
        out = self.answer("task:api", "Yes, close it", [b["id"]])
        self.assertEqual(out["answer"]["images"], 1)

    def test_no_images_is_as_before(self):
        out = self.answer("task:api", "Yes, close it")
        self.assertEqual(out["answer"]["images"], 0)
        resp, data = self.request("POST", "/api/needs/alpha/undo", body={"key": "task:api"})
        self.assertEqual(json.loads(data)["images"], [])
        sent = self.answer("task:api", "Yes, close it", [])
        self.assertEqual(sent["answer"]["images"], 0)

    def refused(self, key, choice, ids, status=400, project="alpha"):
        out = self.answer(key, choice, ids, status=status, project=project)
        return out["error"]

    def test_another_keys_draft_is_refused_and_nothing_is_answered(self):
        mine = self.upload(fx.png(1, 1))["image"]
        theirs = self.upload(fx.png(2, 1), key="task:ui")["image"]
        self.assertEqual(self.refused("task:api", "Yes, close it", [mine["id"], theirs["id"]]),
                         images.NOT_A_DRAFT)
        conn = db.connect()
        self.addCleanup(conn.close)
        self.assertEqual(db.get_task(conn, "alpha", "api")["status"], "review")
        self.assertEqual([e for e in db.list_events(conn, "alpha", limit=50) if e["kind"] == "task_answer"], [])
        self.assertEqual([i["id"] for i in self.drafts("task:api")], [mine["id"]])
        self.assertEqual([i["id"] for i in self.drafts("task:ui")], [theirs["id"]])

    def test_an_id_from_another_project_is_refused(self):
        other = self.upload(fx.png(3, 3), key="task:docs", project="beta")["image"]
        self.assertEqual(self.refused("task:api", "Yes, close it", [other["id"]]), images.NOT_A_DRAFT)
        self.assertEqual([i["id"] for i in self.drafts("task:docs", "beta")], [other["id"]])

    def test_malformed_unknown_twice_and_too_many(self):
        a = self.upload(fx.png(1, 1))["image"]
        for ids in (["nope"], ["0" * 32], [a["id"], a["id"]]):
            with self.subTest(ids=ids):
                self.assertEqual(self.refused("task:api", "Yes, close it", ids), images.NOT_A_DRAFT)
        self.assertEqual(self.refused("task:api", "Yes, close it", [a["id"]] * 7), images.TOO_MANY)
        for bad in ("x", {"id": a["id"]}, [1]):
            with self.subTest(bad=bad):
                self.assertEqual(self.refused("task:api", "Yes, close it", bad),
                                 "images must be a list of image ids")

    def test_keep_it_takes_no_images(self):
        a = self.upload(fx.png(1, 1), key="task:docs", project="beta")["image"]
        self.assertEqual(self.refused("task:docs", "Keep it", [a["id"]], project="beta"),
                         "“Keep it” sends nothing, so it takes no images: remove them or pick another answer.")
        self.assertEqual([i["id"] for i in self.drafts("task:docs", "beta")], [a["id"]])
        out = self.answer("task:docs", "Keep it", project="beta")
        self.assertEqual(out["answer"]["images"], 0)

    def test_an_upload_for_the_answer_is_octet_stream(self):
        # The board's upload and the answer route agree on the key.
        resp, data = self.request("POST", "/api/images/alpha?key=task:api", body=fx.png(5, 5), headers=OCTET)
        self.assertEqual(resp.status, 201, data)
        out = self.answer("task:api", "Yes, close it", [json.loads(data)["image"]["id"]])
        self.assertEqual(out["answer"]["images"], 1)


# A squad round's and a request's answer take images too: their tests are
# tests/test_shots_on_squad_and_request_answers.py.


# ------------------------------------------------------------ Chrome

from tests.test_board_leftovers_3 import BROWSER  # noqa: E402
from tests.test_board_leftovers_4 import Browser  # noqa: E402

P = "demo"


def seed(conn):
    """A review ("Merge this?") and a task that's yours, in the active
    sprint; the demo's own needs-you tasks are closed."""
    S = db.active_sprint(conn, P)["name"]
    for t in db.list_tasks(conn, P):
        if db.needs_you(t):
            db.update_task(conn, P, t["slug"], status="done")
    db.add_task(conn, P, "n-rev", "Merge the nav", sprint=S, priority="P0")
    db.update_task(conn, P, "n-rev", status="review", owner="you", branch="pm/n-rev")
    db.add_task(conn, P, "n-mine", "Renew the domain", sprint=S, priority="P2", owner="you")


def ids_js(form):
    return "[...document.querySelectorAll(%s)].map(n => n.dataset.id || '')" % json.dumps(form + " .img-tile")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class NeedsImagesInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from unittest import mock
        cls.b = b = Browser(cls, n_tasks=6, prepare=seed)
        # The served database's folder is the pm home: its images go there.
        env = mock.patch.dict(os.environ, {"PM_HOME": os.path.dirname(os.path.realpath(str(b.db_path)))})
        env.start()
        cls.addClassCleanup(env.stop)
        cls.files = {}
        for name, data in (("a.png", fx.png(320, 200, (47, 107, 79))), ("b.png", fx.png(200, 300, (31, 95, 191))),
                           ("c.png", fx.png(640, 360, (180, 53, 42))), ("d.png", fx.png(300, 300, (122, 63, 176))),
                           ("e.png", fx.png(240, 160, (143, 93, 18))), ("bad.svg", fx.SVG_BOM)):
            path = os.path.join(b.tmp, name)
            with open(path, "wb") as f:
                f.write(data)
            cls.files[name] = path
        b.cdp.call("Emulation.setFocusEmulationEnabled", enabled=True)
        b.cdp.call("Browser.grantPermissions", origin=b.url.rstrip("/"),
                   permissions=["clipboardReadWrite", "clipboardSanitizedWrite"])

    def conn(self):
        c = db.connect(self.b.db_path)
        self.addCleanup(c.close)
        return c

    def load(self, w, mode, touch=False):
        b = self.b
        b.size(w, 900, touch=touch)
        b.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": mode}])
        b.open("/?project=" + P)
        b.wait("document.querySelectorAll('#needs-list .needs-q').length >= 1", 10)
        return b

    def no_overflow(self, what):
        self.assertFalse(self.b.js("document.documentElement.scrollWidth > innerWidth"), "overflow: " + what)

    def form(self, slug):
        return '#needs-list li.is-open form[data-key="task:%s"]' % slug

    def open_row(self, slug):
        b = self.b
        # [data-key]: its question is here (before that, the row opens the task).
        sel = '.needs-row[data-id="%s--%s"][data-key]' % (P, slug)
        # The row can be drawn again as the poll catches up (after an
        # Undo, the task's own refetch): press Enter on the row as it is.
        for _ in range(5):
            b.wait("!!document.querySelector(%s)" % json.dumps(sel), 10)
            b.js("document.querySelector(%s).focus(), 1" % json.dumps(sel))
            b.key("Enter")
            try:
                b.wait("!!document.querySelector(%s)" % json.dumps(self.form(slug)), 2)
                return
            except AssertionError:
                continue
        self.fail("the question of %s didn't open: %s" % (slug, b.js(
            "JSON.stringify([document.activeElement.outerHTML.slice(0, 200), [...document.querySelectorAll("
            "'#needs-list > li')].map(li => li.className + ' ' + li.innerText.slice(0, 80)),"
            " !!document.querySelector('dialog[open]')])")))

    def click(self, sel):
        self.b.js("document.querySelector(%s).scrollIntoView({block: 'center'}), 1" % json.dumps(sel))
        self.b.click(*self.b.center(sel))

    def ready(self, form, n):
        self.b.wait("document.querySelectorAll(%s).length === %d && !document.querySelector(%s)"
                    % (json.dumps(form + ' .img-tile[data-state="ready"]'), n,
                       json.dumps(form + ' .img-tile[data-state="uploading"]')), 10)

    def shot(self, name):
        self.b.shot("needs-images-" + name)

    def paste(self, path, form):
        """A real paste: the PNG on the clipboard, then Cmd+V in the form."""
        b = self.b
        with open(path, "rb") as f:
            data = list(f.read())
        b.js("navigator.clipboard.write([new ClipboardItem({'image/png': new Blob([new Uint8Array(%s)],"
             " {type: 'image/png'})})]).then(() => 1)" % json.dumps(data))
        for t in ("keyDown", "keyUp"):
            b.cdp.call("Input.dispatchKeyEvent", type=t, key="v", code="KeyV", windowsVirtualKeyCode=86,
                       modifiers=4, commands=["paste"] if t == "keyDown" else [])

    def drop(self, path, form):
        """A real drag of a file from outside the page onto the form."""
        b = self.b
        b.js("document.querySelector(%s).scrollIntoView({block: 'center'}), 1" % json.dumps(form))
        x, y = b.center(form)
        data = {"items": [], "files": [path], "dragOperationsMask": 1}
        for t in ("dragEnter", "dragOver"):
            b.cdp.call("Input.dispatchDragEvent", type=t, x=x, y=y, data=data)
        self.assertEqual(b.js("document.querySelector(%s).classList.contains('img-dropping')" % json.dumps(form)),
                         True)
        b.cdp.call("Input.dispatchDragEvent", type="drop", x=x, y=y, data=data)

    def choose(self, path, form, hold=False):
        """"Add image" by keyboard, then the file (or the list of files) in
        the chooser it opens. hold: the upload waits (Fetch) until release() is called."""
        b = self.b
        b.cdp.call("Page.setInterceptFileChooserDialog", enabled=True)
        b.js("document.querySelector(%s).focus(), 1" % json.dumps(form + " .img-add"))
        ev = b.call_until("Input.dispatchKeyEvent", "Page.fileChooserOpened", type="keyDown", key="Enter",
                          code="Enter", windowsVirtualKeyCode=13, text="\r")
        b.cdp.call("Input.dispatchKeyEvent", type="keyUp", key="Enter", code="Enter", windowsVirtualKeyCode=13)
        self.assertIsNotNone(ev, "no file chooser opened")
        self.assertTrue(ev.get("mode") in ("selectMultiple", None), ev)
        paths = path if isinstance(path, list) else [path]
        if hold:
            b.cdp.call("Fetch.enable", patterns=[{"urlPattern": "*/api/images/%s?key=*" % P,
                                                  "requestStage": "Request"}])
            paused = b.call_until("DOM.setFileInputFiles", "Fetch.requestPaused", files=paths,
                                  backendNodeId=ev["backendNodeId"])
            self.assertIsNotNone(paused, "the upload never started")
            return paused["requestId"]
        b.cdp.call("DOM.setFileInputFiles", files=paths, backendNodeId=ev["backendNodeId"])
        b.cdp.call("Page.setInterceptFileChooserDialog", enabled=False)
        return None

    def release(self, request_id):
        self.b.cdp.call("Fetch.continueRequest", requestId=request_id)
        self.b.cdp.call("Fetch.disable")
        self.b.cdp.call("Page.setInterceptFileChooserDialog", enabled=False)

    def poll(self, n):
        """A poll that re-renders the strip: a task added elsewhere."""
        c = self.conn()
        title = "Arrived during the answer %d" % n
        db.add_task(c, P, "n-new-%d" % n, title, priority="P2", sprint=db.active_sprint(c, P)["name"])
        self.b.wait("document.getElementById('board').innerText.indexOf(%s) >= 0" % json.dumps(title), 15)

    def test_1_paste_drop_choose_polls_reload_send_undo(self):
        b = self.load(1440, "light")
        form = self.form("n-rev")
        self.click('.needs-row[data-id="%s--n-rev"] ~ .needs-line .needs-choice:nth-child(2)' % P)  # Send it back
        b.wait("document.activeElement.classList.contains('ask-other')")
        b.cdp.call("Input.insertText", text="The header overlaps the list")
        self.assertIn("Images aren't checked for secrets: crop out keys, passwords and personal details "
                      "before you add one.", b.js("document.querySelector(%s).innerText" % json.dumps(form)))
        # Paste, in the words box: the image, and no words pasted.
        self.paste(self.files["a.png"], form)
        self.ready(form, 1)
        self.assertEqual(b.js("document.activeElement.value"), "The header overlaps the list")
        # Drop.
        self.drop(self.files["b.png"], form)
        self.ready(form, 2)
        self.assertFalse(b.js("document.querySelector(%s).classList.contains('img-dropping')" % json.dumps(form)))
        # Choose, held: Send waits while it is being added.
        rid = self.choose(self.files["c.png"], form, hold=True)
        up = form + ' .img-tile[data-state="uploading"] img'
        b.wait("!!document.querySelector(%s)" % json.dumps(up))
        self.assertEqual(b.js("document.querySelector(%s).closest('.img-tile').innerText.trim()" % json.dumps(up)),
                         "Adding…")
        go = form + " .needs-send"
        self.assertEqual(b.js("[document.querySelector(%s).textContent, document.querySelector(%s).disabled]"
                              % (json.dumps(go), json.dumps(go))), ["Adding images…", True])
        self.shot("1440-light-adding")
        self.release(rid)
        self.ready(form, 3)
        self.assertEqual(b.js("[document.querySelector(%s).textContent, document.querySelector(%s).disabled]"
                              % (json.dumps(go), json.dumps(go))), ["Send answer", False])
        self.assertEqual(b.js("[...document.querySelectorAll(%s)].map(n => n.alt)" % json.dumps(form + " .img-box img")),
                         ["Image 1 of 3: PNG, 320 by 200", "Image 2 of 3: PNG, 200 by 300",
                          "Image 3 of 3: PNG, 640 by 360"])
        self.assertEqual(b.js("document.querySelector(%s).getAttribute('aria-label')" % json.dumps(form + " .img-list")),
                         "Images in your answer")
        self.assertFalse(b.js("[...document.querySelectorAll(%s)].some(n => n.src.startsWith('data:') ||"
                              " n.src.startsWith('blob:'))" % json.dumps(form + " .img-box img")))
        ids = b.js(ids_js(form))
        self.assertEqual([i["id"] for i in images.drafts(self.conn(), P, "task:n-rev")], ids)
        # A refusal, in place, in the server's words; Remove takes it away.
        self.drop(self.files["bad.svg"], form)
        b.wait("!!document.querySelector(%s)" % json.dumps(form + ' .img-tile[data-state="failed"]'))
        self.assertEqual(b.js("document.querySelector(%s).textContent" % json.dumps(form + ' .img-tile[data-state="failed"] .img-error')),
                         "This file is an SVG image, and SVG isn't accepted because it can carry scripts. "
                         "Export it as PNG and add that.")
        self.no_overflow("refused at 1440")
        self.shot("1440-light-refused")
        self.click(form + ' .img-tile[data-state="failed"] .img-remove')
        b.wait("!document.querySelector(%s)" % json.dumps(form + ' .img-tile[data-state="failed"]'))
        # Three polls: the words, the choice and the images stay.
        for n in range(3):
            self.poll(n + 1)
            self.assertEqual(b.js("document.querySelector(%s).value" % json.dumps(form + " .needs-opt-text:not([hidden]) input")),
                             "The header overlaps the list")
            self.assertEqual(b.js("document.querySelector(%s).value" % json.dumps(form + " input[name]:checked")),
                             "Send it back")
            self.assertEqual(b.js(ids_js(form)), ids)
        # A reload: the drafts come back from the server, the words and
        # the choice from the tab's session.
        self.load(1440, "light")
        self.open_row("n-rev")
        self.ready(form, 3)
        self.assertEqual(b.js(ids_js(form)), ids)
        self.assertEqual(b.js("document.querySelector(%s).value" % json.dumps(form + " input[name]:checked")),
                         "Send it back")
        self.assertEqual(b.js("document.querySelector(%s).value" % json.dumps(form + " .needs-opt-text:not([hidden]) input")),
                         "The header overlaps the list")
        # Remove the second by keyboard: focus goes to the next Remove.
        b.js("document.querySelectorAll(%s)[1].focus(), 1" % json.dumps(form + " .img-remove"))
        b.key("Enter")
        self.ready(form, 2)
        self.assertEqual(b.js("document.activeElement.getAttribute('aria-label')"), "Remove image 2")
        self.assertEqual(b.js("document.activeElement.closest('.img-tile').dataset.id"), ids[2])
        # The last one's Remove: focus goes to the one before it.
        self.assertEqual(b.js(ids_js(form)), [ids[0], ids[2]])
        self.shot("1440-light-two")
        # Send: the receipt says how many went.
        self.click(form + " .needs-send")
        b.wait("!document.querySelector(%s)" % json.dumps('.needs-row[data-id="%s--n-rev"]' % P), 8)
        b.wait("document.querySelector('.needs-sent') && document.querySelector('.needs-sent').innerText"
               ".indexOf('Sent to the PM: Send it back: The header overlaps the list (2 images) on Merge the nav.') >= 0", 5)
        self.shot("1440-light-sent")
        c = self.conn()
        sent = [r for r in na.items(c, P)["answered"] if r["key"] == "task:n-rev"][0]
        self.assertEqual(sent["images"], 2)
        self.assertEqual(images.drafts(c, P, "task:n-rev"), [])
        # Undo: the question is back with its two drafts.
        self.click('.needs-sent-row[data-key="task:n-rev"] .needs-undo')
        self.open_row("n-rev")
        self.ready(form, 2)
        self.assertEqual(b.js(ids_js(form)), [ids[0], ids[2]])
        self.assertEqual([i["id"] for i in images.drafts(self.conn(), P, "task:n-rev")], [ids[0], ids[2]])
        self.shot("1440-light-undone")

    def test_2_widths_and_themes(self):
        c = self.conn()
        have = images.drafts(c, P, "task:n-mine")
        for name in ("d.png", "e.png", "a.png")[len(have):]:
            with open(self.files[name], "rb") as f:
                images.add_draft(c, P, "task:n-mine", f.read())
        form = self.form("n-mine")
        for w in (390, 1024, 1440):
            for mode in ("light", "dark"):
                with self.subTest(w=w, mode=mode):
                    b = self.load(w, mode, touch=w == 390)
                    self.open_row("n-mine")
                    self.ready(form, 3)
                    b.js("document.querySelector(%s).scrollIntoView({block: 'start'}), 1" % json.dumps(form))
                    self.no_overflow("%d %s" % (w, mode))
                    box = b.js("(() => { const f = document.querySelector(%s).getBoundingClientRect();"
                               " return [...document.querySelectorAll(%s)].every(n => { const r ="
                               " n.getBoundingClientRect(); return !n.getClientRects().length ||"
                               " (r.left >= f.left - 1 && r.right <= f.right + 1); }); })()"
                               % (json.dumps(form), json.dumps(form + " .img-drafts *:not([hidden])")))
                    self.assertTrue(box, "a part of the control is outside the form")
                    if w == 390:
                        h = b.js("[...document.querySelectorAll(%s)].map(n => n.getBoundingClientRect().height)"
                                 % json.dumps(form + " .img-remove, " + form + " .img-add"))
                        self.assertTrue(all(x >= 44 for x in h), h)
                        per_row = b.js("new Set([...document.querySelectorAll(%s)].map(n => Math.round("
                                       "n.getBoundingClientRect().top))).size" % json.dumps(form + " .img-tile"))
                        self.assertEqual(per_row, 1)
                    self.shot("%d-%s" % (w, mode))

    def heard_js(self):
        """Collect what announce() says (the #announcer region) from now on."""
        return ("(() => { window.__heard = []; const a = document.getElementById('announcer');"
                " new MutationObserver(() => { if (a.textContent) __heard.push(a.textContent); })"
                ".observe(a, {childList: true, characterData: true, subtree: true}); return 1; })()")

    def msg(self, form):
        return self.b.js("(() => { const m = document.querySelector(%s); return m.hidden ? null : m.textContent; })()"
                         % json.dumps(form + " .img-msg"))

    def test_3_a_batch_past_six_then_keep_it(self):
        """Seven PNGs and an SVG at once: six go in and one message says
        what happened to the other two (the SVG too); a later refusal of
        Send ("Keep it" with images) replaces it, a paste at the limit
        replaces that, and a remove takes the message away."""
        c = self.conn()
        if not db.get_task(c, P, "n-lim"):
            db.add_task(c, P, "n-lim", "Pick the hosting plan", sprint=db.active_sprint(c, P)["name"],
                        priority="P2", owner="you")
        pngs = []
        for i in range(8):
            path = os.path.join(self.b.tmp, "lim%d.png" % i)
            with open(path, "wb") as f:
                f.write(fx.png(120 + 10 * i, 90, (20 + 25 * i, 90, 140)))
            pngs.append(path)
        batch = pngs[:7] + [self.files["bad.svg"]]
        words = ("An answer can carry at most 6 images, so 2 of the 8 files weren't added: remove one to add "
                 "another. Of those, 1 is an SVG image, and SVG isn't accepted because it can carry scripts: "
                 "export it as PNG.")
        form = self.form("n-lim")
        for w, mode in ((1440, "light"), (390, "dark")):
            with self.subTest(w=w, mode=mode):
                c = self.conn()
                for img in images.drafts(c, P, "task:n-lim"):
                    images.remove_draft(c, P, img["id"])
                b = self.load(w, mode, touch=w == 390)
                self.open_row("n-lim")
                b.js(self.heard_js())
                self.choose(batch, form)
                self.ready(form, 6)
                b.wait("(window.__heard || []).indexOf(%s) >= 0" % json.dumps(words), 10)
                self.assertEqual(self.msg(form), words)
                self.assertFalse(b.js("!!document.querySelector(%s)"
                                      % json.dumps(form + ' .img-tile[data-state="failed"]')))
                self.no_overflow("limit at %d" % w)
                b.js("document.querySelector(%s).scrollIntoView({block: 'center'}), 1" % json.dumps(form + " .img-msg"))
                self.shot("%d-%s-limit" % (w, mode))
                # "Keep it" with images, sent by keyboard: its refusal, alone.
                b.js("document.querySelector(%s).focus(), 1" % json.dumps(form + ' input[value="Keep it"]'))
                for t in ("keyDown", "keyUp"):
                    b.cdp.call("Input.dispatchKeyEvent", type=t, key=" ", code="Space", windowsVirtualKeyCode=32,
                               **({"text": " "} if t == "keyDown" else {}))
                self.assertTrue(b.js("document.querySelector(%s).checked" % json.dumps(form + ' input[value="Keep it"]')))
                b.js("document.querySelector(%s).focus(), 1" % json.dumps(form + " .needs-send"))
                b.key("Enter")
                err = form + " > .field-error"
                b.wait("!document.querySelector(%s).hidden" % json.dumps(err), 5)
                self.assertEqual(b.js("document.querySelector(%s).textContent" % json.dumps(err)), na.KEEP_NO_IMAGES)
                self.assertIsNone(self.msg(form))
                self.shot("%d-%s-keep-it" % (w, mode))
                # A paste at the limit: the limit's words, alone.
                b.js("document.querySelector(%s).focus(), 1" % json.dumps(form + " .needs-send"))
                self.paste(pngs[7], form)
                b.wait("(() => { const m = document.querySelector(%s); return !m.hidden && m.textContent === %s; })()"
                       % (json.dumps(form + " .img-msg"), json.dumps(images.TOO_MANY)), 5)
                self.assertTrue(b.js("document.querySelector(%s).hidden" % json.dumps(err)))
                b.wait("__heard[__heard.length - 1] === %s" % json.dumps(images.TOO_MANY), 5)
                # A remove: no message.
                b.js("document.querySelector(%s).focus(), 1" % json.dumps(form + " .img-remove"))
                b.key("Enter")
                self.ready(form, 5)
                self.assertIsNone(self.msg(form))

    def test_4_the_words_for_files_left_out(self):
        """limitWords, every shape of a batch stopped at six."""
        b = self.load(1440, "light")
        cases = [
            ({"total": 1, "left": 1, "wrong": 0, "svg": 0}, True, images.TOO_MANY),
            ({"total": 1, "left": 1, "wrong": 1, "svg": 0}, True, images.TOO_MANY + " That file isn't a PNG, "
             "JPEG, WebP or GIF image, so it can't be added at all."),
            ({"total": 3, "left": 3, "wrong": 0, "svg": 0}, True, "An answer can carry at most 6 images, so the "
             "3 files weren't added: remove one to add another."),
            ({"total": 7, "left": 1, "wrong": 0, "svg": 0}, True, "An answer can carry at most 6 images, so 1 of "
             "the 7 files wasn't added: remove one to add another."),
            ({"total": 9, "left": 3, "wrong": 2, "svg": 2}, True, "An answer can carry at most 6 images, so 3 of "
             "the 9 files weren't added: remove one to add another. Of those, 2 are SVG images, and SVG isn't "
             "accepted because it can carry scripts: export them as PNG."),
            ({"total": 9, "left": 3, "wrong": 2, "svg": 1}, True, "An answer can carry at most 6 images, so 3 of "
             "the 9 files weren't added: remove one to add another. Of those, 2 aren't PNG, JPEG, WebP or GIF "
             "images, so they can't be added at all."),
            # One of the six was refused after: "remove one" no longer applies.
            ({"total": 8, "left": 2, "wrong": 0, "svg": 0}, False, "An answer can carry at most 6 images, so 2 of "
             "the 8 files weren't added."),
        ]
        got = b.js("import('/needs-images-data.js').then(m => %s.map(c => m.limitWords(c[0], c[1])))"
                   % json.dumps([[a, f] for a, f, _ in cases]))
        self.assertEqual(got, [want for _, _, want in cases])


if __name__ == "__main__":
    unittest.main()
