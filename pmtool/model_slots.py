"""Worker slots per model (docs/spikes/mixed-model-routing.md, 6.1).

The user: "max 4 sol plus the opus workers that we have right now". A
model with a slot count of its own in a project is a **pool** of its own:
its open runs count against that count and not against the project's
``max_workers``. Every other model shares ``max_workers``, as before. So
with ``max_workers`` 3 and ``gpt-6.2-sol`` 4, seven workers can run at once.

* **A pool is named by the registered model a run used** (the run's
  ``model``), not by its runner: astra and sol are two pools, and an Opus
  task under a Codex PM (runner ``claude``) is in Opus's.
* **Stored** as the project pref :data:`KEY`, a JSON object ``{"gpt-6.2-sol":
  4}`` (the ``prefs`` table: no migration). Counts are whole numbers
  0..:data:`MAX` (0: no runs on that model in this project); a name must be
  a registered model. Slots are a project's, like ``max_workers``; the
  registry is shared by every project, so they are not a model option.
  ``pm prefs set`` and ``PUT /api/prefs`` refuse the key: it is written
  only by ``pm project slots`` (:mod:`pmtool.model_slots_cli`, PM-only in
  :mod:`pmtool.pm_gate`) and ``POST /api/model-slots/<project>``.
* **Counted:** an own pool counts the project's open runs on that model,
  a squad's too (one account); the shared pool counts open runs on
  supervisor-level tasks whose model has no count of its own (a squad
  keeps its own ``max_workers`` as before). A ready task belongs to the
  pool of its routed model (:func:`pmtool.routing.decide`).
* **At the limit** ``pm run start`` and ``pm worker launch`` refuse a run
  on a model whose own pool is full (:func:`refusal`), before any claim,
  worktree or run. A worker claim reserves capacity until its run is
  recorded or the launch fails. The shared pool is reported, never refused.
  A full pool never lends slots to another.

* **Skill board saved job runs** (docs/skill-board.md, section 3) that are
  starting, running or stopping count once in the pool of the model they
  run on, as ``skill run #N`` (:func:`skill_runs`): a worker launch counts
  them, and :func:`skill_full` refuses a saved job run when its pool is
  full, the shared pool included (``max_workers``), counting pending
  worker reservations. A waiting run holds no slot.

The idle-slots line and ``pm request wait``'s wake-up per pool are in
:mod:`pmtool.idle_slots`. Standard library only.
"""

import json

KEY = "workers.model_slots"
MAX = 32
SHARED = "shared (every other model)"


def parse(raw):
    """``{model: count}`` from the stored JSON text (or a dict), keeping
    only well-formed entries; ``{}`` for anything else."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return {}
    if not isinstance(raw, dict):
        return {}
    return {k: v for k, v in sorted(raw.items())
            if isinstance(k, str) and k and isinstance(v, int)
            and not isinstance(v, bool) and 0 <= v <= MAX}


def load(conn, project):
    """The project's per-model counts, ``{}`` when none (one statement)."""
    row = conn.execute("SELECT value FROM prefs WHERE scope = 'project' AND"
                       " project = ? AND key = ?", (project, KEY)).fetchone()
    return parse(row[0]) if row else {}


def check_count(value):
    """``value`` as a count 0..:data:`MAX`, else ValueError."""
    if isinstance(value, bool):
        value = None
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        value = int(value.strip())
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if not isinstance(value, int) or not 0 <= value <= MAX:
        raise ValueError("a model's worker slots are a whole number from 0 "
                         "to %d (0: no runs on that model in this project), "
                         "or - to share max_workers again" % MAX)
    return value


def set_count(conn, project, model, count):
    """Give ``model`` ``count`` slots of its own in ``project`` (None: back
    to sharing ``max_workers``). Logged as ``pref_set``/``pref_unset``.
    Returns ``{model, slots, changed}``."""
    from pmtool import db, models, prefs
    if db.get_project(conn, project) is None:
        raise ValueError("unknown project %r" % project)
    if not isinstance(model, str) or not model:
        raise ValueError("name a registered model (pm model list)")
    own = load(conn, project)
    if count is None:
        if model not in own:
            return {"model": model, "slots": None, "changed": False}
        del own[model]
    else:
        count = check_count(count)
        if models.get_model(conn, model) is None:
            raise ValueError("model %r is not registered (pm model list; "
                             "pm model add)" % model)
        if own.get(model) == count:
            return {"model": model, "slots": count, "changed": False}
        own[model] = count
    prefs.set_pref(conn, "project", KEY, own or None, project)
    return {"model": model, "slots": count, "changed": True}


# ---------------------------------------------------------------- counting

def open_runs(conn, project):
    """``[{slug, squad, model, run, event, started, pid}]``: every open run
    of the project on a task not done, squads' too. One statement."""
    rows = conn.execute(
        "SELECT o.slug, o.squad, o.s, e.ts, e.data FROM (SELECT t.slug AS"
        " slug, t.squad AS squad,"
        " MAX(CASE WHEN e.kind = 'run_start' THEN e.id END) AS s,"
        " MAX(CASE WHEN e.kind = 'run_finish' THEN e.id END) AS f"
        " FROM events e JOIN tasks t ON t.id = e.task_id"
        " WHERE e.project = ? AND e.kind IN ('run_start', 'run_finish')"
        " AND t.status != 'done' GROUP BY e.task_id) o"
        " JOIN events e ON e.id = o.s WHERE o.s > COALESCE(o.f, 0)"
        " ORDER BY o.s", (project,)).fetchall()
    out = []
    for slug, squad, eid, ts, raw in rows:
        try:
            d = json.loads(raw) if raw else {}
        except ValueError:
            d = {}
        d = d if isinstance(d, dict) else {}
        pid = d.get("pid")
        model = d.get("model")
        out.append({"slug": slug, "squad": squad, "run": d.get("run"),
                    "model": model if isinstance(model, str) else None,
                    "event": eid, "started": ts,
                    "pid": pid if isinstance(pid, int) else None})
    return out


SKILL_SLOT_STATES = ("starting", "running", "stopping")


def skill_runs(conn, project):
    """``[{kind: "skill", run, model}]``: the project's saved job runs that
    hold a worker slot now (one statement)."""
    import sqlite3
    try:
        rows = conn.execute(
            "SELECT id, json_extract(snapshot_json, '$.model') FROM"
            " skill_runs WHERE project = ? AND state IN ('starting',"
            " 'running', 'stopping') ORDER BY id", (project,)).fetchall()
    except sqlite3.OperationalError:  # a database before saved jobs
        return []
    return [{"kind": "skill", "run": r[0],
             "model": r[1] if isinstance(r[1], str) else None} for r in rows]


def skill_label(r):
    return "skill run #%d" % r["run"]


def skill_full(conn, project, model, run=None):
    """Whether a saved job run on ``model`` would go over its pool: the
    model's own slots, else the shared pool (``max_workers``), counting
    open worker runs, pending worker reservations and the other saved job
    runs (``run`` itself excluded). Call inside the start's write
    transaction."""
    from pmtool import db, launch_claim
    own = load(conn, project)
    workers = open_runs(conn, project)
    pending = launch_claim.worker_reservation_models(conn, project)
    skills_ = [r for r in skill_runs(conn, project) if r["run"] != run]
    if model in own:
        n = own[model]
        busy = {r["slug"] for r in workers if r["model"] == model}
        busy |= {slug for slug, m in pending if m == model}
        busy |= {skill_label(r) for r in skills_ if r["model"] == model}
    else:
        n = int((db.get_project(conn, project) or {}).get("max_workers") or 0)
        busy = {r["slug"] for r in workers
                if r["squad"] is None and pool_of(r["model"], own) is None}
        busy |= {slug for slug, m in pending if m not in own}
        busy |= {skill_label(r) for r in skills_ if r["model"] not in own}
    return len(busy) >= n


def pool_of(model, own):
    """The pool a run or task on ``model`` belongs to: the model's name
    when it has a count of its own, else None (the shared pool)."""
    return model if model in own else None


def split_runs(runs, own):
    """``{pool: [run]}`` for the PM's pools: the shared pool (None) holds
    supervisor-level runs on models with no count; an own pool every run
    on its model, a squad's too."""
    out = {None: []}
    out.update((m, []) for m in own)
    for r in runs:
        p = pool_of(r["model"], own)
        if p is not None:
            out[p].append(r)
        elif r["squad"] is None:
            out[None].append(r)
    return out


def routed(conn, project, slugs):
    """``{slug: routed model}`` for the project's tasks ``slugs`` (five
    statements whatever their number: the tasks, then routing's own
    four)."""
    if not slugs:
        return {}
    from pmtool import db, routing
    want = set(slugs)
    rows = conn.execute(
        "SELECT slug, model, priority, size, squad, labels FROM tasks"
        " WHERE project = ? AND status = 'backlog'", (project,)).fetchall()
    ctx = routing.load(conn, project)
    out = {}
    for slug, model, prio, size, squad, labels in rows:
        if slug in want:
            out[slug] = routing.decide(ctx, {
                "slug": slug, "model": model, "priority": prio,
                "size": size, "squad": squad,
                "labels": db._load_labels(labels)})["model"]
    return out


def split_ready(slugs, routes, own):
    """``{pool: [slug]}`` keeping ``slugs``' order."""
    out = {None: []}
    out.update((m, []) for m in own)
    for s in slugs:
        out[pool_of(routes.get(s), own)].append(s)
    return out


def pools(conn, project, own=None):
    """The project's pools, shared first: ``[{model: None | NAME, slots,
    running, free, ready: [slugs] (at most idle_slots.CAP), ready_count}]``.
    Ready counts the supervisor's ready tasks in the active and planned
    sprints (as the idle-slots line does)."""
    from pmtool import db, idle_slots
    own = load(conn, project) if own is None else own
    proj = db.get_project(conn, project) or {}
    here, planned = idle_slots.ready(conn, project)
    slugs = here + planned
    by_run = split_runs(open_runs(conn, project), own)
    for r in skill_runs(conn, project):  # saved job runs, one slot each
        by_run[pool_of(r["model"], own)].append(r)
    by_ready = split_ready(slugs, routed(conn, project, slugs) if own
                           else {}, own)
    out = []
    for m in [None] + sorted(own):
        n = int(proj.get("max_workers") or 0) if m is None else own[m]
        running = len(by_run[m])
        ready = by_ready[m]
        out.append({"model": m, "slots": n, "running": running,
                    "free": max(0, n - running),
                    "ready": ready[:idle_slots.CAP],
                    "ready_count": len(ready)})
    return out


def payload(conn, project):
    """``pm project slots --json`` and ``GET /api/model-slots/<project>``:
    ``{project, max_workers, pools}``."""
    from pmtool import db
    proj = db.get_project(conn, project)
    if proj is None:
        raise ValueError("unknown project %r" % project)
    with db.read_tx(conn):
        ps = pools(conn, project)
    return {"project": project, "max_workers": proj.get("max_workers"),
            "pools": ps}


def text(ps):
    """``shared (every other model): 3 slots, 3 running | gpt-6.2-sol: 4
    slots, 1 running``."""
    return " | ".join("%s: %d slot%s, %d running" % (
        SHARED if p["model"] is None else p["model"], p["slots"],
        "" if p["slots"] == 1 else "s", p["running"]) for p in ps)


def for_next(conn, project, tasks):
    """``pm next --json``'s ``slots`` (the pools) and each task's ``pool``
    (the model's name, or None for the shared pool), set in place on
    ``tasks`` (which carry ``routed_model``). None, and nothing set, in a
    project with no per-model slots: one statement."""
    own = load(conn, project)
    if not own:
        return None
    for t in tasks:
        t["pool"] = pool_of(t.get("routed_model"), own)
    return pools(conn, project, own)


# ---------------------------------------------------------------- the limit

def refusal(conn, project, model, slug):
    """The refusal text when a run of ``slug`` on ``model`` would go over
    the model's own slots, else None. Runs of ``slug`` itself don't count
    (a forced start abandons them). Pending worker launches also count.
    Shared models: never refused."""
    own = load(conn, project)
    if model not in own:
        return None
    n = own[model]
    from pmtool import launch_claim
    busy = dict.fromkeys(r["slug"] for r in open_runs(conn, project)
                         if r["model"] == model and r["slug"] != slug)
    # A worker holds its claim until after it records its run. Count it
    # once during the overlap, and count claims even before a run exists.
    busy.update(dict.fromkeys(launch_claim.worker_reservations(
        conn, project, model)))
    # Saved job runs on this model hold a slot each (docs/skill-board.md).
    busy.update(dict.fromkeys(skill_label(r) for r in skill_runs(
        conn, project) if r["model"] == model))
    if len(busy) < n:
        return None
    return ("pm did not start %s: model %s has %d of %d worker slots in use "
            "in project %s (running: %s). Wait for one to end, or change it "
            "with `pm project slots %s N`." % (
                slug, model, len(busy), n, project,
                ", ".join(busy) or "none", model))


def check(conn, project, model, slug):
    """:func:`refusal` as an error (``cli.PMError``), for ``pm run start``
    and ``pm worker launch``."""
    from pmtool import db
    with db.read_tx(conn):
        why = refusal(conn, project, model, slug)
    if why:
        from pmtool import cli
        raise cli.PMError(why)
