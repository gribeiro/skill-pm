"""Only the installed app opens your real database (docs/storage.md,
"Which code may open the real database").

On 2026-11-28 a worker ran ``cli.build_parser(...)`` from its worktree with
no ``PM_DB``; reading plugin state went through ``db.connect``, which
migrates, and the user's real database was upgraded by unmerged code. So
:func:`check`, run by every :func:`pmtool.db.connect` before anything is
opened or created, refuses when all of these hold:

1. The database being opened is the user's real one, or a file in a real
   home folder (:func:`pmtool.plugin_trust.default_db_paths`, for
   ``$HOME`` and the password database's home: ``~/.skillpm``, the older
   ``~/.servicepm`` and ``~/.claude/pm``, a ``pm home migrate --to``
   destination), or the resolved database while ``PM_HOME`` is a real
   home.
2. That user has an installed app's link (``install.sh``'s link to the
   installed checkout): ``~/.skillpm/app``, else ``~/.servicepm/app`` left
   by an install from before the rename (:func:`pmtool.home.app_link`, the
   newest that exists). No link (a fresh or hand-made home, every test's
   temp home): no check, exactly as before. So the same checkout stays
   "the installed app" before, during and after ``pm home migrate`` moves
   the data from ``~/.servicepm`` to ``~/.skillpm`` (the migration makes
   ``~/.skillpm/app`` point where ``~/.servicepm/app`` does), and every
   real database, in any of the three homes, is guarded throughout.
3. The running ``pmtool`` package is not the one the link names, compared
   by real path (a worktree, a copy, another clone). A dangling link
   counts as "not the same": run ``./install.sh`` in the checkout you use.

Reads are refused as well as migrations: a checkout's code reading or
writing the real data is never intended. The one way through is
:data:`OVERRIDE_ENV` set to the real path of the running checkout (the
folder holding ``pmtool``), so it can't be set by accident or once for
every checkout; it is the user's alone (refused under an agent marker,
:func:`pmtool.plugin_trust.agent_problem`) and each use is announced on
stderr and appended to :data:`LOG_FILE` in that home.

The answer is cached per process for the same database and environment:
one ``realpath`` of the link and a few ``stat`` calls the first time,
then a dict lookup (the board server connects per request). Standard
library only.
"""

import os
import sys
import time

OVERRIDE_ENV = "PM_REAL_HOME_FROM_CHECKOUT"
LOG_FILE = "checkout-access.log"
_ENV_KEYS = ("HOME", "PM_DB", "PM_HOME", OVERRIDE_ENV) + (
    "PM_AGENT", "CLAUDECODE", "ANTIGRAVITY_AGENT", "CODEX_THREAD_ID")

_cache = {}
_announced = set()


class NotInstalledApp(ValueError):
    """Code that isn't the installed app tried to open the real database.
    A ValueError, so ``pm`` exits 2 with the message."""


def running_package():
    """Real path of the ``pmtool`` package this process runs."""
    got = _cache.get("pkg")
    if got is None:
        got = _cache["pkg"] = os.path.realpath(
            os.path.dirname(os.path.abspath(__file__)))
    return got


def running_checkout():
    """Real path of the folder holding the running ``pmtool``."""
    return os.path.dirname(running_package())


def _same(a, b):
    try:
        if os.path.exists(a) and os.path.exists(b):
            return os.path.samefile(a, b)
    except OSError:
        pass
    return os.path.realpath(a) == os.path.realpath(b)


def _homes():
    from pmtool import plugin_trust
    return plugin_trust._homes()


def installed_app(db_file, env=None):
    """``(home folder, app link)`` when ``db_file`` is real (rules 1 and
    2 above), else None. ``home folder`` is the real home the file is in
    (or the database's own folder)."""
    from pmtool import home
    env = os.environ if env is None else env
    db_file = os.path.abspath(str(db_file))
    folder = os.path.dirname(db_file)
    resolved_home = None
    if env.get("PM_HOME"):
        try:
            res = home.resolve(env)
            if _same(res.db, db_file):
                resolved_home = res.home
        except ValueError:
            resolved_home = None
    for h in _homes():
        henv = dict(env, HOME=h)
        app = home.app_link(henv)
        if app is None:
            continue
        for d in home.default_db_paths(henv):
            real_folder = os.path.dirname(d)
            if _same(db_file, d) or _same(folder, real_folder) or (
                    resolved_home and _same(resolved_home, real_folder)):
                return real_folder, app
    return None


def _app_package(app):
    """Real path of ``<app>/pmtool``, or None for a dangling link."""
    target = os.path.realpath(app)
    pkg = os.path.join(target, "pmtool")
    return pkg if os.path.isdir(pkg) else None


def _tilde(path):
    h = os.path.expanduser("~")
    if h and (path == h or path.startswith(h + os.sep)):
        return "~" + path[len(h):]
    return path


def _file_version(path):
    """``user_version`` from the file header (bytes 60-63), no SQLite."""
    try:
        with open(path, "rb") as f:
            head = f.read(100)
    except OSError:
        return None
    if len(head) < 64 or not head.startswith(b"SQLite format 3\0"):
        return None
    return int.from_bytes(head[60:64], "big")


def problem(db_file, env=None):
    """Why this process may not open ``db_file`` (the refusal text), or
    None. Cached per database and environment."""
    env = os.environ if env is None else env
    key = (os.path.abspath(str(db_file)),) + tuple(env.get(k)
                                                   for k in _ENV_KEYS)
    if key in _cache:
        return _cache[key]
    why = _problem(db_file, env)
    _cache[key] = why
    return why


def _problem(db_file, env):
    found = installed_app(db_file, env)
    if found is None:
        return None
    folder, app = found
    pkg = _app_package(app)
    mine = running_package()
    if pkg is not None and _same(pkg, mine):
        return None
    override = (env.get(OVERRIDE_ENV) or "").strip()
    if override:
        refused = _override_problem(override)
        if refused is None:
            _note_override(folder, db_file)
            return None
        return refused
    from pmtool import db
    upgrade = ""
    have = _file_version(str(db_file))
    if have is not None and have < len(db.MIGRATIONS):
        upgrade = (" (it would upgrade it from schema version %d to %d)"
                   % (have, len(db.MIGRATIONS)))
    install = ("the installed app (%s) is %s" % (_tilde(app), pkg)
               if pkg is not None else
               "the installed app's link %s points at %s, which holds no "
               "pmtool (run ./install.sh in the checkout you use)"
               % (_tilde(app), os.path.realpath(app)))
    return ("refusing to open your real pm database %s from code that is "
            "not the installed app%s: this pm runs from %s, and %s. A "
            "checkout's code could change your real data before it is "
            "merged. To try this checkout, give it a database of its own: "
            "export PM_DB=\"$(mktemp -d)/pm.db\" (and PM_HOME next to it); "
            "or run the installed pm"
            % (_tilde(os.path.abspath(str(db_file))), upgrade, mine, install))


def _override_problem(value):
    from pmtool import plugin_trust
    agent = plugin_trust.agent_problem()
    if agent:
        return ("%s is only for you, at your own terminal: %s. Use a temp "
                "PM_DB instead" % (OVERRIDE_ENV, agent))
    if not _same(os.path.abspath(os.path.expanduser(value)),
                 running_checkout()):
        return ("%s=%s doesn't name the checkout this pm runs from (%s); set "
                "it to exactly that path to use this checkout's code on your "
                "real database" % (OVERRIDE_ENV, value, running_checkout()))
    return None


def _note_override(folder, db_file):
    """Say it on stderr (once per process and database) and log it."""
    mark = os.path.abspath(str(db_file))
    if mark in _announced:
        return
    _announced.add(mark)
    sys.stderr.write("pm: %s is set: this checkout (%s) opens your real "
                     "database %s\n" % (OVERRIDE_ENV, running_checkout(),
                                        mark))
    try:
        with open(os.path.join(folder, LOG_FILE), "a",
                  encoding="utf-8") as f:
            f.write("%s pid=%d checkout=%s db=%s argv=%s\n" % (
                time.strftime("%Y-%m-%dT%H:%M:%S"), os.getpid(),
                running_checkout(), mark, " ".join(sys.argv[1:2])))
    except OSError:
        pass


def check(db_file, env=None):
    """Raise :class:`NotInstalledApp` when :func:`problem` says why."""
    why = problem(db_file, env)
    if why:
        raise NotInstalledApp(why)


def reset():
    """Forget cached answers (tests)."""
    _cache.clear()
    _announced.clear()
