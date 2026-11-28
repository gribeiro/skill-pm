"""pmtool/state_file.py: the state files several processes write (the
squad and worker state, the runner's exit file, the board server's
serve.json, the request state) go through a temp file of each write's own,
so writers never rename each other's temp file away and readers see the
old file or the new one (knowledge base ``file-state-tmp-rename-race``)."""

import glob
import json
import multiprocessing
import os
import shutil
import tempfile
import unittest
from unittest import mock

from pmtool import state_file
from tests import state_file_procs as procs


class Helper(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="pm-state-file-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "sub", "s.json")

    def test_write_then_read(self):
        state_file.write_json(self.path, {"b": 1, "a": [2]}, newline=True)
        with open(self.path) as f:
            text = f.read()
        self.assertTrue(text.endswith("}\n"))
        self.assertLess(text.index('"a"'), text.index('"b"'))
        self.assertEqual(state_file.read_json(self.path), {"a": [2], "b": 1})
        self.assertEqual(os.listdir(os.path.dirname(self.path)), ["s.json"])

    def test_a_failed_write_leaves_the_old_file_and_no_temp(self):
        state_file.write_json(self.path, {"old": True})
        with self.assertRaises(TypeError):
            state_file.write_json(self.path, {"x": object()})
        self.assertEqual(state_file.read_json(self.path), {"old": True})
        self.assertEqual(os.listdir(os.path.dirname(self.path)), ["s.json"])

    def test_reads_missing_unreadable_and_not_an_object(self):
        self.assertEqual(state_file.read_json(self.path), {})
        with self.assertRaises(FileNotFoundError):
            state_file.load_json(self.path)
        os.makedirs(os.path.dirname(self.path))
        for text in ("{broken", "[1, 2]"):
            with open(self.path, "w") as f:
                f.write(text)
            self.assertEqual(state_file.read_json(self.path), {})

    def test_a_miss_is_tried_once_more(self):
        os.makedirs(os.path.dirname(self.path))
        real_open = open
        calls = []

        def flaky_open(p, *a, **kw):
            calls.append(p)
            if len(calls) == 1:
                raise FileNotFoundError(p)
            return real_open(p, *a, **kw)
        state_file.write_json(self.path, {"ok": 1})
        with mock.patch("builtins.open", flaky_open):
            self.assertEqual(state_file.read_json(self.path), {"ok": 1})
        self.assertEqual(calls, [self.path, self.path])

    def test_every_writer_uses_it(self):
        """No fixed-name temp file is left in the four writers."""
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for name in ("squad_runtime", "worker_wrap", "server", "assistant"):
            with open(os.path.join(root, "pmtool", name + ".py")) as f:
                src = f.read()
            with self.subTest(name):
                self.assertNotIn('+ ".tmp"', src)
                self.assertIn("write_json(", src)


class Race(unittest.TestCase):
    WRITERS, READERS, ROUNDS = 4, 2, 150

    def race(self, kind):
        home = tempfile.mkdtemp(prefix="pm-state-race-")
        self.addCleanup(shutil.rmtree, home, True)
        ctx = multiprocessing.get_context("spawn")
        # Seed the file so readers never legitimately see "no state".
        one = ctx.Barrier(1)
        seed = ctx.Process(target=procs.writer,
                           args=(kind, -1, home, 1, one,
                                 os.path.join(home, "seed.json")))
        seed.start()
        seed.join(60)
        self.assertEqual(seed.exitcode, 0)
        n = self.WRITERS + self.READERS
        barrier = ctx.Barrier(n)
        outs = [os.path.join(home, "out-%d.json" % i) for i in range(n)]
        ps = [ctx.Process(target=procs.writer if i < self.WRITERS
                          else procs.reader,
                          args=(kind, i, home, self.ROUNDS, barrier, outs[i]))
              for i in range(n)]
        for p in ps:
            p.start()
        for p in ps:
            p.join(procs.BARRIER_TIMEOUT + 60)
            self.assertEqual(p.exitcode, 0)
        res = []
        for o in outs:
            with open(o) as f:
                res.append(json.load(f))
        self.assertEqual([(r["n_errors"], r["errors"]) for r in res],
                         [(0, [])] * n)
        self.assertEqual([r["empty"] for r in res[self.WRITERS:]],
                         [0] * self.READERS)
        path = procs.path_of(kind, home)
        self.assertEqual(glob.glob(os.path.join(os.path.dirname(path),
                                                "*.tmp")), [])
        with open(path) as f:
            self.assertIn("writer", json.load(f))

    def test_squad_state(self):
        self.race("squad")

    def test_runner_exit_file(self):
        self.race("wrap")

    def test_serve_state(self):
        self.race("serve")

    def test_request_state(self):
        self.race("request")


class SpawnTakesTheStateLock(unittest.TestCase):
    """``assistant._spawn`` reads, changes and writes the request state
    under ``_state_lock``: processes adding runs at once lose none."""
    PROCS, ROUNDS = 4, 15

    def test_no_run_is_lost(self):
        from pmtool import assistant, db
        from pmtool import requests_store as rs
        home = tempfile.mkdtemp(prefix="pm-spawn-race-")
        self.addCleanup(shutil.rmtree, home, True)
        dbfile = os.path.join(home, "pm.db")
        with mock.patch.dict(os.environ, {"PM_HOME": home, "PM_DB": dbfile}):
            conn = db.connect()
            db.upsert_project(conn, "race")
            rs.add_request(conn, "race", "hello")
            conn.close()
        ctx = multiprocessing.get_context("spawn")
        barrier = ctx.Barrier(self.PROCS)
        outs = [os.path.join(home, "out-%d.json" % i)
                for i in range(self.PROCS)]
        ps = [ctx.Process(target=procs.spawner,
                          args=(i, home, dbfile, self.ROUNDS, barrier,
                                outs[i]))
              for i in range(self.PROCS)]
        for p in ps:
            p.start()
        for p in ps:
            p.join(procs.BARRIER_TIMEOUT + 60)
            self.assertEqual(p.exitcode, 0)
        for o in outs:
            with open(o) as f:
                self.assertEqual(json.load(f)["errors"], [])
        with mock.patch.dict(os.environ, {"PM_HOME": home, "PM_DB": dbfile}):
            runs = assistant.read_state("race", 1)["runs"]
        self.assertEqual(len(runs), self.PROCS * self.ROUNDS)
        self.assertEqual(len({r["session"] for r in runs}), len(runs))

    def test_the_lock_is_reentrant_in_a_thread(self):
        from pmtool import assistant
        home = tempfile.mkdtemp(prefix="pm-spawn-lock-")
        self.addCleanup(shutil.rmtree, home, True)
        with mock.patch.dict(os.environ, {"PM_HOME": home}):
            with assistant._state_lock("p", 1):
                with assistant._state_lock("p", 1):
                    pass
                with assistant._state_lock("p", 2):
                    pass
            self.assertEqual(getattr(assistant._HELD, "keys"), set())


if __name__ == "__main__":
    unittest.main()
