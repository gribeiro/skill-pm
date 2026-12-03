"""Terminal commands registered under pm skill schedule."""

import json
import sys
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pmtool import cli, skill_runtime, skill_schedules as schedules, skills, sprint_text


TIMER_LABELS = {
    "absent": "Install the scheduler with pm skill schedule install",
    "starting": "Scheduler starting",
    "active": "Scheduler active",
    "stopped": "Scheduler stopped",
    "error": "Scheduler could not start",
}
FAILED_WHERE = ("It waits in Needs you as \u201cSaved job schedule paused\u201d "
                "until you resume or remove it.")
PREFLIGHT_TEXT = {
    "model_unavailable": skills.NO_MODEL,
    "price_unavailable": schedules.NO_SPEND,
    "runner_unavailable": skill_runtime.NO_RUNNER,
    "login_required": skill_runtime.AUTH_FAILED,
    "folders_unavailable": "The saved job’s folders are unavailable.",
    "prerequisite_missing": "A saved job requirement is missing.",
    "zone_unavailable": schedules.ZONE_UNAVAILABLE,
    "agent_guard": "The selected runner was refused by the agent guard.",
}


def _read_rule(path):
    try:
        if path == "-":
            raw = sys.stdin.buffer.read(schedules.RULE_BYTES + 1)
        else:
            with open(path, "rb") as source:
                raw = source.read(schedules.RULE_BYTES + 1)
    except OSError:
        raise skills.Invalid("file", "Could not read the schedule file.") from None
    if len(raw) > schedules.RULE_BYTES:
        raise skills.Invalid("file", "Use a JSON file of at most 2 KiB.")
    try:
        return json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        raise skills.Invalid("file", "Use a UTF-8 JSON object.") from None


def _utc(seconds):
    return datetime.fromtimestamp(seconds, schedules.UTC).strftime("%Y-%m-%d %H:%M UTC")


def _timer_text(scheduler):
    if scheduler["timer_error"] == schedules.MISSED_CHECK:
        return schedules.MISSED_CHECK
    return TIMER_LABELS[scheduler["timer_state"]]


def _due_text(due, zone, last_tick):
    if zone:
        try:
            local = datetime.fromtimestamp(due, ZoneInfo.no_cache(zone))
        except (ZoneInfoNotFoundError, OSError, ValueError):
            return schedules.ZONE_UNAVAILABLE
        timestamp = "%s %s" % (local.isoformat(sep=" ", timespec="minutes"), zone)
    else:
        timestamp = _utc(due)
    label = "Due" if last_tick is not None and due <= last_tick else "Next run"
    return "%s %s" % (label, timestamp)


def _schedule_text(schedule, scheduler):
    if schedule is None:
        return schedules.NO_SCHEDULE
    rule = schedule["rule"]
    kind = rule["kind"]
    zone = rule.get("zone")
    if kind == "interval":
        repeat = "Every %d hours" % rule["hours"]
    elif kind == "event":
        repeat = schedules.EVENT_LABELS[rule["event"]]
    else:
        days = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
        day = "day" if kind == "daily" else days[rule["weekday"] - 1]
        repeat = "Every %s at %s (%s)" % (day, rule["time"], zone)
    lines = [repeat, "Revision %d" % schedule["revision"]]
    reason = {"paused": "Schedule paused", "failed": "Paused after 3 failures",
              "review": schedules.REVIEW}.get(schedule["state"])
    if reason:
        lines.append(reason)
        if schedule["state"] == "failed":
            lines.append(FAILED_WHERE)
    else:
        if scheduler["paused"]:
            lines.append("All schedules paused")
        elif _timer_text(scheduler) != TIMER_LABELS["active"]:
            lines.append(_timer_text(scheduler))
        if kind == "event":
            lines.append("Waiting for an event")
        elif schedule["next_due"] is not None:
            lines.append(_due_text(schedule["next_due"], zone, scheduler["last_tick"]))
        else:
            lines.append(schedules.ZONE_UNAVAILABLE)
    if schedule["skip_next"]:
        lines.append("Next run will be skipped")
    if schedule["last_attempt"]:
        lines.append(_attempt_text(schedule["last_attempt"]))
    return "\n".join(lines)


def _attempt_text(attempt):
    event = attempt["event"] or {}
    if event.get("kind") == "sprint_close":
        source = "Sprint closed " + sprint_text.named(event["sprint"], quoted=False)
    elif event.get("kind") == "triage_add":
        source = "New triage item #%d" % event["item"]
    else:
        source = {"now": "Run now", "clock": "Scheduled", "event": "Event"}[attempt["source"]]
    if attempt["due_utc"] is not None:
        source += " " + _utc(attempt["due_utc"])
    outcome = {"claimed": "Started run #%s" % attempt["run_id"],
               "skipped": "Skipped", "busy": "Skipped because the job was already open",
               "daily_limit": "Daily schedule limit reached",
               "preflight_failed": "Could not start"}[attempt["outcome"]]
    if attempt["outcome"] == "preflight_failed":
        outcome += ". " + PREFLIGHT_TEXT[attempt["reason"]]
    return "#%d  %s  %s  Observed %s" % (
        attempt["id"], source, outcome, _utc(attempt["observed"]))


def _status_text(scheduler):
    cents = scheduler["charged_cents"] + scheduler["reserved_cents"]
    lines = [_timer_text(scheduler), "Revision %d" % scheduler["revision"],
             "Schedule allowance $%.2f / $%.2f" % (
                 cents / 100, scheduler["daily_cap_cents"] / 100),
             "$%.2f charged, $%.2f reserved" % (
                 scheduler["charged_cents"] / 100, scheduler["reserved_cents"] / 100),
             "Resets at " + _utc(scheduler["reset_at"])]
    if scheduler["backend"]:
        lines.append(scheduler["backend"])
    if scheduler["last_tick"] is not None:
        lines.append("Last check " + _utc(scheduler["last_tick"]))
    if scheduler["timer_error"] and scheduler["timer_error"] != schedules.MISSED_CHECK:
        lines.append(scheduler["timer_error"])
    if scheduler["paused"]:
        lines.append("New scheduled runs are paused. Open runs can finish.")
    return "\n".join(lines)


def _run(ctx, operation, label=None, *, disclosure=False):
    if disclosure and not ctx.json:
        print(schedules.ACCESS, file=sys.stderr)
    try:
        out = operation()
    except skills.Invalid as error:
        if not ctx.json:
            raise
        ctx.exit_code = cli._fail(str(error), False)
        return {"error": str(error), "field": error.field}, ""
    if ctx.json:
        return out, ""
    if callable(label):
        return out, label(out)
    return out, label


def _revision(args):
    return skills.decimal("revision", args.revision)


def _job_body(args):
    return {"revision": _revision(args),
            "job_revision": skills.decimal("job_revision", args.job_revision)}


def _job(ctx, args):
    ctx.require_project()
    return ctx.conn, ctx.project, args.slug


def cmd_show(ctx, args):
    return _run(ctx, lambda: schedules.show(*_job(ctx, args)),
                lambda out: _schedule_text(out["schedule"],
                                           schedules.scheduler_status(ctx.conn)["scheduler"]))


def cmd_set(ctx, args):
    return _run(ctx, lambda: schedules.set_rule(
        *_job(ctx, args), dict(_job_body(args), rule=_read_rule(args.file))),
        "Schedule saved")


def cmd_pause(ctx, args):
    return _run(ctx, lambda: schedules.pause(
        *_job(ctx, args), {"revision": _revision(args)}), "Schedule paused")


def cmd_resume(ctx, args):
    return _run(ctx, lambda: schedules.resume(*_job(ctx, args), _job_body(args)),
                "Schedule resumed", disclosure=True)


def cmd_skip_next(ctx, args):
    return _run(ctx, lambda: schedules.skip_next(
        *_job(ctx, args), {"revision": _revision(args)}), "Next run will be skipped")


def cmd_run_now(ctx, args):
    return _run(ctx, lambda: schedules.run_now(*_job(ctx, args), _job_body(args),
                                                    hint=ctx.repo),
                lambda out: "Started run #%d" % out["run"]["id"], disclosure=True)


def cmd_remove(ctx, args):
    return _run(ctx, lambda: schedules.remove(*_job(ctx, args), _revision(args)),
                "Schedule removed")


def _history_text(out, slug):
    lines = [_attempt_text(attempt) for attempt in out["attempts"]]
    if out["next_before"] is not None:
        lines.append("More: pm skill schedule history %s --before %d" %
                     (slug, out["next_before"]))
    return "\n".join(lines) or schedules.NO_HISTORY


def cmd_history(ctx, args):
    return _run(ctx, lambda: schedules.history(
        *_job(ctx, args), None if args.before is None else skills.decimal("before", args.before),
        20 if args.limit is None else skills.decimal("limit", args.limit)),
        lambda out: _history_text(out, args.slug))


def cmd_status(ctx, args):
    return _run(ctx, lambda: schedules.scheduler_status(ctx.conn),
                lambda out: _status_text(out["scheduler"]))


def cmd_tick(ctx, args):
    import os
    from pmtool import skill_schedule_install as timer
    from pmtool import skill_schedule_tick
    token = os.environ.pop(timer.TOKEN_ENV, None)
    if token is not None and not timer.token_matches(ctx.conn, token):
        # A timer's tick whose install was removed or replaced.
        return _run(ctx, lambda: {"tick": None}, TOKEN_GONE)
    return _run(ctx, lambda: {"tick": skill_schedule_tick.tick(ctx.conn)},
                lambda out: skill_schedule_tick.summary_text(out["tick"]))


TOKEN_GONE = ("This scheduler timer is no longer installed, so nothing was "
              "checked.")


def _lifecycle(ctx, name):
    """install, stop, start and uninstall (pmtool/skill_schedule_install.py):
    the user at a terminal only."""
    import os
    from pmtool import skill_schedule_install as timer
    env = os.environ
    try:
        timer._human(env, name)
        if name == "install":
            data, text = timer.install(ctx.conn, env, timer.ask)
        else:
            data, text = getattr(timer, name)(ctx.conn, env)
    except timer.Refused as error:
        raise cli.PMError(str(error)) from None
    return data, ("" if ctx.json else text)


def cmd_install(ctx, args):
    return _lifecycle(ctx, "install")


def cmd_stop(ctx, args):
    return _lifecycle(ctx, "stop")


def cmd_start(ctx, args):
    return _lifecycle(ctx, "start")


def cmd_uninstall(ctx, args):
    return _lifecycle(ctx, "uninstall")


def cmd_pause_all(ctx, args):
    return _run(ctx, lambda: schedules.pause_all(
        ctx.conn, {"revision": _revision(args)}), "All schedules paused")


def cmd_resume_all(ctx, args):
    return _run(ctx, lambda: schedules.resume_all(
        ctx.conn, {"revision": _revision(args)}), "All schedules resumed")


def cmd_limit(ctx, args):
    return _run(ctx, lambda: schedules.limit(
        ctx.conn, _revision(args), skills.decimal("cents", args.cents)),
        "Daily schedule limit saved")


def register(commands):
    parser = cli.add_command(commands, "schedule", None, "Manage saved job schedules")
    actions = parser.add_subparsers(dest="schedule_cmd", required=True)
    for name, handler, help_text in (
        ("show", cmd_show, "Show a job's schedule"),
        ("set", cmd_set, "Save a paused schedule rule"),
        ("pause", cmd_pause, "Pause a job's schedule"),
        ("resume", cmd_resume, "Resume a job's schedule"),
        ("skip-next", cmd_skip_next, "Skip the next automatic opportunity"),
        ("run-now", cmd_run_now, "Request a scheduled run now"),
        ("remove", cmd_remove, "Remove a schedule and keep its history"),
        ("history", cmd_history, "Show schedule attempts, newest first"),
    ):
        sub = cli.add_command(actions, name, handler, help_text)
        sub.add_argument("slug", metavar="SLUG")
        if name not in ("show", "history"):
            sub.add_argument("--revision", metavar="N", required=True)
        if name in ("set", "resume", "run-now"):
            sub.add_argument("--job-revision", metavar="J", required=True)
        if name == "set":
            sub.add_argument("--file", metavar="PATH", required=True,
                             help="rule JSON file or - for stdin")
        if name == "history":
            sub.add_argument("--before", metavar="ID")
            sub.add_argument("--limit", metavar="N")
    cli.add_command(actions, "status", cmd_status, "Show scheduler status and allowance")
    cli.add_command(actions, "tick", cmd_tick,
                    "Check schedules once and start what is due (the timer's step)")
    for name, handler, help_text in (
        ("pause-all", cmd_pause_all, "Pause all scheduled starts"),
        ("resume-all", cmd_resume_all, "Resume all scheduled starts"),
        ("limit", cmd_limit, "Set the shared daily allowance in US cents"),
    ):
        sub = cli.add_command(actions, name, handler, help_text)
        if name == "limit":
            sub.add_argument("cents", metavar="CENTS")
        sub.add_argument("--revision", metavar="N", required=True)
    for name, handler, help_text in (
        ("install", cmd_install,
         "Install the timer that checks schedules once a minute (asks first)"),
        ("stop", cmd_stop, "Stop the scheduler's timer"),
        ("start", cmd_start, "Start the scheduler's timer again"),
        ("uninstall", cmd_uninstall, "Remove the scheduler's timer and its files"),
    ):
        cli.add_command(actions, name, handler, help_text)
