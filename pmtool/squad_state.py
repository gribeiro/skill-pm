"""A squad lead's state, decided by ONE function (:func:`decide`) from
stored facts, in the fixed order of docs/design/squads.md section 4: the
first that holds wins, so a squad never shows two states.

``GET /api/squads`` rows (``lead``), ``pm squad ps``, ``pm squad show``
and ``pm status --squads`` all get it from :func:`lead_rows`. The page's
words and sentences live in ``static/squad-state.js``; here are the
machine keys, ``since`` (an ISO time or None) and ``was`` (the state the
last known liveness gives, for "can't check now"), plus :data:`WORDS`,
the badge words the CLI prints.

The lead's open question (state ``waiting``) is the page's, from
``squad-thread-data.js`` ``questionFor()``: ``lead.state`` never holds
it (the note's section 16). :func:`decide` takes it as a fact so the
order is pinned in one place; the CLI's text passes it, its JSON does
not. Standard library only.
"""

import os
import time

from pmtool import launch_claim, squads

# The order of the note's section 4: the first that holds wins.
ORDER = ("archived", "waiting", "unknown", "unreachable",
         "ended_early", "max_turns", "budget", "error",
         "has_work", "starting", "stopping", "waking", "running",
         "not_started", "stopped")
PROBLEMS = ("ended_early", "max_turns", "budget", "error")
TRANSITIONS = ("starting", "stopping", "waking")
WORDS = {"archived": "Archived", "waiting": "Waiting for you",
         "unknown": "Can't check now", "unreachable": "Can't be woken",
         "ended_early": "Ended early", "max_turns": "Hit its turn limit",
         "budget": "Hit its budget", "error": "Stopped by an error",
         "has_work": "Has work again", "starting": "Starting",
         "stopping": "Stopping", "waking": "Waking up",
         "running": "Running", "not_started": "Not started",
         "stopped": "Stopped"}
READY_CAP = 5           # ready task titles a row carries
LEAD_KINDS = ("squad_launch", "squad_resume", "squad_stop", "squad_exit",
              "squad_wake")
START_KINDS = ("squad_launch", "squad_resume")
END_KINDS = ("squad_stop", "squad_exit")
_UNKNOWN_SINCE = {}     # (project, name) -> when its check first failed


def decide(f):
    """``{state, since, was}`` of a lead from facts ``f``:

    - ``archived``, ``archived_at``: the squad is archived (since then);
    - ``question``: the lead's open question (``{created}``) or None;
    - ``liveness``: ``alive``, ``dead`` or ``unknown``; ``last_alive``: the
      last known answer when unknown; ``unknown_since``;
    - ``unreachable``: when the thread's last wake failed (its time), as
      the thread's ``lead`` says ``unreachable``, else None;
    - ``stop_reason``, ``needs_resume``: as the rollup row has them;
    - ``transition``: ``(starting|stopping|waking, since)`` or None;
    - ``session``: the lead ever ran; ``started``: the current run's start;
      ``stopped``: when the lead last stopped.

    ``was`` is set only for ``unknown``: the state with the last known
    liveness."""
    def out(state, since=None, was=None):
        return {"state": state, "since": since, "was": was}
    if f.get("archived"):
        return out("archived", f.get("archived_at"))
    if f.get("question"):
        return out("waiting", f["question"].get("created"))
    if f.get("liveness") == "unknown":
        last = dict(f, liveness="alive" if f.get("last_alive") else "dead",
                    question=None)
        return out("unknown", f.get("unknown_since"), decide(last)["state"])
    if f.get("unreachable"):
        return out("unreachable", f["unreachable"])
    alive = f.get("liveness") == "alive"
    # "Again": a lead that never ran is "not started" (its action is
    # Start, not Resume), ready tasks or not (the note's 4.1 table).
    if not alive and f.get("needs_resume") and f.get("session"):
        if f.get("stop_reason") in PROBLEMS:
            return out(f["stop_reason"], f.get("stopped"))
        return out("has_work", f.get("stopped"))
    if f.get("transition"):
        return out(f["transition"][0], f["transition"][1])
    if alive:
        return out("running", f.get("started"))
    if not f.get("session"):
        return out("not_started")
    return out("stopped", f.get("stopped"))


def word(lead):
    """The note's badge word for a ``lead`` dict (or a state key)."""
    key = lead.get("state") if isinstance(lead, dict) else lead
    return WORDS.get(key, key)


# ---------------------------------------------------------------- facts

def _iso(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def _lead_events(conn, project):
    """``{squad name: [{id, ts, kind, data}]}``: the leads' starts, stops,
    exits and wakes, oldest first. One statement for every squad."""
    import json
    out = {}
    for r in conn.execute(
            "SELECT id, ts, kind, data FROM events WHERE project = ? AND kind"
            " IN (%s) ORDER BY id" % ",".join("?" * len(LEAD_KINDS)),
            (project,) + LEAD_KINDS):
        try:
            d = json.loads(r["data"] or "{}")
        except ValueError:
            continue
        if isinstance(d, dict) and d.get("squad"):
            out.setdefault(d["squad"], []).append(
                {"id": r["id"], "ts": r["ts"], "kind": r["kind"], "data": d})
    return out


def _claims(conn, project):
    """``{prefs key: value}`` of the project's ``launch.*`` records (launch
    claims, pending wakes, board actions). One statement."""
    import json
    out = {}
    for k, v in conn.execute(
            "SELECT key, value FROM prefs WHERE scope = 'project' AND"
            " project = ? AND key LIKE ?", (project, launch_claim.PREFIX + "%")):
        try:
            v = json.loads(v)
        except (TypeError, ValueError):
            v = {}
        out[k] = v if isinstance(v, dict) else {}
    return out


def _board_action(claims, name):
    """``(starting|stopping, since)`` while a board start, resume or stop
    of the lead is under way (``pmtool.squad_actions``' record, when that
    module is there), else None."""
    rec = claims.get(launch_claim.key("board", name))
    if not rec:
        return None
    try:
        from pmtool import squad_actions
    except ImportError:
        return None
    if not squad_actions.live(rec):
        return None
    doing = squad_actions.DOING.get(rec.get("action"))
    return (doing, rec.get("started")) if doing else None


def _transition(sq, claims, wake_events):
    """``(transition, since)``, ``claim_or_wake`` (what the thread's
    ``lead`` counts as waking)."""
    from pmtool import squad_reach
    name = sq["name"]
    board = _board_action(claims, name)
    pend = claims.get(launch_claim.key("wake", name))
    woken = bool(pend) and squad_reach._pending_open(pend, wake_events)
    held = claims.get(launch_claim.key("squad", name))
    held = held if held is not None and launch_claim.fresh(held) else None
    busy = woken or held is not None
    if board:
        return board, busy
    if woken:
        return ("waking", pend.get("started")), busy
    if held is not None:
        return ("starting", held.get("started")), busy
    return None, busy


def _spend(sq, evs, st, log, alive):
    from pmtool import squad_spend
    starts = [e for e in evs if e["kind"] in START_KINDS]
    sessions, by_session = [], {}
    for e in starts:
        path = e["data"].get("log")
        if path and path not in sessions:
            sessions.append(path)
        if path and e["data"].get("session"):
            by_session[e["data"]["session"]] = path
    if log and log not in sessions and (sq.get("lead_session") or starts):
        sessions.append(log)
    exits = {}
    for e in evs:
        if e["kind"] in END_KINDS and by_session.get(e["data"].get("session")):
            exits[by_session[e["data"]["session"]]] = e["data"]
    runs = st.get("runs") if isinstance(st.get("runs"), list) else []
    n = max(len(starts), len(runs))
    current = None
    if alive and log and runs:
        current = (log, runs[-1].get("offset") or 0)
    return squad_spend.lifetime(sessions, exits, n, current,
                                st.get("budget") if (sessions or n) else None)


def lead_rows(conn, project, sqs, checks, active, questions=None,
              spend=True):
    """``{name: {liveness, lead, word, last_active, spend}}`` for squads
    ``sqs`` (:func:`squads.list_squads` dicts):

    - ``checks``: ``{name: (alive, known)}`` (:func:`squads.lead_checks`);
    - ``active``: ``{name: rollup row}`` for the active sprint (all tasks
      when none), with the same liveness: ``needs_resume``,
      ``stop_reason``;
    - ``questions``: ``{name: open question}`` for ``word`` (the CLI's
      text); ``lead`` never holds the question;
    - ``spend``: whether to add ``spend`` (:func:`squad_spend.lifetime`).

    Two statements whatever the number of squads, plus each squad's
    runtime files (state, exit record, logs: cached by size and mtime)."""
    from pmtool import squad_runtime as sr
    events = _lead_events(conn, project)
    claims = _claims(conn, project)
    out = {}
    for sq in sqs:
        name = sq["name"]
        sq = dict(sq, project=project)
        evs = events.get(name, [])
        wake_evs = [e for e in evs if e["kind"] in START_KINDS or (
            e["kind"] == "squad_wake" and e["data"].get("squad_id") == sq["id"])]
        alive, known = checks.get(name, (False, True))
        liveness = squads.liveness_word((alive, known))
        key = (project, name)
        if known:
            _UNKNOWN_SINCE.pop(key, None)
        else:
            _UNKNOWN_SINCE.setdefault(key, _iso(time.time()))
        st = sr.read_state(project, name)
        log = sr.lead_log(project, sq, st)
        try:
            log_mtime = _iso(os.stat(log).st_mtime) if log else None
        except OSError:
            log_mtime = None
        transition, busy = _transition(sq, claims, wake_evs)
        unreachable = None
        if sq.get("lead_session") and not busy and not (
                sq.get("status") == "running" and alive) and wake_evs and \
                wake_evs[-1]["kind"] == "squad_wake" and \
                not wake_evs[-1]["data"].get("ok"):
            unreachable = wake_evs[-1]["ts"]
        starts = [e for e in evs if e["kind"] in START_KINDS]
        last_start = starts[-1] if starts else None
        stopped = None
        if not alive:
            ex = sr.exit_record(sr.lead_exit_file(sq, st))
            ends = [e for e in evs if e["kind"] in END_KINDS and (
                last_start is None or e["id"] > last_start["id"])]
            stopped = ex.get("ended") or (ends[-1]["ts"] if ends else None)
        row = active.get(name) or {}
        facts = {"archived": sq.get("archived"),
                 "archived_at": sq.get("archived_at"),
                 "liveness": liveness, "last_alive": alive,
                 "unknown_since": _UNKNOWN_SINCE.get(key),
                 "unreachable": unreachable,
                 "stop_reason": row.get("stop_reason"),
                 "needs_resume": row.get("needs_resume"),
                 "transition": transition,
                 "session": bool(sq.get("lead_session") or starts),
                 "started": st.get("started") or (
                     last_start["ts"] if last_start else None),
                 "stopped": stopped}
        lead = decide(facts)
        q = (questions or {}).get(name)
        info = {"liveness": liveness, "lead": lead,
                "word": word(decide(dict(facts, question=q)) if q else lead),
                "last_active": max([t for t in (
                    log_mtime, evs[-1]["ts"] if evs else None) if t],
                    default=None)}
        if spend:
            info["spend"] = _spend(sq, evs, st, log, alive and known)
        out[name] = info
    return out


def stop_reasons(project, sqs, checks, tasks):
    """``{name: stop_reason}`` as ``pm squad ps`` reads it, for squads
    whose lead is not running: the last ``result`` of its log
    (:func:`squads._stop_reason`, cached), else ``ended_early`` when it
    exited normally with tasks in progress in ANY sprint (as the
    ``squad_exit`` event records it). Passed to :func:`squads.rollup` so
    every sprint scope, the CLI and the board agree."""
    from pmtool import squad_runtime as sr
    out = {}
    for sq in sqs:
        if checks.get(sq["name"], (False, True))[0]:
            out[sq["name"]] = None
            continue
        sq = dict(sq, project=project)
        reason = squads._stop_reason(project, sq)
        if reason is None:
            busy = [t["slug"] for t in tasks if t.get("squad") == sq["name"]
                    and t["status"] == "in_progress"]
            if busy:
                reason = squads._ended_early(project, sq, busy)
        out[sq["name"]] = reason
    return out


def questions(conn, project):
    """``{squad: open question}`` from the threads (the CLI's text)."""
    from pmtool import squad_messages
    try:
        return {s["squad"]: s["question"] for s in
                squad_messages.summary(conn, project)["squads"]
                if s["question"] and not s["archived"]}
    except Exception:  # noqa: BLE001 - the state still shows without it
        return {}


def sprint_info(row, scope, tasks_by_slug):
    """A row's ``sprint`` (the active sprint's counts) and
    ``ready_titles`` from its active-sprint rollup ``row``."""
    total = sum(row["counts"].values()) - row["duplicates"]
    done = row["counts"].get("done", 0) - row["duplicates"]
    ready = [{"slug": s, "title": (tasks_by_slug.get(s) or {}).get("title")}
             for s in row["ready"][:READY_CAP]]
    return ({"name": scope, "counts": dict(row["counts"]), "total": total,
             "done": done, "duplicates": row["duplicates"],
             "ready": len(row["ready"]),
             "in_progress": len(row["in_progress"]), "empty": total == 0},
            ready)
