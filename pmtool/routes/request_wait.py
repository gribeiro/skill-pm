"""``/api/projects/<name>/pm-check``: when the PM session last read the
requests waiting on it and whether one is running
(:func:`pmtool.request_waiting.last_pm_check`, :func:`pm_session`). The
board's request wait lines (``static/request-wait.js``) poll it while one
shows, so "The PM last checked 2 min ago" stays current without
refetching every request."""

from pmtool import db, request_waiting
from pmtool.routes import HTTPError, route


@route("GET", "projects/<name>/pm-check", doc="""{project, pm_checked,
       pm_session}: when the PM session last read the waiting requests
       (an ISO time or null) and {state: running|quiet|gone, why,
       last_seen, host} from its heartbeat (null while hosts are off);
       404 unknown project""")
def get_pm_check(req):
    name = req.params["name"]
    if db.get_project(req.conn, name) is None:
        raise HTTPError(404, "unknown project %r" % name)
    return {"project": name,
            "pm_checked": request_waiting.last_pm_check(req.conn, name),
            "pm_session": request_waiting.pm_session(req.conn, name)}
