"""Local-only source management for Settings."""

import importlib
import re

from pmtool import hosts, lan_rules, skill_sources, skills
from pmtool.routes import HTTPError, route

NETWORK_REFUSAL = "Use the board on this computer to manage sources."


def _local(req):
    lan_rules.loopback_only(req, NETWORK_REFUSAL)
    markers = {marker.lower() for marker in (*hosts.SKILL_MARKERS, "PM_SOURCE_RUN")}
    if hosts.is_skill() or any(
            header.lower().replace("-", "_").removeprefix("x_") in markers
            for header in getattr(req, "headers", ())):
        raise HTTPError(403, "Use Settings to manage sources.")


def _call(req, operation, *args, status=200, **kwargs):
    try:
        return status, operation(req.conn, *args, **kwargs), {"Cache-Control": "no-store"}
    except skills.Invalid as err:
        raise HTTPError(400, str(err), field=err.field) from None
    except skills.Conflict as err:
        raise HTTPError(409, str(err)) from None
    except KeyError as err:
        raise HTTPError(404, err.args[0]) from None


@route("GET", "sources", guard=_local, doc="List local sources ({sources}).")
def list_sources(req):
    return _call(req, skill_sources.list_sources)


@route("POST", "sources", guard=_local,
       doc="Add a folder with {name,path,content} (201, {source}).")
def add_folder(req):
    if req.body.keys() != {"name", "path", "content"}:
        raise HTTPError(400, "Use name, path and content.", field="body")
    return _call(req, skill_sources.add_folder, req.body["name"], req.body["path"],
                 content=req.body["content"], status=201)


@route("GET", "sources/<name>", guard=_local, doc="Read source status and approval.")
def source_status(req):
    return _call(req, skill_sources.status, req.params["name"])


@route("GET", "sources/<name>/show", guard=_local, query="proposed=",
       doc="Read {protocol,checks,listing,digest,code} for a source.")
def show(req):
    proposed = req.query.get("proposed")
    if proposed not in (None, "1"):
        raise HTTPError(400, "Use proposed=1 to read the proposal.", field="proposed")
    return _call(req, skill_sources.show, req.params["name"], proposed=proposed == "1")


def _change(req, operation):
    if req.body:
        raise HTTPError(400, "Send an empty object.", field="body")
    return _call(req, operation, req.params["name"])


@route("POST", "sources/<name>/pause", guard=_local, doc="Pause a source and stop its open runs.")
def pause(req):
    return _change(req, skill_sources.pause)


@route("POST", "sources/<name>/resume", guard=_local, doc="Resume a source.")
def resume(req):
    return _change(req, skill_sources.resume)


@route("DELETE", "sources/<name>", guard=_local,
       doc="Remove a source and revoke its open runs ({source,stops_requested}).")
def remove(req):
    return _call(req, skill_sources.remove, req.params["name"])


@route("POST", "sources/<name>/approve", guard=_local,
       doc="Approve a reviewed proposal with {digest,acks}.")
def approve(req):
    if req.body.keys() != {"digest", "acks"}:
        raise HTTPError(400, "Use digest and acks.", field="body")
    digest, acks = req.body["digest"], req.body["acks"]
    if not isinstance(digest, str) or not re.fullmatch(r"(?:sha256:)?[0-9a-f]{12,64}", digest):
        raise HTTPError(400, "Use the digest from the proposal.", field="digest")
    if not isinstance(acks, list) or any(type(n) is not int or not 0 < n <= 65536 for n in acks):
        raise HTTPError(400, "Use the review flag numbers.", field="acks")
    if len(acks) != len(set(acks)):
        raise HTTPError(400, "Use distinct review flag numbers.", field="acks")
    try:
        approvals = importlib.import_module("pmtool.source_approve")
    except ModuleNotFoundError as error:
        if error.name != "pmtool.source_approve":
            raise
        raise HTTPError(409, "Source approval is not available yet.") from None
    return _call(req, approvals.approve, req.params["name"], digest, acks=acks,
                 approver="user")
