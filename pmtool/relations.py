"""Sub-tasks and relations between tasks (migration v8).

A task can have a **parent** (``tasks.parent``, the parent's task id) in
the same project. Nesting is one level deep: a sub-task can't have
sub-tasks, and a task with sub-tasks can't become a sub-task, so there are
no cycles. A parent with open sub-tasks isn't offered by ``pm next`` (the
sub-tasks are the work); once every sub-task is done it is listed under
``ready_to_close`` by ``pm status`` and the PM closes it. Nothing is
closed or merged automatically, and a parent's status stays editable.

Relations (table ``task_relations``) sit next to the dependencies in
``task_deps``:

* ``duplicate``: ``task_id`` is a duplicate of ``other_id`` (directed; a
  task is a duplicate of at most one task). Marking one moves it to
  ``done`` with the note "Duplicate of <slug>" and keeps its detail; it
  counts as a duplicate, not as delivered work (``pm stats``, the sprint
  retro, the burn-up, the QA brief). :func:`duplicate_blockers` lists why
  it would be unsafe (open sub-tasks, unmerged commits, an unfinished
  run); git is only read, never changed. Forced, a parent's open
  sub-tasks become top level (``parent_set`` with reason ``parent marked
  duplicate``) rather than staying under a done duplicate.
* ``related``: symmetric, stored once with ``task_id < other_id``.

Every task dict (``db._task_dict``) gains ``parent`` (slug or None),
``children`` (``[{slug, title, status}]``), ``progress`` (``{done, total}``
for a parent, else None), ``duplicate_of`` (slug or None), ``duplicates``
and ``related`` (sorted slug lists).

Events: ``parent_set`` ``{parent, old, reason?}`` on the sub-task;
``relation_add`` / ``relation_remove`` ``{kind, other, role?}`` on both
tasks (``kind`` ``duplicate`` or ``related``; ``role: "original"`` on the
task that was duplicated). Standard library only.
"""

from pmtool import db

KINDS = ("duplicate", "related")
_PRIORITY = {"P0": 0, "P1": 1, "P2": 2}


def _slug_of(project, tid):
    prefix = db.task_id(project, "")
    return tid[len(prefix):] if tid and tid.startswith(prefix) else tid


def _require(conn, project, slug, what="task"):
    if db.get_project(conn, project) is None:
        raise KeyError("unknown project %r" % (project,))
    s = db.slugify(slug or "")
    t = db.get_task(conn, project, s) if s else None
    if t is None:
        raise KeyError("no %s %r in project %r" % (what, slug, project))
    if not _v8(conn):
        raise ValueError("the task store predates sub-tasks; reconnect to "
                         "migrate it")
    return t


def _v8(conn):
    """True if the DB has the v8 tables (``tasks.parent``)."""
    return any(r[1] == "parent" for r in
               conn.execute("PRAGMA table_info(tasks)").fetchall())


# ---------------------------------------------------------------- reading

def decorate(conn, d):
    """Add the relation fields to task dict ``d`` (in place; returns it).
    On a DB before v8 (no ``parent`` column) the fields are empty."""
    return decorate_many(conn, [d])[0]


def decorate_many(conn, dicts):
    """:func:`decorate` each of ``dicts`` (in place; returns the list) in
    two queries whatever their number: the sub-tasks of all of them, then
    their relation rows."""
    if not dicts:
        return dicts
    if "parent" not in dicts[0]:
        for d in dicts:
            d.update(parent=None, children=[], progress=None,
                     duplicate_of=None, duplicates=[], related=[])
        return dicts
    ids = db.id_list({d["id"] for d in dicts})
    kids = {}
    # Each parent's sub-tasks by age, then (stable) by priority.
    for r in conn.execute(
            "SELECT parent, slug, title, status, priority FROM tasks"
            " WHERE parent " + db.IN_IDS + " ORDER BY created, rowid",
            (ids,)):
        kids.setdefault(r["parent"], []).append(r)
    rels = {}
    # The rows naming the task first ("mine"), in the order of the primary
    # key (task_id, other_id, kind), then the rows naming it second.
    for r in conn.execute(
            "SELECT task_id, other_id, kind, 1 AS mine FROM task_relations"
            " WHERE task_id " + db.IN_IDS +
            " UNION ALL SELECT task_id, other_id, kind, 0 FROM"
            " task_relations WHERE other_id " + db.IN_IDS +
            " ORDER BY mine DESC, task_id, other_id, kind", (ids, ids)):
        rels.setdefault(r["task_id"] if r["mine"] else r["other_id"],
                        []).append(r)
    for d in dicts:
        project, tid = d["project"], d["id"]
        d["parent"] = _slug_of(project, d["parent"]) if d["parent"] else None
        rows = kids.get(tid)
        if rows:
            rows = sorted(rows, key=lambda r: _PRIORITY.get(r["priority"], 9))
            d["children"] = [{"slug": r["slug"], "title": r["title"],
                              "status": r["status"]} for r in rows]
            d["progress"] = {"done": sum(1 for r in rows
                                         if r["status"] == "done"),
                             "total": len(rows)}
        else:
            d["children"], d["progress"] = [], None
        rows = rels.get(tid)
        if not rows:
            d["duplicate_of"], d["duplicates"], d["related"] = None, [], []
            continue
        dup_of, dups, related = None, [], []
        for r in rows:
            mine = bool(r["mine"])
            other = _slug_of(project, r["other_id"] if mine
                             else r["task_id"])
            if r["kind"] == "related":
                related.append(other)
            elif mine:
                dup_of = other
            else:
                dups.append(other)
        d["duplicate_of"] = dup_of
        d["duplicates"] = sorted(dups)
        d["related"] = sorted(related)
    return dicts


def ready_to_close(tasks):
    """Slugs of the open parents in ``tasks`` whose sub-tasks are all done."""
    return [t["slug"] for t in tasks
            if t.get("progress") and t["status"] != "done"
            and t["progress"]["done"] == t["progress"]["total"]]


# ---------------------------------------------------------------- parent

def check_parent(conn, project, slug, parent):
    """The parent task for making ``slug`` (None: a task not created yet)
    a sub-task of ``parent``; ValueError/KeyError with a clear reason."""
    p = _require(conn, project, parent, "parent task")
    if slug is not None:
        t = _require(conn, project, slug)
        if p["id"] == t["id"]:
            raise ValueError("a task can't be its own parent")
        if t["children"]:
            if any(c["slug"] == p["slug"] for c in t["children"]):
                raise ValueError("%s is a sub-task of %s, so it can't be "
                                 "its parent" % (p["slug"], t["slug"]))
            raise ValueError("%s has sub-tasks, so it can't be a sub-task "
                             "(sub-tasks are one level deep)" % t["slug"])
    if p["parent"]:
        raise ValueError("%s is itself a sub-task of %s; sub-tasks are one "
                         "level deep, so pick %s as the parent"
                         % (p["slug"], p["parent"], p["parent"]))
    return p


def set_parent(conn, project, slug, parent, source=None):
    """Make ``slug`` a sub-task of ``parent`` (None or "": top level).
    Returns the task; logs ``parent_set`` unless nothing changed."""
    t = _require(conn, project, slug)
    p = check_parent(conn, project, t["slug"], parent) if parent else None
    new = p["slug"] if p else None
    if new == t["parent"]:
        return t
    data = {"parent": new, "old": t["parent"]}
    if source:
        data["source"] = source
    with conn:
        conn.execute("UPDATE tasks SET parent = ?, updated = ? WHERE id = ?",
                     (p["id"] if p else None, db.now(), t["id"]))
        db._log(conn, project, "parent_set", t["id"], data)
    return db.get_task(conn, project, t["slug"])


# ---------------------------------------------------------------- relations

def duplicate_blockers(conn, project, task, repo=None):
    """Why marking ``task`` a duplicate could lose work: an unfinished
    worker run, or its branch has commits not on the base (``repo``: the
    main checkout; without it the branch isn't checked). Git is only read."""
    from pmtool import gitops, runs
    out = []
    kids = _open_children(task)
    if kids:
        out.append("%s has %d open sub-task%s (%s), which would become %s"
                   % (task["slug"], len(kids), "" if len(kids) == 1 else "s",
                      ", ".join(kids), "a top-level task" if len(kids) == 1
                      else "top-level tasks"))
    if runs.summary(conn, project, task["slug"])["open"]:
        out.append("%s has an unfinished worker run" % task["slug"])
    if repo:
        branch = task.get("branch") or "pm/" + task["slug"]
        try:
            if gitops.branch_exists(repo, branch):
                proj = db.get_project(conn, project) or {}
                base = proj.get("base") or gitops.default_branch(repo)
                n = gitops.branch_commits(repo, base, branch)
                if n:
                    out.append("branch %s has %d commit%s not merged into %s"
                               % (branch, n, "" if n == 1 else "s", base))
        except (gitops.GitError, OSError, ValueError):
            pass
    return out


def open_children(conn, project, slug):
    """Slugs of the open sub-tasks of task ``slug`` ([] if none or no such
    task)."""
    t = db.get_task(conn, project, db.slugify(slug or ""))
    return _open_children(t) if t else []


def _open_children(task):
    """Slugs of ``task``'s sub-tasks that aren't done."""
    return [c["slug"] for c in task.get("children") or []
            if c["status"] != "done"]


def _pair(kind, a, b, source):
    """``(task_id, data)`` for the event logged on each task (so the board
    refetches both): ``a`` (the duplicate, for ``duplicate``), then ``b``
    with ``role: "original"`` for a duplicate."""
    out = []
    for t, o, role in ((a, b, None), (b, a, "original")):
        data = {"kind": kind, "other": o["slug"]}
        if role and kind == "duplicate":
            data["role"] = role
        if source:
            data["source"] = source
        out.append((t["id"], data))
    return out


def _row_key(kind, a, b):
    """(task_id, other_id) as stored: related pairs in sorted order."""
    return (min(a, b), max(a, b)) if kind == "related" else (a, b)


def relate(conn, project, slug, kind, other, force=False, repo=None,
           source=None):
    """Add relation ``slug`` ``kind`` ``other``; returns the task.

    ``duplicate``: ``slug`` is a duplicate of ``other``; it moves to done
    with the note "Duplicate of <other>" (its detail is kept). Refused
    (ValueError) when :func:`duplicate_blockers` finds a reason, unless
    ``force``; with ``force``, its open sub-tasks become top-level tasks
    (done ones stay as history). An existing relation is a no-op."""
    if kind not in KINDS:
        raise ValueError("invalid relation %r; expected one of: %s"
                         % (kind, ", ".join(KINDS)))
    a = _require(conn, project, slug)
    b = _require(conn, project, other, "other task")
    if a["id"] == b["id"]:
        raise ValueError("a task can't be related to itself")
    if kind == "related":
        if b["slug"] in a["related"]:
            return a
    else:
        if a["duplicate_of"] == b["slug"]:
            return a
        if a["duplicate_of"]:
            raise ValueError("%s is already a duplicate of %s; unrelate "
                             "them first" % (a["slug"], a["duplicate_of"]))
        if b["duplicate_of"] == a["slug"]:
            raise ValueError("%s is already a duplicate of %s, so %s can't "
                             "be a duplicate of %s (that would be a cycle)"
                             % (b["slug"], a["slug"], a["slug"], b["slug"]))
        if b["duplicate_of"]:
            raise ValueError("%s is itself a duplicate of %s; mark %s a "
                             "duplicate of %s instead"
                             % (b["slug"], b["duplicate_of"], a["slug"],
                                b["duplicate_of"]))
        if not force:
            why = duplicate_blockers(conn, project, a, repo)
            if why:
                raise ValueError("not marking %s a duplicate: %s (pass "
                                 "--force to mark it anyway; nothing is "
                                 "deleted)" % (a["slug"], "; ".join(why)))
    tid, oid = _row_key(kind, a["id"], b["id"])
    with conn:
        conn.execute("INSERT OR IGNORE INTO task_relations (task_id,"
                     " other_id, kind, created) VALUES (?, ?, ?, ?)",
                     (tid, oid, kind, db.now()))
        for on, data in _pair(kind, a, b, source):
            db._log(conn, project, "relation_add", on, data)
        if kind == "duplicate":
            _detach_open_children(conn, project, a, b, source)
    if kind == "duplicate":
        note = "Duplicate of %s" % b["slug"]
        notes = a["notes"] + "\n" + note if a["notes"] else note
        fields = {"notes": notes}
        if a["status"] != "done":
            fields["status"] = "done"
        db.update_task(conn, project, a["slug"], **fields)
    return db.get_task(conn, project, a["slug"])


def _detach_open_children(conn, project, a, b, source):
    """Inside :func:`relate`'s transaction: ``a`` was marked a duplicate
    of ``b``, so its open sub-tasks become top level (a ``parent_set``
    event each, reason ``parent marked duplicate``, ``other``: ``b``).
    Done sub-tasks stay under ``a`` as history."""
    kids = set(_open_children(a))
    for c in a.get("children") or []:
        if c["slug"] not in kids:
            continue
        cid = db.task_id(project, c["slug"])
        conn.execute("UPDATE tasks SET parent = NULL, updated = ? WHERE"
                     " id = ?", (db.now(), cid))
        data = {"parent": None, "old": a["slug"],
                "reason": "parent marked duplicate", "other": b["slug"]}
        if source:
            data["source"] = source
        db._log(conn, project, "parent_set", cid, data)


def unrelate(conn, project, slug, other, kind=None, source=None):
    """Remove the relations between ``slug`` and ``other`` (both
    directions; only ``kind`` when given). KeyError if there are none.
    Un-marking a duplicate leaves its status and notes alone. Returns
    ``{task, removed: [{kind, task, other}]}``."""
    if kind is not None and kind not in KINDS:
        raise ValueError("invalid relation %r; expected one of: %s"
                         % (kind, ", ".join(KINDS)))
    a = _require(conn, project, slug)
    b = _require(conn, project, other, "other task")
    found = []
    for r in conn.execute(
            "SELECT task_id, other_id, kind FROM task_relations WHERE"
            " (task_id = ? AND other_id = ?) OR (task_id = ? AND other_id = ?)"
            " ORDER BY kind", (a["id"], b["id"], b["id"], a["id"])):
        if kind is None or r["kind"] == kind:
            found.append(dict(r))
    if not found:
        raise KeyError("%s and %s are not related%s"
                       % (a["slug"], b["slug"],
                          " as %s" % kind if kind else ""))
    removed = []
    with conn:
        for r in found:
            conn.execute("DELETE FROM task_relations WHERE task_id = ? AND"
                         " other_id = ? AND kind = ?",
                         (r["task_id"], r["other_id"], r["kind"]))
            # The duplicate first (or slug, for related).
            first, second = (a, b) if r["kind"] == "related" or \
                r["task_id"] == a["id"] else (b, a)
            for on, data in _pair(r["kind"], first, second, source):
                db._log(conn, project, "relation_remove", on, data)
            removed.append({"kind": r["kind"], "task": first["slug"],
                            "other": second["slug"]})
    return {"task": db.get_task(conn, project, a["slug"]),
            "removed": removed}


# ---------------------------------------------------------------- delete

def forget(conn, task):
    """Inside ``db.delete_task``'s transaction: make ``task``'s sub-tasks
    top level (a ``parent_set`` event each, reason ``parent dropped``) and
    delete its relation rows. Returns counts for the ``task_delete`` event
    (``children``, ``relations``; only the nonzero ones)."""
    if not _v8(conn):
        return {}
    tid, project = task["id"], task["project"]
    out = {}
    kids = [r[0] for r in conn.execute(
        "SELECT id FROM tasks WHERE parent = ? ORDER BY id", (tid,))]
    for kid in kids:
        conn.execute("UPDATE tasks SET parent = NULL, updated = ? WHERE"
                     " id = ?", (db.now(), kid))
        db._log(conn, project, "parent_set", kid,
                {"parent": None, "old": task["slug"],
                 "reason": "parent dropped"})
    if kids:
        out["children"] = len(kids)
    n = conn.execute("DELETE FROM task_relations WHERE task_id = ? OR"
                     " other_id = ?", (tid, tid)).rowcount
    if n:
        out["relations"] = n
    return out


# ---------------------------------------------------------------- text

def short_bits(t):
    """Extra bits for the one-line task format (``cli.fmt_task``)."""
    bits = []
    if t.get("parent"):
        bits.append("part of " + t["parent"])
    p = t.get("progress")
    if p:
        bits.append("%d of %d sub-tasks done" % (p["done"], p["total"]))
    if t.get("duplicate_of"):
        bits.append("duplicate of " + t["duplicate_of"])
    return bits


def text_lines(t):
    """Lines for ``pm task show`` (``cli.fmt_task_full``)."""
    lines = []
    if t.get("parent"):
        lines.append("  parent: %s" % t["parent"])
    if t.get("children"):
        p = t["progress"]
        lines.append("  sub-tasks (%d of %d done): %s" % (
            p["done"], p["total"], ", ".join(
                "%s (%s)" % (c["slug"], c["status"]) for c in t["children"])))
    if t.get("duplicate_of"):
        lines.append("  duplicate of: %s" % t["duplicate_of"])
    if t.get("duplicates"):
        lines.append("  duplicates: %s" % ", ".join(t["duplicates"]))
    if t.get("related"):
        lines.append("  related: %s" % ", ".join(t["related"]))
    return lines
