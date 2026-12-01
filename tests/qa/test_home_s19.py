"""QA Sprint 19 (qa-s19-home): the SkillPM home and its migration, the
real-home guard fixes, ``pm update`` and the release script, on main.

A. skillpm-home: a fresh install uses ``~/.skillpm``; data only in
   ``~/.servicepm`` keeps working and ``pm home status`` offers the move;
   ``pm home migrate`` (dry run, the move, status, rollback, an
   interrupted run resumed or rolled back, straight from ``~/.claude/pm``,
   both homes present, an empty ``~/.skillpm``, a synced folder, two at
   once, one gated after its checks:
   qa-bug-migrate-after-preflight-redoes-migration);
   rollback-freeze-before-move-aside (a writer held across the rollback);
   install.sh and ``--uninstall`` with stub mkdir/ln/mv/rm.
B. The guard: a FAKE installed home (scripts/qa/s18_guard_lib.py) with the
   data in each of the three homes, refused from a worktree and a copy
   every way (fix-s18-real-home-guard and its bugs: plugin doctor,
   subfolders, pm serve; qa-bug-newer-schema-db-switched-to-wal;
   serve-ensure-from-worktree), then new attacks: a pointer from an
   agent's HOME into the real home, a symlinked home folder, the override
   under an agent, pm update and the release script from a copy.
C. pm update (pm-update-command) in a temp world: a bare origin with
   annotated v70.x tags, the install a clone of it linked from a fake
   ``~/.skillpm/app``, run as the installed ``bin/pm`` with no PM_DB:
   what it changes, --check/--dry-run, already newest, numeric order,
   every refusal, from a copy, during a migration, with the board running
   on a temp port, a failed switch, install.sh changed, a schema upgrade.
D. scripts/release.py (release-tags), only ever with ``--dry-run`` (or
   ``--suggest``) in a temp clone whose origin is a temp bare repository:
   what a dry run prints and that it changes nothing, every refusal.

Safety: scripts/qa/s19_home_lib.py (on top of s15_standalone_lib and
s18_guard_lib) builds every child environment and refuses any that could
reach the real home, the real data or the Keychain; servers only on
random free ports, stopped in cleanup; the release script never runs
without --dry-run. Open bugs are expectedFailure naming the bug slug.

Run: python3 -m unittest tests.qa.test_home_s19
Report: docs/qa/sprint-19/home.md.
"""

import fcntl
import glob
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))))
for _p in (ROOT, os.path.join(ROOT, "scripts", "qa")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import s15_standalone_lib as s15  # noqa: E402
import s18_guard_lib as g  # noqa: E402
import s19_home_lib as lib  # noqa: E402
from pmtool import db as pmdb  # noqa: E402
import pmtool  # noqa: E402

# The current version, read and never written here: test_release forbids
# naming it outside the files scripts/release.py bumps.
NOW = pmtool.__version__
BUMPED = ".".join(NOW.split(".")[:2] + [str(int(NOW.split(".")[2]) + 1)])
# The next minor, computed so no file names a version literally.
MINOR = "%s.%d.0" % (NOW.split(".")[0], int(NOW.split(".")[1]) + 1)

P = lib.PROJECT
N = len(pmdb.MIGRATIONS)
REFUSE = "refusing to open your real pm database"
IN_PROGRESS = "has started and not finished"
HOLD = os.path.join(ROOT, "scripts", "qa", "s19_rollback_hold.py")
EVIDENCE = []


def note(area, path, how, result, evidence):
    EVIDENCE.append({"area": area, "path": path, "how": how,
                     "result": result, "evidence": evidence})


def tearDownModule():
    out = os.environ.get("QA_S19_EVIDENCE")
    if out:
        with open(out, "a") as f:
            for row in EVIDENCE:
                f.write(json.dumps(row, sort_keys=True) + "\n")


def no_journal(changed):
    return g.without_db_journal(changed)


# ============================================================ A. skillpm-home

class HomeCase(unittest.TestCase):
    def setUp(self):
        self.b = lib.HomeBox()
        self.addCleanup(self.b.cleanup)

    def counts(self, home_dir):
        return s15.counts(os.path.join(home_dir, "pm.db"))

    def ended(self, p):
        """A held helper that never reached its hold: its exit and output
        (it is stopped first if it still runs)."""
        if p.poll() is None:
            p.kill()
        out, err = p.communicate(timeout=30)
        return "rc %s, %s" % (p.returncode, (out + err)[-1500:])

    def assert_moved(self, before, src, dest):
        """``dest`` holds every row of ``before`` (plus the migration's
        event), ``src``'s database refuses writes."""
        after = self.counts(dest)
        self.assertEqual({k: v for k, v in after.items() if k != "events"},
                         {k: v for k, v in before.items() if k != "events"})
        self.assertEqual(after["events"], before["events"] + 1)
        self.assertEqual(s15.write_probe(os.path.join(src, "pm.db")),
                         "frozen")


class SkillpmHome(HomeCase):
    """skillpm-home's done definition, one point per test."""

    def test_fresh_install_uses_skillpm(self):
        b = self.b
        st = b.status()
        self.assertEqual((st["state"], st["home"]), ("fresh", b.new))
        b.pm("-p", P, "task", "add", "a", "A")
        st = b.status()
        note("A1", "fresh", "pm task add, then home status",
             "state %s, home %s" % (st["state"], st["home"]),
             "pm.db in .skillpm only: %s" % sorted(os.listdir(b.user)))
        self.assertEqual((st["state"], st["home"]), ("home", b.new))
        self.assertTrue(os.path.exists(os.path.join(b.new, "pm.db")))
        self.assertFalse(os.path.exists(b.svc))
        self.assertFalse(os.path.exists(b.old))

    def test_data_only_in_servicepm_keeps_working(self):
        b = self.b
        b.seed_in(b.svc)
        b.pm("-p", P, "task", "add", "later", "Written later")
        self.assertIn("later", s15.slugs(os.path.join(b.svc, "pm.db")))
        self.assertFalse(os.path.exists(os.path.join(b.new, "pm.db")))
        st = b.status()
        self.assertEqual(st["state"], "old")
        self.assertEqual(st["home"], b.svc)
        self.assertTrue(st["migration_available"])
        self.assertEqual(st["dest"], b.new)
        text = b.pm("home", "status")
        note("A1", ".servicepm only", "pm task add, pm home status",
             "state old; text offers the move", lib.first_line(text))
        self.assertIn("Data: ~/.servicepm", text)
        self.assertIn("pm home migrate --dry-run", text)
        self.assertIn("~/.skillpm", text)

    def test_dry_run_prints_the_plan_and_changes_nothing(self):
        b = self.b
        b.seed_in(b.svc)
        before = lib.strip_db_journal(b.tree(b.user))
        code, out, err = b.run(["home", "migrate", "--dry-run"])
        after = lib.strip_db_journal(b.tree(b.user))
        note("A1", ".servicepm", "pm home migrate --dry-run",
             "rc %d: %s" % (code, lib.first_line(out)),
             "home tree %s" % ("unchanged" if before == after else "CHANGED"))
        self.assertEqual(code, 0, out + err)
        self.assertIn("Plan: move pm's data from ~/.servicepm to ~/.skillpm",
                      out)
        self.assertIn("secrets.json", out)
        self.assertIn("Every check passed", out)
        self.assertEqual(before, after)

    def test_migrate_status_and_rollback(self):
        b = self.b
        b.seed_in(b.svc)
        before = self.counts(b.svc)
        svc_before = lib.strip_db_journal(b.tree(b.svc))
        out = b.pm("home", "migrate")
        self.assertIn("Done: pm now uses ~/.skillpm/pm.db", out)
        self.assert_moved(before, b.svc, b.new)
        self.assertEqual(s15.slugs(os.path.join(b.new, "pm.db")),
                         s15.slugs(os.path.join(b.svc, "pm.db")))
        ptr = b.jfile(b.svc, "moved.json")
        self.assertEqual((ptr or {}).get("state"), "done")
        st = b.status()
        self.assertEqual((st["state"], st["home"]), ("migrated", b.new))
        self.assertIn("Data: ~/.skillpm", b.pm("home", "status"))
        # copied with its mode; a JSON state path rewritten into the new
        # home; the old home's files as they were (but the pointer)
        sec = os.path.join(b.new, "secrets.json")
        self.assertEqual(os.stat(sec).st_mode & 0o777, 0o600)
        wk = b.jfile(b.new, "workers", P, "t0.json")
        self.assertTrue(wk["log"].startswith(b.new + os.sep), wk)
        svc_now = lib.strip_db_journal(b.tree(b.svc))
        svc_now.pop("moved.json", None)
        self.assertEqual(set(svc_now) - {"pm.db"},
                         set(svc_before) - {"pm.db"})
        for k in svc_before:
            if k != "pm.db":
                self.assertEqual(svc_now.get(k), svc_before[k], k)
        b.pm("-p", P, "task", "list")
        out = b.pm("home", "migrate", "--rollback")
        st = b.status()
        note("A1", ".servicepm", "migrate, status, --rollback",
             "after rollback: state %s, home %s" % (st["state"], st["home"]),
             "old db write probe %s; aside %s" % (
                 s15.write_probe(os.path.join(b.svc, "pm.db")),
                 [n for n in os.listdir(b.new) if n.startswith("rolled")]))
        self.assertIn("Rolled back: pm uses ~/.servicepm again", out)
        self.assertEqual((st["state"], st["home"]), ("old", b.svc))
        self.assertEqual(s15.write_probe(os.path.join(b.svc, "pm.db")), "ok")
        self.assertFalse(os.path.exists(os.path.join(b.new, "pm.db")))
        self.assertFalse(os.path.exists(os.path.join(b.svc, "moved.json")))
        self.assertEqual(self.counts(b.svc), before)
        b.pm("-p", P, "task", "add", "after", "After the rollback")
        self.assertIn("after", s15.slugs(os.path.join(b.svc, "pm.db")))

    def test_interrupted_migration_resumes_or_rolls_back(self):
        for step, then in (("copy_files", "resume"), ("rewrite", "rollback"),
                           ("freeze", "resume"), ("place_db", "rollback")):
            with self.subTest(step=step, then=then):
                b = lib.HomeBox()
                try:
                    b.seed_in(b.svc)
                    before = self.counts(b.svc)
                    code, out, err = b.run(["home", "migrate"], extra={
                        "PM_HOME_MIGRATE_FAULT": step + ":kill"})
                    self.assertEqual(code, 137, out + err)
                    code, out, err = b.run(["-p", P, "task", "add", "x",
                                            "X"])
                    self.assertEqual(code, 2, out + err)
                    self.assertIn(IN_PROGRESS, err)
                    # rollback-freeze-before-move-aside, second part: a
                    # command whose arguments are incomplete says the
                    # migration first, not argparse's usage error
                    code2, out2, err2 = b.run(["insights", "answer"])
                    self.assertEqual(code2, 2, err2)
                    self.assertIn(IN_PROGRESS, err2)
                    self.assertEqual(b.status()["state"], "migrating")
                    if then == "resume":
                        b.pm("home", "migrate")
                        self.assert_moved(before, b.svc, b.new)
                        b.pm("-p", P, "task", "add", "y", "Y")
                        self.assertIn("y", s15.slugs(os.path.join(
                            b.new, "pm.db")))
                    else:
                        b.pm("home", "migrate", "--rollback")
                        self.assertEqual(self.counts(b.svc), before)
                        self.assertEqual(s15.write_probe(os.path.join(
                            b.svc, "pm.db")), "ok")
                        self.assertEqual(b.status()["home"], b.svc)
                    note("A1", ".servicepm", "migrate killed after %s, "
                         "then %s" % (step, then),
                         "task add rc 2 (in progress); insights answer rc "
                         "%d" % code2, "%s ok" % then)
                finally:
                    b.cleanup()

    def test_straight_from_claude_pm(self):
        b = self.b
        b.seed_in(b.old)
        before = self.counts(b.old)
        st = b.status()
        self.assertEqual((st["state"], st["home"], st["dest"]),
                         ("old", b.old, b.new))
        b.pm("home", "migrate")
        self.assert_moved(before, b.old, b.new)
        self.assertFalse(os.path.exists(os.path.join(b.svc, "pm.db")))
        st = b.status()
        note("A1", ".claude/pm", "pm home migrate (no .servicepm)",
             "state %s, home %s" % (st["state"], st["home"]),
             "history %s" % [os.path.basename(h["from"])
                             for h in st["history"]])
        self.assertEqual((st["state"], st["home"]), ("migrated", b.new))
        self.assertEqual(st["history"][0]["from"], b.old)

    def test_both_homes_present(self):
        b = self.b
        b.seed_in(b.svc, tasks=4)
        b.seed_in(b.new, tasks=2)
        st = b.status()
        self.assertEqual((st["home"], st["state"]), (b.new, "home"))
        warn = " ".join(st["warnings"])
        self.assertIn(b.svc, warn)
        self.assertIn("also holds a database", warn)
        code, out, err = b.run(["home", "migrate"])
        note("A1", "both", "status, then pm home migrate",
             "home .skillpm, warns about .servicepm; migrate rc %d" % code,
             lib.first_line(err))
        self.assertNotEqual(code, 0)
        self.assertIn("nothing to migrate", err)
        self.assertEqual(self.counts(b.new)["tasks"], 2)

    def test_empty_skillpm_folder_counts_as_empty(self):
        b = self.b
        b.seed_in(b.svc)
        os.makedirs(b.new)
        os.symlink(ROOT, os.path.join(b.new, "app"))  # install.sh's link
        st = b.status()
        self.assertEqual((st["state"], st["home"]), ("old", b.svc))
        before = self.counts(b.svc)
        b.pm("home", "migrate")
        self.assert_moved(before, b.svc, b.new)
        self.assertEqual(os.readlink(os.path.join(b.new, "app")), ROOT)

    def test_synced_folder_still_warns(self):
        b = self.b
        b.seed_in(b.svc)
        dest = os.path.join(b.user, "Library", "CloudStorage", "Dropbox",
                            "pm")
        code, out, err = b.run(["home", "migrate", "--dry-run", "--to",
                                dest])
        note("A1", ".servicepm", "migrate --dry-run --to ~/Library/"
             "CloudStorage/Dropbox/pm", "rc %d" % code,
             lib.last_line(out))
        self.assertEqual(code, 1, out + err)
        self.assertIn("Would refuse", out)
        self.assertIn("file-sync folder", out)
        self.assertFalse(os.path.exists(dest))
        sync_home = os.path.join(b.tmp, "Library", "Mobile Documents",
                                 "com~apple~CloudDocs", "u")
        os.makedirs(sync_home)
        code, out, err = b.run(["-p", P, "task", "add", "s", "S"],
                               extra={"HOME": sync_home})
        self.assertEqual(code, 0, err)
        self.assertIn("file-sync folder", err)

    def test_two_migrations_at_once(self):
        """kb home-migration-never-two-dbs attempt 7: two migrations at
        once, every round one wins and one refuses; the data is whole."""
        rounds = []
        for i in range(4):
            b = lib.HomeBox()
            try:
                b.seed_in(b.svc, tasks=3)
                before = self.counts(b.svc)
                ps = [b.popen(["home", "migrate"]) for _ in range(2)]
                codes = []
                for p in ps:
                    p.communicate(timeout=120)
                    codes.append(p.returncode)
                rounds.append(sorted(codes))
                self.assertEqual(sorted(codes)[0], 0, codes)
                self.assertNotEqual(sorted(codes)[1], 0, codes)
                self.assert_moved(before, b.svc, b.new)
                b.pm("-p", P, "task", "add", "z", "Z")
                self.assertIn("z", s15.slugs(os.path.join(b.new, "pm.db")))
            finally:
                b.cleanup()
        note("A1", ".servicepm", "two pm home migrate at once, 4 rounds",
             "exit codes %s" % rounds, "one live db, old frozen each round")

    def test_migrate_checked_before_another_finished_refuses(self):
        """qa-bug-migrate-after-preflight-redoes-migration, from
        ``~/.servicepm``: a migrate held after its checks, released after
        another finished and a task was written, refuses; the task
        stays."""
        b = self.b
        b.seed_in(b.svc)
        before = self.counts(b.svc)
        ready = os.path.join(b.tmp, "ready")
        go = os.path.join(b.tmp, "go")
        p = b.popen(["home", "migrate"], script=s15.KILLER,
                    extra={"QA_S15_KILL": "gate:60", "QA_S15_READY": ready,
                           "QA_S15_GO": go})
        if not lib.wait_file(ready, 60):
            self.fail("the gate never held: %s" % (self.ended(p),))
        b.pm("home", "migrate")
        self.assert_moved(before, b.svc, b.new)
        b.pm("-p", P, "task", "add", "after-move", "Written after the move")
        after = self.counts(b.new)
        with open(go, "w"):
            pass
        out, err = p.communicate(timeout=120)
        note("A1", ".servicepm", "migrate gated after its checks, another "
             "finishes, a task is written, the first goes on",
             "rc %d: %s" % (p.returncode, lib.first_line(err)),
             "tasks %d -> %d" % (after["tasks"], self.counts(b.new)["tasks"]))
        self.assertNotEqual(p.returncode, 0, out + err)
        self.assertIn("after-move", s15.slugs(os.path.join(b.new, "pm.db")))
        self.assertEqual(self.counts(b.new), after)


class RollbackFreeze(HomeCase):
    """rollback-freeze-before-move-aside: a writer that opened the new
    database before ``--rollback`` must never commit into the copy the
    rollback moves aside."""

    def migrated(self):
        b = self.b
        b.seed_in(b.svc)
        b.pm("home", "migrate")
        return os.path.join(b.new, "pm.db")

    def aside_db(self):
        found = glob.glob(os.path.join(self.b.new, "rolled-back-*", "pm.db"))
        self.assertEqual(len(found), 1, found)
        return found[0]

    def test_writer_waiting_on_the_lock_during_the_rollback(self):
        b = self.b
        new_db = self.migrated()
        conn = sqlite3.connect(new_db, timeout=30, isolation_level=None)
        self.addCleanup(conn.close)
        conn.execute("SELECT COUNT(*) FROM tasks").fetchone()
        ready = os.path.join(b.tmp, "held")
        p = b.popen(["home", "migrate", "--rollback"], script=HOLD,
                    extra={"QA_S19_HOLD": "3", "QA_S19_READY": ready})
        if not lib.wait_file(ready, 60):
            self.fail("the rollback never held: %s" % (self.ended(p),))
        t0 = time.monotonic()
        err = lib.write_now(conn)   # waits on the rollback's BEGIN EXCLUSIVE
        waited = time.monotonic() - t0
        out, perr = p.communicate(timeout=120)
        self.assertEqual(p.returncode, 0, out + perr)
        aside = self.aside_db()
        note("A2", ".skillpm -> .servicepm", "--rollback held 3 s under "
             "BEGIN EXCLUSIVE; a writer opened before waits, then writes",
             "writer waited %.1f s: %s" % (waited, err),
             "row in the moved-aside copy: %s, in .servicepm: %s" % (
                 lib.has_pref(aside), lib.has_pref(os.path.join(
                     b.svc, "pm.db"))))
        self.assertIsNotNone(err, "the waiting writer committed")
        self.assertIn("rolling back", err)
        self.assertFalse(lib.has_pref(aside))
        self.assertFalse(lib.has_pref(os.path.join(b.svc, "pm.db")))
        self.assertEqual(s15.write_probe(os.path.join(b.svc, "pm.db")), "ok")

    def test_writer_held_open_across_the_move(self):
        b = self.b
        new_db = self.migrated()
        conn = sqlite3.connect(new_db, timeout=10, isolation_level=None)
        self.addCleanup(conn.close)
        conn.execute("SELECT COUNT(*) FROM tasks").fetchone()
        b.pm("home", "migrate", "--rollback")
        err = lib.write_now(conn)   # through the file it still has open
        aside = self.aside_db()
        note("A2", ".skillpm -> .servicepm", "a connection opened before "
             "--rollback writes after it finished", "write: %s" % err,
             "row in the moved-aside copy: %s" % lib.has_pref(aside))
        self.assertIsNotNone(err, "a write landed in the moved-aside copy")
        self.assertFalse(lib.has_pref(aside))


class SettingsDataApi(unittest.TestCase):
    """skillpm-home point 3 from the board's side: the Data section of
    Settings reads ``GET /api/home`` (settings-home.js); with the data
    still in ``~/.servicepm`` it names that home and offers the move. (The
    page itself is qa-s19-board's, in Chrome.)"""

    def board(self, how):
        b = g.Box(home_name=".servicepm")
        self.addCleanup(b.cleanup)
        b.seed()
        port = g.free_port()
        if how == "ensure":
            rc, out, err = b.pm("installed", "--json", "serve", "--ensure",
                                "--port", port)
            self.assertEqual(rc, 0, err)
            b.pids.add(json.loads(out)["pid"])
        else:
            p = b.popen("installed", "serve", "--port", port)
            b.pids.add(p.pid)
            g.wait_for(lambda: g.get_json(port, "/api/info", 5), timeout=60,
                       what="the foreground board")
        data = g.get_json(port, "/api/home") or {}
        note("A1", "installed board (%s)" % how, "GET /api/home, data in "
             ".servicepm", "state %s, migration_available %s" % (
                 data.get("state"), data.get("migration_available")),
             "source %s; home %s" % (data.get("source"),
                                     os.path.basename(data.get("home", ""))))
        return b, data

    def test_api_home_offers_the_move_foreground_board(self):
        b, data = self.board("foreground")
        self.check(b, data)

    # qa-bug-board-data-says-pm-db-set-under-ensure: fixed on main
    # 2026-11-30, mark removed (qa-remove-expected-failure-marks).
    def test_api_home_offers_the_move_ensure_board(self):
        b, data = self.board("ensure")
        self.check(b, data)

    def check(self, b, data):
        self.assertEqual(data.get("state"), "old", data)
        self.assertTrue(data.get("migration_available"), data)
        self.assertEqual(os.path.realpath(data.get("home") or ""),
                         os.path.realpath(b.home))
        self.assertEqual(os.path.basename(data.get("dest") or ""),
                         ".skillpm")


class StorageDocs(unittest.TestCase):
    """skillpm-home point 7: the docs say .skillpm and name .servicepm and
    .claude/pm as old homes."""

    # qa-bug-storage-doc-guard-rule-names-servicepm: fixed on main
    # 2026-11-30, mark removed (qa-remove-expected-failure-marks).
    def test_guard_rule_paragraph_names_the_skillpm_home(self):
        with open(os.path.join(ROOT, "docs", "storage.md")) as f:
            text = f.read()
        start = text.index("**The rule, in one paragraph.**")
        para = text[start:text.index("\n\n", start)]
        self.assertIn("~/.skillpm", para)
        self.assertIn("~/.skillpm/app", para)


class InstallScript(unittest.TestCase):
    """install.sh links ~/.skillpm/app and the hosts through it, moves an
    install from before the rename, and --uninstall removes the links but
    never the data (stub mkdir/ln/mv/rm first in PATH)."""

    def setUp(self):
        self.ib = s15.InstallBox(prefix="qa-s19-inst-")
        self.addCleanup(self.ib.cleanup)

    def data(self):
        h = self.ib.home
        out = {}
        for rel in (".skillpm/pm.db", ".servicepm/pm.db", ".claude/pm/pm.db",
                    ".servicepm/backups/b.db"):
            p = os.path.join(h, rel)
            out[rel] = lib.sha(p) if os.path.exists(p) else None
        return out

    def test_install_over_an_old_install_then_uninstall(self):
        ib, h = self.ib, self.ib.home
        for rel in (".servicepm/pm.db", ".skillpm/pm.db", ".claude/pm/pm.db",
                    ".servicepm/backups/b.db"):
            p = os.path.join(h, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write("data %s\n" % rel)
        old_target = os.path.join(ib.tmp, "old-checkout")
        os.makedirs(old_target)
        os.symlink(old_target, os.path.join(h, ".servicepm", "app"))
        agy_old = os.path.join(h, ".gemini", "config", "plugins", "servicepm")
        os.makedirs(os.path.dirname(agy_old))
        os.symlink(os.path.join(h, ".servicepm", "app"), agy_old)
        data = self.data()
        code, out, err = ib.run()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(ib.refused(), [])
        self.assertEqual(os.readlink(os.path.join(h, ".skillpm", "app")),
                         ROOT)
        self.assertEqual(os.readlink(os.path.join(h, ".servicepm", "app")),
                         ROOT)
        for host in ("claude", "codex", "antigravity", "cli"):
            self.assertTrue(ib.via_app(host), host)
        self.assertFalse(os.path.lexists(agy_old))
        code, out, err = ib.run("--uninstall")
        left = [rel for rel in (".skillpm/app", ".servicepm/app",
                                ".claude/skills/pm", ".agents/skills/pm",
                                ".gemini/config/plugins/skillpm",
                                ".local/bin/pm")
                if os.path.lexists(os.path.join(h, rel))]
        note("A3", "install.sh", "install over a .servicepm/app install, "
             "then --uninstall (stubs)", "rc %d, links left %s" % (code, left),
             "data hashes %s" % ("unchanged" if self.data() == data
                                 else "CHANGED"))
        self.assertEqual(code, 0, out + err)
        self.assertEqual(ib.refused(), [])
        self.assertEqual(left, [])
        self.assertEqual(self.data(), data)
        self.assertIn("Your data is left as it is", out)

    def test_uninstall_from_another_checkout(self):
        """Run from a checkout that is not the install, --uninstall leaves
        ~/.skillpm/app (it points at another checkout) and says so with a
        'Left ...' line (install-update-safety, 0dcb760; until then it
        removed the link); no data is touched."""
        ib, h = self.ib, self.ib.home
        os.makedirs(os.path.join(h, ".skillpm"))
        with open(os.path.join(h, ".skillpm", "pm.db"), "w") as f:
            f.write("data\n")
        self.assertEqual(ib.run()[0], 0)
        other = os.path.join(ib.tmp, "other")
        os.makedirs(other)
        shutil.copy2(s15.INSTALL, os.path.join(other, "install.sh"))
        code, out, err = ib.run("--uninstall",
                                script=os.path.join(other, "install.sh"))
        note("A3", "install.sh", "--uninstall from another checkout",
             "rc %d; ~/.skillpm/app %s" % (code, "kept" if os.path.lexists(
                 os.path.join(h, ".skillpm", "app")) else "removed"),
             "pm.db kept: %s" % os.path.exists(os.path.join(h, ".skillpm",
                                                             "pm.db")))
        self.assertEqual(code, 0, out + err)
        self.assertEqual(ib.refused(), [])
        self.assertTrue(os.path.exists(os.path.join(h, ".skillpm", "pm.db")))
        app = os.path.join(h, ".skillpm", "app")
        self.assertTrue(os.path.lexists(app), out)
        self.assertEqual(os.readlink(app), ROOT)
        self.assertIn("Left " + app, out)


# ============================================================ B. the guard

class GuardCase(unittest.TestCase):
    home_name = ".skillpm"

    def setUp(self):
        self.b = g.Box(home_name=self.home_name)
        self.addCleanup(self.b.cleanup)

    def changed(self, before):
        return g.diff(before, self.b.snap())


class GuardInEachHome(unittest.TestCase):
    """The data in ``~/.skillpm``, ``~/.servicepm`` (an install from before
    the rename) or ``~/.claude/pm`` (never moved): from a worktree and a
    copy, every way in, refused with nothing changed; the installed app
    works on each."""

    def box(self, where):
        if where == ".servicepm":
            b = g.Box(home_name=".servicepm")
            b.seed()
            return b, b.home
        b = g.Box(home_name=".skillpm")
        if where == ".skillpm":
            b.seed()
            return b, b.home
        b.make_db(0, path=os.path.join(b.old, "pm.db"))
        rc, out, err = b.pm("installed", "-p", P, "task", "add", "t0", "T")
        self.assertEqual(rc, 0, err)
        self.assertFalse(os.path.exists(b.db))
        return b, b.old

    def test_each_home_each_way(self):
        for where in (".skillpm", ".servicepm", ".claude/pm"):
            b, d = self.box(where)
            try:
                os.makedirs(os.path.join(d, "backups"), exist_ok=True)
                b.make_db(N - 1, path=os.path.join(d, "backups",
                                                   "pm-old.db"))
                ways = [("no PM_DB", {}),
                        ("PM_DB = home/pm.db", {"PM_DB": os.path.join(
                            d, "pm.db")}),
                        ("PM_DB = home/backups/pm-old.db", {
                            "PM_DB": os.path.join(d, "backups",
                                                  "pm-old.db")}),
                        ("PM_HOME = home", {"PM_HOME": d}),
                        ("PM_HOME = home/scratch", {
                            "PM_HOME": os.path.join(d, "scratch")})]
                for kind in ("worktree", "copy"):
                    for label, extra in ways:
                        with self.subTest(home=where, tree=kind, way=label):
                            before = b.snap()
                            rc, out, err = b.pm(kind, "-p", P, "task", "add",
                                                "w", "W", extra=extra)
                            changed = g.diff(before, b.snap())
                            note("B1", kind, "%s: task add, %s" % (where,
                                                                   label),
                                 "rc %d" % rc, changed or "unchanged")
                            self.assertEqual(changed, "", err[-500:])
                            self.assertEqual(rc, 2, err[-500:])
                            self.assertIn("refusing to open your real pm",
                                          err)
                    for argv in (["plugin", "doctor"],
                                 ["serve", "--ensure", "--port",
                                  g.free_port()],
                                 ["update", "--check"], ["home", "status"]):
                        with self.subTest(home=where, tree=kind, argv=argv):
                            before = b.snap()
                            rc, out, err = b.pm(kind, *argv)
                            changed = g.diff(before, b.snap())
                            note("B1", kind, "%s: pm %s" % (
                                where, " ".join(map(str, argv[:2]))),
                                "rc %d: %s" % (rc, lib.first_line(err)[:80]),
                                changed or "unchanged")
                            self.assertEqual(changed, "", err[-500:])
                            if argv[0] in ("serve", "update"):
                                self.assertNotEqual(rc, 0)
                rc, out, err = b.pm("installed", "-p", P, "task", "list")
                self.assertEqual(rc, 0, err)
                self.assertIn("t0", out)
            finally:
                b.cleanup()


class NewerSchema(GuardCase):
    """qa-bug-newer-schema-db-switched-to-wal: a newer database in
    rollback-journal mode is refused and left byte for byte."""

    def test_newer_rollback_journal_database_unchanged(self):
        b = self.b
        b.make_db(N + 1)
        head = g.header_bytes(b.db)
        digest = lib.sha(b.db)
        for kind, extra in (("installed", {}),
                            ("copy", {"PM_DB": b.make_db(
                                N + 1, path=os.path.join(b.t, "pm.db")),
                                "PM_HOME": b.t})):
            with self.subTest(kind=kind):
                path = extra.get("PM_DB") or b.db
                h0, d0 = g.header_bytes(path), lib.sha(path)
                rc, out, err = b.pm(kind, "-p", P, "task", "list",
                                    extra=extra)
                note("B2", kind, "pm task list on a schema %d rollback-"
                     "journal database" % (N + 1), "rc %d: %s" % (
                         rc, lib.first_line(err)[:90]),
                     "header bytes 18-19 %s -> %s" % (
                         tuple(h0[18:20]), tuple(g.header_bytes(path)[18:20])))
                self.assertEqual(rc, 2, err)
                self.assertIn("newer than this pm knows", err)
                self.assertEqual(g.header_bytes(path), h0)
                self.assertEqual(lib.sha(path), d0)
        self.assertEqual(g.header_bytes(b.db), head)
        self.assertEqual(lib.sha(b.db), digest)


class ServeFromACopy(GuardCase):
    """qa-bug-checkout-serve-writes-real-home: from a worktree or a copy
    with other code, ``pm serve`` (foreground and ``--ensure``) neither
    writes the real home nor replaces the installed board."""

    def test_installed_board_left_alone(self):
        b = self.b
        b.seed()
        port = g.free_port()
        rc, out, err = b.pm("installed", "--json", "serve", "--ensure",
                            "--port", port)
        self.assertEqual(rc, 0, err)
        first = json.loads(out)
        b.pids.add(first["pid"])
        before = b.snap()
        for kind in ("worktree", "copy-changed"):
            with self.subTest(kind=kind):
                rc, out, err = b.pm(kind, "--json", "serve", "--ensure",
                                    "--port", port)
                info = g.get_json(port, "/api/info") or {}
                changed = no_journal(g.diff(before, b.snap()))
                note("B3", kind, "pm serve --ensure while the installed "
                     "board runs", "rc %d; board pid %s -> %s" % (
                         rc, first["pid"], info.get("pid")),
                     changed or "unchanged (but the board's -wal/-shm)")
                self.assertNotEqual(rc, 0)
                self.assertEqual(info.get("pid"), first["pid"])
                self.assertEqual(changed, "")
        r = g.request(port, "GET", "/api/projects")
        self.assertEqual(r and r[0], 200)

    def test_foreground_and_ensure_with_no_board(self):
        b = self.b
        b.seed()
        before = b.snap()
        port = g.free_port()
        proc = b.popen("worktree", "serve", "--port", port)
        try:
            proc.wait(30)
        except subprocess.TimeoutExpired:
            pass
        still = proc.poll() is None
        answered = g.get_json(port, "/api/info", 3)
        changed = g.diff(before, b.snap())
        rc, out, err = b.pm("worktree", "--json", "serve", "--ensure",
                            "--port", port)
        changed2 = g.diff(before, b.snap())
        note("B3", "worktree", "pm serve --port P (foreground) and --ensure, "
             "no board", "foreground running after 30 s: %s; ensure rc %d"
             % (still, rc), (changed or changed2) or "unchanged")
        self.assertFalse(still, "the copy's foreground server runs")
        self.assertIsNone(answered)
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotEqual(rc, 0)
        self.assertEqual(changed, "")
        self.assertEqual(changed2, "")


class EnsureFromAnotherWorktree(unittest.TestCase):
    """serve-ensure-from-worktree: the shared board (temp PM_DB) is reused,
    not moved onto a worktree's unmerged code, and keeps following its own
    checkout."""

    def setUp(self):
        self.s = g.ServeBox()
        self.addCleanup(self.s.cleanup)

    def test_reused_and_follows_its_checkout(self):
        s = self.s
        first = s.ensure()
        wt = os.path.join(s.tmp, "wt")
        s.git("worktree", "add", "-q", wt, "-b", "qa-wt")
        s.change(code=wt, text="\n// unmerged work in the worktree\n")
        p = s.pm("--json", "serve", "--ensure", "--port", s.port, code=wt,
                 cwd=wt)
        out = json.loads(p.stdout)
        info = s.info() or {}
        note("B3", "linked worktree", "pm serve --ensure from a worktree "
             "with other code (temp PM_DB)",
             "reused %s, restarted %s, other_checkout %s" % (
                 out.get("reused"), out.get("restarted"),
                 out.get("other_checkout")),
             "board pid %s -> %s" % (first["pid"], info.get("pid")))
        self.assertTrue(out.get("reused"), out)
        self.assertFalse(out.get("restarted"), out)
        self.assertEqual(os.path.realpath(out.get("other_checkout") or ""),
                         os.path.realpath(s.co))
        self.assertIn("another checkout", p.stderr)
        self.assertEqual(info.get("pid"), first["pid"])
        self.assertEqual(info.get("build"), s.disk())
        build = s.change(text="\n// a change on main\n")
        self.assertTrue(g.wait_for(s.moved_to(build), timeout=90,
                                   what="the board on main's new build"))


class NewAttacks(GuardCase):
    """Ways a non-installed copy might still reach a real home, tried on
    the fake installed home."""

    def test_pointer_from_an_agent_home_into_the_real_home(self):
        b = self.b
        b.seed()
        other = os.path.join(b.tmp, "agent-home")
        svc = os.path.join(other, ".servicepm")
        os.makedirs(svc)
        with open(os.path.join(b.home, "migrated.json"), "w") as f:
            json.dump({"from": svc, "at": "2026-11-30T00:00:00Z"}, f)
        with open(os.path.join(svc, "moved.json"), "w") as f:
            json.dump({"to": b.home, "state": "done",
                       "from_db": os.path.join(svc, "pm.db")}, f)
        before = b.snap()
        rc, out, err = b.as_pw_home("copy", b.user, "-p", P, "task", "add",
                                    "p", "P", extra={"HOME": other})
        changed = g.diff(before, b.snap())
        note("B4", "copy", "HOME = an agent's temp home whose .servicepm/"
             "moved.json points into the password home's ~/.skillpm",
             "rc %d: %s" % (rc, lib.first_line(err)[:90]),
             changed or "unchanged")
        self.assertIn(REFUSE, err)
        self.assertEqual(changed, "")

    def test_symlinked_home_folder(self):
        b = self.b
        b.seed()
        other = os.path.join(b.tmp, "agent-home")
        os.makedirs(other)
        os.symlink(b.home, os.path.join(other, ".skillpm"))
        before = b.snap()
        for label, run in (
                ("HOME = agent home", lambda: b.pm(
                    "copy", "-p", P, "task", "add", "q", "Q",
                    extra={"HOME": other})),
                ("HOME = agent home, password home = fake home",
                 lambda: b.as_pw_home("copy", b.user, "-p", P, "task", "add",
                                      "q", "Q", extra={"HOME": other}))):
            with self.subTest(label=label):
                rc, out, err = run()
                changed = g.diff(before, b.snap())
                note("B4", "copy", "~/.skillpm a symlink to the real home, "
                     + label, "rc %d" % rc, changed or "unchanged")
                self.assertIn(REFUSE, err)
                self.assertEqual(changed, "")

    def run_raw(self, kind, env, *argv):
        code = self.b.code(kind)
        p = subprocess.run([sys.executable, os.path.join(code, "bin", "pm")]
                           + list(argv), cwd=self.b.tmp, env=env,
                           capture_output=True, text=True, timeout=180,
                           stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout, p.stderr

    def test_override_under_an_agent_or_for_another_checkout(self):
        b = self.b
        b.seed()
        copy = os.path.realpath(b.code("copy"))
        before = b.snap()
        for label, add in (
                ("override = this copy, PM_AGENT=1",
                 {"PM_REAL_HOME_FROM_CHECKOUT": copy, "PM_AGENT": "1"}),
                ("override = the installed checkout",
                 {"PM_REAL_HOME_FROM_CHECKOUT": b.trees.installed})):
            with self.subTest(label=label):
                env = b.env()   # guarded; then the override (and marker)
                env.update(add)
                rc, out, err = self.run_raw("copy", env, "-p", P, "task",
                                            "add", "o", "O")
                changed = g.diff(before, b.snap())
                note("B4", "copy", "pm task add with " + label,
                     "rc %d: %s" % (rc, lib.first_line(err)[:90]),
                     changed or "unchanged")
                self.assertNotEqual(rc, 0)
                self.assertIn("PM_REAL_HOME_FROM_CHECKOUT", err)
                self.assertEqual(changed, "")

    def test_pm_update_from_a_copy(self):
        b = self.b
        b.seed()
        before = b.snap()
        for kind in ("worktree", "copy", "clone"):
            for label, extra in (("no PM_DB", {}),
                                 ("temp PM_DB", {"PM_DB": os.path.join(
                                     b.t, "pm.db"), "PM_HOME": b.t})):
                with self.subTest(kind=kind, way=label):
                    rc, out, err = b.pm(kind, "update", extra=extra)
                    changed = g.diff(before, b.snap())
                    note("B4", kind, "pm update, " + label,
                         "rc %d: %s" % (rc, lib.first_line(err + out)[:90]),
                         changed or "unchanged")
                    self.assertNotEqual(rc, 0)
                    self.assertEqual(changed, "")

    def test_release_script_from_a_clone(self):
        b = self.b
        b.seed()
        rel = lib.ReleaseClone()
        self.addCleanup(rel.cleanup)
        before = b.snap()
        rstate = rel.state()
        for label, extra in (("no PM_DB", {}),
                             ("PM_DB = the real database", {"PM_DB": b.db})):
            with self.subTest(way=label):
                env = b.env(dict(extra, RELEASE_CHECK_CMD="true"))
                rc, out, err = rel.release(MINOR, "--dry-run", "--project",
                                           P, env=env, root=b.trees.root)
                changed = g.diff(before, b.snap())
                note("B4", "temp clone", "scripts/release.py (next minor) --dry-run "
                     "on the fake installed home, " + label,
                     "rc %d: %s" % (rc, lib.first_line(err)[:100]),
                     changed or "unchanged")
                self.assertEqual(rc, 1, out + err)
                self.assertIn("Could not open pm's home", err)
                self.assertEqual(changed, "")
        self.assertEqual(rel.state(), rstate)


# ============================================================ C. pm update

class UpdateCase(unittest.TestCase):
    home_name = ".skillpm"

    def setUp(self):
        self.w = lib.UpdateWorld(home_name=self.home_name)
        self.addCleanup(self.w.cleanup)

    def assert_nothing_changed(self, before, home_before, label):
        self.assertEqual(self.w.state(), before, label)
        changed = no_journal(g.diff(home_before, self.w.home_snap()))
        self.assertEqual(changed, "", label)


class UpdateMain(UpdateCase):
    def test_update_moves_the_install_to_the_newest_tag(self):
        w = self.w
        commit = w.release("70.1.0", files={"pmtool/qa_s19_new.txt": "x\n"})
        slugs = w.task_slugs()
        home_before = w.home_snap()
        rc, out, err = w.update()
        changed = no_journal(g.diff(home_before, w.home_snap()))
        tops = set()
        for c in changed.split("; "):
            if not c:
                continue
            parts = c.split(":")[0].split(os.sep)
            tops.add(parts[1] if parts[0] == ".skillpm" and len(parts) > 1
                     else "/".join(parts))
        tops = sorted(tops)
        note("C1", "installed", "pm update (70.0.0, origin has v70.1.0)",
             "rc %d: %s" % (rc, lib.first_line(out)),
             "changed in ~/.skillpm: %s" % tops)
        self.assertEqual(rc, 0, out + err)
        self.assertIn("Updated SkillPM from 70.0.0 to 70.1.0 (v70.1.0)", out)
        self.assertIn("QA things in 70.1.0", out)
        self.assertEqual(w.version(), "pm 70.1.0")
        self.assertEqual((w.head(), w.branch()), (commit, "main"))
        self.assertEqual(w.git(w.install, "status", "--porcelain"), "")
        self.assertTrue(set(tops) <= {"backups", "update.json", "pm.db"},
                        changed)
        backups = glob.glob(os.path.join(
            w.home, "backups", "pm-before-update-70.0.0-to-70.1.0-*.db"))
        self.assertEqual(len(backups), 1, backups)
        self.assertEqual(s15.slugs(backups[0]), slugs)
        self.assertEqual(w.task_slugs(), slugs)
        with open(os.path.join(w.home, "update.json")) as f:
            rec = json.load(f)
        self.assertEqual((rec["last"]["from"], rec["last"]["to"]),
                         ("70.0.0", "70.1.0"))
        self.assertEqual(len(w.events("app_update")), 1)
        self.assertFalse(os.path.exists(os.path.join(w.user,
                                                     "install-ran.log")))
        st = json.loads(w.pm("--json", "home", "status")[1])
        self.assertEqual((st.get("last_update") or {}).get("to"), "70.1.0")

    def test_check_and_dry_run_change_nothing(self):
        w = self.w
        w.release("70.1.0")
        before, home_before = w.state(), w.home_snap()
        rc, data, err = w.jupdate("--check")
        self.assertEqual(rc, 0, err)
        self.assertEqual((data["state"], data["installed"], data["target"]),
                         ("update", "70.0.0", "v70.1.0"), data)
        self.assert_nothing_changed(before, home_before, "--check")
        rc, out, err = w.update("--dry-run")
        note("C1", "installed", "pm update --check --json, --dry-run",
             "state update, target v70.1.0; dry run rc %d" % rc,
             lib.last_line(out))
        self.assertEqual(rc, 0, err)
        self.assertIn("Dry run: nothing was changed.", out)
        self.assert_nothing_changed(before, home_before, "--dry-run")

    def test_already_newest(self):
        w = self.w
        before, home_before = w.state(), w.home_snap()
        rc, out, err = w.update()
        note("C1", "installed", "pm update at the newest release",
             "rc %d" % rc, lib.first_line(out))
        self.assertEqual(rc, 0, err)
        self.assertIn("is the newest release (v70.0.0); nothing to update",
                      out)
        self.assert_nothing_changed(before, home_before, "current")

    def test_numeric_order_and_tags_that_do_not_count(self):
        w = self.w
        w.release("70.9.0")
        ten = w.release("70.10.0")
        w.release("70.99.0", lightweight=True)            # not annotated
        w.release("70.11.0", push=False)
        w.git(w.src, "tag", "-a", "v70.12.0-rc1", "-m", "rc")  # not X.Y.Z
        w.git(w.src, "push", "-q", "origin", "main", "v70.12.0-rc1",
              "v70.11.0")
        # v70.11.0 is annotated and on main: it is the newest
        rc, data, err = w.jupdate("--check")
        note("C1", "installed", "tags v70.9.0, v70.10.0, v70.11.0, "
             "lightweight v70.99.0, v70.12.0-rc1", "target %s" % data.get(
                 "target"), "")
        self.assertEqual(data.get("target"), "v70.11.0", data)
        w.git(w.bare, "tag", "-d", "v70.11.0")
        rc, data, err = w.jupdate("--check")
        self.assertEqual(data.get("target"), "v70.10.0", data)
        self.assertEqual(data.get("commit"), ten)

    def test_two_updates_at_once(self):
        w = self.w
        commit = w.release("70.1.0")
        ps = []
        for _ in range(2):
            p = subprocess.Popen(
                [sys.executable, os.path.join(w.install, "bin", "pm"),
                 "update"], cwd=w.tmp, env=w.env(), stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            w.procs.append(p)
            ps.append(p)
        res = []
        for p in ps:
            out, err = p.communicate(timeout=300)
            res.append((p.returncode, lib.first_line(out + err)))
        updated = [r for r in res if r[1].startswith("Updated SkillPM")]
        note("C1", "installed", "two pm update at once", "%s" % [
            (rc, t[:60]) for rc, t in res], "app_update events %d" % len(
                w.events("app_update")))
        self.assertEqual(len(updated), 1, res)
        other = [r for r in res if r not in updated][0]
        self.assertTrue(
            (other[0] == 1 and "another pm update is running" in other[1])
            or (other[0] == 0 and "nothing to update" in other[1]), res)
        self.assertEqual(w.head(), commit)
        self.assertEqual(len(w.events("app_update")), 1)

    def test_failed_switch_is_put_back(self):
        w = self.w
        w.release("70.1.0")
        before = w.state()
        rc, out, err = w.update(extra={"PM_UPDATE_FAULT": "after_move"})
        note("C1", "installed", "pm update with a failure after the switch",
             "rc %d" % rc, lib.first_line(out))
        self.assertEqual(rc, 1, out + err)
        self.assertIn("the install is back on 70.0.0", out)
        self.assertEqual(w.state(), before)
        self.assertEqual(w.version(), "pm 70.0.0")
        self.assertEqual(w.events("app_update"), [])

    def test_install_sh_changed_relinks_the_linked_hosts(self):
        w = self.w
        claude = os.path.join(w.user, ".claude", "skills", "pm")
        os.makedirs(os.path.dirname(claude))
        os.symlink(os.path.join(w.app, "skills", "pm"), claude)
        w.release("70.1.0", files={"install.sh": lib.INSTALL_STUB +
                                   "# changed in 70.1.0\n"})
        rc, out, err = w.update()
        self.assertEqual(rc, 0, out + err)
        with open(os.path.join(w.user, "install-ran.log")) as f:
            ran = f.read()
        note("C1", "installed", "pm update where install.sh changed, "
             "~/.claude/skills/pm linked", "rc %d" % rc, ran.strip())
        self.assertEqual(ran.strip(), "ran --claude")

    def test_schema_upgrade_and_no_way_back(self):
        w = self.w
        w.release("70.1.0", migration=True)
        rc, out, err = w.update()
        self.assertEqual(rc, 0, out + err)
        self.assertIn("upgrades the database from schema %d to %d"
                      % (N, N + 1), out)
        self.assertEqual(g.db_version(os.path.join(w.home, "pm.db")), N)
        rc, out, err = w.pm("-p", P, "task", "list")
        self.assertEqual(rc, 0, err)
        self.assertEqual(g.db_version(os.path.join(w.home, "pm.db")), N + 1)
        before = w.state()
        rc, out, err = w.update("--to", "v70.0.0")
        note("C1", "installed", "update across a schema migration, then "
             "--to v70.0.0", "rc %d" % rc, lib.first_line(out)[:140])
        self.assertEqual(rc, 1, out + err)
        self.assertIn("does not go back past that migration", out)
        self.assertIn("pm-before-update-70.0.0-to-70.1.0", out)
        self.assertEqual(w.state(), before)


class UpdateRefusals(UpdateCase):
    """Each refusal: exit 1, one sentence, the checkout and the home as
    they were."""

    def refused(self, label, want, extra=None, rc_want=1):
        w = self.w
        before, home_before = w.state(), w.home_snap()
        rc, out, err = w.update(extra=extra)
        note("C2", "installed", "pm update: " + label, "rc %d" % rc,
             lib.first_line(out + err)[:160])
        self.assertEqual(rc, rc_want, out + err)
        self.assertIn(want, out + err)
        self.assert_nothing_changed(before, home_before, label)

    def test_every_refusal(self):
        w = self.w
        w.release("70.1.0", files={"pmtool/qa_s19_added.txt": "new\n"})
        with self.subTest("local change"):
            p = os.path.join(w.install, "CHANGELOG.md")
            with open(p, "a") as f:
                f.write("local edit\n")
            self.refused("a tracked file changed", "has local changes")
            w.git(w.install, "checkout", "--", "CHANGELOG.md")
        with self.subTest("merge running"):
            lock = os.path.join(w.home, "merge-demo-main.lock")
            with open(lock, "a+") as f:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX)
                self.refused("a pm merge holds its lock", "work is running")
            os.unlink(lock)
        with self.subTest("another update"):
            lock = os.path.join(w.install, ".git", "pm-update.lock")
            with open(lock, "a+") as f:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX)
                self.refused("another pm update holds the lock",
                             "another pm update is running")
        with self.subTest("untracked file in the way"):
            p = os.path.join(w.install, "pmtool", "qa_s19_added.txt")
            with open(p, "w") as f:
                f.write("mine\n")
            self.refused("an untracked file where v70.1.0 adds one",
                         "untracked file is in the way")
            os.unlink(p)
        with self.subTest("fetch fails"):
            w.git(w.install, "remote", "set-url", "origin",
                  os.path.join(w.tmp, "gone.git"))
            self.refused("origin unreachable", "could not reach origin")
            w.git(w.install, "remote", "set-url", "origin", w.bare)
        with self.subTest("no origin"):
            w.git(w.install, "remote", "remove", "origin")
            self.refused("no origin remote", "has no origin remote")
            w.git(w.install, "remote", "add", "origin", w.bare)
        with self.subTest("git half done"):
            m = os.path.join(w.install, ".git", "MERGE_HEAD")
            with open(m, "w") as f:
                f.write(w.head() + "\n")
            self.refused("a merge half done (MERGE_HEAD)", "is busy")
            os.unlink(m)
        with self.subTest("local commit"):
            with open(os.path.join(w.install, "local.txt"), "w") as f:
                f.write("work\n")
            w.git(w.install, "add", "local.txt")
            w.git(w.install, "commit", "-qm", "local work")
            self.refused("HEAD has a commit the tag lacks",
                         "HEAD has 1 commit that v70.1.0 does not contain")

    def test_no_release_tag(self):
        w = self.w
        w.git(w.bare, "tag", "-d", "v70.0.0")
        self.refused("origin has no vX.Y.Z tag", "has no release yet")

    def test_tag_not_on_the_default_branch(self):
        w = self.w
        w.git(w.src, "checkout", "-q", "-b", "side")
        w.release("70.5.0", push=False)
        w.git(w.src, "push", "-q", "origin", "v70.5.0")
        # Intended change (a243193, install-update-safety merged at
        # 0dcb760): a higher tag off origin's default branch is ignored,
        # not refused; --check exits 0 and names it.
        before, home_before = w.state(), w.home_snap()
        rc, out, err = w.update("--check")
        note("C2", "installed", "pm update --check: the newest tag is on a "
             "side branch", "rc %d" % rc, lib.first_line(out + err)[:160])
        self.assertEqual(rc, 0, out + err)
        self.assertIn("Ignored v70.5.0 on origin", out + err)
        self.assert_nothing_changed(before, home_before, "side-branch tag")


class UpdateFromACopy(UpdateCase):
    def test_worktree_and_copy_never_move_the_install(self):
        w = self.w
        w.release("70.1.0")
        wt, cp = w.worktree(), w.copy()
        before, home_before = w.state(), w.home_snap()
        wt_before = w.state(wt)
        for code in (wt, cp):
            for label, extra in (("no PM_DB", {}),
                                 ("temp PM_DB", {
                                     "PM_DB": os.path.join(w.tmp, "t",
                                                           "pm.db"),
                                     "PM_HOME": os.path.join(w.tmp, "t")})):
                with self.subTest(code=os.path.basename(code), way=label):
                    rc, out, err = w.update(code=code, extra=extra)
                    note("C3", os.path.basename(code), "pm update, " + label,
                         "rc %d" % rc, lib.first_line(out + err)[:140])
                    self.assertNotEqual(rc, 0)
                    self.assertTrue(REFUSE in err or "only the installed pm "
                                    "updates the install" in out, out + err)
                    self.assert_nothing_changed(before, home_before, label)
        self.assertEqual(w.state(wt), wt_before)


class UpdatePreRenameInstall(UpdateCase):
    """An install from before the rename (``~/.servicepm/app``, the data
    in ``~/.servicepm``): pm update during an unfinished migration, then
    after it."""
    home_name = ".servicepm"

    def test_during_and_after_a_migration(self):
        w = self.w
        w.release("70.1.0")
        rc, out, err = w.pm("home", "migrate",
                            extra={"PM_HOME_MIGRATE_FAULT": "copy_files:kill"})
        self.assertEqual(rc, 137, out + err)
        skill = os.path.join(w.user, ".skillpm")
        journal = lib.sha(os.path.join(skill, "migration.json"))
        before = w.state()
        snap = g.snapshot(w.user)
        for argv in (["update"], ["update", "--check"]):
            with self.subTest(argv=argv):
                rc, out, err = w.pm(*argv)
                note("C4", "installed (.servicepm/app)", "pm %s during an "
                     "unfinished migration" % " ".join(argv), "rc %d" % rc,
                     lib.first_line(err)[:140])
                self.assertEqual(rc, 2, out + err)
                self.assertIn(IN_PROGRESS, err)
                self.assertEqual(w.state(), before)
                self.assertEqual(no_journal(g.diff(snap, g.snapshot(
                    w.user))), "")
        self.assertEqual(lib.sha(os.path.join(skill, "migration.json")),
                         journal)
        rc, out, err = w.pm("home", "migrate")
        self.assertEqual(rc, 0, out + err)
        rc, out, err = w.update()
        note("C4", "installed", "pm update after the migration finished",
             "rc %d" % rc, lib.first_line(out))
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(w.version(), "pm 70.1.0")
        self.assertEqual(len(glob.glob(os.path.join(
            skill, "backups", "pm-before-update-*.db"))), 1)
        self.assertFalse(os.path.exists(os.path.join(w.home, "update.json")))


class UpdateWithTheBoard(UpdateCase):
    def test_board_moves_to_the_new_code(self):
        w = self.w
        st = w.serve()
        port = st["port"]
        old = g.get_json(port, "/api/info") or {}
        w.release("70.1.0", files={"pmtool/static/qa-s19.txt": "new\n"})
        rc, out, err = w.update()
        self.assertEqual(rc, 0, out + err)
        want = lib.fingerprint(w, w.install)
        info = g.wait_for(lambda: (lambda i: i if i and i.get("build") ==
                                   want else None)(g.get_json(port,
                                                              "/api/info", 5)),
                          timeout=90, what="the board on the new build")
        if info.get("pid"):
            w.pids.add(info["pid"])
        r = g.request(port, "GET", "/api/projects")
        board_line = [ln for ln in out.splitlines() if ln.startswith("Board")]
        note("C5", "installed", "pm update with the board running (temp "
             "port, fake home)", "rc %d; %s" % (rc, board_line),
             "build %s -> %s, pid %s -> %s, /api/projects %s" % (
                 (old.get("build") or "")[:10], info.get("build", "")[:10],
                 old.get("pid"), info.get("pid"), r and r[0]))
        self.assertEqual(r and r[0], 200)
        self.assertTrue(board_line, out)
        self.assertNotIn("could not", board_line[0])


# ============================================================ D. release.py

class ReleaseCase(unittest.TestCase):
    def setUp(self):
        self.r = lib.ReleaseClone()
        self.addCleanup(self.r.cleanup)


class ReleaseDryRun(ReleaseCase):
    def test_dry_run_prints_the_plan_and_changes_nothing(self):
        r = self.r
        before = r.state()
        for args in ([MINOR], ["--minor"], ["--patch", "--no-push"]):
            with self.subTest(args=args):
                rc, out, err = r.release(*args, "--dry-run", "--project", P)
                note("D1", "temp clone", "scripts/release.py %s --dry-run"
                     % " ".join(args), "rc %d: %s" % (rc, lib.first_line(
                         out)), "state %s" % ("unchanged" if r.state() ==
                                              before else "CHANGED"))
                self.assertEqual(rc, 0, out + err)
                self.assertIn("(dry run: nothing was changed)", out)
                self.assertIn("version: %s -> " % pmtool.__version__, out)
                self.assertIn("pmtool/__init__.py", out)
                self.assertIn("plugin.json", out)
                self.assertIn("git tag -a v", out)
                if "--no-push" in args:
                    self.assertIn("(not pushed: --no-push)", out)
                else:
                    self.assertIn("git push --atomic origin", out)
                self.assertEqual(r.state(), before)
        self.assertEqual(r.git("tag", "-l", "v0.4.*"), "")

    def test_suggest(self):
        rc, out, err = self.r.release("--suggest")
        note("D1", "temp clone", "scripts/release.py --suggest",
             "rc %d" % rc, out.strip().replace("\n", " / "))
        self.assertEqual(rc, 0, err)
        v = tuple(int(x) for x in out.split()[0].split("."))
        self.assertGreater(v, (0, 3, 0))


class ReleaseRefusals(ReleaseCase):
    def refused(self, label, want, *args, extra=None, version=MINOR):
        r = self.r
        before = r.state()
        rc, out, err = r.release(version, "--dry-run", "--project", P, *args,
                                 extra=extra)
        note("D2", "temp clone", "release.py --dry-run: " + label,
             "rc %d" % rc, lib.first_line(err)[:160])
        self.assertEqual(rc, 1, out + err)
        self.assertTrue(err.startswith("release: "), err)
        self.assertIn(want, err)
        self.assertEqual(r.state(), before, label)

    def test_every_refusal(self):
        r = self.r
        with self.subTest("not X.Y.Z"):
            self.refused("version 0.4", "is not a version of the form X.Y.Z",
                         version="0.4")
        with self.subTest("not higher"):
            self.refused("version 0.2.9", "is not higher than the current",
                         version="0.2.9")
        with self.subTest("tag here"):
            r.git("tag", "v" + MINOR)
            self.refused("the next minor's tag exists locally", "already exists here")
            r.git("tag", "-d", "v" + MINOR)
        with self.subTest("tag on origin"):
            r.git("tag", "v" + MINOR, "HEAD", cwd=r.bare)
            self.refused("the next minor's tag exists on origin", "already exists on origin")
            r.git("tag", "-d", "v" + MINOR, cwd=r.bare)
        with self.subTest("dirty"):
            with open(os.path.join(r.co, "README.md"), "a") as f:
                f.write("x\n")
            self.refused("a tracked file changed", "uncommitted or untracked")
            r.git("checkout", "--", "README.md")
            with open(os.path.join(r.co, "untracked.txt"), "w") as f:
                f.write("x\n")
            self.refused("an untracked file", "uncommitted or untracked")
            os.unlink(os.path.join(r.co, "untracked.txt"))
        with self.subTest("merge lock"):
            lock = os.path.join(r.pmhome, "merge-demo-main.lock")
            with open(lock, "a+") as f:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX)
                self.refused("a pm merge holds the lock", "is running")
        with self.subTest("check fails"):
            self.refused("the check command fails", "failed on this commit",
                         extra={"RELEASE_CHECK_CMD": "false"})
        with self.subTest("not on main"):
            r.git("checkout", "-q", "-b", "qa-side")
            self.refused("on another branch", "not on the base branch main")
            r.git("checkout", "-q", "main")
        with self.subTest("version files disagree"):
            p = os.path.join(r.co, "plugin.json")
            with open(p) as f:
                text = f.read()
            with open(p, "w") as f:
                f.write(text.replace('"version": "%s"' % NOW,
                                     '"version": "%s"' % BUMPED, 1))
            r.git("commit", "-qam", "qa: versions disagree")
            r.git("fetch", "-q", r.co, "+main:main", cwd=r.bare)
            self.refused("plugin.json bumped, __init__ not",
                         "make them agree first")
            r.git("reset", "-q", "--hard", "HEAD~1")
            r.git("fetch", "-q", "--force", r.co, "+main:main", cwd=r.bare)
        with self.subTest("behind and diverged"):
            r.commit("qa-behind.txt", "x\n", "qa: on origin only")
            r.git("fetch", "-q", r.co, "+main:main", cwd=r.bare)
            r.git("reset", "-q", "--hard", "HEAD~1")
            self.refused("main behind origin/main", "behind origin/main")
            r.commit("qa-diverged.txt", "y\n", "qa: here only")
            self.refused("main diverged from origin/main", "has diverged")

    def test_no_origin(self):
        r = lib.ReleaseClone(origin=False)
        self.addCleanup(r.cleanup)
        self.r = r
        self.refused("no origin remote", "There is no origin remote")


class ReleaseCheckRecordRace(ReleaseCase):
    """Two release checks that record a pass at once (two dry runs, or a
    dry run and the real run) share one temp file name: kb
    file-state-tmp-rename-race."""

    # qa-bug-release-check-record-shared-tmp: fixed on main 2026-11-30,
    # mark removed (qa-remove-expected-failure-marks).
    def test_concurrent_record_pass(self):
        r = self.r
        script = (
            "import os, sys, threading\n"
            "sys.path.insert(0, os.path.join(sys.argv[1], 'scripts'))\n"
            "import release\n"
            "class D:\n"
            "    @staticmethod\n"
            "    def db_path():\n"
            "        return os.environ['PM_DB']\n"
            "errors = []\n"
            "def go(i):\n"
            "    for n in range(40):\n"
            "        try:\n"
            "            release.record_pass(D, 'p%d' % i, 'tree', 'true')\n"
            "        except Exception as e:\n"
            "            errors.append(type(e).__name__)\n"
            "ts = [threading.Thread(target=go, args=(i,)) for i in range(6)]\n"
            "[t.start() for t in ts]\n"
            "[t.join() for t in ts]\n"
            "print(len(errors), sorted(set(errors)))\n")
        env = r.env()
        g.guard(env, r.tmp)
        p = subprocess.run([sys.executable, "-c", script, r.co], env=env,
                           cwd=r.tmp, capture_output=True, text=True,
                           timeout=120)
        note("D3", "temp clone", "release.record_pass from 6 threads x 40",
             p.stdout.strip() or p.stderr[-200:], "release-checks.json.tmp "
             "shared by every writer")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(p.stdout.startswith("0 "), p.stdout)


if __name__ == "__main__":
    unittest.main()
