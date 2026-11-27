"""Sprint updates (table ``sprint_updates``, migration v7).

A short status post on a sprint: ``health`` (``on-track``, ``at-risk``,
``off-track``), a ``body`` (0..16 KiB of text), an ``author`` (``you``,
``pm``, ``worker``) and ``created``. Rows reference the sprint by
``(project, sprint name)`` and follow a sprint rename or delete.

Events: ``sprint_update`` ``{update, sprint, health, author, preview}``
and ``sprint_update_delete`` ``{update, sprint}``. Standard library only.
"""

from pmtool import db, text_mask
from pmtool.storage import (MAX_BODY, check_choice, check_id, clean_body,
                            preview, require_project)

HEALTHS = ("on-track", "at-risk", "off-track")
AUTHORS = db.OWNERS  # ("pm", "worker", "you")


def add_sprint_update(conn, project, sprint, health, body="", author="pm",
                      writer=None):
    """Post an update on ``sprint`` (a name; KeyError if unknown, closed
    sprints allowed) and return it as ``{id, project, sprint, health, body,
    author, created}``. ValueError for a bad health/author or body.
    ``writer``: who wrote the body (:mod:`pmtool.text_mask`; None: an
    agent, masked)."""
    check_choice("health", health, HEALTHS)
    check_choice("author", author, AUTHORS)
    body = text_mask.prepare(conn, writer, clean_body(
        "update body", body or "", MAX_BODY, allow_empty=True))
    require_project(conn, project)
    s = db._require_sprint(conn, project, sprint)
    ts = db.now()
    with conn:
        cur = conn.execute(
            "INSERT INTO sprint_updates (project, sprint, health, body,"
            " author, created) VALUES (?, ?, ?, ?, ?, ?)",
            (project, s["name"], health, body, author, ts))
        uid = cur.lastrowid
        db._log(conn, project, "sprint_update", None,
                {"update": uid, "sprint": s["name"], "health": health,
                 "author": author, "preview": preview(body)})
    return get_sprint_update(conn, project, uid)


def get_sprint_update(conn, project, update_id):
    """One update of ``project`` by id, or KeyError."""
    update_id = check_id("update id", update_id)
    row = conn.execute("SELECT * FROM sprint_updates WHERE id = ?"
                       " AND project = ?", (update_id, project)).fetchone()
    if row is None:
        raise KeyError("no sprint update %r in project %r"
                       % (update_id, project))
    return dict(row)


def list_sprint_updates(conn, project, sprint=None):
    """Updates of ``project`` (only ``sprint``'s if given), newest first."""
    require_project(conn, project)
    if sprint is None:
        rows = conn.execute("SELECT * FROM sprint_updates WHERE project = ?"
                            " ORDER BY id DESC", (project,)).fetchall()
    else:
        s = db._require_sprint(conn, project, sprint)
        rows = conn.execute("SELECT * FROM sprint_updates WHERE project = ?"
                            " AND sprint = ? ORDER BY id DESC",
                            (project, s["name"])).fetchall()
    return [dict(r) for r in rows]


def latest_sprint_update(conn, project, sprint):
    """The newest update of ``sprint``, or None if it has none."""
    rows = list_sprint_updates(conn, project, sprint)
    return rows[0] if rows else None


def delete_sprint_update(conn, project, update_id):
    """Delete one update; returns it. KeyError if missing."""
    current = get_sprint_update(conn, project, update_id)
    with conn:
        conn.execute("DELETE FROM sprint_updates WHERE id = ?",
                     (current["id"],))
        db._log(conn, project, "sprint_update_delete", None,
                {"update": current["id"], "sprint": current["sprint"]})
    return current
