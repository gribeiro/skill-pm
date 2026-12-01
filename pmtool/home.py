"""Where SkillPM keeps its data: the one resolver (docs/storage.md,
"Where pm's files live").

Every path pm derives from its home goes through :func:`resolve`. Three
homes have held pm's data, newest first (:func:`homes`): the SkillPM home
``~/.skillpm``, the ServicePM home ``~/.servicepm`` (before the rename to
SkillPM) and the oldest, ``~/.claude/pm``. The order, first match wins:

1. ``PM_DB``: the database file. pm's other files go in ``PM_HOME`` if
   set, else the database's folder (so a test's temp ``PM_DB`` keeps every
   file next to it).
2. ``PM_HOME``: the home, and the database ``PM_HOME/pm.db``.
3. ``~/.skillpm``, when it holds a completed-migration marker
   (:data:`MARKER`) or a database.
4. Each older home, newest first: when it holds a pointer (:data:`POINTER`,
   left by ``pm home migrate``), the home the pointer names, following
   pointer after pointer to the newest (a loop is refused); else, when it
   holds a database or a marker, that older home itself (not moved yet).
5. ``~/.skillpm``, for a fresh install.

**Never two databases.** While a migration is in progress (a journal,
:data:`JOURNAL`, in a destination with no marker; or a pointer whose
destination has no marker yet), steps 3 and 4 raise
:class:`MigrationInProgress` instead of picking a side, so no pm command
writes to either database. :func:`check_db_file` (run by every
``db.connect``) refuses a database whose folder holds a pointer naming it:
``PM_DB`` set to the old file gets :class:`DatabaseMoved`. An older pm that
knows none of this is stopped by triggers ``pm home migrate`` adds to the
old database (``home_migrate``).

Also here: :func:`location_risks` (network mounts and file-sync folders,
where SQLite's locking is unreliable) and the once-a-day warning
``db.connect`` prints for them. Standard library only; imports nothing
from ``pmtool``.
"""

import collections
import json
import os
import sys
import time

DB_NAME = "pm.db"
NEW_PARTS = (".skillpm",)            # the SkillPM home
SERVICEPM_PARTS = (".servicepm",)    # before the rename to SkillPM
OLD_PARTS = (".claude", "pm")        # the oldest, inside Claude Code's folder
GENERATIONS = (NEW_PARTS, SERVICEPM_PARTS, OLD_PARTS)   # newest first
POINTER = "moved.json"          # in the old home, once a migration started
JOURNAL = "migration.json"      # in the destination, while migrating
MARKER = "migrated.json"        # in the destination, written last
WARN_STAMP = ".location-warned"
APP_LINK = "app"                # install.sh's link to the checkout
MAX_HOPS = 8                    # pointers followed before giving up

# Entries a destination may already hold and still count as empty: the
# installer's link, the warning stamp, the migration lock, the board
# servers' records folder (pmtool.serve_presence), rolled-back leftovers
# (renamed aside, never deleted).
IGNORABLE = (APP_LINK, WARN_STAMP, ".migration.lock", "serve-running")
ROLLED_BACK_PREFIX = "rolled-back-"


class MigrationInProgress(ValueError):
    """A migration started and has not finished (or was interrupted):
    every pm command but ``pm home`` refuses until it is resumed or rolled
    back. A ValueError, so ``pm`` exits 2 with the message."""


class DatabaseMoved(ValueError):
    """The database named (``PM_DB``) was moved by ``pm home migrate``."""


class PointerLoop(ValueError):
    """The ``moved.json`` pointers lead round in a circle (only a hand edit
    can make one): pm refuses rather than guess."""


Resolution = collections.namedtuple(
    "Resolution", "db home source old new pointer journal marker")
# source: "PM_DB", "PM_HOME", "new", "pointer", "old" or "fresh". ``old``
# is the home a migration to ``new`` moves from: the older home holding
# the data when source is "old", else the newest older home that exists
# (``~/.servicepm`` when none does).


# ---------------------------------------------------------------- homes

def user_home(env=None):
    """``$HOME`` (as ``os.path.expanduser`` reads it) or the password
    database's home."""
    env = os.environ if env is None else env
    h = env.get("HOME")
    if h:
        return os.path.abspath(h)
    try:
        import pwd
        return pwd.getpwuid(os.getuid()).pw_dir
    except (ImportError, KeyError, OSError):
        return os.path.abspath(os.path.expanduser("~"))


def new_home(env=None):
    """``~/.skillpm``: the SkillPM home every host shares."""
    return os.path.join(user_home(env), *NEW_PARTS)


def servicepm_home(env=None):
    """``~/.servicepm``: the home before the rename to SkillPM."""
    return os.path.join(user_home(env), *SERVICEPM_PARTS)


def old_home(env=None):
    """``~/.claude/pm``: where pm kept everything before it had a home of
    its own (the oldest home)."""
    return os.path.join(user_home(env), *OLD_PARTS)


def homes(env=None):
    """Every home pm has used, newest first: ``~/.skillpm``,
    ``~/.servicepm``, ``~/.claude/pm``."""
    return [os.path.join(user_home(env), *parts) for parts in GENERATIONS]


def older_homes(env=None):
    """The homes before ``~/.skillpm``, newest first."""
    return homes(env)[1:]


def app_link(env=None):
    """The installed app's link (``install.sh``'s ``<home>/app``) that
    decides which checkout is "the installed app": the newest home's that
    exists as a link (``~/.skillpm/app``, else the one left in
    ``~/.servicepm`` by an install from before the rename), or None."""
    for h in homes(env):
        p = os.path.join(h, APP_LINK)
        if os.path.islink(p):
            return p
    return None


def _expand(path, env):
    if path.startswith("~"):
        rest = path[1:].lstrip("/")
        if path == "~" or path.startswith("~/"):
            path = os.path.join(user_home(env), rest)
        else:
            path = os.path.expanduser(path)
    return os.path.abspath(path)


def read_json(path):
    """The JSON object in ``path``, or None (missing, unreadable, not an
    object)."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def write_json_atomic(path, data):
    """Write ``data`` to ``path``: a temp file in the same folder, fsync,
    rename, fsync of the folder. A reader sees the old file or the new one,
    never a part."""
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    tmp = "%s.tmp-%d" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    fsync_dir(folder)


def fsync_dir(folder):
    try:
        fd = os.open(folder, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _in_progress(dest, old, pointer=None):
    return MigrationInProgress(
        "a SkillPM home migration from %s to %s has started and not "
        "finished, so pm won't read or write either database. Run `pm home "
        "status` to see where it stopped, then `pm home migrate` to finish "
        "it or `pm home migrate --rollback` to undo it" % (old, dest))


def _state_of(dest):
    """(journal, marker) dicts (or None) in ``dest``."""
    return (read_json(os.path.join(dest, JOURNAL)),
            read_json(os.path.join(dest, MARKER)))


def _pointer(h):
    return read_json(os.path.join(h, POINTER))


def follow(start, env=None):
    """Follow the ``moved.json`` pointers from home ``start``: ``(hops,
    stop)``. ``hops`` is ``[(home, pointer, dest)]`` for each pointer
    whose destination holds a finished-migration marker; ``stop`` is None
    when the chain ends in a home with no pointer (``hops[-1][2]``, or
    ``start`` itself), else ``(home, pointer, dest, journal)`` for a
    pointer whose destination has no marker yet: a migration in progress.
    Raises :class:`PointerLoop` when the pointers lead back to a home
    already visited."""
    env = os.environ if env is None else env
    cur = os.path.abspath(start)
    seen = {cur}
    hops = []
    while True:
        p = _pointer(cur)
        if not p or not p.get("to"):
            return hops, None
        dest = _expand(str(p["to"]), env)
        if dest in seen or len(hops) >= MAX_HOPS:
            raise PointerLoop(
                "the moved.json pointers lead round in a circle (%s points "
                "at %s, already visited): pm won't guess where your data "
                "is. Look at the moved.json files in %s and remove the "
                "wrong one" % (cur, dest, ", ".join(sorted(seen))))
        journal, marker = _state_of(dest)
        if marker is None:
            return hops, (cur, p, dest, journal)
        hops.append((cur, p, dest))
        seen.add(dest)
        cur = dest


def resolve(env=None, strict=True):
    """Where pm's database and home are (a :class:`Resolution`). With
    ``strict`` (every command but ``pm home``), a migration in progress
    raises :class:`MigrationInProgress`; without, it is reported in
    ``journal`` and the source is where the data still is."""
    env = os.environ if env is None else env
    new = new_home(env)
    older = older_homes(env)
    first_old = next((h for h in older if os.path.isdir(h)), older[0])
    pm_db, pm_home = env.get("PM_DB"), env.get("PM_HOME")
    if pm_db:
        db = _expand(pm_db, env)
        home = _expand(pm_home, env) if pm_home else os.path.dirname(db)
        return Resolution(db, home, "PM_DB", first_old, new, None, None,
                          None)
    if pm_home:
        home = _expand(pm_home, env)
        return Resolution(os.path.join(home, DB_NAME), home, "PM_HOME",
                          first_old, new, None, None, None)

    def res(h, source, old, pointer=None, journal=None, marker=None):
        return Resolution(os.path.join(h, DB_NAME), h, source, old, new,
                          pointer, journal, marker)

    journal, marker = _state_of(new)
    if marker is not None:  # (a journal too: killed between marker and done)
        src = _expand(str(marker.get("from") or first_old), env)
        return res(new, "new", src, _pointer(src), journal, marker)
    if journal is not None:
        src = _expand(str(journal.get("from") or first_old), env)
        if strict:
            raise _in_progress(new, src)
        return res(src, "old", src, _pointer(src), journal)
    if os.path.exists(os.path.join(new, DB_NAME)):
        return res(new, "new", first_old)
    for h in older:
        j, m = _state_of(h)
        if j is not None and m is None:
            # This older home is itself a destination, mid-migration.
            src = _expand(str(j.get("from") or h), env)
            if strict:
                raise _in_progress(h, src)
            return res(src, "old", src, _pointer(src), j)
        pointer = _pointer(h)
        if pointer is not None and pointer.get("to"):
            hops, stop = follow(h, env)
            if stop is not None:
                at, p, dest, j = stop
                if strict:
                    raise _in_progress(dest, at)
                return res(at, "old", at, p, j or read_json(
                    os.path.join(dest, JOURNAL)))
            last = hops[-1][2]
            m = read_json(os.path.join(last, MARKER))
            if last in older:  # moved to an older default home
                return res(last, "old", last, _pointer(last), None, m)
            return res(last, "pointer", h, pointer, None, m)
        if m is not None or os.path.exists(os.path.join(h, DB_NAME)):
            return res(h, "old", h, None, None, m)
    return res(new, "fresh", first_old)


def db_path(env=None):
    """The database file pm uses (absolute)."""
    return resolve(env).db


def pm_home(env=None):
    """pm's home folder (absolute): squads/, workers/, requests/,
    plugins/, plugin-data/, templates/, serve.json."""
    return resolve(env).home


def default_db_paths(env=None):
    """Every database that is the user's real one, whatever ``PM_DB`` and
    ``PM_HOME`` say: each home's ``pm.db`` (``~/.skillpm``,
    ``~/.servicepm``, ``~/.claude/pm``) and every database a pointer in
    them names (``pm home migrate --to``). For the Keychain choice, plugin
    trust and the installed-app guard."""
    env = dict(os.environ if env is None else env)
    out = [os.path.join(h, DB_NAME) for h in homes(env)]
    for h in homes(env):
        try:
            hops, stop = follow(h, env)
        except PointerLoop:
            hops, stop = [], None
        dests = [d for _, _, d in hops] + ([stop[2]] if stop else [])
        for d in dests:
            p = os.path.join(d, DB_NAME)
            if p not in out:
                out.append(p)
    return out


def _same(a, b):
    try:
        if os.path.exists(a) and os.path.exists(b):
            return os.path.samefile(a, b)
    except OSError:
        pass
    return os.path.realpath(a) == os.path.realpath(b)


def is_default_db(path, env=None):
    """True when ``path`` is (a link to) one of :func:`default_db_paths`."""
    path = os.path.abspath(str(path))
    return any(_same(path, d) for d in default_db_paths(env))


# ``pm serve --ensure`` starts its detached server with ``PM_DB`` set to
# the database it resolved (so both use the same one), which made that
# server's ``/api/home`` say "Set by PM_DB" when the user had set nothing.
# The launcher records here what the user's environment held.
LAUNCH_ENV = "PM_SERVE_LAUNCH_ENV"


def launch_record(env, db_file):
    """The value of :data:`LAUNCH_ENV` for a server started from ``env``
    on ``db_file``: the user's own ``PM_DB`` and ``PM_HOME`` (or null). A
    record ``env`` already holds for the same database is kept, so a
    server restarted by a server (a hand-over, an update) still knows."""
    prev = _launch_rec(env, db_file)
    if prev is not None:
        return env[LAUNCH_ENV]
    return json.dumps({"PM_DB": env.get("PM_DB") or None,
                       "PM_HOME": env.get("PM_HOME") or None,
                       "db": os.path.abspath(str(db_file))}, sort_keys=True)


def _launch_rec(env, db_file):
    try:
        rec = json.loads(env.get(LAUNCH_ENV) or "null")
    except ValueError:
        return None
    if not isinstance(rec, dict) or not isinstance(rec.get("db"), str) \
            or not _same(rec["db"], os.path.abspath(str(db_file))):
        return None
    return rec


def as_launched(env=None):
    """``env`` with ``PM_DB`` and ``PM_HOME`` as the user had them when
    ``pm serve --ensure`` started this server (:data:`LAUNCH_ENV`), so
    ``pm home status``'s reason describes what the user set. Unchanged
    without a record, when the record is for another database, or when
    the user's environment would now resolve to another database than
    the one in use."""
    env = os.environ if env is None else env
    current = env.get("PM_DB")
    if not current:
        return env
    rec = _launch_rec(env, _expand(current, env))
    if rec is None:
        return env
    out = dict(env)
    out.pop(LAUNCH_ENV, None)
    for name in ("PM_DB", "PM_HOME"):
        if isinstance(rec.get(name), str) and rec[name]:
            out[name] = rec[name]
        else:
            out.pop(name, None)
    try:
        res = resolve(out, strict=False)
    except ValueError:
        return env
    return out if _same(res.db, _expand(current, env)) else env


def check_db_file(path):
    """Refuse a database ``pm home migrate`` moved away (or is moving): its
    folder holds a pointer naming it, or is the destination of a migration
    not finished yet (a journal and no marker). Raises
    :class:`DatabaseMoved` or :class:`MigrationInProgress`; two ``stat``
    calls when there is neither."""
    folder = os.path.dirname(os.path.abspath(str(path)))
    journal_file = os.path.join(folder, JOURNAL)
    if os.path.exists(journal_file) and not os.path.exists(
            os.path.join(folder, MARKER)):
        # The destination of an unfinished migration: a resume copies the
        # database again over anything written here. Only the migration's
        # own process opens it (its pid is in the journal).
        journal = read_json(journal_file) or {}
        if journal.get("pid") != os.getpid():
            raise _in_progress(folder, journal.get("from") or "?")
    pointer_file = os.path.join(folder, POINTER)
    if not os.path.exists(pointer_file):
        return
    pointer = read_json(pointer_file) or {}
    moved = pointer.get("from_db") or os.path.join(folder, DB_NAME)
    if not _same(os.path.abspath(str(path)), moved):
        return
    dest = pointer.get("to") or "?"
    if pointer.get("state") == "done":
        newest = dest
        try:
            hops, stop = follow(folder)
            if hops and stop is None:
                newest = hops[-1][2]
        except PointerLoop:
            pass
        raise DatabaseMoved(
            "this database (%s) was moved to %s by `pm home migrate`%s; "
            "unset PM_DB (pm finds the current home itself) or set it to %s"
            % (path, dest, "" if newest == dest else
               " (and from there to %s)" % newest,
               os.path.join(newest, DB_NAME)))
    raise _in_progress(dest, folder)


# ---------------------------------------------------------------- location

# Folders file-sync clients keep in step with a server; SQLite's locks
# don't travel with the files, so two machines (or the client itself) can
# corrupt a database there.
_SYNC_PARTS = (
    ("Library", "Mobile Documents"),        # iCloud Drive
    ("Library", "CloudStorage"),            # Dropbox, OneDrive, Google Drive
)
_SYNC_TOP = ("Dropbox", "OneDrive", "Google Drive", "iCloud Drive",
             "My Drive")
_NET_TYPES = ("nfs", "smbfs", "afpfs", "webdav", "cifs", "smb", "smb2",
              "smb3", "ftp", "sshfs", "fuse.sshfs", "macfuse", "osxfuse",
              "9p", "ceph", "glusterfs", "fuse.rclone", "davfs", "ncpfs")


def _sync_by_path(real, env=None):
    home = os.path.realpath(user_home(env))
    parts = real.split(os.sep)
    for a, b in _SYNC_PARTS:
        for i in range(len(parts) - 1):
            if parts[i] == a and parts[i + 1] == b:
                return "a file-sync folder (%s)" % os.sep.join(
                    parts[:i + 3])
    if real == home or not real.startswith(home + os.sep):
        return None
    first = real[len(home) + 1:].split(os.sep)[0]
    for name in _SYNC_TOP:
        if first == name or first.startswith(name + " ") \
                or first.startswith(name + "-"):
            return "a file-sync folder (%s)" % os.path.join(home, first)
    if first in ("Desktop", "Documents") and sys.platform == "darwin" \
            and os.path.isdir(os.path.join(
                home, "Library", "Mobile Documents", "com~apple~CloudDocs",
                first)):
        return ("your %s folder, which iCloud Drive syncs (Desktop & "
                "Documents Folders is on)" % first)
    return None


_LIBC = {}


def _darwin_fs(path):
    """``(fstypename, local)`` from ``statfs(2)`` (no subprocess), or
    None."""
    try:
        import ctypes
        fn = _LIBC.get("statfs")
        if fn is None:
            import ctypes.util
            libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
            fn = _LIBC["statfs"] = (getattr(libc, "statfs$INODE64", None)
                                    or libc.statfs)
        buf = ctypes.create_string_buffer(4096)
        if fn(path.encode("utf-8"), buf) != 0:
            return None
        raw = buf.raw
        flags = int.from_bytes(raw[64:68], "little")
        name = raw[72:88].split(b"\0")[0].decode("ascii", "replace")
        return name, bool(flags & 0x1000)  # MNT_LOCAL
    except Exception:  # noqa: BLE001 - any ctypes problem: unknown
        return None


def _linux_fs(path):
    try:
        with open("/proc/self/mounts", encoding="utf-8") as f:
            rows = [ln.split() for ln in f]
    except OSError:
        return None
    best, kind = "", None
    for r in rows:
        if len(r) < 3:
            continue
        mp = r[1].replace("\\040", " ")
        if (path == mp or path.startswith(mp.rstrip("/") + "/")) \
                and len(mp) >= len(best):
            best, kind = mp, r[2]
    return (kind, kind not in _NET_TYPES) if kind else None


def _network(real):
    probe = real
    while probe and not os.path.exists(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            break
        probe = parent
    if sys.platform == "darwin":
        fs = _darwin_fs(probe)
    elif sys.platform.startswith("linux"):
        fs = _linux_fs(probe)
    else:
        fs = None
    if not fs:
        return None
    kind, local = fs
    if kind.lower() in _NET_TYPES or not local:
        return "a network drive (%s)" % kind
    return None


def location_risks(path, env=None):
    """Why ``path`` (a home or a database file) is a risky place for
    SQLite: ``[text]``, empty when it isn't. By path (iCloud Drive,
    Dropbox, OneDrive, Google Drive) and by the volume's file system."""
    real = os.path.realpath(os.path.abspath(str(path)))
    out = []
    sync = _sync_by_path(real, env)
    if sync:
        out.append(sync)
    net = _network(real)
    if net:
        out.append(net)
    return out


def risk_text(path, risks):
    return ("warning: %s is in %s. SQLite's locking is unreliable there, so "
            "the database can be corrupted; move it with `pm home migrate "
            "--to PATH` to a local folder outside any synced folder"
            % (path, " and ".join(risks)))


_RISKS = {}


def warn_location(db_file, stream=None):
    """``db.connect``'s warning: at most once a day per folder (a stamp
    file next to the database), never under ``--json``, never raises."""
    try:
        if "--json" in sys.argv[1:]:
            return False
        folder = os.path.dirname(os.path.abspath(str(db_file)))
        if folder not in _RISKS:  # one statfs per folder per process
            _RISKS[folder] = location_risks(db_file)
        risks = _RISKS[folder]
        if not risks:
            return False
        stamp = os.path.join(os.path.dirname(os.path.abspath(str(db_file))),
                             WARN_STAMP)
        today = time.strftime("%Y-%m-%d")
        try:
            with open(stamp, encoding="utf-8") as f:
                if f.read().strip() == today:
                    return False
        except OSError:
            pass
        (stream or sys.stderr).write("pm: %s\n" % risk_text(db_file, risks))
        try:
            with open(stamp, "w", encoding="utf-8") as f:
                f.write(today + "\n")
        except OSError:
            pass
        return True
    except Exception:  # noqa: BLE001 - a warning must never break connect
        return False
