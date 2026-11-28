"""Manual order of tasks: the v10 ``tasks.rank`` column (the idea of
Linear's manual ordering).

The scheme
----------
``rank`` is a REAL, one sequence per project across every status. Placing
a card between two others gives it the midpoint of their ranks: one row
write, whatever the size of the project. A REAL has 52 bits of mantissa, so
with ranks spaced :data:`STEP` (1024) apart about 20 inserts between the
same two cards fit before the gap falls under :data:`MIN_GAP`; then the
project is renumbered ``STEP, 2*STEP, ...`` in its current order (a
*rebalance*, a few hundred rows at most, rare) and the move goes on. A
LexoRank-style string never needs that, but its keys grow with every
insert, need their own comparison on the board and in SQL, and cost more
code than the rare rebalance; a float sorts natively everywhere.

The rebalance covers the whole project, not one lane: ranks are shared by
all statuses (so a card keeps its relative place when its status changes),
and a lane's cards are interleaved with the other lanes' in that sequence.

Rules
-----
- On upgrade (:func:`backfill`) each project is numbered in today's order,
  priority then created, so nothing moves.
- A new task goes to the bottom of its priority group (:func:`place_new`):
  after the last task of the same or a higher priority. That is where the
  default order puts it too.
- A status change keeps the rank: the card lands in the new lane where its
  place in the project's sequence puts it (nothing is written). The board's
  drag to a position in another lane, and ``status`` on the API, set both
  in one request.
- A priority change keeps the rank too: the manual order is the user's.
- A move writes only ``rank`` (not ``updated``: "Last updated" order and
  the stale-card checks don't see a reorder) and logs one ``task_rank``
  event per moved task, with the new rank, so the board applies it without
  a refetch (``rebalanced``: how many other tasks were renumbered, which
  makes an open board refetch everything).

``pm next`` sorts by priority and uses the rank only to break ties within
a priority (:func:`pmtool.db.ready_tasks`); ``pm task list`` and
``pm status`` list by rank within each status when the project's display
order on the board (the ``board.display`` pref) is "manual"
(:func:`is_manual`).
"""

from pmtool import db

STEP = 1024.0
MIN_GAP = 1e-3
PREF_KEY = "board.display"
EVENT = "task_rank"


def has_rank(conn):
    """True once the v10 migration has added ``tasks.rank``."""
    return any(r[1] == "rank" for r in conn.execute("PRAGMA table_info(tasks)"))


def backfill(conn):
    """Number every project's tasks STEP apart in priority, created order
    (the v10 migration; runs inside its transaction)."""
    projects = [r[0] for r in conn.execute(
        "SELECT DISTINCT project FROM tasks ORDER BY project")]
    for p in projects:
        rows = conn.execute(
            "SELECT id FROM tasks WHERE project = ? ORDER BY %s, created,"
            " rowid" % db._PRIORITY_ORDER, (p,)).fetchall()
        conn.executemany("UPDATE tasks SET rank = ? WHERE id = ?",
                         [((i + 1) * STEP, r[0]) for i, r in enumerate(rows)])


def _ordered(conn, project):
    """The project's tasks as dicts (id, slug, status, priority, rank) in
    rank order."""
    return [dict(r) for r in conn.execute(
        "SELECT id, slug, status, priority, rank FROM tasks WHERE project = ?"
        " ORDER BY rank, created, rowid", (project,))]


def rebalance(conn, project):
    """Renumber the project STEP apart in its current order; returns how
    many rows changed. The caller holds the transaction."""
    rows = _ordered(conn, project)
    changed = [((i + 1) * STEP, r["id"]) for i, r in enumerate(rows)
               if r["rank"] != (i + 1) * STEP]
    conn.executemany("UPDATE tasks SET rank = ? WHERE id = ?", changed)
    return len(changed)


def _spread(lo, hi, n):
    """``n`` ranks strictly between ``lo`` and ``hi`` (either may be None:
    no neighbour on that side), evenly spaced, and the gap between them."""
    if lo is None and hi is None:
        lo, hi = 0.0, (n + 1) * STEP
    elif lo is None:
        lo = hi - (n + 1) * STEP
    elif hi is None:
        hi = lo + (n + 1) * STEP
    gap = (hi - lo) / (n + 1)
    return [lo + gap * (i + 1) for i in range(n)], gap


def place_new(conn, project, tid, priority):
    """Give the just-inserted task ``tid`` a rank at the bottom of its
    priority group (no-op on a DB before v10). The caller holds the
    transaction."""
    if not has_rank(conn):
        return
    rows = [r for r in _ordered(conn, project) if r["id"] != tid]
    level = db._PRI_INDEX.get(priority, 3)
    at = -1  # the last task of the same or a higher priority
    for i, r in enumerate(rows):
        if db._PRI_INDEX.get(r["priority"], 3) <= level:
            at = i
    lo = rows[at]["rank"] if at >= 0 else None
    hi = rows[at + 1]["rank"] if at + 1 < len(rows) else None
    (rank,), gap = _spread(lo, hi, 1)
    if gap < MIN_GAP:
        rebalance(conn, project)
        rows = [r for r in _ordered(conn, project) if r["id"] != tid]
        lo = rows[at]["rank"] if at >= 0 else None
        hi = rows[at + 1]["rank"] if at + 1 < len(rows) else None
        (rank,), _ = _spread(lo, hi, 1)
    conn.execute("UPDATE tasks SET rank = ? WHERE id = ?", (rank, tid))


# ---------------------------------------------------------------- moves

def _slug_of(value):
    s = db.slugify(value or "")
    if not s:
        raise ValueError("invalid slug %r" % (value,))
    return s


def _target(rows, before, after, top, bottom, lane):
    """(lo, hi) ranks the moved tasks go between, given the project's other
    tasks ``rows`` in rank order; None when a top/bottom lane is empty."""
    if before is not None or after is not None:
        other = before if before is not None else after
        idx = next((i for i, r in enumerate(rows) if r["slug"] == other), None)
        if idx is None:
            raise KeyError("no task %r in this project" % other)
        if before is not None:
            return (rows[idx - 1]["rank"] if idx > 0 else None,
                    rows[idx]["rank"])
        return (rows[idx]["rank"],
                rows[idx + 1]["rank"] if idx + 1 < len(rows) else None)
    in_lane = [i for i, r in enumerate(rows) if r["status"] == lane]
    if not in_lane:
        return None
    if top:
        i = in_lane[0]
        return rows[i - 1]["rank"] if i > 0 else None, rows[i]["rank"]
    i = in_lane[-1]
    return rows[i]["rank"], rows[i + 1]["rank"] if i + 1 < len(rows) else None


def move(conn, project, slugs, before=None, after=None, top=False,
         bottom=False, source=None):
    """Place the tasks ``slugs`` (in that order, next to each other) just
    before task ``before``, just after task ``after``, or at the top or
    bottom of their lane (the first task's status). Exactly one position.

    Returns ``{"tasks": [moved task dicts], "moved": [slugs whose rank
    changed], "rebalanced": n}``. Already in place: nothing is written.
    One ``task_rank`` event per moved task."""
    if isinstance(slugs, str):
        slugs = [slugs]
    slugs = [_slug_of(s) for s in slugs]
    if not slugs:
        raise ValueError("no task to move")
    if len(set(slugs)) != len(slugs):
        raise ValueError("a task is listed twice")
    picked = [x for x in (before is not None, after is not None, bool(top),
                          bool(bottom)) if x]
    if len(picked) != 1:
        raise ValueError("give exactly one of before, after, top or bottom")
    if before is not None:
        before = _slug_of(before)
    if after is not None:
        after = _slug_of(after)
    other = before if before is not None else after
    if other is not None and other in slugs:
        raise ValueError("a task can't be placed next to itself")
    if db.get_project(conn, project) is None:
        raise KeyError("unknown project %r" % (project,))
    everyone = _ordered(conn, project)
    by_slug = {r["slug"]: r for r in everyone}
    for s in slugs:
        if s not in by_slug:
            raise KeyError("no task %r in project %r" % (s, project))
    moving = [by_slug[s] for s in slugs]
    lane = moving[0]["status"]
    out = {"tasks": [], "moved": [], "rebalanced": 0}
    # The ranks are read and written under one write lock: two moves at
    # once can't both slot into the same gap.
    with db.write_tx(conn):
        rebalanced = 0
        for attempt in (0, 1):
            rows = [r for r in _ordered(conn, project) if r["slug"] not in slugs]
            span = _target(rows, before, after, top, bottom, lane)
            if span is None:
                break
            ranks, gap = _spread(span[0], span[1], len(slugs))
            if gap >= MIN_GAP or attempt:
                break
            rebalanced = rebalance(conn, project)
        if span is not None:
            cur = {r["slug"]: r["rank"] for r in _ordered(conn, project)}
            lo, hi = span
            now_ranks = [cur[s] for s in slugs]
            in_place = all((lo is None or r > lo) and (hi is None or r < hi)
                           for r in now_ranks) and \
                now_ranks == sorted(now_ranks) and \
                len(set(now_ranks)) == len(now_ranks)
            if not in_place:
                where = ({"before": before} if before is not None else
                         {"after": after} if after is not None else
                         {"top" if top else "bottom": lane})
                for s, rank in zip(slugs, ranks):
                    tid = db.task_id(project, s)
                    conn.execute("UPDATE tasks SET rank = ? WHERE id = ?",
                                 (rank, tid))
                    data = {"slug": s, "rank": rank, "from": cur[s]}
                    data.update(where)
                    if len(slugs) > 1:
                        data["group"] = slugs
                    if rebalanced:
                        data["rebalanced"] = rebalanced
                    if source:
                        data["source"] = source
                    db._log(conn, project, "task_rank", tid, data)
                    out["moved"].append(s)
        out["rebalanced"] = rebalanced
    out["tasks"] = [db.get_task(conn, project, s) for s in slugs]
    return out


def move_before(conn, project, slug, other, source=None):
    return move(conn, project, [slug], before=other, source=source)


def move_after(conn, project, slug, other, source=None):
    return move(conn, project, [slug], after=other, source=source)


def move_to_top(conn, project, slug, source=None):
    """The top of the task's lane (its status)."""
    return move(conn, project, [slug], top=True, source=source)


def move_to_bottom(conn, project, slug, source=None):
    return move(conn, project, [slug], bottom=True, source=source)


def position(conn, project, slug):
    """(1-based place, count) of the task in its lane, in rank order."""
    rows = _ordered(conn, project)
    me = next(r for r in rows if r["slug"] == slug)
    lane = [r["slug"] for r in rows if r["status"] == me["status"]]
    return lane.index(slug) + 1, len(lane)


# ---------------------------------------------------------------- order

def is_manual(conn, project):
    """True if the board's display order for ``project`` (its
    ``board.display`` pref, else the global one) is "manual"."""
    from pmtool import prefs
    try:
        d = prefs.get_pref(conn, PREF_KEY, project)
    except (KeyError, ValueError):
        return False
    return isinstance(d, dict) and d.get("order") == "manual"


def by_rank(tasks):
    """``tasks`` sorted by rank (stable: equal ranks keep their order)."""
    return sorted(tasks, key=lambda t: t.get("rank", 0))


def order_for(conn, project, tasks):
    """``tasks`` in rank order if the project's order is manual, else as
    given (priority, then created)."""
    return by_rank(tasks) if project and is_manual(conn, project) else tasks
