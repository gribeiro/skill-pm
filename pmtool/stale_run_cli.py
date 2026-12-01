"""``pm run alive``: the PM says a run open for hours is alive.

``pm run alive SLUG [--minutes N] [--note TEXT]`` marks the task's open
run as seen alive for N minutes (default
:data:`pmtool.idle_slots.ALIVE_DEFAULT_MINUTES`, at most
:data:`pmtool.idle_slots.ALIVE_MAX_MINUTES`): ``pm request wait`` does not
wake the PM for it as a stale run until the mark lapses, ``pm status
--json`` shows ``seen_alive_until`` on it, and ``pm run finish`` clears it
(:mod:`pmtool.idle_slots`, "Stale runs"). Marking it again replaces the
mark. Logged as ``run_alive``; the note is masked like other agent text
when an agent writes it.

A flag of its own command, not of ``pm run start`` or ``pm run finish``:
the run goes on, and nothing about it changes but what the wait says.
The PM's (or a squad lead's, for its squad's runs, or the user's) command
(:mod:`pmtool.pm_gate`).
"""

from pmtool import cli, idle_slots


def _open_run(ctx, t):
    from pmtool import runs
    open_run = runs._open_run(runs.list_runs(ctx.conn, ctx.project,
                                             t["slug"]))
    if open_run is None:
        raise ValueError("task %r has no open run: nothing to mark alive"
                         % t["slug"])
    row = ctx.conn.execute(
        "SELECT MAX(id) FROM events WHERE task_id = ? AND kind = 'run_start'",
        (t["id"],)).fetchone()
    return dict(open_run, event=row[0])


def _who(ctx):
    """``"you"``, ``"pm"`` or ``"lead"``; anyone else (a worker, the
    request assistant) is refused, also when hosts are off."""
    from pmtool import hosts, needs_pm
    who = needs_pm.for_pm(ctx.conn, ctx.project)
    if who is not None:
        return "you" if who == "user" else "pm"
    if hosts.detect()["role"] == "lead":
        return "lead"
    raise cli.PMError("pm run alive is the PM's: only the PM session, a "
                      "squad lead or you, at a terminal, says a run is alive")


def cmd_alive(ctx, args):
    ctx.require_project()
    t = cli._get_task(ctx, args.slug)
    minutes = idle_slots.ALIVE_DEFAULT_MINUTES if args.minutes is None \
        else args.minutes
    if not 1 <= minutes <= idle_slots.ALIVE_MAX_MINUTES:
        raise ValueError("--minutes must be 1 to %d: mark it again when it "
                         "lapses" % idle_slots.ALIVE_MAX_MINUTES)
    note = " ".join((args.note or "").split()) or None
    if note and len(note) > idle_slots.REASON_MAX:
        raise ValueError("--note is longer than %d characters"
                         % idle_slots.REASON_MAX)
    by = _who(ctx)
    run = _open_run(ctx, t)
    from pmtool import text_mask
    if note:
        note = text_mask.prepare(ctx.conn, text_mask.USER if by == "you"
                                 else text_mask.AGENT, note)
    mark = idle_slots.set_alive(ctx.conn, ctx.project, t, run, minutes,
                                note, by)
    started = idle_slots._ts(run["started"])
    hours = int((idle_slots._ts(mark["since"]) - started) // 3600) \
        if started is not None else None
    data = {"project": ctx.project, "slug": t["slug"], "run": run["run"],
            "seen_alive_until": mark["until"], "minutes": minutes,
            "note": note, "by": by, "hours_open": hours}
    text = ("run #%d of %s marked alive until %s (%d min): pm request wait "
            "won't wake you for it as a stale run until then; pm run finish "
            "%s ends the mark" % (run["run"], t["slug"],
                                  idle_slots._clock(mark["until"]), minutes,
                                  t["slug"]))
    return data, text


def register(subparsers):
    rsub = cli.subcommands(subparsers, "run")
    p = cli.add_command(rsub, "alive", cmd_alive,
                        "say a run open for hours is alive (at most %d min): "
                        "pm request wait doesn't wake you for it meanwhile"
                        % idle_slots.ALIVE_MAX_MINUTES)
    p.add_argument("slug")
    p.add_argument("--minutes", type=int, metavar="N",
                   help="how long (default %d, at most %d); it lapses by "
                        "itself" % (idle_slots.ALIVE_DEFAULT_MINUTES,
                                    idle_slots.ALIVE_MAX_MINUTES))
    p.add_argument("--note", metavar="TEXT",
                   help="what you saw (its processes, its last commit)")
