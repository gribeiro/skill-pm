"""``pm board export`` / ``pm board import``: sync the DB with the web board.

Python cannot reach the board, so the PM (a Claude session) moves the data
with ArtifactData. ``export`` turns the DB into ArtifactData ``batch`` writes;
``import`` reads a saved ArtifactData ``list`` result and reconciles board
edits back into the DB. Standard library only.

Board model
-----------
``tasks/<project>--<slug>``: project, title, detail, status, priority,
depends_on (slugs), owner, branch, notes, updated.
``projects/<project>``: goal, base, test_cmd, conventions, prefers_pr, updated.
"""

import json
import re
from datetime import datetime, timedelta, timezone

from pmtool import cli, db

BATCH_LIMIT = 50
TASK_DOC_FIELDS = ("project", "title", "detail", "status", "priority",
                   "depends_on", "owner", "branch", "notes", "updated")
PROJECT_DOC_FIELDS = ("goal", "base", "test_cmd", "conventions",
                      "prefers_pr", "updated")
# Fields a user can change on the board that import carries back.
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
        "updated": t["updated"],
    }


def project_doc(p):
    """The board doc data for a DB project row."""
    return {
        "goal": _s(p["goal"]),
        "base": _s(p["base"]),
        "test_cmd": _s(p["test_cmd"]),
        "conventions": _s(p["conventions"]),
        "prefers_pr": bool(p["prefers_pr"]),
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


def parse_board(obj, source="board"):
    """Normalise a saved ArtifactData ``list`` result.

    Accepts a list of docs (ids containing ``--`` are tasks, others are
    projects) or ``{"tasks": [...], "projects": [...]}``. Returns
    ``(tasks, projects)``, each a dict of doc id -> doc.
    """
    tasks, projects = {}, {}
    if isinstance(obj, list):
        for i, d in enumerate(obj):
            doc = _check_doc(d, "%s[%d]" % (source, i))
            (tasks if "--" in doc["id"] else projects)[doc["id"]] = doc
    elif isinstance(obj, dict):
        known = {"tasks", "projects"}
        if not known & set(obj):
            raise ValueError("%s: expected a list of docs or an object with "
                             "'tasks' and/or 'projects' lists" % source)
        for key, target in (("tasks", tasks), ("projects", projects)):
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
    return tasks, projects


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
    """Board task docs belonging to ``project`` (by data.project or id)."""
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
            if "prefers_pr" in data:
                fields["prefers_pr"] = bool(data["prefers_pr"])
            ts = parse_ts(data.get("updated"))
            if ts is not None:
                fields["updated"] = fmt_ts(ts)
            changes.append({"doc_id": project, "action": "create_project",
                            "fields": fields})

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
        if bts is not None:
            fields["updated"] = fmt_ts(bts)
        changes.append({"doc_id": doc_id, "action": "create",
                        "fields": fields})
    return changes, warnings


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

    if db.get_project(conn, project) is None and changes:
        db.upsert_project(conn, project)

    creates = [c for c in changes if c["action"] == "create"]
    for c in creates:
        f = c["fields"]
        slug = _slug_of(c["doc_id"], project)
        db.add_task(conn, project, slug, f["title"], detail=f["detail"],
                    priority=f["priority"], owner=f["owner"])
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


# ---------------------------------------------------------------- commands

def _out(data):
    return data, json.dumps(data, indent=2, sort_keys=True,
                            ensure_ascii=False)


def cmd_board_export(ctx, args):
    ctx.require_project()
    board = load_board(args.board) if args.board else None
    return _out(export_writes(ctx.conn, ctx.project, board))


def cmd_board_import(ctx, args):
    board = load_board(args.file)
    changes, warnings = plan_import(ctx.conn, ctx.project, board)
    if args.apply:
        apply_import(ctx.conn, ctx.project, changes)
    return _out({"project": ctx.project, "apply": bool(args.apply),
                 "changes": changes, "warnings": warnings})


def register(sub):
    p = cli.add_command(sub, "board", None, "sync with the web board")
    bsub = p.add_subparsers(dest="board_cmd", metavar="COMMAND",
                            required=True)
    e = cli.add_command(bsub, "export", cmd_board_export,
                        "ArtifactData batch writes that make the board "
                        "match the DB")
    e.add_argument("--board", metavar="FILE",
                   help="saved ArtifactData list output (current board)")
    i = cli.add_command(bsub, "import", cmd_board_import,
                        "reconcile board edits into the DB")
    i.add_argument("file", metavar="FILE",
                   help="saved ArtifactData list output")
    i.add_argument("--apply", action="store_true",
                   help="apply the changes (default: dry run)")
