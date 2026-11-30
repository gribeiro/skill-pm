"""Plugin enable/disable state, digests, paths and the plugins log
(design section 5).

State lives in prefs through :mod:`pmtool.prefs`:

- ``plugins.enabled`` (global): ``{name: {"origin", "path", "digest",
  "version", "enabled_at"}}``;
- ``plugins.disabled`` (global, or project): a list of names; wins over
  ``default_enabled`` and ``plugins.enabled``.

:func:`read` never creates the DB: without one it returns empty state (only
default-enabled built-ins mount). Writers (:func:`enable`, :func:`disable`,
...) are what ``pm plugin`` calls. Standard library only.
"""

import json
import os
import sqlite3
import time

# hashlib and traceback are imported where used: pm status reads plugin
# state for the knowledge base (tests/test_startup_imports.py).

ENABLED_KEY = "plugins.enabled"
DISABLED_KEY = "plugins.disabled"
MAX_DIGEST_BYTES = 2 * 1024 * 1024
LOG_MAX_BYTES = 1024 * 1024
STATUS_FILE = "status.json"
LOG_FILE = "plugins.log"


# ---------------------------------------------------------------- paths

def pm_home():
    """``$PM_HOME``, else the DB's directory: ``pmtool.paths.pm_home``
    (open question 14)."""
    from pmtool import paths
    return paths.pm_home()


def user_dir(home=None):
    """``<pm home>/plugins``: user plugins, the log and status file."""
    return os.path.join(home or pm_home(), "plugins")


def data_dir(name, home=None, create=True):
    """``<pm home>/plugin-data/<name>``, created when ``create``."""
    d = os.path.join(home or pm_home(), "plugin-data", name)
    if create:
        os.makedirs(d, exist_ok=True)
    return d


def project_dir(repo_root):
    """``<repo root>/.pm/plugins``."""
    return os.path.join(repo_root, ".pm", "plugins")


# ---------------------------------------------------------------- digest

class DigestError(ValueError):
    """The plugin directory is too big to pin (over 2 MiB of content)."""


def digest(root):
    """``"sha256:<hex>"`` over the sorted relative paths and contents of
    every file under ``root``, skipping dotfiles and ``__pycache__``.
    DigestError over 2 MiB of content."""
    import hashlib
    files = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames
                             if d != "__pycache__" and not d.startswith("."))
        for name in filenames:
            if not name.startswith("."):
                files.append(os.path.relpath(os.path.join(dirpath, name),
                                             root).replace(os.sep, "/"))
    h = hashlib.sha256()
    total = 0
    for rel in sorted(files):
        full = os.path.join(root, *rel.split("/"))
        if not os.path.isfile(full):
            continue
        with open(full, "rb") as f:
            data = f.read(MAX_DIGEST_BYTES + 1)
        total += len(data)
        if total > MAX_DIGEST_BYTES:
            raise DigestError("plugin directory %s holds more than %d bytes; "
                              "too big to pin" % (root, MAX_DIGEST_BYTES))
        h.update(rel.encode("utf-8") + b"\0")
        h.update(str(len(data)).encode() + b"\0")
        h.update(data)
    return "sha256:" + h.hexdigest()


# ---------------------------------------------------------------- reading

class State:
    """``enabled``: the records dict; ``disabled``: names disabled globally;
    ``project_disabled``: names disabled for ``project``."""

    def __init__(self, enabled=None, disabled=(), project_disabled=(),
                 project=None):
        self.enabled = dict(enabled or {})
        self.disabled = set(disabled)
        self.project_disabled = set(project_disabled)
        self.project = project

    def is_disabled(self, name):
        return name in self.disabled or name in self.project_disabled

    def key(self):
        """Comparable snapshot (``sync`` acts only when it changes)."""
        return json.dumps([self.enabled, sorted(self.disabled),
                           sorted(self.project_disabled), self.project],
                          sort_keys=True, default=str)

    def __eq__(self, other):
        return isinstance(other, State) and self.key() == other.key()

    def __repr__(self):
        return "<State enabled=%s disabled=%s>" % (
            sorted(self.enabled), sorted(self.disabled | self.project_disabled))


def _names(value):
    if not isinstance(value, list):
        return set()
    return {v for v in value if isinstance(v, str)}


def _records(value):
    if not isinstance(value, dict):
        return {}
    return {k: v for k, v in value.items()
            if isinstance(k, str) and isinstance(v, dict)}


def read_conn(conn, project=None):
    """State from an open connection (KeyError-safe for unknown projects)."""
    from pmtool import prefs
    glob = prefs.list_prefs(conn, "global")
    proj = {}
    if project:
        try:
            proj = prefs.list_prefs(conn, "project", project)
        except (KeyError, ValueError):
            proj = {}
    return State(_records(glob.get(ENABLED_KEY)), _names(glob.get(DISABLED_KEY)),
                 _names(proj.get(DISABLED_KEY)), project)


def read(project=None):
    """State from the DB at ``db.db_path()``; empty if it doesn't exist.

    Read only: opened with ``mode=ro`` and never migrated, so reading
    plugin state can't upgrade or create a database. Empty, too, when
    this code may not open the database at all (a checkout on the real
    one, :mod:`pmtool.install_guard`) or doesn't know its schema; the
    command that then connects says why."""
    from pmtool import db, install_guard
    try:
        path = db.db_path()
    except install_guard.NotInstalledApp:
        return State(project=project)
    if not os.path.exists(str(path)):
        return State(project=project)
    if install_guard.problem(path) is not None:
        return State(project=project)
    try:
        conn = _open_read_only(str(path))
        version = conn.execute("PRAGMA user_version").fetchone()[0]
    except sqlite3.Error:
        return State(project=project)
    if version > len(db.MIGRATIONS):
        conn.close()
        return State(project=project)
    try:
        return read_conn(conn, project)
    except sqlite3.Error:
        return State(project=project)
    finally:
        conn.close()


def _open_read_only(path):
    from urllib.parse import quote
    conn = sqlite3.connect("file:%s?mode=ro" % quote(os.path.abspath(path)),
                           uri=True, timeout=10.0)
    conn.row_factory = sqlite3.Row
    return conn


# ---------------------------------------------------------------- writing

def _set_list(conn, scope, project, add=(), remove=()):
    from pmtool import db, prefs
    with db.write_tx(conn):  # read-modify-write: no lost update
        cur = prefs.list_prefs(conn, scope,
                               project if scope == "project" else None)
        names = _names(cur.get(DISABLED_KEY))
        new = (names | set(add)) - set(remove)
        if new == names:
            return sorted(new)
        prefs.set_pref(conn, scope, DISABLED_KEY, sorted(new) or None,
                       project if scope == "project" else None)
    return sorted(new)


def enable(conn, manifest, project=None):
    """Write the enable record for ``manifest`` (a :class:`Manifest`) and
    drop ``name`` from the global disabled list (and ``project``'s, if
    given). Built-ins are not hashed. Returns the record. DigestError if
    the directory is too big."""
    from pmtool import db, prefs
    rec = {"origin": manifest.origin,
           "path": os.path.realpath(manifest.root),
           "digest": None if manifest.origin == "builtin"
           else digest(manifest.root),
           "version": manifest.version,
           "enabled_at": db.now()}
    # Read-modify-write of shared lists: one write transaction, so two
    # plugins enabled at once both keep their record.
    with db.write_tx(conn):
        records = _records(prefs.list_prefs(conn, "global").get(ENABLED_KEY))
        records[manifest.name] = rec
        prefs.set_pref(conn, "global", ENABLED_KEY, records)
        _set_list(conn, "global", None, remove=[manifest.name])
        if project:
            _set_list(conn, "project", project, remove=[manifest.name])
    return rec


def disable(conn, name, project=None):
    """Add ``name`` to ``plugins.disabled`` (project layer if ``project``).
    The enable record is kept so a later enable needs no re-pin."""
    if project:
        return _set_list(conn, "project", project, add=[name])
    return _set_list(conn, "global", None, add=[name])


def undisable(conn, name, project=None):
    """Remove ``name`` from ``plugins.disabled`` at one layer."""
    if project:
        return _set_list(conn, "project", project, remove=[name])
    return _set_list(conn, "global", None, remove=[name])


def forget(conn, name):
    """Delete ``name``'s enable record (``pm plugin remove``). True if it
    existed."""
    from pmtool import db, prefs
    with db.write_tx(conn):
        records = _records(prefs.list_prefs(conn, "global").get(ENABLED_KEY))
        if name not in records:
            return False
        del records[name]
        prefs.set_pref(conn, "global", ENABLED_KEY, records or None)
    return True


# ---------------------------------------------------------------- log/status

def log(message, exc=None, home=None):
    """Append one line (plus ``exc``'s traceback) to the plugins log.
    Rotates to ``plugins.log.1`` past 1 MiB. Never raises."""
    import traceback
    try:
        d = user_dir(home)
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, LOG_FILE)
        try:
            if os.path.getsize(path) > LOG_MAX_BYTES:
                os.replace(path, path + ".1")
        except OSError:
            pass
        line = "%s %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S"),
                            " ".join(str(message).split()))
        if exc is not None:
            line += "".join(traceback.format_exception(
                type(exc), exc, exc.__traceback__))
        with open(path, "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass


def log_tail(lines=50, home=None):
    """The last ``lines`` lines of the plugins log ([] if none)."""
    try:
        with open(os.path.join(user_dir(home), LOG_FILE),
                  encoding="utf-8", errors="replace") as f:
            return f.read().splitlines()[-lines:]
    except OSError:
        return []


def read_status(home=None):
    """The last load outcome per plugin, ``{name: {...}}`` ({} if none)."""
    try:
        with open(os.path.join(user_dir(home), STATUS_FILE),
                  encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_status(status, home=None):
    """Rewrite ``status.json`` only when ``status`` differs. Never
    creates the plugins dir for an empty status. Returns True if written."""
    try:
        if read_status(home) == status:
            return False
        d = user_dir(home)
        if not status and not os.path.isdir(d):
            return False
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, STATUS_FILE)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(status, f, indent=2, sort_keys=True)
        os.replace(tmp, path)
        return True
    except Exception:
        return False
