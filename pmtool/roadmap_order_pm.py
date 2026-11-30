"""The PM follows a reordered roadmap (roadmap-reorder-pm; docs/roadmap.md,
section 16).

The user moves a planned goal (:func:`pmtool.roadmap_order.move`, only the
user may) and the sprints' run order follows. The PM is an agent session
that may be busy or asleep in ``pm request wait``: unless it is told, it
starts the sprint it had in mind and the user's reorder does nothing. So:

* :func:`state` says whether a change of the run order waits on the PM:
  the user's moves since the PM last acknowledged the order (``pm roadmap
  ack --order``), compared with the planned sprints' order the PM knew
  (``planned_before`` of the first such move). Read from the events, no
  column, one statement when nothing moved. A move among goals that have
  no sprint changes no sprint: no nudge. An undo that puts the order the
  PM knew back clears a nudge it has not seen. A second move before the
  acknowledgement is the same nudge, with the latest order; ``since``
  stays the first move's time. Nothing expires it.
* :func:`for_needs_pm` is needs_pm's ``roadmap_order`` kind (it wakes
  ``pm request wait`` and leads ``pm status``, ``pm next``, ``pm review``,
  ``pm merge``, ``pm run finish`` and ``pm orient``).
* :func:`ack` is ``pm roadmap ack --order [--note TEXT]`` (the PM only):
  one ``roadmap_item`` ``ack`` event with ``order: true``.
* :func:`check_start` is ``pm sprint start``'s refusal of a planned
  sprint that is not the next one when a roadmap goal's order is at stake
  (``--out-of-order`` starts it anyway, logged on the ``sprint_start``
  event); sprints no goal was planned into start in any order.

Standard library only.
"""

import json

from pmtool import db

KIND = "roadmap_order"
ACK_HINT = ('pm roadmap ack --order --note "<what you start next>"')
TODO = ("ack the new order now (%s), then start the sprints in that order "
        "(the next one: pm status)" % ACK_HINT)


def _load(raw):
    try:
        d = json.loads(raw or "{}")
    except ValueError:
        return {}
    return d if isinstance(d, dict) else {}


def _events(conn, project):
    """``(latest order ack or None, [the moves after it, oldest first]``
    that changed a sprint's place): one statement, read newest first and
    stopped at the acknowledgement."""
    cur = conn.execute(
        "SELECT id, ts, data FROM events WHERE project = ? AND kind ="
        " 'roadmap_item' AND (json_extract(data, '$.action') = 'move' OR"
        " (json_extract(data, '$.action') = 'ack' AND"
        " json_extract(data, '$.order') IS NOT NULL)) ORDER BY id DESC",
        (project,))
    ack, moves = None, []
    for eid, ts, raw in cur:
        d = _load(raw)
        if d.get("action") == "ack":
            ack = {"id": eid, "at": ts, "note": d.get("note") or "",
                   "next_sprint": d.get("next_sprint"),
                   "event": d.get("event")}
            break
        if d.get("sprints_after") and d.get("by", "you") == "you":
            moves.append((eid, ts, d))
    cur.close()
    moves.reverse()
    return ack, moves


def _same(a, b):
    """Do ``a`` and ``b`` (sprint names in order) put the names they share
    in the same order?"""
    common = set(a) & set(b)
    return [n for n in a if n in common] == [n for n in b if n in common]


def _when(ts):
    t = db._parse_now_ts(ts) if ts else None
    return "%d %s" % (t.day, t.strftime("%b")) if t else "earlier"


def state(conn, project):
    """``{state, pm_waiting, pm_ack, next_sprint, next_sprint_before,
    pairs, moved_at, event, moves, item}`` (docs/roadmap.md, section 16),
    or None when no move of the user ever changed the sprints' order.

    ``state``: ``waiting`` (the PM has not seen the new order),
    ``seen`` (it acknowledged it) or ``unchanged`` (moves it has not seen
    put back the order it knew: nothing to see)."""
    ack, moves = _events(conn, project)
    if not moves:
        if ack is None:
            return None
        return {"state": "seen", "pm_waiting": None,
                "pm_ack": {k: ack[k] for k in ("at", "note", "next_sprint")},
                "next_sprint": ack["next_sprint"], "next_sprint_before": None,
                "pairs": [], "moved_at": None, "event": ack["event"],
                "moves": 0, "item": None}
    sprints = db.list_sprints(conn, project)
    by_name = {s["name"]: s for s in sprints}
    run = [s["name"] for s in sprints]
    nxt = next((s["name"] for s in sprints if s["status"] == "planned"),
               None)
    base = moves[0][2].get("planned_before")
    base = [n for n in base if isinstance(n, str)] \
        if isinstance(base, list) else None
    since = None
    for _, ts, d in moves:
        after = d.get("planned_after")
        if base is not None and isinstance(after, list) and \
                _same(base, after):
            since = None   # an undo put back the order the PM knew
        elif since is None:
            since = ts
    last_id, last_ts, last = moves[-1]
    if base is not None:
        # The order now, every sprint the PM knew as planned, started or
        # not: starting the moved sprint without acknowledging it is not
        # seeing it.
        now = [n for n in run if n in base]
        unchanged = _same(base, now)
    else:  # a move logged before this feature: it waits, from the moves
        unchanged = False
    if not unchanged and since is None:
        since = last_ts
    pairs = []
    if base is not None and not unchanged:
        from pmtool import roadmap_order
        names = {n for n in base if n in by_name}
        pairs = [{k: p[k] for k in ("first", "then", "text", "note")}
                 for p in roadmap_order._pairs(
                     conn, project, [n for n in base if n in names],
                     [n for n in run if n in names], by_name)[0]]
    elif not unchanged:
        pairs = [{"first": None, "then": None, "text": t, "note": None}
                 for t in last.get("pairs") or () if isinstance(t, str)]
    out = {"state": "unchanged" if unchanged else "waiting",
           "pm_waiting": None if unchanged else {"since": since},
           "pm_ack": None, "next_sprint": nxt,
           "next_sprint_before": base[0] if base else None,
           "pairs": pairs, "moved_at": last_ts, "event": last_id,
           "moves": len(moves),
           "item": {"id": last.get("item"), "title": last.get("title")}}
    return out


def text(entry, user=True):
    """One line for an agent or the user: what changed and what is next.
    Sprint names are the user's and the product owner's words: quoted for
    an agent reader (:func:`pmtool.ref_fence.ident`)."""
    from pmtool import ref_fence
    i = lambda n: ref_fence.ident(n, user=user)  # noqa: E731
    since = (entry.get("pm_waiting") or {}).get("since")
    head = "the user changed the roadmap's order%s" % (
        " (%s)" % since if since else "")
    nxt, was = entry.get("next_sprint"), entry.get("next_sprint_before")
    if nxt and was and nxt != was:
        head += ": %s is next now, not %s" % (i(nxt), i(was))
    elif nxt:
        head += ": %s is next" % i(nxt)
    pairs = [("%s runs before %s" % (i(p["first"]), i(p["then"]))
              if p.get("first") else ref_fence.quote(p.get("text"),
                                                     user=user))
             for p in entry.get("pairs") or ()][:6]
    if pairs:
        more = len(entry["pairs"]) - len(pairs)
        head += " (%s%s)" % ("; ".join(pairs),
                             "; %d more" % more if more > 0 else "")
    return head


def for_needs_pm(conn, project):
    """needs_pm's ``roadmap_order`` kind: ``[entry]`` while a change of the
    run order waits on the PM, else ``[]``. ``text``: :func:`text` for the
    user (an old pm, which has no words for this kind, shows it quoted)."""
    s = state(conn, project)
    if not s or s["state"] != "waiting":
        return []
    keys = ("pm_waiting", "next_sprint", "next_sprint_before", "pairs",
            "moved_at", "event", "moves", "item")
    entry = {k: s[k] for k in keys}
    entry["since"] = s["pm_waiting"]["since"]
    entry["text"] = text(s, user=True)
    return [entry]


@db.atomic
def ack(conn, project, note="", by="pm"):
    """The PM saw the new run order (``pm roadmap ack --order``): one
    ``roadmap_item`` ``ack`` event with ``order: true``, ``note`` (masked
    agent text, at most :data:`pmtool.roadmap.NOTE_MAX`; what it starts
    next), ``next_sprint`` and the move's ``event``. Nothing waiting and
    no note: nothing is written. Returns :func:`state` and whether it
    wrote."""
    from pmtool import roadmap as rm, text_mask
    from pmtool.storage import clean_body, require_project
    rm._by(by, "ack")
    require_project(conn, project)
    note = text_mask.prepare(conn, text_mask.AGENT, clean_body(
        "note", note or "", rm.NOTE_MAX, allow_empty=True))
    note = " ".join(note.split())
    s = state(conn, project)
    if s is None or (s["state"] != "waiting" and not note) or (
            s["state"] == "seen" and s["pm_ack"]["note"] == note):
        return s, False
    if s["item"] is None:   # only an acknowledgement so far: keep its goal
        row = conn.execute(
            "SELECT json_extract(data, '$.item'), json_extract(data,"
            " '$.title') FROM events WHERE id = (SELECT MAX(id) FROM events"
            " WHERE project = ? AND kind = 'roadmap_item' AND"
            " json_extract(data, '$.order') IS NOT NULL)",
            (project,)).fetchone()
        s["item"] = {"id": row[0], "title": row[1]}
    try:
        item = rm.get_item(conn, project, s["item"]["id"])
    except (KeyError, ValueError, TypeError):
        item = {"id": s["item"]["id"], "title": s["item"]["title"] or "",
                "state": None}
    extra = {"order": True, "next_sprint": s["next_sprint"],
             "event": s["event"]}
    if note:
        extra["note"] = note
    rm._ensure(conn, project, db.now())
    rm._log_item(conn, project, "ack", item, by, extra)
    return state(conn, project), True


def fmt_ack(s, wrote):
    if not wrote:
        if s is None:
            return ("the roadmap's order hasn't changed since you started: "
                    "nothing to acknowledge")
        return "no change of the roadmap's order waits on you"
    nxt = s.get("next_sprint")
    return ("acknowledged the roadmap's new order: no longer waiting on the "
            "PM%s" % (
                "; start the sprints in this order (next: %s)" % nxt
                if nxt else ""))


# ---------------------------------------------------------------- start

def _moved(conn, project, name):
    """``(when, ahead)`` of the user's latest move that changed ``name``'s
    place (``ahead``: it moved up), or None."""
    for eid, ts, raw in conn.execute(
            "SELECT id, ts, data FROM events WHERE project = ? AND kind ="
            " 'roadmap_item' AND json_extract(data, '$.action') = 'move'"
            " ORDER BY id DESC LIMIT 50", (project,)):
        d = _load(raw)
        after = d.get("sprints_after") or {}
        if isinstance(after, dict) and name in after:
            before = (d.get("sprints_before") or {}).get(name)
            try:
                ahead = int(after[name]) < int(before)
            except (TypeError, ValueError):
                ahead = False
            return ts, ahead
    return None


def _goal_at_stake(conn, project, name):
    """Would starting ``name`` now break the roadmap's order? True when
    ``name``, or a planned sprint that runs before it, is planned from a
    roadmap goal. The order the rule protects is the goals' order, which
    only the user sets; sprints that no goal was planned into (every
    sprint of a project with no roadmap) run in the order they were added,
    which nobody chose and nothing can change but starting one: the PM
    starts them in the order it needs, as before section 16."""
    ahead = []
    for s in db.list_sprints(conn, project):
        if s["status"] == "planned":
            ahead.append(s["name"])
        if s["name"] == name:
            break
    if not ahead:
        return False
    return conn.execute(
        "SELECT 1 FROM roadmap_items WHERE project = ? AND state = 'planned'"
        " AND sprint IN (%s) LIMIT 1" % ",".join("?" * len(ahead)),
        [project] + ahead).fetchone() is not None


def check_start(conn, project, name, out_of_order=False, user=None):
    """``pm sprint start NAME``: refuse (ValueError, one sentence) a
    planned sprint that is not :func:`pmtool.db.next_planned_sprint`,
    unless ``out_of_order``, when a roadmap goal's order is at stake
    (:func:`_goal_at_stake`: the sprint, or one that runs before it, was
    planned from a goal). Returns the ``sprint_start`` event's extra
    data (``{out_of_order: true, next_was: NAME}`` for an override) or
    None. Anything else (an unknown, active or closed sprint, another one
    active) is left to :func:`pmtool.db.start_sprint`'s own checks."""
    s = db.get_sprint(conn, project, name)
    if s is None or s["status"] != "planned" or \
            db.active_sprint(conn, project) is not None:
        return None
    nxt = db.next_planned_sprint(conn, project)
    if nxt is None or nxt["name"] == s["name"]:
        return None
    if out_of_order:
        return {"out_of_order": True, "next_was": nxt["name"]}
    if not _goal_at_stake(conn, project, s["name"]):
        return None   # no goal's order to keep: it starts, as before
    from pmtool import ref_fence
    i = lambda n: ref_fence.ident(n, user=user)  # noqa: E731
    moved = _moved(conn, project, nxt["name"])
    if moved is None:
        why = "in the run order (pm sprint list)"
    else:
        why = "in the roadmap's order (the user %s on %s)" % (
            "moved it ahead" if moved[1] else "changed the order",
            _when(moved[0]))
    raise ValueError(
        "%s is next %s: start it, or pass --out-of-order to start %s first"
        % (i(nxt["name"]), why, i(s["name"])))
