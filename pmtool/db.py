"""SQLite store for the pm tool. Standard library only.

All public functions return plain dicts / lists of dicts.
Every write function logs an event in the same transaction and commits.
"""

import json
import os
import pathlib
import re
import sqlite3
from datetime import datetime, timezone

STATUSES = ("backlog", "in_progress", "review", "blocked", "done")
PRIORITIES = ("P0", "P1", "P2")
OWNERS = ("pm", "worker", "you")

PROJECT_FIELDS = ("goal", "base", "test_cmd", "conventions", "prefers_pr",
                  "auto_merge", "max_workers", "worker_model")
BOOL_PROJECT_FIELDS = ("prefers_pr", "auto_merge")
TASK_FIELDS = ("title", "detail", "status", "priority", "owner", "branch",
               "notes", "depends_on", "squad")

# Ordered list of migrations; index i brings the schema to version i + 1.
# Append new entries to evolve the schema; never edit applied ones.
MIGRATIONS = [
    """
    CREATE TABLE projects (
        name TEXT PRIMARY KEY,
        goal TEXT,
        base TEXT,
        test_cmd TEXT,
        conventions TEXT,
        prefers_pr INTEGER NOT NULL DEFAULT 0,
        updated TEXT NOT NULL
    );
    CREATE TABLE tasks (
        id TEXT PRIMARY KEY,
        project TEXT NOT NULL REFERENCES projects(name) ON DELETE CASCADE,
        slug TEXT NOT NULL,
        title TEXT NOT NULL,
        detail TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'backlog'
            CHECK (status IN ('backlog','in_progress','review','blocked','done')),
        priority TEXT NOT NULL DEFAULT 'P1'
            CHECK (priority IN ('P0','P1','P2')),
        owner TEXT NOT NULL DEFAULT 'pm'
            CHECK (owner IN ('pm','worker','you')),
        branch TEXT NOT NULL DEFAULT '',
        notes TEXT NOT NULL DEFAULT '',
        created TEXT NOT NULL,
        updated TEXT NOT NULL,
        UNIQUE (project, slug)
    );
    CREATE TABLE task_deps (
        task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
        dep_id TEXT NOT NULL,
        PRIMARY KEY (task_id, dep_id)
    );
    CREATE TABLE events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts TEXT NOT NULL,
        project TEXT NOT NULL,
        task_id TEXT,
        kind TEXT NOT NULL,
        data TEXT NOT NULL DEFAULT '{}'
    );
    CREATE INDEX idx_tasks_project ON tasks(project);
    CREATE INDEX idx_task_deps_dep ON task_deps(dep_id);
    CREATE INDEX idx_events_project ON events(project, id);
    CREATE INDEX idx_events_task ON events(task_id, id);
    """,
    # v2: autonomy settings. auto_merge: the PM merges reviewed branches
    # itself; max_workers / worker_model: how many workers it runs at once
    # and which model they use.
    """
    ALTER TABLE projects ADD COLUMN auto_merge INTEGER NOT NULL DEFAULT 1;
    ALTER TABLE projects ADD COLUMN max_workers INTEGER NOT NULL DEFAULT 6;
    ALTER TABLE projects ADD COLUMN worker_model TEXT NOT NULL DEFAULT 'opus';
    """,
    # squads: a project split into squads, each with its own lead PM agent
    # and workers. scope is a JSON list of repo-relative path globs the squad
    # owns. tasks.squad names the owning squad (NULL = supervisor-level).
    # See pmtool/squads.py.
    """
    CREATE TABLE IF NOT EXISTS squads (
        id INTEGER PRIMARY KEY,
        project TEXT NOT NULL REFERENCES projects(name) ON DELETE CASCADE,
        name TEXT NOT NULL,
        goal TEXT NOT NULL DEFAULT '',
        scope TEXT NOT NULL DEFAULT '[]',
        status TEXT NOT NULL DEFAULT 'idle'
            CHECK (status IN ('idle','running','stopped')),
        lead_session TEXT,
        lead_pid INTEGER,
        max_workers INTEGER NOT NULL DEFAULT 3,
        worker_model TEXT NOT NULL DEFAULT 'opus',
        created TEXT NOT NULL,
        updated TEXT NOT NULL,
        UNIQUE (project, name)
    );
    ALTER TABLE tasks ADD COLUMN squad TEXT;
    CREATE INDEX IF NOT EXISTS idx_tasks_squad ON tasks(project, squad);
    """,
]


# ---------------------------------------------------------------- helpers

def db_path():
    env = os.environ.get("PM_DB")
    if env:
        return pathlib.Path(env).expanduser()
    return pathlib.Path.home() / ".claude" / "pm" / "pm.db"


def connect(path=None):
    p = pathlib.Path(path).expanduser() if path is not None else db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    migrate(conn)
    return conn


def migrate(conn):
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    for i in range(version, len(MIGRATIONS)):
        target = i + 1
        conn.executescript(
            "BEGIN;\n" + MIGRATIONS[i]
            + "\nPRAGMA user_version = %d;\nCOMMIT;" % target
        )
    return conn.execute("PRAGMA user_version").fetchone()[0]


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def slugify(text):
    s = re.sub(r"[^a-z0-9]+", "-", str(text).lower())
    s = re.sub(r"-+", "-", s).strip("-")
    return s[:48].strip("-")


def task_id(project, slug):
    return "%s--%s" % (project, slug)


def _row(row):
    return dict(row) if row is not None else None


def _check_enum(field, value):
    allowed = {"status": STATUSES, "priority": PRIORITIES,
               "owner": OWNERS}.get(field)
    if allowed is not None and value not in allowed:
        raise ValueError("invalid %s %r; expected one of: %s"
                         % (field, value, ", ".join(allowed)))


def _log(conn, project, kind, task_id=None, data=None):
    cur = conn.execute(
        "INSERT INTO events (ts, project, task_id, kind, data)"
        " VALUES (?, ?, ?, ?, ?)",
        (now(), project, task_id, kind, json.dumps(data or {}, sort_keys=True)),
    )
    return cur.lastrowid


def _clean_slug(slug):
    s = slugify(slug)
    if not s:
        raise ValueError("invalid slug %r" % (slug,))
    return s


def _deps_of(conn, tid, project):
    prefix = task_id(project, "")
    rows = conn.execute(
        "SELECT dep_id FROM task_deps WHERE task_id = ? ORDER BY dep_id", (tid,)
    ).fetchall()
    return [r[0][len(prefix):] if r[0].startswith(prefix) else r[0]
            for r in rows]


def _task_dict(conn, row):
    d = dict(row)
    d["depends_on"] = _deps_of(conn, d["id"], d["project"])
    return d


def _norm_deps(slug, depends_on):
    if isinstance(depends_on, str):
        depends_on = [depends_on]
    deps = []
    for dep in depends_on or ():
        d = _clean_slug(dep)
        if d == slug:
            raise ValueError("task %r cannot depend on itself" % slug)
        if d not in deps:
            deps.append(d)
    return deps


def _check_squad(conn, project, squad):
    """Normalized squad name (None for unassigned) that exists in
    ``project``, or ValueError. ``None`` and ``""`` mean unassigned."""
    if squad is None or not str(squad).strip():
        return None
    name = slugify(squad)
    if not name or conn.execute(
            "SELECT 1 FROM squads WHERE project = ? AND name = ?",
            (project, name)).fetchone() is None:
        raise ValueError("unknown squad %r in project %r" % (squad, project))
    return name


def _set_deps(conn, project, slug, deps):
    tid = task_id(project, slug)
    conn.execute("DELETE FROM task_deps WHERE task_id = ?", (tid,))
    conn.executemany(
        "INSERT INTO task_deps (task_id, dep_id) VALUES (?, ?)",
        [(tid, task_id(project, d)) for d in deps],
    )


_PRIORITY_ORDER = ("CASE priority WHEN 'P0' THEN 0 WHEN 'P1' THEN 1 "
                   "WHEN 'P2' THEN 2 ELSE 3 END")


# ---------------------------------------------------------------- projects

def check_max_workers(value):
    """``value`` as a positive int, or ValueError."""
    n = None
    if isinstance(value, int) and not isinstance(value, bool):
        n = value
    elif isinstance(value, str) and value.strip().isdigit():
        n = int(value)
    if n is None or n < 1:
        raise ValueError("max_workers must be a positive integer, got %r"
                         % (value,))
    return n


def check_worker_model(value):
    """``value`` as a non-empty stripped string, or ValueError."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("worker_model must be a non-empty string")
    return value.strip()


def upsert_project(conn, name, **fields):
    unknown = set(fields) - set(PROJECT_FIELDS)
    if unknown:
        raise ValueError("unknown project field(s): %s"
                         % ", ".join(sorted(unknown)))
    if not name or not str(name).strip():
        raise ValueError("project name must not be empty")
    for k in BOOL_PROJECT_FIELDS:
        if k in fields:
            fields[k] = 1 if fields[k] else 0
    if "max_workers" in fields:
        fields["max_workers"] = check_max_workers(fields["max_workers"])
    if "worker_model" in fields:
        fields["worker_model"] = check_worker_model(fields["worker_model"])
    ts = now()
    with conn:
        existing = get_project(conn, name)
        if existing is None:
            cols = ["name", "updated"] + list(fields)
            vals = [name, ts] + [fields[k] for k in fields]
            conn.execute(
                "INSERT INTO projects (%s) VALUES (%s)"
                % (", ".join(cols), ", ".join("?" * len(cols))),
                vals,
            )
            data = {"action": "create", "fields": fields}
        else:
            changes = {k: {"old": existing[k], "new": v}
                       for k, v in fields.items() if existing[k] != v}
            sets = ["updated = ?"] + ["%s = ?" % k for k in fields]
            conn.execute(
                "UPDATE projects SET %s WHERE name = ?" % ", ".join(sets),
                [ts] + [fields[k] for k in fields] + [name],
            )
            data = {"action": "update", "changes": changes}
        _log(conn, name, "project", None, data)
    return get_project(conn, name)


def get_project(conn, name):
    return _row(conn.execute(
        "SELECT * FROM projects WHERE name = ?", (name,)).fetchone())


def list_projects(conn):
    return [dict(r) for r in
            conn.execute("SELECT * FROM projects ORDER BY name").fetchall()]


# ---------------------------------------------------------------- tasks

def add_task(conn, project, slug, title, detail="", priority="P1",
             owner="pm", depends_on=(), squad=None):
    slug = _clean_slug(slug)
    _check_enum("priority", priority)
    _check_enum("owner", owner)
    if not title or not str(title).strip():
        raise ValueError("task title must not be empty")
    deps = _norm_deps(slug, depends_on)
    if get_project(conn, project) is None:
        raise ValueError("unknown project %r" % (project,))
    squad = _check_squad(conn, project, squad)
    tid = task_id(project, slug)
    if conn.execute("SELECT 1 FROM tasks WHERE project = ? AND slug = ?",
                    (project, slug)).fetchone():
        raise ValueError("task %r already exists in project %r"
                         % (slug, project))
    ts = now()
    with conn:
        try:
            conn.execute(
                "INSERT INTO tasks (id, project, slug, title, detail, status,"
                " priority, owner, squad, created, updated)"
                " VALUES (?, ?, ?, ?, ?, 'backlog', ?, ?, ?, ?, ?)",
                (tid, project, slug, title, detail or "", priority, owner,
                 squad, ts, ts),
            )
        except sqlite3.IntegrityError as e:
            raise ValueError("could not add task %r to project %r: %s"
                             % (slug, project, e)) from None
        _set_deps(conn, project, slug, deps)
        _log(conn, project, "task_add", tid,
             {"slug": slug, "title": title, "priority": priority,
              "owner": owner, "depends_on": deps, "squad": squad})
    return get_task(conn, project, slug)


def get_task(conn, project, slug):
    row = conn.execute("SELECT * FROM tasks WHERE project = ? AND slug = ?",
                       (project, slug)).fetchone()
    return _task_dict(conn, row) if row is not None else None


def list_tasks(conn, project=None, status=None):
    where, args = [], []
    if project is not None:
        where.append("project = ?")
        args.append(project)
    if status is not None:
        _check_enum("status", status)
        where.append("status = ?")
        args.append(status)
    sql = "SELECT * FROM tasks"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY %s, created, rowid" % _PRIORITY_ORDER
    return [_task_dict(conn, r) for r in conn.execute(sql, args).fetchall()]


def update_task(conn, project, slug, **fields):
    unknown = set(fields) - set(TASK_FIELDS)
    if unknown:
        raise ValueError("unknown task field(s): %s"
                         % ", ".join(sorted(unknown)))
    for k in ("status", "priority", "owner"):
        if k in fields:
            _check_enum(k, fields[k])
    if "title" in fields and not str(fields["title"] or "").strip():
        raise ValueError("task title must not be empty")
    for k in ("detail", "branch", "notes"):
        if k in fields and fields[k] is None:
            fields[k] = ""
    current = get_task(conn, project, slug)
    if current is None:
        raise KeyError("no task %r in project %r" % (slug, project))
    if "depends_on" in fields:
        fields["depends_on"] = _norm_deps(slug, fields["depends_on"])
    if "squad" in fields:
        fields["squad"] = _check_squad(conn, project, fields["squad"])

    changes = {}
    for k, v in fields.items():
        old = current[k]
        if k == "depends_on":
            if sorted(old) != sorted(v):
                changes[k] = {"old": old, "new": sorted(v)}
        elif old != v:
            changes[k] = {"old": old, "new": v}
    if not changes:
        return current

    tid = current["id"]
    cols = [k for k in changes if k != "depends_on"]
    with conn:
        conn.execute(
            "UPDATE tasks SET %s WHERE id = ?"
            % ", ".join(["updated = ?"] + ["%s = ?" % k for k in cols]),
            [now()] + [fields[k] for k in cols] + [tid],
        )
        if "depends_on" in changes:
            _set_deps(conn, project, slug, fields["depends_on"])
        if "status" in changes:
            data = {"from": changes["status"]["old"],
                    "to": changes["status"]["new"]}
            others = {k: v for k, v in changes.items() if k != "status"}
            if others:
                data["changes"] = others
            _log(conn, project, "status", tid, data)
        else:
            _log(conn, project, "update", tid, {"changes": changes})
    return get_task(conn, project, slug)


def delete_task(conn, project, slug):
    current = get_task(conn, project, slug)
    if current is None:
        raise KeyError("no task %r in project %r" % (slug, project))
    with conn:
        conn.execute("DELETE FROM tasks WHERE id = ?", (current["id"],))
        _log(conn, project, "task_delete", current["id"],
             {"slug": slug, "title": current["title"],
              "status": current["status"]})


def ready_tasks(conn, project, squad=None):
    """Backlog tasks not owned by you whose deps are all done.

    ``squad``: None = all tasks; a name = only that squad's; "" = only
    unassigned (supervisor-level) tasks.
    """
    args = [project]
    where = ""
    if squad == "":
        where = " AND t.squad IS NULL"
    elif squad is not None:
        where = " AND t.squad = ?"
        args.append(slugify(squad))
    rows = conn.execute(
        "SELECT * FROM tasks t WHERE t.project = ? AND t.status = 'backlog'"
        " AND t.owner != 'you'" + where + " AND NOT EXISTS ("
        "   SELECT 1 FROM task_deps d LEFT JOIN tasks dt ON dt.id = d.dep_id"
        "   WHERE d.task_id = t.id AND (dt.id IS NULL OR dt.status != 'done'))"
        " ORDER BY %s, t.created, t.rowid" % _PRIORITY_ORDER,
        args,
    ).fetchall()
    return [_task_dict(conn, r) for r in rows]


# ---------------------------------------------------------------- events

def log_event(conn, project, kind, task_id=None, data=None):
    with conn:
        return _log(conn, project, kind, task_id, data)


def list_events(conn, project=None, task_id=None, limit=50, since=None):
    """Events, newest first; or with ``since``, those with id > since,
    oldest first (for polling). ``limit`` applies in SQL either way."""
    if since is not None:
        if (isinstance(since, bool) or not isinstance(since, int)
                or since < 0):
            raise ValueError("since must be a non-negative int, got %r"
                             % (since,))
    where, args = [], []
    if project is not None:
        where.append("project = ?")
        args.append(project)
    if task_id is not None:
        where.append("task_id = ?")
        args.append(task_id)
    if since is not None:
        where.append("id > ?")
        args.append(since)
    sql = "SELECT * FROM events"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id ASC" if since is not None else " ORDER BY id DESC"
    if limit is not None:
        sql += " LIMIT ?"
        args.append(int(limit))
    out = []
    for r in conn.execute(sql, args).fetchall():
        d = dict(r)
        try:
            d["data"] = json.loads(d["data"]) if d["data"] else {}
        except ValueError:
            d["data"] = {"raw": d["data"]}
        out.append(d)
    return out


def latest_event_id(conn, project=None):
    """Highest event id (optionally within ``project``), or 0 if none."""
    if project is None:
        row = conn.execute("SELECT MAX(id) FROM events").fetchone()
    else:
        row = conn.execute("SELECT MAX(id) FROM events WHERE project = ?",
                           (project,)).fetchone()
    return row[0] or 0
