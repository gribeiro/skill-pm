"""``pm roadmap propose``: start, resume or retry the roadmap's product
owner run (:mod:`pmtool.roadmap_run`; docs/roadmap.md, section 12)::

    pm roadmap propose [MESSAGE] [--wait SECONDS]     (you)

``MESSAGE`` is said in the dialogue first (``-`` reads stdin). Only you
may start it: an agent session, the PM and the owner run itself are
refused (who the caller is, never a flag). Standard library only.
"""

import sys

from pmtool import cli, roadmap as rm, roadmap_run, text_mask


def fmt_run(r):
    """One line about the run, for ``pm roadmap show`` and ``propose``."""
    if r["state"] == "running":
        line = "Product owner: running since %s (%s)" % (
            r["started"], (r["activity"] or "working").rstrip("…"))
        if r["queued"]:
            line += "; your new message is next"
        return line
    if r["state"] == "failed":
        return ("Product owner: failed: %s (pm roadmap propose retries it)"
                % r["error"])
    if r["runs"]:
        return "Product owner: done at %s (pm roadmap propose MESSAGE " \
               "answers it)" % r["ended"]
    return "Product owner: not started (pm roadmap propose starts it)"


def cmd_propose(ctx, args):
    ctx.require_project()
    c = rm.caller(ctx.conn, ctx.project)
    if c["as"] != rm.YOU:
        raise rm.Refused("`pm roadmap propose` is for you, and this is %s: "
                         "the user starts the product owner on the board's "
                         "Roadmap view or with pm roadmap propose in a "
                         "terminal" % c["who"])
    body = sys.stdin.read() if args.message == "-" else args.message
    writer = text_mask.cli_writer()
    r = roadmap_run.run(ctx.conn, ctx.project, body=body, hint=ctx.repo,
                        writer=writer)
    if body is not None:
        text_mask.cli_warn(writer, body)
    if args.wait:
        r = roadmap_run.wait(ctx.conn, ctx.project, args.wait, hint=ctx.repo)
    return {"run": r, "roadmap": rm.view(ctx.conn, ctx.project)}, fmt_run(r)


def add_to(rsub):
    """Add ``propose`` under ``pm roadmap`` (called by
    :func:`pmtool.roadmap_cli.register`; this module isn't a ``*_cli``
    plugin, whose ``register`` would add a top-level command)."""
    p = cli.add_command(rsub, "propose", cmd_propose,
                        "you: start the product owner run (or resume it "
                        "with your message, or retry it after a failure)")
    p.add_argument("message", nargs="?", default=None,
                   help="a message for the product owner, said first ('-' "
                        "reads stdin)")
    p.add_argument("--wait", type=float, default=0, metavar="SECONDS",
                   help="wait up to SECONDS for the run to finish")
