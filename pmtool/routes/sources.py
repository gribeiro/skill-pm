"""Local-only source management for Settings."""

from pmtool import hosts, lan_rules, skill_sources, skills, text_mask
from pmtool.routes import HTTPError, route

NETWORK_REFUSAL = "Use the board on this computer to manage sources."


def _local(req):
    lan_rules.loopback_only(req, NETWORK_REFUSAL)
    markers = {marker.lower() for marker in hosts.SKILL_MARKERS}
    if hosts.is_skill() or any(
            header.lower().replace("-", "_").removeprefix("x_") in markers
            for header in getattr(req, "headers", ())):
        raise HTTPError(403, skill_sources.HUMAN_ONLY)


def _id(req):
    return skills.decimal("id", req.params["id"])


def _call(req, operation, *args, status=200, **kwargs):
    try:
        return status, operation(req.conn, *args, **kwargs), {"Cache-Control": "no-store"}
    except skills.Invalid as err:
        raise HTTPError(400, str(err), field=err.field) from None
    except skills.Conflict as err:
        raise HTTPError(409, str(err)) from None
    except KeyError as err:
        raise HTTPError(404, err.args[0]) from None


@route("GET", "sources", guard=_local, doc="List local source connections ({sources}).")
def list_sources(req):
    return _call(req, skill_sources.list_sources)


@route("POST", "sources", guard=_local,
       doc="Connect a source with {kind,name,config} (201, {source}).")
def connect(req):
    return _call(req, skill_sources.connect, req.body, status=201, writer=text_mask.USER)


@route("POST", "sources/<id>/check", guard=_local,
       doc="Check source access with {} ({source}).")
def check(req):
    if req.body:
        raise HTTPError(400, "Send an empty object.", field="body")
    return _call(req, lambda conn: skill_sources.check(conn, _id(req)))


@route("DELETE", "sources/<id>", guard=_local,
       doc="Disconnect a source ({source,stops_requested,credential_removed}).")
def disconnect(req):
    return _call(req, lambda conn: skill_sources.disconnect(conn, _id(req)))
