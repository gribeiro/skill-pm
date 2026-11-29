"""tests/migration_rows.py: migration tests compare the columns the older
database had, so a migration that adds a ``tasks`` column needs no test
edits (seven modules were patched by hand for v15's model and size)."""

import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from pmtool import plugin_trust
from tests import migration_rows

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Every upgrade test that compares rows across a migration.
UPGRADE_TESTS = (
    "tests.test_batch_reads.TestMigration13."
    "test_v12_db_with_data_upgrades_untouched",
    "tests.test_kb.TestMigration.test_v11_db_with_data_upgrades_untouched",
    "tests.test_insights_store.Migration."
    "test_v17_db_with_data_upgrades_untouched",
    "tests.test_manual_order.TestMigrationV10."
    "test_v9_db_with_data_upgrades_keeping_todays_order",
    "tests.test_relations.TestMigrationV8.test_v7_db_with_data_upgrades",
    "tests.test_roadmap.Migration.test_v15_db_with_data_upgrades_untouched",
    "tests.test_sprint_milestones.TestMigrationV11."
    "test_v10_db_with_data_upgrades_and_a_second_connect_is_a_no_op",
    "tests.test_storage.TestMigrationV7.test_v6_db_with_data_upgrades",
    "tests.test_triage.TestMigrationV9.test_v8_db_with_data_upgrades",
)

# A child that appends a future step adding columns to tasks, projects,
# events and sprints, then runs the upgrade tests.
CHILD = """
import sys, unittest
from pmtool import db
db.MIGRATIONS.append(
    "ALTER TABLE tasks ADD COLUMN zz_future TEXT NOT NULL DEFAULT 'x';\\n"
    "ALTER TABLE projects ADD COLUMN zz_future INTEGER DEFAULT 7;\\n"
    "ALTER TABLE events ADD COLUMN zz_future TEXT;\\n"
    "ALTER TABLE sprints ADD COLUMN zz_future TEXT;\\n")
suite = unittest.defaultTestLoader.loadTestsFromNames(sys.argv[1:])
ok = unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful()
sys.exit(0 if ok else 1)
"""


class Helper(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.execute("CREATE TABLE t (id TEXT PRIMARY KEY, a INTEGER)")
        self.conn.executemany("INSERT INTO t VALUES (?, ?)",
                              [("b", 2), ("a", 1)])

    def test_a_new_column_is_left_out(self):
        snap = migration_rows.take(self.conn, "t", order="id")
        self.assertEqual(snap.rows, [{"id": "a", "a": 1}, {"id": "b", "a": 2}])
        self.conn.execute("ALTER TABLE t ADD COLUMN later TEXT DEFAULT 'z'")
        self.assertEqual(migration_rows.now(self.conn, snap), snap.rows)
        self.assertEqual(migration_rows.added(self.conn, snap), ["later"])

    def test_a_changed_value_shows(self):
        snap = migration_rows.take(self.conn, "t")
        self.conn.execute("UPDATE t SET a = 3 WHERE id = 'a'")
        self.assertNotEqual(migration_rows.now(self.conn, snap), snap.rows)

    def test_a_missing_table_fails(self):
        with self.assertRaises(AssertionError):
            migration_rows.take(self.conn, "nope")


class AFutureColumnNeedsNoTestEdits(unittest.TestCase):
    def test_upgrade_tests_pass_with_one_more_migration(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {k: v for k, v in os.environ.items()
                   if k not in plugin_trust.AGENT_ENVS}
            env.update(PM_DB=os.path.join(tmp, "pm.db"),
                       PM_HOME=os.path.join(tmp, "home"), PM_NO_PLUGINS="1")
            proc = subprocess.run(
                [sys.executable, "-c", CHILD, *UPGRADE_TESTS], cwd=ROOT,
                env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, timeout=300)
        self.assertEqual(proc.returncode, 0, proc.stdout[-6000:])
        self.assertIn("Ran %d tests" % len(UPGRADE_TESTS), proc.stdout)


if __name__ == "__main__":
    unittest.main()
