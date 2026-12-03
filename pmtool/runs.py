"""Worker runs, stored as events (no table of their own).

Each time the PM starts a worker on a task it logs a ``run_start`` event
with data ``{run, model, note, runner, host, routed_model, routed_by}``; when the PM has reviewed what came back
it logs a ``run_finish`` event with data ``{run, outcome, verdict,
seconds}``. ``run`` numbers the starts of a task from 1. A task has at most
one open run (a start with no finish). A ``run_transcript`` event ``{run,
transcript}`` or ``{run, archive}`` records where a run's agent transcript
is, or its compacted copy (:mod:`pmtool.transcripts`); a ``transcript``
in the ``run_start`` data counts too. A ``run_verdict`` event ``{run,
verdict}`` replaces the verdict on a closed run. Its ``model_used`` (when the
transcript names a model, :mod:`pmtool.run_model`) is the model the run
actually ran on. Standard library only.
"""

import json
from datetime import datetime, timezone

from pmtool import db  # text_mask: where a run's text is written

START = "run_start"
FINISH = "run_finish"
TRANSCRIPT = "run_transcript"
VERDICT = "run_verdict"
OUTCOMES = ("ok", "failed", "abandoned")
REWORK_OUTCOMES = ("failed", "abandoned")


def _ts(text):
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _seconds(start_ts, end_ts):
    a, b = _ts(start_ts), _ts(end_ts)
    if a is None or b is None:
        return None
    return max(0, int((b - a).total_seconds()))


def _task(conn, project, slug):
    t = db.get_task(conn, project, slug)
    if t is None:
        raise KeyError("no task %r in project %r" % (slug, project))
    return t


def _run_events(conn, tid):
    """The task's run events, oldest first."""
    return [e for e in db.list_events(conn, task_id=tid, since=0, limit=None)
            if e["kind"] in (START, FINISH, TRANSCRIPT, VERDICT)]


def _pair(events):
    runs = []
    for e in events:
        d = e.get("data")
        if not isinstance(d, dict):
            d = {}  # JSON but not an object (a hand-edited or old row)
        if e["kind"] == START:
            runs.append({"run": d.get("run") or len(runs) + 1,
                         "started": e["ts"], "finished": None,
                         "outcome": None, "seconds": None,
                         "model": d.get("model"), "note": d.get("note"),
                         "routed_model": d.get("routed_model"),
                         "routed_by": d.get("routed_by"),
                         "runner": d.get("runner"), "host": d.get("host"),
                         "verdict": None, "model_used": None,
                         "transcript": d.get("transcript"), "archive": None})
            continue
        if e["kind"] == TRANSCRIPT:
            match = [r for r in runs if r["run"] == d.get("run")]
            if match:
                for k in ("transcript", "archive", "model_used"):
                    if d.get(k):
                        match[-1][k] = d[k]
            continue
        if e["kind"] == VERDICT:
            for r in reversed(runs):
                if r["run"] == d.get("run") and r["finished"] is not None:
                    r["verdict"] = d.get("verdict")
                    break
            continue
        # A finish closes the open run with its number, else the latest
        # open one; a finish with no open run is ignored.
        open_runs = [r for r in runs if r["finished"] is None]
        match = [r for r in open_runs if r["run"] == d.get("run")]
        r = (match or open_runs[-1:] or [None])[0]
        if r is None:
            continue
        r["finished"] = e["ts"]
        r["outcome"] = d.get("outcome")
        r["verdict"] = d.get("verdict")
        secs = d.get("seconds")
        r["seconds"] = (secs if isinstance(secs, int)
                        else _seconds(r["started"], e["ts"]))
    return runs


def list_runs(conn, project, slug):
    """``[{run, started, finished, outcome, seconds, model, verdict,
    note, transcript, archive, routed_model, routed_by, runner, host,
    model_used}]`` for the task, oldest first. ``model`` is the model the
    run was started on (``inherit`` for a Codex or Antigravity sub-agent on
    the session's own model); ``runner`` what ran it (``subagent``: the PM
    host's own sub-agent, ``pm run start``; ``claude``, ``codex`` or
    ``command``: ``pm worker launch``) and ``host`` the PM's host kind for
    a sub-agent run (None for launched runs and for runs from before
    either was recorded); ``model_used`` the one its transcript names (None until a
    transcript naming one is attached or archived; :mod:`pmtool.run_model`);
    ``routed_model`` and ``routed_by`` what routing chose when it started
    (None for runs from before routing; see :mod:`pmtool.routing`).
    ``finished``, ``outcome`` and ``seconds`` are None while a run is open;
    ``transcript`` / ``archive`` are paths or None."""
    t = _task(conn, project, slug)
    return _pair(_run_events(conn, t["id"]))


def runs_by_task(conn, project, task_ids=None):
    """``{task_id: list_runs(...)}`` for every task of ``project`` with a
    run (or only ``task_ids``), in one statement: what ``pm stats`` and
    the sprint retro read, instead of :func:`list_runs` per task. A task
    with no run is absent: use ``.get(tid, [])``."""
    kinds = (START, FINISH, TRANSCRIPT, VERDICT)
    if task_ids is None:
        rows = conn.execute(
            "SELECT * FROM events WHERE project = ? AND kind IN (?, ?, ?, ?)"
            " AND task_id IS NOT NULL ORDER BY id", (project,) + kinds)
    else:
        rows = conn.execute(
            "SELECT * FROM events WHERE project = ? AND kind IN (?, ?, ?, ?)"
            " AND task_id " + db.IN_IDS + " ORDER BY id",
            (project,) + kinds + (json.dumps(sorted(set(task_ids))),))
    by = {}
    for r in rows.fetchall():
        d = dict(r)
        try:
            d["data"] = json.loads(d["data"]) if d["data"] else {}
        except ValueError:
            d["data"] = {"raw": d["data"]}
        by.setdefault(d["task_id"], []).append(d)
    return {tid: _pair(evs) for tid, evs in by.items()}


def rework_count(runs):
    """Number of runs closed as failed or abandoned."""
    return sum(r["finished"] is not None and r["outcome"] in REWORK_OUTCOMES
               for r in runs)


def _summary(runs):
    return {"runs": len(runs), "rework": rework_count(runs),
            "open": any(r["finished"] is None for r in runs),
            "total_seconds": sum(r["seconds"] or 0 for r in runs)}


def summary(conn, project, slug):
    """``{runs, rework, open, total_seconds}`` for the task."""
    return _summary(list_runs(conn, project, slug))


def _open_run(runs):
    open_runs = [r for r in runs if r["finished"] is None]
    return open_runs[-1] if open_runs else None


def _finish(conn, project, t, run, outcome, verdict, report=None):
    secs = _seconds(run["started"], db.now())
    data = {"run": run["run"], "outcome": outcome, "verdict": verdict,
            "seconds": secs}
    from pmtool import kb_run_records
    recorded = kb_run_records.finish(conn, project, t, run, outcome, verdict,
                                     report)
    if recorded is not None:
        data["kb"] = recorded
    db.log_event(conn, project, FINISH, t["id"], data)
    return data


def start_run(conn, project, slug, model=None, note=None, force=False,
              extra=None, *, check_pool=False, default_note=None):
    """Log a ``run_start``; returns ``{run, model, note, abandoned}`` where
    ``abandoned`` is the finish data logged for an open run (``force``).
    ``extra``: more event data (``pm worker launch`` adds ``runner``,
    ``pid``, ``transcript``, ...); it can't replace ``run``, ``model`` or
    ``note``. ``default_note`` is a launch description for the event
    when the caller gave no note. Rework uses the actual feedback.

    The open-run check, the abandon and the start are one write
    transaction (:func:`db.write_tx`): of two concurrent starts on a task,
    one starts the run and the other sees it open and is refused.
    ``check_pool`` also checks capacity in that transaction for
    ``pm run start``. A worker launch already has a reservation.
    """
    from pmtool import text_mask
    t = _task(conn, project, slug)
    note = text_mask.prepare(conn, text_mask.AGENT, note)  # agents only
    event_note = note
    if not note and default_note is not None:
        event_note = text_mask.prepare(conn, text_mask.AGENT, default_note)
    with db.write_tx(conn):
        if check_pool:
            from pmtool import model_slots
            model_slots.check(conn, project, model, t["slug"])
        runs = list_runs(conn, project, t["slug"])
        abandoned = None
        open_run = _open_run(runs)
        if open_run is not None:
            if not force:
                raise ValueError(
                    "task %r has an unfinished run #%d (started %s); finish "
                    "it with `pm run finish` or pass --force to abandon it"
                    % (t["slug"], open_run["run"], open_run["started"]))
            abandoned = _finish(conn, project, t, open_run, "abandoned",
                                "abandoned by a forced new start")
        n = 1 + sum(1 for e in _run_events(conn, t["id"])
                    if e["kind"] == START)
        data = dict(extra or {})
        data.update({"run": n, "model": model, "note": event_note})
        if runs and open_run is None:
            from pmtool import kb_run_records
            current = _task(conn, project, t["slug"])
            kb_run_records.before_start(conn, project, t["slug"], runs[-1],
                                        note or current["notes"])
        db.log_event(conn, project, START, t["id"], data)
    return {"run": n, "model": model, "note": event_note, "abandoned": abandoned}


def replace_verdict(conn, project, slug, verdict):
    """Replace the verdict of the latest closed run, logging the edit
    (:func:`finish_run` with ``replace``: the one place a verdict is
    masked and written)."""
    if verdict is None:
        raise ValueError("--replace-verdict requires --verdict")
    return finish_run(conn, project, slug, None, verdict, replace=True)


def finish_run(conn, project, slug, outcome, verdict=None, archive=True,
               replace=False, report=None):
    """Log a ``run_finish`` for the open run; returns its data. With
    ``archive`` (the default) a run with a transcript also gets a compacted
    copy next to the DB (``transcripts.archive_run``); the result's
    ``archive`` says what happened (None: no transcript). ``replace``:
    instead, replace the verdict of the latest closed run (no run may be
    open), logged as a ``run_verdict`` event; returns ``{run, verdict}``.
    ``report`` is the worker's final report text when the caller supplies it.
    A launched worker's transcript is used when no report is supplied."""
    from pmtool import text_mask
    if not replace and outcome not in OUTCOMES:
        raise ValueError("invalid outcome %r; expected one of: %s"
                         % (outcome, ", ".join(OUTCOMES)))
    t = _task(conn, project, slug)
    verdict = text_mask.prepare(conn, text_mask.AGENT, verdict)  # agents
    if replace:
        with db.write_tx(conn):
            runs = list_runs(conn, project, t["slug"])
            if _open_run(runs) is not None:
                raise ValueError("task %r has an open run; finish it before "
                                 "replacing a verdict" % t["slug"])
            if not runs:
                raise ValueError("task %r has no closed run" % t["slug"])
            data = {"run": runs[-1]["run"], "verdict": verdict}
            db.log_event(conn, project, VERDICT, t["id"], data)
        return data
    with db.write_tx(conn):  # one finish per run, even when two race
        open_run = _open_run(list_runs(conn, project, t["slug"]))
        if open_run is None:
            raise ValueError("task %r has no open run; start one with "
                             "`pm run start` or use --replace-verdict to edit "
                             "the latest closed run" % t["slug"])
        data = _finish(conn, project, t, open_run, outcome, verdict, report)
        from pmtool import idle_slots  # its pm run alive mark ends too
        idle_slots.clear_alive(conn, project, t["slug"])
    if archive and open_run.get("transcript"):
        from pmtool import transcripts
        data = dict(data, archive=transcripts.archive_run(
            conn, project, t, open_run))
    return data
