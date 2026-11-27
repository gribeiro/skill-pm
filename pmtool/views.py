"""Saved views and favourites (tables ``views`` and ``favourites``,
migration v7).

A **view** is a named board filter of one project: ``{id, project, name,
definition, position, created, updated}``. ``name`` is unique per project
(1..64 characters); ``definition`` is a JSON object validated by
:func:`clean_definition` (keys in ``VIEW_KEYS``, at most 16 KiB).

A **favourite** pins a task or a view of a project: ``{project, kind, ref,
position, created}`` with ``kind`` ``task`` (``ref`` = the task slug) or
``view`` (``ref`` = the view id, as text). Deleting the task (``pm task
drop``) or the view removes its favourites.

Events: ``view_add``, ``view_update`` ``{view, changes}``, ``view_delete``,
``favourite_add`` / ``favourite_remove`` ``{kind, ref}`` (task favourites
are logged on the task). Standard library only.
"""

from pmtool import db, text_mask
from pmtool.storage import (MAX_JSON, check_choice, check_id, clean_name,
                            dump_json, load_json, require_project,
                            require_task)

FAVOURITE_KINDS = ("task", "view")

# Keys a view definition may hold, mirroring the board's filters
# (static/filter.js) plus the sprint/squad pickers and a display mode.
# A feature that needs another key adds it here (no migration needed).
#   q: search text; pri/owner/status: lists of those values; labels: label
#   names (all must match); sprint/squad: a name, "" or None; sort, group:
#   short identifiers the board defines; needs_you: bool.
#   The board's saved views (static/views.js) also use: display: the
#   display options object (static/display.js, shape v1: layout, group,
#   showEmpty, order, dir, density, fields); show_closed: bool ("Show
#   closed" sprints); running: bool (only tasks with an open run).
VIEW_KEYS = ("q", "pri", "owner", "status", "labels", "sprint", "squad",
             "sort", "group", "needs_you", "display", "show_closed",
             "running")
_LIST_CHOICES = {"pri": db.PRIORITIES, "owner": db.OWNERS,
                 "status": db.STATUSES}
_BOOLS = ("needs_you", "show_closed", "running")
_MAX_TEXT = 200
# display: text values and the fields map, as static/display.js writes them.
DISPLAY_TEXT = ("layout", "group", "order", "dir", "density")
DISPLAY_KEYS = ("v", "showEmpty", "fields") + DISPLAY_TEXT
_MAX_FIELDS = 32
# The board's built-in views are definitions in its code, not rows: a saved
# view can't take one of their names (compared case-insensitively).
BUILTIN_NAMES = ("All tasks", "Needs me", "Running now", "Recently done")


def check_view_name(name):
    """A cleaned view name, or ValueError (bad name, or a built-in's)."""
    name = clean_name("view name", name)
    if name.casefold() in {n.casefold() for n in BUILTIN_NAMES}:
        raise ValueError("%r is the name of a built-in view; pick another"
                         % (name,))
    return text_mask.check_identifier("view name", name)


def _clean_display(v):
    if not isinstance(v, dict):
        raise ValueError("view display must be a JSON object")
    unknown = sorted(set(v) - set(DISPLAY_KEYS))
    if unknown:
        raise ValueError("unknown view display key(s): %s (allowed: %s)"
                         % (", ".join(map(str, unknown)),
                            ", ".join(DISPLAY_KEYS)))
    out = {}
    for k, x in v.items():
        if k == "v":
            if isinstance(x, bool) or not isinstance(x, int):
                raise ValueError("view display v must be an integer")
        elif k == "showEmpty":
            if not isinstance(x, bool):
                raise ValueError("view display showEmpty must be true or "
                                 "false")
        elif k == "fields":
            if (not isinstance(x, dict) or len(x) > _MAX_FIELDS
                    or any(not isinstance(f, str) or len(f) > 32
                           or not isinstance(b, bool)
                           for f, b in x.items())):
                raise ValueError("view display fields must map field "
                                 "names to true or false")
        elif not isinstance(x, str) or not x or len(x) > 32:
            raise ValueError("view display %s must be a short string" % k)
        out[k] = x
    return out


def clean_definition(definition):
    """A view definition as a canonical dict, or ValueError.

    ``definition`` must be a dict whose keys are in ``VIEW_KEYS``; list
    values are de-duplicated in canonical order, labels cleaned with
    :func:`pmtool.db.clean_labels`, text values at most 200 characters,
    and the whole at most 16 KiB of JSON."""
    if not isinstance(definition, dict):
        raise ValueError("view definition must be a JSON object, got %r"
                         % (type(definition).__name__,))
    unknown = sorted(set(definition) - set(VIEW_KEYS))
    if unknown:
        raise ValueError("unknown view definition key(s): %s (allowed: %s)"
                         % (", ".join(map(str, unknown)), ", ".join(VIEW_KEYS)))
    out = {}
    for k, v in definition.items():
        if k in _LIST_CHOICES:
            allowed = _LIST_CHOICES[k]
            if not isinstance(v, list) or any(x not in allowed for x in v):
                raise ValueError("view %s must be a list of: %s"
                                 % (k, ", ".join(allowed)))
            out[k] = [x for x in allowed if x in v]
        elif k == "labels":
            out[k] = db.clean_labels(v)
        elif k in _BOOLS:
            if not isinstance(v, bool):
                raise ValueError("view %s must be true or false" % k)
            out[k] = v
        elif k == "display":
            out[k] = _clean_display(v)
        elif k in ("sprint", "squad") and v is None:
            out[k] = None
        else:
            if not isinstance(v, str) or len(v) > _MAX_TEXT:
                raise ValueError("view %s must be a string of at most %d "
                                 "characters" % (k, _MAX_TEXT))
            out[k] = v
    dump_json("view definition", out, MAX_JSON)
    # A filter is not free text: a secret in it is refused, not masked
    # (pmtool/secret_columns.py).
    return text_mask.check_identifier("view definition", out)


def _view(row):
    d = dict(row)
    d["definition"] = load_json(d["definition"], {})
    return d


def get_view(conn, project, view_id):
    """One view of ``project`` by id, or KeyError."""
    view_id = check_id("view id", view_id)
    row = conn.execute("SELECT * FROM views WHERE id = ? AND project = ?",
                       (view_id, project)).fetchone()
    if row is None:
        raise KeyError("no view %r in project %r" % (view_id, project))
    return _view(row)


def find_view(conn, project, name):
    """The view of ``project`` named ``name``, or None."""
    row = conn.execute("SELECT * FROM views WHERE project = ? AND name = ?",
                       (project, name)).fetchone()
    return _view(row) if row is not None else None


def list_views(conn, project):
    """Views of ``project`` by position, then id."""
    require_project(conn, project)
    rows = conn.execute("SELECT * FROM views WHERE project = ?"
                        " ORDER BY position, id", (project,)).fetchall()
    return [_view(r) for r in rows]


def _next_position(conn, table, project):
    row = conn.execute("SELECT MAX(position) FROM %s WHERE project = ?"
                       % table, (project,)).fetchone()
    return (row[0] or 0) + 1


def _check_position(position):
    if position is None:
        return None
    if isinstance(position, bool) or not isinstance(position, int):
        raise ValueError("position must be an integer, got %r" % (position,))
    return position


def add_view(conn, project, name, definition, position=None):
    """Save a view; returns it. ValueError for a taken name (in this
    project) or a bad definition; KeyError for an unknown project.
    ``position`` defaults to after the last view."""
    name = check_view_name(name)
    definition = clean_definition(definition)
    position = _check_position(position)
    require_project(conn, project)
    if find_view(conn, project, name) is not None:
        raise ValueError("a view named %r already exists in project %r"
                         % (name, project))
    ts = db.now()
    with conn:
        if position is None:
            position = _next_position(conn, "views", project)
        cur = conn.execute(
            "INSERT INTO views (project, name, definition, position, created,"
            " updated) VALUES (?, ?, ?, ?, ?, ?)",
            (project, name, dump_json("view definition", definition),
             position, ts, ts))
        vid = cur.lastrowid
        db._log(conn, project, "view_add", None,
                {"view": vid, "name": name, "definition": definition})
    return get_view(conn, project, vid)


def update_view(conn, project, view_id, name=None, definition=None,
                position=None):
    """Change a view's name, definition and/or position (None = keep);
    returns the view. Same validation as :func:`add_view`."""
    current = get_view(conn, project, view_id)
    fields = {}
    if name is not None:
        fields["name"] = check_view_name(name)
        other = find_view(conn, project, fields["name"])
        if other is not None and other["id"] != current["id"]:
            raise ValueError("a view named %r already exists in project %r"
                             % (fields["name"], project))
    if definition is not None:
        fields["definition"] = clean_definition(definition)
    if position is not None:
        fields["position"] = _check_position(position)
    changes = {k: {"old": current[k], "new": v}
               for k, v in fields.items() if current[k] != v}
    if not changes:
        return current
    cols = list(changes)
    vals = [dump_json("view definition", fields[k]) if k == "definition"
            else fields[k] for k in cols]
    with conn:
        conn.execute("UPDATE views SET %s WHERE id = ?"
                     % ", ".join(["updated = ?"] + ["%s = ?" % k
                                                   for k in cols]),
                     [db.now()] + vals + [current["id"]])
        db._log(conn, project, "view_update", None,
                {"view": current["id"], "changes": changes})
    return get_view(conn, project, current["id"])


def delete_view(conn, project, view_id):
    """Delete a view and its favourites; returns the deleted view."""
    current = get_view(conn, project, view_id)
    with conn:
        conn.execute("DELETE FROM favourites WHERE view_id = ?",
                     (current["id"],))
        conn.execute("DELETE FROM views WHERE id = ?", (current["id"],))
        db._log(conn, project, "view_delete", None,
                {"view": current["id"], "name": current["name"]})
    return current


# ---------------------------------------------------------------- favourites

def _resolve(conn, project, kind, ref):
    """(ref text, task_id, view_id) for a favourite, or KeyError."""
    check_choice("favourite kind", kind, FAVOURITE_KINDS)
    if kind == "task":
        if not isinstance(ref, str):
            raise ValueError("a task favourite's ref is the task slug")
        t = require_task(conn, project, ref)
        return t["slug"], t["id"], None
    v = get_view(conn, project, ref)
    return str(v["id"]), None, v["id"]


def list_favourites(conn, project):
    """Favourites of ``project`` by position: ``[{project, kind, ref,
    position, created}]``."""
    require_project(conn, project)
    rows = conn.execute(
        "SELECT project, kind, ref, position, created FROM favourites"
        " WHERE project = ? ORDER BY position, created, ref",
        (project,)).fetchall()
    return [dict(r) for r in rows]


def is_favourite(conn, project, kind, ref):
    """True if task slug / view id ``ref`` is a favourite."""
    return conn.execute(
        "SELECT 1 FROM favourites WHERE project = ? AND kind = ?"
        " AND ref = ?", (project, kind, str(ref))).fetchone() is not None


def add_favourite(conn, project, kind, ref, position=None):
    """Favourite a task (``ref`` = slug) or a view (``ref`` = id); returns
    the favourite. Already a favourite: only ``position`` changes (if
    given). KeyError for an unknown task/view."""
    position = _check_position(position)
    require_project(conn, project)
    ref, tid, vid = _resolve(conn, project, kind, ref)
    existing = conn.execute(
        "SELECT position FROM favourites WHERE project = ? AND kind = ?"
        " AND ref = ?", (project, kind, ref)).fetchone()
    with conn:
        if existing is not None:
            if position is not None and position != existing[0]:
                conn.execute("UPDATE favourites SET position = ? WHERE"
                             " project = ? AND kind = ? AND ref = ?",
                             (position, project, kind, ref))
                db._log(conn, project, "favourite_move", tid,
                        {"kind": kind, "ref": ref, "position": position})
        else:
            if position is None:
                position = _next_position(conn, "favourites", project)
            conn.execute(
                "INSERT INTO favourites (project, kind, ref, task_id,"
                " view_id, position, created) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (project, kind, ref, tid, vid, position, db.now()))
            db._log(conn, project, "favourite_add", tid,
                    {"kind": kind, "ref": ref})
    return dict(conn.execute(
        "SELECT project, kind, ref, position, created FROM favourites"
        " WHERE project = ? AND kind = ? AND ref = ?",
        (project, kind, ref)).fetchone())


def remove_favourite(conn, project, kind, ref):
    """Un-favourite; returns True if it was a favourite (False: no-op, no
    event)."""
    check_choice("favourite kind", kind, FAVOURITE_KINDS)
    row = conn.execute(
        "SELECT task_id FROM favourites WHERE project = ? AND kind = ?"
        " AND ref = ?", (project, kind, str(ref))).fetchone()
    if row is None:
        return False
    with conn:
        conn.execute("DELETE FROM favourites WHERE project = ? AND kind = ?"
                     " AND ref = ?", (project, kind, str(ref)))
        db._log(conn, project, "favourite_remove", row[0],
                {"kind": kind, "ref": str(ref)})
    return True


# ---------------------------------------------------------------- order

def reorder_views(conn, project, ids):
    """Give the views with these ids positions 1..n in this order (views
    left out keep theirs, after them); returns the project's views.
    ValueError for a repeated id, KeyError for an unknown one."""
    ids = [check_id("view id", i) for i in ids]
    if len(set(ids)) != len(ids):
        raise ValueError("a view id is listed twice")
    for vid in ids:
        get_view(conn, project, vid)
    rest = [v["id"] for v in list_views(conn, project) if v["id"] not in ids]
    for pos, vid in enumerate(ids + rest, 1):
        update_view(conn, project, vid, position=pos)
    return list_views(conn, project)


def reorder_favourites(conn, project, items):
    """Positions 1..n for the favourites ``[(kind, ref)]`` in this order
    (others keep theirs, after them); returns the project's favourites.
    Each move logs a quiet ``favourite_move``; KeyError for one that isn't
    a favourite."""
    items = [(k, str(r)) for k, r in items]
    if len(set(items)) != len(items):
        raise ValueError("a favourite is listed twice")
    have = [(f["kind"], f["ref"]) for f in list_favourites(conn, project)]
    for it in items:
        if it not in have:
            raise KeyError("%s %r is not a favourite" % it)
    rest = [it for it in have if it not in items]
    for pos, (kind, ref) in enumerate(items + rest, 1):
        add_favourite(conn, project, kind, ref, position=pos)
    return list_favourites(conn, project)
