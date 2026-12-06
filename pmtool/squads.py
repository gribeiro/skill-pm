"""Squads: a project split into teams, each with its own board, lead PM
agent and workers, under a supervisor PM. Standard library only.

A squad owns a set of repo-relative path globs (its ``scope``); tasks carry
an optional ``squad`` (None = supervisor-level). Like :mod:`pmtool.db`,
functions return plain dicts and every write logs an event and commits.
"""

import fnmatch
import json
import time

from pmtool import db, relations  # text_mask: where squad text is checked

SQUAD_STATUSES = ("idle", "running", "stopped")
SQUAD_FIELDS = ("goal", "scope", "status", "lead_session", "lead_pid",
                "max_workers", "worker_model")
SUPERVISOR = "(supervisor)"
_GLOB_CHARS = "*?["
# Seconds a lead liveness check is reused by the board (:func:`board_rows`).
# CLI commands pass ttl=0 and always check afresh.
LIVENESS_TTL = 3.0
# Time source for the liveness cache; tests replace it.
clock = time.monotonic
_LIVE_CACHE = {}        # pid -> (checked at, alive)
_LIVE_CACHE_MAX = 256


# ---------------------------------------------------------------- helpers

def _clean_name(name):
    from pmtool import text_mask
    s = db.slugify(name) if name is not None else ""
    if not s:
        raise ValueError("invalid squad name %r" % (name,))
    return text_mask.check_identifier("squad name", s)


def _check_scope(scope):
    from pmtool import text_mask
    if isinstance(scope, str) or not isinstance(scope, (list, tuple)):
        raise ValueError("scope must be a list of path globs, got %r"
                         % (scope,))
    out = []
    for g in scope:
        if not isinstance(g, str) or not g.strip():
            raise ValueError("scope entries must be non-empty strings, got %r"
                             % (g,))
        g = text_mask.check_identifier("squad scope", _norm_path(g))
        if g and g not in out:
            out.append(g)
    return out


def _check_status(status):
    if status not in SQUAD_STATUSES:
        raise ValueError("invalid squad status %r; expected one of: %s"
                         % (status, ", ".join(SQUAD_STATUSES)))
    return status


def _check_pid(pid):
    if pid is None:
        return None
    if isinstance(pid, bool) or not isinstance(pid, int) or pid < 1:
        raise ValueError("lead_pid must be a positive integer or None, got %r"
                         % (pid,))
    return pid


def _check_session(s):
    from pmtool import text_mask
    return text_mask.check_session_id("lead_session", s)


def _validate(fields):
    if "goal" in fields:
        fields["goal"] = fields["goal"] or ""
    if "scope" in fields:
        fields["scope"] = _check_scope(fields["scope"])
    if "status" in fields:
        _check_status(fields["status"])
    if "lead_pid" in fields:
        fields["lead_pid"] = _check_pid(fields["lead_pid"])
    if "lead_session" in fields:
        fields["lead_session"] = _check_session(fields["lead_session"])
    if "max_workers" in fields:
        fields["max_workers"] = db.check_max_workers(fields["max_workers"])
    if "worker_model" in fields:
        fields["worker_model"] = db.check_worker_model(fields["worker_model"])
    return fields


def _squad_dict(row):
    if row is None:
        return None
    d = dict(row)
    try:
        d["scope"] = json.loads(d["scope"] or "[]")
    except ValueError:
        d["scope"] = []
    return d


def _norm_path(path):
    p = str(path).strip().replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    return p.lstrip("/")


def _require(conn, project, name):
    sq = get_squad(conn, project, name)
    if sq is None:
        raise KeyError("no squad %r in project %r" % (name, project))
    return sq


# ---------------------------------------------------------------- CRUD

def add_squad(conn, project, name, goal="", scope=(), max_workers=3,
              worker_model="opus", writer=None):
    """Add a squad. ``writer``: who wrote the goal
    (:mod:`pmtool.text_mask`; None: an agent, masked)."""
    from pmtool import text_mask
    name = _clean_name(name)
    goal = text_mask.prepare(conn, writer, goal)
    fields = _validate({"goal": goal, "scope": list(scope)
                        if isinstance(scope, tuple) else scope,
                        "max_workers": max_workers,
                        "worker_model": worker_model})
    db.check_worker_model(fields["worker_model"], conn)
    if db.get_project(conn, project) is None:
        raise ValueError("unknown project %r" % (project,))
    if get_squad(conn, project, name) is not None:
        raise ValueError("squad %r already exists in project %r"
                         % (name, project))
    ts = db.now()
    with conn:
        conn.execute(
            "INSERT INTO squads (project, name, goal, scope, max_workers,"
            " worker_model, created, updated) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (project, name, fields["goal"], json.dumps(fields["scope"]),
             fields["max_workers"], fields["worker_model"], ts, ts))
        db._log(conn, project, "squad", None,
                {"action": "create", "name": name, "fields": fields})
    return get_squad(conn, project, name)


# ---------------------------------------------------------------- archive
# A squad is archived when its latest squad_archive / squad_restore event
# is an archive (pmtool/squad_archive.py, README_AGENTS.md "Archiving a
# squad"). Nothing is stored on the row, so no migration: the events are
# the record, and a project rename carries them (events.project).

ARCHIVE_KIND = "squad_archive"
RESTORE_KIND = "squad_restore"

# The squads with their latest archive/restore event and their latest
# removal (``pm squad remove`` of that name), in the same statement as the
# rows: a squad added again under a removed one's name, or a reused row
# id, is not archived (the event's ``created`` must be the row's too).
_SELECT = (
    "SELECT s.*, (SELECT e.id || ' ' || e.kind || ' ' || e.ts || ' ' ||"
    " COALESCE(json_extract(e.data, '$.created'), '') FROM events e"
    " WHERE e.project = s.project AND e.kind IN ('%s', '%s') AND"
    " json_extract(e.data, '$.squad_id') = s.id ORDER BY e.id DESC"
    " LIMIT 1) AS _arch, (SELECT MAX(e.id) FROM events e WHERE"
    " e.project = s.project AND e.kind = 'squad' AND"
    " json_extract(e.data, '$.action') = 'remove' AND"
    " json_extract(e.data, '$.name') = s.name) AS _removed FROM squads s"
    % (ARCHIVE_KIND, RESTORE_KIND))


def _marked(row):
    """:func:`_squad_dict` of a :data:`_SELECT` row, with ``archived``
    (bool) and ``archived_at``."""
    if row is None:
        return None
    d = dict(row)
    arch, removed = d.pop("_arch", None), d.pop("_removed", None)
    on, at = False, None
    if arch:
        eid, kind, ts, created = (arch.split(" ", 3) + ["", "", ""])[:4]
        on = (kind == ARCHIVE_KIND and created == d.get("created") and
              int(eid) > int(removed or 0))
        at = ts if on else None
    sq = _squad_dict(d)
    sq["archived"], sq["archived_at"] = on, at
    return sq


def get_squad(conn, project, name):
    """Squad ``name`` (with ``archived``, ``archived_at``), or None. One
    statement."""
    s = db.slugify(name) if name is not None else ""
    return _marked(conn.execute(
        _SELECT + " WHERE s.project = ? AND s.name = ?",
        (project, s)).fetchone())


def list_squads(conn, project, archived=True):
    """The project's squads by name, each with ``archived`` (bool) and
    ``archived_at``. ``archived=False`` leaves the archived ones out;
    ``"only"`` keeps only them. One statement."""
    out = [_marked(r) for r in conn.execute(
        _SELECT + " WHERE s.project = ? ORDER BY s.name",
        (project,)).fetchall()]
    if archived == "only":
        return [s for s in out if s["archived"]]
    return out if archived else [s for s in out if not s["archived"]]


def is_archived(conn, project, name):
    """True when squad ``name`` exists and is archived."""
    sq = get_squad(conn, project, name)
    return bool(sq and sq["archived"])


def archived_text(name):
    """The one sentence an action refused on an archived squad says."""
    return ("squad %s is archived: restore it first with `pm squad restore "
            "%s`" % (name, name))


class Archived(ValueError):
    """An action an archived squad refuses (exit 2; a 409 on the board's
    squad routes, a 400 elsewhere)."""


def refuse_if_archived(sq):
    """:class:`Archived` when squad ``sq`` (a :func:`get_squad` dict) is
    archived; else ``sq``."""
    if sq and sq.get("archived"):
        raise Archived(archived_text(sq["name"]))
    return sq


def update_squad(conn, project, name, writer=None, **fields):
    """Change a squad's fields. ``writer``: who wrote the goal
    (:mod:`pmtool.text_mask`; None: an agent, masked)."""
    from pmtool import text_mask
    unknown = set(fields) - set(SQUAD_FIELDS)
    if unknown:
        raise ValueError("unknown squad field(s): %s"
                         % ", ".join(sorted(unknown)))
    text_mask.prepare_fields(conn, writer, fields, ("goal",))
    if isinstance(fields.get("scope"), tuple):
        fields["scope"] = list(fields["scope"])
    fields = _validate(fields)
    current = _require(conn, project, name)
    changes = {k: {"old": current[k], "new": v}
               for k, v in fields.items() if current[k] != v}
    if not changes:
        return current
    if "worker_model" in changes:
        db.check_worker_model(fields["worker_model"], conn)
    vals = [json.dumps(fields[k]) if k == "scope" else fields[k]
            for k in changes]
    with conn:
        conn.execute(
            "UPDATE squads SET %s WHERE id = ?"
            % ", ".join(["updated = ?"] + ["%s = ?" % k for k in changes]),
            [db.now()] + vals + [current["id"]])
        db._log(conn, project, "squad", None,
                {"action": "update", "name": current["name"],
                 "changes": changes})
    return get_squad(conn, project, current["name"])


def remove_squad(conn, project, name, force=False):
    """Delete a squad. Refuses while it has open (not done) tasks unless
    ``force``. Its tasks (open and done) become supervisor-level.
    Its message thread goes with it. Returns ``{"squad": ...,
    "unassigned": [slugs], "messages": N}`` (the thread's messages
    deleted)."""
    sq = _require(conn, project, name)
    rows = conn.execute(
        "SELECT slug, status FROM tasks WHERE project = ? AND squad = ?"
        " ORDER BY slug", (project, sq["name"])).fetchall()
    open_slugs = [r["slug"] for r in rows if r["status"] != "done"]
    if open_slugs and not force:
        raise ValueError("squad %r has %d open task(s): %s (pass force to "
                         "unassign them)" % (sq["name"], len(open_slugs),
                                             ", ".join(open_slugs)))
    slugs = [r["slug"] for r in rows]
    # Its message thread and read marks go with it (ON DELETE CASCADE,
    # docs/squad-messages.md): the count is in the event.
    n_msgs = conn.execute("SELECT COUNT(*) FROM squad_messages WHERE"
                          " squad_id = ?", (sq["id"],)).fetchone()[0]
    with conn:
        conn.execute("UPDATE tasks SET squad = NULL, updated = ?"
                     " WHERE project = ? AND squad = ?",
                     (db.now(), project, sq["name"]))
        for s in slugs:
            db._log(conn, project, "update", db.task_id(project, s),
                    {"changes": {"squad": {"old": sq["name"], "new": None}}})
        conn.execute("DELETE FROM squads WHERE id = ?", (sq["id"],))
        db._log(conn, project, "squad", None,
                {"action": "remove", "name": sq["name"], "force": bool(force),
                 "unassigned": slugs, "messages": n_msgs})
    return {"squad": sq, "unassigned": slugs, "messages": n_msgs}


def assign(conn, project, slug, squad):
    """Put task ``slug`` in ``squad`` (None = supervisor-level)."""
    t = db.get_task(conn, project, db.slugify(slug))
    if t is None:
        raise KeyError("no task %r in project %r" % (slug, project))
    return db.update_task(conn, project, t["slug"], squad=squad)


# ---------------------------------------------------------------- scope

def _match_len(pattern, path):
    """Length of ``pattern`` if it matches ``path``, else -1. A pattern
    without glob characters also matches everything under it as a dir."""
    pat = pattern.rstrip("/")
    if fnmatch.fnmatchcase(path, pattern) or fnmatch.fnmatchcase(path, pat):
        return len(pattern)
    if not any(c in pattern for c in _GLOB_CHARS) and pat and \
            path.startswith(pat + "/"):
        return len(pattern)
    return -1


def squad_of_path(conn, project, path):
    """Name of the squad whose scope owns ``path``, or None.

    Glob match (fnmatch; ``*`` also crosses ``/``); the longest matching
    pattern wins. Two squads tied on the longest match → ValueError. An
    archived squad owns nothing (its scope comes back on restore).
    """
    return owner_of(list_squads(conn, project, archived=False), path)


def owner_of(squad_rows, path):
    """:func:`squad_of_path` over ``squad_rows`` (squad dicts)."""
    p = _norm_path(path)
    best = {}
    for sq in squad_rows:
        for g in sq["scope"]:
            n = _match_len(g, p)
            if n >= 0 and n > best.get(sq["name"], (-1, ""))[0]:
                best[sq["name"]] = (n, g)
    if not best:
        return None
    top = max(n for n, _ in best.values())
    winners = sorted((name, g) for name, (n, g) in best.items() if n == top)
    if len(winners) > 1:
        raise ValueError("path %r is ambiguous: matched equally by %s"
                         % (p, " and ".join("squad %r (%r)" % w
                                            for w in winners)))
    return winners[0][0]


# ---------------------------------------------------------------- rollup

def _row_for(name, goal, status, tasks, ready, squad=None):
    counts = {s: 0 for s in db.STATUSES}
    for t in tasks:
        counts[t["status"]] += 1
    # A blocked task with owner pm waits on the supervisor (an escalation),
    # not on the user.
    escalations = [t for t in tasks if db.is_escalation(t)]
    needs = [t for t in tasks if db.needs_you(t)]
    return {"name": name, "goal": goal, "status": status,
            "supervisor": squad is None, "counts": counts,
            "open_total": len(tasks) - counts["done"],
            # Done duplicates among the done (db.done_duplicate): the lanes
            # keep them, progress leaves them out (board_rows).
            "duplicates": sum(1 for t in tasks if db.done_duplicate(t)),
            "needs_you": len(needs),
            "needs_you_tasks": [t["slug"] for t in needs],
            "escalations": len(escalations),
            "escalation_tasks": [t["slug"] for t in escalations],
            "ready": [t["slug"] for t in ready],
            "ready_to_close": relations.ready_to_close(tasks),
            "in_progress": [t["slug"] for t in tasks
                            if t["status"] == "in_progress"]}


def lead_check(sq, ttl=0, st=None):
    """``(alive, known)`` for squad ``sq``'s lead process, as ``pm squad
    ps`` checks it (:func:`squad_runtime.lead_check`: its exit record, the
    recorded pid, its command line).

    When the check can't be made (``ps`` failed or timed out on a loaded
    machine), ``known`` is False and ``alive`` is the last known state:
    the last answer for that pid, else whether the squad is marked
    running. Such an answer is not cached, so the next call checks again.

    With ``ttl`` > 0, an answer for the same pid checked less than ``ttl``
    seconds ago (by :data:`clock`) is reused instead of running ``ps``
    again; ``ttl=0`` (the default, used by every CLI command) always
    checks afresh, and every fresh check refreshes the cache. ``st`` is
    the squad's runtime state file, if already read.
    """
    pid = sq.get("lead_pid")
    if not pid:
        return False, True
    now = clock()
    hit = _LIVE_CACHE.get(pid)
    if ttl > 0 and hit is not None and 0 <= now - hit[0] < ttl:
        return hit[1], True
    from pmtool import squad_runtime  # squad_runtime imports cli
    alive = squad_runtime.lead_check(pid,
                                     squad_runtime.lead_exit_file(sq, st))
    if alive is None:
        return (hit[1] if hit is not None
                else sq.get("status") == "running"), False
    alive = bool(alive)
    if len(_LIVE_CACHE) >= _LIVE_CACHE_MAX:
        _LIVE_CACHE.clear()
    _LIVE_CACHE[pid] = (now, alive)
    return alive, True


def lead_checks(sqs, ttl=0, sts=None):
    """``{name: (alive, known)}``: :func:`lead_check` for every squad of
    ``sqs`` (dicts with ``project``), with ONE ``ps`` call for all the
    leads that need one, not one per squad. ``sts``: ``{name: runtime
    state}`` already read. Same cache and same "can't check" rule as
    :func:`lead_check`: when ``ps`` fails every lead it was asked about
    is unknown (never dead) and keeps its last known state."""
    from pmtool import squad_runtime as sr
    out, ask = {}, {}
    now = clock()
    for sq in sqs:
        pid = sq.get("lead_pid")
        if not pid:
            out[sq["name"]] = (False, True)
            continue
        hit = _LIVE_CACHE.get(pid)
        if ttl > 0 and hit is not None and 0 <= now - hit[0] < ttl:
            out[sq["name"]] = (hit[1], True)
            continue
        ask[sq["name"]] = (sq, pid,
                           sr.lead_exit_file(sq, (sts or {}).get(sq["name"])))
    answers = {}
    if len(ask) > 1:
        need = []
        for name, (sq, pid, exit_file) in ask.items():
            if sr._lead_precheck(pid, exit_file) is None:
                need.append(pid)
            else:
                answers[pid] = False
        ps = sr.ps_commands(need)
        for name, (sq, pid, exit_file) in ask.items():
            if pid in ps:
                answers[pid] = sr._lead_judge(ps[pid], exit_file)
    for name, (sq, pid, exit_file) in ask.items():
        # One lead to check: lead_check is that one ps call.
        alive = answers[pid] if len(ask) > 1 else \
            sr.lead_check(pid, exit_file)
        if alive is None:
            hit = _LIVE_CACHE.get(pid)
            out[name] = (hit[1] if hit is not None
                         else sq.get("status") == "running"), False
            continue
        _remember(pid, now, bool(alive))
        out[name] = (bool(alive), True)
    return out


def _remember(pid, now, alive):
    if len(_LIVE_CACHE) >= _LIVE_CACHE_MAX:
        _LIVE_CACHE.clear()
    _LIVE_CACHE[pid] = (now, alive)


def liveness_word(check):
    """``alive``, ``dead`` or ``unknown`` for a ``(alive, known)``."""
    alive, known = check
    return "unknown" if not known else ("alive" if alive else "dead")


def lead_running(sq, ttl=0):
    """True if squad ``sq``'s lead process is alive (see
    :func:`lead_check`; a check that couldn't be made keeps the last known
    state)."""
    return lead_check(sq, ttl=ttl)[0]


def clear_liveness_cache():
    _LIVE_CACHE.clear()


def resume_cmd(sq, in_progress=()):
    """``pm squad resume NAME``, or ``pm squad launch NAME`` when the squad
    has no lead session to resume. With ``in_progress`` slugs (tasks left
    in progress by a lead that stopped), the resume carries a
    ``--message`` telling the lead to look for its cut-off workers'
    uncommitted work and restart them there."""
    if not sq.get("lead_session"):
        return "pm squad launch %s" % sq["name"]
    cmd = "pm squad resume %s" % sq["name"]
    if in_progress:
        import shlex
        from pmtool import squad_runtime
        cmd += " --message " + shlex.quote(
            squad_runtime.cut_off_message(sq["name"], list(in_progress)))
    return cmd


def resume_info(sq, ready, in_progress, alive=None, stop_reason=None,
                stop_text=None):
    """``needs_resume`` fields for squad ``sq``: its lead is not running
    and it has ready tasks (``ready``: slugs, readiness as
    :func:`db.ready_tasks`) or ``in_progress`` tasks no live lead tends.
    ``alive`` defaults to :func:`lead_running`. ``stop_reason`` (see
    :func:`squad_runtime.stop_reason`) is why the lead's last segment
    ended; a cap or an error leads the ``resume_reason``, in
    ``stop_text`` when given (:func:`pmtool.squad_reach.stop_text`: a QA
    squad's budget cap), else :data:`squad_runtime.STOP_TEXT`."""
    if alive is None:
        alive = lead_running(sq)
    why = []
    if not alive and (ready or in_progress) and stop_reason in (
            "max_turns", "budget", "error", "ended_early"):
        from pmtool import squad_runtime
        why.append(stop_text or squad_runtime.STOP_TEXT[stop_reason])
    if not alive and ready:
        why.append("%d ready: %s" % (len(ready), ", ".join(ready)))
    if not alive and in_progress:
        why.append("%d in progress with no live lead: %s (%s probably cut "
                   "off when the lead stopped: check for uncommitted work)"
                   % (len(in_progress), ", ".join(in_progress),
                      "its worker was" if len(in_progress) == 1
                      else "their workers were"))
    return {"needs_resume": bool(why),
            "resume_reason": "; ".join(why) or None,
            "resume_cmd": resume_cmd(sq, in_progress if not alive else ())
            if why else None}


def _stop_reason(project, sq):
    from pmtool import squad_runtime
    if not sq.get("lead_session"):
        return None
    return squad_runtime.last_stop_reason(project, sq)


def _ended_early(project, sq, in_progress):
    """``"ended_early"`` when squad ``sq``'s lead exited with status 0
    leaving ``in_progress`` tasks, else None (see
    :func:`squad_runtime.ended_early`)."""
    from pmtool import squad_runtime
    st = squad_runtime.read_state(project, sq["name"])
    ex = squad_runtime.exit_record(squad_runtime.lead_exit_file(sq, st))
    return squad_runtime.ended_early(None, ex, in_progress)


def rollup(conn, project, sprint=None, alive=None, stops=None, ttl=0,
           tasks=None, archived=False, ready=None, records=None, proj=None):
    """One row per squad (by name), then a ``(supervisor)`` row for tasks
    with no squad (or a squad that no longer exists).

    ``sprint`` is a ``db.ready_tasks`` selector: None = the active sprint
    (all tasks if none), ``"*"`` = all tasks, a name = that sprint.
    Squad rows carry :func:`resume_info`, ``alive`` (the lead process is
    running, whatever ``status`` says: this never writes) and
    ``stop_reason`` (why a lead that is not running ended its last
    segment, if not normally; None otherwise). ``alive`` and ``stops``
    (``{name: value}``) override the liveness check and the log read;
    ``ttl`` is passed to :func:`lead_running`. The supervisor row never
    needs a resume. ``tasks``: the project's :func:`db.list_tasks`, if the
    caller already read them (in the same ``db.read_tx``).

    ``archived``: whether archived squads get a row (default not; True:
    every squad, as :func:`list_squads`). Their tasks never join the
    supervisor row either way. Every squad row has ``archived`` and
    ``archived_at``. ``ready`` (:func:`db.ready_tasks` for ``sprint``)
    and ``records`` (:func:`list_squads`), when the caller already read
    them in the same ``db.read_tx``; ``proj`` likewise (the project's
    row, for the supervisor row's goal).
    """
    with db.read_tx(conn):
        squads = list_squads(conn, project) if records is None \
            else list(records)
        names = {s["name"] for s in squads}
        squads = [s for s in squads if archived or not s["archived"]]
        scope = db.sprint_scope(conn, project, sprint)
        if tasks is None:
            tasks = db.list_tasks(conn, project)
        if ready is None:
            ready = db.ready_tasks(conn, project, sprint=sprint, tasks=tasks)
        tasks = [t for t in tasks
                 if scope is None or t.get("sprint") == scope]
        if proj is None:
            proj = db.get_project(conn, project) or {}
    out = []
    for sq in squads:
        out.append(_row_for(
            sq["name"], sq["goal"], sq["status"],
            [t for t in tasks if t.get("squad") == sq["name"]],
            [t for t in ready if t.get("squad") == sq["name"]],
            squad=sq["name"]))
        out[-1].update({"archived": sq["archived"],
                        "archived_at": sq["archived_at"]})
        live = (alive or {}).get(sq["name"])
        if live is None:
            live = lead_running(sq, ttl=ttl)
        stop = None
        if not live:
            stop = (stops[sq["name"]] if stops and sq["name"] in stops
                    else _stop_reason(project, sq))
        if not live and stop is None and out[-1]["in_progress"]:
            stop = _ended_early(project, sq, out[-1]["in_progress"])
        out[-1].update({"alive": live, "stop_reason": stop})
        said = None
        if stop == "budget" and not live and (out[-1]["ready"]
                                              or out[-1]["in_progress"]):
            # A QA squad's lead: never "a higher --budget" past its cap.
            from pmtool import squad_reach
            said = squad_reach.stop_text(conn, project, sq["name"], stop)
        out[-1].update(resume_info(sq, out[-1]["ready"],
                                   out[-1]["in_progress"], live, stop,
                                   said))
        if sq["archived"]:
            # Never resumed until restored (pm squad restore).
            out[-1].update({"needs_resume": False, "resume_reason": None,
                            "resume_cmd": None})
    out.append(_row_for(
        SUPERVISOR, proj.get("goal") or "", None,
        [t for t in tasks if t.get("squad") not in names],
        [t for t in ready if t.get("squad") not in names]))
    out[-1].update({"alive": None, "stop_reason": None,
                    "needs_resume": False, "resume_reason": None,
                    "resume_cmd": None, "archived": False,
                    "archived_at": None})
    return out


# ---------------------------------------------------------------- board

def board_rows(conn, project, sprint="*", archived=False, hidden=None,
               repo=None, registry=None):
    """:func:`rollup` rows for the board's squad overview, each with the
    squad's record (``squad``: goal, scope, status, lead, ...; None for
    the supervisor row), ``total``/``done`` counts and the in-progress
    tasks as ``{slug, title, owner, branch}`` dicts (``running``).

    ``sprint`` is a :func:`rollup` selector; the default counts all tasks.
    The board polls this, so lead liveness is cached for
    :data:`LIVENESS_TTL` seconds per pid (see :func:`lead_running`).
    ``archived`` as for :func:`rollup` (the board's squads route with ``archived=1``);
    ``hidden``, a list, gets the archived squads' names.
    """
    from pmtool import squad_state
    with db.read_tx(conn):  # one snapshot for every row
        records = {s["name"]: s for s in list_squads(conn, project)}
        if hidden is not None:
            hidden.extend(n for n, s in records.items() if s["archived"])
        # Looked up once; rollup and ready_tasks take it as is. The active
        # sprint (the lead's state, the sprint figures) is the one lookup
        # when it is the one asked for.
        act = db.resolve_sprint(conn, project, None)
        act_scope = db.sprint_scope(conn, project, act)
        sprint = act if sprint is not None and sprint == act_scope \
            else db.resolve_sprint(conn, project, sprint)
        scope = db.sprint_scope(conn, project, sprint)
        tasks = db.list_tasks(conn, project)
        shown = [s for s in records.values() if archived or not s["archived"]]
        # Every lead checked with one ps (cached LIVENESS_TTL seconds).
        checks = lead_checks([dict(s, project=project) for s in shown],
                             ttl=LIVENESS_TTL)
        alive = {n: c[0] for n, c in checks.items()}
        stops = squad_state.stop_reasons(project, shown, checks, tasks)
        ready = db.ready_tasks(conn, project, sprint=sprint, tasks=tasks)
        # The project row once for both rollups below.
        proj = db.get_project(conn, project) or {}
        rows = rollup(conn, project, sprint=sprint, alive=alive, stops=stops,
                      tasks=tasks, archived=archived, ready=ready,
                      records=records.values(), proj=proj)
        # The lead's state, the sprint figures and the ready titles are
        # the active sprint's, whatever ``sprint`` the lanes count. Ready
        # in a sprint is ready in all tasks and in that sprint.
        if act_scope != scope:
            ready = [t for t in ready if t.get("sprint") == act_scope] \
                if scope is None else None
        active = rows if act_scope == scope else rollup(
            conn, project, sprint=act, alive=alive, stops=stops, tasks=tasks,
            archived=archived, ready=ready, records=records.values(),
            proj=proj)
        info = squad_state.lead_rows(
            conn, project, shown, checks,
            {r["name"]: r for r in active if not r["supervisor"]},
            registry=registry)
        # Each squad's type: one statement and one load for all rows.
        from pmtool import squad_type_use
        types = squad_type_use.for_squads(
            conn, project, [r["name"] for r in rows if not r["supervisor"]],
            repo=repo, paths=False, board=True)
    active = {r["name"]: r for r in active}
    every = {t["slug"]: t for t in tasks}
    titles = {t["slug"]: t for t in tasks
              if scope is None or t.get("sprint") == scope}
    finished = squad_state.finished_at(tasks, act_scope)
    out = []
    for row in rows:
        row = dict(row)
        row["squad"] = None if row["supervisor"] else records.get(row["name"])
        row["sprint"], row["ready_titles"] = squad_state.sprint_info(
            active[row["name"]], act_scope, every,
            None if row["supervisor"] else finished.get(row["name"]))
        lead = info.get(row["name"]) or {}
        row["liveness"] = lead.get("liveness")
        row["lead"] = lead.get("lead")
        row["last_active"] = lead.get("last_active")
        row["spend"] = lead.get("spend")
        row["wake_failed"] = lead.get("wake_failed")
        row["held"] = lead.get("held")
        row["type"] = types.get(row["name"])
        # Progress: done duplicates left out, as every count but the lanes.
        row["total"] = sum(row["counts"].values()) - row["duplicates"]
        row["done"] = row["counts"].get("done", 0) - row["duplicates"]
        row["running"] = [
            {k: titles[s].get(k) for k in ("slug", "title", "owner", "branch")}
            for s in row["in_progress"] if s in titles]
        out.append(row)
    return out


def tasks_in(conn, project, name, tasks=None):
    """Tasks of squad ``name`` (as :func:`db.list_tasks` returns them), or
    of the supervisor bucket when ``name`` is :data:`SUPERVISOR`: tasks with
    no squad or one that no longer exists, as in :func:`rollup`.
    ``tasks``: the project's :func:`db.list_tasks`, if already read.

    Unknown squad -> KeyError.
    """
    if tasks is None:
        tasks = db.list_tasks(conn, project)
    if name == SUPERVISOR:
        names = {s["name"] for s in list_squads(conn, project)}
        return [t for t in tasks if t.get("squad") not in names]
    sq = _require(conn, project, name)
    return [t for t in tasks if t.get("squad") == sq["name"]]
