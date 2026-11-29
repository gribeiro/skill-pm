"""``pm home migrate``: move pm's data from the old home (``~/.claude/pm``)
to the ServicePM home (``~/.servicepm``, or ``--to PATH``) without losing
it and without ever leaving two writable databases (docs/storage.md,
"Moving to the ServicePM home").

The steps, each recorded in a journal (``<dest>/migration.json``) before
the next one starts, so an interrupted run resumes (``pm home migrate``
again) or rolls back (``pm home migrate --rollback``):

0. **Checks** (:func:`preflight`), read-only, nothing written or logged
   until they all pass: the source is the old home and holds the database;
   no ``pm serve`` (recorded or in a terminal: :mod:`pmtool.serve_presence`),
   squad lead, ``pm worker`` run or request assistant is alive and no merge
   lock is held; the destination is empty (or holds this migration's
   journal; a dead run's journal temp file doesn't count), is not inside the old home, and is not on a
   network drive or in a file-sync folder; there is room for the copy.
1. ``lock``: ``BEGIN EXCLUSIVE`` on the old database (2 s, else another pm
   is writing: refused). Held until step 8, so nobody writes meanwhile.
2. ``journal``: the journal in the destination and the pointer
   (``moved.json``, state ``migrating``) in the old home. From here every
   other pm command refuses (:mod:`pmtool.home`).
3. ``copy_db``: the SQLite backup API, from a second connection reading a
   snapshot (WAL-safe), to ``<dest>/pm.db.partial``.
4. ``verify``: ``integrity_check``, ``user_version``, and per table the
   row count and a SHA-256 of its rows, against the source.
5. ``copy_files``: everything else in the old home (squad logs, worker
   and request state, the transcripts archive, plugins and plugin data,
   templates, ``backups/`` unless ``--no-backups``, ``secrets.json`` with
   its mode). Not copied: the database's own files, ``serve.json``,
   ``serve.log`` and ``serve-running/`` (the servers', rewritten at their
   next start), lock files.
6. ``rewrite``: in one transaction **on the copy only**, absolute paths
   into the old home stored in the database (:func:`scan_paths`: every
   JSON value and every whole-value path in every text column), then the
   same in the copied ``.json`` state files and transcript-archive headers;
   a ``home_migrate`` event.
7. ``place_db``: ``pm.db.partial`` renamed to ``pm.db``.
8. ``freeze``: triggers on every table of the old database that abort any
   write with "ServicePM moved this database to ...", committed with the
   lock released. An older pm (which can't know to follow the pointer),
   or anything with ``PM_DB`` set to the old file, can still read but can
   never write there.
9. ``marker``: ``<dest>/migrated.json``, written atomically, last. From
   here pm uses the destination.
10. ``done``: the pointer says ``done``; the journal is removed.

The old home keeps every file as it was; only the pointer is added and the
old database gets the freeze triggers (its rows are unchanged).
``--rollback`` undoes either an interrupted or a finished migration (a
finished one only while the new database has nothing written since, by
event or by any table's rows, heartbeats aside: :mod:`pmtool.home_guards`):
the destination's entries this migration created are moved aside into
``<dest>/rolled-back-<time>/`` (never deleted), the triggers are dropped,
the pointer is removed and the journal last.

``PM_HOME_MIGRATE_FAULT=<step>:kill|raise`` (tests only) kills the process
or raises right after ``<step>``.
"""

import contextlib
import fcntl
import hashlib
import json
import os
import shutil
import sqlite3
import stat
import sys
import time
from datetime import datetime, timezone

from pmtool import home, home_guards, serve_presence, usage_mask

STEPS = ("lock", "journal", "copy_db", "verify", "copy_files", "rewrite",
         "place_db", "freeze", "marker", "done")
FAULT_ENV = "PM_HOME_MIGRATE_FAULT"
EVENT = "home_migrate"
PARTIAL = home.DB_NAME + ".partial"
FREEZE_TABLE = "_servicepm_moved"
FREEZE_PREFIX = "_servicepm_moved_"
LOCK_TIMEOUT_S = 2.0
SPACE_MARGIN = 16 * 1024 * 1024

# Top-level entries of the old home that are not copied, and why.
DB_FILES = (home.DB_NAME, home.DB_NAME + "-wal", home.DB_NAME + "-shm",
            home.DB_NAME + "-journal")
NOT_COPIED = {
    "serve.json": "the board server's state: rewritten when it next starts",
    "serve.log": "the board server's log: a new one starts with it",
    serve_presence.FOLDER: "running board servers' records",
    home.POINTER: "the pointer this command writes",
    home.WARN_STAMP: "a warning stamp",
    "secrets.json.lock": "a lock file",
}


class MigrateError(ValueError):
    """A check refused the migration (nothing was written), or a step
    failed (the journal says where)."""


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _stamp():
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _fault(step):
    spec = os.environ.get(FAULT_ENV) or ""
    name, _, how = spec.partition(":")
    if name != step:
        return
    if how == "kill":
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(137)
    raise MigrateError("injected failure after step %s" % step)


@contextlib.contextmanager
def pinned(old):
    """Run with ``PM_DB``/``PM_HOME`` naming the old home, so the state
    lookups the checks make (squad and worker state files) read it and
    don't hit the resolver's refusal once the journal exists."""
    keep = {k: os.environ.get(k) for k in ("PM_DB", "PM_HOME")}
    os.environ["PM_DB"] = os.path.join(os.path.abspath(old), home.DB_NAME)
    os.environ["PM_HOME"] = os.path.abspath(old)
    try:
        yield
    finally:
        for k, v in keep.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _q(s):
    return '"%s"' % s.replace('"', '""')


# ---------------------------------------------------------------- database

def _tables(conn):
    return [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT"
        " LIKE 'sqlite_%' AND sql NOT LIKE 'CREATE VIRTUAL%' ORDER BY name")
        if r[0] != FREEZE_TABLE]


def table_digest(conn, table):
    """``(rows, sha256 hex)`` of ``table``'s rows in rowid order (else in
    column order), every value with its type."""
    h = hashlib.sha256()
    n = 0
    try:
        cur = conn.execute("SELECT * FROM %s ORDER BY rowid" % _q(table))
    except sqlite3.OperationalError:  # WITHOUT ROWID
        ncol = len(conn.execute("PRAGMA table_info(%s)" % _q(table))
                   .fetchall())
        cur = conn.execute("SELECT * FROM %s ORDER BY %s" % (
            _q(table), ", ".join(str(i + 1) for i in range(ncol))))
    for row in cur:
        n += 1
        h.update(repr(tuple((type(v).__name__, v) for v in row))
                 .encode("utf-8"))
        h.update(b"\n")
    return n, h.hexdigest()


def snapshot(conn):
    """``{user_version, tables: {name: [rows, sha256]}}``."""
    return {"user_version": conn.execute("PRAGMA user_version")
            .fetchone()[0],
            "tables": {t: list(table_digest(conn, t)) for t in _tables(conn)}}


def _ro(path):
    conn = sqlite3.connect("file:%s?mode=ro" % path, uri=True,
                           timeout=LOCK_TIMEOUT_S)
    conn.row_factory = sqlite3.Row
    return conn


def _text_columns(conn, table):
    return [r[1] for r in conn.execute("PRAGMA table_info(%s)" % _q(table))
            if (r[2] or "").upper() in ("TEXT", "")]


def _spellings(old, new):
    pairs = [(os.path.abspath(old), os.path.abspath(new))]
    real = os.path.realpath(old)
    if real != pairs[0][0]:
        pairs.append((real, os.path.abspath(new)))
    return pairs


def _rewriter(old, new):
    from pmtool import project_rename
    return project_rename.Rewriter("\0", "\0", (), _spellings(old, new))


def _rewrite_value(raw, rw):
    """``(new text or None, kind)``: kind ``json`` (paths inside a JSON
    value), ``path`` (the whole value is a path) or ``text`` (a mention
    inside free text: left as written)."""
    s = raw.strip()
    if s[:1] in ("{", "["):
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        if data is not None:
            before = rw.n
            out = rw.value(data)
            if rw.n != before:
                return json.dumps(out, sort_keys=True), "json"
            return None, "text"
    if os.path.isabs(raw) and "\n" not in raw:
        p = rw.path(raw)
        if p is not None:
            rw.n += 1
            return p, "path"
    return None, "text"


def scan_paths(conn, old, new, apply=False):
    """Where the database stores paths into ``old``: ``{"table.column":
    {"json": n, "path": n, "text": n}}`` (non-zero only). With ``apply``,
    rewrites the ``json`` and ``path`` ones to ``new`` (the caller holds
    the transaction); ``text`` mentions (free text: notes, comments,
    bodies) stay as written."""
    rw = _rewriter(old, new)
    needles = [a for a, _ in _spellings(old, new)]
    found = {}
    for t in _tables(conn):
        for c in _text_columns(conn, t):
            where = " OR ".join("instr(%s, ?) > 0" % _q(c) for _ in needles)
            rows = conn.execute(
                "SELECT rowid, %s FROM %s WHERE %s" % (_q(c), _q(t), where),
                needles).fetchall()
            for rowid, raw in rows:
                if not isinstance(raw, str):
                    continue
                out, kind = _rewrite_value(raw, rw)
                counts = found.setdefault("%s.%s" % (t, c), {})
                counts[kind] = counts.get(kind, 0) + 1
                if apply and out is not None:
                    conn.execute("UPDATE %s SET %s = ? WHERE rowid = ?"
                                 % (_q(t), _q(c)), (out, rowid))
    return found


def freeze_sql(conn, to_db):
    msg = ("ServicePM moved this database to %s (pm home migrate). Use the "
           "current pm: run install.sh from your ServicePM checkout"
           % to_db).replace("'", "''")
    out = ["CREATE TABLE IF NOT EXISTS %s (to_db TEXT, at TEXT)"
           % FREEZE_TABLE,
           "DELETE FROM %s" % FREEZE_TABLE,
           "INSERT INTO %s VALUES ('%s', '%s')" % (
               FREEZE_TABLE, to_db.replace("'", "''"), _now())]
    for t in _tables(conn):
        for op in ("INSERT", "UPDATE", "DELETE"):
            name = "%s%s_%s" % (FREEZE_PREFIX, t, op.lower())
            out.append("CREATE TRIGGER IF NOT EXISTS %s BEFORE %s ON %s "
                       "BEGIN SELECT RAISE(ABORT, '%s'); END"
                       % (_q(name), op, _q(t), msg))
    return out


def unfreeze(conn):
    """Drop the freeze triggers and table (in the caller's transaction);
    returns how many triggers were dropped."""
    names = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'trigger' AND"
        " substr(name, 1, ?) = ?", (len(FREEZE_PREFIX), FREEZE_PREFIX))]
    for n in names:
        conn.execute("DROP TRIGGER IF EXISTS %s" % _q(n))
    conn.execute("DROP TABLE IF EXISTS %s" % FREEZE_TABLE)
    return len(names)


def frozen(path):
    """True when the database at ``path`` has the freeze table."""
    if not os.path.exists(path):
        return False
    try:
        conn = _ro(path)
        try:
            return conn.execute(
                "SELECT 1 FROM sqlite_master WHERE name = ?",
                (FREEZE_TABLE,)).fetchone() is not None
        finally:
            conn.close()
    except sqlite3.Error:
        return False


# ---------------------------------------------------------------- files

def _size(path):
    if os.path.islink(path):
        return 0
    if os.path.isfile(path):
        return os.path.getsize(path)
    total = 0
    for base, _, names in os.walk(path):
        for n in names:
            p = os.path.join(base, n)
            if not os.path.islink(p):
                try:
                    total += os.path.getsize(p)
                except OSError:
                    pass
    return total


def _is_backup(name):
    return name == "backups" or name.startswith(home.DB_NAME
                                                + ".secrets-backup-")


def file_plan(old, include_backups=True):
    """``(copy, skip)``: ``[{name, kind, bytes}]`` to copy and
    ``[{name, why}]`` left behind, for the old home's top-level entries."""
    copy, skip = [], []
    try:
        names = sorted(os.listdir(old))
    except OSError:
        names = []
    for n in names:
        p = os.path.join(old, n)
        if n in DB_FILES:
            continue
        if n in NOT_COPIED:
            skip.append({"name": n, "why": NOT_COPIED[n]})
        elif n.endswith(".lock") and os.path.isfile(p):
            skip.append({"name": n, "why": "a lock file"})
        elif ".tmp" in n and os.path.isfile(p):
            skip.append({"name": n, "why": "a temporary file"})
        elif _is_backup(n) and not include_backups:
            skip.append({"name": n, "why": "a backup (--no-backups)"})
        else:
            kind = ("backup" if _is_backup(n) else
                    "secrets" if n == "secrets.json" else
                    "folder" if os.path.isdir(p) and not os.path.islink(p)
                    else "file")
            copy.append({"name": n, "kind": kind, "bytes": _size(p)})
    return copy, skip


def _copy_entry(src, dst):
    if os.path.islink(src):
        if os.path.lexists(dst):
            os.unlink(dst)
        os.symlink(os.readlink(src), dst)
    elif os.path.isdir(src):
        shutil.copytree(src, dst, symlinks=True, dirs_exist_ok=True)
    else:
        shutil.copy2(src, dst)  # keeps the mode: secrets.json stays 0600
        if os.path.basename(src) == "secrets.json":
            os.chmod(dst, stat.S_IMODE(os.stat(src).st_mode) & 0o600)


def _rewrite_files(path, rw):
    from pmtool import project_rename
    if os.path.isdir(path) and not os.path.islink(path):
        return project_rename.rewrite_files(path, rw)
    return 0


# ---------------------------------------------------------------- checks

def _pid_alive(pid):
    from pmtool import squad_runtime
    try:
        return bool(pid) and squad_runtime.pid_exists(int(pid))
    except (TypeError, ValueError):
        return False


def _json_files(folder):
    out = []
    for base, _, names in os.walk(folder):
        out += [os.path.join(base, n) for n in sorted(names)
                if n.endswith(".json")]
    return out


def running(old, old_db):
    """What is still running on the old home: ``[text]``."""
    from pmtool import (assistant, merge_train, squad_runtime, squads,
                        worker_runtime)
    out = []
    st = home.read_json(os.path.join(old, "serve.json")) or {}
    recorded = st.get("pid") if _pid_alive(st.get("pid")) else None
    if recorded:
        out.append("pm serve is running (pid %s): stop it with `pm serve "
                   "--stop`" % st["pid"])
    # Also a `pm serve` in a terminal, which writes no serve.json.
    out.extend(home_guards.serve_problems(old, recorded))
    if os.path.exists(old_db):
        conn = _ro(old_db)
        try:
            rows = conn.execute(
                "SELECT * FROM squads WHERE lead_pid IS NOT NULL").fetchall()
        except sqlite3.Error:
            rows = []
        finally:
            conn.close()
        for r in rows:
            sq = dict(r)
            if squads.lead_running(sq):
                out.append("squad %s's lead is running in project %s (pid "
                           "%s): stop it with `pm squad stop %s -p %s`"
                           % (sq["name"], sq["project"], sq["lead_pid"],
                              sq["name"], sq["project"]))
    for p in _json_files(os.path.join(old, "workers")):
        st = squad_runtime.read_json(p)
        if st.get("status") == "running" and st.get("pid") \
                and worker_runtime.wrapper_alive(st["pid"]):
            out.append("pm worker %s is running (pid %s)"
                       % (os.path.basename(p)[:-5], st["pid"]))
    for p in _json_files(os.path.join(old, "requests")):
        st = squad_runtime.read_json(p)
        try:
            alive = assistant._running(assistant._last_run(st))
        except Exception:  # noqa: BLE001 - an odd state file: not running
            alive = False
        if alive:
            out.append("a request's PM assistant is running (%s)" % p)
    try:
        names = sorted(os.listdir(old))
    except OSError:
        names = []
    for n in names:
        if n.startswith("merge") and n.endswith(".lock") \
                and merge_train.lock_held(os.path.join(old, n)):
            # A name found on disk (merge-qa-s15-main.lock looks generated
            # to the masker): readable in the error.
            out.append("a `pm merge` holds the merge lock (%s)"
                       % usage_mask.own(n))
    return out


def _existing_parent(path):
    p = os.path.abspath(path)
    while not os.path.exists(p):
        parent = os.path.dirname(p)
        if parent == p:
            break
        p = parent
    return p


def dest_state(dest, old):
    """``(state, extra entries)``: ``empty``, ``resume`` (this
    migration's journal) or ``busy``."""
    journal = home.read_json(os.path.join(dest, home.JOURNAL))
    if journal is not None:
        same = os.path.abspath(journal.get("from") or "") == \
            os.path.abspath(old)
        return ("resume" if same else "busy"), []
    if os.path.exists(os.path.join(dest, home.MARKER)):
        return "busy", [home.MARKER]
    try:
        names = sorted(os.listdir(dest))
    except FileNotFoundError:
        return "empty", []
    except OSError:
        return "busy", ["(can't list it)"]
    # Names found on disk, not typed: an error naming them keeps them
    # readable (migration.json.tmp-12345 looks generated to the masker).
    extra = [usage_mask.own(n) for n in names if n not in home.IGNORABLE
             and not n.startswith(home.ROLLED_BACK_PREFIX)
             and not home_guards.leftover_tmp(n)]
    return ("busy" if extra else "empty"), extra


def preflight(old, dest, include_backups=True):
    """Every check, read-only: ``{problems: [text], warnings, copy, skip,
    bytes, free, dest_state, paths, db_bytes}``."""
    with pinned(old):
        return _preflight(old, dest, include_backups)


def _preflight(old, dest, include_backups):
    old, dest = os.path.abspath(old), os.path.abspath(dest)
    old_db = os.path.join(old, home.DB_NAME)
    problems, warnings = [], []
    out = {"from": old, "to": dest, "from_db": old_db,
           "to_db": os.path.join(dest, home.DB_NAME), "problems": problems,
           "warnings": warnings}
    if not os.path.exists(old_db):
        problems.append("%s has no database: nothing to migrate" % old)
        out.update(copy=[], skip=[], bytes=0, free=None, paths={},
                   dest_state="empty", db_bytes=0)
        return out
    ro, rd = os.path.realpath(old), os.path.realpath(_existing_parent(dest))
    rdest = os.path.join(rd, os.path.relpath(dest, _existing_parent(dest)))
    rdest = os.path.normpath(rdest)
    if rdest == ro or rdest.startswith(ro + os.sep) \
            or ro.startswith(rdest + os.sep):
        problems.append("the destination %s must not be the old home, "
                        "inside it or around it" % dest)
    state, extra = dest_state(dest, old)
    out["dest_state"] = state
    if state == "busy":
        problems.append("the destination %s is not empty (%s): pick an "
                        "empty folder with --to PATH" % (
                            dest, ", ".join(extra[:5]) or "a migration "
                            "from somewhere else"))
    risks = home.location_risks(dest)
    if risks:
        problems.append("the destination %s is in %s, where SQLite's "
                        "locking is unreliable: pick a local folder with "
                        "--to PATH" % (dest, " and ".join(risks)))
    problems.extend(running(old, old_db))
    copy, skip = file_plan(old, include_backups)
    db_bytes = sum(_size(os.path.join(old, n)) for n in DB_FILES)
    need = db_bytes + sum(c["bytes"] for c in copy)
    try:
        free = shutil.disk_usage(_existing_parent(dest)).free
    except OSError:
        free = None
    if free is not None and free < need * 1.1 + SPACE_MARGIN:
        problems.append("not enough free space at %s: the copy needs about "
                        "%s and %s is free" % (dest, _human(need * 1.1 +
                                                            SPACE_MARGIN),
                                               _human(free)))
    try:
        conn = _ro(old_db)
        try:
            out["paths"] = scan_paths(conn, old, dest)
            out["user_version"] = conn.execute(
                "PRAGMA user_version").fetchone()[0]
        finally:
            conn.close()
    except sqlite3.Error as e:
        problems.append("can't read %s: %s" % (old_db, e))
        out["paths"] = {}
    if any(c["kind"] == "backup" for c in copy):
        warnings.append("backups are copied too (%s); pass --no-backups to "
                        "leave them in the old home" % _human(sum(
                            c["bytes"] for c in copy
                            if c["kind"] == "backup")))
    out.update(copy=copy, skip=skip, bytes=need, free=free,
               db_bytes=db_bytes)
    return out


def _human(n):
    if n is None:
        return "unknown"
    n = float(n)
    for unit in ("bytes", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return ("%d %s" % (n, unit)) if unit == "bytes" else \
                ("%.1f %s" % (n, unit))
        n /= 1024


# ---------------------------------------------------------------- run

class _Run:
    """One migration or rollback: the journal and the locks."""

    def __init__(self, old, dest):
        self.old, self.dest = os.path.abspath(old), os.path.abspath(dest)
        self.old_db = os.path.join(self.old, home.DB_NAME)
        self.new_db = os.path.join(self.dest, home.DB_NAME)
        self.journal_path = os.path.join(self.dest, home.JOURNAL)
        self.pointer_path = os.path.join(self.old, home.POINTER)
        self.journal = None
        self.lock_file = None
        self.made_dest = False

    def flock(self):
        if not os.path.isdir(self.dest):
            os.makedirs(self.dest, mode=0o700)
            self.made_dest = True
        self.lock_file = open(os.path.join(self.dest, ".migration.lock"),
                              "a+")
        try:
            fcntl.flock(self.lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.release()
            raise MigrateError("another `pm home migrate` is running on %s"
                               % self.dest) from None

    def release(self):
        if self.lock_file is not None:
            self.lock_file.close()
            self.lock_file = None

    def undo_dest(self):
        """A refused start: remove the destination folder if this run made
        it and it holds only the lock file."""
        self.release()
        if self.made_dest:
            try:
                os.unlink(os.path.join(self.dest, ".migration.lock"))
                os.rmdir(self.dest)
            except OSError:
                pass

    def write_journal(self, **changes):
        self.journal.update(changes)
        self.journal["updated"] = _now()
        home.write_json_atomic(self.journal_path, self.journal)

    def step(self, name):
        done = list(self.journal.get("steps") or [])
        if name not in done:
            done.append(name)
        self.write_journal(step=name, steps=done)
        _fault(name)

    def lock_db(self, path):
        conn = sqlite3.connect(path, timeout=LOCK_TIMEOUT_S,
                               isolation_level=None)
        try:
            conn.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as e:
            conn.close()
            raise MigrateError(
                "another pm process is writing to %s (%s): wait for it to "
                "finish and run this again" % (path, e)) from None
        return conn


def migrate(old, dest, include_backups=True, out=None):
    """Run (or resume) the migration from ``old`` to ``dest``; returns a
    summary dict. Raises :class:`MigrateError` when a check refuses
    (nothing written) or a step fails (the journal records the last step
    done; run it again to resume, or :func:`rollback`)."""
    with pinned(old):
        return _migrate(old, dest, include_backups, out)


def _migrate(old, dest, include_backups, out):
    say = out or (lambda s: None)
    pre = _preflight(old, dest, include_backups)
    if pre["problems"]:
        raise MigrateError("not migrating:\n  " + "\n  ".join(
            pre["problems"]))
    r = _Run(old, dest)
    r.flock()
    lock = None
    try:
        try:
            lock = r.lock_db(r.old_db)
        except MigrateError:
            r.undo_dest()
            raise
        # Checked again under the locks: nothing started meanwhile.
        again = running(r.old, r.old_db)
        if again:
            lock.close()
            r.undo_dest()
            raise MigrateError("not migrating:\n  " + "\n  ".join(again))
        # A run killed inside its first journal write left only a temp file.
        home_guards.remove_leftover_tmp(r.dest)
        resumed = home.read_json(r.journal_path)
        r.journal = resumed or {
            "version": 1, "from": r.old, "to": r.dest, "from_db": r.old_db,
            "to_db": r.new_db, "started": _now(), "steps": [],
            "created": [], "backups": include_backups}
        r.journal["pid"] = os.getpid()
        if resumed is not None:
            say("Resuming the migration that stopped after step %s."
                % (resumed.get("step") or "(none)"))
        _fault("lock")
        if resumed is not None and os.path.exists(
                os.path.join(r.dest, home.MARKER)):
            # Stopped after the marker: pm may already have written to the
            # new database, so nothing is copied again; only step 10.
            lock.execute("ROLLBACK")
            lock.close()
            lock = None
            return _finish(r, resumed)
        # 2. journal and pointer
        r.write_journal()
        home.write_json_atomic(r.pointer_path, {
            "version": 1, "state": "migrating", "to": r.dest,
            "from_db": r.old_db, "db": r.new_db, "at": _now()})
        r.step("journal")
        say("Locked %s; journal at %s." % (r.old_db, r.journal_path))
        # 3. copy the database from a snapshot
        partial = os.path.join(r.dest, PARTIAL)
        for suffix in ("", "-wal", "-shm", "-journal"):
            if os.path.exists(partial + suffix):
                os.unlink(partial + suffix)
        src = sqlite3.connect("file:%s?mode=ro" % r.old_db, uri=True)
        try:
            src.execute("BEGIN")
            before = snapshot(src)
            dst = sqlite3.connect(partial)
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
        os.chmod(partial, 0o600)
        r.step("copy_db")
        # 4. verify
        chk = sqlite3.connect(partial, isolation_level=None)
        try:
            unfreeze(chk)  # a resume after step 8 copies a frozen DB
            ok = chk.execute("PRAGMA integrity_check").fetchone()[0]
            after = snapshot(chk)
        finally:
            chk.close()
        if ok != "ok" or after != before:
            bad = [t for t in before["tables"]
                   if before["tables"][t] != after["tables"].get(t)]
            raise MigrateError(
                "the copy of the database doesn't match the original "
                "(integrity: %s; user_version %s vs %s; tables differing: "
                "%s); nothing was changed in %s" % (
                    ok, before["user_version"], after["user_version"],
                    ", ".join(bad) or "none", r.old))
        r.write_journal(verified={"user_version": before["user_version"],
                                  "tables": before["tables"]})
        r.step("verify")
        say("Copied and verified the database (%d tables, %d rows)." % (
            len(before["tables"]),
            sum(v[0] for v in before["tables"].values())))
        # 5. files
        copy, skip = file_plan(r.old, include_backups)
        created = list(r.journal.get("created") or [])
        for c in copy:
            if c["name"] not in created:
                created.append(c["name"])
                r.write_journal(created=created)
            _copy_entry(os.path.join(r.old, c["name"]),
                        os.path.join(r.dest, c["name"]))
        r.step("copy_files")
        say("Copied %d entries (%s); left %d behind." % (
            len(copy), _human(sum(c["bytes"] for c in copy)), len(skip)))
        # 6. paths, on the copy only
        from pmtool import db
        conn = db.connect(partial)
        try:
            with db.write_tx(conn):
                found = scan_paths(conn, r.old, r.dest, apply=True)
                db._log(conn, "", EVENT, None, {
                    "from": r.old, "to": r.dest,
                    "backups": bool(include_backups)})
                fk = conn.execute("PRAGMA foreign_key_check").fetchall()
                if fk:
                    raise MigrateError("the rewritten copy fails "
                                       "foreign_key_check")
            counts = {t: conn.execute("SELECT COUNT(*) FROM %s" % _q(t))
                      .fetchone()[0] for t in _tables(conn)}
            # What a rollback compares the new database with, every table
            # (home_guards.rollback_changes): writes that log no event too.
            digests = snapshot(conn)["tables"]
            max_event = conn.execute("SELECT MAX(id) FROM events") \
                .fetchone()[0]
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            conn.close()
        rw = _rewriter(r.old, r.dest)
        nfiles = sum(_rewrite_files(os.path.join(r.dest, c["name"]), rw)
                     for c in copy)
        r.write_journal(paths=found, files_rewritten=nfiles,
                        events_max_id=max_event, rows=counts,
                        digests=digests)
        r.step("rewrite")
        say("Rewrote stored paths: %d in the database, %d state files." % (
            sum(v.get("json", 0) + v.get("path", 0) for v in found.values()),
            nfiles))
        # 7. place it
        for suffix in ("-wal", "-shm"):
            if os.path.exists(partial + suffix):
                os.unlink(partial + suffix)
        os.replace(partial, r.new_db)
        home.fsync_dir(r.dest)
        r.step("place_db")
        # 8. freeze the old database, then let go of it
        for sql in freeze_sql(lock, r.new_db):
            lock.execute(sql)
        lock.execute("COMMIT")
        lock.close()
        lock = None
        r.step("freeze")
        say("Froze %s: writes to it now fail with a message naming the new "
            "database." % r.old_db)
        # 9. the marker, last
        home.write_json_atomic(os.path.join(r.dest, home.MARKER), {
            "version": 1, "from": r.old, "to": r.dest, "db": r.new_db,
            "at": _now(), "events_max_id": max_event, "rows": counts,
            "digests": digests, "created": created})
        r.step("marker")
        # 10. done
        return _finish(r, resumed, {
            "copied": [c["name"] for c in copy], "left": skip,
            "paths": found, "files_rewritten": nfiles, "rows": counts})
    finally:
        if lock is not None:
            try:
                lock.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            lock.close()
        r.release()


def _finish(r, resumed, extra=None):
    """Step 10: the pointer says ``done``, the journal goes."""
    home.write_json_atomic(r.pointer_path, {
        "version": 1, "state": "done", "to": r.dest,
        "from_db": r.old_db, "db": r.new_db, "at": _now()})
    if os.path.exists(r.journal_path):
        os.unlink(r.journal_path)
    home.fsync_dir(r.dest)
    _fault("done")
    out = {"from": r.old, "to": r.dest, "db": r.new_db,
           "resumed": resumed is not None, "copied": [], "left": [],
           "paths": {}, "files_rewritten": 0, "rows": {}}
    out.update(extra or {})
    return out


def rollback(old, dest, out=None):
    """Undo an interrupted or finished migration from ``old`` to ``dest``
    (see the module docstring). Refuses a finished one whose new database
    has been written since."""
    with pinned(old):
        return _rollback(old, dest, out)


def _rollback(old, dest, out):
    say = out or (lambda s: None)
    r = _Run(old, dest)
    journal = home.read_json(r.journal_path)
    marker = home.read_json(os.path.join(r.dest, home.MARKER))
    pointer = home.read_json(r.pointer_path)
    if journal is None and marker is None and pointer is None \
            and not frozen(r.old_db):
        raise MigrateError("there is no migration from %s to %s to roll "
                           "back" % (r.old, r.dest))
    problems = running(r.old, r.old_db) + (
        running(r.dest, r.new_db) if marker is not None else [])
    if problems:
        raise MigrateError("not rolling back:\n  " + "\n  ".join(problems))
    r.flock()
    try:
        info = journal or marker or {}
        r.journal = dict(info, state="rolling_back")
        new_lock = None
        dropped = []
        if marker is not None and os.path.exists(r.new_db):
            new_lock = r.lock_db(r.new_db)
            top = new_lock.execute("SELECT MAX(id) FROM events").fetchone()[0]
            if (top or 0) > (marker.get("events_max_id") or 0):
                new_lock.execute("ROLLBACK")
                new_lock.close()
                raise MigrateError(
                    "the new database %s has %d events written after the "
                    "migration; rolling back would lose them. Copy what you "
                    "need first, or keep the new home" % (
                        r.new_db, top - (marker.get("events_max_id") or 0)))
            kept, dropped = home_guards.rollback_changes(
                snapshot(new_lock)["tables"], marker)
            if kept:
                new_lock.execute("ROLLBACK")
                new_lock.close()
                raise MigrateError(home_guards.kept_text(r.new_db, kept))
            if dropped:
                say(home_guards.dropped_text(dropped))
        # The journal first, without the marker: every pm refuses from here.
        r.write_journal()
        if marker is not None:
            os.replace(os.path.join(r.dest, home.MARKER),
                       os.path.join(r.dest, home.MARKER + ".rolled-back"))
            r.journal.setdefault("created", marker.get("created") or [])
            r.write_journal()
        if new_lock is not None:
            new_lock.execute("ROLLBACK")
            new_lock.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            new_lock.close()
        aside = os.path.join(r.dest, home.ROLLED_BACK_PREFIX + _stamp())
        moved = []
        names = list(r.journal.get("created") or []) + list(DB_FILES) + [
            PARTIAL, PARTIAL + "-wal", PARTIAL + "-shm",
            home.MARKER + ".rolled-back"]
        for n in names:
            p = os.path.join(r.dest, n)
            if os.path.lexists(p):
                os.makedirs(aside, exist_ok=True)
                os.replace(p, os.path.join(aside, n))
                moved.append(n)
        _fault("rb_moved")
        if frozen(r.old_db):
            lock = r.lock_db(r.old_db)
            try:
                n = unfreeze(lock)
                lock.execute("COMMIT")
            except BaseException:
                lock.execute("ROLLBACK")
                raise
            finally:
                lock.close()
            say("Dropped %d freeze triggers from %s." % (n, r.old_db))
        _fault("rb_unfrozen")
        if os.path.exists(r.pointer_path):
            os.unlink(r.pointer_path)
            home.fsync_dir(r.old)
        os.unlink(r.journal_path)
        home.fsync_dir(r.dest)
        return {"from": r.old, "to": r.dest, "moved_aside": moved,
                "aside": aside if moved else None,
                "dropped": [{"table": t, "rows_then": a, "rows_now": b}
                            for t, a, b in dropped]}
    finally:
        r.release()


# ---------------------------------------------------------------- status

SOURCE_TEXT = {
    "PM_DB": "PM_DB is set",
    "PM_HOME": "PM_HOME is set",
    "new": "the ServicePM home holds the database",
    "pointer": "the old home points here (moved by pm home migrate --to)",
    "old": "the old home holds the database (not migrated yet)",
    "fresh": "no database yet: a fresh install starts here",
}


def _install(env=None):
    app = os.path.join(home.new_home(env), home.APP_LINK)
    code = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    return {"app": app,
            "app_target": os.readlink(app) if os.path.islink(app) else None,
            "running_from": code}


def status(env=None):
    """``pm home status``'s data: where the data is, why, and whether a
    migration is available, in progress or done."""
    res = home.resolve(env, strict=False)
    journal = res.journal
    dest = res.new
    if res.pointer and res.pointer.get("to"):
        dest = os.path.abspath(res.pointer["to"])
        if journal is None:
            journal = home.read_json(os.path.join(dest, home.JOURNAL))
    if res.source in ("PM_DB", "PM_HOME"):
        state = "override"
    elif journal is not None:
        state = "migrating"
    elif res.source in ("new", "pointer") and res.marker is not None:
        state = "migrated"
    elif res.source == "new":
        state = "home"
    elif res.source == "old":
        state = "old"
    else:
        state = "fresh"
    available = state == "old"
    warnings = []
    risks = home.location_risks(res.home, env)
    if risks:
        warnings.append(home.risk_text(res.home, risks))
    old_db = os.path.join(res.old, home.DB_NAME)
    if state == "home" and os.path.exists(old_db) and not frozen(old_db):
        warnings.append(
            "the old home %s also holds a database, which pm no longer "
            "uses (the ServicePM home has its own)" % res.old)
    if res.source == "PM_DB":
        try:
            home.check_db_file(res.db)
        except ValueError as e:
            warnings.append(str(e))
    exists = os.path.exists(res.db)
    out = {"db": res.db, "home": res.home, "source": res.source,
           "why": SOURCE_TEXT[res.source], "state": state,
           "old_home": res.old, "new_home": res.new, "dest": dest,
           "db_exists": exists,
           "db_bytes": os.path.getsize(res.db) if exists else 0,
           "migration_available": available,
           "command": ("pm home migrate --dry-run, then pm home migrate"
                       if available else None),
           "journal": ({"step": journal.get("step"),
                        "state": journal.get("state") or "migrating",
                        "from": journal.get("from"), "to": journal.get("to"),
                        "started": journal.get("started")}
                       if journal is not None else None),
           "migrated": ({"from": res.marker.get("from"),
                         "at": res.marker.get("at")}
                        if res.marker is not None else None),
           "warnings": warnings, "install": _install(env)}
    return out
