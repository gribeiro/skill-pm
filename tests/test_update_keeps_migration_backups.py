"""pm update keeps each backup taken before a schema migration
(update-prune-keeps-pre-migration-backups).

prune_backups kept only the newest KEEP_BACKUPS of pm update's backups,
while a ``--to`` refused past a migration names the backup taken before
leaving that release: after five later updates that file was gone and the
refusal said nothing about a backup. Now the newest KEEP_MIGRATION_BACKUPS
backups update.json says were taken right before a migration are kept on
top of the newest ones (so at most the sum in all), the refusal falls back
to such a backup when the release's own one is gone, and says plainly when
the one it would name was removed. Only pm update's own names are ever
removed. The real-update test runs in tests/test_update.py's temp world."""
import json
import os
import shutil
import tempfile
import unittest

from pmtool import db, update
from tests.test_update import UpdateWorld


def name(i, frm=None, to=None):
    """A backup name, older as ``i`` is smaller."""
    return "pm-before-update-%s-to-%s-2020%02d01T000000Z.db" % (
        frm or "70.0.%d" % i, to or "70.0.%d" % (i + 1), i + 1)


class KeepsMigrationBackups(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="pm-keepmig-")
        self.addCleanup(shutil.rmtree, self.home, True)
        self.folder = os.path.join(self.home, "backups")
        os.makedirs(self.folder)

    def history(self, entries):
        hist = [dict(e, backup=os.path.join(self.folder, e["backup"]))
                if not os.path.isabs(e["backup"]) else e for e in entries]
        with open(os.path.join(self.home, update.RECORD), "w") as f:
            json.dump({"last": hist[-1], "history": hist}, f)

    def fill(self, names):
        for n in names:
            with open(os.path.join(self.folder, n), "w") as f:
                f.write("x")

    def entry(self, i, migration=None):
        return {"from": "70.0.%d" % i, "to": "70.0.%d" % (i + 1),
                "backup": name(i), "migration": migration}

    def test_a_pre_migration_backup_outlives_five_later_updates(self):
        names = [name(i) for i in range(10)]
        self.fill(names)
        self.history([self.entry(i, {"from": 7, "to": 8} if i == 1 else None)
                      for i in range(10)])
        gone = update.prune_backups(self.home)
        self.assertEqual(gone, [name(0), name(2), name(3), name(4)])
        self.assertEqual(sorted(os.listdir(self.folder)),
                         sorted([name(1)] + names[5:]))
        self.assertEqual(update.prune_backups(self.home), [])

    def test_the_kept_ones_are_bounded(self):
        n = update.KEEP_BACKUPS + update.KEEP_MIGRATION_BACKUPS + 6
        self.fill([name(i) for i in range(n)])
        self.history([self.entry(i, {"from": i, "to": i + 1})
                      if i % 2 == 0 else self.entry(i) for i in range(n)])
        update.prune_backups(self.home)
        left = sorted(os.listdir(self.folder))
        self.assertEqual(len(left), update.KEEP_BACKUPS
                         + update.KEEP_MIGRATION_BACKUPS - 2)  # 2 overlap
        newest = [name(i) for i in range(n)][-update.KEEP_BACKUPS:]
        migs = update.migration_backups(self.home)
        self.assertEqual(len(migs), update.KEEP_MIGRATION_BACKUPS)
        self.assertEqual(set(left), set(newest) | set(migs))
        self.assertEqual(migs, [name(i) for i in range(n - 1, -1, -1)
                                if i % 2 == 0][:update.KEEP_MIGRATION_BACKUPS])

    def test_only_its_own_names_are_removed_or_kept(self):
        # A history entry pointing at another file, or outside the folder,
        # protects nothing and is never removed by the prune.
        outside = tempfile.mkdtemp(prefix="pm-keepmig-out-")
        self.addCleanup(shutil.rmtree, outside, True)
        mine = os.path.join(outside, name(0))
        with open(mine, "w") as f:
            f.write("x")
        self.fill([name(i) for i in range(1, 8)] + ["mine.db"])
        self.history([{"from": "a", "to": "b", "backup": mine,
                       "migration": {"from": 1, "to": 2}},
                      {"from": "c", "to": "d", "backup": "mine.db",
                       "migration": {"from": 2, "to": 3}}])
        self.assertEqual(update.migration_backups(self.home), ["mine.db"])
        gone = update.prune_backups(self.home)
        self.assertEqual(gone, [name(1), name(2)])
        self.assertTrue(os.path.exists(mine))
        self.assertIn("mine.db", os.listdir(self.folder))

    def test_no_record_keeps_the_old_rule(self):
        self.fill([name(i) for i in range(7)])
        self.assertEqual(update.prune_backups(self.home), [name(0), name(1)])

    def test_backup_for_falls_back_to_a_pre_migration_backup(self):
        # 70.0.1 -> 70.0.2 (same schema 7), 70.0.2 -> 70.0.3 migrates 7->8.
        self.fill([name(2)])
        self.history([self.entry(1), self.entry(2, {"from": 7, "to": 8})])
        own = os.path.join(self.folder, name(1))
        mig = os.path.join(self.folder, name(2))
        self.assertIsNone(update.backup_for(self.home, "70.0.1"))
        self.assertEqual(update.backup_for(self.home, "70.0.1", 7), mig)
        self.assertEqual(update.backup_for(self.home, "70.0.1", 9), mig)
        self.assertIsNone(update.backup_for(self.home, "70.0.1", 6))
        self.assertEqual(update.backup_gone(self.home, "70.0.1"), own)
        self.assertIn("70.0.1 has no backup of its own left; the newest one "
                      "pm update took at a schema it opens is %s" % mig,
                      update._backup_note("70.0.1", mig, own))
        # Its own backup, while it exists, comes first.
        self.fill([name(1)])
        self.assertEqual(update.backup_for(self.home, "70.0.1", 7), own)
        self.assertIsNone(update.backup_gone(self.home, "70.0.1"))
        self.assertIn("the backup pm update took before leaving 70.0.1 is %s"
                      % own, update._backup_note("70.0.1", own, None))

    def test_a_gone_backup_is_said_plainly(self):
        self.assertEqual(
            update._backup_note("70.0.1", None, "/h/backups/x.db"),
            " (the backup pm update took before leaving 70.0.1, "
            "/h/backups/x.db, is gone: pm keeps only its newest %d update "
            "backups and the newest %d taken before a schema migration)"
            % (update.KEEP_BACKUPS, update.KEEP_MIGRATION_BACKUPS))
        self.assertEqual(update._backup_note("70.0.1", None, None), "")


class RollbackAfterManyUpdates(UpdateWorld):
    def test_the_refusal_still_names_an_existing_backup(self):
        self.seed_db()
        self.release("70.4.0")
        self.release("70.5.0", migration=True)
        self.assertEqual(self.update("--to", "70.4.0").returncode, 0)
        p = self.update()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        backup = update.last_update(self.pmhome)["backup"]
        self.assertIn("pm-before-update-70.4.0-to-70.5.0-", backup)
        self.assertIn("Update backups: pm keeps the newest %d and the newest "
                      "%d taken before a schema migration;"
                      % (update.KEEP_BACKUPS, update.KEEP_MIGRATION_BACKUPS),
                      p.stdout)
        p = self.pm("-p", "demo", "task", "add", "second", "Another")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(update.db_schema(self.env["PM_DB"]),
                         len(db.MIGRATIONS) + 1)
        for minor in range(6, 6 + update.KEEP_BACKUPS + 1):
            self.release("70.%d.0" % minor)
            p = self.update()
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        folder = os.path.join(self.pmhome, "backups")
        ours = [n for n in os.listdir(folder) if update.BACKUP_RE.match(n)]
        self.assertEqual(len(ours), update.KEEP_BACKUPS + 1, ours)
        self.assertTrue(os.path.isfile(backup))
        self.assertFalse(any("-70.3.0-to-70.4.0-" in n for n in ours), ours)
        before = self.snapshot()
        p = self.update("--to", "v70.4.0")
        self.assertRefused(p, "older code cannot open a newer database")
        self.assertIn("the backup pm update took before leaving 70.4.0 is %s"
                      % backup, p.stdout)
        self.assertEqual(self.snapshot(), before)
        # Back to 70.3.0, whose own backup was pruned: the pre-migration
        # one (same schema) is named instead.
        p = self.update("--to", "v70.3.0", "--json")
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        r = json.loads(p.stdout)
        self.assertEqual(r.get("backup"), backup, r)
        self.assertIn("70.3.0 has no backup of its own left", p.stdout)


if __name__ == "__main__":
    unittest.main()
