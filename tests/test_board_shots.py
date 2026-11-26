"""Tests for scripts/board_shots.py that don't need Chrome."""

import importlib.util
import os
import pathlib
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from pmtool import db, runs, squads

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "board_shots.py"

_spec = importlib.util.spec_from_file_location("board_shots", SCRIPT)
shots = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(shots)


class SeedTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def seeded(self, n):
        path = shots.prepare_db(self.tmp, None, n)
        conn = db.connect(path)
        self.addCleanup(conn.close)
        return path, conn

    def test_default_seed(self):
        path, conn = self.seeded(40)
        self.assertEqual(pathlib.Path(path).parent, pathlib.Path(self.tmp))
        self.assertEqual([p["name"] for p in db.list_projects(conn)],
                         [shots.DEMO_PROJECT])
        tasks = db.list_tasks(conn, shots.DEMO_PROJECT)
        self.assertEqual(len(tasks), 40)
        self.assertEqual(len({t["slug"] for t in tasks}), 40)
        for field, values in (("status", db.STATUSES),
                              ("priority", db.PRIORITIES),
                              ("owner", db.OWNERS)):
            self.assertEqual({t[field] for t in tasks}, set(values), field)
        self.assertEqual(
            sorted(s["name"] for s in squads.list_squads(conn,
                                                         shots.DEMO_PROJECT)),
            ["core", "web"])
        sprints = db.list_sprints(conn, shots.DEMO_PROJECT)
        self.assertEqual({s["status"] for s in sprints},
                         {"closed", "active", "planned"})
        n_runs = sum(len(runs.list_runs(conn, shots.DEMO_PROJECT, t["slug"]))
                     for t in tasks)
        self.assertGreater(n_runs, 0)
        self.assertTrue(any(len(t["labels"]) > 3 for t in tasks))
        self.assertTrue(any(not t["labels"] for t in tasks))

    def test_task_count_is_respected(self):
        for n in (1, 7, 60):
            with self.subTest(n=n):
                tmp = tempfile.mkdtemp()
                self.addCleanup(shutil.rmtree, tmp, True)
                conn = db.connect(shots.prepare_db(tmp, None, n))
                try:
                    self.assertEqual(
                        len(db.list_tasks(conn, shots.DEMO_PROJECT)), n)
                finally:
                    conn.close()


class CopyDbTest(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.src_dir = self.tmp / "src"
        self.src_dir.mkdir()
        self.src = self.src_dir / "pm.db"
        conn = db.connect(self.src)
        db.upsert_project(conn, "real")
        db.add_task(conn, "real", "a", "A real task")
        conn.close()
        self.work = self.tmp / "work"
        self.work.mkdir()

    def test_db_is_copied_not_opened(self):
        before = (self.src.read_bytes(), self.src.stat().st_mtime_ns)
        listing = sorted(os.listdir(self.src_dir))
        real_connect = sqlite3.connect
        opened = []

        def spy(target, *a, **kw):
            opened.append(str(target))
            return real_connect(target, *a, **kw)

        with mock.patch.object(sqlite3, "connect", side_effect=spy):
            path = shots.prepare_db(self.work, str(self.src))
        self.assertEqual(pathlib.Path(path).parent, self.work)
        self.assertTrue(opened)
        self.assertNotIn(str(self.src), opened)
        self.assertTrue(all(o == str(path) for o in opened), opened)
        self.assertEqual((self.src.read_bytes(), self.src.stat().st_mtime_ns),
                         before)
        self.assertEqual(sorted(os.listdir(self.src_dir)), listing)
        conn = db.connect(path)
        try:
            self.assertEqual(db.get_task(conn, "real", "a")["title"],
                             "A real task")
        finally:
            conn.close()

    def test_wal_is_copied_too(self):
        (self.src_dir / "pm.db-wal").write_bytes(b"")
        dest = shots.copy_db(self.src, self.work)
        self.assertTrue((self.work / (dest.name + "-wal")).exists())

    def test_missing_db(self):
        with self.assertRaises(shots.ShotError):
            shots.prepare_db(self.work, str(self.tmp / "nope.db"))


class ChromeMissingTest(unittest.TestCase):
    def test_find_chrome_respects_env(self):
        self.assertIsNone(shots.find_chrome({"CHROME": "/nonexistent/chrome",
                                             "PATH": ""}))
        exe = pathlib.Path(sys.executable)
        self.assertEqual(shots.find_chrome({"CHROME": str(exe)}), str(exe))

    def test_exits_2_without_chrome(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "out"
            env = dict(os.environ, CHROME="/nonexistent/chrome", PATH="",
                       PM_DB=str(pathlib.Path(tmp) / "never.db"))
            proc = subprocess.run(
                [sys.executable, str(SCRIPT), "--out", str(out)],
                env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(proc.returncode, 2, proc.stderr)
            self.assertIn("Chrome not found", proc.stderr)
            self.assertIn("/nonexistent/chrome", proc.stderr)
            self.assertFalse(out.exists())
            self.assertFalse((pathlib.Path(tmp) / "never.db").exists())


class FrameTest(unittest.TestCase):
    MASK = b"\x01\x02\x03\x04"

    def roundtrip(self, payload, opcode=shots.OP_TEXT):
        frame = shots.encode_frame(payload, opcode, mask=self.MASK)
        fin, op, got, used = shots.decode_frame(frame)
        self.assertTrue(fin)
        self.assertEqual(op, opcode)
        self.assertEqual(got, payload)
        self.assertEqual(used, len(frame))
        return frame

    def test_lengths(self):
        for n, hdr in ((0, 6), (125, 6), (126, 8), (65535, 8),
                       (65536, 14), (300000, 14)):
            with self.subTest(n=n):
                frame = self.roundtrip(bytes(i % 251 for i in range(n)))
                self.assertEqual(len(frame), hdr + n)

    def test_client_frames_are_masked(self):
        frame = shots.encode_frame("hi", mask=self.MASK)
        self.assertEqual(frame[0], 0x81)
        self.assertEqual(frame[1], 0x80 | 2)
        self.assertEqual(frame[2:6], self.MASK)
        self.assertEqual(frame[6:], bytes([ord("h") ^ 1, ord("i") ^ 2]))

    def test_rfc_example_unmasked_server_frame(self):
        # RFC 6455 5.7: a single-frame unmasked text message "Hello".
        self.assertEqual(shots.decode_frame(b"\x81\x05Hello"),
                         (True, 1, b"Hello", 7))
        # ... and the masked variant.
        self.assertEqual(
            shots.decode_frame(b"\x81\x85\x37\xfa\x21\x3d\x7f\x9f\x4d\x51\x58"),
            (True, 1, b"Hello", 11))

    def test_large_unmasked_server_frame(self):
        payload = os.urandom(70000)
        frame = b"\x81\x7f" + struct.pack(">Q", len(payload)) + payload
        self.assertEqual(shots.decode_frame(frame),
                         (True, 1, payload, len(frame)))

    def test_incomplete_frames(self):
        frame = b"\x81\x7e" + struct.pack(">H", 300) + b"x" * 300
        for cut in (0, 1, 2, 3, 100, len(frame) - 1):
            self.assertIsNone(shots.decode_frame(frame[:cut]), cut)
        self.assertIsNotNone(shots.decode_frame(frame + b"\x81"))

    def test_fragments_reassemble(self):
        # Server sends "Hel" (text, FIN=0) + ping + "lo" (continuation, FIN=1).
        wire = (b"\x01\x03Hel" + b"\x89\x00" + b"\x80\x02lo")
        ws = shots.WebSocket.__new__(shots.WebSocket)
        ws.buf = bytearray(wire)
        ws.sock = mock.Mock()
        ws.sock.recv.return_value = b""
        self.assertEqual(ws.recv_text(), "Hello")
        pong = ws.sock.sendall.call_args[0][0]
        self.assertEqual(pong[0], 0x80 | shots.OP_PONG)

    def test_accept_key(self):
        # RFC 6455 1.3 example.
        self.assertEqual(shots.ws_accept_key("dGhlIHNhbXBsZSBub25jZQ=="),
                         "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")


class HelpersTest(unittest.TestCase):
    def test_shot_prefix(self):
        self.assertEqual(shots.shot_prefix("/"), "")
        self.assertEqual(shots.shot_prefix("/squads"), "squads-")
        self.assertEqual(shots.shot_prefix("/squad/web"), "squad-web-")
        self.assertEqual(shots.shot_prefix("/squad/a b?x=1"), "squad-a-b-")

    def test_page_url(self):
        base = "http://127.0.0.1:5/"
        self.assertEqual(shots.page_url(base, "/"), base)
        self.assertEqual(shots.page_url(base, "/squads", "my proj"),
                         "http://127.0.0.1:5/squads?project=my+proj")

    def test_png_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = pathlib.Path(tmp) / "x.png"
            p.write_bytes(b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13)
                          + b"IHDR" + struct.pack(">II", 780, 1688)
                          + b"\x08\x06\x00\x00\x00")
            self.assertEqual(shots.png_size(p), (780, 1688))


if __name__ == "__main__":
    unittest.main()
