"""What a Skill board saved job run shows: its public shape, the links to
what it changed, its usage and cost labels, and the history list
(docs/skill-board.md, sections 5 and 7).

Links come only from events tagged with the run (``skill_run``, set by
:func:`pmtool.db.attributed`), never from what the agent says and never
from a time window that could take in another writer's work. Usage never
turns a missing number into zero. Standard library only.
"""

import json
import os

STATE_LABELS = {
    "starting": "Starting…", "running": "Running", "waiting": "Needs you",
    "stopping": "Stopping…", "succeeded": "Finished", "failed": "Failed",
    "stopped": "Stopped", "timed_out": "Time limit reached",
    "budget_reached": "Spend limit reached",
}
REASON_TEXT = {
    "launch_lost": "The runner did not start in time.",
    "runner_lost": "The runner disappeared.",
    "spawn_failed": "The runner could not start.",
    "runner_error": "The agent exited with an error.",
    "no_result": "The agent did not send a result.",
    "stream_limit": "The agent output exceeded the limit.",
    "answer_expired": "Question expired",
    "source_read": "A source could not be read.",
    "source_partial": "The source could not be read in full.",
    "source_nondeterministic": "A source could not be read.",
    "source_profile": "This model runner cannot read sources with tools disabled.",
    "source_output": "The model returned an invalid set of additions.",
}
STOPPING_ERROR = "Waiting for the runner to stop."
TERMINAL = ("succeeded", "failed", "stopped", "timed_out", "budget_reached")
COUNTS = ("input_tokens", "cached_input_tokens", "cache_creation_input_tokens",
          "output_tokens")
USAGE_KEYS = COUNTS + ("cost_usd", "cost_source", "partial")
COST_SOURCES = ("claude_reported", "registry_estimate", "mixed")
LINK_CAP = 100
HISTORY_LIMIT = 20
HISTORY_MAX = 100
SPEND_HELP = ("Stops when reported or estimated spend reaches this amount. "
              "A model call can go over.")
NO_SPEND_LIMIT = "No spend limit"
COST_UNKNOWN = "Cost not known"
SO_FAR = "Recorded so far"


def _load(raw, default=None):
    if raw is None:
        return default
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------- usage

def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) \
        and v >= 0 else None


def empty_usage():
    """A segment that recorded nothing: every number unknown, partial."""
    out = dict.fromkeys(COUNTS)
    out.update(cost_usd=None, cost_source=None, partial=True)
    return out


def clean_usage(u):
    """``u`` in the public shape (unknown keys dropped, bad values None),
    or None."""
    if not isinstance(u, dict):
        return None
    out = {k: _num(u.get(k)) for k in COUNTS}
    out["cost_usd"] = _num(u.get("cost_usd"))
    src = u.get("cost_source")
    out["cost_source"] = src if src in COST_SOURCES[:2] and \
        out["cost_usd"] is not None else None
    out["partial"] = bool(u.get("partial"))
    return out


def combine(total, seg):
    """``total`` (the run's usage so far, or None) plus one segment's.
    A count known on one side only stays known and marks the result
    partial; unknown on both stays None. One run has one runner, so one
    cost source."""
    seg = clean_usage(seg) or empty_usage()
    if total is None:
        return seg
    total = clean_usage(total) or empty_usage()
    out = {}
    partial = total["partial"] or seg["partial"]
    for k in COUNTS + ("cost_usd",):
        a, b = total[k], seg[k]
        if a is None and b is None:
            out[k] = None
        elif a is None or b is None:
            out[k] = a if b is None else b
            partial = True
        else:
            out[k] = round(a + b, 6) if k == "cost_usd" else a + b
    out["cost_source"] = (total["cost_source"] or seg["cost_source"]) \
        if out["cost_usd"] is not None else None
    out["partial"] = partial
    return out


def money(usd):
    """US dollars with up to six decimals, trailing zeros trimmed down to
    two: 0.0123, 1.50."""
    whole, _, frac = ("%.6f" % usd).partition(".")
    frac = frac.rstrip("0")
    return "%s.%s" % (whole, frac.ljust(2, "0"))


def cost_label(usage):
    """``Runner reported $0.0123``, ``Estimated $0.0123`` or ``Cost not
    known``, after ``Recorded so far: `` when the usage is partial. Never
    an invoice or a subscription charge."""
    u = clean_usage(usage)
    if u is None or u["cost_usd"] is None:
        text = COST_UNKNOWN
    elif u["cost_source"] == "claude_reported":
        text = "Runner reported $%s" % money(u["cost_usd"])
    else:
        text = "Estimated $%s" % money(u["cost_usd"])
    if u is not None and u["partial"]:
        text = "%s: %s" % (SO_FAR, text)
    return text


def tokens_label(usage):
    u = clean_usage(usage)
    if u is None:
        return "Tokens not recorded"
    bits = []
    for k, word in (("input_tokens", "input"),
                    ("cached_input_tokens", "cached input"),
                    ("cache_creation_input_tokens", "cache creation input"),
                    ("output_tokens", "output")):
        if u[k] is not None:
            bits.append("{:,} {}".format(u[k], word))
    return ", ".join(bits) + " tokens" if bits else "Tokens not recorded"


def spend_limit_label(budget_cents):
    if budget_cents is None:
        return NO_SPEND_LIMIT
    return "$%d.%02d" % divmod(budget_cents, 100)


# ---------------------------------------------------------------- labels

def state_label(state):
    return STATE_LABELS.get(state, state)


def reason_text(reason):
    return REASON_TEXT.get(reason) if reason else None


# ---------------------------------------------------------------- links

def _events(conn, project, run_id):
    return conn.execute(
        "SELECT id, kind, task_id, data FROM events WHERE project = ? AND"
        " CASE WHEN json_valid(data) THEN json_type(data, '$.skill_run')"
        " = 'integer' END AND"
        " CAST(json_extract(data, '$.skill_run') AS INTEGER) = ?"
        " ORDER BY id", (project, run_id)).fetchall()


def _task_slug(conn, project, task_id):
    if not task_id:
        return None
    row = conn.execute("SELECT slug FROM tasks WHERE id = ? AND project = ?",
                       (task_id, project)).fetchone()
    return row[0] if row else None


def _event_links(conn, project, kind, task_id, d):
    """``[(kind, ref, action)]`` for one tagged event."""
    if kind == "task_add":
        slug = d.get("slug") if isinstance(d.get("slug"), str) else \
            _task_slug(conn, project, task_id)
        return [("task", slug, "created")] if slug else []
    item = d.get("item") if type(d.get("item")) is int else None
    task = d.get("task") if isinstance(d.get("task"), str) else None
    if kind == "triage_add" and item:
        return [("triage", item, "created")]
    if kind == "triage_accept" and item:
        return [("triage", item, "accepted")] + (
            [("task", task, "created")] if task else [])
    if kind == "triage_duplicate" and item:
        return [("triage", item, "duplicate")] + (
            [("task", task, "linked")] if task else [])
    entry = d.get("entry") if isinstance(d.get("entry"), str) else None
    if kind in ("kb_add", "kb_edit") and entry:
        return [("knowledge", entry,
                 "created" if kind == "kb_add" else "updated")]
    if kind == "sprint_update" and type(d.get("update")) is int:
        return [("sprint_update", d["update"], "created")]
    if kind == "skill_export" and isinstance(d.get("path"), str):
        return [("file", d["path"], "created")]
    return []


def _available(conn, project, kind, ref, root):
    if kind == "task":
        return conn.execute("SELECT 1 FROM tasks WHERE project = ? AND"
                            " slug = ?", (project, ref)).fetchone() is not None
    if kind == "triage":
        return conn.execute("SELECT 1 FROM triage WHERE project = ? AND"
                            " id = ?", (project, ref)).fetchone() is not None
    if kind == "knowledge":
        from pmtool import kb
        if not kb.enabled(conn, project):
            return False
        return conn.execute(
            "SELECT 1 FROM kb_entries WHERE project = ? AND slug = ? AND"
            " removed IS NULL", (project, ref)).fetchone() is not None
    if kind == "sprint_update":
        return conn.execute("SELECT 1 FROM sprint_updates WHERE project = ?"
                            " AND id = ?", (project, ref)).fetchone() \
            is not None
    if kind == "file":
        return bool(root) and os.path.isfile(os.path.join(root, ref))
    return False


def links(conn, project, run_id, root=None):
    """``[{kind, ref, action, event_id, available}]``: what the run's tagged
    events changed, earliest event first, one per (kind, ref, action), at
    most :data:`LINK_CAP`."""
    seen, out = set(), []
    for eid, kind, task_id, raw in _events(conn, project, run_id):
        d = _load(raw, {})
        if not isinstance(d, dict):
            continue
        for k, ref, action in _event_links(conn, project, kind, task_id, d):
            if (k, ref, action) in seen:
                continue
            seen.add((k, ref, action))
            out.append({"kind": k, "ref": ref, "action": action,
                        "event_id": eid,
                        "available": _available(conn, project, k, ref, root)})
            if len(out) >= LINK_CAP:
                return out
    return out


# ---------------------------------------------------------------- the run

def public(conn, row):
    """The public run (docs/skill-board.md, section 5)."""
    snap = _load(row["snapshot_json"], {}) or {}
    runtime = _load(row["runtime_json"], {}) or {}
    q = _load(row["question_json"])
    a = _load(row["answer_json"])
    r = _load(row["result_json"])
    usage = clean_usage(_load(row["usage_json"]))
    trigger = snap.get("schedule_trigger")
    out = {
        "id": row["id"], "project": row["project"], "job_id": row["job_id"],
        "slug": snap.get("slug"), "title": snap.get("title"),
        "job_revision": row["job_revision"], "model": snap.get("model"),
        "runner": snap.get("runner"), "state": row["state"],
        "reason": row["reason"], "started": row["started"],
        "updated": row["updated"], "ended": row["ended"],
        "segment": row["segment"], "max_minutes": snap.get("max_minutes"),
        "budget_cents": snap.get("budget_cents"), "sprint": snap.get("sprint"),
        "schedule_trigger": {k: trigger.get(k) for k in
                             ("attempt", "source", "due_utc", "event_id", "event")}
        if isinstance(trigger, dict) else None,
        "question": {k: q.get(k) for k in ("ask_id", "text", "since")}
        if isinstance(q, dict) else None,
        "answer": {k: a.get(k) for k in ("text", "at")}
        if isinstance(a, dict) else None,
        "result": {"summary": r.get("summary"), "detail": r.get("detail", "")}
        if isinstance(r, dict) else None,
        "usage": usage,
        "links": links(conn, row["project"], row["id"], runtime.get("root")),
        # Beside the design's shape: the runner's sanitized last error line
        # for a failed run (at most 240 bytes), else null.
        "diagnostic": runtime.get("diagnostic") if row["state"] == "failed"
        else None,
    }

    if snap.get("sources"):
        from pmtool import skill_source_outputs
        previous = skill_source_outputs.undone(conn, row["id"])
        out["additions_undone"] = previous
        out["can_undo_additions"] = previous is None and bool(
            skill_source_outputs.receipts(conn, row["id"]))
    return out


def get_row(conn, project, run_id):
    from pmtool import skill_source_privacy
    row = conn.execute("SELECT * FROM skill_runs WHERE id = ? AND project = ? AND "
                       + skill_source_privacy.visible_run(conn), (run_id, project)).fetchone()
    if row is None:
        raise KeyError("Unknown saved job run.")
    return row


def history(conn, project, slug=None, before=None, limit=HISTORY_LIMIT):
    """``{project, runs, next_before}``, newest first. ``slug`` filters by
    the job's current slug (deleted jobs included); ``before`` is an
    exclusive run id cursor."""
    from pmtool import skills
    if type(limit) is not int or not 1 <= limit <= HISTORY_MAX:
        raise skills.Invalid("limit", "Use a limit from 1 to %d."
                             % HISTORY_MAX)
    if before is not None and (type(before) is not int or before < 1):
        raise skills.Invalid("before", "Use a run number.")
    if db_project(conn, project) is None:
        raise KeyError("Unknown project.")
    from pmtool import skill_source_privacy
    sql = "SELECT r.* FROM skill_runs r WHERE r.project = ? AND " + \
        skill_source_privacy.visible_run(conn, "r")
    args = [project]
    if slug is not None:
        job = conn.execute("SELECT id FROM skill_jobs WHERE project = ? AND"
                           " slug = ?", (project, slug)).fetchone()
        if job is None:
            if not slug.startswith("builtin-"):
                raise KeyError("Unknown saved job.")
            return {"project": project, "runs": [], "next_before": None}
        sql += " AND r.job_id = ?"
        args.append(job[0])
    if before is not None:
        sql += " AND r.id < ?"
        args.append(before)
    rows = conn.execute(sql + " ORDER BY r.id DESC LIMIT ?",
                        args + [limit + 1]).fetchall()
    more = len(rows) > limit
    rows = rows[:limit]
    return {"project": project, "runs": [public(conn, r) for r in rows],
            "next_before": rows[-1]["id"] if more and rows else None}


def db_project(conn, project):
    from pmtool import db
    return db.get_project(conn, project)


def summary_line(run):
    """One history line: ``#7  Finished  Sort triage  opus  2026-...  cost``."""
    from pmtool import ref_fence
    return "#%d  %s  %s  %s  %s%s  %s" % (
        run["id"], state_label(run["state"]),
        ref_fence.quote(run["title"] or ""), run["model"] or "?",
        run["started"], " to %s" % run["ended"] if run["ended"] else "",
        cost_label(run["usage"]))
