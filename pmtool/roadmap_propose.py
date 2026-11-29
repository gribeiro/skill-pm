"""``pm roadmap propose``: start, resume or retry the roadmap's product
owner run (:mod:`pmtool.roadmap_run`; docs/roadmap.md, section 13)::

    pm roadmap propose [MESSAGE] [--wait SECONDS]     (you)

``MESSAGE`` is said in the dialogue first (``-`` reads stdin). Only you
may start it: an agent session, the PM and the owner run itself are
refused (who the caller is, never a flag). Standard library only.
"""

import sys

from pmtool import cli, roadmap as rm, roadmap_run, text_mask


def fmt_run(r, questions=None):
    """One line about the run, for ``pm roadmap show`` and ``propose``
    (``questions``: the roadmap's pending round, if any)."""
    if r["state"] == "running":
        line = "Product owner: running since %s (%s)" % (
            r["started"], (r["activity"] or "working").rstrip("…"))
        if r["queued"]:
            line += "; your new message is next"
        return line
    if r["state"] == "failed":
        return ("Product owner: failed: %s (pm roadmap propose retries it)"
                % r["error"])
    if r["runs"] and questions:
        return ("Product owner: asked round %d of questions at %s; answer "
                "them (pm roadmap answer, or the board), then pm roadmap "
                "propose sends your answers" % (questions["round"],
                                                r["ended"]))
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
    v = rm.view(ctx.conn, ctx.project)
    text = fmt_run(r, v["questions"])
    if args.wait and r["state"] != "running" and r.get("started"):
        # What it wrote in this run, so a terminal user needn't run show.
        from pmtool import roadmap_cli
        for m in v["messages"]:
            if m["author"] == rm.OWNER and m["created"] >= r["started"]:
                text += "\n" + "\n".join(roadmap_cli.fmt_message(m))
    return {"run": r, "roadmap": v}, text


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
