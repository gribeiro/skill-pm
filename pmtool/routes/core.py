"""Core board routes: the server's identity, projects, events, sprints."""

import json
import os

from pmtool import db, lan_rules, prefs
from pmtool.routes import HTTPError, route

EVENTS_DEFAULT_LIMIT = 100
EVENTS_MAX_LIMIT = 500
# Events logged under no project that every project's board shows: global
# preference writes and pm update's ``app_update`` (pmtool/update.py).
GLOBAL_KINDS = prefs.EVENT_KINDS + ("app_update", "skill_source_change")


@route("GET", "info", doc="""{pid, db, url, build, code, self_restart} of
       this server (lets ``pm serve --ensure`` adopt a server it didn't
       start, and spot one that runs older code: ``build`` is
       ``code_fingerprint()`` at start; ``code`` the real path of the
       checkout it runs from, so ``--ensure`` from another checkout leaves
       it alone; ``self_restart`` when it moves to new code by itself, see
       ``pmtool/serve_handover.py``)""")
def info(req):
    from pmtool import install_guard
    srv = req.server
    return {"pid": os.getpid(), "db": srv.db_path, "url": srv.url,
            "build": srv.build, "code": install_guard.running_checkout(),
            "self_restart": getattr(srv, "watcher", None) is not None}


@route("GET", "projects", doc="""{projects, renamed}: every project, hidden
       ones too (``hidden`` 1: left out of the board's picker and All
       projects); ``renamed`` maps an
       old name that ``pm project rename`` moved away from to the project's
       current name, so an open page can follow it""")
def projects(req):
    from pmtool import project_rename
    return {"projects": db.list_projects(req.conn),
            "renamed": project_rename.renamed_map(req.conn)}


@route("GET", "projects/<name>")
def project(req):
    p = db.get_project(req.conn, req.params["name"])
    if p is None:
        raise HTTPError(404, "unknown project %r" % req.params["name"])
    return p


@route("GET", "events", query="project=&since=&limit=&skip=&hidden=",
       doc="""events with id > since (``skip``: kinds to leave out,
       comma-separated; ``hidden=0`` without ``project``: leave out the
       events of projects hidden from the board)""")
def events(req):
    """Events with id > since, oldest first.

    Without ``since`` it returns the most recent ``limit`` events (still
    oldest first), so a page can render recent history and then poll with
    ``since=latest_id``. ``more`` is true when events past the returned
    batch exist; poll again with ``since`` = the last returned id.
    ``skip`` leaves out events of those kinds before ``limit`` applies, so
    the Activity feed's page of 50 isn't eaten by preference writes;
    ``latest_id`` still counts every event. With ``project``, global
    preference writes (``pref_set``/``pref_unset`` under no project) come
    too, so a board showing one project hears about choices made in
    another browser (static/prefs.js), and so do updates of pm itself
    (``app_update``, shown in Activity: static/auto-update.js).
    """
    conn, query = req.conn, req.query
    project = query.get("project") or None
    limit = min(int_param(query, "limit", EVENTS_DEFAULT_LIMIT, 1),
                EVENTS_MAX_LIMIT)
    since = int_param(query, "since", None)
    skip = [k for k in (query.get("skip") or "").split(",") if k][:100]
    local = lan_rules.this_computer(req)
    if not local:
        skip.append("skill_source_change")
    glob = GLOBAL_KINDS if project else ()
    if not local:
        glob = tuple(kind for kind in glob if kind != "skill_source_change")
    # The board's All projects leaves out hidden projects (settings-hide-
    # projects); latest_id still counts every event.
    unseen = (db.hidden_projects(conn)
              if not project and query.get("hidden") == "0" else ())
    latest_id = db.latest_event_id(conn, project, global_kinds=glob)
    if since is None:
        events = db.list_events(conn, project, limit=limit,
                                skip_kinds=skip, global_kinds=glob,
                                skip_projects=unseen)[::-1]
        more = False
    else:
        newer = db.list_events(conn, project, limit=limit + 1, since=since,
                               skip_kinds=skip, global_kinds=glob,
                               skip_projects=unseen)
        events, more = newer[:limit], len(newer) > limit
    out = {"project": project, "since": since, "latest_id": latest_id,
           "more": more, "events": events}
    if project and not events and db.get_project(conn, project) is None:
        from pmtool import project_rename
        moved = project_rename.renamed_map(conn).get(project)
        if moved:
            out["renamed_to"] = moved  # pm project rename: follow it
    return out


@route("GET", "sprints", query="project=", doc="""sprints ([] before the
       sprints schema exists): active, then planned by position, then
       closed (latest first); ``retro`` is an object (``{}`` if unset)""")
def sprints(req):
    project = req.query.get("project") or None
    if project and db.get_project(req.conn, project) is None:
        raise HTTPError(404, "unknown project %r" % project)
    return {"project": project, "sprints": list_sprints(req.conn, project)}


# ---------------------------------------------------------------- helpers

def require_project(conn, project, what):
    if not project:
        raise HTTPError(400, "%s needs a project (?project=<name>)" % what)
    if db.get_project(conn, project) is None:
        raise HTTPError(404, "unknown project %r" % project)
    return project


def require_task(conn, project, slug):
    if db.get_project(conn, project) is None:
        raise HTTPError(404, "unknown project %r" % project)
    t = db.get_task(conn, project, slug)
    if t is None:
        raise HTTPError(404, "no task %r in project %r" % (slug, project))
    return t


def int_param(query, name, default, minimum=0):
    raw = query.get(name, "")
    if raw == "":
        return default
    try:
        value = int(raw)
    except ValueError:
        raise HTTPError(400, "%s must be an integer" % name) from None
    if value < minimum:
        raise HTTPError(400, "%s must be >= %d" % (name, minimum))
    return value


def list_sprints(conn, project):
    """Sprints (all columns), or [] if there's no table.

    Per project: the active sprint, then planned ones by position, then
    closed ones by ``closed`` descending. ``retro`` is parsed into an
    object (``{}`` when empty, invalid or missing). Read-only and
    schema-tolerant so the board works against databases from before the
    sprints migration as well as after it.
    """
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table'"
                    " AND name = 'sprints'").fetchone() is None:
        return []
    cols = {r[1] for r in conn.execute("PRAGMA table_info(sprints)")}
    sql, args = "SELECT rowid AS _rowid, * FROM sprints", []
    if project and "project" in cols:
        sql += " WHERE project = ?"
        args.append(project)
    rows = [dict(r) for r in conn.execute(sql, args).fetchall()]
    for r in rows:
        r["retro"] = _parse_retro(r.get("retro"))
    # Stable sorts, least significant key first.
    rows.sort(key=lambda r: (r.get("position") or 0, r.get("id") or 0,
                             r["_rowid"]))
    rows.sort(key=lambda r: r.get("closed") or "", reverse=True)
    rows.sort(key=lambda r: _SPRINT_STATUS_ORDER.get(r.get("status"), 3))
    rows.sort(key=lambda r: r.get("project") or "")
    for r in rows:
        del r["_rowid"]
    return rows


_SPRINT_STATUS_ORDER = {"active": 0, "planned": 1, "closed": 2}


def _parse_retro(raw):
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}
