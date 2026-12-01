"""``/api/inbox``: the inbox (``pmtool.inbox_feed``; state in
``pmtool.inbox``).

``GET /api/inbox?project=`` lists the items; the writes take the project in
the body and have the server's standard write guards (Origin, JSON body).
Items are read or snoozed by their ``key``; an unknown key is a 404.
"""

from pmtool import inbox as store, inbox_feed
from pmtool.routes import HTTPError, route
from pmtool.routes.core import int_param, require_project


def _fields(req, allowed):
    unknown = sorted(set(req.body) - set(allowed))
    if unknown:
        raise HTTPError(400, "unknown field(s): %s (allowed: %s)"
                        % (", ".join(unknown), ", ".join(allowed)))
    return require_project(req.conn, req.body.get("project"), "the inbox")


def _flag(value, name):
    if value in ("", None, "0", "false"):
        return False
    if value in ("1", "true"):
        return True
    raise HTTPError(400, "%s must be 1 or 0" % name)


def _key(req):
    key = req.body.get("key")
    try:
        return store.check_item_key(key)
    except ValueError as e:
        raise HTTPError(400, str(e), field="key") from None


@route("GET", "inbox", query="project=&unread=&limit=&before=&snoozed=",
       doc="""the inbox in sections (waiting, problems, results; newest
       first in each): {sections: [{id, title, count, unread, items}],
       summary: {total, days, counts, text, title}, waiting (the badge),
       readable (unread, not waiting on you: what mark all read reads),
       items: [{key, section, kind, task, title, summary, time, since,
       event_id, needs_you, unread, new, read_at, snoozed, snoozed_until,
       count, events, members?, new_count?}], unread, needs_you, new,
       snoozed, last_seen, last_event_id, latest_event_id, more};
       ``unread=1`` only unread items, ``before`` an item's event id (the
       items after it), ``snoozed=1`` the snoozed ones""")
def get_inbox(req):
    project = require_project(req.conn, req.query.get("project"), "the inbox")
    limit = int_param(req.query, "limit", inbox_feed.DEFAULT_LIMIT, 1)
    before = req.query.get("before")
    if before is not None and before != "":
        if not before.isdigit():
            raise HTTPError(400, "before must be an event id")
        before = int(before)
    else:
        before = None
    return inbox_feed.inbox(
        req.conn, project, unread=_flag(req.query.get("unread"), "unread"),
        limit=min(limit, inbox_feed.MAX_LIMIT), before=before,
        snoozed=_flag(req.query.get("snoozed"), "snoozed"))


@route("POST", "inbox/read", doc="""{project, key | all: true, read?
       (default true)}: mark one item (or every visible one outside
       Waiting on you) read or unread; {read, keys}""")
def post_read(req):
    project = _fields(req, ("project", "key", "all", "read"))
    read = req.body.get("read", True)
    if not isinstance(read, bool):
        raise HTTPError(400, "read must be true or false", field="read")
    if req.body.get("all") is True:
        if "key" in req.body:
            raise HTTPError(400, "pass key or all, not both")
        return {"read": read,
                "keys": inbox_feed.read_all(req.conn, project, read)}
    key = _key(req)
    inbox_feed.set_read(req.conn, project, key, read)
    return {"read": read, "keys": [key]}


@route("POST", "inbox/snooze", doc="""{project, key, until (UTC time) |
       until_change: true | until: null}: snooze an item until a time or
       until its task gets a new event, or un-snooze it; the item's stored
       state""")
def post_snooze(req):
    project = _fields(req, ("project", "key", "until", "until_change"))
    key = _key(req)
    change = req.body.get("until_change", False)
    if not isinstance(change, bool):
        raise HTTPError(400, "until_change must be true or false")
    until = req.body.get("until")
    if change and until is not None:
        raise HTTPError(400, "pass until or until_change, not both")
    if not change and "until" not in req.body:
        raise HTTPError(400, "pass until (a UTC time, or null to "
                        "un-snooze) or until_change: true", field="until")
    state = inbox_feed.snooze(req.conn, project, key, until=until,
                              until_change=change)
    return {"key": key, "state": state}


@route("POST", "inbox/seen", doc="""{project, event_id?}: the inbox was
       seen up to this event (default: the newest); {last_seen,
       last_event_id}""")
def post_seen(req):
    project = _fields(req, ("project", "event_id"))
    eid = req.body.get("event_id")
    return store.set_last_seen(req.conn, project, eid)
