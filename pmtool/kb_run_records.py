"""Record knowledge from run and task events through the KB's writers."""

import hashlib
import json

from pmtool import db, kb, kb_run_report, text_mask

UNREVIEWED = "unreviewed"
LAUNCHED = ("claude", "codex", "command")


def _events(conn, project, kind, task, task_id=None):
    """The task's events, including KB events (which carry a slug instead)."""
    if task_id is not None:
        rows = conn.execute(
            "SELECT id, data FROM events WHERE project = ? AND kind = ?"
            " AND task_id = ? ORDER BY id", (project, kind, task_id))
    else:
        rows = conn.execute(
            "SELECT id, data FROM events WHERE project = ? AND kind = ?"
            " AND task_id IS NULL AND json_extract(data, '$.task') = ?"
            " ORDER BY id", (project, kind, task))
    for row in rows:
        data = json.loads(row["data"] or "{}")
        if isinstance(data, dict):
            yield row["id"], data


def _brief_reads(conn, project, task, run):
    entries = dict.fromkeys(
        entry
        for _, brief in _events(conn, project, "kb_brief", task)
        if brief.get("run") == run and brief.get("for") == "worker"
        for entry in brief.get("entries", ()))
    for entry in entries:
        db.log_event(conn, project, "kb_read", None, {
            "entry": entry, "task": task, "run": run, "author": "worker",
            "writer": text_mask.AGENT, "source": "brief"})
    return len(entries)


def _worker_prov(conn, project, task, run):
    host = {"claude": "claude-code", "codex": "codex"}.get(run["runner"])
    prov = {"writer": text_mask.AGENT, "author": "worker", "task": task,
            "run": run["run"], "host": host or run["host"] or "script",
            "model": run["model_used"] or run["model"]}
    try:
        return kb.clean_provenance(conn, project, prov)
    except ValueError:
        # Older generic run starts could name an arbitrary model.
        return kb.clean_provenance(conn, project, dict(prov, model=None))


def _new_problem(conn, project, task, prov, index, title, diagnosis):
    suffix = "-%d-%d" % (prov["run"], index)
    stem = ("kb-" + task)[:48 - len(suffix)].rstrip("-") + suffix
    slug, n = stem, 1
    while conn.execute("SELECT 1 FROM kb_entries WHERE project = ? AND slug = ?",
                       (project, slug)).fetchone():
        n += 1
        ending = "-%d" % n
        slug = stem[:48 - len(ending)].rstrip("-") + ending
    kb.add_entry(conn, project, slug, title, summary=diagnosis,
                 tags=(UNREVIEWED,), tasks=(task,), prov=prov)
    return slug


def _record_item(conn, project, task, prov, index, item):
    kind, slug, diagnosis, change, result = item
    with db.write_tx(conn):
        if kind == "NEW":
            slug = _new_problem(conn, project, task, prov, index, slug,
                                diagnosis)
        row = conn.execute(
            "SELECT id FROM kb_entries WHERE project = ? AND slug = ?"
            " AND removed IS NULL", (project, slug)).fetchone()
        if row is None:
            return "missing_entries"
        if conn.execute(
                "SELECT 1 FROM kb_attempts WHERE entry_id = ? AND task = ?"
                " AND run = ?", (row["id"], task, prov["run"])).fetchone():
            return "duplicates"
        kb.add_attempt(conn, project, slug, change,
                       rationale=diagnosis + "\nWorker reported: " + result,
                       prov=prov)
    return "attempts"


def finish(conn, project, task, run, outcome, verdict, report):
    """Record once in the transaction that writes this run's finish event."""
    if not kb.enabled(conn, project):
        return None
    slug, n = task["slug"], run["run"]
    summary = {"briefed": _brief_reads(conn, project, slug, n),
               "attempts": 0, "unreviewed": 0, "malformed_lines": 0,
               "missing_entries": 0, "duplicates": 0, "outcomes": 0}
    start = conn.execute(
        "SELECT id, data FROM events WHERE task_id = ? AND kind = 'run_start'"
        " ORDER BY id DESC LIMIT 1", (task["id"],)).fetchone()
    if report is None and run["runner"] in LAUNCHED and run["transcript"]:
        try:
            fmt = json.loads(start["data"]).get("format")
            report = kb_run_report.from_transcript(conn, dict(run, format=fmt))
        except OSError:
            report = None
    items, summary["malformed_lines"] = kb_run_report.parse(report)
    if items:
        prov = _worker_prov(conn, project, slug, run)
        seen = set()
        for index, item in enumerate(items, 1):
            key = item[0], item[1].casefold()
            if key in seen:
                summary["duplicates"] += 1
                continue
            try:
                written = _record_item(conn, project, slug, prov, index, item)
            except (KeyError, ValueError):
                summary["malformed_lines"] += 4
                continue
            seen.add(key)
            summary[written] += 1
            if item[0] == "NEW" and written == "attempts":
                summary["unreviewed"] += 1
    summary["outcomes"] = _before_finish(conn, project, task, n, start["id"],
                                         outcome, verdict)
    return summary


def _before_finish(conn, project, task, run, start, outcome, verdict):
    """Catch a rework move or a failed merge that preceded the report."""
    slug = task["slug"]
    if outcome == "abandoned":
        return record_outcomes(conn, project, slug, "unknown",
                               "pm run: " + (verdict or "run abandoned"),
                               run=run)
    latest = []
    for eid, data in _events(conn, project, "status", slug, task["id"]):
        if eid > start and _is_rework(data):
            latest.append((eid, _rework_note(
                data.get("changes", {}).get("notes", {}).get("new"))))
    for eid, data in _events(conn, project, "merge_failed", slug, task["id"]):
        if eid > start and data.get("reason") == "tests_failed":
            latest.append((eid, failure_note(data)))
    if not latest:
        return 0
    return record_outcomes(conn, project, slug, "failed", max(latest)[1],
                           run=run)


def _is_rework(data):
    return data.get("from") == "review" and data.get("to") == "in_progress"


def _rework_note(note):
    return "pm task: returned from Review to In progress" + (
        " — " + str(note) if note else "")


def after_move(conn, project, task, data, note):
    if _is_rework(data) and kb.enabled(conn, project):
        from pmtool import runs
        previous = runs.list_runs(conn, project, task)[-1:]
        if previous:
            record_outcomes(conn, project, task, "failed", _rework_note(note),
                            run=previous[0]["run"])


def before_start(conn, project, task, previous, note):
    if previous and previous["outcome"] != "abandoned":
        record_outcomes(conn, project, task, "failed",
                        "pm run: a new run started" + (
                            " — " + str(note) if note else ""), run=previous["run"])


def failure_note(failure):
    names = ", ".join(row["test"] for row in failure.get("failed_tests", ()))
    return "pm merge: tests failed" + (" — " + names if names else "")


def record_outcomes(conn, project, task, status, observed, run=None, sha=None):
    """Append event evidence. Skip repeat evidence and any manual outcome."""
    if not kb.enabled(conn, project):
        return 0
    if len(observed) > kb.MAX_TEXT:
        observed = text_mask.prepare(conn, text_mask.AGENT, observed)[:kb.MAX_TEXT]
    key = hashlib.sha256((status + "\n" + observed).encode()).hexdigest()[:24]
    with db.write_tx(conn):
        return _record_outcomes(conn, project, task, status, observed, run,
                                sha, key)


def _record_outcomes(conn, project, task, status, observed, run, sha, key):
    automatic, seen = set(), set()
    for _, data in _events(conn, project, "kb_outcome", task):
        if data.get("automatic"):
            automatic.add(data["outcome_id"])
        if data.get("automatic") == key:
            seen.add((data["entry"], data["attempt"]))
    where = "" if run is None else " AND a.run = ?"
    args = (project, task) if run is None else (project, task, run)
    rows = conn.execute(
        "SELECT e.slug, a.seq, a.run, (SELECT MAX(id) FROM kb_outcomes"
        " WHERE attempt_id = a.id) AS latest FROM kb_attempts a"
        " JOIN kb_entries e ON e.id = a.entry_id WHERE e.project = ?"
        " AND a.task = ? AND a.run IS NOT NULL AND e.removed IS NULL"
        + where + " ORDER BY a.id", args).fetchall()
    written = 0
    for row in rows:
        slug, seq, n, latest = row
        if (slug, seq) in seen or (latest is not None and latest not in automatic):
            continue
        kb.record_outcome(
            conn, project, slug, seq, status, observed=observed,
            correct=latest is not None, event={"automatic": key},
            prov={"writer": text_mask.AGENT, "author": "pm", "host": "script",
                  "task": task, "run": n, "commit_sha": sha})
        written += 1
    return written


def reminder(summary):
    """Report what this command wrote, using only counts and pm's words."""
    if summary is None:
        return None
    recorded = (("briefed", "brief entry", "brief entries"),
                ("attempts", "attempt", "attempts"),
                ("unreviewed", "unreviewed entry", "unreviewed entries"),
                ("outcomes", "outcome", "outcomes"))
    skipped = (("malformed_lines", "malformed line", "malformed lines"),
               ("missing_entries", "unavailable entry", "unavailable entries"),
               ("duplicates", "duplicate", "duplicates"))
    text = "knowledge base: recorded " + ", ".join(
        "%d %s" % (summary[key], one if summary[key] == 1 else many)
        for key, one, many in recorded if key in summary)
    discarded = ["%d %s" % (summary[key], one if summary[key] == 1 else many)
                 for key, one, many in skipped if summary.get(key)]
    if discarded:
        text += ". Skipped " + ", ".join(discarded)
    return dict(summary, text=text)


def merge_pass(conn, project, task, sha):
    if not kb.enabled(conn, project):
        return None
    written = 0
    if sha:
        written = record_outcomes(
            conn, project, task, "worked",
            "pm merge: the project's tests passed at " + sha, sha=sha[:40])
    return {"outcomes": written}


def merge_failure(ctx, task, branch, target, failure):
    """Record the failure event and its KB outcomes in the same transaction."""
    with db.write_tx(ctx.conn):
        db.log_event(ctx.conn, ctx.project, "merge_failed", task["id"], {
            "slug": task["slug"], "branch": branch, "target": target,
            "reason": "tests_failed",
            **{key: failure[key] for key in ("failed_tests", "flaky")
               if key in failure}})
        outcomes = record_outcomes(ctx.conn, ctx.project, task["slug"],
                                   "failed", failure_note(failure))
    return reminder({"outcomes": outcomes}) if kb.enabled(
        ctx.conn, ctx.project) else None
