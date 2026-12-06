"""Renaming a project id: ``pm project rename OLD NEW`` (project_rename_cli).

A project's name is its id: it is stored in every table with a ``project``
column, it prefixes every task id (``<project>--<slug>``), it names folders
under the pm home and the worktree root, and pm finds it from the repo's
folder name. A rename changes all of those, in this order:

1. **Checks.** ``NEW`` must be a valid name (what pm would make of a folder
   name: ``[a-z0-9._-]``) that no table mentions yet; every table in the DB
   must be one :data:`TABLES` knows (a new table must be added there, or
   the rename refuses); target folders must not exist. Unless ``--force``,
   it refuses while the project has a live squad lead, a live ``pm worker``,
   an open worker run, a request whose PM assistant is running, or a held
   merge lock.
2. **Backup.** The whole DB, with SQLite's backup API, to
   ``<db dir>/backups/pm-before-rename-<old>-to-<new>-<ts>.db``.
3. **Database**, in one transaction (:func:`rename_rows`) with foreign
   keys deferred: every ``project`` column, every task-id column (old ids,
   including deleted tasks' ids still named by events and dependencies, get
   ``<new>--<slug>``), and inside ``events.data``: a value under a
   ``project`` key equal to OLD, any value equal to an old task id, and
   paths under the folders that move. Free text (titles, notes, prompts,
   argv, messages) is left alone. ``PRAGMA foreign_key_check`` and
   ``integrity_check`` run before the commit, as does a check that no
   project or task-id column still holds an old value; any finding rolls
   everything back.
4. **Files**, one step at a time, each recorded in a journal
   (``<db dir>/backups/pm-rename-<old>-to-<new>-<ts>.json``): the
   ``squads/``, ``workers/``, ``requests/`` folders under the state dir and
   ``transcripts/`` under the DB's folder (paths inside their ``.json``
   state files and the transcript archives' headers are updated too), the
   merge lock files (``merge-<old>.lock`` and ``merge-<old>-<ref>.lock``),
   every git worktree under
   ``~/projects/.pm-worktrees/<old>/`` (``git worktree move``, so git's
   records follow; branches keep their names), and the repo's
   ``pm.project`` git config (so ``pm`` run inside the repo finds NEW; see
   :func:`pmtool.cli.detect_project`). A failed step stops the phase; the
   report lists what was done, what was not, and the commands that finish
   or undo it.
5. **Event** ``project_rename`` ``{from, to, ...}`` under NEW.

``--dry-run`` prints the plan and changes nothing; ``--db-only`` does steps
1-3 and 5 only (no folders, worktrees or git config), for trying a rename
on a copy of a DB.
"""

import json
import os
import re
import sqlite3
from datetime import datetime, timezone

from pmtool import cli, db, gitops, text_mask
from pmtool.cli import PMError
from pmtool.gitops import GitError

EVENT = "project_rename"

# How each column of each table is handled. PROJECT: holds a project name;
# TASK: holds a task id; DATA: the events' JSON data (see Rewriter); KEEP:
# looks like an id but names something else. Columns not listed are copied
# as they are; a column that *looks* like a project or task reference
# (suspicious()) must be listed. A table that isn't here at all makes the
# rename refuse, so a new table can't be missed silently: add it here.
PROJECT, TASK, DATA, KEEP = "project", "task", "data", "keep"
TABLES = {
    "projects": {"name": PROJECT},
    "tasks": {"id": TASK, "project": PROJECT, "parent": TASK},
    "task_deps": {"task_id": TASK, "dep_id": TASK},
    "task_relations": {"task_id": TASK, "other_id": TASK},
    "triage": {"project": PROJECT, "from_task": TASK, "task_id": TASK},
    "events": {"project": PROJECT, "task_id": TASK, "data": DATA},
    "sprints": {"project": PROJECT, "milestone_id": KEEP},
    "milestones": {"project": PROJECT},
    # kb_*.task and kb_links.task hold task slugs, which a rename keeps.
    "kb_entries": {"project": PROJECT},
    "kb_attempts": {"entry_id": KEEP},
    "kb_outcomes": {"attempt_id": KEEP},
    "kb_links": {"entry_id": KEEP},
    "kb_history": {"entry_id": KEEP},
    "squads": {"project": PROJECT},
    "squad_messages": {"project": PROJECT, "squad_id": KEEP},
    "squad_reads": {"squad_id": KEEP, "last_read": KEEP},
    # images.draft_key ("task:SLUG", ...) holds no project; the *_id
    # columns other than task_id are row ids. No file moves.
    "images": {"project": PROJECT, "task_id": TASK, "event_id": KEEP,
               "squad_message_id": KEEP, "request_message_id": KEEP},
    "host_sessions": {"project": PROJECT, "session_id": KEEP},
    "pm_roles": {"project": PROJECT, "session_id": KEEP},
    "comments": {"task_id": TASK},
    "sprint_updates": {"project": PROJECT},
    "views": {"project": PROJECT},
    "favourites": {"project": PROJECT, "task_id": TASK, "view_id": KEEP},
    "inbox_state": {"project": PROJECT, "task_id": TASK},
    "inbox_seen": {"project": PROJECT, "last_event_id": KEEP},
    "prefs": {"project": PROJECT},
    "requests": {"project": PROJECT, "session_id": KEEP},
    "route_rules": {"project": PROJECT},
    # insight_reactions.ref holds a task slug or kb slug, which a rename
    # keeps; insights.run and insight_reactions.insight are row ids.
    "insight_runs": {"project": PROJECT},
    "insights": {"project": PROJECT, "run": KEEP},
    "insight_reactions": {"project": PROJECT, "insight": KEEP,
                          "ref": KEEP},
    # insight_questions.insight and .run are row ids, .key the insight's.
    "insight_questions": {"project": PROJECT, "insight": KEEP, "run": KEEP,
                          "key": KEEP},
    "roadmaps": {"project": PROJECT},
    "roadmap_messages": {"project": PROJECT},
    "roadmap_items": {"project": PROJECT},
    "request_messages": {"request_id": KEEP},
    "models": {"model_id": KEEP},
    "skill_jobs": {"project": PROJECT, "id": KEEP},
    "skill_runs": {"project": PROJECT, "id": KEEP, "job_id": KEEP},
    "skill_scheduler": dict.fromkeys((
         "id", "revision", "paused", "timer_state", "backend",
         "tick_token_hash", "last_tick", "activated_at", "scan_after",
         "timer_error", "daily_cap_cents", "budget_day",), KEEP),
    "skill_schedules": dict.fromkeys((
         "job_id", "revision", "approved_job_revision", "generation",
         "rule_json", "state", "skip_next", "failures", "failed_at",
         "anchor", "through_utc", "next_due", "through_event", "updated",), KEEP),
    "skill_schedule_attempts": dict.fromkeys((
         "id", "job_id", "schedule_revision", "schedule_generation",
         "source", "due_utc", "event_id", "trigger_json", "observed",
         "outcome", "reason", "run_id", "budget_day", "reserved_cents",
         "charged_cents",), KEEP),
    "skill_schedule_deleted_spend": dict.fromkeys((
         "day", "charged_cents",), KEEP),
    "skill_sources": {"id": KEEP, "proposal_project": PROJECT,
                      "proposer_task": KEEP, "proposer": KEEP},
    "skill_source_approvals": {"id": KEEP, "source_id": KEEP, "project": PROJECT,
                               "proposer_task": KEEP, "digest": KEEP, "approver": KEEP,
                               "python_version": KEEP, "acks_json": KEEP, "checks_json": KEEP,
                               "created": KEEP},
    "skill_job_sources": {"project": PROJECT, "job_id": KEEP, "source_id": KEEP},
    "skill_source_outputs": {"event_id": KEEP, "run_id": KEEP, "object_id": KEEP},
    "skill_source_undos": {"run_id": KEEP},
    "sqlite_sequence": {},
}
# Tables whose foreign keys point at a project or a task.
REF_TABLES = ("projects", "tasks")
# Keys in events.data whose value is a project name.
PROJECT_KEYS = ("project",)


# ---------------------------------------------------------------- names

def check_new_name(new):
    """``new`` if it is a valid project name, else ValueError. A name that
    holds a secret (a lowercased AWS key id...) is refused first, as when a
    project is created (db.upsert_project), with a message that does not
    show it: the other refusals repeat the name."""
    if not isinstance(new, str) or not new.strip():
        raise ValueError("the new project name must not be empty")
    text_mask.check_identifier("project name", new)
    clean = cli.clean_project_name(new)
    if clean != new:
        raise ValueError(
            "invalid project name %r: use lowercase letters, digits, '-', "
            "'_' and '.' (not at the ends)%s"
            % (new, " (did you mean %r?)" % clean if clean else ""))
    if "--" in new:
        raise ValueError("invalid project name %r: '--' separates the "
                         "project from the slug in task ids" % new)
    if len(new) > 64:
        raise ValueError("invalid project name %r: at most 64 characters"
                         % new)
    return new


# ---------------------------------------------------------------- schema

def _tables(conn):
    return [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]


def _columns(conn, table):
    return [r[1] for r in conn.execute('PRAGMA table_info("%s")' % table)]


def suspicious(conn, table):
    """Columns of ``table`` that may hold a project name or a task id: one
    named ``project``, ``parent`` or ``*_id``, or a foreign key to
    projects or tasks."""
    cols = set()
    for c in _columns(conn, table):
        if c == "project" or c == "parent" or c.endswith("_id"):
            cols.add(c)
    for fk in conn.execute('PRAGMA foreign_key_list("%s")' % table):
        if fk[2] in REF_TABLES:
            cols.add(fk[3])
    return cols


def schema_plan(conn):
    """``{table: {column: kind}}`` for the tables and columns that exist;
    PMError naming any table or suspicious column :data:`TABLES` doesn't
    cover."""
    out, unknown = {}, []
    for t in _tables(conn):
        if t.startswith("sqlite_") and t != "sqlite_sequence":
            continue
        spec = TABLES.get(t)
        if spec is None:
            unknown.append("table %s" % t)
            continue
        cols = set(_columns(conn, t))
        for c in sorted(suspicious(conn, t) - set(spec)):
            unknown.append("column %s.%s" % (t, c))
        out[t] = {c: k for c, k in spec.items() if c in cols}
    if unknown:
        raise PMError("pm project rename doesn't know how to rename %s; add "
                      "it to TABLES in pmtool/project_rename.py first"
                      % ", ".join(unknown))
    return out


def _cols_of(schema, kind):
    return [(t, c) for t, spec in sorted(schema.items())
            for c, k in sorted(spec.items()) if k == kind]


# ---------------------------------------------------------------- ids

def old_task_ids(conn, schema, old):
    """``{old id: new-id suffix}``: the project's tasks, plus ids its
    events and dependencies still name (deleted tasks)."""
    prefix = db.task_id(old, "")
    ids = {r[0] for r in conn.execute(
        "SELECT id FROM tasks WHERE project = ?", (old,))}
    ids |= {r[0] for r in conn.execute(
        "SELECT DISTINCT task_id FROM events WHERE project = ? AND task_id"
        " IS NOT NULL", (old,))}
    if "task_deps" in schema:
        ids |= {r[0] for r in conn.execute(
            "SELECT dep_id FROM task_deps WHERE task_id IN (SELECT id FROM"
            " tasks WHERE project = ?)", (old,))}
    return sorted(i for i in ids if i.startswith(prefix) and len(i) > len(prefix))


def new_id(tid, old, new):
    return db.task_id(new, tid[len(db.task_id(old, "")):])


# ---------------------------------------------------------------- rewriting

class Rewriter:
    """Rewrites references inside JSON values: a value under a
    :data:`PROJECT_KEYS` key equal to ``old``, a value equal to an old task
    id, a path at or under one of ``paths`` (``[(old, new)]``: folders
    that moved) and a path equal to one of ``exact`` (the worktree root:
    paths of worktrees removed before the rename stay as they were).
    Counts what it changed in ``n``."""

    def __init__(self, old, new, ids, paths=(), exact=()):
        self.old, self.new = old, new
        self.ids = {i: new_id(i, old, new) for i in ids}
        self.paths = sorted(paths, key=lambda p: -len(p[0]))
        self.exact = dict(exact)
        self.n = 0

    def path(self, s):
        if s in self.exact:
            return self.exact[s]
        for a, b in self.paths:
            if s == a or s.startswith(a + os.sep):
                return b + s[len(a):]
        return None

    def value(self, v, key=None):
        if isinstance(v, dict):
            return {k: self.value(x, k) for k, x in v.items()}
        if isinstance(v, list):
            return [self.value(x) for x in v]
        if not isinstance(v, str):
            return v
        out = None
        if key in PROJECT_KEYS and v == self.old:
            out = self.new
        elif v in self.ids:
            out = self.ids[v]
        elif (self.paths or self.exact) and os.path.isabs(v):
            out = self.path(v)
        if out is None or out == v:
            return v
        self.n += 1
        return out


# ---------------------------------------------------------------- database

def count_rows(conn, schema, old, ids):
    """``{"table.column": rows}`` that a rename would change (non-zero
    only), and the number of events whose data would change."""
    counts = {}
    for t, c in _cols_of(schema, PROJECT):
        n = conn.execute('SELECT COUNT(*) FROM "%s" WHERE "%s" = ?' % (t, c),
                         (old,)).fetchone()[0]
        if n:
            counts["%s.%s" % (t, c)] = n
    for t, c in _cols_of(schema, TASK):
        n = 0
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            n += conn.execute('SELECT COUNT(*) FROM "%s" WHERE "%s" IN (%s)'
                              % (t, c, ",".join("?" * len(chunk))),
                              chunk).fetchone()[0]
        if n:
            counts["%s.%s" % (t, c)] = n
    return counts


def _event_rewrites(conn, old, rw):
    """``[(event id, new data text)]`` for the project's events whose data
    has a reference to rewrite."""
    out = []
    for eid, raw in conn.execute(
            "SELECT id, data FROM events WHERE project = ? ORDER BY id",
            (old,)).fetchall():
        try:
            data = json.loads(raw) if raw else {}
        except ValueError:
            continue
        before = rw.n
        new = rw.value(data)
        if rw.n != before:
            out.append((eid, json.dumps(new, sort_keys=True)))
    return out


def rename_rows(conn, old, new, paths=(), exact=()):
    """Rename project ``old`` to ``new`` in every table, in one transaction;
    ``paths`` (``[(old dir, new dir)]``: under them) and ``exact`` (those
    paths only) are rewritten inside events' data.
    Returns ``{tables: {"table.column": rows}, event_data: events changed,
    task_ids: n}``. Rolls back and raises PMError if the result fails a
    foreign-key, integrity or leftover check."""
    schema = schema_plan(conn)
    check_new_name(new)
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute("PRAGMA defer_foreign_keys = ON")
        _check_skill_runs(conn, old)
        _check_free(conn, schema, old, new)
        ids = old_task_ids(conn, schema, old)
        counts = count_rows(conn, schema, old, ids)
        rw = Rewriter(old, new, ids, paths, exact)
        data_rows = _event_rewrites(conn, old, rw)
        conn.execute("CREATE TEMP TABLE IF NOT EXISTS _pm_rename_ids"
                     " (old TEXT PRIMARY KEY, new TEXT NOT NULL)")
        conn.execute("DELETE FROM _pm_rename_ids")
        conn.executemany("INSERT INTO _pm_rename_ids VALUES (?, ?)",
                         [(i, new_id(i, old, new)) for i in ids])
        conn.executemany("UPDATE events SET data = ? WHERE id = ?",
                         [(d, i) for i, d in data_rows])
        for t, c in _cols_of(schema, PROJECT):
            conn.execute('UPDATE "%s" SET "%s" = ? WHERE "%s" = ?'
                         % (t, c, c), (new, old))
        for t, c in _cols_of(schema, TASK):
            conn.execute(
                'UPDATE "%s" SET "%s" = (SELECT new FROM _pm_rename_ids'
                ' WHERE old = "%s"."%s") WHERE "%s" IN (SELECT old FROM'
                ' _pm_rename_ids)' % (t, c, t, c, c))
        _verify(conn, schema, old)
        conn.execute("DROP TABLE _pm_rename_ids")
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return {"tables": counts, "event_data": len(data_rows),
            "task_ids": len(ids)}


def _check_free(conn, schema, old, new):
    if conn.execute("SELECT 1 FROM projects WHERE name = ?",
                    (old,)).fetchone() is None:
        raise KeyError("unknown project %r" % old)
    if old == new:
        raise ValueError("the project is already called %r" % new)
    used = [("%s.%s" % (t, c)) for t, c in _cols_of(schema, PROJECT)
            if conn.execute('SELECT 1 FROM "%s" WHERE "%s" = ? LIMIT 1'
                            % (t, c), (new,)).fetchone()]
    prefix = db.task_id(new, "")
    used += [("%s.%s" % (t, c)) for t, c in _cols_of(schema, TASK)
             if conn.execute('SELECT 1 FROM "%s" WHERE substr("%s", 1, ?) = ?'
                             ' LIMIT 1' % (t, c),
                             (len(prefix), prefix)).fetchone()]
    if used:
        raise ValueError("project %r already exists (or rows name it: %s); "
                         "pick another name" % (new, ", ".join(used)))


def _verify(conn, schema, old):
    bad = conn.execute("PRAGMA foreign_key_check").fetchall()
    if bad:
        raise PMError("rename rolled back: foreign key check found %d "
                      "problem(s), e.g. %s" % (len(bad), tuple(bad[0])))
    ok = conn.execute("PRAGMA integrity_check").fetchall()
    if [r[0] for r in ok] != ["ok"]:
        raise PMError("rename rolled back: integrity check says %s"
                      % "; ".join(r[0] for r in ok[:3]))
    left = []
    for t, c in _cols_of(schema, PROJECT):
        if conn.execute('SELECT 1 FROM "%s" WHERE "%s" = ? LIMIT 1'
                        % (t, c), (old,)).fetchone():
            left.append("%s.%s" % (t, c))
    for t, c in _cols_of(schema, TASK):
        if conn.execute('SELECT 1 FROM "%s" WHERE "%s" IN (SELECT old FROM'
                        ' _pm_rename_ids) LIMIT 1' % (t, c)).fetchone():
            left.append("%s.%s" % (t, c))
    if left:
        raise PMError("rename rolled back: %s still name the old project"
                      % ", ".join(left))


# ---------------------------------------------------------------- blockers

def _check_skill_runs(conn, project):
    from pmtool import skills
    if skills.has_open_run(conn, project):
        raise PMError("This project has an open saved job run.")


def blockers(conn, old):
    """What makes a rename unsafe right now (``--force`` overrides):
    ``[text]``."""
    from pmtool import (assistant, merge_train, requests_store, runs,
                        squads, worker_runtime)
    out = []
    try:
        _check_skill_runs(conn, old)
    except PMError as e:
        out.append(str(e))
    for sq in squads.list_squads(conn, old):
        if squads.lead_running(sq):
            out.append("the lead of squad %s is running (pid %s): stop it "
                       "with `pm squad stop %s`" % (sq["name"], sq["lead_pid"],
                                                sq["name"]))
    wdir = worker_runtime.worker_dir(old)
    for name in sorted(os.listdir(wdir)) if os.path.isdir(wdir) else ():
        if not name.endswith(".json"):
            continue
        st = worker_runtime.read_state(old, name[:-5])
        if st.get("status") == "running" and st.get("pid"):
            text = worker_runtime.running_text(name[:-5], st["pid"])
            if text:
                out.append(text)
    for t in db.list_tasks(conn, old):
        if runs.summary(conn, old, t["slug"])["open"]:
            out.append("task %s has an open worker run: finish it with "
                       "`pm run finish %s`" % (t["slug"], t["slug"]))
    for r in requests_store.list_requests(conn, old):
        if r["status"] not in ("new", "working"):
            continue
        st = assistant.read_state(old, r["id"])
        if assistant._running(assistant._last_run(st)):
            out.append("request %d's PM assistant is running" % r["id"])
    for path in _lock_files(conn, old):
        if _lock_held(path):
            out.append("a `pm merge` holds the merge lock (%s)" % path)
    return out


def _lock_held(path):
    from pmtool import merge_train
    return merge_train.lock_held(path)


# ---------------------------------------------------------------- files

def _db_file(conn):
    from pmtool import model_registry
    return os.path.abspath(model_registry.db_file(conn) or str(db.db_path()))


def _db_dir(conn):
    return os.path.dirname(_db_file(conn))


def folders(conn, old, new):
    """``[{what, from, to}]``: the per-project folders under the pm home
    (whether they exist or not)."""
    from pmtool import (assistant, merge_train, squad_runtime, transcripts,
                        worker_runtime)
    return [
        {"what": "squad lead logs and state",
         "from": squad_runtime.squad_dir(old),
         "to": squad_runtime.squad_dir(new)},
        {"what": "pm worker state and logs",
         "from": worker_runtime.worker_dir(old),
         "to": worker_runtime.worker_dir(new)},
        {"what": "request assistant state and logs",
         "from": assistant._dir(old), "to": assistant._dir(new)},
        {"what": "archived transcripts",
         "from": transcripts._archive_dir(old, conn),
         "to": transcripts._archive_dir(new, conn)},
    ] + [
        {"what": "merge lock file", "file": True, "from": path,
         "to": merge_train.renamed_lock_path(path, old, new)}
        for path in _lock_files(conn, old)
    ]


def _lock_files(conn, old):
    """``merge-<old>.lock`` and every ``merge-<old>-<ref>.lock``."""
    from pmtool import merge_train
    return merge_train.lock_files(
        old, others=[p["name"] for p in db.list_projects(conn)])


def other_folders(conn, old, known):
    """Folders named ``old`` one level under the state dir or the DB's dir
    that pm doesn't know: left in place, but listed in the plan."""
    from pmtool import squad_runtime
    seen, out = {os.path.realpath(k) for k in known}, []
    for base in {squad_runtime.state_dir(), _db_dir(conn)}:
        try:
            names = sorted(os.listdir(base))
        except OSError:
            continue
        for n in names:
            p = os.path.join(base, n, old)
            if os.path.isdir(p) and os.path.realpath(p) not in seen:
                seen.add(os.path.realpath(p))
                out.append(p)
    return out


def worktree_plan(repo, old, new):
    """``(moves, left, old_root, new_root)``: ``moves`` are
    ``[{from, to, branch, move, reason}]`` for the repo's worktrees under
    the old worktree root; ``left`` the other entries in that root."""
    from pmtool import gc
    old_root, new_root = gc.default_root(old), gc.default_root(new)
    real_old = os.path.realpath(old_root)
    moves, listed = [], set()
    if repo:
        for w in gitops.list_worktrees(repo)[1:]:
            real = os.path.realpath(w["path"])
            if not (real == real_old or real.startswith(real_old + os.sep)):
                continue
            rel = os.path.relpath(real, real_old)
            listed.add(rel.split(os.sep)[0])
            item = {"from": w["path"], "to": os.path.join(new_root, rel),
                    "branch": w["branch"], "move": True, "reason": None}
            if w["locked"]:
                item.update(move=False, reason="locked (git worktree unlock "
                            "it first, or it stays where it is)")
            elif w["prunable"] or not os.path.isdir(w["path"]):
                item.update(move=False, reason="its folder is gone (`git "
                            "worktree prune` forgets it)")
            elif os.path.lexists(item["to"]):
                item.update(move=False, reason="%s already exists"
                            % item["to"])
            moves.append(item)
    left = []
    if os.path.isdir(old_root):
        left = [os.path.join(old_root, n) for n in sorted(os.listdir(old_root))
                if n not in listed]
    return moves, left, old_root, new_root


def find_repo(conn, old, hint):
    """The main checkout of ``old``'s repository, or None."""
    from pmtool import gitlinks
    try:
        with gitops.time_limit(10):
            return gitlinks._find_repo(conn, old, hint)
    except GitError:
        return None


def mapping_plan(repo, new):
    """How ``pm`` will find NEW from inside ``repo``: ``{repo, action,
    current, value, folder}``; action is ``set``, ``unset`` or ``none``."""
    if not repo:
        return {"repo": None, "action": "none", "current": None,
                "value": new, "folder": None}
    current = cli.configured_project(repo)
    folder = cli.folder_project(repo)
    if folder == new:
        action = "unset" if current else "none"
    else:
        action = "none" if current == new else "set"
    return {"repo": repo, "action": action, "current": current,
            "value": new, "folder": folder}


# ---------------------------------------------------------------- plan

def plan(conn, old, new, hint, db_only=False):
    """Everything a rename would do, without doing it."""
    check_new_name(new)
    schema = schema_plan(conn)
    _check_free(conn, schema, old, new)
    ids = old_task_ids(conn, schema, old)
    out = {"from": old, "to": new, "db_only": bool(db_only),
           "tables": count_rows(conn, schema, old, ids),
           "task_ids": len(ids), "folders": [], "other_folders": [],
           "worktrees": [], "worktrees_left": [], "repo": None,
           "mapping": None, "blockers": blockers(conn, old)}
    paths, exact = [], []
    if not db_only:
        for f in folders(conn, old, new):
            f = dict(f, exists=os.path.lexists(f["from"]))
            if f["exists"] and os.path.lexists(f["to"]) and not _empty_dir(
                    f["to"]):
                raise PMError("%s already exists; move it away first"
                              % f["to"])
            out["folders"].append(f)
            if f["exists"] and not f.get("file"):
                paths.append((f["from"], f["to"]))
        out["other_folders"] = other_folders(
            conn, old, [f["from"] for f in out["folders"]])
        repo = find_repo(conn, old, hint)
        out["repo"] = repo
        moves, left, old_root, new_root = worktree_plan(repo, old, new)
        out.update(worktrees=moves, worktrees_left=left,
                   worktree_root={"from": old_root, "to": new_root})
        for w in moves:
            if w["move"]:
                paths.append((w["from"], w["to"]))
        if any(w["move"] for w in moves):
            exact.append((old_root, new_root))
        out["mapping"] = mapping_plan(repo, new)
    out["paths"], out["exact_paths"] = _spellings(paths), _spellings(exact)
    rw = Rewriter(old, new, ids, out["paths"], out["exact_paths"])
    out["event_data"] = len(_event_rewrites(conn, old, rw))
    return out


def _spellings(pairs):
    """Each ``(old, new)`` pair as recorded and with symlinks resolved."""
    out = []
    for a, b in pairs:
        out.append((os.path.abspath(a), os.path.abspath(b)))
        ra = os.path.realpath(a)
        if ra != os.path.abspath(a):
            out.append((ra, os.path.join(os.path.realpath(
                os.path.dirname(b)), os.path.basename(b))))
    return out


def _empty_dir(path):
    return os.path.isdir(path) and not os.path.islink(path) and \
        not os.listdir(path)


# ---------------------------------------------------------------- run

def _stamp():
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def backup(conn, old, new, stamp):
    """Copy the DB (SQLite backup API) into ``<db dir>/backups/``; returns
    the copy's path."""
    folder = os.path.join(_db_dir(conn), "backups")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "pm-before-rename-%s-to-%s-%s.db"
                        % (old, new, stamp))
    dst = sqlite3.connect(path)
    try:
        conn.backup(dst)
    finally:
        dst.close()
    return path


def _write_json_atomic(path, data):
    tmp = path + ".rename-tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
    os.replace(tmp, path)


def rewrite_files(folder, rw):
    """Rewrite references in the ``.json`` state files under ``folder`` and
    in the header line of its ``.jsonl`` transcript archives; returns how
    many files changed. Lead and worker logs are left as they are."""
    changed = 0
    for base, _, names in os.walk(folder):
        for n in names:
            p = os.path.join(base, n)
            if n.endswith(".json"):
                try:
                    with open(p, encoding="utf-8") as f:
                        data = json.load(f)
                except (OSError, ValueError):
                    continue
                before = rw.n
                new = rw.value(data)
                if rw.n != before:
                    _write_json_atomic(p, new)
                    changed += 1
            elif n.endswith(".jsonl"):
                changed += _rewrite_header(p, rw)
    return changed


def _rewrite_header(path, rw):
    try:
        with open(path, encoding="utf-8") as f:
            first = f.readline()
            if not first.startswith('{"') or '"pm-transcript"' not in first:
                return 0
            rest = f.read()
        head = json.loads(first)
    except (OSError, ValueError):
        return 0
    before = rw.n
    head = rw.value(head)
    if rw.n == before:
        return 0
    tmp = path + ".rename-tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(json.dumps(head, sort_keys=True) + "\n")  # as compact()
        f.write(rest)
    os.chmod(tmp, os.stat(path).st_mode & 0o777)
    os.replace(tmp, path)
    return 1


def _q(path):
    import shlex
    return shlex.quote(path)


def _move(src, dst):
    """Move a folder or file (``os.rename``; an empty ``dst`` folder is
    replaced)."""
    if _empty_dir(dst):
        os.rmdir(dst)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    os.rename(src, dst)


def file_steps(p):
    """The filesystem phase of plan ``p`` as steps ``[{kind, what, from,
    to, finish, undo}]``, in order."""
    steps = []
    for f in p["folders"]:
        if not f["exists"]:
            continue
        steps.append({"kind": "file" if f.get("file") else "folder",
                      "what": f["what"], "from": f["from"], "to": f["to"],
                      "finish": "mv %s %s" % (_q(f["from"]), _q(f["to"])),
                      "undo": "mv %s %s" % (_q(f["to"]), _q(f["from"]))})
    repo = p.get("repo")
    for w in p["worktrees"]:
        if not w["move"]:
            continue
        steps.append({"kind": "worktree", "what": "worktree of %s"
                      % (w["branch"] or "a detached HEAD"),
                      "from": w["from"], "to": w["to"],
                      "finish": "git -C %s worktree move %s %s"
                      % (_q(repo), _q(w["from"]), _q(w["to"])),
                      "undo": "git -C %s worktree move %s %s"
                      % (_q(repo), _q(w["to"]), _q(w["from"]))})
    if any(w["move"] for w in p["worktrees"]) and not p["worktrees_left"]:
        root = p["worktree_root"]
        steps.append({"kind": "rmdir", "what": "old worktree folder",
                      "from": root["from"], "to": None,
                      "finish": "rmdir %s" % _q(root["from"]),
                      "undo": "mkdir -p %s" % _q(root["from"])})
    m = p.get("mapping") or {}
    if m.get("action") in ("set", "unset"):
        key = cli.PROJECT_CONFIG
        set_cmd = "git -C %s config %s %s" % (_q(m["repo"]), key, m["value"])
        unset_cmd = "git -C %s config --unset %s" % (_q(m["repo"]), key)
        old_cmd = ("git -C %s config %s %s" % (_q(m["repo"]), key,
                                               m["current"])
                   if m["current"] else unset_cmd)
        steps.append({"kind": "mapping", "what": "how pm finds the project "
                      "in %s" % m["repo"], "from": m["current"],
                      "to": m["value"] if m["action"] == "set" else None,
                      "finish": set_cmd if m["action"] == "set" else unset_cmd,
                      "undo": old_cmd})
    return steps


def _do_step(s, p, rw):
    if s["kind"] in ("folder", "file"):
        _move(s["from"], s["to"])
        if s["kind"] == "folder":
            s["files_rewritten"] = rewrite_files(s["to"], rw)
    elif s["kind"] == "worktree":
        os.makedirs(os.path.dirname(s["to"]), exist_ok=True)
        gitops.run_git(p["repo"], "worktree", "move", s["from"], s["to"])
    elif s["kind"] == "rmdir":
        if os.path.isdir(s["from"]) and not os.listdir(s["from"]):
            os.rmdir(s["from"])
    elif s["kind"] == "mapping":
        m = p["mapping"]
        if m["action"] == "set":
            gitops.run_git(m["repo"], "config", "--local",
                           cli.PROJECT_CONFIG, m["value"])
        else:
            gitops.run_git(m["repo"], "config", "--local", "--unset",
                           cli.PROJECT_CONFIG)


def run_files(p, rw, journal_path):
    """Run the filesystem steps, stopping at the first failure. Each step
    gets ``status`` ``done``, ``failed`` (with ``error``) or ``not done``;
    the journal file is rewritten after every step."""
    steps = file_steps(p)
    for s in steps:
        s["status"] = "not done"
    journal = {"from": p["from"], "to": p["to"], "steps": steps}
    _write_json_atomic(journal_path, journal)
    failed = False
    for s in steps:
        if failed:
            break
        try:
            _do_step(s, p, rw)
            s["status"] = "done"
        except (OSError, GitError) as e:
            s["status"] = "failed"
            s["error"] = " ".join(str(e).split())
            failed = True
        _write_json_atomic(journal_path, journal)
    return steps


def rename(conn, old, new, hint=None, force=False, db_only=False):
    """Do the rename (see the module docstring). Returns the result dict;
    ``ok`` is false when a filesystem step failed (the DB part is done)."""
    p = plan(conn, old, new, hint, db_only=db_only)
    _check_skill_runs(conn, old)
    if p["blockers"] and not force:
        raise PMError("not renaming %s while: %s. Pass --force to rename "
                      "anyway" % (old, "; ".join(p["blockers"])))
    stamp = _stamp()
    result = dict(p, backup=backup(conn, old, new, stamp), steps=[],
                  journal=None, forced=bool(force and p["blockers"]))
    ids = old_task_ids(conn, schema_plan(conn), old)
    counts = rename_rows(conn, old, new, p["paths"], p["exact_paths"])
    result.update(tables=counts["tables"], event_data=counts["event_data"])
    if not db_only:
        rw = Rewriter(old, new, ids, p["paths"], p["exact_paths"])
        journal = os.path.join(_db_dir(conn), "backups",
                               "pm-rename-%s-to-%s-%s.json"
                               % (old, new, stamp))
        result["journal"] = journal
        result["steps"] = run_files(p, rw, journal)
    result["ok"] = all(s["status"] == "done" for s in result["steps"])
    moved = [s for s in result["steps"] if s["status"] == "done"]
    db.log_event(conn, new, EVENT, None, {
        "from": old, "to": new, "rows": sum(counts["tables"].values()),
        "tables": counts["tables"], "event_data": counts["event_data"],
        "steps_done": len(moved), "steps": len(result["steps"]),
        "ok": result["ok"], "db_only": bool(db_only),
        "forced": result["forced"], "backup": result["backup"]})
    return result


# ---------------------------------------------------------------- renamed

def renamed_map(conn):
    """``{old name: current name}`` for names that ``project_rename``
    events moved away from and that no project has now (the board uses
    it to follow a renamed project)."""
    edges = {}
    for (raw,) in conn.execute(
            "SELECT data FROM events WHERE kind = ? ORDER BY id", (EVENT,)):
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        if isinstance(d, dict) and isinstance(d.get("from"), str) and \
                isinstance(d.get("to"), str):
            edges[d["from"]] = d["to"]
    names = {p["name"] for p in db.list_projects(conn)}
    out = {}
    for start in edges:
        if start in names:
            continue
        cur, seen = start, {start}
        while cur in edges and cur not in names:
            cur = edges[cur]
            if cur in seen:
                break
            seen.add(cur)
        if cur in names:
            out[start] = cur
    return out
