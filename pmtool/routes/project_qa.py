"""``/api/projects/<name>/qa``: the QA-at-sprint-end option from the board
(Settings > Project), through the same code as ``pm project set --qa``.

``GET`` is :func:`pmtool.qa.settings`. ``PUT {"enabled": bool}`` is
:func:`pmtool.qa.configure`: turning QA on creates the QA squad when it is
missing or adopts the existing one, turning it off keeps the squad. Only the
switch is writable here; the squad's name and scope stay with
``pm project set --qa-squad/--qa-scope``. The write is for loopback clients
only (it can create a squad, which the PM then runs). 404 unknown project.
"""

from pmtool import db, qa
from pmtool.routes import HTTPError, route


def _loopback_only(req):
    # pmtool.lan_rules.LOOPBACK_ONLY; it looks model_api._loopback_client
    # up on the module each time, so tests can patch it.
    from pmtool import lan_rules
    lan_rules.loopback_only(req, "QA can only be turned on or off from this "
                                 "machine")


def _project(req):
    name = req.params["name"]
    if db.get_project(req.conn, name) is None:
        raise HTTPError(404, "unknown project %r" % name)
    return name


@route("GET", "projects/<name>/qa", doc="""``qa.settings``: {enabled,
       squad, scope, squad_exists}; 404 unknown project""")
def get_qa(req):
    return qa.settings(req.conn, _project(req))


@route("PUT", "projects/<name>/qa", guard=_loopback_only, doc="""{"enabled":
       bool}: ``pm project set --qa/--no-qa`` (``qa.configure``: on creates
       or adopts the QA squad); the GET payload plus ``created_squad``.
       Loopback clients only; 400 bad body, 404 unknown project""")
def set_qa(req):
    body = req.body
    unknown = sorted(k for k in body if k != "enabled")
    if unknown:
        shown = [k for k in unknown if k.isidentifier() and len(k) <= 32]
        raise HTTPError(400, "unknown field(s): %s (allowed: enabled)"
                        % (", ".join(shown) or "?"))
    if not isinstance(body.get("enabled"), bool):
        raise HTTPError(400, "enabled must be true or false", field="enabled")
    return qa.configure(req.conn, _project(req), enabled=body["enabled"])
