"""pm update prunes its own backups (pm-update-backups-pruned).

Each update copies the database to ``<home>/backups/pm-before-update-
<from>-to-<to>-<time>.db``; only the automatic update pruned them, so a
``pm update`` run by hand kept every one for ever. Now ``pm update`` keeps
the newest :data:`pmtool.update.KEEP_BACKUPS` of exactly that name form
(by the time in the name), says so, and never removes anything else in the
folder: ``pm project rename``'s backups, the database's other ``pm-*.db``
copies, a file you put there, a link or a folder with a matching name.
The real-update tests run in tests/test_update.py's temp world (a temp
origin, install clone and home; never the real ones)."""
import json
import os
import shutil
import tempfile
import unittest

from pmtool import auto_update, update
from tests.test_update import UpdateWorld

OTHERS = ("pm-before-rename-demo-to-shop-20200101T000000Z.db",
          "pm-before-migrate-20200101T000000Z.db", "pm-20200101.db",
          "pm.db.bak", "notes.txt", "pm-before-update-odd.db",
          "pm-before-update-70.1.0-to-70.2.0-20200101T120000Z.db-journal",
          "pm-before-update-70.1.0-to-70.2.0-20200101T120000Z.db.copy",
          "my-pm-before-update-70.1.0-to-70.2.0-20200101T120000Z.db")


def old_backup(i):
    """An earlier update's backup name, older as ``i`` is smaller."""
    return "pm-before-update-70.0.%d-to-70.0.%d-202001%02dT000000Z.db" % (
        i, i + 1, i + 1)


def fill(folder, names):
    os.makedirs(folder, exist_ok=True)
    for n in names:
        with open(os.path.join(folder, n), "w") as f:
            f.write("x")


class PruneRule(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="pm-prune-")
        self.addCleanup(shutil.rmtree, self.home, True)
        self.folder = os.path.join(self.home, "backups")

    def test_keeps_the_newest_by_time_not_by_name(self):
        # Version order and time order disagree: time wins.
        names = ["pm-before-update-70.9.0-to-70.10.0-20200101T000000Z.db",
                 "pm-before-update-70.1.0-to-70.2.0-20250101T000000Z.db",
                 "pm-before-update-70.2.0-to-70.3.0-20240101T000000Z.db"]
        fill(self.folder, names)
        self.assertEqual(update.prune_backups(self.home, keep=2),
                         [names[0]])
        self.assertEqual(sorted(os.listdir(self.folder)), sorted(names[1:]))

    def test_nothing_but_its_own_names_is_touched(self):
        fill(self.folder, [old_backup(i) for i in range(8)] + list(OTHERS))
        os.makedirs(os.path.join(self.folder, old_backup(20)))  # a folder
        os.symlink(os.path.join(self.folder, "notes.txt"),
                   os.path.join(self.folder, old_backup(0).replace(
                       "202001", "201901")))                      # a link
        gone = update.prune_backups(self.home)
        self.assertEqual(gone, [old_backup(i) for i in range(3)])  # oldest
        left = set(os.listdir(self.folder))
        for n in OTHERS:
            self.assertIn(n, left)
        self.assertIn(old_backup(20), left)
        self.assertEqual(len([n for n in left if update.BACKUP_RE.match(n)
                              and os.path.isfile(os.path.join(self.folder, n))
                              and not os.path.islink(os.path.join(
                                  self.folder, n))]), update.KEEP_BACKUPS)
        self.assertEqual(update.prune_backups(self.home), [])

    def test_never_removes_the_last_one(self):
        fill(self.folder, [old_backup(1), old_backup(2)])
        self.assertEqual(update.prune_backups(self.home, keep=0),
                         [old_backup(1)])

    def test_no_folder(self):
        self.assertEqual(update.prune_backups(os.path.join(self.home, "x")),
                         [])

    def test_auto_update_uses_the_same_rule(self):
        self.assertIs(auto_update.prune_backups, update.prune_backups)
        self.assertEqual(auto_update.KEEP_BACKUPS, update.KEEP_BACKUPS)

    def test_the_line_says_how_many(self):
        keeps = ("Update backups: pm keeps the newest 5 and the newest %d "
                 "taken before a schema migration; "
                 % update.KEEP_MIGRATION_BACKUPS)
        self.assertEqual(update._pruned_text([], 5), keeps + "none removed.")
        self.assertEqual(update._pruned_text(["a.db", "b.db"], 5),
                         keeps + "removed 2 older: a.db, b.db.")


class UpdatePrunesTest(UpdateWorld):
    def test_a_manual_update_keeps_the_newest_five(self):
        self.seed_db()
        folder = os.path.join(self.pmhome, "backups")
        olds = [old_backup(i) for i in range(7)]
        fill(folder, olds + list(OTHERS))
        self.release("70.4.0")
        d = self.update("--dry-run")
        self.assertEqual(d.returncode, 0, d.stdout + d.stderr)
        self.assertIn("and keep the newest %d of its update backups there, "
                      "and the newest %d taken before a schema migration."
                      % (update.KEEP_BACKUPS, update.KEEP_MIGRATION_BACKUPS),
                      d.stdout)
        self.assertEqual(sorted(os.listdir(folder)),
                         sorted(olds + list(OTHERS)))
        p = self.update()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        left = set(os.listdir(folder))
        for n in OTHERS:
            self.assertIn(n, left)
        ours = sorted(n for n in left if n.startswith("pm-before-update-70."))
        ours = [n for n in ours if update.BACKUP_RE.match(n)]
        self.assertEqual(len(ours), update.KEEP_BACKUPS, ours)
        self.assertTrue(any("-70.3.0-to-70.4.0-" in n for n in ours), ours)
        self.assertEqual(sorted(set(olds) - left), olds[:3])
        self.assertIn("Update backups: pm keeps the newest 5 and the newest "
                      "%d taken before a schema migration; removed 3 older: "
                      "%s." % (update.KEEP_MIGRATION_BACKUPS,
                               ", ".join(olds[:3])), p.stdout)

    def test_json_names_what_it_removed(self):
        self.seed_db()
        folder = os.path.join(self.pmhome, "backups")
        fill(folder, [old_backup(i) for i in range(5)] + ["mine.db"])
        self.release("70.4.0")
        p = self.update("--json")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        r = json.loads(p.stdout)
        self.assertEqual((r["backups_pruned"], r["backups_kept"]),
                         ([old_backup(0)], update.KEEP_BACKUPS))
        self.assertIn("mine.db", os.listdir(folder))

    def test_a_refused_update_removes_nothing(self):
        self.seed_db()
        folder = os.path.join(self.pmhome, "backups")
        fill(folder, [old_backup(i) for i in range(8)])
        self.release("70.4.0")
        with open(os.path.join(self.co, "pmtool", "__init__.py"), "a") as f:
            f.write("# a local change\n")
        before = sorted(os.listdir(folder))
        p = self.update()
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertEqual(sorted(os.listdir(folder)), before)


if __name__ == "__main__":
    unittest.main()
