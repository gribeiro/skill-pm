"""``/api/projects/<name>/hosts``: the connected host sessions and the PM
role for the board's Settings > Project (``pmtool/hosts.py``,
``docs/hosts.md``).

``GET`` is :func:`pmtool.hosts.status` (as ``pm pm status --json``, minus
``you``: the board is the user) plus ``choices``. ``PUT {"preferred":
KIND|"any"}`` sets the preferred PM (``pm pm set --preferred``); it is the
user's choice, so loopback clients only. 404 unknown project.
"""

from pmtool import db, hosts
from pmtool.routes import HTTPError, route


def _loopback_only(req):
    from pmtool import lan_rules  # its LOOPBACK_ONLY list
    lan_rules.loopback_only(req, "the preferred PM can only be changed from "
                                 "this machine")


def _project(req):
    name = req.params["name"]
    if db.get_project(req.conn, name) is None:
        raise HTTPError(404, "unknown project %r" % name)
    return name


def _payload(conn, project):
    st = hosts.status(conn, project, actor={"role": "user", "host": None,
                                            "session": None})
    st.pop("you", None)
    st["active"] = hosts.active()
    st["choices"] = [{"value": k, "label": hosts.LABELS[k]}
                     for k in hosts.PREFERRED]
    for s in st["connected"]:
        s["label"] = hosts.label(s["host"], s["session"])
        s["last_seen_ago"] = hosts.ago(s["last_seen"])
    return st


@route("GET", "projects/<name>/hosts", doc="""``pm pm status --json``:
       {project, preferred, connected_minutes, pm_stale_minutes, pm, stale,
       connected, active, choices}; 404 unknown project""")
def get_hosts(req):
    return _payload(req.conn, _project(req))


@route("PUT", "projects/<name>/hosts", guard=_loopback_only,
       doc="""{"preferred": "any"|"claude-code"|"codex"|"antigravity"}:
       ``pm pm set --preferred``; the GET payload. Loopback clients only;
       400 bad body, 404 unknown project""")
def set_hosts(req):
    body = req.body
    unknown = sorted(k for k in body if k != "preferred")
    if unknown:
        shown = [k for k in unknown if k.isidentifier() and len(k) <= 32]
        raise HTTPError(400, "unknown field(s): %s (allowed: preferred)"
                        % (", ".join(shown) or "?"))
    if body.get("preferred") not in hosts.PREFERRED:
        raise HTTPError(400, "preferred must be one of: %s"
                        % ", ".join(hosts.PREFERRED), field="preferred")
    project = _project(req)
    hosts.set_settings(req.conn, project, preferred=body["preferred"])
    return _payload(req.conn, project)
