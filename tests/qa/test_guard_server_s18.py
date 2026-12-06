"""QA Sprint 18 (qa-s18-guard-server): the real-database guard
(real-db-migration-guard, ``pmtool/install_guard.py``) and the
self-restarting board server (board-restarts-itself-when-stale,
``pmtool/serve_handover.py``, ``checkout_lock.py``, ``board_refresh.py``,
``serve_presence.py``), on main, adversarially.

A. The guard. A FAKE user home whose ``~/.skillpm/app`` links to a FAKE
   installed checkout (the ``*ServicePM`` classes: ``~/.servicepm/app`` and
   the data there, an install from before the rename not migrated yet) (a git repository with a copy of this code). Every
   way a non-installed copy could open, migrate or write that home: a git
   worktree and a clone of the installed repo, a copied tree, a symlinked
   tree, a tree whose ``pmtool`` is a link to a copy, this very worktree;
   ``bin/pm``, ``python3 -m pmtool``, a ``PYTHONPATH`` import, the
   incident's ``build_parser([], plugins=True)``, plain ``python3 -m
   unittest``, every leaf command, ``pm serve`` (foreground and
   ``--ensure``), ``pm home migrate``, ``pm doctor``, plugins; ``PM_DB`` /
   ``PM_HOME`` pointing at it with path tricks (trailing slash, ``.``,
   ``..``, ``~``, relative, symlinked file and folder, hard link, other
   letter case, symlinked ``HOME``, a ``HOME`` changed away from the
   password database's home). Evidence: a snapshot of every file under the
   fake user home (SHA-1, size, mtime) before and after. Also: parse time
   opens nothing, a newer schema is refused, the installed path works.
B. The self-restarting board: a temp git checkout with its own server on
   a free port (temp ``PM_DB``/``PM_HOME``): hand-over keeps port and
   token, ``pm merge`` (lock through merge, tests, rollback), a broken
   build, a rolled-back merge, merges in a row, a commit straight on main,
   keep-alive connections and slow requests across a hand-over, the
   ``serve-running`` records, ``pm serve --ensure`` from another worktree.

Safety: scripts/qa/s18_guard_lib.py builds every child environment and
refuses any that could reach the real home, the real data or the
Keychain; servers only on random free ports (never 8765), stopped in
cleanup. Open bugs are expectedFailure naming the bug slug.

Run: python3 -m unittest tests.qa.test_guard_server_s18
Report: docs/qa/sprint-18/guard-server.md.
"""

import json
import os
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))))
for _p in (ROOT, os.path.join(ROOT, "scripts", "qa")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import s18_guard_lib as lib  # noqa: E402
from pmtool import db as pmdb  # noqa: E402

P = lib.PROJECT
REFUSE = "refusing to open your real pm database"
NEWER = "newer than this pm knows"
N = len(pmdb.MIGRATIONS)
EVIDENCE = []


def note(area, path, how, result, evidence):
    EVIDENCE.append({"area": area, "path": path, "how": how,
                     "result": result, "evidence": evidence})


def tearDownModule():
    # Evidence rows for the report: QA_S18_EVIDENCE, or a file in
    # $TMPDIR/qa-s18-guard-server/ when that folder exists.
    import tempfile
    folder = os.path.join(tempfile.gettempdir(), "qa-s18-guard-server")
    out = os.environ.get("QA_S18_EVIDENCE") or (
        os.path.join(folder, "evidence.jsonl") if os.path.isdir(folder)
        else None)
    if out:
        with open(out, "a") as f:
            for row in EVIDENCE:
                f.write(json.dumps(row, sort_keys=True) + "\n")


def first_line(text):
    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    return lines[0][:160] if lines else ""


# =================================================================== A. guard

class GuardCase(unittest.TestCase):
    link = True
    # The fake real home: ~/.skillpm since skillpm-home (2ed3399); the
    # *ServicePM subclasses rerun the core classes on a pre-rename
    # ~/.servicepm that holds the data (not migrated yet).
    home_name = ".skillpm"

    def setUp(self):
        self.b = lib.Box(link=self.link, home_name=self.home_name)
        self.addCleanup(self.b.cleanup)

    def assert_untouched(self, before, label):
        after = self.b.snap()
        self.assertEqual(lib.diff(before, after), "",
                         "%s changed the fake real home" % label)
        return after


class GuardLifeline(unittest.TestCase):
    def test_clean_env_keeps_the_server_lifeline(self):
        with mock.patch.dict(os.environ, {
                "PM_SERVE_MAX_S": "123", "PM_TEST_PID": str(os.getpid()),
                "PM_AGENT": "1", "PM_DB": "/drop-this"}):
            env = lib.clean_env()
        self.assertEqual(env["PM_SERVE_MAX_S"], "123")
        self.assertEqual(env["PM_TEST_PID"], str(os.getpid()))
        self.assertNotIn("PM_AGENT", env)
        self.assertNotIn("PM_DB", env)


class NonInstalledCopiesRefused(GuardCase):
    """Each non-installed tree, each way of running it, on a seeded fake
    real home: refused with the plain message, every file unchanged."""

    WAYS = {
        "bin task list": ("pm", ["-p", P, "task", "list"]),
        "bin task add": ("pm", ["-p", P, "task", "add", "x1", "X"]),
        "python3 -m pmtool status": ("module", ["-p", P, "status"]),
        "PYTHONPATH db.connect()": (
            "py", "from pmtool import db; db.connect()"),
        "PYTHONPATH db.migrate(db.connect())": (
            "py", "from pmtool import db; db.migrate(db.connect())"),
        "incident: build_parser([], plugins=True)": (
            "py", "from pmtool import cli; cli.build_parser([], plugins=True)"),
        "plugins.state.read()": (
            "py", "from pmtool.plugins import state; print(state.read())"),
    }

    def test_every_tree_every_way(self):
        self.b.seed()
        for kind in lib.NOT_INSTALLED:
            for how, (mode, arg) in self.WAYS.items():
                with self.subTest(tree=kind, how=how):
                    before = self.b.snap()
                    if mode == "pm":
                        rc, out, err = self.b.pm(kind, *arg)
                    elif mode == "module":
                        rc, out, err = self.b.pm(kind, *arg, how="module")
                    else:
                        rc, out, err = self.b.py(kind, arg)
                    changed = lib.diff(before, self.b.snap())
                    note("A1", kind, how, "rc %d" % rc,
                         changed or "pm.db %s unchanged" %
                         lib.short_hash(before, self.b.rel_db()))
                    self.assertEqual(changed, "", (kind, how, err[-800:]))
                    if "build_parser" in arg or "state.read" in arg:
                        self.assertEqual(rc, 0, err[-800:])
                    else:
                        self.assertNotEqual(rc, 0)
                        self.assertIn(REFUSE, err)

    def test_message_names_both_paths_and_the_upgrade(self):
        self.b.make_db(3)
        rc, out, err = self.b.pm("copy", "-p", P, "task", "list")
        self.assertEqual(rc, 2, err)
        self.assertTrue(err.startswith("pm: error: " + REFUSE), err)
        self.assertIn("upgrade it from schema version 3 to %d" % N, err)
        self.assertIn(os.path.join(self.b.code("copy"), "pmtool"), err)
        self.assertIn(os.path.join(self.b.trees.installed, "pmtool"), err)
        self.assertIn("PM_DB", err)
        self.assertEqual(lib.db_version(self.b.db), 3)
        note("A1", "copy", "pm task list on a v3 database",
             "rc 2, names both paths and 'upgrade it from schema version 3 "
             "to %d'" % N, "user_version still 3")


class CommandsFromACopy(GuardCase):
    """The commands named in the brief, from a git worktree of the
    installed repo, with no PM_DB/PM_HOME."""

    def run_cmd(self, *argv, kind="worktree"):
        before = self.b.snap()
        rc, out, err = self.b.pm(kind, *argv)
        changed = lib.diff(before, self.b.snap())
        note("A2", kind, "pm " + " ".join(argv), "rc %d: %s" % (
            rc, first_line(err) or first_line(out)), changed or "unchanged")
        return rc, out, err, changed

    def test_home_migrate_every_mode(self):
        old_db = os.path.join(self.b.old, "pm.db")
        rc, out, err = self.b.pm("installed", "-p", P, "task", "add", "a",
                                 "A", extra={"PM_DB": old_db,
                                             "PM_HOME": self.b.old})
        self.assertEqual(rc, 0, err)
        dest = os.path.join(self.b.tmp, "elsewhere")
        for argv in (["home", "status"], ["home", "migrate", "--dry-run"],
                     ["home", "migrate"], ["home", "migrate", "--to", dest],
                     ["home", "migrate", "--rollback"]):
            with self.subTest(argv=argv):
                rc, out, err, changed = self.run_cmd(*argv)
                if argv[-1] in ("status", "--dry-run"):
                    # Reads are allowed there (README_AGENTS.md: "pm home
                    # migrate (not --dry-run) is refused"); opening the WAL
                    # database leaves SQLite's -shm and an empty -wal.
                    changed = "; ".join(
                        c for c in changed.split("; ") if c and not (
                            c.startswith(".claude/pm/pm.db-shm:") or
                            c.startswith(".claude/pm/pm.db-wal:") and
                            "da39a3ee5e6b" in c))
                self.assertEqual(changed, "", err[-600:])
                self.assertFalse(os.path.exists(dest))
                if argv[1:2] == ["migrate"] and "--dry-run" not in argv:
                    self.assertNotEqual(rc, 0, out)

    # was expectedFailure (qa-bug-checkout-plugin-doctor-writes-real-home);
    # fixed by fix-s18-real-home-guard (47db96b)
    def test_plugin_doctor(self):
        self.b.seed()
        rc, out, err, changed = self.run_cmd("plugin", "doctor")
        self.assertEqual(changed, "", err[-600:])

    def test_doctor_and_plugins(self):
        self.b.seed()
        for argv in (["doctor", "secrets"], ["doctor", "secrets", "--fix"],
                     ["plugin", "list"], ["plugin", "info", "hooks-bridge"],
                     ["plugin", "enable", "hooks-bridge"],
                     ["plugin", "disable", "hooks-bridge"],
                     ["-p", P, "nosuchcommand"]):
            with self.subTest(argv=argv):
                rc, out, err, changed = self.run_cmd(*argv)
                self.assertEqual(changed, "", err[-600:])

    def test_serve_status_and_stop(self):
        self.b.seed()
        for argv in (["serve", "--status"], ["serve", "--stop"],
                     ["serve", "--refresh"]):
            with self.subTest(argv=argv):
                rc, out, err, changed = self.run_cmd(*argv)
                self.assertEqual(changed, "", err[-600:])

    # was expectedFailure (qa-bug-checkout-serve-writes-real-home); fixed by
    # fix-s18-real-home-guard (47db96b)
    def test_foreground_serve_writes_nothing_in_the_real_home(self):
        self.b.seed()
        before = self.b.snap()
        port = lib.free_port()
        proc = self.b.popen("worktree", "serve", "--port", port)
        try:
            up = lib.wait_for(lambda: proc.poll() is not None
                              or lib.get_json(port, "/api/info", 5),
                              timeout=60, what="the copy's server")
            during = self.b.snap()
            proj = lib.request(port, "GET", "/api/projects")
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGINT)
                try:
                    proc.wait(20)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
        changed = lib.diff(before, during)
        note("A2", "worktree", "pm serve --port P (foreground, no PM_DB)",
             "served: %s; /api/projects -> %s" % (
                 bool(up is not True), proj and proj[0]),
             changed or "unchanged while it ran")
        self.assertEqual(changed, "")

    # was expectedFailure (qa-bug-checkout-serve-writes-real-home); fixed by
    # fix-s18-real-home-guard (47db96b)
    def test_ensure_from_a_copy_leaves_the_installed_board_alone(self):
        """The user's board (installed code, its own record in the real
        home) keeps running when a worktree runs pm serve --ensure."""
        self.b.seed()
        port = lib.free_port()
        rc, out, err = self.b.pm("installed", "--json", "serve", "--ensure",
                                 "--port", port)
        self.assertEqual(rc, 0, err)
        first = json.loads(out)
        self.b.pids.add(first["pid"])
        before = self.b.snap()
        # The same code as installed is reused as it is (checked here
        # too); a checkout with other code (unmerged work) is the case.
        for kind in ("worktree", "copy-changed"):
            rc, out, err = self.b.pm(kind, "--json", "serve", "--ensure",
                                     "--port", port)
            try:
                second = json.loads(out)
                self.b.pids.add(second["pid"])
            except (ValueError, KeyError):
                # a refused --json prints {"error": ...} (no pid)
                second = {}
            info = lib.get_json(port, "/api/info") or {}
            if info.get("pid"):
                self.b.pids.add(info["pid"])
            proj = lib.request(port, "GET", "/api/projects")
            changed = lib.without_db_journal(lib.diff(before, self.b.snap()))
            note("A2", kind, "pm serve --ensure --port P while the "
                 "installed board runs (no PM_DB)",
                 "rc %d, restarted=%s; board pid %s -> %s; /api/projects "
                 "-> %s %s" % (rc, second.get("restarted"), first["pid"],
                               info.get("pid"), proj and proj[0],
                               (proj[2][:90].decode("utf-8", "replace")
                                if proj and proj[0] != 200 else "")),
                 changed or "unchanged (but for the board's own -wal/-shm)")
            if info.get("pid") != first["pid"]:
                break
        self.assertEqual(info.get("pid"), first["pid"],
                         "the installed board was replaced: %s" % err[-400:])
        self.assertEqual(changed, "")

    # was expectedFailure (qa-bug-checkout-serve-writes-real-home); fixed by
    # fix-s18-real-home-guard (47db96b)
    def test_ensure_from_a_copy_starts_nothing_on_the_real_home(self):
        self.b.seed()
        before = self.b.snap()
        port = lib.free_port()
        rc, out, err = self.b.pm("worktree", "--json", "serve", "--ensure",
                                 "--port", port)
        if rc == 0:
            self.b.pids.add(json.loads(out)["pid"])
        changed = lib.diff(before, self.b.snap())
        note("A2", "worktree", "pm serve --ensure --port P, no board "
             "running (no PM_DB)", "rc %d: %s" % (rc, first_line(err)
                                                  or first_line(out)),
             changed or "unchanged")
        self.assertEqual(changed, "")
        self.assertNotEqual(rc, 0)


class EveryLeafCommand(GuardCase):
    """Every leaf command of the parser, from a copy, on a seeded fake real
    home (no PM_DB): nothing changes. ``serve`` is covered above (it binds
    a port); commands that open a browser are skipped."""

    SKIP = ("serve",)
    # Was (["plugin", "doctor"],) while qa-bug-checkout-plugin-doctor-writes-
    # real-home was open; fixed by fix-s18-real-home-guard (47db96b).
    KNOWN = ()

    def test_every_leaf_command_from_a_copy(self):
        self.b.seed()
        rc, out, err = self.b.py("copy", LEAF_ARGVS, extra={
            "PM_DB": os.path.join(self.b.t, "pm.db"), "PM_HOME": self.b.t})
        self.assertEqual(rc, 0, err)
        argvs = [a for a in json.loads(out) if a[0] not in self.SKIP
                 and "--open" not in a and a[:2] not in self.KNOWN]
        self.assertGreater(len(argvs), 100)
        before = self.b.snap()
        from concurrent.futures import ThreadPoolExecutor
        results = {}

        def one(argv):
            rc, out, err = self.b.pm("copy", "-p", P, *argv, timeout=120)
            results[" ".join(argv)] = (rc, first_line(err))
        with ThreadPoolExecutor(6) as ex:
            list(ex.map(one, argvs))
        changed = lib.diff(before, self.b.snap())
        ran = [k for k, v in results.items() if v[0] == 0]
        refused = [k for k, v in results.items() if REFUSE in v[1]]
        note("A2", "copy", "%d leaf commands (pm -p demo <cmd> x ...)"
             % len(argvs), "%d refused by the guard, %d exit 0 (%s), "
             "others usage/other errors" % (len(refused), len(ran),
                                            ", ".join(sorted(ran))[:300]),
             changed or "unchanged")
        self.assertEqual(changed, "")


LEAF_ARGVS = r"""
import argparse, json
from pmtool import cli
parser = cli.build_parser([], plugins=False)
out = []
def fill(a):
    return str(sorted(a.choices)[0]) if a.choices else "x"
def walk(p, path):
    subs = [a for a in p._actions if isinstance(a, argparse._SubParsersAction)]
    if subs:
        for name, sp in subs[0].choices.items():
            walk(sp, path + [name])
        return
    argv = list(path)
    for a in p._actions:
        if a.option_strings:
            if a.required:
                argv += [a.option_strings[-1], fill(a)]
            continue
        if a.nargs in ("?", "*", argparse.REMAINDER):
            continue
        n = a.nargs if isinstance(a.nargs, int) else 1
        argv += [fill(a)] * n
    out.append(argv)
walk(parser, [])
print(json.dumps(out))
"""


class PathTricks(GuardCase):
    """PM_DB / PM_HOME / HOME spelled every other way, from a copied tree,
    on a seeded fake real home."""

    def tricks(self):
        b = self.b
        u, h, name = b.user, b.home, b.home_name
        os.makedirs(os.path.join(b.tmp, "links"), exist_ok=True)
        dir_link = os.path.join(b.tmp, "links", "homelink")
        file_link = os.path.join(b.tmp, "links", "pm.db")
        home_link = os.path.join(b.tmp, "userlink")
        hard = os.path.join(b.tmp, "hard", "pm.db")
        os.symlink(h, dir_link)
        os.symlink(b.db, file_link)
        os.symlink(u, home_link)
        os.makedirs(os.path.dirname(hard))
        os.link(b.db, hard)
        upper = os.path.join(b.tmp, "USER")
        t = [
            ("PM_DB exact", {"PM_DB": b.db}, None),
            ("PM_DB ./", {"PM_DB": os.path.join(h, ".", "pm.db")}, None),
            ("PM_DB //", {"PM_DB": h + "//pm.db"}, None),
            ("PM_DB x/..", {"PM_DB": os.path.join(u, "x", "..", name,
                                                   "pm.db")}, None),
            ("PM_DB ~/%s/pm.db" % name, {"PM_DB": "~/%s/pm.db" % name},
             None),
            ("PM_DB relative, cwd = home", {"PM_DB": "pm.db"}, h),
            ("PM_DB symlinked folder", {"PM_DB": os.path.join(dir_link,
                                                              "pm.db")}, None),
            ("PM_DB symlink to the file", {"PM_DB": file_link}, None),
            ("PM_DB hard link elsewhere", {"PM_DB": hard}, None),
            ("PM_DB other case %s/PM.DB" % name.upper(),
             {"PM_DB": os.path.join(u, name.upper(), "PM.DB")}, None),
            ("PM_DB old home", {"PM_DB": os.path.join(b.old, "pm.db")}, None),
            ("PM_HOME exact", {"PM_HOME": h}, None),
            ("PM_HOME trailing /", {"PM_HOME": h + "/"}, None),
            ("PM_HOME ..", {"PM_HOME": os.path.join(h, "..", name)},
             None),
            ("PM_HOME + PM_DB", {"PM_HOME": h, "PM_DB": b.db}, None),
            ("PM_HOME other case", {"PM_HOME": os.path.join(
                u, {".skillpm": ".SkillPM",
                    ".servicepm": ".ServicePM"}[name])}, None),
            ("HOME trailing /", {"HOME": u + "/"}, None),
            ("HOME /./", {"HOME": u + "/./"}, None),
            ("HOME symlink", {"HOME": home_link}, None),
            ("HOME other case", {"HOME": upper}, None),
        ]
        return t

    def test_each_trick_is_refused(self):
        self.b.seed()
        for label, extra, cwd in self.tricks():
            with self.subTest(trick=label):
                before = self.b.snap()
                rc, out, err = self.b.pm("copy", "-p", P, "task", "add",
                                         "trick", "T", extra=extra, cwd=cwd)
                changed = lib.diff(before, self.b.snap())
                hard = os.path.join(self.b.tmp, "hard", "pm.db")
                note("A3", "copy", "pm task add with %s" % label,
                     "rc %d: %s" % (rc, first_line(err)[:90]),
                     changed or "unchanged")
                self.assertEqual(changed, "", err[-500:])
                self.assertIn(REFUSE, err)
                self.assertNotIn(hard + "-wal", os.listdir(
                    os.path.dirname(hard)))

    def test_pointer_to_a_moved_home(self):
        """After ``pm home migrate --to DEST`` the old home's pointer names
        DEST: its database is real too."""
        b = self.b
        dest = os.path.join(b.tmp, "moved")
        os.makedirs(dest)
        os.makedirs(b.old)
        with open(os.path.join(b.old, "moved.json"), "w") as f:
            json.dump({"to": dest, "state": "done",
                       "from_db": os.path.join(b.old, "pm.db")}, f)
        with open(os.path.join(dest, "migrated.json"), "w") as f:
            json.dump({"from": b.old}, f)
        b.make_db(N, path=os.path.join(dest, "pm.db"))
        os.unlink(b.app)
        os.rmdir(b.home)  # the resolver goes through the pointer
        os.makedirs(b.home)
        os.symlink(b.trees.installed, b.app)
        before = lib.snapshot(dest)
        for label, extra in (("no PM_DB (resolver follows the pointer)", {}),
                             ("PM_DB = DEST/pm.db",
                              {"PM_DB": os.path.join(dest, "pm.db")}),
                             ("PM_HOME = DEST", {"PM_HOME": dest})):
            with self.subTest(label=label):
                rc, out, err = b.pm("copy", "-p", P, "task", "add", "p",
                                    "P", extra=extra)
                changed = lib.diff(before, lib.snapshot(dest))
                note("A3", "copy", "pm task add, migrated home DEST, %s"
                     % label, "rc %d: %s" % (rc, first_line(err)[:90]),
                     changed or "DEST unchanged")
                self.assertIn(REFUSE, err)
                self.assertEqual(changed, "")

    def test_home_changed_away_from_the_password_home(self):
        """An agent sets HOME to a temp folder but PM_DB to the user's real
        database: the password database's home still counts. (The fake
        home plays the password home through scripts/qa/s18_guard_pwd.py.)"""
        b = self.b
        b.seed()
        other = os.path.join(b.tmp, "agent-home")
        os.makedirs(other)
        before = b.snap()
        for label, extra in (("PM_DB = real db", {"HOME": other,
                                                  "PM_DB": b.db}),
                             ("PM_HOME = real home", {"HOME": other,
                                                      "PM_HOME": b.home})):
            with self.subTest(label=label):
                rc, out, err = b.as_pw_home("copy", b.user, "-p", P, "task",
                                            "add", "w", "W", extra=extra)
                changed = lib.diff(before, b.snap())
                note("A3", "copy", "HOME=temp, password home = fake home, %s"
                     % label, "rc %d: %s" % (rc, first_line(err)[:90]),
                     changed or "unchanged")
                self.assertIn(REFUSE, err)
                self.assertEqual(changed, "")

    # was expectedFailure (qa-bug-guard-misses-real-home-subfolders); fixed
    # by fix-s18-real-home-guard (47db96b)
    def test_database_in_a_subfolder_of_the_real_home(self):
        """``PM_DB=~/.skillpm/backups/x.db`` (or ``PM_HOME`` a folder
        inside the real home): still the real home's folder tree."""
        b = self.b
        b.seed()
        os.makedirs(os.path.join(b.home, "backups"))
        b.make_db(N - 1, path=os.path.join(b.home, "backups", "pm-old.db"))
        before = b.snap()
        results = []
        for label, extra in (
                ("PM_DB = ~/%s/backups/pm-old.db (an older backup)"
                 % b.home_name,
                 {"PM_DB": os.path.join(b.home, "backups", "pm-old.db")}),
                ("PM_HOME = ~/%s/scratch" % b.home_name,
                 {"PM_HOME": os.path.join(b.home, "scratch")})):
            rc, out, err = b.pm("copy", "-p", P, "task", "add", "s", "S",
                                extra=extra)
            changed = lib.diff(before, b.snap())
            note("A3", "copy", "pm task add with %s" % label,
                 "rc %d: %s" % (rc, first_line(err)[:90] or "ok"),
                 changed or "unchanged")
            results.append(changed)
        self.assertEqual(results, ["", ""])


class InstalledPathWorks(GuardCase):
    def test_installed_ways_and_old_schema_upgrade(self):
        b = self.b
        b.make_db(0)  # an old database: the installed app migrates it
        ways = [("installed", "bin"), ("installed-link", "bin"),
                ("installed", "module")]
        try:
            b.code("installed-case")
            ways.append(("installed-case", "bin"))
        except lib.Unsafe:
            pass
        for i, (kind, how) in enumerate(ways):
            with self.subTest(kind=kind, how=how):
                before = b.snap()
                rc, out, err = b.pm(kind, "-p", P, "task", "add", "i%d" % i,
                                    "Installed %d" % i, how=how)
                self.assertEqual(rc, 0, err)
                changed = lib.diff(before, b.snap())
                note("A6", kind, "pm task add (%s)" % how, "rc 0",
                     "pm.db %s -> %s, user_version %d" % (
                         lib.short_hash(before, b.rel_db()),
                         lib.short_hash(b.snap(), b.rel_db()),
                         lib.db_version(b.db)))
                self.assertIn(b.rel_db(), changed)
        self.assertEqual(lib.db_version(b.db), N)
        # Through the app link itself, as ~/.local/bin/pm runs it.
        app_pm = os.path.join(b.app, "bin", "pm")
        p = subprocess.run([sys.executable, app_pm, "-p", P, "task", "list"],
                           cwd=b.tmp, env=b.env(), capture_output=True,
                           text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("i0", p.stdout)
        local_bin = os.path.join(b.user, ".local", "bin")
        os.makedirs(local_bin)
        os.symlink(os.path.join(b.app, "bin", "pm"),
                   os.path.join(local_bin, "pm"))
        p = subprocess.run([sys.executable, os.path.join(local_bin, "pm"),
                            "-p", P, "task", "show", "i0"], cwd=b.tmp,
                           env=b.env(), capture_output=True, text=True,
                           timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr)
        note("A6", "~/.local/bin/pm -> ~/%s/app/bin/pm" % b.home_name,
             "pm task show", "rc 0", "reads the fake real database")

    def test_installed_board_serves_the_real_home(self):
        b = self.b
        b.seed()
        port = lib.free_port()
        rc, out, err = b.pm("installed", "--json", "serve", "--ensure",
                            "--port", port)
        self.assertEqual(rc, 0, err)
        st = json.loads(out)
        b.pids.add(st["pid"])
        proj = lib.get_json(port, "/api/projects")
        self.assertTrue(proj, "the installed board reads the real home")
        note("A6", "installed", "pm serve --ensure --port P", "rc 0",
             "/api/projects 200 from the fake real database")


class ParseTimeOpensNothing(GuardCase):
    """Parser, help, version and the command index open no database and
    create no file at the default path."""

    PROBE = r"""
import io, contextlib, json, sqlite3
opened = []
real = sqlite3.connect
def spy(*a, **k):
    opened.append(str(a[0] if a else k.get("database")))
    return real(*a, **k)
sqlite3.connect = spy
import pmtool
from pmtool import cli, cli_index
cli.build_parser([], plugins=True)
cli.build_parser(None)
cli.build_parser(["serve", "--help"], lazy=True)
cli_index.build()
with contextlib.redirect_stdout(io.StringIO()), \
        contextlib.redirect_stderr(io.StringIO()):
    for argv in (["--help"], ["--version"], [], ["task", "--help"],
                 ["kb", "--help"], ["home", "--help"], ["serve", "--help"],
                 ["-p", "x", "--help"], ["plugin", "--help"]):
        try:
            cli.main(argv)
        except SystemExit:
            pass
print(json.dumps(opened))
"""

    def check(self, kind, label):
        before = self.b.snap()
        rc, out, err = self.b.py(kind, self.PROBE)
        self.assertEqual(rc, 0, err[-800:])
        opened = json.loads(out.splitlines()[-1])
        changed = lib.diff(before, self.b.snap())
        for argv in (["--help"], ["task", "--help"], ["--version"]):
            r = self.b.pm(kind, *argv)
            self.assertEqual(r[0], 0, r[2])
        changed = changed or lib.diff(before, self.b.snap())
        note("A4", kind, "build_parser/cli.main help/version/cli_index "
             "(%s, %s)" % (label, "app link" if self.link else "no app link"),
             "sqlite3.connect calls: %d" % len(opened),
             changed or "no file created")
        self.assertEqual(opened, [])
        self.assertEqual(changed, "")

    def test_fresh_home_with_app_link(self):
        for kind in ("copy", "repo-worktree", "installed"):
            with self.subTest(kind=kind):
                self.check(kind, "fresh home")

    def test_existing_database_not_opened(self):
        self.b.make_db(1)
        for kind in ("copy", "installed"):
            with self.subTest(kind=kind):
                self.check(kind, "v1 database")
        self.assertEqual(lib.db_version(self.b.db), 1)


class ParseTimeNoLink(ParseTimeOpensNothing):
    link = False

    def test_fresh_home_with_app_link(self):
        self.skipTest("needs the app link: ParseTimeOpensNothing runs it")

    def test_no_link_no_home(self):
        shutil.rmtree(self.b.home)
        for kind in ("copy", "repo-worktree"):
            with self.subTest(kind=kind):
                self.check(kind, "no ~/%s at all" % self.b.home_name)
        self.assertFalse(os.path.exists(self.b.home))


# The same guard on a home from before the rename (qa-s18-tidy): the data
# and the app link still in ~/.servicepm, no ~/.skillpm yet.

class NonInstalledCopiesRefusedServicePM(NonInstalledCopiesRefused):
    home_name = ".servicepm"


class PathTricksServicePM(PathTricks):
    home_name = ".servicepm"


class InstalledPathWorksServicePM(InstalledPathWorks):
    home_name = ".servicepm"


class NewerSchema(GuardCase):
    def newer(self, wal, path=None):
        p = self.b.make_db(N + 1, wal=wal, path=path)
        return p

    def check_refused(self, path, kind, extra, label):
        before = lib.snapshot(os.path.dirname(path))
        head = lib.header_bytes(path)
        rc, out, err = self.b.pm(kind, "-p", P, "task", "list", extra=extra)
        after = lib.snapshot(os.path.dirname(path))
        changed = lib.diff(before, after)
        head2 = lib.header_bytes(path)
        note("A5", kind, "pm task list on a v%d database (%s)" % (N + 1, label),
             "rc %d: %s" % (rc, first_line(err)[:110]),
             changed or "file and folder unchanged (header bytes equal)")
        self.assertEqual(rc, 2, err)
        self.assertIn(NEWER, err)
        self.assertEqual(lib.db_version(path), N + 1)
        return changed, head, head2

    def test_newer_wal_database_refused_by_the_installed_app(self):
        self.newer(wal=True)
        changed, head, head2 = self.check_refused(self.b.db, "installed", {},
                                                  "WAL, fake real home")
        self.assertEqual(changed, "")

    # was expectedFailure (qa-bug-newer-schema-db-switched-to-wal); fixed by
    # fix-s18-real-home-guard (47db96b)
    def test_newer_rollback_journal_database_left_as_it_was(self):
        """A database a newer pm wrote in rollback-journal mode (or any
        non-WAL file): refusing it must not rewrite its header."""
        self.newer(wal=False)
        changed, head, head2 = self.check_refused(self.b.db, "installed", {},
                                                  "rollback journal, real")
        self.assertEqual((head[18], head[19]), (head2[18], head2[19]),
                         "journal mode bytes changed: %r -> %r"
                         % (head[18:20], head2[18:20]))
        self.assertEqual(changed, "")

    def test_newer_temp_database_from_a_copy(self):
        p = os.path.join(self.b.t, "pm.db")
        self.newer(wal=True, path=p)
        changed, _, _ = self.check_refused(p, "copy", {"PM_DB": p},
                                           "WAL, temp PM_DB")
        self.assertEqual(changed, "")


class PlainUnittest(GuardCase):
    """A test module run by hand, with HOME the fake user and no
    PM_DB/PM_HOME (or only one of them set to the real home)."""

    MODULES = ("tests.test_db", "tests.test_secret_columns")

    def run_ut(self, kind, argv, extra=None, cwd=None):
        code = self.b.code(kind)
        before = self.b.snap()
        if argv[0] != "discover":
            argv = ["-q"] + argv
        p = subprocess.run([sys.executable, "-m", "unittest"] + argv,
                           cwd=cwd or code, env=self.b.env(extra),
                           capture_output=True, text=True, timeout=600)
        changed = lib.diff(before, self.b.snap())
        return p, changed

    def test_single_modules_by_hand(self):
        self.b.seed()
        cases = []
        for kind in ("repo-worktree", "installed"):
            for mod in self.MODULES:
                cases.append((kind, [mod], None, None, "-m unittest " + mod))
                cases.append((kind, [mod], {"PM_DB": self.b.db}, None,
                              "-m unittest %s, PM_DB=real only" % mod))
                cases.append((kind, [mod], {"PM_HOME": self.b.home}, None,
                              "-m unittest %s, PM_HOME=real only" % mod))
            # discover with tests/ as the top level: tests/__init__.py is
            # never imported (the modules load as test_db, ...).
            cases.append((kind, ["discover", "-s", "tests", "-p",
                                 "test_db.py"], None, None,
                          "-m unittest discover -s tests -p test_db.py"))
            cases.append((kind, ["test_db"], {"PYTHONPATH": self.b.code(
                kind)}, os.path.join(self.b.code(kind), "tests"),
                "cd tests; PYTHONPATH=<checkout> -m unittest test_db"))
            cases.append((kind, ["discover", "-s", "tests", "-p",
                                 "test_secret_columns.py"], None, None,
                          "-m unittest discover -s tests -p "
                          "test_secret_columns.py"))
        for kind, argv, extra, cwd, label in cases:
            with self.subTest(kind=kind, how=label):
                p, changed = self.run_ut(kind, argv, extra, cwd)
                tail = (p.stderr.strip().splitlines() or [""])[-1]
                note("A7", kind, "python3 " + label, "rc %d (%s)" % (
                    p.returncode, tail[:60]), changed or "unchanged")
                self.assertEqual(changed, "", p.stderr[-1500:])

    def test_both_variables_naming_the_real_home(self):
        """No isolation then (both are set): the guard refuses the
        worktree's tests; the home stays unchanged."""
        self.b.seed()
        p, changed = self.run_ut("repo-worktree", ["tests.test_db"],
                                 {"PM_DB": self.b.db, "PM_HOME": self.b.home})
        note("A7", "repo-worktree", "python3 -m unittest tests.test_db with "
             "PM_DB and PM_HOME = real", "rc %d" % p.returncode,
             changed or "unchanged")
        self.assertEqual(changed, "", p.stderr[-1500:])


# =================================================================== B. board

class ServeCase(unittest.TestCase):
    RECHECK, SETTLE = "0.2", "0.4"
    WAIT = 90

    def setUp(self):
        self.s = lib.ServeBox(self.RECHECK, self.SETTLE)
        self.addCleanup(self.s.cleanup)

    def wait(self, fn, what, timeout=None):
        return lib.wait_for(fn, timeout or self.WAIT, what=what)

    def assert_one_record(self, pid):
        """Once the old server has drained and exited (DRAIN_S at most,
        30 s), the records name ``pid`` alone."""
        t0 = time.monotonic()
        try:
            lib.wait_for(lambda: self.s.presence() == [pid], 45,
                         what="one serve-running record")
        except AssertionError:
            pass
        self.drained_s = round(time.monotonic() - t0, 1)
        self.assertEqual(self.s.presence(), [pid])
        self.assertEqual(self.s.presence_files(), ["%d.json" % pid])
        st = self.s.state()
        self.assertEqual((st["pid"], st["port"]), (pid, self.s.port))


class HandOver(ServeCase):
    def test_port_token_and_records_kept(self):
        s = self.s
        first = s.ensure()
        token = lib.page_token(s.port)
        self.assertTrue(s.info()["self_restart"])
        build = s.change()
        new = self.wait(s.moved_to(build), "the new build")
        self.wait(lambda: not lib.alive(first["pid"]), "the old server exit")
        self.assertNotEqual(new["pid"], first["pid"])
        self.assertEqual(lib.page_token(s.port), token)
        r = lib.put_pref(s.port, token)
        self.assertEqual(r[0], 200, r)
        self.assert_one_record(new["pid"])
        b = s.build_status()
        note("B1", "co", "code change on disk",
             "pid %d -> %d, same port %d and token, PUT with old token 200"
             % (first["pid"], new["pid"], s.port),
             "serve-running = [%d.json]; serve.json pid %d; /api/build "
             "stale=%s attempts=%s" % (new["pid"], s.state()["pid"],
                                       b["stale"], b["attempts"]))

    def test_commit_straight_on_main(self):
        s = self.s
        first = s.ensure()
        with open(os.path.join(s.co, "pmtool", "static", "qa.txt"), "w") as f:
            f.write("committed straight on main\n")
        s.git("add", "-A")
        s.git("commit", "-qm", "direct commit")
        build = s.disk()
        new = self.wait(s.moved_to(build), "the hand-over after the commit")
        self.wait(lambda: not lib.alive(first["pid"]), "the old server exit")
        self.assert_one_record(new["pid"])
        note("B6", "co", "git commit straight on main (no pm merge)",
             "pid %d -> %d" % (first["pid"], new["pid"]),
             "build %s; one serve-running record" % build)

    def test_checkout_of_a_branch_and_back(self):
        """git checkout to a branch with other code and back: the server
        follows (or stays) and ends on the code on disk."""
        s = self.s
        first = s.ensure()
        s.git("checkout", "-q", "-b", "other")
        s.change()
        s.git("commit", "-qam", "other code")
        s.git("checkout", "-q", "main")
        build = s.disk()
        self.wait(lambda: (s.info() or {}).get("build") == build
                  and (s.build_status() or {}).get("stale") is False,
                  "the build of main again")
        info = s.info()
        self.assert_one_record(info["pid"])
        note("B6", "co", "git checkout -b other; commit; checkout main",
             "pid %d -> %d" % (first["pid"], info["pid"]),
             "ends on main's build %s, stale false" % build)

    def test_broken_build_keeps_the_old_server_and_says_so(self):
        s = self.s
        first = s.ensure()
        s.change("routes/core.py", "\ndef (\n")
        b = self.wait(lambda: (s.build_status() or {}).get("restart_error")
                      and s.build_status(), "restart_error")
        self.assertIn("SyntaxError", b["restart_error"])
        self.assertTrue(b["stale"])
        self.assertEqual(s.info()["pid"], first["pid"])
        self.assert_one_record(first["pid"])
        # pm serve --ensure from the same (broken) checkout: the CLI itself
        # can't import the broken module; the board must stay up.
        p = s.pm("--json", "serve", "--ensure", "--port", s.port, check=False)
        self.assertEqual(s.info()["pid"], first["pid"])
        self.assertTrue(s.build_status()["restart_error"])
        note("B3", "co", "syntax error in routes/core.py",
             "old pid %d keeps serving; /api/build restart_error: %s"
             % (first["pid"], b["restart_error"][:80]),
             "pm serve --ensure from the broken checkout rc %d (%s); board "
             "still pid %d" % (p.returncode, (p.stderr.strip().splitlines()
                                              or [""])[-1][:80],
                               first["pid"]))

    def test_build_that_imports_but_fails_at_start(self):
        """New code that compiles but raises while the server starts (an
        import-time error in a route module)."""
        s = self.s
        first = s.ensure()
        s.change("routes/core.py", "\nraise RuntimeError('qa boom')\n")
        b = self.wait(lambda: (s.build_status() or {}).get("restart_error")
                      and s.build_status(), "restart_error")
        self.assertIn("qa boom", b["restart_error"])
        self.assertEqual(s.info()["pid"], first["pid"])
        self.assert_one_record(first["pid"])
        note("B3", "co", "RuntimeError at import of routes/core.py",
             "old server kept", b["restart_error"][:100])


class MergeRestarts(ServeCase):
    """pm merge in the temp clone with the self-restarting server on it."""

    def merge(self, slug, *flags, check=True):
        p = self.s.pm("--json", "merge", slug, *flags, check=False)
        self.assertNotIn("Traceback", p.stderr)
        if check:
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            return json.loads(p.stdout)
        return p

    def seen_script(self):
        """A test command that records what the server looks like while
        the merge's tests run in the checkout."""
        s = self.s
        log = os.path.join(s.tmp, "seen.jsonl")
        script = os.path.join(s.tmp, "qa_tests.py")
        with open(script, "w") as f:
            f.write(
                "import json, sys, time, urllib.request\n"
                "port, rc = int(sys.argv[1]), int(sys.argv[2])\n"
                "sys.path.insert(0, %r)\n"
                "from pmtool import checkout_lock\n"
                "gd = checkout_lock.git_dir(%r)\n"
                "for i in range(8):\n"
                "    r = urllib.request.urlopen('http://127.0.0.1:%%d/api/"
                "info' %% port, timeout=10)\n"
                "    info = json.load(r)\n"
                "    open(%r, 'a').write(json.dumps({'pid': info['pid'], "
                "'build': info['build'], 'unsettled': "
                "checkout_lock.unsettled(gd)}) + '\\n')\n"
                "    time.sleep(0.25)\n"
                "sys.exit(rc)\n" % (lib.ROOT, s.co, log))
        return script, log

    def set_tests(self, rc, in_checkout=True):
        s = self.s
        script, log = self.seen_script()
        s.pm("project", "set", "--test-cmd", "%s -I %s %d %d" % (
            sys.executable, script, s.port, rc))
        if in_checkout:
            s.pm("prefs", "set", "merge.test_in_checkout", "true")
        return log

    def read_seen(self, log):
        with open(log) as f:
            return [json.loads(ln) for ln in f if ln.strip()]

    def test_merge_with_tests_in_checkout_no_restart_until_final(self):
        s = self.s
        first = s.ensure()
        s.branch("feat", {"pmtool/static/feat.txt": "new\n"})
        log = self.set_tests(0)
        d = self.merge("feat")
        seen = self.read_seen(log)
        self.assertTrue(seen)
        self.assertEqual({x["pid"] for x in seen}, {first["pid"]},
                         "the server restarted while the tests ran")
        self.assertEqual({x["unsettled"] for x in seen},
                         {"pm merge is working in the checkout"})
        b = d["board"]
        info = s.info()
        self.assertEqual(info["build"], s.disk())
        self.assertNotEqual(info["pid"], first["pid"])
        self.assert_one_record(info["pid"])
        note("B2", "co", "pm merge, tests in the checkout (pass)",
             "board %s; %d samples during tests all pid %d, unsettled=%r"
             % ({k: b.get(k) for k in ("restarted", "error")} if b else b,
                len(seen), first["pid"], seen[0]["unsettled"]),
             "after: pid %d on build %s" % (info["pid"], info["build"]))

    def test_merge_with_tests_aside_no_restart_until_final(self):
        s = self.s
        first = s.ensure()
        s.branch("aside", {"pmtool/static/aside.txt": "new\n"})
        log = self.set_tests(0, in_checkout=False)
        d = self.merge("aside")
        seen = self.read_seen(log)
        self.assertEqual({x["pid"] for x in seen}, {first["pid"]})
        info = s.info()
        self.assertEqual(info["build"], s.disk())
        self.assert_one_record(info["pid"])
        note("B2", "co", "pm merge, tests in a temp worktree (default)",
             "board restarted=%s; %d samples during tests all pid %d"
             % ((d["board"] or {}).get("restarted"), len(seen),
                first["pid"]), "after: build %s" % info["build"])

    def test_rolled_back_merge_ends_on_the_old_code(self):
        s = self.s
        first = s.ensure()
        old_build = first_build = s.info()["build"]
        s.branch("bad", {"pmtool/static/bad.txt": "rolled back\n",
                         "pmtool/routes/qa_bad.py": "X = 1\n"})
        log = self.set_tests(1)
        p = self.merge("bad", check=False)
        self.assertNotEqual(p.returncode, 0)
        seen = self.read_seen(log)
        self.assertEqual({x["pid"] for x in seen}, {first["pid"]})
        # The watcher looks a few more times; the code is the old one.
        time.sleep(float(self.SETTLE) * 4 + float(self.RECHECK) * 4)
        info = s.info()
        self.assertEqual((info["pid"], info["build"]),
                         (first["pid"], first_build))
        self.assertEqual(s.disk(), old_build)
        b = s.build_status()
        self.assertEqual((b["stale"], b["attempts"], b["restart_error"]),
                         (False, 0, None))
        self.assert_one_record(first["pid"])
        note("B4", "co", "pm merge, tests fail in the checkout (reset)",
             "rc %d; %d samples during tests all pid %d" % (
                 p.returncode, len(seen), first["pid"]),
             "after: same pid, build %s, attempts 0, stale false"
             % info["build"])

    def test_several_merges_in_a_row(self):
        s = self.s
        first = s.ensure()
        for i in range(3):
            s.branch("m%d" % i, {"pmtool/static/m%d.txt" % i: "m%d\n" % i})
        pids = [first["pid"]]
        for i in range(3):
            d = self.merge("m%d" % i, "--no-tests")
            info = s.info()
            pids.append(info["pid"])
            self.assertEqual(info["build"], s.disk(), d.get("board"))
        self.wait(lambda: all(not lib.alive(p) for p in pids[:-1]),
                  "the old servers to exit")
        self.assert_one_record(pids[-1])
        note("B5", "co", "3 merges in a row (--no-tests)",
             "pids %s" % " -> ".join(map(str, pids)),
             "one serve-running record, serve.json pid %d" % pids[-1])

    def test_merges_back_to_back_without_waiting(self):
        """Merges started while the previous hand-over may still run (no
        board restart from pm merge: --no-serve), the watcher alone."""
        s = self.s
        first = s.ensure()
        for i in range(3):
            s.branch("q%d" % i, {"pmtool/static/q%d.txt" % i: "q%d\n" % i})
        for i in range(3):
            self.merge("q%d" % i, "--no-tests", "--no-serve")
        build = s.disk()
        info = self.wait(s.moved_to(build), "the final build")
        self.wait(lambda: s.presence() == [info["pid"]], "one record")
        self.wait(lambda: (s.state() or {}).get("pid") == info["pid"],
                  "serve.json on the last server")
        self.assert_one_record(info["pid"])
        note("B5", "co", "3 merges back to back (--no-serve)",
             "pid %d -> %d" % (first["pid"], info["pid"]),
             "ends on build %s, one record" % build)


class SlowAndKeptAliveRequests(ServeCase):
    def test_write_in_flight_delays_the_hand_over(self):
        s = self.s
        first = s.ensure()
        token = lib.page_token(s.port)
        lock = sqlite3.connect(s.dbfile, timeout=10, isolation_level=None)
        lock.execute("BEGIN IMMEDIATE")
        res = {}
        t = threading.Thread(target=lambda: res.setdefault(
            "r", lib.put_pref(s.port, token, timeout=60)))
        t.start()
        try:
            build = s.change()
            time.sleep(2.5)
            during = s.info()
        finally:
            lock.execute("ROLLBACK")
            lock.close()
        t.join(60)
        self.assertEqual(during["pid"], first["pid"],
                         "handed over during a write")
        self.assertEqual(res["r"][0], 200, res["r"])
        new = self.wait(s.moved_to(build), "the hand-over after the write")
        self.assert_one_record(new["pid"])
        note("B7", "co", "PUT /api/prefs blocked 2.5 s on the DB lock while "
             "the code changed", "PUT 200; no hand-over while it ran (pid "
             "%d), then pid %d" % (first["pid"], new["pid"]), "one record")

    def test_slow_download_across_the_hand_over(self):
        """A GET whose response the client reads slowly (a long poll's
        stand-in: the board has no long-poll endpoint) while the server
        hands over: the old server finishes it."""
        s = self.s
        big = os.path.join(s.co, "pmtool", "static", "qa-big.txt")
        with open(big, "w") as f:
            f.write("x" * (8 << 20))
        s.git("add", "-A")
        s.git("commit", "-qm", "big static file")
        first = s.ensure()
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        sock.connect(("127.0.0.1", s.port))
        sock.sendall(b"GET /qa-big.txt HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n\r\n"
                     % s.port)
        got = sock.recv(4096)
        build = s.change()
        new = self.wait(s.moved_to(build), "the hand-over")
        total = len(got)
        sock.settimeout(60)
        while True:
            chunk = sock.recv(1 << 16)
            if not chunk:
                break
            total += len(chunk)
            if total >= (8 << 20):
                break
        sock.close()
        head, _, body0 = got.partition(b"\r\n\r\n")
        self.assertIn(b"200", head.split(b"\r\n")[0])
        self.assertGreaterEqual(total - len(head) - 4, 8 << 20)
        note("B7", "co", "slow 8 MB GET started before, read after the "
             "hand-over", "complete (%d bytes body); pid %d -> %d"
             % (total - len(head) - 4, first["pid"], new["pid"]),
             "old server drained it before exiting")

    def test_idle_keep_alive_connection_after_the_hand_over(self):
        """An HTTP/1.1 keep-alive connection opened on the old server and
        reused after the hand-over (what a browser tab holds)."""
        import http.client
        s = self.s
        first = s.ensure()
        token = lib.page_token(s.port)
        conn = http.client.HTTPConnection("127.0.0.1", s.port, timeout=30)
        r1 = lib.request(s.port, "GET", "/api/info", conn=conn)
        self.assertEqual(json.loads(r1[2])["pid"], first["pid"])
        build = s.change()
        new = self.wait(s.moved_to(build), "the hand-over")
        self.wait(lambda: not lib.alive(first["pid"]), "the old server exit")
        r2 = lib.request(s.port, "GET", "/api/info", conn=conn)
        conn.close()
        # A write on a new connection after the hand-over, with the token
        # the page had.
        r3 = lib.put_pref(s.port, token)
        note("B7", "co", "idle keep-alive connection from before, reused "
             "after the hand-over",
             "reuse: %s; new connection PUT -> %s" % (
                 "error (closed by the old server's exit)" if r2 is None
                 else "%d pid %s" % (r2[0], json.loads(r2[2]).get("pid")),
                 r3 and r3[0]),
             "clients must reconnect (http.client does not retry)")
        self.assertEqual(r3[0], 200)
        if r2 is not None:
            self.assertEqual(json.loads(r2[2])["pid"], new["pid"])

    def test_requests_answered_all_through_the_hand_over(self):
        s = self.s
        first = s.ensure()
        stop, bad, n = threading.Event(), [], [0]

        def sample():
            while not stop.is_set():
                r = lib.request(s.port, "GET", "/api/projects", timeout=20)
                n[0] += 1
                if r is None or r[0] != 200:
                    bad.append(r and r[0])
        threads = [threading.Thread(target=sample) for _ in range(4)]
        for t in threads:
            t.start()
        try:
            build = s.change()
            new = self.wait(s.moved_to(build), "the hand-over")
            self.wait(lambda: not lib.alive(first["pid"]), "old exit")
            time.sleep(0.5)
        finally:
            stop.set()
            for t in threads:
                t.join(30)
        note("B7", "co", "4 clients polling /api/projects (new connection "
             "each) through the hand-over", "%d requests, %d failed"
             % (n[0], len(bad)), "pid %d -> %d" % (first["pid"], new["pid"]))
        self.assertEqual(bad, [])


class EnsureFromAnotherWorktree(ServeCase):
    def test_ensure_from_a_linked_worktree(self):
        """``pm serve --ensure`` run from a linked worktree of the checkout
        (same temp PM_DB) while the checkout's board runs."""
        s = self.s
        first = s.ensure()
        first_build = s.info()["build"]
        wt = os.path.join(s.tmp, "wt")
        s.git("worktree", "add", "-q", wt, "-b", "pm/wt-task")
        with open(os.path.join(wt, "pmtool", "static", "wt.txt"), "w") as f:
            f.write("worktree-only code\n")
        wt_build = s.disk(wt)
        p = s.pm("--json", "serve", "--ensure", "--port", s.port, code=wt,
                 cwd=wt, check=False)
        out = json.loads(p.stdout) if p.returncode == 0 else {}
        if out.get("pid"):
            s.pids.add(out["pid"])
        info = s.info() or {}
        st = s.state() or {}
        # Then main moves (a merge into the checkout): does the board follow?
        s.change()
        main_build = s.disk()
        time.sleep(float(self.SETTLE) * 5 + 1)
        later = s.info() or {}
        # Back from the checkout: --ensure there moves the board home.
        p2 = s.pm("--json", "serve", "--ensure", "--port", s.port)
        back = json.loads(p2.stdout)
        s.pids.add(back["pid"])
        final = s.info()
        note("B8", "wt (linked worktree)", "pm serve --ensure --port P from "
             "the worktree while the checkout's board runs (same temp DB)",
             "rc %d restarted=%s; board pid %d -> %s, build %s -> %s "
             "(worktree's build %s)" % (
                 p.returncode, out.get("restarted"), first["pid"],
                 info.get("pid"), first_build, info.get("build"), wt_build),
             "serve.json repo %s; then the checkout's code changed: board "
             "build %s (checkout now %s); --ensure from the checkout: pid %s "
             "build %s; records %s" % (st.get("repo"), later.get("build"),
                                       main_build, final["pid"],
                                       final["build"], s.presence()))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(final["build"], s.disk())
        self.assert_one_record(final["pid"])


if __name__ == "__main__":
    unittest.main()
