"""``/api/stats``: the ``pm stats --json`` payload.

The board asks again on every run, status or sprint event and every 30 s
(``static/runs.js``), mostly for numbers that haven't changed. Each server
keeps the last few payloads, keyed on the project's latest event id: every
write that changes a number logs an event of the project (ids only grow,
``AUTOINCREMENT``), so a payload is reused only while nothing has been
written since, and can never be stale.
"""

import collections
import threading
import types

from pmtool import cli, db, stats
from pmtool.routes import route
from pmtool.routes.core import require_project

# Payloads kept per server: one per (project, sprint selector) asked last.
CACHE_SIZE = 8

_LOCK = threading.Lock()


def _cache(server):
    with _LOCK:
        c = getattr(server, "_stats_cache", None)
        if c is None:
            c = server._stats_cache = collections.OrderedDict()
        return c


def latest_event(conn, project):
    """The id of the project's latest event (0 if none): one index
    lookup (idx_events_project)."""
    return conn.execute("SELECT MAX(id) FROM events WHERE project = ?",
                        (project,)).fetchone()[0] or 0


@route("GET", "stats", query="project=&sprint=", doc="""``stats.stats`` (as
       ``pm stats --json``); ``project`` is required, ``sprint`` defaults to
       the active sprint (else all), ``all`` = every sprint; unknown
       project/sprint -> 404""")
def project_stats(req):
    project = require_project(req.conn, req.query.get("project"), "stats")
    raw = req.query.get("sprint", "")
    # Same selector as ``pm stats --sprint``; blank means the default.
    sel = (cli._sprint_selector(types.SimpleNamespace(sprint=raw))
           if raw.strip() else None)
    cache, key = _cache(req.server), (project, sel)
    with db.read_tx(req.conn):  # the key and the payload: one snapshot
        mark = latest_event(req.conn, project)
        with _LOCK:
            hit = cache.get(key)
            if hit is not None and hit[0] == mark:
                cache.move_to_end(key)
                return hit[1]
        data = stats.stats(req.conn, project, sel)
    with _LOCK:
        cache[key] = (mark, data)
        cache.move_to_end(key)
        while len(cache) > CACHE_SIZE:
            cache.popitem(last=False)
    return data
