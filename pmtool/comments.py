"""Task comments (table ``comments``, migration v7).

A comment belongs to one task (``task_id``, deleted with the task by
``pm task drop``), has an ``author`` (``you``, ``pm`` or ``worker``), a
``body`` of 1..16 KiB of text, ``created`` and ``edited`` (NULL until the
first edit). Comment ids are global integers; every function also takes
the project so a request can't reach another project's comments.

Events (logged on the task): ``comment_add`` ``{comment, author,
preview}``, ``comment_edit`` ``{comment, preview}``, ``comment_delete``
``{comment, author}``. Standard library only.
"""

from pmtool import db  # text_mask: where a comment is written
from pmtool.storage import (MAX_BODY, check_choice, check_id, clean_body,
                            preview, require_project, require_task)

AUTHORS = db.OWNERS  # ("pm", "worker", "you")


def _dict(row, slug):
    d = dict(row)
    d["slug"] = slug
    return d


def _slug_of(project, task_id):
    prefix = db.task_id(project, "")
    return task_id[len(prefix):] if task_id.startswith(prefix) else task_id


def add_comment(conn, project, slug, body, author="you", via=None,
                writer=None):
    """Add a comment to task ``slug``; returns it as a dict ``{id, task_id,
    slug, author, body, created, edited}``. KeyError for an unknown
    project/task; ValueError for a bad author or an empty/oversized body.
    ``via``: the event kind logged with it that tells the same step
    (``"triage_duplicate"``), recorded in the ``comment_add`` event so the
    Activity feed shows one row for the two. ``writer``: who wrote the
    body (:mod:`pmtool.text_mask`; None: an agent, masked)."""
    from pmtool import text_mask
    check_choice("author", author, AUTHORS)
    body = text_mask.prepare(conn, writer,
                             clean_body("comment body", body, MAX_BODY))
    t = require_task(conn, project, slug)
    ts = db.now()
    with conn:
        cur = conn.execute(
            "INSERT INTO comments (task_id, author, body, created)"
            " VALUES (?, ?, ?, ?)", (t["id"], author, body, ts))
        cid = cur.lastrowid
        data = {"comment": cid, "author": author, "preview": preview(body)}
        if via:
            data["via"] = via
        db._log(conn, project, "comment_add", t["id"], data)
    return get_comment(conn, project, cid)


def get_comment(conn, project, comment_id):
    """One comment of ``project`` by id, or KeyError."""
    comment_id = check_id("comment id", comment_id)
    row = conn.execute(
        "SELECT c.* FROM comments c JOIN tasks t ON t.id = c.task_id"
        " WHERE c.id = ? AND t.project = ?",
        (comment_id, project)).fetchone()
    if row is None:
        raise KeyError("no comment %r in project %r" % (comment_id, project))
    return _dict(row, _slug_of(project, row["task_id"]))


def list_comments(conn, project, slug):
    """The comments of task ``slug``, oldest first. KeyError for an unknown
    project/task."""
    t = require_task(conn, project, slug)
    rows = conn.execute("SELECT * FROM comments WHERE task_id = ?"
                        " ORDER BY id", (t["id"],)).fetchall()
    return [_dict(r, t["slug"]) for r in rows]


def comment_counts(conn, project):
    """``{slug: number of comments}`` for the tasks of ``project`` that have
    any (for card badges)."""
    require_project(conn, project)
    rows = conn.execute(
        "SELECT t.slug, COUNT(*) FROM comments c JOIN tasks t"
        " ON t.id = c.task_id WHERE t.project = ? GROUP BY t.slug",
        (project,)).fetchall()
    return {r[0]: r[1] for r in rows}


def edit_comment(conn, project, comment_id, body, writer=None):
    """Replace a comment's body and set ``edited``; returns the comment.
    Unchanged text is a no-op (no event). ``writer``: as
    :func:`add_comment`."""
    from pmtool import text_mask
    current = get_comment(conn, project, comment_id)
    body = text_mask.prepare(conn, writer,
                             clean_body("comment body", body, MAX_BODY))
    if body == current["body"]:
        return current
    with conn:
        conn.execute("UPDATE comments SET body = ?, edited = ? WHERE id = ?",
                     (body, db.now(), current["id"]))
        db._log(conn, project, "comment_edit", current["task_id"],
                {"comment": current["id"], "author": current["author"],
                 "preview": preview(body)})
    return get_comment(conn, project, current["id"])


def delete_comment(conn, project, comment_id):
    """Delete a comment; returns the deleted comment. KeyError if missing."""
    current = get_comment(conn, project, comment_id)
    with conn:
        conn.execute("DELETE FROM comments WHERE id = ?", (current["id"],))
        db._log(conn, project, "comment_delete", current["task_id"],
                {"comment": current["id"], "author": current["author"]})
    return current


def project_comments(conn, project, author=None, since_event=None,
                     since_time=None):
    """The comments of every task of ``project``, oldest first, each with
    ``event_id`` (its ``comment_add`` event, or None). ``author`` keeps one
    author; ``since_event`` keeps comments added by an event with id >
    N; ``since_time`` keeps those created after a UTC timestamp."""
    require_project(conn, project)
    if author is not None:
        check_choice("author", author, AUTHORS)
    where, args = ["t.project = ?"], [project]
    if author is not None:
        where.append("c.author = ?")
        args.append(author)
    if since_event is not None:
        where.append("e.id > ?")
        args.append(int(since_event))
    if since_time is not None:
        where.append("c.created > ?")
        args.append(since_time)
    rows = conn.execute(
        "SELECT c.*, t.slug AS slug, e.id AS event_id FROM comments c"
        " JOIN tasks t ON t.id = c.task_id"
        " LEFT JOIN events e ON e.kind = 'comment_add'"
        " AND e.task_id = c.task_id"
        " AND json_extract(e.data, '$.comment') = c.id"
        " WHERE " + " AND ".join(where) + " ORDER BY c.id", args).fetchall()
    return [dict(r) for r in rows]


def add_counts(conn, tasks):
    """Set ``comment_count`` on each task dict of ``tasks`` (in place), with
    one ``comment_counts`` query per project; returns ``tasks``."""
    counts = {}
    for t in tasks:
        p = t.get("project")
        if p not in counts:
            try:
                counts[p] = comment_counts(conn, p)
            except KeyError:
                counts[p] = {}
        t["comment_count"] = counts[p].get(t.get("slug"), 0)
    return tasks
