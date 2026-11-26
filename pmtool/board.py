"""``pm board export|import|snapshot``: sync the DB with the web board.

Python cannot reach the board, so the PM (a Claude session) moves the data
with ArtifactData. ``export`` turns the DB into ArtifactData ``batch`` writes;
``import`` reads a saved ArtifactData ``list`` result and reconciles board
edits back into the DB. ``snapshot`` builds that list result from a
directory the ArtifactData tool saved (one JSON file of doc data per doc)
plus the doc versions from the tool's reply. Standard library only.

Board model
-----------
``tasks/<project>--<slug>``: project, title, detail, status, priority,
depends_on (slugs), owner, branch, notes, sprint (name, "" if none), squad
(name, "" if none), updated.
``sprints/<project>--<sprint-slug>``: project, name, goal, status, position,
started, closed, updated.
``projects/<project>``: goal, base, test_cmd, conventions, prefers_pr,
auto_merge, max_workers, worker_model, updated.
"""

import json
import os
import re
from datetime import datetime, timedelta, timezone

from pmtool import cli, db

BATCH_LIMIT = 50
TASK_DOC_FIELDS = ("project", "title", "detail", "status", "priority",
                   "depends_on", "owner", "branch", "notes", "sprint",
                   "squad", "updated")
SPRINT_DOC_FIELDS = ("project", "name", "goal", "status", "position",
                     "started", "closed", "updated")
PROJECT_DOC_FIELDS = ("goal", "base", "test_cmd", "conventions",
                      "prefers_pr", "auto_merge", "max_workers",
                      "worker_model", "updated")
# Project fields a user can change on the board that import carries back,
# each with a validator returning the DB value (or raising ValueError).
BOARD_PROJECT_EDIT_FIELDS = {
    "auto_merge": None,  # bool; checked in _board_project_value
    "max_workers": db.check_max_workers,
    "worker_model": db.check_worker_model,
}
# Task fields a user can change on the board that import carries back.
BOARD_EDIT_FIELDS = ("status", "priority", "owner")

_TS_RE = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d+)?"
                    r"(Z|[+-]\d\d:\d\d)?$")


# ---------------------------------------------------------------- helpers

def parse_ts(value):
    """Parse an ISO-8601 UTC-ish timestamp to an aware datetime, or None."""
    if not isinstance(value, str):
        return None
    m = _TS_RE.match(value.strip())
    if not m:
        return None
    try:
        dt = datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return None
    if m.group(2):
        dt = dt.replace(microsecond=int((m.group(2)[1:] + "000000")[:6]))
    tz = m.group(3)
    if tz and tz != "Z":
        sign = 1 if tz[0] == "+" else -1
        off = timedelta(hours=int(tz[1:3]), minutes=int(tz[4:6]))
        dt = dt - sign * off
    return dt.replace(tzinfo=timezone.utc)


def fmt_ts(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _s(v):
    return "" if v is None else str(v)


def task_doc(t):
    """The board doc data for a DB task."""
    return {
        "project": t["project"],
        "title": t["title"],
        "detail": _s(t["detail"]),
        "status": t["status"],
        "priority": t["priority"],
        "depends_on": sorted(t["depends_on"]),
        "owner": t["owner"],
        "branch": _s(t["branch"]),
        "notes": _s(t["notes"]),
        "sprint": _s(t.get("sprint")),
        "squad": _s(t.get("squad")),
        "updated": t["updated"],
    }


def sprint_doc(s):
    """The board doc data for a DB sprint row."""
    return {
        "project": s["project"],
        "name": s["name"],
        "goal": _s(s["goal"]),
        "status": s["status"],
        "position": int(s["position"]),
        "started": _s(s["started"]),
        "closed": _s(s["closed"]),
        "updated": s["updated"],
    }


def project_doc(p):
    """The board doc data for a DB project row."""
    return {
        "goal": _s(p["goal"]),
        "base": _s(p["base"]),
        "test_cmd": _s(p["test_cmd"]),
        "conventions": _s(p["conventions"]),
        "prefers_pr": bool(p["prefers_pr"]),
        "auto_merge": bool(p["auto_merge"]),
        "max_workers": int(p["max_workers"]),
        "worker_model": _s(p["worker_model"]),
        "updated": p["updated"],
    }


def _same(want, have, fields):
    for k in fields:
        a, b = want.get(k), have.get(k)
        if k == "depends_on":
            if not isinstance(b, list) or sorted(map(str, b)) != sorted(a):
                return False
        elif a != b:
            return False
    return True


def _check_doc(doc, where):
    if not isinstance(doc, dict):
        raise ValueError("%s: each board doc must be an object, got %s"
                         % (where, type(doc).__name__))
    doc_id = doc.get("id")
    if not isinstance(doc_id, str) or not doc_id:
        raise ValueError("%s: board doc is missing a string 'id'" % where)
    data = doc.get("data")
    if not isinstance(data, dict):
        raise ValueError("%s: board doc %r is missing a 'data' object"
                         % (where, doc_id))
    version = doc.get("version")
    if version is not None and (isinstance(version, bool)
                                or not isinstance(version, int)):
        raise ValueError("%s: board doc %r has a non-integer 'version'"
                         % (where, doc_id))
    return {"id": doc_id, "data": data, "version": version}


class Board(tuple):
    """``(tasks, projects)`` from :func:`parse_board`, plus ``.sprints``."""

    def __new__(cls, tasks, projects, sprints=None):
        b = super().__new__(cls, (tasks, projects))
        b.sprints = sprints or {}
        return b


def _board_sprints(board):
    return getattr(board, "sprints", None) or {}


def parse_board(obj, source="board"):
    """Normalise a saved ArtifactData ``list`` result.

    Accepts a list of docs (ids without ``--`` are projects; docs with a
    ``position`` and no ``title`` are sprints; the rest are tasks) or
    ``{"tasks": [...], "projects": [...], "sprints": [...]}``. Returns
    ``Board(tasks, projects, sprints)``, each a dict of doc id -> doc.
    """
    tasks, projects, sprints = {}, {}, {}
    if isinstance(obj, list):
        for i, d in enumerate(obj):
            doc = _check_doc(d, "%s[%d]" % (source, i))
            if "--" not in doc["id"]:
                target = projects
            elif "position" in doc["data"] and "title" not in doc["data"]:
                target = sprints
            else:
                target = tasks
            target[doc["id"]] = doc
    elif isinstance(obj, dict):
        known = {"tasks", "projects", "sprints"}
        if not known & set(obj):
            raise ValueError("%s: expected a list of docs or an object with "
                             "'tasks' and/or 'projects' lists" % source)
        for key, target in (("tasks", tasks), ("projects", projects),
                            ("sprints", sprints)):
            docs = obj.get(key, [])
            if docs is None:
                docs = []
            if not isinstance(docs, list):
                raise ValueError("%s: %r must be a list of docs"
                                 % (source, key))
            for i, d in enumerate(docs):
                doc = _check_doc(d, "%s.%s[%d]" % (source, key, i))
                target[doc["id"]] = doc
    else:
        raise ValueError("%s: expected a list of docs or an object with "
                         "'tasks' and/or 'projects' lists, got %s"
                         % (source, type(obj).__name__))
    return Board(tasks, projects, sprints)


def load_board(path):
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError as e:
        raise ValueError("cannot read board file %s: %s"
                         % (path, e.strerror or e)) from None
    try:
        obj = json.loads(text)
    except ValueError as e:
        raise ValueError("board file %s is not valid JSON: %s"
                         % (path, e)) from None
    return parse_board(obj, source=str(path))


def _project_task_docs(tasks, project):
    """Board task (or sprint) docs of ``project`` (by data.project or id)."""
    prefix = db.task_id(project, "")
    out = {}
    for doc_id, doc in tasks.items():
        owner = doc["data"].get("project")
        if owner == project or (owner is None and doc_id.startswith(prefix)):
            out[doc_id] = doc
    return out


def _chunks(writes, n=BATCH_LIMIT):
    return [writes[i:i + n] for i in range(0, len(writes), n)]


def _set_write(collection, doc_id, data, existing):
    w = {"op": "set", "collection": collection, "doc_id": doc_id,
         "data": data}
    if existing is not None:
        w["if_version"] = _version(existing)
    return w


def _version(doc):
    if doc["version"] is None:
        raise ValueError("board doc %r has no 'version'; export needs the "
                         "ArtifactData list output with versions" % doc["id"])
    return doc["version"]


# ---------------------------------------------------------------- export

def export_writes(conn, project, board=None):
    """Writes that make the board match the DB for ``project``.

    ``board`` is ``(tasks, projects)`` from :func:`parse_board`, or None for
    a fresh board (plain sets, no if_version).
    """
    prow = db.get_project(conn, project)
    if prow is None:
        raise ValueError("unknown project %r" % (project,))
    btasks, bprojects = board if board is not None else ({}, {})
    mine = _project_task_docs(btasks, project)
    writes, unchanged = [], 0

    want = project_doc(prow)
    have = bprojects.get(project)
    if have is not None and _same(want, have["data"], PROJECT_DOC_FIELDS):
        unchanged += 1
    else:
        writes.append(_set_write("projects", project, want, have))

    seen = set()
    for t in db.list_tasks(conn, project):
        seen.add(t["id"])
        want = task_doc(t)
        have = btasks.get(t["id"])
        if have is not None and _same(want, have["data"], TASK_DOC_FIELDS):
            unchanged += 1
        else:
            writes.append(_set_write("tasks", t["id"], want, have))

    deletes = 0
    for doc_id in sorted(mine):
        if doc_id not in seen:
            writes.append({"op": "delete", "collection": "tasks",
                           "doc_id": doc_id,
                           "if_version": _version(mine[doc_id])})
            deletes += 1

    bsprints = _board_sprints(board)
    my_sprints = _project_task_docs(bsprints, project)
    seen = set()
    for sp in db.list_sprints(conn, project):
        doc_id = db.sprint_doc_id(project, sp["name"])
        seen.add(doc_id)
        want = sprint_doc(sp)
        have = bsprints.get(doc_id)
        if have is not None and _same(want, have["data"], SPRINT_DOC_FIELDS):
            unchanged += 1
        else:
            writes.append(_set_write("sprints", doc_id, want, have))
    for doc_id in sorted(my_sprints):
        if doc_id not in seen:
            writes.append({"op": "delete", "collection": "sprints",
                           "doc_id": doc_id,
                           "if_version": _version(my_sprints[doc_id])})
            deletes += 1

    return {"project": project, "batches": _chunks(writes),
            "counts": {"set": len(writes) - deletes, "delete": deletes,
                       "unchanged": unchanged}}


# ---------------------------------------------------------------- import

def _slug_of(doc_id, project):
    prefix = db.task_id(project, "")
    if not doc_id.startswith(prefix):
        return None
    slug = doc_id[len(prefix):]
    return slug if slug and db.slugify(slug) == slug else None


def _enum_ok(field, value):
    allowed = {"status": db.STATUSES, "priority": db.PRIORITIES,
               "owner": db.OWNERS}[field]
    return value in allowed


def plan_import(conn, project, board):
    """Work out the changes a board implies for ``project``'s DB rows."""
    btasks, bprojects = board
    changes, warnings = [], []

    if db.get_project(conn, project) is None:
        brief = bprojects.get(project)
        if brief is not None:
            data = brief["data"]
            fields = {}
            for k in ("goal", "base", "test_cmd", "conventions"):
                if data.get(k) is not None:
                    fields[k] = _s(data[k])
            for k in db.BOOL_PROJECT_FIELDS:
                if k in data:
                    fields[k] = bool(data[k])
            for k in ("max_workers", "worker_model"):
                if k in data:
                    try:
                        fields[k] = _board_project_value(k, data[k])
                    except ValueError as e:
                        warnings.append("%s: ignored %s on the board: %s"
                                        % (project, k, e))
            ts = parse_ts(data.get("updated"))
            if ts is not None:
                fields["updated"] = fmt_ts(ts)
            changes.append({"doc_id": project, "action": "create_project",
                            "fields": fields})

    else:
        _plan_project_update(conn, project, bprojects.get(project),
                             changes, warnings)

    sprints = _plan_sprints(conn, project, _board_sprints(board), changes,
                            warnings)
    squads = _db_squads(conn, project)
    mine = _project_task_docs(btasks, project)
    if (db.get_project(conn, project) is None and project not in bprojects
            and mine):
        warnings.append("no project brief for %r on the board; the project "
                        "will be created without one" % project)
    creating = {}
    for doc_id in sorted(mine):
        doc = mine[doc_id]
        data = doc["data"]
        slug = _slug_of(doc_id, project)
        if slug is None:
            warnings.append("skipped board task %r: id is not %s--<slug>"
                            % (doc_id, project))
            continue
        current = db.get_task(conn, project, slug)
        bts = parse_ts(data.get("updated"))
        if current is None:
            creating[slug] = (doc_id, data, bts)
            continue
        dts = parse_ts(current["updated"])
        diff = {}
        for k in BOARD_EDIT_FIELDS:
            if k in data and data[k] != current[k]:
                if not _enum_ok(k, data[k]):
                    warnings.append("%s: ignored invalid %s %r on the board"
                                    % (doc_id, k, data[k]))
                    continue
                diff[k] = {"old": current[k], "new": data[k]}
        if "sprint" in data:
            new = _board_sprint_value(doc_id, data["sprint"], sprints,
                                      current["sprint"], warnings)
            if new is not _SKIP and new != current["sprint"]:
                diff["sprint"] = {"old": current["sprint"], "new": new}
        if "squad" in data:
            new = _board_squad_value(doc_id, data["squad"], squads,
                                     current["squad"], warnings)
            if new is not _SKIP and new != current["squad"]:
                diff["squad"] = {"old": current["squad"], "new": new}
        if not diff:
            continue
        if bts is None:
            warnings.append("%s: board differs (%s) but has no valid "
                            "'updated'; DB kept" % (doc_id, ", ".join(diff)))
        elif dts is not None and bts <= dts:
            pass  # DB is newer: export will overwrite the board.
        else:
            changes.append({"doc_id": doc_id, "action": "update",
                            "fields": diff})

    for slug in sorted(creating):
        doc_id, data, bts = creating[slug]
        fields = {}
        title = data.get("title")
        fields["title"] = _s(title).strip() or slug
        for k in ("detail", "branch", "notes"):
            fields[k] = _s(data.get(k))
        for k, default in (("status", "backlog"), ("priority", "P1"),
                           ("owner", "pm")):
            v = data.get(k, default)
            if not _enum_ok(k, v):
                warnings.append("%s: invalid %s %r on the board; using %r"
                                % (doc_id, k, v, default))
                v = default
            fields[k] = v
        deps, missing = [], []
        raw = data.get("depends_on") or []
        if isinstance(raw, str):
            raw = [raw]
        if not isinstance(raw, list):
            warnings.append("%s: depends_on is not a list; ignored" % doc_id)
            raw = []
        for d in raw:
            d = db.slugify(d) if isinstance(d, str) else ""
            if not d or d == slug:
                continue
            if d in creating or db.get_task(conn, project, d) is not None:
                if d not in deps:
                    deps.append(d)
            else:
                missing.append(d)
        if missing:
            warnings.append("%s: dropped unknown dependency task(s): %s"
                            % (doc_id, ", ".join(missing)))
        fields["depends_on"] = sorted(deps)
        sp = _board_sprint_value(doc_id, data.get("sprint"), sprints, None,
                                 warnings, allow_closed=True)
        fields["sprint"] = None if sp is _SKIP else sp
        sq = _board_squad_value(doc_id, data.get("squad"), squads, None,
                                warnings)
        fields["squad"] = None if sq is _SKIP else sq
        if bts is not None:
            fields["updated"] = fmt_ts(bts)
        changes.append({"doc_id": doc_id, "action": "create",
                        "fields": fields})
    return changes, warnings


_SKIP = object()


def _plan_sprints(conn, project, bsprints, changes, warnings):
    """Plan ``create_sprint`` changes for board sprints missing in the DB.

    Returns the sprint names known after the import -> status.
    """
    known = {}
    if db.get_project(conn, project) is not None:
        known = {sp["name"]: sp["status"]
                 for sp in db.list_sprints(conn, project)}
    has_active = "active" in known.values()
    docs = _project_task_docs(bsprints, project)

    def order(doc_id):
        pos = docs[doc_id]["data"].get("position")
        ok = isinstance(pos, int) and not isinstance(pos, bool)
        return (not ok, pos if ok else 0, doc_id)

    for doc_id in sorted(docs, key=order):
        data = docs[doc_id]["data"]
        try:
            name = db._clean_sprint_name(data.get("name"))
        except ValueError as e:
            warnings.append("skipped board sprint %r: %s" % (doc_id, e))
            continue
        if name in known:
            continue
        if any(db.slugify(k) == db.slugify(name) for k in known):
            warnings.append("skipped board sprint %r: name %r clashes with "
                            "an existing sprint" % (doc_id, name))
            continue
        status = data.get("status", "planned")
        if status not in db.SPRINT_STATUSES:
            warnings.append("%s: invalid sprint status %r on the board; "
                            "using 'planned'" % (doc_id, status))
            status = "planned"
        if status == "active" and has_active:
            warnings.append("%s: another sprint is already active; %r is "
                            "created as planned" % (doc_id, name))
            status = "planned"
        has_active = has_active or status == "active"
        pos = data.get("position")
        if not isinstance(pos, int) or isinstance(pos, bool):
            pos = None
        fields = {"name": name, "goal": _s(data.get("goal")),
                  "status": status, "position": pos}
        for k in ("started", "closed", "updated"):
            ts = parse_ts(data.get(k))
            if ts is not None:
                fields[k] = fmt_ts(ts)
        changes.append({"doc_id": doc_id, "action": "create_sprint",
                        "fields": fields})
        known[name] = status
    return known


def _board_sprint_value(doc_id, value, sprints, current, warnings,
                        allow_closed=False):
    """A board task's sprint as a DB value, or _SKIP if it can't be used."""
    if value is None:
        return None
    if not isinstance(value, str):
        warnings.append("%s: ignored non-string sprint %r on the board"
                        % (doc_id, value))
        return _SKIP
    name = " ".join(value.split())
    if not name:
        return None
    if name == current:
        return name
    if name not in sprints:
        warnings.append("%s: ignored unknown sprint %r on the board"
                        % (doc_id, name))
        return _SKIP
    if sprints[name] == "closed" and not allow_closed:
        warnings.append("%s: ignored closed sprint %r on the board"
                        % (doc_id, name))
        return _SKIP
    return name


def _db_squads(conn, project):
    """Names of the DB squads of ``project``."""
    return {r["name"] for r in conn.execute(
        "SELECT name FROM squads WHERE project = ?", (project,))}


def _board_squad_value(doc_id, value, squads, current, warnings):
    """A board task's squad as a DB value, or _SKIP if it can't be used."""
    if value is None:
        return None
    if not isinstance(value, str):
        warnings.append("%s: ignored non-string squad %r on the board"
                        % (doc_id, value))
        return _SKIP
    if not value.strip():
        return None
    name = db.slugify(value)
    if name == current:
        return name
    if name not in squads:
        warnings.append("%s: ignored unknown squad %r on the board"
                        % (doc_id, value.strip()))
        return _SKIP
    return name


def _apply_create_sprint(conn, project, f):
    db.add_sprint(conn, project, f["name"], goal=f["goal"],
                  position=f["position"])
    if f["status"] == "active":
        db.start_sprint(conn, project, f["name"])
    elif f["status"] == "closed":
        ts = f.get("closed") or db.now()
        with conn:
            conn.execute("UPDATE sprints SET status = 'closed', closed = ?"
                         " WHERE project = ? AND name = ?",
                         (ts, project, f["name"]))
    sets, args = [], []
    for k in ("started", "updated"):
        if f.get(k):
            sets.append("%s = ?" % k)
            args.append(f[k])
    if sets:
        with conn:
            conn.execute("UPDATE sprints SET %s WHERE project = ? AND name = ?"
                         % ", ".join(sets), args + [project, f["name"]])


def _board_project_value(field, value):
    """Validate a board project field; returns the value to store."""
    if field == "auto_merge":
        if not isinstance(value, bool):
            raise ValueError("expected a boolean, got %r" % (value,))
        return value
    if field == "max_workers" and not (isinstance(value, int)
                                       and not isinstance(value, bool)):
        raise ValueError("expected a positive integer, got %r" % (value,))
    return BOARD_PROJECT_EDIT_FIELDS[field](value)


def _plan_project_update(conn, project, brief, changes, warnings):
    """Carry board edits of the project settings into the DB."""
    if brief is None:
        return
    data = brief["data"]
    current = project_doc(db.get_project(conn, project))
    diff = {}
    for k in BOARD_PROJECT_EDIT_FIELDS:
        if k not in data:
            continue
        try:
            value = _board_project_value(k, data[k])
        except ValueError as e:
            warnings.append("%s: ignored %s on the board: %s"
                            % (project, k, e))
            continue
        if value != current[k]:
            diff[k] = {"old": current[k], "new": value}
    if not diff:
        return
    bts, dts = parse_ts(data.get("updated")), parse_ts(current["updated"])
    if bts is None:
        warnings.append("%s: board differs (%s) but has no valid 'updated'; "
                        "DB kept" % (project, ", ".join(diff)))
    elif dts is None or bts > dts:
        changes.append({"doc_id": project, "action": "update_project",
                        "fields": diff})


def _set_timestamp(conn, table, key_col, key, ts, created=False):
    cols = "updated = ?" + (", created = ?" if created else "")
    args = [ts, ts] if created else [ts]
    with conn:
        conn.execute("UPDATE %s SET %s WHERE %s = ?" % (table, cols, key_col),
                     args + [key])


def apply_import(conn, project, changes):
    """Apply ``plan_import`` changes; logs a board_import event for each."""
    for c in changes:
        if c["action"] != "create_project":
            continue
        fields = dict(c["fields"])
        ts = fields.pop("updated", None)
        db.upsert_project(conn, project, **fields)
        if ts:
            _set_timestamp(conn, "projects", "name", project, ts)
        db.log_event(conn, project, "board_import", None, c)

    for c in changes:
        if c["action"] != "update_project":
            continue
        db.upsert_project(conn, project,
                          **{k: v["new"] for k, v in c["fields"].items()})
        db.log_event(conn, project, "board_import", None, c)

    if db.get_project(conn, project) is None and changes:
        db.upsert_project(conn, project)

    for c in changes:
        if c["action"] != "create_sprint":
            continue
        _apply_create_sprint(conn, project, c["fields"])
        db.log_event(conn, project, "board_import", None, c)

    creates = [c for c in changes if c["action"] == "create"]
    for c in creates:
        f = c["fields"]
        slug = _slug_of(c["doc_id"], project)
        sp = f.get("sprint")
        closed = sp is not None and db.get_sprint(
            conn, project, sp)["status"] == "closed"
        db.add_task(conn, project, slug, f["title"], detail=f["detail"],
                    priority=f["priority"], owner=f["owner"],
                    sprint=None if closed else sp, squad=f.get("squad"))
        if closed:  # A done task of a past sprint: keep it in that sprint.
            with conn:
                conn.execute("UPDATE tasks SET sprint = ? WHERE id = ?",
                             (sp, c["doc_id"]))
        extra = {k: f[k] for k in ("branch", "notes") if f[k]}
        if f["status"] != "backlog":
            extra["status"] = f["status"]
        if extra:
            db.update_task(conn, project, slug, **extra)
    # Deps after all creates so tasks can depend on each other.
    for c in creates:
        f = c["fields"]
        slug = _slug_of(c["doc_id"], project)
        if f["depends_on"]:
            db.update_task(conn, project, slug, depends_on=f["depends_on"])
        if f.get("updated"):
            _set_timestamp(conn, "tasks", "id", c["doc_id"], f["updated"],
                           created=True)
        db.log_event(conn, project, "board_import", c["doc_id"], c)

    for c in changes:
        if c["action"] != "update":
            continue
        slug = _slug_of(c["doc_id"], project)
        db.update_task(conn, project, slug,
                       **{k: v["new"] for k, v in c["fields"].items()})
        db.log_event(conn, project, "board_import", c["doc_id"], c)


# ---------------------------------------------------------------- snapshot

SNAPSHOT_COLLECTIONS = ("tasks", "projects", "sprints")


def parse_versions(values):
    """``["id=3", ...]`` -> ``{"id": 3}``."""
    out = {}
    for v in values or ():
        doc_id, sep, num = str(v).rpartition("=")
        doc_id = doc_id.strip()
        if not sep or not doc_id:
            raise ValueError("bad --version %r; expected ID=N" % (v,))
        try:
            n = int(num.strip())
        except ValueError:
            raise ValueError("bad --version %r; N must be an integer"
                             % (v,)) from None
        if doc_id in out and out[doc_id] != n:
            raise ValueError("conflicting --version values for %r" % doc_id)
        out[doc_id] = n
    return out


def build_snapshot(directory, versions):
    """Board file ``{"tasks": [...], "projects": [...], "sprints": [...]}``.

    ``directory`` is a saved listing holding ``tasks/<id>.json``,
    ``projects/<id>.json`` and ``sprints/<id>.json``, each containing only
    that doc's data; ``versions`` maps doc id -> version.
    """
    if not os.path.isdir(directory):
        raise ValueError("snapshot directory %s does not exist" % directory)
    out, missing, seen = {}, [], set()
    for coll in SNAPSHOT_COLLECTIONS:
        docs = []
        cdir = os.path.join(directory, coll)
        names = sorted(os.listdir(cdir)) if os.path.isdir(cdir) else []
        for name in names:
            if not name.endswith(".json"):
                continue
            doc_id = name[:-len(".json")]
            path = os.path.join(cdir, name)
            try:
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
            except OSError as e:
                raise ValueError("cannot read %s: %s"
                                 % (path, e.strerror or e)) from None
            except ValueError as e:
                raise ValueError("%s is not valid JSON: %s"
                                 % (path, e)) from None
            if not isinstance(data, dict):
                raise ValueError("%s: expected a JSON object of doc data"
                                 % path)
            seen.add(doc_id)
            if doc_id not in versions:
                missing.append("%s/%s" % (coll, doc_id))
                continue
            docs.append({"id": doc_id, "version": versions[doc_id],
                         "data": data})
        out[coll] = docs
    if missing:
        raise ValueError("no --version given for: %s" % ", ".join(missing))
    unknown = sorted(set(versions) - seen)
    if unknown:
        raise ValueError("--version given for docs not in %s: %s"
                         % (directory, ", ".join(unknown)))
    return out


# ---------------------------------------------------------------- commands

def _out(data):
    return data, json.dumps(data, indent=2, sort_keys=True,
                            ensure_ascii=False)


def _check_out_dir(out_dir, force):
    """Absolute ``out_dir``; refuses a non-directory or (unless ``force``)
    a non-empty directory, so no stale doc files are mixed in."""
    path = os.path.abspath(out_dir)
    if os.path.exists(path):
        if not os.path.isdir(path):
            raise ValueError("--out-dir %s exists and is not a directory"
                             % path)
        if os.listdir(path) and not force:
            raise ValueError("--out-dir %s is not empty; use a fresh "
                             "directory or pass --force" % path)
    return path


def write_doc_files(out, out_dir):
    """Move each ``set`` write's data into ``out_dir/<coll>/<id>.json``.

    The write gets ``file_path`` (absolute) in place of ``data``; deletes
    are left alone. ``out`` is an :func:`export_writes` result, changed in
    place; it also gains ``out_dir``.
    """
    sets = [w for b in out["batches"] for w in b if w["op"] == "set"]
    for w in sets:
        for part in (w["collection"], w["doc_id"]):
            if (not part or part in (".", "..") or "/" in part
                    or os.sep in part or "\0" in part):
                raise ValueError("cannot use %r as a file name" % part)
    os.makedirs(out_dir, exist_ok=True)
    for w in sets:
        cdir = os.path.join(out_dir, w["collection"])
        os.makedirs(cdir, exist_ok=True)
        path = os.path.join(cdir, w["doc_id"] + ".json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(w.pop("data"), f, indent=2, sort_keys=True,
                      ensure_ascii=False)
            f.write("\n")
        w["file_path"] = path
    out["out_dir"] = out_dir
    return out


def cmd_board_export(ctx, args):
    ctx.require_project()
    if args.force and not args.out_dir:
        raise ValueError("--force only applies with --out-dir")
    out_dir = (_check_out_dir(args.out_dir, args.force)
               if args.out_dir else None)
    board = load_board(args.board) if args.board else None
    out = export_writes(ctx.conn, ctx.project, board)
    if out_dir is not None:
        try:
            write_doc_files(out, out_dir)
        except OSError as e:
            raise ValueError("cannot write doc files to %s: %s"
                             % (out_dir, e.strerror or e)) from None
    return _out(out)


def cmd_board_import(ctx, args):
    board = load_board(args.file)
    changes, warnings = plan_import(ctx.conn, ctx.project, board)
    if args.apply:
        apply_import(ctx.conn, ctx.project, changes)
    return _out({"project": ctx.project, "apply": bool(args.apply),
                 "changes": changes, "warnings": warnings})


def cmd_board_snapshot(ctx, args):
    snap = build_snapshot(args.dir, parse_versions(args.version))
    counts = {k: len(v) for k, v in snap.items()}
    if not args.output:
        return snap, json.dumps(snap, indent=2, sort_keys=True,
                                ensure_ascii=False)
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(snap, f, indent=2, sort_keys=True, ensure_ascii=False)
        f.write("\n")
    data = {"file": args.output, "counts": counts}
    return data, "wrote %s (%d task(s), %d project(s), %d sprint(s))" % (
        args.output, counts["tasks"], counts["projects"], counts["sprints"])


def register(sub):
    p = cli.add_command(sub, "board", None, "sync with the web board")
    bsub = p.add_subparsers(dest="board_cmd", metavar="COMMAND",
                            required=True)
    e = cli.add_command(bsub, "export", cmd_board_export,
                        "ArtifactData batch writes that make the board "
                        "match the DB")
    e.add_argument("--board", metavar="FILE",
                   help="saved ArtifactData list output (current board)")
    e.add_argument("--out-dir", metavar="DIR",
                   help="write each set's doc data to DIR/<collection>/"
                        "<doc_id>.json and emit file_path instead of data")
    e.add_argument("--force", action="store_true",
                   help="allow a non-empty --out-dir")
    i = cli.add_command(bsub, "import", cmd_board_import,
                        "reconcile board edits into the DB")
    i.add_argument("file", metavar="FILE",
                   help="saved ArtifactData list output")
    i.add_argument("--apply", action="store_true",
                   help="apply the changes (default: dry run)")
    s = cli.add_command(bsub, "snapshot", cmd_board_snapshot,
                        "build a board file from a saved ArtifactData "
                        "listing directory plus doc versions")
    s.add_argument("dir", metavar="DIR",
                   help="directory with tasks/<id>.json, projects/<id>.json, "
                        "sprints/<id>.json")
    s.add_argument("--version", action="append", default=[],
                   metavar="ID=N", help="a doc's version (repeat per doc)")
    s.add_argument("-o", "--output", metavar="FILE",
                   help="write the board file here (default: stdout)")
