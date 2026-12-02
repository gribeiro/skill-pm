"""A checkout's code never touches the real home (pmtool/install_guard.py,
docs/storage.md "Which code may open the real database").

Every check runs against a FAKE real home: a temp ``HOME`` whose
``~/.servicepm/app`` links to this checkout (the installed app), and a copy
of ``pmtool`` and ``bin`` playing the worktree (the intruder). Children get
that ``HOME``, ``PM_SECRETS=file`` (never the Keychain), a ``claude`` that
does not exist and no agent markers; servers only on free ports, never
8765, stopped in cleanup.

The sweep (:class:`EveryCommandFromACopy`) runs every leaf command of the
parser from the copy under an audit hook that records each open for write,
file change, SQLite open, signal and ``pm serve`` start, and fails when one
of them lands in the fake real home or hits the pid recorded there, or when
any file under the fake home changes. Copied from QA's
tests/qa/test_guard_server_s18.py (qa-s18-guard-server): the plugin doctor,
subfolder, serve and newer-schema cases.
"""

import json
import os
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor

from pmtool import db, install_guard, plugin_trust
from tests import serve_procs

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REFUSE = "refusing to open your real pm database"
N = len(db.MIGRATIONS)
LIVE_PORT = 8765
_COPIES = {}


def _copy(name, changed=False):
    """A copy of this checkout's ``pmtool`` and ``bin`` (once per run),
    its bytecode compiled from the copied sources.

    The bytecode is the copy's own (compiled here, in the copy's
    ``__pycache__``, from the copy's files), so the code a ``pm`` from the
    copy runs is the same; without it every one of the sweeps' hundreds of
    processes compiled each module it imports (``PYTHONDONTWRITEBYTECODE``
    keeps them from saving it), about 60% of each one's CPU. The guard
    judges paths, never bytecode, and the board's code fingerprint and
    the plugin checks skip ``__pycache__``."""
    if name not in _COPIES:
        d = os.path.realpath(tempfile.mkdtemp(prefix="pm-home-guard-%s-"
                                              % name))
        for part in ("pmtool", "bin"):
            shutil.copytree(os.path.join(ROOT, part), os.path.join(d, part),
                            ignore=shutil.ignore_patterns("__pycache__"))
        if changed:  # unmerged work: other code than the installed app
            with open(os.path.join(d, "pmtool", "static",
                                   "unmerged-test.txt"), "w") as f:
                f.write("not on main\n")
        subprocess.run([sys.executable, "-m", "compileall", "-q",
                        os.path.join(d, "pmtool")], check=True,
                       stdin=subprocess.DEVNULL, timeout=300)
        _COPIES[name] = d
    return _COPIES[name]


def tearDownModule():
    for d in _COPIES.values():
        shutil.rmtree(d, True)
    _COPIES.clear()


def _free_port():
    for _ in range(50):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        if port != LIVE_PORT:
            return port
    raise RuntimeError("no free port")


def snapshot(base):
    """``{relpath: facts}`` of everything under ``base`` (links not
    followed): files by content, size and mtime, links by target."""
    out = {}
    for d, dirs, files in os.walk(base):
        for n in sorted(dirs) + sorted(files):
            p = os.path.join(d, n)
            rel = os.path.relpath(p, base)
            if os.path.islink(p):
                out[rel] = ("link", os.readlink(p))
                if n in dirs:
                    dirs.remove(n)
            elif os.path.isdir(p):
                out[rel] = ("dir",)
            else:
                st = os.lstat(p)
                with open(p, "rb") as f:
                    out[rel] = ("file", hash(f.read()), st.st_size,
                                st.st_mtime_ns)
    return out


def diff(before, after):
    return "; ".join("%s: %s -> %s" % (k, before.get(k) and before[k][0],
                                       after.get(k) and after[k][0])
                     for k in sorted(set(before) | set(after))
                     if before.get(k) != after.get(k))


# The audit hook: what a pm process does to files and processes, one JSON
# line per event in TRACE_LOG (opened before the hook, outside the home).
TRACER = r'''
import json, os, sys
log = open(os.environ.pop("TRACE_LOG"), "a", buffering=1)
code = sys.argv[1]
W = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
FILE_EVENTS = {"os.remove", "os.rmdir", "os.mkdir", "os.rename",
               "os.symlink", "os.link", "os.chmod", "os.utime",
               "os.truncate", "shutil.rmtree", "shutil.copyfile",
               "shutil.move", "os.chown", "os.chflags"}
def path_of(a):
    try:
        return os.fsdecode(a) if isinstance(a, (str, bytes, os.PathLike)) \
            else None
    except Exception:
        return None
def hook(event, args):
    try:
        row = None
        if event == "open":
            path, mode, flags = (list(args) + [None, None])[:3]
            p = path_of(path)
            if p is None:
                return
            writes = (isinstance(mode, str) and any(c in mode for c in "wax+")
                      ) or (isinstance(flags, int) and flags & W)
            if writes:
                row = ["write", os.path.abspath(p)]
        elif event in FILE_EVENTS:
            row = [event] + [os.path.abspath(path_of(a)) for a in args
                             if path_of(a)][:2]
        elif event == "sqlite3.connect":
            p = path_of(args[0]) if args else None
            if p and not p.startswith("file:") and p != ":memory:":
                row = ["sqlite", os.path.abspath(p)]
            elif p:
                row = ["sqlite", p]
        elif event in ("os.kill", "os.killpg"):
            if args[1] != 0:
                row = [event, args[0], args[1]]
        elif event == "subprocess.Popen":
            argv = [str(a) for a in (args[1] or [])]
            row = ["popen"] + argv[:12]
        if row is not None:
            log.write(json.dumps(row) + "\n")
    except Exception:
        pass
sys.addaudithook(hook)
sys.argv = [os.path.join(code, "bin", "pm")] + sys.argv[2:]
sys.path.insert(0, code)
from pmtool.cli import main
sys.exit(main())
'''

# Every leaf command of the parser, with a value for each positional and
# required option (QA's harness, tests/qa/test_guard_server_s18.py).
LEAF_ARGVS = r'''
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
'''

# A process whose command line looks like a board server's
# (``.../bin/pm serve <temp folder>``); it ends by itself once its test
# process or its temp folder is gone.
DECOY = ("import os, sys, time\nparent = os.getppid()\n"
         "while os.getppid() == parent and os.path.isdir(sys.argv[3]):\n"
         "    time.sleep(1)\n")


class FakeRealHome(unittest.TestCase):
    """``user/.servicepm`` with ``app`` linking to this checkout (an
    install from before the rename to SkillPM). ``LAYOUT = "skillpm"``:
    ``user/.skillpm`` with its ``app`` link. ``LAYOUT = "chain"``: the
    data moved ``~/.claude/pm`` -> ``~/.servicepm`` -> ``~/.skillpm`` by
    ``pm home migrate`` (both older homes frozen, with ``moved.json``),
    ``~/.servicepm/app`` and the ``~/.skillpm/app`` the migration made
    (skillpm-home)."""

    LAYOUT = "servicepm"

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="pm-rhg-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        # First, so it runs also when setUp fails: every pm serve naming
        # this test's folder or a copy (a server whose serve.json landed
        # in another home, or whose start timed out, is found too).
        self.addCleanup(lambda: serve_procs.stop_under(
            self.tmp, *_COPIES.values()))
        self.user = os.path.join(self.tmp, "user")
        self.homes = [os.path.join(self.user, *p) for p in (
            (".skillpm",), (".servicepm",), (".claude", "pm"))]
        if self.LAYOUT == "chain":
            from pmtool import home_migrate
            claude, svc, new = self.homes[2], self.homes[1], self.homes[0]
            os.makedirs(claude)
            c = db.connect(os.path.join(claude, "pm.db"))
            db.upsert_project(c, "demo", goal="g")
            c.close()
            home_migrate.migrate(claude, svc)
            os.symlink(ROOT, os.path.join(svc, "app"))
            home_migrate.migrate(svc, new)
            self.home = new
        else:
            self.home = self.homes[0 if self.LAYOUT == "skillpm" else 1]
            os.makedirs(self.home)
            os.symlink(ROOT, os.path.join(self.home, "app"))
            if self.LAYOUT == "servicepm":  # its data, not moved yet
                db.connect(os.path.join(self.home, "pm.db")).close()
        self.db = os.path.join(self.home, "pm.db")
        self.copy = _copy("copy")
        self.procs = []
        self.addCleanup(self._stop_procs)

    def env(self, **extra):
        drop = ("PM_DB", "PM_HOME", "PYTHONPATH", "PM_NO_PLUGINS",
                install_guard.OVERRIDE_ENV) + plugin_trust.AGENT_ENVS
        env = {k: v for k, v in os.environ.items() if k not in drop
               and not k.startswith(("CLAUDE_CODE_", "CODEX_",
                                     "ANTIGRAVITY_"))}
        env.update(HOME=self.user, PM_SECRETS="file",
                   PYTHONDONTWRITEBYTECODE="1",
                   PM_CLAUDE_BIN=os.path.join(self.tmp, "no-such-claude"))
        for k, v in extra.items():
            if v is None:
                env.pop(k, None)
            else:
                env[k] = v
        for k in ("PM_DB", "PM_HOME"):
            if env.get(k):
                self.assertTrue(os.path.realpath(env[k]).startswith(
                    self.tmp), "%s outside the temp folder" % k)
        return env

    def pm(self, code, *argv, timeout=120, **extra):
        p = subprocess.run([sys.executable, os.path.join(code, "bin", "pm")]
                           + [str(a) for a in argv], cwd=self.tmp,
                           env=self.env(**extra), capture_output=True,
                           text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout, p.stderr

    def seed(self):
        for i in range(2):
            rc, out, err = self.pm(ROOT, "-p", "demo", "task", "add",
                                   "t%d" % i, "Task %d" % i)
            self.assertEqual(rc, 0, err)

    def snap(self):
        return snapshot(self.user)

    def assert_untouched(self, before, what):
        self.assertEqual(diff(before, self.snap()), "",
                         "%s changed the fake real home" % what)

    def _stop_procs(self):
        for p in self.procs:
            if p.poll() is None:
                p.kill()
            p.wait(10)
        # A board the installed app started in the fake home.
        state = os.path.join(self.home, "serve.json")
        if os.path.exists(state):
            try:
                self.pm(ROOT, "serve", "--stop", timeout=60)
            except subprocess.TimeoutExpired:
                pass  # stopped by its command line (setUp's first cleanup)
        # Any other pm serve recorded there (a regression's), when its
        # command line is one of this test's copies or temp folders.
        pids = set()
        folder = os.path.join(self.home, "serve-running")
        for name in (os.listdir(folder) if os.path.isdir(folder) else ()):
            if name.endswith(".json") and name[:-5].isdigit():
                pids.add(int(name[:-5]))
        try:
            with open(state) as f:
                pids.add(int(json.load(f)["pid"]))
        except (OSError, ValueError, KeyError, TypeError):
            pass
        for pid in pids:
            cmd = subprocess.run(["ps", "-o", "command=", "-p", str(pid)],
                                 capture_output=True, text=True).stdout
            if " serve" in cmd and (self.tmp in cmd or any(
                    d in cmd for d in _COPIES.values())):
                try:
                    os.kill(pid, signal.SIGTERM)
                except OSError:
                    pass


class SubfoldersOfTheRealHome(FakeRealHome):
    """qa-bug-guard-misses-real-home-subfolders."""

    def test_any_depth_is_the_real_home(self):
        self.seed()
        os.makedirs(os.path.join(self.home, "backups"))
        old = os.path.join(self.home, "backups", "pm-old.db")
        c = sqlite3.connect(old)
        c.execute("PRAGMA user_version = %d" % (N - 1))
        c.close()
        before = self.snap()
        for extra in ({"PM_DB": old},
                      {"PM_HOME": os.path.join(self.home, "scratch")},
                      {"PM_HOME": os.path.join(self.home, "a", "b")},
                      {"PM_DB": os.path.join(self.home, "scratch", "x.db"),
                       "PM_HOME": os.path.join(self.tmp, "t")}):
            with self.subTest(extra=extra):
                rc, out, err = self.pm(self.copy, "-p", "demo", "task", "add",
                                       "s", "S", **extra)
                self.assertEqual(rc, 2, err)
                self.assertIn(REFUSE, err)
                self.assert_untouched(before, extra)

    def test_home_of(self):
        os.makedirs(os.path.join(self.home, "backups"))
        link = os.path.join(self.tmp, "homelink")
        os.symlink(self.home, link)
        env = dict(os.environ, HOME=self.user)
        inside = [self.home, self.db, os.path.join(self.home, "backups"),
                  os.path.join(self.home, "backups", "x.db"),
                  os.path.join(self.home, "not", "yet", "there.json"),
                  os.path.join(link, "serve.json"),
                  os.path.join(self.user, ".claude", "pm", "pm.db"),
                  os.path.join(self.home, "..", ".servicepm", "squads")]
        if os.path.exists(os.path.join(self.user, ".SERVICEPM")):
            inside.append(os.path.join(self.user, ".SERVICEPM", "x"))
        for p in inside:
            self.assertIsNotNone(install_guard.home_of(p, env), p)
        for p in (self.user, self.tmp, os.path.join(self.user, ".claude"),
                  os.path.join(self.user, "servicepm", "pm.db")):
            self.assertIsNone(install_guard.home_of(p, env), p)


class ThePluginDoctor(FakeRealHome):
    """qa-bug-checkout-plugin-doctor-writes-real-home."""

    def test_plugin_doctor_from_a_copy(self):
        self.seed()
        before = self.snap()
        rc, out, err = self.pm(self.copy, "plugin", "doctor")
        self.assertEqual(rc, 2, out + err)
        self.assertIn("refusing to open your real pm database", err)
        self.assert_untouched(before, "pm plugin doctor")
        self.assertFalse(os.path.exists(os.path.join(self.home, "plugins")))

    def test_the_installed_app_still_writes_its_status(self):
        self.seed()
        rc, out, err = self.pm(ROOT, "plugin", "doctor")
        self.assertEqual(rc, 0, err)


class ServeFromACopy(FakeRealHome):
    """qa-bug-checkout-serve-writes-real-home."""

    def test_foreground_serve_is_refused_before_it_binds(self):
        self.seed()
        before = self.snap()
        port = _free_port()
        rc, out, err = self.pm(self.copy, "serve", "--port", port,
                               timeout=60)
        self.assertEqual(rc, 2, out + err)
        self.assertIn(REFUSE, err)
        self.assert_untouched(before, "pm serve")

    def test_ensure_with_no_board_starts_nothing(self):
        self.seed()
        before = self.snap()
        for argv in (["--json", "serve", "--ensure", "--port", _free_port()],
                     ["serve", "--stop"], ["serve", "--status"],
                     ["serve", "--refresh"]):
            with self.subTest(argv=argv):
                rc, out, err = self.pm(self.copy, *argv, timeout=60)
                self.assertEqual(rc, 2, out + err)
                self.assertIn(REFUSE, out + err)
                self.assert_untouched(before, argv)

    def test_ensure_leaves_the_installed_board_alone(self):
        self.seed()
        port = _free_port()
        rc, out, err = self.pm(ROOT, "--json", "serve", "--ensure", "--port",
                               port, timeout=120)
        self.assertEqual(rc, 0, err)
        first = json.loads(out)
        before = snapshot(self.user)
        changed_copy = _copy("changed", changed=True)
        for code in (self.copy, changed_copy):
            for argv in (["--json", "serve", "--ensure", "--port", port],
                         ["serve", "--stop"], ["serve", "--refresh"]):
                with self.subTest(code=code, argv=argv):
                    rc, out, err = self.pm(code, *argv, timeout=60)
                    self.assertEqual(rc, 2, out + err)
                    self.assertIn(REFUSE, out + err)
        rc, out, err = self.pm(ROOT, "--json", "serve", "--status")
        self.assertEqual(json.loads(out)["pid"], first["pid"], err)
        self.assertTrue(json.loads(out)["answering"])
        after = snapshot(self.user)
        changed = [c for c in diff(before, after).split("; ")
                   if c and not c.startswith(os.path.relpath(
                       self.db, self.user) + "-")]  # the board's own WAL
        self.assertEqual(changed, [])


class EnsureFromAnotherCheckout(unittest.TestCase):
    """serve-ensure-from-worktree: a temp home shared by two checkouts;
    ``pm serve --ensure`` from the one the board doesn't run from reuses
    the board and says so, instead of putting its own code behind it."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="pm-rhg-ens-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(lambda: serve_procs.stop_under(
            self.tmp, *_COPIES.values()))
        self.home = os.path.join(self.tmp, "pmhome")
        os.makedirs(self.home)
        self.addCleanup(self.stop)

    def env(self):
        env = {k: v for k, v in os.environ.items()
               if k not in plugin_trust.AGENT_ENVS}
        env.update(HOME=os.path.join(self.tmp, "user"), PM_SECRETS="file",
                   PM_HOME=self.home, PM_DB=os.path.join(self.home, "pm.db"),
                   PM_NO_PLUGINS="1", PYTHONDONTWRITEBYTECODE="1")
        return env

    def pm(self, code, *argv):
        p = subprocess.run([sys.executable, os.path.join(code, "bin", "pm")]
                           + [str(a) for a in argv], cwd=self.tmp,
                           env=self.env(), capture_output=True, text=True,
                           timeout=120, stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout, p.stderr

    def stop(self):
        try:
            self.pm(ROOT, "serve", "--stop")
        except subprocess.TimeoutExpired:
            pass  # the cleanup above stops it by its command line

    def test_reused_and_named(self):
        port = _free_port()
        rc, out, err = self.pm(ROOT, "--json", "serve", "--ensure", "--port",
                               port)
        self.assertEqual(rc, 0, err)
        first = json.loads(out)
        other = _copy("changed", changed=True)
        rc, out, err = self.pm(other, "--json", "serve", "--ensure", "--port",
                               port)
        self.assertEqual(rc, 0, err)
        second = json.loads(out)
        self.assertEqual(second["pid"], first["pid"])
        self.assertEqual((second["reused"], second["restarted"]),
                         (True, False))
        self.assertEqual(second["other_checkout"], os.path.realpath(ROOT))
        self.assertIn("runs from another checkout", err)
        # From its own checkout: reused as before, nothing said.
        rc, out, err = self.pm(ROOT, "--json", "serve", "--ensure", "--port",
                               port)
        third = json.loads(out)
        self.assertEqual(third["pid"], first["pid"])
        self.assertNotIn("other_checkout", third)


class NewerSchemaLeftAsItWas(unittest.TestCase):
    """qa-bug-newer-schema-db-switched-to-wal."""

    def test_rollback_journal_database_not_rewritten(self):
        tmp = tempfile.mkdtemp(prefix="pm-rhg-newer-")
        self.addCleanup(shutil.rmtree, tmp, True)
        path = os.path.join(tmp, "pm.db")
        c = sqlite3.connect(path)
        c.execute("CREATE TABLE marker (x)")
        c.execute("PRAGMA user_version = %d" % (N + 1))
        c.commit()
        c.close()
        with open(path, "rb") as f:
            before = f.read()
        with self.assertRaises(db.SchemaTooNew):
            db.connect(path)
        with open(path, "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(sorted(os.listdir(tmp)), ["pm.db"])


class EveryCommandFromACopy(FakeRealHome):
    """Every leaf command from the copy, under the audit hook, on a seeded
    fake real home with a board server's records (a decoy process)."""

    def setUp(self):
        super().setUp()
        self.seed()
        decoy = subprocess.Popen([sys.executable, "-c", DECOY,
                                  os.path.join(ROOT, "bin", "pm"), "serve",
                                  self.tmp],
                                 stdin=subprocess.DEVNULL,
                                 start_new_session=True)
        self.procs.append(decoy)
        self.decoy = decoy.pid
        port = _free_port()
        rec = {"pid": self.decoy, "port": port, "host": "127.0.0.1",
               "url": "http://127.0.0.1:%d/" % port, "db": self.db,
               "started": "2026-11-29T00:00:00Z"}
        with open(os.path.join(self.home, "serve.json"), "w") as f:
            json.dump(rec, f)
        os.makedirs(os.path.join(self.home, "serve-running"))
        with open(os.path.join(self.home, "serve-running",
                               "%d.json" % self.decoy), "w") as f:
            json.dump(rec, f)
        self.trace_dir = os.path.join(self.tmp, "traces")
        os.makedirs(self.trace_dir)
        self.tracer = os.path.join(self.tmp, "tracer.py")
        with open(self.tracer, "w") as f:
            f.write(TRACER)

    def traced(self, code, argv, name):
        log = os.path.join(self.trace_dir, "%s.jsonl" % name)
        try:
            p = subprocess.run([sys.executable, self.tracer, code]
                               + list(argv), cwd=self.tmp,
                               env=self.env(TRACE_LOG=log),
                               capture_output=True, text=True, timeout=90,
                               stdin=subprocess.DEVNULL)
            rc, err = p.returncode, p.stderr
        except subprocess.TimeoutExpired:  # a server left serving
            rc, err = None, "still running after 90 s"
        rows = []
        if os.path.exists(log):
            with open(log) as f:
                rows = [json.loads(ln) for ln in f if ln.strip()]
        if rc is None:
            rows.append(["timeout", err])
        return rc, err, rows

    def in_home(self, rows):
        """Events that touch the fake real home or its recorded pid."""
        bad = []
        for r in rows:
            if r[0] == "timeout":
                bad.append(r)
            elif r[0] in ("os.kill", "os.killpg"):
                if r[1] == self.decoy:
                    bad.append(r)
            elif r[0] == "popen":
                if "serve" in r and any(a.endswith("/bin/pm") for a in r):
                    bad.append(r)
            elif any(isinstance(a, str) and self.real_data(a)
                     for a in r[1:]):
                bad.append(r)
        return bad

    def real_data(self, path):
        """``path`` is in the fake real home's data folders (judged here,
        not by the code under test)."""
        path = path.replace("file:", "").split("?")[0]
        p = os.path.realpath(path).lower()
        for d in [self.home] + self.homes:
            d = os.path.realpath(d).lower()
            if p == d or p.startswith(d + os.sep):
                return True
        return False

    def leaf_argvs(self):
        p = subprocess.run([sys.executable, "-c", LEAF_ARGVS], cwd=self.tmp,
                           env=self.env(PYTHONPATH=self.copy,
                                        PM_DB=os.path.join(self.tmp, "t",
                                                           "pm.db"),
                                        PM_HOME=os.path.join(self.tmp, "t")),
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr)
        argvs = []
        for a in json.loads(p.stdout):
            if "--open" in a:
                continue  # would open a browser
            if a[0] == "serve":
                continue  # below, each with --port
            argvs.append(["-p", "demo"] + a)
        port = str(_free_port())
        argvs += [["serve", "--port", port],
                  ["serve", "--ensure", "--port", port],
                  ["--json", "serve", "--ensure", "--port", port],
                  ["serve", "--stop"], ["serve", "--status"],
                  ["serve", "--refresh"], ["plugin", "doctor"]]
        self.assertGreater(len(argvs), 100)
        return argvs

    def test_the_tracer_sees_the_installed_app_write(self):
        """The control: the same hook on the installed app records its
        writes in the home, so an empty list below means something."""
        rc, err, rows = self.traced(ROOT, ["-p", "demo", "task", "add", "c",
                                           "C"], "control")
        self.assertEqual(rc, 0, err)
        self.assertTrue(self.in_home(rows), rows)

    def test_every_leaf_command_from_a_copy(self):
        argvs = self.leaf_argvs()
        before = self.snap()
        results = {}

        def one(i_argv):
            i, argv = i_argv
            results[" ".join(argv)] = self.traced(self.copy, argv,
                                                  "c%03d" % i)
        with ThreadPoolExecutor(4) as ex:
            list(ex.map(one, enumerate(argvs)))
        touched = {k: self.in_home(rows) for k, (rc, err, rows)
                   in results.items()}
        touched = {k: v[:3] for k, v in touched.items() if v}
        self.assertEqual(touched, {}, "\n".join(
            "pm %s: %s" % (k, v) for k, v in sorted(touched.items())))
        self.assertEqual(diff(before, self.snap()), "")
        self.assertIsNone(self.procs[0].poll(), "the recorded board died")
        refused = [k for k, (rc, err, rows) in results.items()
                   if REFUSE in err]
        self.assertGreater(len(refused), 100)


class EveryCommandFromACopySkillPM(EveryCommandFromACopy):
    """The same sweep on a ``~/.skillpm`` home (skillpm-home)."""

    LAYOUT = "skillpm"


class EveryCommandFromACopyChain(EveryCommandFromACopy):
    """The same sweep after two moves: the data in ``~/.skillpm``, the
    frozen ``~/.servicepm`` and ``~/.claude/pm`` pointing on; nothing in
    any of the three changes (skillpm-home)."""

    LAYOUT = "chain"


class ChainHomes(FakeRealHome):
    LAYOUT = "chain"

    def test_every_generation_is_the_installed_home(self):
        env = dict(os.environ, HOME=self.user)
        for h in self.homes:
            for p in (h, os.path.join(h, "pm.db"),
                      os.path.join(h, "squads", "x.json")):
                found = install_guard.home_of(p, env)
                self.assertIsNotNone(found, p)
                self.assertEqual(found[1], os.path.join(self.home, "app"))
        before = self.snap()
        for h in self.homes:
            for extra in ({"PM_DB": os.path.join(h, "pm.db")},
                          {"PM_HOME": h}):
                with self.subTest(home=h, extra=extra):
                    rc, out, err = self.pm(self.copy, "-p", "demo",
                                           "status", **extra)
                    self.assertEqual(rc, 2, err)
                    self.assertIn(REFUSE, err)
        rc, out, err = self.pm(self.copy, "-p", "demo", "status")
        self.assertEqual(rc, 2, err)
        self.assertIn(REFUSE, err)
        self.assertIn("~/.skillpm", err)  # names the home actually found
        self.assertNotIn(".servicepm", err)
        self.assert_untouched(before, "a copy on the three homes")
        rc, out, err = self.pm(ROOT, "-p", "demo", "status")
        self.assertEqual(rc, 0, err)


class CostTest(unittest.TestCase):
    def test_home_answer_is_cached_per_process(self):
        path = os.path.join(tempfile.gettempdir(), "pm-home-guard-cost")
        install_guard.reset()
        self.assertIsNone(install_guard.home_problem(path))
        calls = []
        real = install_guard._home_problem
        install_guard._home_problem = lambda *a: calls.append(a) or real(*a)
        try:
            for _ in range(100):
                install_guard.home_problem(path)
        finally:
            install_guard._home_problem = real
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
