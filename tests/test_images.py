"""The image store (pmtool/images.py; docs/spikes/needs-you-images.md,
sections 2 and 3): what is accepted by content alone, the limits and
their words, the files and rows, the sweep, ``pm gc``'s line, ``pm image
list|prune``, a dropped task, a project rename, ``pm home migrate`` and
the migration that adds the table. The routes are in
tests/test_images_routes.py."""

import json
import os
import sqlite3
import stat
import tempfile
import time
import unittest
from unittest import mock

from pmtool import (db, images, plugin_trust, project_rename,
                    requests_store, secret_columns, squad_messages, squads,
                    text_mask)
from tests import image_fixtures as fx
from tests.test_cli import CLITestCase

NO_AGENT = {k: "" for k in plugin_trust.AGENT_ENVS}
P = "demo"


def age(path, seconds):
    """Make ``path`` look ``seconds`` old."""
    t = time.time() - seconds
    os.utime(path, (t, t))


# ---------------------------------------------------------------- check

class CheckTypes(unittest.TestCase):
    def test_each_type_and_its_size(self):
        cases = [
            (fx.png(3, 2), ("png", 3, 2)),
            (fx.png_header(1440, 900), ("png", 1440, 900)),
            (fx.gif(5, 4), ("gif", 5, 4)),
            (fx.gif().replace(b"GIF89a", b"GIF87a", 1), ("gif", 1, 1)),
            (fx.WEBP_1X1, ("webp", 1, 1)),
            (fx.webp_vp8x(300, 200), ("webp", 300, 200)),
            (fx.webp_vp8l(640, 16384), ("webp", 640, 16384)),
            (fx.webp_vp8(640, 480), ("webp", 640, 480)),
            (fx.jpeg(1440, 900), ("jpeg", 1440, 900)),
            (fx.jpeg(800, 600, sof=0xC2), ("jpeg", 800, 600)),
            # Fill bytes and a restart marker before the frame.
            (fx.jpeg(10, 20, before=b"\xff\xff\xff\xd0"), ("jpeg", 10, 20)),
        ]
        for data, want in cases:
            with self.subTest(want=want):
                self.assertEqual(images.check(data), want)

    def test_svg_is_refused_by_name(self):
        words = ("NAME is an SVG image, and SVG isn't accepted because it "
                 "can carry scripts. Export it as PNG and add that.")
        for data in (fx.SVG, fx.SVG_BOM, fx.SVG_XML,
                     b"\xff\xfe" + " <svg>".encode("utf-16-le")):
            with self.subTest(data=data[:12]):
                with self.assertRaises(images.Refused) as cm:
                    images.check(data, "shot.svg")
                self.assertEqual(str(cm.exception),
                                 words.replace("NAME", "shot.svg"))
                self.assertEqual(cm.exception.status, 400)
        # On the board the name is "This file".
        with self.assertRaises(images.Refused) as cm:
            images.check(fx.SVG_BOM)
        self.assertEqual(str(cm.exception), words.replace("NAME",
                                                          "This file"))

    def test_other_files_are_refused_whatever_their_name(self):
        words = ("shot.png isn't a PNG, JPEG, WebP or GIF image (pm looks at "
                 "what is in the file, not its name), so it wasn't added.")
        for data in (fx.HTML, fx.HEIC, fx.TIFF, fx.BMP, fx.PDF,
                     b"RIFF\x10\x00\x00\x00WAVEfmt ", b"<?xml version='1.0'?>"
                     b"<html/>", b"\x00" * 64, b"x"):
            with self.subTest(data=data[:12]):
                with self.assertRaises(images.Refused) as cm:
                    images.check(data, "shot.png")
                self.assertEqual(str(cm.exception), words)

    def test_cut_short_or_damaged(self):
        cases = [
            ("PNG", fx.png(1, 1)[:20]),
            ("PNG", fx.PNG_SIG + b"\x00\x00\x00\x0dIHDX" + b"\x00" * 13),
            ("PNG", fx.png_header(0, 10)),
            ("GIF", b"GIF89a\x01\x00"),
            ("GIF", fx.gif(0, 1)),
            ("WebP", fx.webp_vp8x(10, 10)[:26]),
            ("WebP", b"RIFF\x00\x00\x00\x00WEBPVP8Z" + b"\x00" * 30),
            ("WebP", fx.webp_vp8(10, 10).replace(b"\x9d\x01\x2a", b"\0\0\0")),
            ("JPEG", b"\xff\xd8\xff"),
            ("JPEG", b"\xff\xd8\xff\xe0\x00\x10JFIF"),
            # Scan data before any frame header, then nothing.
            ("JPEG", b"\xff\xd8\xff\xda\x00\x08" + b"\x00" * 30),
            ("JPEG", b"\xff\xd8\xff\xd9"),
            ("JPEG", fx.jpeg(1, 1)[:-20]),
            ("JPEG", fx.jpeg(0, 10)),
            ("JPEG", b"\xff\xd8\xff\xe0\x00\x01" + b"\x00" * 10),
        ]
        for label, data in cases:
            with self.subTest(label=label, data=data[:16]):
                with self.assertRaises(images.Refused) as cm:
                    images.check(data, "a.img")
                self.assertEqual(
                    str(cm.exception), "a.img looks like a %s image but is "
                    "cut short or damaged, so it wasn't added." % label)

    def test_empty(self):
        with self.assertRaises(images.Refused) as cm:
            images.check(b"")
        self.assertEqual(str(cm.exception), "This file is empty.")
        with self.assertRaises(images.Refused) as cm:
            images.check(b"", "/tmp/x.png")
        self.assertEqual(str(cm.exception), "/tmp/x.png is empty.")


class CheckLimits(unittest.TestCase):
    PIX = ("This file is %d x %d pixels; an image can be at most 16384 "
           "pixels on a side and 40 megapixels.")

    def refused(self, data, name=images.BOARD_NAME):
        with self.assertRaises(images.Refused) as cm:
            images.check(data, name)
        return cm.exception

    def test_constants(self):
        self.assertEqual(images.MAX_BYTES, 8388608)
        self.assertEqual(images.MAX_SIDE, 16384)
        self.assertEqual(images.MAX_PIXELS, 40000000)
        self.assertEqual(images.MAX_COUNT, 6)
        self.assertEqual(images.PROJECT_MAX_BYTES, 536870912)
        self.assertEqual(images.DRAFT_HOURS, 24)

    def test_bytes_at_and_over(self):
        at = fx.png_header(10, 10, pad_to=images.MAX_BYTES)
        self.assertEqual(len(at), images.MAX_BYTES)
        self.assertEqual(images.check(at), ("png", 10, 10))
        e = self.refused(at + b"\x00")
        self.assertEqual(e.status, 413)
        self.assertEqual(str(e), "This file is 8.0 MB; an image can be at "
                         "most 8 MB. Crop it or save it as JPEG, then add "
                         "it again.")
        big = fx.png_header(10, 10, pad_to=int(12.4 * 1048576))
        self.assertEqual(images.too_large("shot.png", len(big)),
                         "shot.png is 12.4 MB; an image can be at most 8 MB."
                         " Crop it or save it as JPEG, then add it again.")

    def test_sides_at_and_over(self):
        for make in (fx.png_header, fx.webp_vp8x, fx.gif):
            with self.subTest(make=make.__name__):
                self.assertEqual(images.check(make(16384, 1))[1:],
                                 (16384, 1))
                self.assertEqual(images.check(make(1, 16384))[1:],
                                 (1, 16384))
                self.assertEqual(str(self.refused(make(16385, 1))),
                                 self.PIX % (16385, 1))
                self.assertEqual(str(self.refused(make(900, 16385))),
                                 self.PIX % (900, 16385))
        self.assertEqual(str(self.refused(fx.png_header(20000, 900),
                                          "shot.png")),
                         "shot.png is 20000 x 900 pixels; an image can be at "
                         "most 16384 pixels on a side and 40 megapixels.")

    def test_pixels_at_and_over(self):
        self.assertEqual(images.check(fx.png_header(10000, 4000))[1:],
                         (10000, 4000))
        self.assertEqual(str(self.refused(fx.png_header(10000, 4001))),
                         self.PIX % (10000, 4001))
        self.assertEqual(str(self.refused(fx.jpeg(8000, 5001))),
                         self.PIX % (8000, 5001))

    def test_decompression_bomb_header(self):
        # The probe's 100000 x 100000 PNG: refused from its header alone.
        bomb = fx.png_header(100000, 100000)
        self.assertLess(len(bomb), 100)
        self.assertEqual(str(self.refused(bomb)),
                         self.PIX % (100000, 100000))

    def test_sizes_in_words(self):
        self.assertEqual(images.fmt_size(412345), "402.7 KB")
        self.assertEqual(images.fmt_size(1048576), "1.0 MB")
        self.assertEqual(images.fmt_size(534573875), "509.8 MB")
        self.assertEqual(images.fmt_size(0), "0.0 KB")


# ---------------------------------------------------------------- store

class StoreCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = os.path.realpath(self._tmp.name)
        p = mock.patch.dict(os.environ, dict(
            NO_AGENT, PM_DB=os.path.join(self.tmp, "pm.db"),
            PM_HOME=self.tmp))
        p.start()
        self.addCleanup(p.stop)
        self.c = db.connect()
        self.addCleanup(self.c.close)
        db.upsert_project(self.c, P)
        db.upsert_project(self.c, "other")
        db.add_task(self.c, P, "rev", "Review me")
        db.update_task(self.c, P, "rev", owner="you", status="review")
        db.add_task(self.c, P, "busy", "Not yours")
        self.folder = os.path.join(self.tmp, "images")

    def files(self):
        try:
            return sorted(os.listdir(self.folder))
        except FileNotFoundError:
            return []

    def refused(self, fn, *a, **kw):
        with self.assertRaises(images.Refused) as cm:
            fn(*a, **kw)
        return cm.exception

    def add(self, data=None, key="task:rev", project=P):
        return images.add_draft(self.c, project, key,
                                data if data is not None else fx.png())


class Store(StoreCase):
    def test_a_draft_is_a_private_file_and_a_row(self):
        data = fx.png(4, 3)
        r = self.add(data)
        self.assertRegex(r["id"], r"^[0-9a-f]{32}$")
        self.assertEqual((r["type"], r["width"], r["height"], r["bytes"]),
                         ("png", 4, 3, len(data)))
        self.assertEqual((r["state"], r["draft_key"], r["author"],
                          r["task_id"], r["owner"]),
                         ("draft", "task:rev", "you", "demo--rev", None))
        path = images.path_of(r)
        self.assertEqual(path, os.path.join(self.folder, r["id"] + ".png"))
        self.assertEqual(self.files(), [r["id"] + ".png"])
        with open(path, "rb") as f:
            self.assertEqual(f.read(), data)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(self.folder).st_mode), 0o700)
        ev = db.list_events(self.c, P, limit=1)[0]
        self.assertEqual((ev["kind"], ev["task_id"]), ("image_add",
                                                       "demo--rev"))
        self.assertEqual(ev["data"], {"id": r["id"], "type": "png",
                                      "bytes": len(data), "key": "task:rev"})
        # The board's shape: a URL, never a path; the agent's: a path.
        b = images.board_shape(r)
        self.assertEqual(b, {"id": r["id"], "url": "/api/images/demo/"
                             + r["id"], "type": "png", "width": 4,
                             "height": 3, "bytes": len(data),
                             "missing": False, "state": "draft",
                             "key": "task:rev"})
        a = images.agent_shape(r)
        self.assertEqual(a["path"], path)
        self.assertNotIn("url", a)
        self.assertIsNone(a["removed"])
        # Each type gets its own extension.
        for data, ext in ((fx.gif(), "gif"), (fx.WEBP_1X1, "webp"),
                          (fx.jpeg(10, 10), "jpg")):
            r = self.add(data)
            self.assertTrue(images.path_of(r).endswith("." + ext))

    def test_the_folder_is_made_private(self):
        os.makedirs(self.folder, 0o755)
        os.chmod(self.folder, 0o755)
        self.add()
        self.assertEqual(stat.S_IMODE(os.stat(self.folder).st_mode), 0o700)

    def test_a_symlinked_folder_is_refused(self):
        elsewhere = os.path.join(self.tmp, "elsewhere")
        os.makedirs(elsewhere)
        os.symlink(elsewhere, self.folder)
        with self.assertRaises(OSError):
            self.add()
        self.assertEqual(os.listdir(elsewhere), [])

    def test_count_duplicates_and_order(self):
        rows = [self.add(fx.png(i + 1, 1)) for i in range(6)]
        self.assertEqual([r["id"] for r in images.drafts(self.c, P,
                                                         "task:rev")],
                         [r["id"] for r in rows])
        self.assertEqual([r["position"] for r in rows], list(range(6)))
        e = self.refused(self.add, fx.png(9, 9))
        self.assertEqual((str(e), e.status), (images.TOO_MANY, 409))
        self.assertEqual(str(e), "An answer can carry at most 6 images: "
                         "remove one to add another.")
        images.remove_draft(self.c, P, rows[0]["id"])
        e = self.refused(self.add, fx.png(2, 1))
        self.assertEqual((str(e), e.status),
                         ("This image is already in your answer.", 400))
        self.add(fx.png(9, 9))
        # A refused upload leaves no file behind.
        self.assertEqual(len(self.files()), 6)

    def test_project_limit(self):
        with mock.patch.object(images, "PROJECT_MAX_BYTES", 1000):
            a = fx.png_header(10, 10, pad_to=600)
            self.add(a)
            e = self.refused(self.add, fx.png_header(11, 10, pad_to=401))
            self.assertEqual(e.status, 409)
            self.assertEqual(str(e), "Project demo already holds 0.6 KB of "
                             "images; adding this one would pass 512 MB. "
                             "Remove old ones with pm image prune "
                             "--older-than DAYS, then add it again.")
            self.add(fx.png_header(12, 10, pad_to=400))  # exactly 1000
        self.assertEqual(images.project_bytes(self.c, P), 1000)
        self.assertEqual(len(self.files()), 2)

    def test_keys(self):
        nothing = "nothing waits on you as %s in demo"
        for key in ("task:nope", "task:busy", "squad:web", "request:999",
                    "request:abc", "bogus", "task:", "task:a b", "",
                    "task:" + "x" * 300):
            with self.subTest(key=key):
                e = self.refused(self.add, key=key)
                self.assertEqual(e.status, 404)
                self.assertEqual(str(e), nothing % key[:160])
        e = self.refused(self.add, key="setup:web")
        self.assertEqual((str(e), e.status), ("Nothing to attach to: this "
                         "item is done in a terminal, not answered.", 400))
        e = self.refused(self.add, project="nope")
        self.assertEqual(e.status, 404)
        self.assertEqual(self.files(), [])
        # A blocked task waits on you too.
        db.update_task(self.c, P, "busy", status="blocked", owner="worker")
        self.assertEqual(self.add(key="task:busy")["task_id"], "demo--busy")

    def test_squad_and_request_keys(self):
        squads.add_squad(self.c, P, "web", goal="the web")
        e = self.refused(self.add, key="squad:web")  # no open round
        self.assertEqual(e.status, 404)
        squad_messages.ask(self.c, P, "web", {"questions": [{
            "header": "Layout", "question": "Rows or cards?",
            "options": [{"label": "Rows"}, {"label": "Cards"}]}]})
        r = self.add(key="squad:web")
        self.assertIsNone(r["task_id"])
        req = requests_store.add_request(self.c, P, "Please help")
        key = "request:%d" % req["id"]
        self.assertEqual(self.refused(self.add, key=key).status, 404)
        requests_store.update_request(self.c, P, req["id"], status="working")
        self.assertEqual(self.add(fx.gif(), key=key)["draft_key"], key)

    def test_attach_undo_and_remove(self):
        a, b, c = (self.add(fx.png(i + 1, 2)) for i in range(3))
        ev = db.log_event(self.c, P, "task_answer", "demo--rev", {})
        e = self.refused(images.attach_drafts, self.c, P, "task:rev",
                         [b["id"], "f" * 32], "task_answer", event_id=ev)
        self.assertEqual(str(e), "An image in this answer isn't one of its "
                         "drafts any more: add it again.")
        self.assertEqual(self.refused(images.attach_drafts, self.c, P,
                                      "task:other", [a["id"]], "task_answer",
                                      event_id=ev).status, 400)
        self.assertEqual(str(self.refused(
            images.attach_drafts, self.c, P, "task:rev", [a["id"], a["id"]],
            "task_answer", event_id=ev)), images.NOT_A_DRAFT)
        rows = images.attach_drafts(self.c, P, "task:rev", [c["id"],
                                                            a["id"]],
                                    "task_answer", event_id=ev)
        self.assertEqual([(r["id"], r["position"], r["state"], r["owner"],
                           r["draft_key"], r["event_id"]) for r in rows],
                         [(c["id"], 0, "attached", "task_answer", None, ev),
                          (a["id"], 1, "attached", "task_answer", None, ev)])
        self.assertTrue(all(r["attached"] for r in rows))
        self.assertEqual([r["id"] for r in images.of_event(self.c, ev)],
                         [c["id"], a["id"]])
        self.assertEqual([r["id"] for r in images.drafts(self.c, P,
                                                         "task:rev")],
                         [b["id"]])
        # An attached image stays: never removed as a draft.
        e = self.refused(images.remove_draft, self.c, P, a["id"])
        self.assertEqual((str(e), e.status), ("This image was sent with an "
                         "answer and stays with it.", 409))
        self.assertTrue(os.path.exists(images.path_of(a)))
        # Undo: back to drafts of the item, in their order.
        back = images.to_drafts(self.c, P, ev, "task:rev")
        self.assertEqual([(r["id"], r["state"], r["draft_key"], r["owner"],
                           r["event_id"], r["attached"]) for r in back],
                         [(c["id"], "draft", "task:rev", None, None, None),
                          (a["id"], "draft", "task:rev", None, None, None)])
        images.remove_draft(self.c, P, a["id"])
        self.assertFalse(os.path.exists(images.path_of(a)))
        self.assertIsNone(images.get(self.c, P, a["id"]))
        ev = db.list_events(self.c, P, limit=1)[0]
        self.assertEqual((ev["kind"], ev["data"]),
                         ("image_remove", {"id": a["id"], "key": "task:rev"}))
        self.assertEqual(self.refused(images.remove_draft, self.c, P,
                                      "0" * 32).status, 404)
        self.assertEqual(self.refused(images.remove_draft, self.c, "other",
                                      b["id"]).status, 404)

    def test_question_images_from_a_file(self):
        info = images.write_file(fx.jpeg(20, 10), "/tmp/shot.jpg")
        self.assertEqual(self.files(), [info["id"] + ".jpg"])
        ev = db.log_event(self.c, P, "task_ask", "demo--rev", {})
        r = images.add_attached(self.c, P, info, "pm", "task_ask",
                                position=0, task_id="demo--rev", event_id=ev)
        self.assertEqual((r["state"], r["owner"], r["author"]),
                         ("attached", "task_ask", "pm"))
        info2 = images.write_file(fx.gif(), "x.gif")
        images.discard(info2)
        self.assertEqual(self.files(), [info["id"] + ".jpg"])
        with self.assertRaises(images.Refused) as cm:
            images.write_file(fx.SVG, "/tmp/shot.svg")
        self.assertTrue(str(cm.exception).startswith("/tmp/shot.svg is an "
                                                     "SVG image"))
        self.assertEqual(self.files(), [info["id"] + ".jpg"])

    def test_missing_and_ids(self):
        r = self.add()
        os.unlink(images.path_of(r))
        self.assertTrue(images.board_shape(r)["missing"])
        self.assertIsNone(images.read_file(r))
        for bad in ("../../pm.db", "A" * 32, "0" * 31, None, 5, "0" * 33):
            self.assertIsNone(images.get(self.c, P, bad))
            self.assertFalse(images.check_id(bad))
        with self.assertRaises(ValueError):
            images.path_of({"id": "../x", "type": "png"})

    def test_a_dropped_task_takes_its_rows_and_the_sweep_its_files(self):
        a, b = self.add(fx.png(1, 1)), self.add(fx.png(2, 2))
        db.delete_task(self.c, P, "rev")
        ev = db.list_events(self.c, P, limit=1)[0]
        self.assertEqual((ev["kind"], ev["data"]["images"]),
                         ("task_delete", 2))
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM images")
                         .fetchone()[0], 0)
        self.assertEqual(len(self.files()), 2)  # files go with the sweep
        self.assertEqual(images.sweep(self.c)["orphans"], 0)  # too young
        for r in (a, b):
            age(images.path_of(r), 11 * 60)
        s = images.sweep(self.c)
        self.assertEqual((s["orphans"], s["removed"]), (2, 2))
        self.assertEqual(self.files(), [])

    def test_cascades(self):
        squads.add_squad(self.c, P, "web", goal="g")
        m = squad_messages.say(self.c, P, "web", "hello")
        info = images.write_file(fx.png(), "x.png")
        images.add_attached(self.c, P, info, "lead", "squad_question",
                            squad_message_id=m["id"])
        req = requests_store.add_request(self.c, P, "help")
        msg = requests_store.add_message(self.c, P, req["id"], "more")
        info2 = images.write_file(fx.gif(), "x.gif")
        images.add_attached(self.c, P, info2, "assistant",
                            "request_question", request_message_id=msg["id"])
        self.assertEqual(len(images.list_images(self.c, P)), 2)
        squads.remove_squad(self.c, P, "web", force=True)
        requests_store.delete_request(self.c, P, req["id"])
        self.assertEqual(images.list_images(self.c, P), [])
        # A project's rows go with it.
        self.add()
        with self.c:
            self.c.execute("PRAGMA foreign_keys = ON")
            for t in ("events", "tasks"):
                self.c.execute("DELETE FROM %s WHERE project = ?" % t, (P,))
            self.c.execute("DELETE FROM projects WHERE name = ?", (P,))
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM images")
                         .fetchone()[0], 0)

    def test_registries(self):
        self.assertIn("images", secret_columns.COLUMNS)
        cols = secret_columns.COLUMNS["images"]
        for c in ("project", "task_id", "draft_key"):
            self.assertEqual(cols[c][0], secret_columns.IDENT, c)
        self.assertEqual({k for k, v in cols.items()
                          if v[0] == secret_columns.TEXT}, set())
        self.assertEqual(project_rename.TABLES["images"]["project"],
                         project_rename.PROJECT)
        self.assertEqual(project_rename.TABLES["images"]["task_id"],
                         project_rename.TASK)
        for fn in ("add_draft", "add_attached", "attach_drafts", "to_drafts",
                   "remove_draft", "sweep", "prune"):
            self.assertEqual(text_mask.WRITERS["pmtool.images." + fn],
                             "no free text")


class Rename(StoreCase):
    def test_a_rename_keeps_every_image_reachable(self):
        d = self.add()
        info = images.write_file(fx.gif(), "x.gif")
        ev = db.log_event(self.c, P, "task_ask", "demo--rev", {})
        q = images.add_attached(self.c, P, info, "pm", "task_ask",
                                task_id="demo--rev", event_id=ev)
        before = self.files()
        out = project_rename.rename(self.c, P, "svc", db_only=True)
        self.assertTrue(out["ok"])
        self.assertEqual(self.files(), before)  # no file moves
        for r in (d, q):
            row = images.get(self.c, "svc", r["id"])
            self.assertEqual((row["project"], row["task_id"]),
                             ("svc", "svc--rev"))
            self.assertEqual(images.path_of(row), images.path_of(r))
            self.assertIsNotNone(images.read_file(row))
            self.assertEqual(images.board_shape(row)["url"],
                             "/api/images/svc/" + r["id"])
        self.assertIsNone(images.get(self.c, P, d["id"]))
        self.assertEqual(images.drafts(self.c, "svc", "task:rev")[0]["id"],
                         d["id"])


# ---------------------------------------------------------------- sweep

class Sweep(StoreCase):
    def test_what_goes_and_what_stays(self):
        old_draft = self.add(fx.png(1, 1))
        new_draft = self.add(fx.png(2, 2))
        attached = images.write_file(fx.gif(), "x.gif")
        ev = db.log_event(self.c, P, "task_ask", "demo--rev", {})
        images.add_attached(self.c, P, attached, "pm", "task_ask",
                            task_id="demo--rev", event_id=ev)
        with self.c:
            old = time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                time.gmtime(time.time() - 25 * 3600))
            self.c.execute("UPDATE images SET created = ? WHERE id IN (?,"
                           " ?)", (old, old_draft["id"], attached["id"]))
        f = self.folder
        orphan = os.path.join(f, "ab" * 16 + ".png")
        young = os.path.join(f, "cd" * 16 + ".webp")
        tmp_old = os.path.join(f, ".tmp-" + "ef" * 16)
        tmp_new = os.path.join(f, ".tmp-" + "01" * 16)
        others = [os.path.join(f, n) for n in (
            "9A" * 16 + ".png", "ab" * 16 + ".svg", "notes.txt",
            "ab" * 15 + ".png", ".tmp-x")]
        for p in [orphan, young, tmp_old, tmp_new] + others:
            with open(p, "wb") as fh:
                fh.write(b"x" * 10)
        os.mkdir(os.path.join(f, "12" * 16 + ".png"))  # a folder: never
        target = os.path.join(self.tmp, "keep.txt")
        with open(target, "w") as fh:
            fh.write("keep")
        link = os.path.join(f, "34" * 16 + ".png")
        os.symlink(target, link)
        for p in [orphan, tmp_old, link, images.path_of(attached),
                  images.path_of(old_draft)] + others:
            age(p, 2 * 3600)
        os.utime(link, (time.time() - 7200,) * 2, follow_symlinks=False)
        age(young, 5 * 60)
        age(tmp_new, 30 * 60)

        dry = images.sweep(self.c, apply=False)
        self.assertEqual((dry["orphans"], dry["drafts"], dry["removed"]),
                         (1, 1, 0))
        self.assertEqual(dry["bytes"], 10 + 10 + old_draft["bytes"])
        self.assertTrue(os.path.exists(orphan))
        self.assertIsNotNone(images.get(self.c, P, old_draft["id"]))

        s = images.sweep(self.c)
        self.assertEqual((s["orphans"], s["drafts"], s["removed"]),
                         (1, 1, 3))
        self.assertFalse(os.path.exists(orphan))
        self.assertFalse(os.path.exists(tmp_old))
        self.assertFalse(os.path.exists(images.path_of(old_draft)))
        self.assertIsNone(images.get(self.c, P, old_draft["id"]))
        # Never: an attached image however old, a young draft or file,
        # another name, a folder, a symlink (or what it points at).
        for p in [young, tmp_new, images.path_of(attached),
                  images.path_of(new_draft), link, target] + others:
            self.assertTrue(os.path.lexists(p), p)
        self.assertIsNotNone(images.get(self.c, P, attached["id"]))
        self.assertTrue(os.path.isdir(os.path.join(f, "12" * 16 + ".png")))

    def test_never_inside_a_transaction_and_no_folder(self):
        self.assertEqual(images.sweep(self.c), {"orphans": 0, "drafts": 0,
                                                "bytes": 0, "removed": 0,
                                                "checked": True})
        with self.assertRaises(RuntimeError):
            with db.write_tx(self.c):
                images.sweep(self.c)

    def test_gc_line(self):
        s = {"orphans": 3, "drafts": 2, "bytes": int(4.2 * 1048576),
             "removed": 0}
        self.assertEqual(images.sweep_line(s), "images: 3 unused files "
                         "(4.2 MB) and 2 drafts older than 24 hours would be "
                         "removed (pm gc --apply)")
        self.assertIsNone(images.sweep_line(dict(s, orphans=0, drafts=0)))
        self.assertEqual(images.sweep_line(dict(s, orphans=1, drafts=1,
                                                bytes=2048, applied=True)),
                         "images: 1 unused file (2.0 KB) and 1 draft older "
                         "than 24 hours removed")


class AnotherDatabase(StoreCase):
    """PM_HOME at home A (its images and their rows in A's database) and
    PM_DB at a database B elsewhere: B's rows can't judge A's files, so
    nothing there is deleted, counted or written."""

    def setUp(self):
        super().setUp()
        info = images.write_file(fx.png(3, 3), "a.png")
        self.attached = images.add_attached(
            self.c, P, info, "pm", "task_ask", task_id="demo--rev")
        self.draft = images.add_draft(self.c, P, "task:rev", fx.gif())
        self.paths = [images.path_of(self.attached),
                      images.path_of(self.draft)]
        for p in self.paths:
            age(p, 2 * 86400)
        self.b_dir = os.path.join(self.tmp, "elsewhere")
        os.makedirs(self.b_dir)
        p = mock.patch.dict(os.environ, {
            "PM_DB": os.path.join(self.b_dir, "b.db"), "PM_HOME": self.tmp})
        p.start()
        self.addCleanup(p.stop)
        self.b = db.connect()
        self.addCleanup(self.b.close)
        db.upsert_project(self.b, P)
        db.add_task(self.b, P, "rev", "Review me")
        db.update_task(self.b, P, "rev", owner="you")

    def test_sweep_through_b_deletes_nothing_in_a(self):
        self.assertTrue(images.home_matches(self.c))
        self.assertFalse(images.home_matches(self.b))
        old = time.strftime("%Y-%m-%dT%H:%M:%SZ",
                            time.gmtime(time.time() - 25 * 3600))
        with self.b:  # an expired draft row of B's own
            self.b.execute(
                "INSERT INTO images (id, project, type, bytes, width, height,"
                " sha256, author, state, draft_key, created) VALUES (?, ?,"
                " 'gif', 1, 1, 1, 's', 'you', 'draft', 'task:rev', ?)",
                (self.draft["id"], P, old))
        s = images.sweep(self.b)
        self.assertEqual((s["orphans"], s["removed"], s["checked"]),
                         (0, 0, False))
        for p in self.paths:
            self.assertTrue(os.path.exists(p), p)
        # B's expired draft row went; A's file of the same id stayed.
        self.assertIsNone(images.get(self.b, P, self.draft["id"]))
        self.assertEqual(images.sweep_line(s), "images: not checked, this "
                         "database is not the one in %s" % self.tmp)
        # Through A, the same files are judged by A's rows: kept.
        self.assertEqual(images.sweep(self.c)["orphans"], 0)

    def test_writes_and_deletes_through_b_are_refused(self):
        before = sorted(os.listdir(self.folder))
        for fn in (lambda: images.add_draft(self.b, P, "task:rev",
                                            fx.png(7, 7)),
                   lambda: images.write_file(fx.png(8, 8), "x.png",
                                             self.b)):
            with self.assertRaises(images.Refused) as cm:
                fn()
            self.assertEqual(cm.exception.status, 409)
            self.assertIn("this database is not the one in %s" % self.tmp,
                          str(cm.exception))
        self.assertEqual(sorted(os.listdir(self.folder)), before)
        self.assertEqual(self.b.execute("SELECT COUNT(*) FROM images")
                         .fetchone()[0], 0)


# ---------------------------------------------------------------- CLI

class ImageCLI(CLITestCase):
    def setUp(self):
        super().setUp()
        p = mock.patch.dict(os.environ, dict(NO_AGENT, PM_HOME=self.tmp))
        p.start()
        self.addCleanup(p.stop)
        c = db.connect()
        self.addCleanup(c.close)
        self.c = c
        db.upsert_project(c, P)
        db.add_task(c, P, "rev", "Review me")
        db.update_task(c, P, "rev", owner="you")
        self.draft = images.add_draft(c, P, "task:rev", fx.png(5, 5))
        ev = db.log_event(c, P, "task_ask", "demo--rev", {})
        self.old = images.add_attached(
            c, P, images.write_file(fx.jpeg(30, 20), "a.jpg"), "pm",
            "task_ask", task_id="demo--rev", event_id=ev)
        self.new = images.add_attached(
            c, P, images.write_file(fx.gif(), "b.gif"), "pm",
            "task_answer", task_id="demo--rev", event_id=ev, position=1)
        with c:
            c.execute("UPDATE images SET created = '2026-01-01T00:00:00Z'"
                      " WHERE id = ?", (self.old["id"],))

    def test_list(self):
        d = self.j("-p", P, "image", "list")
        self.assertEqual(d["project"], P)
        self.assertEqual(d["limit"], 536870912)
        self.assertEqual(d["bytes"], sum(r["bytes"] for r in (
            self.draft, self.old, self.new)))
        self.assertEqual([i["id"] for i in d["images"]][-1], self.old["id"])
        by = {i["id"]: i for i in d["images"]}
        self.assertEqual(by[self.draft["id"]]["where"], "draft for task:rev")
        self.assertEqual(by[self.old["id"]]["where"], "task rev question")
        self.assertEqual(by[self.new["id"]]["where"], "task rev answer")
        self.assertEqual(by[self.old["id"]]["path"],
                         images.path_of(self.old))
        out = self.ok("-p", P, "image", "list")
        self.assertIn("3 images, ", out)
        self.assertIn(images.path_of(self.new), out)
        self.assertIn("task rev question", out)

    def test_prune(self):
        d = self.j("-p", P, "image", "prune", "--older-than", "30")
        self.assertFalse(d["apply"])
        self.assertEqual([i["id"] for i in d["images"]], [self.old["id"]])
        self.assertTrue(os.path.exists(images.path_of(self.old)))
        out = self.ok("-p", P, "image", "prune", "--older-than", "30")
        self.assertIn("1 image (", out)
        self.assertIn("would be removed (pass --apply)", out)
        d = self.j("-p", P, "image", "prune", "--older-than", "30",
                   "--apply")
        self.assertEqual(d["count"], 1)
        self.assertFalse(os.path.exists(images.path_of(self.old)))
        row = images.get(self.c, P, self.old["id"])
        self.assertIsNotNone(row["removed"])  # the row stays
        self.assertTrue(images.agent_shape(row)["missing"])
        ev = db.list_events(self.c, P, limit=1)[0]
        self.assertEqual((ev["kind"], ev["data"]), ("image_prune", {
            "count": 1, "bytes": self.old["bytes"], "older_than": 30}))
        # Drafts are never pruned; the newer one stays.
        self.assertTrue(os.path.exists(images.path_of(self.draft)))
        self.assertTrue(os.path.exists(images.path_of(self.new)))
        self.assertIn("no attached images created more than 30 days ago",
                      self.ok("-p", P, "image", "prune", "--older-than",
                              "30", "--apply"))
        # The bytes no longer count against the project.
        self.assertEqual(images.project_bytes(self.c, P),
                         self.draft["bytes"] + self.new["bytes"])

    def test_prune_is_the_users(self):
        for env in ({"PM_AGENT": "1"}, {"CLAUDECODE": "1"}):
            with self.subTest(env=env), mock.patch.dict(os.environ, env):
                _, err = self.pm_fail("-p", P, "image", "prune",
                                      "--older-than", "0", "--apply")
                self.assertIn("pm image prune deletes the user's images, so "
                              "it is theirs to run", err)
        self.assertTrue(os.path.exists(images.path_of(self.old)))
        # Listing is anyone's.
        with mock.patch.dict(os.environ, {"PM_AGENT": "1"}):
            self.j("-p", P, "image", "list")

    def test_prune_bad_days(self):
        _, err = self.pm_fail("-p", P, "image", "prune", "--older-than",
                              "-1")
        self.assertIn("--older-than takes a number of days", err)


class GcImages(CLITestCase):
    def setUp(self):
        super().setUp()
        p = mock.patch.dict(os.environ, {"PM_HOME": self.tmp})
        p.start()
        self.addCleanup(p.stop)
        self.repo = self.make_repo("demo")
        self.G = ["--repo", self.repo, "-p", P]
        self.ok(*self.G, "project", "set", "--base", "main")
        self.root = os.path.join(self.tmp, "wts")
        os.makedirs(self.root)
        c = db.connect()
        self.addCleanup(c.close)
        self.c = c
        db.add_task(c, P, "rev", "Review me")
        db.update_task(c, P, "rev", owner="you")
        self.draft = images.add_draft(c, P, "task:rev", fx.png(3, 3))
        info = images.write_file(fx.gif(), "x.gif")
        images.add_attached(c, P, info, "pm", "task_ask",
                            task_id="demo--rev")
        self.attached = info
        with c:
            c.execute("UPDATE images SET created = '2026-01-01T00:00:00Z'")
        self.orphan = os.path.join(self.tmp, "images", "ab" * 16 + ".jpg")
        with open(self.orphan, "wb") as f:
            f.write(b"y" * 2048)
        age(self.orphan, 3600)
        age(images.path_of(info), 3600)

    def test_dry_run_then_apply(self):
        out = self.ok(*self.G, "gc", "--root", self.root)
        self.assertIn("images: 1 unused file (%s) and 1 draft older than "
                      "24 hours would be removed (pm gc --apply)"
                      % images.fmt_size(2048 + self.draft["bytes"]), out)
        d = self.j(*self.G, "gc", "--root", self.root)
        self.assertEqual(d["images"], {"orphans": 1, "drafts": 1,
                                       "bytes": 2048 + self.draft["bytes"],
                                       "removed": 0, "checked": True})
        self.assertTrue(os.path.exists(self.orphan))
        d = self.j(*self.G, "gc", "--root", self.root, "--apply")
        self.assertEqual(d["images"]["removed"], 2)
        self.assertFalse(os.path.exists(self.orphan))
        self.assertFalse(os.path.exists(images.path_of(self.draft)))
        self.assertTrue(os.path.exists(images.path_of(self.attached)))
        ev = db.list_events(self.c, P, limit=1)[0]
        self.assertEqual(ev["kind"], "gc")
        self.assertEqual(ev["data"]["images"]["orphans"], 1)
        self.assertEqual(ev["data"]["images"]["drafts"], 1)
        out = self.ok(*self.G, "gc", "--root", self.root)
        self.assertNotIn("images:", out)


# ---------------------------------------------------------------- migration

class Migration(unittest.TestCase):
    def test_v20_database_upgrades(self):
        n = next(i for i, m in enumerate(db.MIGRATIONS)
                 if "CREATE TABLE IF NOT EXISTS images" in
                 (m if isinstance(m, str) else m[0]))
        self.assertLess(n, len(db.MIGRATIONS))  # v21; later ones may follow
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "pm.db")
            with mock.patch.object(db, "MIGRATIONS", db.MIGRATIONS[:n]):
                old = db.connect(path)
                db.upsert_project(old, "legacy", goal="g")
                db.add_task(old, "legacy", "t1", "Task one")
                self.assertEqual(old.execute("PRAGMA user_version")
                                 .fetchone()[0], n)
                old.close()
            conn = db.connect(path)
            try:
                self.assertEqual(conn.execute("PRAGMA user_version")
                                 .fetchone()[0], len(db.MIGRATIONS))
                self.assertEqual(db.get_task(conn, "legacy", "t1")["title"],
                                 "Task one")
                cols = [r[1] for r in conn.execute(
                    "PRAGMA table_info(images)")]
                self.assertEqual(cols, [
                    "id", "project", "type", "bytes", "width", "height",
                    "sha256", "author", "state", "draft_key", "owner",
                    "task_id", "event_id", "squad_message_id",
                    "request_message_id", "position", "created", "attached",
                    "removed"])
                idx = {r[1] for r in conn.execute("PRAGMA index_list(images)")}
                for i in ("idx_images_event", "idx_images_squad_message",
                          "idx_images_request_message", "idx_images_draft",
                          "idx_images_task"):
                    self.assertIn(i, idx)
                # Idempotent: running the step again changes nothing.
                for stmt in db._statements(db.MIGRATIONS[n]):
                    conn.execute(stmt)
                self.assertEqual(db.migrate(conn), len(db.MIGRATIONS))
            finally:
                conn.close()

    def test_fresh_database_and_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = db.connect(os.path.join(tmp, "pm.db"))
            self.addCleanup(conn.close)
            db.upsert_project(conn, "p")
            row = ("a" * 32, "p", "png", 1, 1, 1, "s", "you", "draft",
                   "task:x", None, None, None, None, None, 0, "t")
            sql = ("INSERT INTO images (id, project, type, bytes, width,"
                   " height, sha256, author, state, draft_key, owner,"
                   " task_id, event_id, squad_message_id,"
                   " request_message_id, position, created) VALUES (?, ?,"
                   " ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)")
            with conn:
                conn.execute(sql, row)
            bad = [
                ("b" * 31,) + row[1:],                         # id length
                (row[0][:-1] + "c",) + row[1:2] + ("svg",) + row[3:],
                ("d" * 32,) + row[1:7] + ("someone",) + row[8:],
                ("e" * 32,) + row[1:9] + (None,) + row[10:],   # draft, no key
                ("f" * 32,) + row[1:8] + ("attached", None, None) + row[11:],
                ("0" * 32,) + row[1:10] + ("task_ask",) + row[11:],
                ("1" * 32, "nope") + row[2:],                  # no project
            ]
            for r in bad:
                with self.subTest(row=r[:3]):
                    with self.assertRaises(sqlite3.IntegrityError):
                        with conn:
                            conn.execute(sql, r)


# ---------------------------------------------------------------- home

class HomeMigrateCarriesImages(unittest.TestCase):
    """``pm home migrate`` in a temp home copies ``images/`` as one more
    folder of the home (its files keep their mode); nothing is
    rewritten, as no path is stored."""

    def test_images_folder_is_copied(self):
        from tests.test_home_skillpm import ThreeHomesCase
        from pmtool import home_migrate as hm

        class Case(ThreeHomesCase):
            def runTest(self):
                pass
        case = Case()
        case.setUp()
        try:
            svc_db = case.servicepm_state(app=None)
            svc = os.path.dirname(svc_db)
            conn = db.connect(svc_db)
            db.upsert_project(conn, "pics")
            db.add_task(conn, "pics", "rev", "Review")
            db.update_task(conn, "pics", "rev", owner="you")
            with mock.patch.dict(os.environ, {"PM_DB": svc_db,
                                              "PM_HOME": svc}):
                r = images.add_draft(conn, "pics", "task:rev", fx.png(2, 2))
                src_path = images.path_of(r)
            conn.close()
            self.assertTrue(src_path.startswith(svc + os.sep))
            copy, _ = hm.file_plan(svc)
            self.assertIn({"name": "images", "kind": "folder",
                           "bytes": r["bytes"]}, copy)
            p = case.pm("home", "migrate")
            self.assertIn("Done: pm now uses ~/.skillpm/pm.db.", p.stdout)
            dst = os.path.join(case.new, "images",
                               os.path.basename(src_path))
            with open(dst, "rb") as f, open(src_path, "rb") as g:
                self.assertEqual(f.read(), g.read())
            self.assertEqual(stat.S_IMODE(os.stat(dst).st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(dst))
                                          .st_mode), 0o700)
            # The row is in the new database; its path is made from the
            # new home when read.
            new_db = os.path.join(case.new, "pm.db")
            with mock.patch.dict(os.environ, {"PM_DB": new_db,
                                              "PM_HOME": case.new}):
                c2 = db.connect(new_db)
                try:
                    row = images.get(c2, "pics", r["id"])
                    self.assertEqual(images.path_of(row), dst)
                    self.assertFalse(images.board_shape(row)["missing"])
                finally:
                    c2.close()
        finally:
            case.doCleanups()


if __name__ == "__main__":
    unittest.main()
