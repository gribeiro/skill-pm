"""Task routes: the board's task list, one task, edits and creation."""

import urllib.parse

from pmtool import archive, cli, comments, db, relations, runs, text_mask
from pmtool.routes import HTTPError, route
from pmtool.routes.core import int_param, require_task
from pmtool.routes.squads import squad_tasks

EDITABLE_FIELDS = ("status", "priority", "owner", "notes", "sprint", "labels",
                   "model", "size")
CREATE_FIELDS = ("project", "title", "slug", "detail", "priority", "owner",
                 "sprint", "parent", "template", "insight")
TASK_EVENTS_LIMIT = 20
TASK_EVENTS_MAX_LIMIT = 200


@route("GET", "tasks", query="project=&status=&squad=&archived=&sig=",
       doc="""``squad`` needs ``project``; a squad name, or
       ``(supervisor)`` for tasks in no squad; ``archived`` 0 (default:
       archived tasks left out), 1 (included) or ``only``; each task has
       ``comment_count`` and ``archived`` (``pmtool.archive``), and
       ``archived_count`` is the number of archived tasks in scope;
       ``sig=1`` adds ``archived_sig``, a fingerprint of those archived
       tasks (``archive.signature``), whatever ``archived`` sends""")
def list_tasks(req):
    conn, query = req.conn, req.query
    project = query.get("project") or None
    status = query.get("status") or None
    squad = query.get("squad") or None
    mode = query.get("archived") or "0"
    if mode not in archive.MODES:
        raise HTTPError(400, "archived must be one of %s"
                        % ", ".join(archive.MODES))
    # One snapshot (docs/storage.md, "Reading many tasks"): the tasks,
    # their archived flags and comment counts as of one moment.
    with db.read_tx(conn):
        if project and db.get_project(conn, project) is None:
            raise HTTPError(404, "unknown project %r" % project)
        if mode == "0":
            return _unarchived(conn, project, status, squad,
                               query.get("sig") == "1")
        data = {"project": project, "status": status,
                "tasks": db.list_tasks(conn, project, status)}
        if squad is not None:
            data.update(squad_tasks(conn, project, squad, data["tasks"]))
        data["tasks"], data["archived_count"] = archive.select(
            conn, data["tasks"], mode)
        comments.add_counts(conn, data["tasks"])
        if query.get("sig") == "1":
            data["archived_sig"] = archive.signature(
                [t for t in data["tasks"] if t["archived"]])
    return data


def _unarchived(conn, project, status, squad, sig):
    """``archived=0`` (the board's refresh): the archived tasks are only
    counted (``archive.unarchived``), never built. ``sig``: also
    ``archived_sig``, the :func:`archive.signature` of the archived tasks
    in scope, so the board can keep the ones it fetched with
    ``archived=only`` until they change."""
    tasks, arch = archive.unarchived(conn, project, status)
    data = {"project": project, "status": status, "tasks": tasks}
    if squad is not None:
        data.update(squad_tasks(conn, project, squad, tasks + arch))
        keep = {t["id"] for t in data["tasks"]}
        data["tasks"] = [t for t in tasks if t["id"] in keep]
        arch = [t for t in arch if t["id"] in keep]
    data["archived_count"] = len(arch)
    if sig:
        relations.decorate_many(conn, arch)
        comments.add_counts(conn, data["tasks"] + arch)
        data["archived_sig"] = archive.signature(arch)
    else:
        comments.add_counts(conn, data["tasks"])
    return data


@route("GET", "tasks/<project>/<slug>", query="events=&skip=", doc="""task (with
       ``archived``, as POST answers too) + its
       newest ``events`` (default 20, max 200; larger is clamped; ``skip``:
       kinds to leave out, comma-separated, as for ``/api/events``),
       ``events_more`` (true if older ones exist), ``runs``
       (``runs.list_runs``, oldest first) and ``run_summary``
       (``runs.summary``)""")
def get_task(req):
    project, slug = req.params["project"], req.params["slug"]
    t = require_task(req.conn, project, slug)
    limit = min(int_param(req.query, "events", TASK_EVENTS_LIMIT, 1),
                TASK_EVENTS_MAX_LIMIT)
    skip = [k for k in (req.query.get("skip") or "").split(",") if k][:100]
    events = db.list_events(req.conn, project, task_id=t["id"],
                            limit=limit + 1, skip_kinds=skip)
    comments.add_counts(req.conn, [t])
    archive.mark(req.conn, [t])
    return {"task": t, "events": events[:limit],
            "events_more": len(events) > limit,
            "runs": runs.list_runs(req.conn, project, t["slug"]),
            "run_summary": runs.summary(req.conn, project, t["slug"])}


@route("POST", "tasks/<project>/<slug>", doc="""{status, priority, owner,
       notes, sprint, labels, model, size}; ``sprint`` "" = no sprint,
       unknown/closed -> 400; ``labels`` a list of names (the whole new set;
       invalid -> 400); ``model`` a registered, enabled model or "" (route
       by the rules), ``size`` S, M, L or "" (``pmtool.routing``);
       a spike moved to done (or to review while auto_merge is off,
       marked not merged yet) also saves its knowledge base page and the
       answer has ``kb_spike`` (as ``pm task move --json``)""")
def edit_task(req):
    project, slug = req.params["project"], req.params["slug"]
    body = check_edit(req.body)
    was = require_task(req.conn, project, slug)["status"]
    after = apply_edit(req.conn, project, slug, body)
    return finished_spike(req, project, after, was)


def finished_spike(req, project, task, was):
    """``task`` (a dict), with ``kb_spike`` when a board move just
    finished a spike (``pmtool.kb_spike.after_board_move``)."""
    from pmtool import kb_spike
    res = kb_spike.after_board_move(req.conn, project, task, was,
                                    getattr(req.server, "repo_hint", None))
    if res is not None:
        task = dict(task, kb_spike=res)
    return task


def check_edit(body):
    """``body`` checked as an edit from the board (HTTPError 400 if not),
    labels cleaned. Shared with the batch edit (routes/bulk_edit.py)."""
    unknown = sorted(set(body) - set(EDITABLE_FIELDS))
    if unknown:
        raise HTTPError(400, "field(s) not editable from the board: %s "
                        "(allowed: %s)" % (", ".join(unknown),
                                           ", ".join(EDITABLE_FIELDS)))
    if not body:
        raise HTTPError(400, "no fields to update (allowed: %s)"
                        % ", ".join(EDITABLE_FIELDS))
    for k, v in body.items():
        if k == "labels":
            if not isinstance(v, list) or not all(
                    isinstance(x, str) for x in v):
                raise HTTPError(400, "field 'labels' must be a list of "
                                "strings")
            try:
                body[k] = db.clean_labels(v)
            except ValueError as e:
                raise HTTPError(400, str(e)) from None
        elif not isinstance(v, str):
            raise HTTPError(400, "field %r must be a string" % k)
    return body


def apply_edit(conn, project, slug, body, extra=None):
    """Write a checked edit and log its ``board_edit`` event in the same
    transaction (``extra`` joins the event's data, e.g. a batch id);
    returns the task. The edit's own ``update``/``status`` event says
    ``via: "board_edit"`` (the next event of the task, same transaction),
    so the Activity feed shows one row per edit; ``pm log`` keeps both."""
    require_task(conn, project, slug)

    def board_edit(conn, tid, changes):
        # "fields" (new values) for older consumers; "changes" in the
        # {field: {old, new}} shape of the CLI's update events.
        data = {"source": "local-board",
                "fields": {k: c["new"] for k, c in changes.items()},
                "changes": changes}
        data.update(extra or {})
        db._log(conn, project, "board_edit", tid, data)

    try:
        after = db.update_task(conn, project, slug,
                               on_change=board_edit,
                               log_extra={"via": "board_edit"},
                               writer=text_mask.USER, **body)
    except KeyError as e:
        # The task exists (checked above), so this is a bad value such as
        # an unknown sprint: the request is at fault.
        raise HTTPError(400, cli._err_text(e)) from None
    archive.mark(conn, [after])
    return after


@route("POST", "tasks", doc="""{project, title, slug?, detail?, priority?,
       owner?, sprint?, parent?, template?, insight?}: ``db.add_task`` as
       ``pm task add`` (``template``: as ``--template``, see GET
       /api/templates; ``insight``: as ``--insight``, the Insights finding
       it was filed from; slug
       from the title if left out; sprint defaults to the active one, "" = none);
       201 + the task. Bad values -> 400, a taken slug -> 409, both with
       ``field``; unknown project -> 404""")
def create_task(req):
    """What ``pm task add`` does, from the board."""
    task = archive.mark(req.conn, [_create(req)])[0]  # always false
    return 201, task, {"Location": "/api/tasks/%s/%s" % (
        urllib.parse.quote(task["project"], safe=""),
        urllib.parse.quote(task["slug"], safe=""))}


def _create(req):
    body = req.body
    unknown = sorted(set(body) - set(CREATE_FIELDS))
    if unknown:
        raise HTTPError(400, "unknown field(s): %s (allowed: %s)"
                        % (", ".join(unknown), ", ".join(CREATE_FIELDS)))
    for k, v in body.items():
        if not isinstance(v, str):
            raise HTTPError(400, "field %r must be a string" % k, field=k)
    project = body.get("project", "").strip()
    if not project:
        raise HTTPError(400, "Project is required", field="project")
    title = " ".join(body.get("title", "").split())
    if not title:
        raise HTTPError(400, "Title is required", field="title")
    slug = body.get("slug", "").strip()
    if not slug:
        slug = db.slugify(title)
        if not slug:
            raise HTTPError(400, "Add a slug: the title has no letters "
                            "or digits to make one from", field="slug")
    elif db.slugify(slug) != slug:
        raise HTTPError(400, "Slug must be lowercase letters, digits "
                        "and single dashes, at most 48 characters "
                        "(e.g. %r)" % (db.slugify(slug) or "fix-login"),
                        field="slug")
    for k, allowed in (("priority", db.PRIORITIES),
                       ("owner", db.OWNERS)):
        if k in body and body[k] not in allowed:
            raise HTTPError(400, "%s must be one of %s"
                            % (k.capitalize(), ", ".join(allowed)),
                            field=k)
    conn = req.conn
    if db.get_project(conn, project) is None:
        raise HTTPError(404, "unknown project %r" % project,
                        field="project")
    if db.get_task(conn, project, slug) is not None:
        raise HTTPError(409, "A task with slug %r already exists in "
                        "%s; pick another slug" % (slug, project),
                        field="slug")
    sprint = body.get("sprint")
    if sprint is None:  # as `pm task add`: the active sprint
        active = db.active_sprint(conn, project)
        sprint = active["name"] if active else None
    try:
        db._check_task_sprint(conn, project, sprint)
    except (KeyError, ValueError) as e:
        raise HTTPError(400, cli._err_text(e), field="sprint") from None
    parent = body.get("parent", "").strip()
    if parent:  # a sub-task (pmtool/relations.py); checked before adding
        try:
            relations.check_parent(conn, project, None, parent)
        except (KeyError, ValueError) as e:
            raise HTTPError(400, cli._err_text(e), field="parent") from None
    f = {"title": title, "detail": body.get("detail", "").strip(),
         "priority": body.get("priority", "P1"),
         "owner": body.get("owner", "pm"), "labels": []}
    if body.get("template", "").strip():  # routes/templates.py
        from pmtool.routes import templates
        f = templates.apply(req, project, body)
    extra = None
    if "insight" in body:  # pmtool/findings_followup.py
        from pmtool import findings_followup
        try:
            extra = {"insight": findings_followup.check_id(body["insight"])}
        except ValueError as e:
            raise HTTPError(400, str(e), field="insight") from None
    try:
        t = db.add_task(conn, project, slug, f["title"], detail=f["detail"],
                        priority=f["priority"], owner=f["owner"],
                        labels=f["labels"], sprint=sprint,
                        source="local-board", writer=text_mask.USER,
                        model=f.get("model"), size=f.get("size"),
                        log_extra=extra)
    except ValueError as e:
        # A race with another writer (the slug was just taken).
        if "already exists" in str(e):
            raise HTTPError(409, str(e), field="slug") from None
        raise
    if parent:
        t = relations.set_parent(conn, project, slug, parent,
                                 source="local-board")
    return t
