"""Only the installed app touches your real home (docs/storage.md, "Which
code may open the real database").

On 2026-11-28 a worker ran ``cli.build_parser(...)`` from its worktree with
no ``PM_DB``; reading plugin state went through ``db.connect``, which
migrates, and the user's real database was upgraded by unmerged code. QA
then found the same mistake beside the database: a worktree's ``pm serve``
wrote the real home's ``serve.json`` and replaced the user's board, ``pm
plugin doctor`` wrote ``plugins/status.json`` there, and a database in a
subfolder (``backups/``) was migrated. So the rule is about the home, not
one file. One question, :func:`home_problem`: "is this code the installed
app for the home it is about to touch?", refused when all of these hold:

1. The path is inside a real home, at any depth, or is one of its
   databases by another name (a link, a hard link, other letter case):
   :func:`real_homes` lists them (the SkillPM home ``~/.skillpm``, the
   older ``~/.servicepm`` and ``~/.claude/pm``, and a ``pm home migrate
   --to`` destination, for ``$HOME`` and the password database's home).
2. That home is installed: its user has an installed app's link
   (``install.sh``'s link to the installed checkout): ``~/.skillpm/app``,
   else the ``~/.servicepm/app`` an install from before the rename left
   (:func:`pmtool.home.app_link`, the newest that exists). No link (a
   fresh or hand-made home, every test's temp home): no check, exactly as
   before. The one link guards all three homes, so the same checkout stays
   "the installed app" before, during and after ``pm home migrate`` moves
   the data from ``~/.servicepm`` to ``~/.skillpm`` (the migration makes
   ``~/.skillpm/app`` point where ``~/.servicepm/app`` does).
3. The running ``pmtool`` is not ``<app>/pmtool`` by real path
   (:func:`runs_installed_app`): a worktree, a copy, another clone. A
   dangling link counts as "not the same": run ``./install.sh``.

Where it is asked: :func:`resolve`, the one way pm finds its database and
home (``db.db_path()`` and ``paths.pm_home()``/``state_dir()`` go
through it), and :func:`check` in every ``db.connect`` (a path given
directly). Every state file (``serve.json``, ``serve-running/``,
``plugins/``, ``squads/``, ``workers/``, ``requests/``, ``roadmap/``,
logs, ``secrets.json``, templates, backups) is a path under that home, and
every process pm stops, signals or replaces (the board server, squad
leads, workers, the request assistant) is found through a record there or
in the database, so the refusal comes before any write and any signal.

Reads are refused as well as writes: a checkout's code reading or
writing the real data is never intended. The one way through is
:data:`OVERRIDE_ENV` set to the real path of the running checkout (the
folder holding ``pmtool``), so it can't be set by accident or once for
every checkout; it is the user's alone (refused under an agent marker,
:func:`pmtool.plugin_trust.agent_problem`) and each use is announced on
stderr and appended to :data:`LOG_FILE` in that home.

The answer is cached per process for the same path and environment: a
``realpath`` and a ``stat`` per folder level the first time, then a dict
lookup (the board server connects per request). Standard library only.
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
    """Code that isn't the installed app tried to touch the real home.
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


# ------------------------------------------------- the two extension points

def _user_homes(env):
    """``$HOME`` (of ``env``) and the password database's home (an agent
    can change ``HOME``, not the latter): :func:`plugin_trust._homes`."""
    from pmtool import home, plugin_trust
    out = []
    if env.get("HOME"):
        out.append(home.user_home(env))
    for h in plugin_trust._homes():
        if h not in out:
            out.append(h)
    return out


def real_homes(env=None):
    """``[(home folder, app link)]``: every real home, and the link that
    says which code is installed for it. From :mod:`pmtool.home`: for each
    user home, the folders of ``home.default_db_paths`` (``~/.skillpm``,
    ``~/.servicepm``, ``~/.claude/pm``, where a pointer says a migration
    moved it), each guarded by that user's newest app link
    (``home.app_link``: ``~/.skillpm/app``, else ``~/.servicepm/app``)."""
    from pmtool import home
    env = os.environ if env is None else env
    out = []
    for h in _user_homes(env):
        henv = dict(env, HOME=h)
        app = home.app_link(henv) or os.path.join(home.new_home(henv),
                                                  home.APP_LINK)
        for d in home.default_db_paths(henv):
            pair = (os.path.dirname(d), app)
            if pair not in out:
                out.append(pair)
    return out


def runs_installed_app(app):
    """The installed-app test for a home whose link is ``app``: True when
    nothing is installed (no link: no check) or the running ``pmtool`` is
    ``<app>/pmtool`` by real path; False for any other code and for a
    dangling link."""
    if not os.path.islink(app):
        return True
    pkg = _app_package(app)
    return pkg is not None and _same(pkg, running_package())


def _app_package(app):
    """Real path of ``<app>/pmtool``, or None for a dangling link."""
    target = os.path.realpath(app)
    pkg = os.path.join(target, "pmtool")
    return pkg if os.path.isdir(pkg) else None


# ------------------------------------------------------------ where a path is

def _ident(path):
    try:
        st = os.stat(path)
    except (OSError, ValueError):
        return None
    return st.st_dev, st.st_ino


def _key(path):
    p = os.path.normcase(os.path.realpath(path))
    return p.lower() if sys.platform == "darwin" else p


def _installed_homes(env):
    """The installed homes (their app link exists), indexed by folder
    identity and normalized real path, plus their databases' identities;
    once per process and environment."""
    from pmtool import home
    key = ("homes",) + _env_key(env)
    got = _cache.get(key)
    if got is None:
        by_id, by_key, dbs = {}, {}, {}
        for f, app in real_homes(env):
            if not os.path.islink(app):
                continue
            ident = _ident(f)
            if ident is not None:
                by_id.setdefault(ident, (f, app))
            by_key.setdefault(_key(f), (f, app))
            ident = _ident(os.path.join(f, home.DB_NAME))
            if ident is not None:
                dbs.setdefault(ident, (f, app))
        got = _cache[key] = (by_id, by_key, dbs)
    return got


def home_of(path, env=None):
    """``(home folder, app link)`` of the installed real home ``path`` is
    in, at any depth (rule 1 and 2), else None. By real path and by file
    identity, so a link, a hard link to a database or other letter case
    is found too."""
    env = os.environ if env is None else env
    by_id, by_key, dbs = _installed_homes(env)
    if not by_key:
        return None
    p = os.path.realpath(os.path.abspath(os.path.expanduser(str(path))))
    if dbs and os.path.isfile(p):  # a hard link to a real database
        ident = _ident(p)
        if ident in dbs:
            return dbs[ident]
    while True:
        ident = _ident(p)
        if ident is not None and ident in by_id:
            return by_id[ident]
        if _key(p) in by_key:
            return by_key[_key(p)]
        parent = os.path.dirname(p)
        if parent == p:
            return None
        p = parent


# ------------------------------------------------------------ the question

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


def _env_key(env):
    return tuple(env.get(k) for k in _ENV_KEYS)


def _cached(kind, path, env, fn):
    env = os.environ if env is None else env
    key = (kind, os.path.abspath(str(path))) + _env_key(env)
    if key in _cache:
        return _cache[key]
    why = fn(path, env)
    _cache[key] = why
    return why


def home_problem(path, env=None):
    """Why this process may not touch ``path`` (a file or folder in pm's
    home; the refusal text), or None. The one question; cached per path
    and environment."""
    return _cached("home", path, env, _home_problem)


def problem(db_file, env=None):
    """Why this process may not open the database ``db_file``, or None:
    :func:`home_problem` with the database's wording, and the database
    while ``PM_HOME`` names a real home. Cached."""
    return _cached("db", db_file, env, _problem)


def _home_problem(path, env):
    found = home_of(path, env)
    if found is None:
        return None
    folder, app = found
    return _refusal(folder, app, env, lambda mine, install: (
        "refusing to open your real pm database's home %s from code that "
        "is not the installed app: this pm runs from %s, and %s. A "
        "checkout's code could change your real data, or stop and replace "
        "your board, before it is merged. To try this checkout, give it a "
        "home of its own: export PM_DB=\"$(mktemp -d)/pm.db\" (and PM_HOME "
        "next to it); or run the installed pm"
        % (_tilde(folder), mine, install)), path)


def _problem(db_file, env):
    from pmtool import home
    found = home_of(db_file, env)
    if found is None and env.get("PM_HOME"):
        try:
            res = home.resolve(env)
            if _same(res.db, os.path.abspath(str(db_file))):
                found = home_of(res.home, env)
        except ValueError:
            found = None
    if found is None:
        return None
    folder, app = found

    def text(mine, install):
        from pmtool import db
        upgrade = ""
        have = _file_version(str(db_file))
        if have is not None and have < len(db.MIGRATIONS):
            upgrade = (" (it would upgrade it from schema version %d to %d)"
                       % (have, len(db.MIGRATIONS)))
        return ("refusing to open your real pm database %s from code that "
                "is not the installed app%s: this pm runs from %s, and %s. "
                "A checkout's code could change your real data before it is "
                "merged. To try this checkout, give it a database of its "
                "own: export PM_DB=\"$(mktemp -d)/pm.db\" (and PM_HOME next "
                "to it); or run the installed pm"
                % (_tilde(os.path.abspath(str(db_file))), upgrade, mine,
                   install))
    return _refusal(folder, app, env, text, db_file)


def _refusal(folder, app, env, text, path):
    if runs_installed_app(app):
        return None
    override = (env.get(OVERRIDE_ENV) or "").strip()
    if override:
        refused = _override_problem(override)
        if refused is None:
            _note_override(folder, path)
            return None
        return refused
    pkg = _app_package(app)
    install = ("the installed app (%s) is %s" % (_tilde(app), pkg)
               if pkg is not None else
               "the installed app's link %s points at %s, which holds no "
               "pmtool (run ./install.sh in the checkout you use)"
               % (_tilde(app), os.path.realpath(app)))
    return text(running_package(), install)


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


def _note_override(folder, path):
    """Say it on stderr (once per process and home) and log it."""
    if folder in _announced:
        return
    _announced.add(folder)
    sys.stderr.write("pm: %s is set: this checkout (%s) opens your real "
                     "pm home %s\n" % (OVERRIDE_ENV, running_checkout(),
                                       folder))
    try:
        with open(os.path.join(folder, LOG_FILE), "a",
                  encoding="utf-8") as f:
            f.write("%s pid=%d checkout=%s path=%s argv=%s\n" % (
                time.strftime("%Y-%m-%dT%H:%M:%S"), os.getpid(),
                running_checkout(), os.path.abspath(str(path)),
                " ".join(sys.argv[1:2])))
    except OSError:
        pass


def check(db_file, env=None):
    """Raise :class:`NotInstalledApp` when :func:`problem` says why."""
    why = problem(db_file, env)
    if why:
        raise NotInstalledApp(why)


def check_home(path, env=None):
    """Raise :class:`NotInstalledApp` when :func:`home_problem` says why."""
    why = home_problem(path, env)
    if why:
        raise NotInstalledApp(why)


def resolve(env=None, strict=True):
    """:func:`pmtool.home.resolve`, refused (:class:`NotInstalledApp`)
    when its database or home may not be touched by this code. What
    ``db.db_path()`` and ``paths.pm_home()`` use."""
    from pmtool import home
    res = home.resolve(env, strict)
    check(res.db, env)
    check_home(res.home, env)
    return res


def reset():
    """Forget cached answers (tests)."""
    _cache.clear()
    _announced.clear()
