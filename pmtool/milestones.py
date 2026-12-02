"""Milestones: a goal delivered over several sprints (the idea of Linear's
project milestones), so "where are we on X" has one answer.

Table ``milestones`` (schema v11): ``id``, ``project`` (FK, cascades),
``name`` (unique per project), ``goal``, ``target`` (``YYYY-MM-DD`` or
NULL), ``status`` (``open``/``closed``), ``position``, ``created``,
``updated``, ``closed``. A sprint belongs to at most one milestone
(``sprints.milestone_id``; NULL: none). Removing a milestone detaches its
sprints; it never touches them otherwise.

Progress (:func:`progress`) is counted from the tasks in the milestone's
sprints now, with the rule of ``pm stats`` (:func:`pmtool.db.done_duplicate`):
a task closed as a duplicate (``duplicate_of``, done) is neither delivered
nor in scope, so it is counted apart (``duplicates``); one reopened counts
again, as in the sprint strip and the burn-up. A sprint's carried-over
tasks moved on at its close, so each task counts once, where it is now.

Every write is one transaction with one event (``milestone_add``,
``milestone_update``, ``milestone_close``, ``milestone_reopen``,
``milestone_remove``, ``milestone_move``, ``sprint_milestone``), whose data names the
milestone (and sprint) by name. Functions take the connection first and
raise ValueError (bad value) or KeyError (unknown name). Names and goals are
masked for agents (:mod:`pmtool.text_mask`, ``writer=``). Standard library
only.
"""

import re
from datetime import date

from pmtool import db, ref_fence  # text_mask: imported by the writes

STATUSES = ("open", "closed")
MAX_NAME = 80
MAX_GOAL = 4000
# "-" means "no milestone" on the command line (pm sprint set --milestone -).
RESERVED = ("-", "none", "all", "*")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_UNSET = object()


# ---------------------------------------------------------------- checks

def clean_name(name):
    """``name`` with its whitespace collapsed; ValueError if empty, too long,
    reserved or without a letter or digit."""
    name = " ".join(str(name or "").split())
    if not name:
        raise ValueError("milestone name must not be empty")
    if len(name) > MAX_NAME:
        raise ValueError("milestone name is longer than %d characters"
                         % MAX_NAME)
    if name.lower() in RESERVED:
        raise ValueError("milestone name %r is reserved" % name)
    if not db.slugify(name):
        raise ValueError("invalid milestone name %r (needs a letter or "
                         "digit)" % name)
    return name


def check_goal(goal):
    goal = "" if goal is None else str(goal).strip()
    if len(goal) > MAX_GOAL:
        raise ValueError("milestone goal is longer than %d characters"
                         % MAX_GOAL)
    return goal


def check_target(value):
    """A target date: None/"" -> None, else ``YYYY-MM-DD`` (a real date)."""
    if value is None or not str(value).strip():
        return None
    value = str(value).strip()
    try:
        if not _DATE_RE.match(value):
            raise ValueError
        date.fromisoformat(value)
    except ValueError:
        raise ValueError("target must be a date as YYYY-MM-DD, got %r"
                         % value) from None
    return value


def _clash(conn, project, name, own_id=None):
    for m in list_milestones(conn, project):
        if m["id"] == own_id:
            continue
        if m["name"] == name:
            raise ValueError("milestone %r already exists in project %r"
                             % (name, project))
        if db.slugify(m["name"]) == db.slugify(name):
            raise ValueError("milestone %r clashes with existing milestone "
                             "%r" % (name, m["name"]))


# ---------------------------------------------------------------- reads

def get_milestone(conn, project, name):
    """The milestone named ``name`` (whitespace-insensitive, then
    case-insensitive), or None."""
    name = " ".join(str(name or "").split())
    row = conn.execute("SELECT * FROM milestones WHERE project = ? AND"
                       " name = ?", (project, name)).fetchone()
    if row is None:
        row = conn.execute("SELECT * FROM milestones WHERE project = ? AND"
                           " lower(name) = lower(?) ORDER BY id LIMIT 1",
                           (project, name)).fetchone()
    return dict(row) if row is not None else None


def get_by_id(conn, project, mid):
    row = conn.execute("SELECT * FROM milestones WHERE project = ? AND"
                       " id = ?", (project, mid)).fetchone()
    return dict(row) if row is not None else None


def require(conn, project, name):
    m = get_milestone(conn, project, name)
    if m is None:
        raise KeyError("no milestone %r in project %r" % (name, project))
    return m


def list_milestones(conn, project, status=None):
    """The project's milestones: open ones first, each group by position."""
    sql, args = "SELECT * FROM milestones WHERE project = ?", [project]
    if status is not None:
        if status not in STATUSES:
            raise ValueError("invalid status %r; expected one of: %s"
                             % (status, ", ".join(STATUSES)))
        sql += " AND status = ?"
        args.append(status)
    sql += " ORDER BY status = 'closed', position, id"
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


def sprints_of(conn, project, mid):
    """The sprints of milestone ``mid``, by position."""
    return [s for s in db.list_sprints(conn, project)
            if s.get("milestone_id") == mid]


def milestone_of(conn, project, sprint):
    """The milestone sprint ``sprint`` (a name) belongs to, or None."""
    s = db.get_sprint(conn, project, " ".join(str(sprint or "").split()))
    if s is None or s.get("milestone_id") is None:
        return None
    return get_by_id(conn, project, s["milestone_id"])


# ---------------------------------------------------------------- progress

def _days_left(target, today):
    if not target:
        return None
    try:
        return (date.fromisoformat(target) - today).days
    except ValueError:
        return None


def progress(conn, project, name=None, today=None):
    """Progress of every milestone of ``project`` (or of the one named
    ``name``: a dict, KeyError if unknown), in :func:`list_milestones`
    order. Each is the milestone's row plus::

        sprints: [{name, status, done, total}]   by position
        sprint_counts: {closed, total}
        tasks: {done, total, duplicates}         as pm stats counts them
        ratio: done / total (None with no tasks)
        days_left: days to the target (None without one; < 0 past it)
        overdue: open, and the target date has passed

    Read-only; ``today`` (a date) is for tests.
    """
    today = today or date.today()
    if name is not None:
        rows = [require(conn, project, name)]
    else:
        rows = list_milestones(conn, project)
    if not rows:
        return [] if name is None else None
    sprints = db.list_sprints(conn, project)
    # Only what is counted (sprint, status, closed as a duplicate), not
    # every task's deps and links (db.list_tasks): pm status shows this.
    tasks = [{"sprint": r[0], "status": r[1], "duplicate_of": r[2]}
             for r in conn.execute(
                 "SELECT t.sprint, t.status, EXISTS (SELECT 1 FROM"
                 " task_relations r WHERE r.task_id = t.id AND r.kind ="
                 " 'duplicate') FROM tasks t WHERE t.project = ?",
                 (project,))]
    out = []
    for m in rows:
        mine = [s for s in sprints if s.get("milestone_id") == m["id"]]
        names = {s["name"] for s in mine}
        per = {s["name"]: {"name": s["name"], "status": s["status"],
                           "done": 0, "total": 0} for s in mine}
        done = total = dups = 0
        for t in tasks:
            if t["sprint"] not in names:
                continue
            if db.done_duplicate(t):  # pm stats: not delivered, not scope
                dups += 1
                continue
            total += 1
            per[t["sprint"]]["total"] += 1
            if t["status"] == "done":
                done += 1
                per[t["sprint"]]["done"] += 1
        days = _days_left(m["target"], today)
        d = dict(m)
        d.update({
            "sprints": [per[s["name"]] for s in mine],
            "sprint_counts": {"closed": sum(1 for s in mine
                                            if s["status"] == "closed"),
                              "total": len(mine)},
            "tasks": {"done": done, "total": total, "duplicates": dups},
            "ratio": round(done / total, 4) if total else None,
            "days_left": days,
            "overdue": m["status"] == "open" and days is not None
            and days < 0})
        out.append(d)
    return out if name is None else out[0]


def progress_of_sprint(conn, project, sprint, today=None):
    """:func:`progress` of the milestone ``sprint`` belongs to, or None."""
    m = milestone_of(conn, project, sprint)
    return progress(conn, project, m["name"], today) if m else None


def target_text(p):
    """The target in words: "target 2026-12-15, in 18 days", "target
    2026-12-15, 3 days overdue", or "" without a target."""
    if not p.get("target"):
        return ""
    days = p.get("days_left")
    if days is None or p.get("status") == "closed":
        when = ""
    elif days == 0:
        when = ", due today"
    elif days > 0:
        when = ", in %d day%s" % (days, "" if days == 1 else "s")
    else:
        when = ", %d day%s overdue" % (-days, "" if days == -1 else "s")
    return "target %s%s" % (p["target"], when)


def summary(p):
    """One line: "Launch (open): 2 of 4 sprints closed, 31 of 58 tasks done
    (53%); target 2026-12-15, in 18 days"."""
    sc, tk = p["sprint_counts"], p["tasks"]
    line = "%s (%s): %d of %d sprint%s closed, %d of %d task%s done" % (
        p["name"], p["status"], sc["closed"], sc["total"],
        "" if sc["total"] == 1 else "s", tk["done"], tk["total"],
        "" if tk["total"] == 1 else "s")
    if tk["total"]:
        line += " (%d%%)" % round(100.0 * tk["done"] / tk["total"])
    t = target_text(p)
    return line + ("; " + t if t else "")


# ---------------------------------------------------------------- writes

def add_milestone(conn, project, name, goal="", target=None, writer=None):
    """Add an open milestone at the end. ``writer``: who wrote the name and
    goal (:mod:`pmtool.text_mask`; None: an agent, masked)."""
    from pmtool import text_mask
    name = clean_name(text_mask.prepare(conn, writer, clean_name(name)))
    goal = text_mask.prepare(conn, writer, check_goal(goal))
    target = check_target(target)
    if db.get_project(conn, project) is None:
        raise ValueError("unknown project %r" % (project,))
    _clash(conn, project, name)
    position = conn.execute(
        "SELECT COALESCE(MAX(position), 0) + 1 FROM milestones"
        " WHERE project = ?", (project,)).fetchone()[0]
    ts = db.now()
    with conn:
        cur = conn.execute(
            "INSERT INTO milestones (project, name, goal, target, status,"
            " position, created, updated) VALUES (?, ?, ?, ?, 'open', ?, ?,"
            " ?)", (project, name, goal, target, position, ts, ts))
        db._log(conn, project, "milestone_add", None,
                {"milestone": name, "goal": goal, "target": target})
    return get_by_id(conn, project, cur.lastrowid)


def update_milestone(conn, project, name, new_name=None, goal=None,
                     target=_UNSET, writer=None):
    """Rename it, change its goal or its target (None or "" clears it).
    Only what changes is written; nothing changed writes nothing. Returns
    the milestone plus ``changed`` (the fields that changed)."""
    from pmtool import text_mask
    m = require(conn, project, name)
    fields = {}
    if new_name is not None:
        n = clean_name(text_mask.prepare(conn, writer, clean_name(new_name)))
        if n != m["name"]:
            _clash(conn, project, n, own_id=m["id"])
            fields["name"] = n
    if goal is not None:
        g = text_mask.prepare(conn, writer, check_goal(goal))
        if g != m["goal"]:
            fields["goal"] = g
    if target is not _UNSET:
        t = check_target(target)
        if t != m["target"]:
            fields["target"] = t
    if fields:
        sets = ", ".join("%s = ?" % k for k in sorted(fields))
        with conn:
            conn.execute("UPDATE milestones SET %s, updated = ? WHERE id = ?"
                         % sets, [fields[k] for k in sorted(fields)]
                         + [db.now(), m["id"]])
            data = {"milestone": fields.get("name", m["name"]),
                    "changed": sorted(fields)}
            if "name" in fields:
                data["from"] = m["name"]
            if "target" in fields:
                data["target"] = fields["target"]
            db._log(conn, project, "milestone_update", None, data)
    out = get_by_id(conn, project, m["id"])
    out["changed"] = sorted(fields)
    return out


def open_sprints(conn, project, mid):
    return [s["name"] for s in sprints_of(conn, project, mid)
            if s["status"] != "closed"]


def close_milestone(conn, project, name, force=False):
    """Close it. Refused (ValueError) while one of its sprints is not
    closed, unless ``force``: the event then lists those sprints."""
    m = require(conn, project, name)
    if m["status"] == "closed":
        raise ValueError("milestone %s is already closed"
                         % ref_fence.named(m["name"]))
    left = open_sprints(conn, project, m["id"])
    if left and not force:
        raise ValueError(
            "milestone %s still has %d open sprint%s (%s); close %s first, "
            "or pass --force" % (ref_fence.named(m["name"]), len(left),
                                 "" if len(left) == 1 else "s",
                                 ", ".join(ref_fence.name(x) for x in left),
                                 "it" if len(left) == 1 else "them"))
    ts = db.now()
    with conn:
        conn.execute("UPDATE milestones SET status = 'closed', closed = ?,"
                     " updated = ? WHERE id = ?", (ts, ts, m["id"]))
        db._log(conn, project, "milestone_close", None,
                {"milestone": m["name"], "forced": bool(left),
                 "open_sprints": left})
    return get_by_id(conn, project, m["id"])


def reopen_milestone(conn, project, name):
    m = require(conn, project, name)
    if m["status"] == "open":
        raise ValueError("milestone %s is already open"
                         % ref_fence.named(m["name"]))
    with conn:
        conn.execute("UPDATE milestones SET status = 'open', closed = NULL,"
                     " updated = ? WHERE id = ?", (db.now(), m["id"]))
        db._log(conn, project, "milestone_reopen", None,
                {"milestone": m["name"]})
    return get_by_id(conn, project, m["id"])


def remove_milestone(conn, project, name):
    """Delete it; its sprints stay, in no milestone. Returns the milestone
    plus ``sprints`` (the names detached)."""
    m = require(conn, project, name)
    names = [s["name"] for s in sprints_of(conn, project, m["id"])]
    with conn:
        conn.execute("UPDATE sprints SET milestone_id = NULL, updated = ?"
                     " WHERE milestone_id = ?", (db.now(), m["id"]))
        conn.execute("DELETE FROM milestones WHERE id = ?", (m["id"],))
        db._log(conn, project, "milestone_remove", None,
                {"milestone": m["name"], "sprints": names})
    m["sprints"] = names
    return m


def move_milestone(conn, project, name, before=None, after=None, top=False,
                   bottom=False):
    """Move milestone ``name`` just before or just after milestone
    ``before``/``after`` (names), or to the top or the bottom: exactly one
    of the four. Lists show open milestones first, each group by position,
    so moving one next to a milestone of the other status changes only
    its place among its own group. The project's positions are rewritten
    1..n in the new order. Returns the milestone plus ``moved`` (False when
    it was already there: nothing is written). One ``milestone_move``
    event ``{milestone, before|after: name, or top|bottom: true,
    position}``."""
    m = require(conn, project, name)
    picks = [k for k, v in (("before", before), ("after", after),
                            ("top", top), ("bottom", bottom))
             if v not in (None, False, "")]
    if len(picks) != 1:
        raise ValueError("say where to move it: exactly one of before, "
                         "after, top or bottom")
    rows = conn.execute("SELECT id, name FROM milestones WHERE project = ?"
                        " ORDER BY position, id", (project,)).fetchall()
    order = [r["id"] for r in rows if r["id"] != m["id"]]
    data = {"milestone": m["name"]}
    if top:
        order.insert(0, m["id"])
        data["top"] = True
    elif bottom:
        order.append(m["id"])
        data["bottom"] = True
    else:
        other = require(conn, project, before if before else after)
        if other["id"] == m["id"]:
            raise ValueError("can't move milestone %r next to itself"
                             % m["name"])
        at = order.index(other["id"]) + (0 if before else 1)
        order.insert(at, m["id"])
        data["before" if before else "after"] = other["name"]
    old = [r["id"] for r in rows]
    out = dict(m)
    out["moved"] = order != old
    if not out["moved"]:
        return out
    ts = db.now()
    with conn:
        for i, mid in enumerate(order, 1):
            conn.execute("UPDATE milestones SET position = ? WHERE id = ?",
                         (i, mid))
        conn.execute("UPDATE milestones SET updated = ? WHERE id = ?",
                     (ts, m["id"]))
        data["position"] = order.index(m["id"]) + 1
        db._log(conn, project, "milestone_move", None, data)
    out = get_by_id(conn, project, m["id"])
    out["moved"] = True
    return out


def set_sprint_milestone(conn, project, sprint, milestone):
    """Put sprint ``sprint`` in ``milestone`` (a name), or in none when it
    is None or "". A closed milestone takes no new sprint (reopen it
    first). Returns the sprint; nothing changed writes nothing."""
    s = db._require_sprint(conn, project, " ".join(str(sprint).split()))
    m = None
    if milestone is not None and str(milestone).strip():
        m = require(conn, project, milestone)
    new_id = m["id"] if m else None
    if new_id == s.get("milestone_id"):
        return s
    if m is not None and m["status"] == "closed":
        raise ValueError("milestone %s is closed; reopen it first (pm "
                         "milestone reopen)" % ref_fence.named(m["name"]))
    old = (get_by_id(conn, project, s["milestone_id"])
           if s.get("milestone_id") is not None else None)
    with conn:
        conn.execute("UPDATE sprints SET milestone_id = ?, updated = ?"
                     " WHERE id = ?", (new_id, db.now(), s["id"]))
        db._log(conn, project, "sprint_milestone", None,
                {"sprint": s["name"], "milestone": m["name"] if m else None,
                 "from": old["name"] if old else None})
    return db.get_sprint(conn, project, s["name"])
