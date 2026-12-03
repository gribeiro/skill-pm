"""``pm pm hold``: the PM says why it keeps worker slots free.

``pm pm hold --reason TEXT [--minutes N]`` states a hold for N minutes
(default :data:`pmtool.idle_slots.HOLD_DEFAULT_MINUTES`, at most
:data:`pmtool.idle_slots.HOLD_MAX_MINUTES`); it lapses by itself. ``pm pm
hold --clear`` ends it now; ``pm pm hold`` alone shows it. While it holds,
``pm status``, ``pm next`` and the board show the hold and its reason in
place of the idle-slots line, the free slots still in it, and ``pm request
wait`` doesn't wake the PM for idle slots (:mod:`pmtool.idle_slots`).

The PM's (or the user's) command: pm's own agents (leads, workers, the
request assistant) and a session that isn't the PM are refused
(:mod:`pmtool.pm_gate`). The reason is masked like other agent text when
an agent writes it. Logged as ``slots_hold`` / ``slots_hold_clear``.
"""

from pmtool import cli, idle_slots


def _who(ctx):
    from pmtool import needs_pm
    who = needs_pm.for_pm(ctx.conn, ctx.project)
    if who is None:
        raise cli.PMError("pm pm hold is the PM's: only the PM session (or "
                          "you, at a terminal) states a hold of the worker "
                          "slots")
    return "you" if who == "user" else "pm"


def _show(ctx, es, rec):
    """The hold and every pool's idle slots: ``idle_slots`` the first
    entry, as before; with per-model slots also ``pools`` (each entry, as
    ``needs_pm.idle_slots``) and a line per pool."""
    e = es[0] if es else None
    h = idle_slots.active_hold(rec)
    data = {"project": ctx.project, "hold": h,
            "idle_slots": idle_slots.public(e) if e else None}
    if e and "model" in e:
        data["pools"] = [idle_slots.public(x) for x in es]
    if h is None:
        text = "no hold: pm request wait wakes the PM when worker slots " \
               "stay free while tasks are ready"
    else:
        from pmtool import ref_fence
        text = "holding worker slots since %s, until %s (%d min left): %s" % (
            idle_slots._clock(h["since"]), idle_slots._clock(h["until"]),
            h["minutes_left"], ref_fence.quote(h["reason"]))
    if es:
        text += "\n" + "\n".join(idle_slots.pool_lines(es))
    return data, text


def cmd_hold(ctx, args):
    ctx.require_project()
    conn = ctx.conn
    if args.clear and (args.reason is not None or args.minutes is not None):
        raise ValueError("--clear takes no --reason or --minutes")
    if args.reason is None and args.minutes is None and not args.clear:
        return _show(ctx, idle_slots.entries(conn, ctx.project),
                     idle_slots.hold_record(conn, ctx.project))
    by = _who(ctx)
    if args.clear:
        ended = idle_slots.clear_hold(conn, ctx.project, by)
        data, text = _show(ctx, idle_slots.entries(conn, ctx.project), None)
        data["cleared"] = ended
        return data, ("hold ended" if ended else "no hold to end") + \
            "\n" + text
    reason = " ".join((args.reason or "").split())
    if not reason:
        raise ValueError("--reason is needed: say why the slots stay free "
                         "(the user reads it on the board)")
    if len(reason) > idle_slots.REASON_MAX:
        raise ValueError("--reason is longer than %d characters"
                         % idle_slots.REASON_MAX)
    minutes = idle_slots.HOLD_DEFAULT_MINUTES if args.minutes is None \
        else args.minutes
    if not 1 <= minutes <= idle_slots.HOLD_MAX_MINUTES:
        raise ValueError("--minutes must be 1 to %d: a longer hold is "
                         "stated again when it lapses"
                         % idle_slots.HOLD_MAX_MINUTES)
    from pmtool import text_mask
    reason = text_mask.prepare(conn, text_mask.USER if by == "you"
                               else text_mask.AGENT, reason)
    rec = idle_slots.set_hold(conn, ctx.project, reason, minutes, by)
    data, text = _show(ctx, idle_slots.entries(conn, ctx.project), rec)
    return data, text


def register(sub):
    psub = cli.subcommands(sub, "pm")
    h = cli.add_command(psub, "hold", cmd_hold,
                        "say why worker slots stay free (at most %d min; "
                        "shown on the board, quiets pm request wait's "
                        "idle-slots wake-up)" % idle_slots.HOLD_MAX_MINUTES)
    h.add_argument("--reason", metavar="TEXT",
                   help="why the slots stay free, in a sentence the user "
                        "reads")
    h.add_argument("--minutes", type=int, metavar="N",
                   help="how long (default %d, at most %d); it lapses by "
                        "itself" % (idle_slots.HOLD_DEFAULT_MINUTES,
                                    idle_slots.HOLD_MAX_MINUTES))
    h.add_argument("--clear", action="store_true",
                   help="end the hold now")
