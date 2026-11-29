"""``/api/squads/<project>/<name>/delivery``: whether what you wrote to a
squad has reached its lead, for the thread on the board
(``pmtool/static/squad-thread*.js``; docs/squad-messages.md, "Delivery on
the board"). Read only, never marks anything read.

- ``read_at``: when each reader (``you``, ``pm``, ``lead``) last read the
  thread (``squad_reads.updated``: every read refreshes it, even with
  nothing new), or null if it never did. ``reads`` are the marks, as in
  the thread.
- ``lead``: ``{state, alive, status}``, the lead's process as the Squads
  view sees it (:func:`pmtool.squads.lead_check`, cached like the board's
  squad rows): ``running`` (alive), ``stopped`` (it ran before and isn't
  running now) or ``idle`` (never started). The thread's own ``lead``
  field, when the lead's side gives one, wins on the board.
"""

from pmtool import db, squad_messages as sm, squads
from pmtool.routes import HTTPError, route


def delivery(conn, project, name):
    """``{project, squad, reads, read_at, lead}`` for squad ``name``."""
    with db.read_tx(conn):
        sq = sm.get(conn, project, name)
        marks = sm.reads(conn, sq["id"])
        at = {r: None for r in sm.READERS}
        for r in conn.execute("SELECT reader, updated FROM squad_reads"
                              " WHERE squad_id = ?", (sq["id"],)):
            at[r["reader"]] = r["updated"]
    alive, _known = squads.lead_check(sq, ttl=squads.LIVENESS_TTL)
    state = ("running" if alive
             else "stopped" if sq.get("lead_session") or sq.get("lead_pid")
             else "idle")
    return {"project": project, "squad": sq["name"], "reads": marks,
            "read_at": at, "lead": {"state": state, "alive": bool(alive),
                                    "status": sq.get("status")}}


@route("GET", "squads/<project>/<name>/delivery", doc="""whether your
       messages reached the squad's lead: ``{project, squad, reads,
       read_at: {you, pm, lead} (when each last read the thread, or null),
       lead: {state: running|stopped|idle, alive, status}}``; never marks
       anything read""")
def get_delivery(req):
    p, name = req.params["project"], req.params["name"]
    if db.get_project(req.conn, p) is None:
        raise HTTPError(404, "unknown project %r" % p)
    try:
        return delivery(req.conn, p, name)
    except KeyError as e:
        raise HTTPError(404, e.args[0]) from None
