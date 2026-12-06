"""``pm worker wait [SLUG ...] [--squad NAME] [--timeout SECONDS]``: block
until one of the running ``pm worker`` runs ends (task
squad-lead-on-codex; docs/hosts.md, "Squad leads on Codex").

A Codex squad lead starts its workers with ``pm worker launch``; they run
detached, and nothing calls the lead back when one ends. So the lead
waits here instead of ending its turn: the command returns (exit 0) as
soon as one of the watched workers has ended (each one reconciled by
:func:`pmtool.worker_runtime.refresh`, which also closes its run and
hands its card on), at once when none of them is running, and with exit 1
after ``--timeout`` seconds (the lead runs it again). The watched workers
are the ``SLUG``\\ s given, else the running workers of the tasks of squad
``--squad``, else every running worker of the project. It only reads and
reconciles: anyone may run it. Standard library only.
"""

import time

from pmtool import cli, db

DEFAULT_TIMEOUT = 300
MAX_TIMEOUT = 3600
POLL_S = 2.0


def _running(ctx, slugs):
    """The workers among ``slugs`` that are running (or may be: ``ps``
    gave no answer), each reconciled."""
    from pmtool import worker_runtime as wr
    out = []
    for slug in slugs:
        st = wr.refresh(ctx, slug)
        if st.get("alive"):
            out.append(slug)
    return out


def watched(ctx, args):
    """The slugs this wait watches (the running ones among them)."""
    from pmtool import worker_runtime as wr
    if args.slugs:
        slugs = [cli._get_task(ctx, s)["slug"] for s in args.slugs]
    else:
        slugs = wr._slugs(ctx.project)
        if args.squad:
            from pmtool import squads
            sq = squads.get_squad(ctx.conn, ctx.project, args.squad)
            if sq is None:
                raise KeyError("no squad %r in project %r"
                               % (args.squad, ctx.project))
            mine = {t["slug"] for t in db.list_tasks(ctx.conn, ctx.project)
                    if t.get("squad") == sq["name"]}
            slugs = [s for s in slugs if s in mine]
    return _running(ctx, slugs)


def _ended(ctx, slug):
    from pmtool import worker_runtime as wr
    st = wr.read_state(ctx.project, slug)
    exit_ = None
    if st.get("status") != "running":
        # The runner's error line is the worker's words: quoted for an
        # agent, as pm worker ps does.
        exit_ = wr.exit_text(dict(st, error=None))
        if st.get("stop_reason") == "error" and st.get("error"):
            from pmtool import ref_fence
            exit_ += ": " + ref_fence.quote(st["error"], 200, plain='"%s"')
    return {"slug": slug, "status": st.get("status"),
            "stop_reason": st.get("stop_reason"), "exit": exit_}


def cmd_wait(ctx, args):
    ctx.require_project()
    if not 0 <= args.timeout <= MAX_TIMEOUT:
        raise ValueError("--timeout must be 0 to %d seconds" % MAX_TIMEOUT)
    watching = watched(ctx, args)
    who = ("squad %s's" % args.squad) if args.squad else "the watched"
    if not watching:
        return ({"project": ctx.project, "ended": [], "running": [],
                 "timed_out": False},
                "no worker of %s is running" % (
                    "squad " + args.squad if args.squad else "these tasks"
                    if args.slugs else "this project"))
    deadline = time.monotonic() + args.timeout
    while True:
        left = _running(ctx, watching)
        ended = [s for s in watching if s not in left]
        if ended:
            rows = [_ended(ctx, s) for s in ended]
            text = "\n".join("worker %s ended: %s" % (
                r["slug"], r["exit"] or r["status"]) for r in rows)
            if left:
                text += "\nstill running: " + ", ".join(left)
            return ({"project": ctx.project, "ended": rows, "running": left,
                     "timed_out": False}, text)
        if time.monotonic() >= deadline:
            ctx.exit_code = 1
            return ({"project": ctx.project, "ended": [], "running": left,
                     "timed_out": True},
                    "after %ds %s workers are still running: %s (run pm "
                    "worker wait again)" % (args.timeout, who,
                                            ", ".join(left)))
        time.sleep(min(POLL_S, max(0.05, deadline - time.monotonic())))


def add_parser(wsub):
    """``pm worker wait``'s parser (called from worker_cli.register)."""
    w = cli.add_command(wsub, "wait", cmd_wait,
                        "wait until one of the running workers ends (exit "
                        "0, at once when none runs) or the timeout passes "
                        "(1)")
    w.add_argument("slugs", nargs="*", metavar="SLUG",
                   help="the workers to watch (default: --squad's, else "
                        "every running worker)")
    w.add_argument("--squad", metavar="NAME",
                   help="watch the workers of this squad's tasks")
    w.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT,
                   metavar="SECONDS",
                   help="give up after this long (default %d, at most %d)"
                        % (DEFAULT_TIMEOUT, MAX_TIMEOUT))
    return w
