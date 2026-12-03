"""Worker slots left idle while work is ready, and the PM's stated hold.

On 2026-11-30 the PM ran one worker for about an hour with ``max_workers``
6 and ready tasks in the active and the planned sprints: it held new
workers back on purpose, for a housekeeping step of its own, and nothing
in pm pushed back. The skill already said "Keep the slots full". So pm
says it, in the places the PM reads between its steps, and wakes a
waiting PM for it.

:func:`entry` is the rule, one place (``None`` when all is well):

* **Slots** (``max_workers``): the project's for the supervisor (the PM),
  a squad's own for that squad's lead. A squad lead is not a slot of the
  project, and a squad's tasks are not the PM's to start.
* **Used** (``running``): open runs (a ``run_start`` with no later
  ``run_finish``, :mod:`pmtool.runs`) on the scope's tasks that are not
  done. A ``pm worker`` run logs its ``run_start`` too, so live workers
  are in it. An open run older than :data:`STALE_HOURS` whose start names
  no live process (``pid``) is probably dead: it is still counted (pm can't
  tell an Agent-tool worker's liveness), but listed in ``stale_runs`` and
  the line says so: ``pm recover`` checks those tasks (a ``pm worker``'s
  process, its branch, commits and worktree) and ``--apply`` moves the
  ones with no work back to the backlog. The line then shows even when
  the stale runs fill the slots.
* **Ready**: backlog tasks of the scope, not owned by ``you``, every dep
  done, no sub-tasks (a parent is closed, not started), in the active
  sprint (``ready_here``) or in a planned one (``ready_in_planned_
  sprints``, which the skill tells the PM to pull in). Tasks in no sprint
  don't count, nor blocked ones. A dep waiting on another squad's
  integration branch is not checked here (``pm next`` leaves such a task
  out). The slugs are capped at :data:`CAP` each, with the counts.
* Nothing when no slot is free (stale runs aside) or nothing is ready.
* Nothing in a project where no worker ever ran (no ``run_start`` event):
  pm can't tell a PM's project from one used as a plain task list, and the
  first worker a PM starts there turns the check on.

**The hold.** ``pm pm hold --reason TEXT [--minutes N]`` (:mod:`pmtool.
slots_hold_cli`): the PM says why it keeps slots free, for at most
:data:`HOLD_MAX_MINUTES`; it lapses by itself, and ``--clear`` ends it.
Stored as the internal project pref :data:`HOLD_KEY` (one row, no
migration) and logged as ``slots_hold`` / ``slots_hold_clear`` events; the
reason is masked like other agent text. While it holds, the entry carries
``hold`` and ``counts: false``: it is shown (``pm status`` and the board
say the hold and its reason, and still the free slots) but nothing waits
on the PM for it. ``/pm stop`` is said in chat and not stored: a PM that
was told to stop states it with the hold.

**Waking a waiting PM** (:func:`wake`, called by ``pm request wait``): the
line in ``pm status`` shows at once, but the wait returns for idle slots
only once the situation has lasted :data:`GRACE_S` (no run started or
finished, no merge, task move, sprint change or hold since: the PM is not
mid-step), and once per situation: it records what it told (:data:`TOLD_
KEY`: the open runs, the latest run event, the ready slugs, the hold) and
doesn't return again
until a run starts or ends, a task not told before becomes ready, a hold
starts or lapses, or :data:`REPEAT_S` passes. The record is in the
database, so it survives the wait re-executing itself after a merge
(:mod:`pmtool.request_wait_code`) and the next wait the PM starts.

**Stale runs** (stale-run-flag-wakes-pm-repeatedly). Under load a
healthy worker's run stays open for hours, and an Agent-tool worker has
no pid to look at: a stale run alone used to wake the PM again after every
run start or finish, for hours. Now, when no slot is free (stale runs
counted as used), the wait returns for a stale run once, when it first
crosses :data:`STALE_HOURS` (``woke_for: "stale_runs"`` and a ``why``
naming the run and what to do), again only after :data:`REPEAT_S` if the
PM did nothing, and not at all while the PM says it saw it alive: ``pm run
alive SLUG [--minutes N] [--note TEXT]`` (:mod:`pmtool.stale_run_cli`, at
most :data:`ALIVE_MAX_MINUTES`), stored like the hold in the internal
project pref :data:`ALIVE_KEY` (``{slug: {run, event, since, until, ...}}``,
for that run only: a new run on the task is not covered), logged as
``run_alive``, cleared by ``pm run finish``. Each stale run carries
``seen_alive_until`` (null when not marked); with every stale run seen
alive and no slot free the entry is shown with ``counts: false``. When
the mark lapses, the run wakes the PM once more. Free slots with ready
work wake it as before (the stale runs are named in that line too).

**Pools** (:mod:`pmtool.model_slots`, ``pm project slots``). A model
with worker slots of its own in the project is a pool of its own, and
every other model shares ``max_workers``. :func:`entries` then gives one
entry per pool with free slots and ready work (each with ``model``: its
name, None for the shared pool), a ready task counted in the pool of its
routed model; a full pool tasks wait for is named in the others' lines
(``full_pools``), since it never lends slots to another. ``pm request
wait`` keeps the situation per pool (:func:`wake_pools`,
:func:`told_pools`: the latest run event, the pool's ready slugs and
the hold). The hold is one for every pool: one entry whose line names
each (``held_pools``). A project with no per-model slots reads and says
exactly what it did before, with no extra statement (the counts are read
with the slots and the hold).

Cheap: three statements for ``pm status`` and ``pm next`` (the slots and
the hold, ready tasks, open runs; one when no worker ever ran there,
two when nothing is ready), a few more
in the wait. Standard library only.
"""

import json
from datetime import datetime, timezone

GRACE_S = 600            # free slots and ready work this long: wake the PM
REPEAT_S = 3600          # the same situation wakes it again after this
STALE_HOURS = 4          # an open run this old with no live process
HOLD_MAX_MINUTES = 60
HOLD_DEFAULT_MINUTES = 30
REASON_MAX = 300         # characters of a hold's reason
CAP = 5                  # slugs listed per group

ALIVE_MAX_MINUTES = 240  # pm run alive
ALIVE_DEFAULT_MINUTES = 60

HOLD_KEY = "slots.hold"  # internal project prefs (pmtool.prefs)
TOLD_KEY = "slots.told"
ALIVE_KEY = "slots.alive"   # internal: the "slots." prefix (pmtool.prefs)
EVENT_HOLD = "slots_hold"
EVENT_CLEAR = "slots_hold_clear"
EVENT_ALIVE = "run_alive"
EVENT_KINDS = (EVENT_HOLD, EVENT_CLEAR, EVENT_ALIVE)

# Events that mean the PM is moving things: the grace starts again.
_ACTIVITY = ("run_start", "run_finish", "merge", "status", "task_add",
             "sprint_start", "sprint_close", EVENT_HOLD, EVENT_CLEAR)


def _ts(text):
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc).timestamp()
    except (TypeError, ValueError):
        return None


def _iso(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


def _now():
    return datetime.now(timezone.utc).timestamp()


def _scope_sql(squad):
    return ("t.squad IS NULL", ()) if squad is None else ("t.squad = ?",
                                                         (squad,))


def _slots_and_hold(conn, project, squad=None):
    """``(max_workers or None, the stored hold or None)`` in one
    statement: the project's slots and hold, or a squad's slots (a hold
    is the PM's, for the supervisor's slots only); ``(None, None)`` when
    no worker ever ran in the project."""
    m, rec, _own, _ran = _read(conn, project, squad)
    return (m, rec) if _ran and m else (None, None)


def _read(conn, project, squad=None):
    """``(max_workers, hold, own, ran)`` in one statement: the scope's
    slots, the PM's stored hold, the project's per-model counts
    (:mod:`pmtool.model_slots`; ``{}`` for a squad) and whether a worker
    ever ran in the project."""
    ran = ("(SELECT 1 FROM events WHERE project = ? AND kind = 'run_start'"
           " LIMIT 1)")
    own = None
    if squad is None:
        from pmtool import model_slots
        row = conn.execute(
            "SELECT (SELECT max_workers FROM projects WHERE name = ?),"
            " (SELECT value FROM prefs WHERE scope = 'project' AND"
            " project = ? AND key = ?), " + ran + ", (SELECT value FROM"
            " prefs WHERE scope = 'project' AND project = ? AND key = ?)",
            (project, project, HOLD_KEY, project, project,
             model_slots.KEY)).fetchone()
        own = model_slots.parse(row[3]) if row and row[3] else {}
    else:
        row = conn.execute(
            "SELECT max_workers, NULL, " + ran + " FROM squads WHERE"
            " project = ? AND name = ?", (project, project, squad)).fetchone()
    if row is None:
        return None, None, {}, False
    return (int(row[0]) if row[0] else None, _load(row[1]), own or {},
            bool(row[2]))


def open_runs(conn, project, squad=None):
    """``[{slug, run, event, started, pid}]``: the scope's open runs on
    tasks not done, one statement."""
    where, args = _scope_sql(squad)
    rows = conn.execute(
        "SELECT o.slug, o.s, e.ts, e.data FROM (SELECT t.slug AS slug,"
        " MAX(CASE WHEN e.kind = 'run_start' THEN e.id END) AS s,"
        " MAX(CASE WHEN e.kind = 'run_finish' THEN e.id END) AS f"
        " FROM events e JOIN tasks t ON t.id = e.task_id"
        " WHERE e.project = ? AND e.kind IN ('run_start', 'run_finish')"
        " AND t.status != 'done' AND " + where +
        " GROUP BY e.task_id) o JOIN events e ON e.id = o.s"
        " WHERE o.s > COALESCE(o.f, 0) ORDER BY o.s",
        (project,) + args).fetchall()
    out = []
    for slug, eid, ts, raw in rows:
        try:
            d = json.loads(raw) if raw else {}
        except ValueError:
            d = {}
        pid = d.get("pid") if isinstance(d, dict) else None
        out.append({"slug": slug, "run": (d or {}).get("run"), "event": eid,
                    "started": ts,
                    "pid": pid if isinstance(pid, int) else None})
    return out


def ready(conn, project, squad=None):
    """``(here, planned)``: slugs of the scope's ready tasks in the active
    sprint, and in planned sprints (run order), each in ``pm next``'s
    order (priority, then the manual order). One statement."""
    where, args = _scope_sql(squad)
    rows = conn.execute(
        "SELECT t.slug, s.status FROM tasks t JOIN sprints s ON"
        " s.project = t.project AND s.name = t.sprint"
        " WHERE t.project = ? AND t.status = 'backlog' AND t.owner != 'you'"
        " AND s.status IN ('active', 'planned') AND " + where +
        " AND NOT EXISTS (SELECT 1 FROM task_deps d LEFT JOIN tasks dt"
        "   ON dt.id = d.dep_id WHERE d.task_id = t.id AND"
        "   (dt.id IS NULL OR dt.status != 'done'))"
        " AND NOT EXISTS (SELECT 1 FROM tasks c WHERE c.parent = t.id)"
        " ORDER BY s.status = 'planned', s.position, CASE t.priority"
        " WHEN 'P0' THEN 0 WHEN 'P1' THEN 1 WHEN 'P2' THEN 2 ELSE 3 END,"
        " t.rank, t.created, t.rowid", (project,) + args).fetchall()
    here = [r[0] for r in rows if r[1] == "active"]
    planned = [r[0] for r in rows if r[1] == "planned"]
    return here, planned


def _load(raw):
    try:
        v = json.loads(raw) if raw else None
    except (TypeError, ValueError):
        return None
    return v if isinstance(v, dict) else None


def _pref(conn, project, key):
    row = conn.execute("SELECT value FROM prefs WHERE scope = 'project' AND"
                       " project = ? AND key = ?", (project, key)).fetchone()
    return _load(row[0]) if row is not None else None


def _put_pref(conn, project, key, value):
    conn.execute(
        "INSERT INTO prefs (scope, project, key, value, updated) VALUES"
        " ('project', ?, ?, ?, ?) ON CONFLICT (scope, project, key) DO"
        " UPDATE SET value = excluded.value, updated = excluded.updated",
        (project, key, json.dumps(value, sort_keys=True), _iso(_now())))


def hold_record(conn, project):
    """The last hold stated (lapsed or cleared ones too), or None."""
    return _pref(conn, project, HOLD_KEY)


def active_hold(rec, now=None):
    """``{reason, since, until, by, minutes_left}`` while ``rec`` (the
    stored hold) holds, else None."""
    if not rec or rec.get("cleared"):
        return None
    now = _now() if now is None else now
    until = _ts(rec.get("until"))
    if until is None or until <= now:
        return None
    return {"reason": rec.get("reason") or "", "since": rec.get("since"),
            "until": rec.get("until"), "by": rec.get("by") or "pm",
            "minutes_left": max(1, int((until - now + 59) // 60))}


def entry(conn, project, squad=None, now=None):
    """The idle-slots entry for the supervisor (``squad`` None) or a
    squad, or None when all is well (module docstring). With per-model
    slots (:mod:`pmtool.model_slots`), the first of :func:`entries`."""
    es = entries(conn, project, squad, now)
    return es[0] if es else None


def entries(conn, project, squad=None, now=None):
    """``[entry]``: one per pool with free slots and ready work (the
    module docstring's rule, per pool). With no per-model slots, or for a
    squad, at most one entry, exactly as before; else each pool's carries
    ``model`` (None: the shared pool)."""
    m, rec, own, ran = _read(conn, project, squad)
    if not ran or not (m or own):
        return []
    here, planned = ready(conn, project, squad)
    if not here and not planned:
        return []  # the usual quiet case: two statements
    now = _now() if now is None else now
    if not own:
        e = _build(conn, project, squad, m, rec, open_runs(conn, project,
                                                           squad),
                   here, planned, now)
        return [e] if e else []
    from pmtool import model_slots
    by_run = model_slots.split_runs(model_slots.open_runs(conn, project),
                                    own)
    routes = model_slots.routed(conn, project, here + planned)
    h = model_slots.split_ready(here, routes, own)
    p = model_slots.split_ready(planned, routes, own)
    out, full = [], []
    for pool in [None] + sorted(own):
        n = (m or 0) if pool is None else own[pool]
        runs = by_run[pool]
        e = _build(conn, project, None, n, rec, runs, h[pool], p[pool], now,
                   model=pool) if n else None
        if e:
            out.append(e)
        elif pool is not None and (h[pool] or p[pool]) and len(runs) >= n:
            full.append({"model": pool, "slots": n, "running": len(runs),
                         "waiting": len(h[pool]) + len(p[pool])})
    for e in out:
        e["full_pools"] = full
    hold = active_hold(rec, now)
    if hold and len(out) > 1:
        # One hold for every pool: one entry, whose line names them all.
        out = [dict(out[0], held_pools=[dict(x, full_pools=[])
                                          for x in out[1:]])]
    return out


def _build(conn, project, squad, m, rec, runs, here, planned, now,
           model=False):
    """One pool's entry (``model`` False: the only pool, as before), or
    None when it has no free slot (stale runs aside) or nothing ready."""
    if not here and not planned:
        return None
    stale, events = [], {}
    from pmtool import hosts
    for r in runs:
        t = _ts(r["started"])
        hours = (now - t) / 3600.0 if t is not None else 0
        if hours >= STALE_HOURS and not (r["pid"] and hosts._alive(r["pid"])):
            stale.append({"slug": r["slug"], "run": r["run"],
                          "hours": int(hours), "seen_alive_until": None})
            events[r["slug"]] = r["event"]
    if len(runs) - len(stale) >= m:
        return None  # full (and none of it looks dead)
    marks = alive_marks(conn, project) if stale else {}
    for s in stale:
        s["seen_alive_until"] = seen_alive_until(
            marks.get(s["slug"]), events[s["slug"]], now)
    hold = active_hold(rec, now)
    out = {"scope": "squad" if squad else "project", "squad": squad,
           "max_workers": m, "running": len(runs),
           "free": max(0, m - len(runs)), "ready": len(here) + len(planned),
           "ready_here": here[:CAP], "ready_here_count": len(here),
           "ready_in_planned_sprints": planned[:CAP],
           "ready_in_planned_count": len(planned), "stale_runs": stale,
           "hold": hold,
           # What the wait compares to know the situation changed.
           "_runs": [r["event"] for r in runs], "_ready": here + planned,
           "_stale": {s["slug"]: events[s["slug"]] for s in stale
                      if not s["seen_alive_until"]},
           "_marks": {s["slug"]: _ts((marks.get(s["slug"]) or {})
                                     .get("until")) for s in stale}}
    if model is not False:
        out["model"] = model
    if hold or (not out["free"] and not out["_stale"]):
        # A hold; or no slot free and every stale run seen alive: shown,
        # but nothing waits on the PM for it.
        out["counts"] = False
    return out


def public(e):
    """``e`` without the keys only :func:`wake` reads."""
    if not isinstance(e, dict):
        return e
    out = {k: v for k, v in e.items() if not k.startswith("_")}
    if out.get("held_pools"):
        out["held_pools"] = [public(x) for x in out["held_pools"]]
    return out


def for_needs_pm(conn, project):
    """needs_pm's ``idle_slots`` kind: one entry per pool, or ``[]``."""
    return [public(e) for e in entries(conn, project)]


# ---------------------------------------------------------------- the wait

def _last_activity(conn, project):
    marks = ",".join("?" * len(_ACTIVITY))
    row = conn.execute(
        "SELECT ts FROM events WHERE id = (SELECT MAX(id) FROM events WHERE"
        " project = ? AND kind IN (%s))" % marks,
        (project,) + _ACTIVITY).fetchone()
    return _ts(row[0]) if row else None


def _run_mark(conn, project):
    """The id of the project's latest run start or finish: a slot that
    filled and freed again since the PM was told is a new situation."""
    row = conn.execute("SELECT MAX(id) FROM events WHERE project = ? AND"
                       " kind IN ('run_start', 'run_finish')",
                       (project,)).fetchone()
    return row[0] if row else None


def _hold_mark(rec):
    return (rec or {}).get("since")


def wake(conn, project, now=None):
    """For ``pm request wait``: ``(entry or None, due_in)``. The entry
    (public) when the wait should return for idle slots now; else None
    and the seconds until it might (None: not before something changes).
    Reads only; :func:`told` records that the PM was told."""
    now = _now() if now is None else now
    e = entry(conn, project, now=now)
    if e is None or e.get("hold") or e.get("counts") is False:
        return None, None
    rec = hold_record(conn, project)
    start = _last_activity(conn, project)
    if rec:  # a hold that lapsed by itself starts the grace at its end
        for k in ("until", "cleared"):
            t = _ts(rec.get(k))
            if t is not None and t <= now:
                start = max(start or 0, t)
    if start is not None and now - start < GRACE_S:
        return None, GRACE_S - (now - start)
    t = _pref(conn, project, TOLD_KEY)
    if not e["free"]:  # no slot free: only stale runs, each told once
        return _stale_wake(e, t, now)
    if t is not None:
        at = _ts(t.get("at")) or 0
        same = (t.get("run_mark") == _run_mark(conn, project) and
                set(e["_ready"]) <= set(t.get("ready") or []) and
                t.get("hold") == _hold_mark(rec))
        if same and now - at < REPEAT_S:
            return None, REPEAT_S - (now - at)
    e = dict(e, _hold=_hold_mark(rec), _run_mark=_run_mark(conn, project),
             woke_for="free_slots", why=facts(e))
    return e, 0


def wake_pools(conn, project, now=None):
    """:func:`wake` per pool, for ``pm request wait``: ``([entry], due_in)``
    with the entries (not yet public) the wait should return for now, and
    else ``[]`` and the seconds until one might. With no per-model slots it
    is :func:`wake` itself. A situation is kept per pool (``pools`` in the
    record :func:`told_pools` writes): the project's latest run start or
    finish, the pool's ready slugs and the hold."""
    m, rec, own, ran = _read(conn, project)
    if not own:
        e, due = wake(conn, project, now)
        return ([e] if e else []), due
    now = _now() if now is None else now
    es = [e for e in entries(conn, project, now=now)
          if not e.get("hold") and e.get("counts") is not False]
    if not es:
        return [], None
    start = _last_activity(conn, project)
    if rec:  # a hold that lapsed by itself starts the grace at its end
        for k in ("until", "cleared"):
            t = _ts(rec.get(k))
            if t is not None and t <= now:
                start = max(start or 0, t)
    if start is not None and now - start < GRACE_S:
        return [], GRACE_S - (now - start)
    t = _pref(conn, project, TOLD_KEY) or {}
    told_pools_rec = t.get("pools") if isinstance(t.get("pools"), dict) \
        else {}
    out, later, mark = [], [], _run_mark(conn, project)
    for e in es:
        if not e["free"]:
            w, due = _stale_wake(e, t, now)
        else:
            w, due = _pool_wake(e, told_pools_rec.get(_pool_key(e)), rec,
                                mark, now)
        if w is not None:
            out.append(w)
        elif due is not None:
            later.append(due)
    if out:
        return out, None
    return [], (min(later) if later else None)


def _pool_key(e):
    """The told record's key for a pool: the model's name, ``""`` for the
    shared one."""
    return e.get("model") or ""


def _pool_wake(e, t, rec, mark, now):
    """One pool with free slots: ``(e to wake for, None)`` or ``(None,
    seconds until it may again)``. As for the single pool, a run started
    or finished anywhere in the project since (``mark``) is news."""
    if isinstance(t, dict):
        at = _ts(t.get("at")) or 0
        same = (t.get("run_mark") == mark and
                set(e["_ready"]) <= set(t.get("ready") or []) and
                t.get("hold") == _hold_mark(rec))
        if same and now - at < REPEAT_S:
            return None, REPEAT_S - (now - at)
    return dict(e, _hold=_hold_mark(rec), _run_mark=mark,
                woke_for="free_slots", why=facts(e)), None


def told_pools(conn, project, es, now=None):
    """Record that the PM was woken for the entries ``es`` (from
    :func:`wake_pools`). With no per-model slots it is :func:`told`.
    Never raises."""
    es = [e for e in es or [] if isinstance(e, dict)]
    if not es:
        return
    if len(es) == 1 and "model" not in es[0]:
        return told(conn, project, es[0], now)
    import sqlite3
    now = _now() if now is None else now
    prev = _pref(conn, project, TOLD_KEY) or {}
    open_ev = set()
    for e in es:
        open_ev.update(str(x) for x in e.get("_runs") or [])
    told_stale = dict(prev.get("stale") or {})
    pools = dict(prev.get("pools") or {}) \
        if isinstance(prev.get("pools"), dict) else {}
    for e in es:
        named = e.get("_stale") or {}
        if e.get("woke_for") == "stale_runs":
            named = {k: v for k, v in named.items() if k in e["stale_due"]}
        for ev in named.values():
            told_stale[str(ev)] = _iso(now)
        if e.get("woke_for") != "stale_runs":
            pools[_pool_key(e)] = {"at": _iso(now),
                                   "runs": e.get("_runs") or [],
                                   "run_mark": e.get("_run_mark"),
                                   "ready": e.get("_ready") or [],
                                   "hold": e.get("_hold")}
    rec = dict(prev, stale=told_stale, pools=pools)
    try:
        with conn:
            _put_pref(conn, project, TOLD_KEY, rec)
    except sqlite3.Error:
        try:
            if conn.in_transaction:
                conn.rollback()
        except sqlite3.Error:
            pass


def _stale_wake(e, t, now):
    """:func:`wake` when no slot is free: ``(e, 0)`` for the stale runs
    not marked alive that the PM was not told about (or told
    :data:`REPEAT_S` ago, or before a mark on it lapsed), else ``(None,
    seconds until one is due or None)``."""
    told_at = (t or {}).get("stale") or {}
    due, later = [], []
    for s in e["stale_runs"]:
        ev = e["_stale"].get(s["slug"])
        if ev is None:
            continue  # seen alive
        at = _ts(told_at.get(str(ev)))
        mark = e["_marks"].get(s["slug"])
        if at is None or now - at >= REPEAT_S or (mark and at < mark):
            due.append(s)
        else:
            later.append(REPEAT_S - (now - at))
    if not due:
        return None, (min(later) if later else None)
    return dict(e, woke_for="stale_runs", stale_due=[s["slug"] for s in due],
                why="; ".join(stale_why(s) for s in due)), 0


def stale_why(s):
    """Why the wait returned for the stale run ``s``, and what to do."""
    return ("run %s has been open %d hours: check its processes, then `pm "
            "run alive %s --minutes 120`, or `pm run finish %s --outcome "
            "abandoned`" % (s["slug"], s["hours"], s["slug"], s["slug"]))


def told(conn, project, e, now=None):
    """Record that the PM was woken for ``e`` (from :func:`wake`, before
    :func:`public`). Never raises: the wait's answer comes first."""
    import sqlite3
    now = _now() if now is None else now
    prev = _pref(conn, project, TOLD_KEY) or {}
    # The stale runs named in this wake (by their run_start event), kept
    # for the open runs only.
    told_stale = {k: v for k, v in (prev.get("stale") or {}).items()
                  if k in {str(x) for x in e.get("_runs") or []}}
    named = e.get("_stale") or {}
    if e.get("woke_for") == "stale_runs":
        named = {k: v for k, v in named.items() if k in e["stale_due"]}
    for ev in named.values():
        told_stale[str(ev)] = _iso(now)
    if e.get("woke_for") == "stale_runs":  # the slots' situation as it was
        rec = dict(prev, stale=told_stale)
    else:
        rec = {"at": _iso(now), "runs": e.get("_runs") or [],
               "run_mark": e.get("_run_mark"),
               "ready": e.get("_ready") or [], "hold": e.get("_hold"),
               "stale": told_stale}
    try:
        with conn:
            _put_pref(conn, project, TOLD_KEY, rec)
    except sqlite3.Error:
        try:
            if conn.in_transaction:
                conn.rollback()
        except sqlite3.Error:
            pass


# ---------------------------------------------------------------- seen alive

def alive_marks(conn, project):
    """``{slug: mark}`` the PM stated with ``pm run alive`` (lapsed ones
    too, until the run finishes)."""
    return _pref(conn, project, ALIVE_KEY) or {}


def seen_alive_until(mark, event, now=None):
    """``mark``'s ``until`` while it holds for the run whose ``run_start``
    is ``event``, else None."""
    if not isinstance(mark, dict) or mark.get("event") != event:
        return None
    until = _ts(mark.get("until"))
    now = _now() if now is None else now
    return mark["until"] if until is not None and until > now else None


def set_alive(conn, project, task, run, minutes, note, by):
    """Mark ``run`` (an open run of ``task``: ``{run, event}``) as seen
    alive for ``minutes``: stored and logged; returns the mark."""
    from pmtool import db
    now = _now()
    mark = {"run": run["run"], "event": run["event"], "since": _iso(now),
            "minutes": minutes, "until": _iso(now + 60 * minutes),
            "note": note, "by": by}
    with conn:
        marks = alive_marks(conn, project)
        marks[task["slug"]] = mark
        _put_pref(conn, project, ALIVE_KEY, marks)
        db._log(conn, project, EVENT_ALIVE, task["id"], {
            "run": run["run"], "minutes": minutes, "until": mark["until"],
            "note": note, "by": by})
    return mark


def clear_alive(conn, project, slug):
    """Drop ``slug``'s mark (``pm run finish``; inside its transaction)."""
    marks = alive_marks(conn, project)
    if slug in marks:
        del marks[slug]
        _put_pref(conn, project, ALIVE_KEY, marks)


# ---------------------------------------------------------------- the hold

def set_hold(conn, project, reason, minutes, by):
    """State a hold (``reason`` already prepared for its writer): stored
    and logged; returns the record."""
    from pmtool import db
    now = _now()
    rec = {"reason": reason, "since": _iso(now), "minutes": minutes,
           "until": _iso(now + 60 * minutes), "by": by}
    with conn:
        _put_pref(conn, project, HOLD_KEY, rec)
        db._log(conn, project, EVENT_HOLD, None, {
            "reason": reason, "minutes": minutes, "until": rec["until"],
            "by": by})
    return rec


def clear_hold(conn, project, by):
    """End the hold now; returns the hold that was ended, or None."""
    from pmtool import db
    rec = hold_record(conn, project)
    if active_hold(rec) is None:
        return None
    ended = dict(rec, cleared=_iso(_now()), cleared_by=by)
    with conn:
        _put_pref(conn, project, HOLD_KEY, ended)
        db._log(conn, project, EVENT_CLEAR, None, {
            "since": rec.get("since"), "by": by})
    return ended


# ---------------------------------------------------------------- text

def _clock(iso):
    t = _ts(iso)
    return _iso(t)[11:16] + " UTC" if t is not None else "?"


def _slugs(shown, total):
    s = ", ".join(shown)
    return s + (" and %d more" % (total - len(shown)) if total > len(shown)
                else "")


def facts(e):
    """``5 of 6 worker slots free, 14 tasks ready (in the active sprint:
    a, b; in planned sprints: c and 9 more)``; slugs are checked. A
    pool's entry (``model`` in it) says its pool: ``2 of 4 gpt-6.2-sol
    slots free, 3 tasks ready for it (a, b, c)``, ``1 of 3 shared slots
    free, 2 tasks ready (...)``, then each full pool tasks wait for."""
    if "model" in e:
        return _pool_facts(e)
    bits = []
    if e["ready_here_count"]:
        bits.append("in the active sprint: " + _slugs(
            e["ready_here"], e["ready_here_count"]))
    if e["ready_in_planned_count"]:
        bits.append("in planned sprints: " + _slugs(
            e["ready_in_planned_sprints"], e["ready_in_planned_count"]))
    who = " of squad %s" % e["squad"] if e.get("squad") else ""
    s = "%d of %d worker slot%s%s free, %d task%s ready (%s)" % (
        e["free"], e["max_workers"],
        "" if e["max_workers"] == 1 else "s", who, e["ready"],
        "" if e["ready"] == 1 else "s", "; ".join(bits))
    return s + _stale_facts(e)


def _stale_facts(e):
    s = ""
    for r in e.get("stale_runs") or []:
        if r.get("seen_alive_until"):
            s += ("; run #%s of %s open %d h, seen alive until %s"
                  % (r["run"] or "?", r["slug"], r["hours"],
                     _clock(r["seen_alive_until"])))
        else:
            s += ("; run #%s of %s open %d h with no live process: pm "
                  "recover checks it, or pm run alive %s says it is alive"
                  % (r["run"] or "?", r["slug"], r["hours"], r["slug"]))
    return s


def _pool_facts(e):
    m = e["model"]
    if m is None:
        bits = []
        if e["ready_here_count"]:
            bits.append("in the active sprint: " + _slugs(
                e["ready_here"], e["ready_here_count"]))
        if e["ready_in_planned_count"]:
            bits.append("in planned sprints: " + _slugs(
                e["ready_in_planned_sprints"], e["ready_in_planned_count"]))
        s = "%d of %d shared slot%s free, %d task%s ready (%s)" % (
            e["free"], e["max_workers"], "" if e["max_workers"] == 1
            else "s", e["ready"], "" if e["ready"] == 1 else "s",
            "; ".join(bits))
    else:
        bits = []
        if e["ready_here_count"]:
            bits.append(_slugs(e["ready_here"], e["ready_here_count"]))
        if e["ready_in_planned_count"]:
            bits.append("in planned sprints: " + _slugs(
                e["ready_in_planned_sprints"], e["ready_in_planned_count"]))
        s = "%d of %d %s slot%s free, %d task%s ready for it (%s)" % (
            e["free"], e["max_workers"], m, "" if e["max_workers"] == 1
            else "s", e["ready"], "" if e["ready"] == 1 else "s",
            "; ".join(bits))
    s += _stale_facts(e)
    for f in e.get("held_pools") or []:
        s += "; " + facts(f)
    for f in e.get("full_pools") or []:
        s += "; " + full_text(f)
    return s


def pool_lines(es):
    """Each pool's facts on a line of its own, the shared pool first, then
    each full pool tasks wait for (``pm pm hold``'s text). ``es`` are
    :func:`entries`: a hold's one entry gives its own pool and each of its
    ``held_pools``. With no per-model slots: the one entry's :func:`facts`,
    as before. A pool's line starts with a capital; a model's name is kept
    as it is."""
    if len(es) == 1 and "model" not in es[0]:
        flat, full = es, []
    else:
        flat, full = [], []
        for e in es:
            for x in [e] + list(e.get("held_pools") or []):
                flat.append(dict(x, held_pools=[], full_pools=[]))
            for f in e.get("full_pools") or []:
                if f not in full:
                    full.append(f)
    lines = [facts(e) for e in flat]
    return [s[0].upper() + s[1:] for s in lines] + [full_text(f)
                                                    for f in full]


def todos(es):
    """What to do about the entries ``es``, each sentence once however many
    pools say it (:func:`todo`), in their order."""
    out = []
    for e in es:
        t = todo(e)
        if t not in out:
            out.append(t)
    return out


def full_text(f):
    """``gpt-6.2-sol: 4 of 4 slots in use; 3 tasks wait for it``: a full
    pool never lends a slot to another."""
    return "%s: %d of %d slot%s in use; %d task%s wait%s for it" % (
        f["model"], f["running"], f["slots"], "" if f["slots"] == 1 else "s",
        f["waiting"], "" if f["waiting"] == 1 else "s",
        "s" if f["waiting"] == 1 else "")


def todo(e):
    """What to do about the entry ``e``: :data:`TODO`, or
    :data:`TODO_STALE` when no slot is free (only stale runs)."""
    return TODO if e.get("free") else TODO_STALE


TODO = ("start a worker on each free slot now (pm next; move ready tasks of "
        "planned sprints into the active sprint first), or state why you "
        "hold them (pm pm hold --reason TEXT)")
TODO_STALE = ("check each run open for hours: its processes, then pm run "
              "alive SLUG --minutes N, or pm run finish SLUG --outcome "
              "abandoned")
TODO_LEAD = ("start a worker on each free slot now (pm next), pulling "
             "your squad's ready tasks of planned sprints in")


def held_line(e, user=None):
    """The hold, for a command's first line: what the PM said, since and
    until when, and the free slots anyway. The reason is quoted for an
    agent reader."""
    from pmtool import ref_fence
    h, f = e["hold"], facts(e)
    return ("Worker slots held by %s since %s, until %s (%d min left): %s. "
            "%s; pm pm hold --clear ends the hold." % (
                "you" if h.get("by") == "you" else "the PM",
                _clock(h["since"]), _clock(h["until"]), h["minutes_left"],
                ref_fence.quote(h["reason"], user=user), f[0].upper() + f[1:]))


def decorate_lead(ctx, project, data, text):
    """A squad lead's ``pm status`` / ``pm next`` / ``pm run finish``: its
    own squad's idle slots first (``idle_slots`` in ``--json``). Unchanged
    for anyone else; never fails the command."""
    try:
        from pmtool import db, hosts
        actor = hosts.detect()
        if actor["role"] != "lead" or not actor.get("squad"):
            return data, text
        e = entry(ctx.conn, project, squad=db.slugify(actor["squad"]))
    except Exception:  # noqa: BLE001 - the command's result comes first
        return data, text
    if not e:
        return data, text
    data = dict(data, idle_slots=public(e))
    line = "Worker slots idle: %s. %s, then go on." % (
        facts(e), TODO_LEAD[0].upper() + TODO_LEAD[1:])
    return data, (line + "\n" + text) if text else line
