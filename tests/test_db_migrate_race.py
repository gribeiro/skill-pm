"""Several processes opening one new (or old) database at once.

``db.connect`` switches the file to WAL and runs the migrations. Both used
to race: the version was read outside the write lock, so two openers ran
the same ``ALTER TABLE`` ("duplicate column name: auto_merge", seen as a
flaky ``test_task_auto_archive``), and the WAL switch on a new file failed
at once with "database is locked". Six processes, ``PM_RACE_ROUNDS``
rounds (default 10) of each."""

import json
import multiprocessing
import os
import sqlite3
import tempfile
import unittest

from pmtool import db

RACERS = 6
ROUNDS = int(os.environ.get("PM_RACE_ROUNDS") or 10)
TIMEOUT = 120


def opener(path, barrier, out):
    os.environ["PM_DB"] = path
    from pmtool import db as pdb
    barrier.wait(TIMEOUT)
    try:
        conn = pdb.connect(path)
        v = conn.execute("PRAGMA user_version").fetchone()[0]
        conn.close()
        res = {"version": v}
    except Exception as e:  # noqa: BLE001 - reported to the parent
        res = {"error": "%s: %s" % (type(e).__name__, e)}
    with open(out, "w") as f:
        json.dump(res, f)


def old_db(path, version):
    """A database left at schema ``version`` by an older pm."""
    conn = sqlite3.connect(path)
    for step in db.MIGRATIONS[:version]:
        sql = step if isinstance(step, str) else step[0]
        conn.executescript(sql)
    conn.execute("PRAGMA user_version = %d" % version)
    conn.commit()
    conn.close()


class MigrateRaceTest(unittest.TestCase):
    def race(self, prepare=None):
        ctx = multiprocessing.get_context("spawn")
        errors, versions = [], set()
        for r in range(ROUNDS):
            tmp = tempfile.TemporaryDirectory()
            self.addCleanup(tmp.cleanup)
            path = os.path.join(tmp.name, "pm.db")
            if prepare:
                prepare(path)
            barrier = ctx.Barrier(RACERS)
            outs = [os.path.join(tmp.name, "o%d.json" % i)
                    for i in range(RACERS)]
            procs = [ctx.Process(target=opener, args=(path, barrier, o))
                     for o in outs]
            for p in procs:
                p.start()
            for p in procs:
                p.join(TIMEOUT * 2)
                self.assertEqual(p.exitcode, 0)
            for o in outs:
                with open(o) as f:
                    res = json.load(f)
                if "error" in res:
                    errors.append("round %d: %s" % (r, res["error"]))
                else:
                    versions.add(res["version"])
            conn = db.connect(path)
            self.addCleanup(conn.close)
            self.assertEqual(conn.execute("PRAGMA journal_mode")
                             .fetchone()[0], "wal")
        self.assertEqual(errors, [])
        self.assertEqual(versions, {len(db.MIGRATIONS)})

    def test_new_database(self):
        self.race()

    def test_old_database(self):
        self.race(lambda path: old_db(path, 1))


class StatementsTest(unittest.TestCase):
    def test_splits_scripts_like_executescript(self):
        script = ("CREATE TABLE a (x TEXT DEFAULT 'a;b');\n"
                  "-- a comment; with a semicolon\n"
                  "CREATE INDEX i ON a(x);\n")
        self.assertEqual(list(db._statements(script)), [
            "CREATE TABLE a (x TEXT DEFAULT 'a;b');",
            "-- a comment; with a semicolon\nCREATE INDEX i ON a(x);"])

    def test_every_migration_applies_in_one_transaction_each(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        conn = db.connect(os.path.join(tmp.name, "pm.db"))
        self.addCleanup(conn.close)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0],
                         len(db.MIGRATIONS))
        self.assertFalse(conn.in_transaction)


if __name__ == "__main__":
    unittest.main()
