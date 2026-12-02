"""One order for the roadmap's goals and the sprints' run order
(roadmap-reorder-store; docs/roadmap.md, section 15).

Both orders are stored: ``roadmap_items.position`` (the goals) and
``sprints.position`` (the run order, which every reader of "the next
sprint" already follows: :func:`pmtool.db.list_sprints`,
:func:`pmtool.db.next_planned_sprint`). No migration. :func:`sync` makes
them one order inside the caller's write, and every write that can make
them disagree calls it: a move (:func:`move`, its :func:`undo`), ``pm
roadmap planned``, ``unplan`` (a sprint deleted), and ``db.add_sprint``,
``start_sprint`` and ``close_sprint``. The rule, :func:`plan`:

1. Sprints that started (active or closed) run before every planned one,
   in the order they had. A sprint started out of order moves up to run
   right after the ones that started before it.
2. Planned sprints that have a goal run in the goals' roadmap order. A
   planned sprint with no goal (the PM's own, a QA sprint) keeps its slot:
   its rank among the planned sprints stays the same, and the goal sprints
   are refilled around it.
3. Goals planned as a sprint that started are put in that sprint's order,
   ahead of the goals whose sprint has not started; goals of one sprint
   are next to each other. Proposed and approved goals keep their places.

:func:`check` is the invariant the tests run after every kind of write.
Standard library only.
"""

import json
import re

from pmtool import db, roadmap as rm
from pmtool.storage import require_project

STARTED = ("active", "closed")
NO_DEP = "no dependency recorded between them"


# ---------------------------------------------------------------- reads

def _snapshot(conn, project):
    """(goals not removed, in roadmap order; sprints, in run order). A
    database migrated only part way (a migration test) has no goals."""
    has = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND"
                       " name = 'roadmap_items'").fetchone()
    items = [] if has is None else [dict(r) for r in conn.execute(
        "SELECT id, position, title, state, sprint FROM roadmap_items WHERE"
        " project = ? AND state <> 'removed' ORDER BY position, id",
        (project,)).fetchall()]
    sprints = [{k: s[k] for k in ("id", "name", "status", "position",
                                  "goal")}
               for s in db.list_sprints(conn, project)]
    return items, sprints


def _has_sprint(it, by_name):
    return it["state"] == "planned" and it["sprint"] in by_name


def _open(it, by_name):
    """The goal's sprint if it is planned and has not started, else None."""
    if _has_sprint(it, by_name) and \
            by_name[it["sprint"]]["status"] not in STARTED:
        return it["sprint"]
    return None


def _frozen(it, by_name):
    return _has_sprint(it, by_name) and \
        by_name[it["sprint"]]["status"] in STARTED


def plan(items, sprints):
    """The one order (module docstring): ``(goal ids in order, sprint
    names in run order, {sprint name: position})`` for goals ``items`` (in
    roadmap order) and ``sprints`` (in run order). Pure: writes nothing."""
    by_name = {s["name"]: s for s in sprints}
    started = [s for s in sprints if s["status"] in STARTED]
    planned = [s for s in sprints if s["status"] not in STARTED]
    pos = [s["position"] for s in sprints]
    if len(set(pos)) == len(pos) and not (
            started and planned and max(s["position"] for s in started)
            > min(s["position"] for s in planned)):
        positions = {s["name"]: s["position"] for s in sprints}
    else:  # rule 1 (and positions made distinct)
        positions = {s["name"]: i for i, s in enumerate(started + planned,
                                                         1)}
    # Rule 2: the goal sprints' slots, refilled in the goals' order.
    goal_sprints = []
    for it in items:
        name = _open(it, by_name)
        if name and name not in goal_sprints:
            goal_sprints.append(name)
    slots = [i for i, s in enumerate(planned) if s["name"] in goal_sprints]
    new_planned = list(planned)
    for k, i in enumerate(slots):
        new_planned[i] = by_name[goal_sprints[k]]
    for s, p in zip(new_planned, sorted(positions[s["name"]]
                                        for s in planned)):
        positions[s["name"]] = p
    run = started + new_planned
    idx = {s["name"]: i for i, s in enumerate(run)}
    # Rule 3: the planned goals' slots, refilled in their sprints' order.
    has = [i for i, it in enumerate(items) if _has_sprint(it, by_name)]
    ordered = sorted((items[i] for i in has), key=lambda it: idx[it["sprint"]])
    out = list(items)
    for i, it in zip(has, ordered):
        out[i] = it
    return [it["id"] for it in out], [s["name"] for s in run], positions


def check(conn, project):
    """The invariant, as a list of plain problems ([] when it holds):
    the planned goals' sprints run in the goals' order, every sprint that
    started runs before every planned one, positions are distinct, and the
    stored orders are :func:`plan`'s (nothing it would still change)."""
    items, sprints = _snapshot(conn, project)
    by_name = {s["name"]: s for s in sprints}
    idx = {s["name"]: i for i, s in enumerate(sprints)}
    out = []
    seq = [(it["id"], idx[it["sprint"]]) for it in items
           if _has_sprint(it, by_name)]
    for (a, x), (b, y) in zip(seq, seq[1:]):
        if x > y:
            out.append("goal #%d comes before goal #%d, but its sprint runs "
                       "after" % (a, b))
    seen_planned = False
    for s in sprints:
        if s["status"] not in STARTED:
            seen_planned = True
        elif seen_planned:
            out.append("%s started but runs after a planned sprint"
                       % s["name"])
    pos = [s["position"] for s in sprints]
    if len(set(pos)) != len(pos):
        out.append("two sprints share a position")
    ids, run, _ = plan(items, sprints)
    if ids != [it["id"] for it in items] or run != [s["name"]
                                                    for s in sprints]:
        out.append("the stored order isn't the one order")
    return out


def fingerprint(items, sprints):
    """A short hash of the order: the goals (and planned goals' sprints)
    in order, the sprints with status and position. Undo compares it."""
    raw = json.dumps([[[it["id"], it["sprint"] if it["state"] == "planned"
                        else None] for it in items],
                      [[s["name"], s["status"], s["position"]]
                       for s in sprints]])
    import hashlib  # here: loading OpenSSL costs every `pm status` ~5 ms
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------- writes

def _write(conn, project, items, sprints, ids, positions):
    """Store goal order ``ids`` and sprint ``positions``; True if any
    changed."""
    old = {it["id"]: it["position"] for it in items}
    goals = [(i, iid) for i, iid in enumerate(ids, 1) if old.get(iid) != i]
    moved = [s for s in sprints if positions[s["name"]] != s["position"]]
    if not goals and not moved:
        return False  # no clock read, no write
    ts = db.now()
    for i, iid in goals:
        conn.execute("UPDATE roadmap_items SET position = ?, updated = ?"
                     " WHERE id = ?", (i, ts, iid))
    if goals:
        rm._ensure(conn, project, ts)
    for s in moved:
        conn.execute("UPDATE sprints SET position = ?, updated = ? WHERE"
                     " id = ?", (positions[s["name"]], ts, s["id"]))
    return True


@db.atomic
def sync(conn, project):
    """Make the stored orders :func:`plan`'s one order (no event: the
    write that called it logs its own). True if anything moved."""
    items, sprints = _snapshot(conn, project)
    if not sprints:
        return False
    ids, _, positions = plan(items, sprints)
    return _write(conn, project, items, sprints, ids, positions)


def _deps(conn, project):
    """``{sprint name: [(task slug, depends-on slug, its sprint)]}``: each
    task's dependencies on tasks in another sprint."""
    tasks = db.list_tasks(conn, project)
    where = {t["slug"]: t["sprint"] for t in tasks}
    out = {}
    for t in tasks:
        for d in t.get("depends_on") or ():
            other = where.get(d)
            if t["sprint"] and other and other != t["sprint"]:
                out.setdefault(t["sprint"], []).append((t["slug"], d, other))
    return out


def _pairs(conn, project, before, after, by_name):
    """The planned sprints whose order changed, first the one that now runs
    first, with the dependencies between them and the warnings."""
    ib = {n: i for i, n in enumerate(before)}
    ia = {n: i for i, n in enumerate(after)}
    names = [n for n in after if n in ib and by_name[n]["status"]
             not in STARTED]
    deps = _deps(conn, project) if names else {}
    pairs, warnings = [], []
    for a in names:
        for b in names:
            if not (ia[a] < ia[b] and ib[a] > ib[b]):
                continue
            on = [{"task": t, "depends_on": d} for t, d, s in deps.get(a, ())
                  if s == b]
            back = [x for x in deps.get(b, ()) if x[2] == a]
            pairs.append({"first": a, "then": b,
                          "text": "%s runs before %s" % (a, b),
                          "dependencies": on,
                          "note": None if on or back else NO_DEP})
            if on:
                warnings.append({
                    "kind": "builds_on", "sprint": a, "builds_on": b,
                    "tasks": on,
                    "text": "%s builds on %s: %s, which would now run after "
                            "it" % (a, b, "; ".join(
                                "its task %s depends on %s" % (
                                    x["task"], x["depends_on"])
                                for x in on))})
    return pairs, warnings


def _target(conn, project, item, items, by_name, to, by_step, top, before,
            after):
    """The new goal order for a move."""
    if sum(x is not None and x is not False
           for x in (to, by_step, before, after, top or None)) != 1:
        raise ValueError("give one of --top, --to N, --up, --down, --before "
                         "ID or --after ID")
    for v in (to, by_step):
        if v is not None and (isinstance(v, bool) or not isinstance(v, int)):
            raise ValueError("to and by must be whole numbers")
    ids = [it["id"] for it in items]
    mine = _open(item, by_name)
    block = [it["id"] for it in items if it["id"] == item["id"]
             or (mine and _open(it, by_name) == mine)]
    rest = [i for i in ids if i not in block]
    frozen = {it["id"] for it in items if _frozen(it, by_name)}
    floor = max([k + 1 for k, i in enumerate(rest) if i in frozen] or [0])
    old = ids.index(block[0])
    if top:
        k = floor
    elif to is not None:
        k = to - 1
    elif by_step is not None:
        k = old + by_step
    else:
        other = rm.get_item(conn, project, before or after)
        if other["state"] == "removed":
            raise rm._state_error(other, "move")
        if other["id"] in block:
            raise ValueError("roadmap item #%d can't be moved %s itself or a "
                             "goal of its own sprint" % (
                                 item["id"], "before" if before else "after"))
        if before is not None and other["id"] in frozen:
            raise ValueError(_started_text(other, "nothing moves ahead of a "
                                                  "goal whose sprint started"))
        k = rest.index(other["id"]) + (0 if before is not None else 1)
    k = max(floor, min(k, len(rest)))
    return rest[:k] + block + rest[k:], block


def _started_text(item, tail):
    from pmtool.sprint_label import sprint_label
    s = item.get("sprint_status")
    return "roadmap item #%d is planned as %s, which %s: %s" % (
        item["id"], sprint_label(item["sprint"], lower=True),
        "is closed" if s == "closed" else "has started", tail)


def _neighbour(order, block, moved_up, titles):
    i = order.index(block[0])
    j = i + len(block) if moved_up else i - 1
    if 0 <= j < len(order):
        return {"item": order[j], "title": titles[order[j]]}
    return None


@db.atomic
def move(conn, project, iid, to=None, by_step=None, top=False, before=None,
         after=None, by=rm.YOU, dry_run=False):
    """Move a goal that has not started (``top``: first after the goals
    whose sprint started; ``to``: position N, clamped; ``by_step``: -1 or
    1; ``before``/``after``: another goal's id). A planned goal moves its
    sprint (and the sprint's other goals) with it. ``dry_run``: the same
    result, nothing written. Returns the move (docs/roadmap.md, section
    15): ``{item, changed, dry_run, from, to, goals, order_before,
    order_after, sprints_before, sprints_after, next_sprint_before,
    next_sprint, pairs, warnings, ahead_of, behind, event}``."""
    rm._by(by, "move")
    require_project(conn, project)
    item = rm.get_item(conn, project, iid)
    if item["state"] == "removed":
        raise rm._state_error(item, "move")
    if item["state"] == "planned" and item["sprint_status"] in STARTED:
        raise ValueError(_started_text(
            item, "only goals that have not started can be moved"))
    items, sprints = _snapshot(conn, project)
    by_name = {s["name"]: s for s in sprints}
    new, block = _target(conn, project, item, items, by_name, to, by_step,
                         top, before, after)
    moved = [dict(next(x for x in items if x["id"] == i)) for i in new]
    ids, run, positions = plan(moved, sprints)
    return _result(conn, project, item, items, sprints, ids, run, positions,
                   block, by, dry_run)


def _next(run, by_name, positions=None):
    for n in run:
        if by_name[n]["status"] == "planned":
            return n
    return None


def _result(conn, project, item, items, sprints, ids, run, positions, block,
            by, dry_run, undo_of=None):
    by_name = {s["name"]: s for s in sprints}
    titles = {it["id"]: it["title"] for it in items}
    before_ids = [it["id"] for it in items]
    before_run = [s["name"] for s in sprints]
    old, new = before_ids.index(item["id"]) + 1, ids.index(item["id"]) + 1
    pairs, warnings = _pairs(conn, project, before_run, run, by_name)
    changed = ids != before_ids or any(
        positions[s["name"]] != s["position"] for s in sprints)
    up = ids.index(block[0]) < before_ids.index(block[0])
    out = {"item": item, "changed": changed, "dry_run": bool(dry_run),
           "from": old, "to": new,
           "goals": [{"id": i, "position": n, "title": titles[i],
                      "state": next(x for x in items if x["id"] == i)
                      ["state"],
                      "sprint": next(x for x in items if x["id"] == i)
                      ["sprint"]} for n, i in enumerate(ids, 1)],
           "order_before": before_ids, "order_after": ids,
           "sprints_before": before_run, "sprints_after": run,
           "next_sprint_before": _next(before_run, by_name),
           "next_sprint": _next(run, by_name),
           "pairs": pairs, "warnings": warnings,
           "ahead_of": _neighbour(ids, block, True, titles)
           if changed and up else None,
           "behind": _neighbour(ids, block, False, titles)
           if changed and not up else None,
           "undo_of": undo_of, "event": None}
    if dry_run or not changed:
        return out
    old_pos = {s["name"]: s["position"] for s in sprints}
    _write(conn, project, items, sprints, ids, positions)
    after_items, after_sprints = _snapshot(conn, project)
    data = {"from": old, "to": new, "order_before": before_ids,
            "order_after": ids,
            "sprints_before": {n: p for n, p in old_pos.items()
                               if positions[n] != p},
            "sprints_after": {n: positions[n] for n, p in old_pos.items()
                              if positions[n] != p},
            "pairs": [p["text"] for p in pairs],
            "check": fingerprint(after_items, after_sprints),
            # The planned sprints' run order before and after (names):
            # what the PM knew and what it follows now (the roadmap_order
            # kind of needs_pm, pmtool/roadmap_order_pm.py).
            "planned_before": [n for n in before_run
                               if by_name[n]["status"] == "planned"],
            "planned_after": [n for n in run
                              if by_name[n]["status"] == "planned"]}
    for k in ("ahead_of", "behind"):
        if out[k]:
            data[k] = out[k]
    if undo_of is not None:
        data["undo_of"] = undo_of
    item = rm.get_item(conn, project, item["id"])
    out["item"] = item
    out["event"] = rm._log_item(conn, project, "move", item, by, data)
    return out


# ---------------------------------------------------------------- undo

_SINCE = {"move": "the goals were moved again (#%(item)s %(title)s)",
          "add": "goal #%(item)s %(title)s was added",
          "remove": "goal #%(item)s %(title)s was removed",
          "restore": "goal #%(item)s %(title)s was restored",
          "planned": "goal #%(item)s %(title)s was planned as %(sprint)s",
          "unplan": "goal #%(item)s %(title)s went back to approved "
                    "(%(sprint)s was deleted)"}
_SPRINT_SINCE = {"sprint_add": "%s was added", "sprint_start": "%s started",
                 "sprint_close": "%s closed",
                 "sprint_delete": "%s was deleted"}


def _since(conn, project, eid):
    """What changed the order after event ``eid``, in plain words."""
    out = []
    for kind, raw in conn.execute(
            "SELECT kind, data FROM events WHERE project = ? AND id > ? AND"
            " kind IN ('roadmap_item', 'sprint_add', 'sprint_start',"
            " 'sprint_close', 'sprint_delete') ORDER BY id", (project, eid)):
        try:
            d = json.loads(raw or "{}")
        except ValueError:
            continue
        if kind == "roadmap_item":
            text = _SINCE.get(d.get("action"))
            if text:
                out.append(text % dict({"sprint": "its sprint", "item": "?",
                                        "title": ""}, **d))
        elif d.get("sprint"):
            out.append(_SPRINT_SINCE[kind] % d["sprint"])
    seen = []
    for x in out:
        if x not in seen:
            seen.append(x)
    return seen


def last_move(conn, project):
    """The latest move's event ``(id, data)``, or None."""
    row = conn.execute(
        "SELECT id, data FROM events WHERE project = ? AND kind ="
        " 'roadmap_item' AND json_extract(data, '$.action') = 'move'"
        " ORDER BY id DESC LIMIT 1", (project,)).fetchone()
    return (row[0], json.loads(row[1] or "{}")) if row else None


@db.atomic
def undo(conn, project, event=None, by=rm.YOU, dry_run=False):
    """Put back the order from before the latest move (``event``: that
    move's event id, refused when a later move happened). Refused, and
    nothing written, when anything changed the order since. The undo is a
    move too (``undo_of``), so a second undo redoes it. Returns the move
    (as :func:`move`)."""
    rm._by(by, "move")
    require_project(conn, project)
    last = last_move(conn, project)
    if last is None:
        raise ValueError("no move of a roadmap goal to undo")
    eid, d = last
    if event is not None and int(event) != eid:
        raise ValueError("that move isn't the latest one: the goals were "
                         "moved again since, so it can't be undone")
    if "check" not in d:
        raise ValueError("the latest move was made before moves could be "
                         "undone: move the goal back with pm roadmap item "
                         "move %s --to %s" % (d.get("item"), d.get("from")))
    items, sprints = _snapshot(conn, project)
    title = d.get("title") or ""
    if fingerprint(items, sprints) != d["check"]:
        why = _since(conn, project, eid) or [
            "the goals' or the sprints' order changed"]
        raise ValueError(
            "can't undo the move of #%s %s: since then, %s. Nothing was "
            "changed; move the goals by hand (pm roadmap item move ID "
            "--before ID)" % (d.get("item"), title, "; ".join(why)))
    ids = [int(i) for i in d["order_before"]]
    positions = {s["name"]: s["position"] for s in sprints}
    positions.update({n: int(p) for n, p in d["sprints_before"].items()
                      if n in positions})
    item = rm.get_item(conn, project, d["item"])
    run = [s["name"] for s in sorted(sprints, key=lambda s: (
        positions[s["name"]], s["id"]))]
    return _result(conn, project, item, items, sprints, ids, run, positions,
                   [item["id"]], by, dry_run, undo_of=eid)


# ---------------------------------------------------------------- names

_NUM = re.compile(r"(\d+)\s*$")


def out_of_number(sprints):
    """``[(name, [names it runs before that have a lower number])]`` for
    sprints (in run order) whose trailing numbers aren't in run order;
    [] when the run order is the numbers' order."""
    nums = [(s["name"], int(_NUM.search(s["name"]).group(1)))
            for s in sprints if _NUM.search(s["name"])]
    out = []
    for i, (a, x) in enumerate(nums):
        later = [b for b, y in nums[i + 1:] if y < x]
        if later:
            out.append((a, later))
    return out


def out_of_number_text(sprints):
    """One line for ``pm sprint list`` when the run order isn't the
    numbers' order, else None."""
    pairs = out_of_number(sprints)
    if not pairs:
        return None
    return ("Run order differs from the sprint numbers (the roadmap's "
            "order): " + "; ".join("%s runs before %s" % (a, ", ".join(b))
                                   for a, b in pairs))



def next_sprint_note(conn, project, ident=str, sprints=None):
    """``(the next sprint, as a dict, or None; a line or None)`` for ``pm
    status`` and ``pm orient``: the line only when the next sprint to run
    isn't the lowest-numbered planned one, so nobody starts the sprints by
    their names. ``ident`` formats a sprint's name (``ref_fence.ident`` for
    an agent reader); ``sprints``: :func:`pmtool.db.list_sprints`'s list,
    when the caller has it already."""
    planned = [s for s in (db.list_sprints(conn, project) if sprints is None
                           else sprints) if s["status"] == "planned"]
    nxt = planned[0] if planned else None  # db.next_planned_sprint's rule
    if nxt is None:
        return None, None
    lower = dict(out_of_number(planned)).get(nxt["name"])
    if not lower:
        return nxt, None
    return nxt, ("Next sprint to run: %s (the roadmap's order: it "
                         "runs before %s)" % (ident(nxt["name"]), ", ".join(
                             ident(n) for n in lower)))
