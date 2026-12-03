"""``POST /api/projects/<name>``: change a project's settings from the board
(the Settings page), with the checks of ``pm project set``.

The body holds any of ``db.PROJECT_FIELDS``; every value is checked before
anything is written, so a bad field changes nothing. The write is
``db.upsert_project`` (the same validation as the CLI) and its ``project``
event carries ``source: "local-board"``. A body that changes nothing writes
nothing and logs nothing. Turning ``auto_push`` on also resumes pushing
after a failed push, as ``pm project set --auto-push`` does. ``hidden``
(true: left out of the board's picker and All projects; display only) is
the user's: this route is a board write with the page token, and ``pm
project set --hidden`` refuses agents (pmtool/project_hidden.py). Errors carry
``field``: 400 bad value, 404 unknown project.
"""

from pmtool import db, text_mask
from pmtool.routes import HTTPError, route

TEXT_FIELDS = ("goal", "base", "test_cmd", "conventions")
INT_FIELDS = ("max_workers", "archive_after_days")
MAX_TEXT = 16 * 1024
SOURCE = "local-board"


def _out(row):
    d = dict(row)
    for k in db.BOOL_PROJECT_FIELDS:
        d[k] = bool(d.get(k))
    return d


def _check(conn, field, value):
    """``value`` cleaned the way the CLI would, or HTTPError with ``field``."""
    try:
        if field in TEXT_FIELDS:
            if not isinstance(value, str):
                raise ValueError("%s must be a string" % field)
            if len(value) > MAX_TEXT:
                raise ValueError("%s is longer than %d characters"
                                 % (field, MAX_TEXT))
            if field == "base" and not value.strip():
                raise ValueError("base branch must not be empty")
            return value.strip() if field == "base" else value
        if field in db.BOOL_PROJECT_FIELDS:
            if not isinstance(value, bool):
                raise ValueError("%s must be true or false" % field)
            return value
        if field == "max_workers":
            return db.check_max_workers(value)
        if field == "archive_after_days":
            return db.check_archive_after_days(value)
        if field == "worker_model":
            return db.check_worker_model(value, conn)
    except ValueError as e:
        raise HTTPError(400, str(e), field=field) from None
    raise HTTPError(400, "unknown field %s" % field, field=field)


@route("POST", "projects/<name>", doc="""{goal?, base?, test_cmd?,
       conventions?, prefers_pr?, auto_merge?, auto_push?, max_workers?,
       worker_model?, archive_after_days?, hidden?}: ``pm project set`` from the
       board (event source ``local-board``); the project, plus ``changed``
       (the fields that changed). 400 with ``field``, 404 unknown project""")
def set_project(req):
    conn, name, body = req.conn, req.params["name"], req.body
    before = db.get_project(conn, name)
    if before is None:
        raise HTTPError(404, "unknown project %r" % name)
    unknown = sorted(k for k in body if k not in db.PROJECT_FIELDS)
    if unknown:
        shown = [k for k in unknown if k.isidentifier() and len(k) <= 32]
        raise HTTPError(400, "unknown field(s): %s (allowed: %s)"
                        % (", ".join(shown) or "?",
                           ", ".join(db.PROJECT_FIELDS)),
                        field=shown[0] if len(shown) == 1 else None)
    if not body:
        raise HTTPError(400, "nothing to change: send one or more of %s"
                        % ", ".join(db.PROJECT_FIELDS))
    fields = {k: _check(conn, k, body[k]) for k in body}
    old = _out(before)
    changed = [k for k in fields if old.get(k) != fields[k]]
    out = old
    if changed:
        out = _out(db.upsert_project(conn, name, source=SOURCE,
                                     writer=text_mask.USER,
                                     **{k: fields[k] for k in changed}))
        # The knowledge base's setup page follows the brief's facts
        # (pmtool/kb_setup.py); never fails the settings write.
        from pmtool import kb_setup
        page = kb_setup.after_project_write(conn, name, changed=changed,
                                            host="board")
        if page:
            out["kb_setup"] = page
    if fields.get("auto_push"):
        paused = db.push_paused(conn, name)
        if paused is not None:
            db.log_event(conn, name, "push_resumed", None,
                         {"after_event": paused["id"], "source": SOURCE})
            out["push_resumed"] = True
    out["changed"] = changed
    return out
