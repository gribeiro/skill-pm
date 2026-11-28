"""Batch edits from the board (board-bulk-edit): the same change to several
tasks of one project, e.g. "move these 5 cards to Review".

Each task goes through the single edit's checks and write
(``routes.tasks.check_edit`` / ``apply_edit``: ``db.update_task`` and its
``board_edit`` event, source ``local-board``, in one transaction per task), so
the batch is not all-or-nothing: a task the rules refuse (a ninth label,
say) is reported in ``refused`` and the others are still written. Every
``board_edit`` event of one call carries the same ``batch`` id.
"""

import secrets

from pmtool import cli, db, routing
from pmtool.routes import HTTPError, route
from pmtool.routes.tasks import apply_edit, check_edit

MAX_SLUGS = 200
SCALARS = ("status", "priority", "owner", "sprint", "model", "size")
LABEL_KEYS = ("labels_add", "labels_remove")
CHANGES = SCALARS + LABEL_KEYS


def _changes(conn, project, raw):
    """The ``changes`` object checked once for every task (HTTPError 400)."""
    if not isinstance(raw, dict) or not raw:
        raise HTTPError(400, "changes must be an object with at least one "
                        "of: %s" % ", ".join(CHANGES))
    unknown = sorted(set(raw) - set(CHANGES))
    if unknown:
        raise HTTPError(400, "unknown change(s): %s (allowed: %s)"
                        % (", ".join(unknown), ", ".join(CHANGES)))
    out = {}
    for k in SCALARS:
        if k not in raw:
            continue
        v = raw[k]
        if not isinstance(v, str):
            raise HTTPError(400, "change %r must be a string" % k)
        try:
            if k == "sprint":
                db._check_task_sprint(conn, project, v or None)
            elif k == "model":  # "" = route by the rules
                routing.check_task_model(conn, v)
            elif k == "size":
                routing.clean_size(v)
            else:
                db._check_enum(k, v)
        except (KeyError, ValueError) as e:
            raise HTTPError(400, cli._err_text(e)) from None
        out[k] = v
    for k in LABEL_KEYS:
        if k not in raw:
            continue
        v = raw[k]
        if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
            raise HTTPError(400, "change %r must be a list of strings" % k)
        try:
            out[k] = sorted({db.clean_label(x) for x in v})
        except ValueError as e:
            raise HTTPError(400, str(e)) from None
    both = set(out.get("labels_add", ())) & set(out.get("labels_remove", ()))
    if both:
        raise HTTPError(400, "a label can't be both added and removed: %s"
                        % ", ".join(sorted(both)))
    if not any(out.get(k) for k in LABEL_KEYS) and not any(
            k in out for k in SCALARS):
        raise HTTPError(400, "no changes to make")
    return out


def _slugs(raw):
    if not isinstance(raw, list) or not raw:
        raise HTTPError(400, "slugs must be a non-empty list")
    if not all(isinstance(s, str) and s for s in raw):
        raise HTTPError(400, "slugs must be non-empty strings")
    out = list(dict.fromkeys(raw))  # de-duplicated, in order
    if len(out) > MAX_SLUGS:
        raise HTTPError(400, "at most %d tasks per batch, got %d"
                        % (MAX_SLUGS, len(out)))
    return out


def _body_for(task, changes):
    """The single-edit body for ``task``: the scalars, and the task's new
    label set when labels_add/labels_remove change it."""
    body = {k: changes[k] for k in SCALARS if k in changes}
    if any(changes.get(k) for k in LABEL_KEYS):
        cur = list(task.get("labels") or [])
        new = sorted((set(cur) | set(changes.get("labels_add", ())))
                     - set(changes.get("labels_remove", ())))
        if new != sorted(cur):
            body["labels"] = new
    return body


@route("POST", "tasks/batch", doc="""{project, slugs: [...] (at most 200),
       changes: {status?, priority?, owner?, sprint?, model?, size?,
       labels_add?, labels_remove?}} (``model`` / ``size`` "" clears): each task as ``POST /api/tasks/<project>/<slug>``
       (not all-or-nothing); ``{batch, updated: [task], refused: [{slug,
       error}]}``; its ``board_edit`` events share the ``batch`` id. Bad
       changes -> 400, unknown project -> 404""")
def batch_edit(req):
    body, conn = req.body, req.conn
    unknown = sorted(set(body) - {"project", "slugs", "changes"})
    if unknown:
        raise HTTPError(400, "unknown field(s): %s (allowed: project, "
                        "slugs, changes)" % ", ".join(unknown))
    project = body.get("project")
    if not isinstance(project, str) or not project:
        raise HTTPError(400, "project is required")
    if db.get_project(conn, project) is None:
        raise HTTPError(404, "unknown project %r" % project)
    slugs = _slugs(body.get("slugs"))
    changes = _changes(conn, project, body.get("changes"))
    batch = secrets.token_hex(6)
    updated, refused = [], []
    for slug in slugs:
        task = db.get_task(conn, project, slug)
        if task is None:
            refused.append({"slug": slug, "error": "no task %r in project %r"
                            % (slug, project)})
            continue
        edit = _body_for(task, changes)
        if not edit:  # labels only, and none of them change this task
            updated.append(task)
            continue
        try:
            updated.append(apply_edit(conn, project, slug, check_edit(edit),
                                      {"batch": batch}))
        except HTTPError as e:
            refused.append({"slug": slug, "error": e.message})
        except (KeyError, ValueError) as e:
            refused.append({"slug": slug, "error": cli._err_text(e)})
    return {"batch": batch, "updated": updated, "refused": refused}
