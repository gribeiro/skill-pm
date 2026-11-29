"""``pm insights dismiss|wrong|undo|act|memory``: what you do about an
insight (:mod:`pmtool.insights_reactions`; contract in
``docs/insights-store.md``, section 12)::

    pm insights dismiss INSIGHT REASON    (you: fold it; the analyst won't
                                           raise it again unless its
                                           evidence changed)
    pm insights wrong INSIGHT REASON      (you: fold it; REASON is saved to
                                           the knowledge base page
                                           analyst-corrections)
    pm insights undo INSIGHT              (you: show it again)
    pm insights act INSIGHT [N] [--ref R] (you or the PM: take action N,
                                           1 for the first:
                                           file the task, add the
                                           convention or goal, or record
                                           the setting; --ref links one
                                           that exists; --dry-run shows
                                           what it would file)
    pm insights memory                    (everyone: what the next analyst
                                           run is told about your
                                           reactions)

``INSIGHT`` is its number (``#12``) or its key (the newest finished run's).
Mounted under ``pm insights`` by :func:`pmtool.insights_store_cmd.add_to`.
Who may run what comes from who the caller is, never from a flag.
"""

import sys

from pmtool import cli, insights_reactions as ir, insights_store as st, \
    ref_fence, text_mask
from pmtool.insights_store_cmd import day


def _who(ctx, action):
    ctx.require_project()
    c = st.caller(ctx.conn, ctx.project)
    return st.check(c, ctx.project, action)


def _text(value):
    return sys.stdin.read() if value == "-" else value


def _folded_line(ins):
    if ins["state"] == "open":
        return "insight #%d (%s) shows again" % (ins["id"], ins["key"])
    f = ins["folded"]
    return "%s insight #%d (%s) on %s%s" % (
        "dismissed" if ins["state"] == "dismissed" else "marked wrong",
        ins["id"], ins["key"], day(f["at"]),
        ": " + ref_fence.quote(f["text"], 300, plain='"%s"') if f["text"]
        else " (no reason given)")


def acted_line(a):
    """One action taken, as the CLI and the page say it."""
    f = a.get("followup") or {}
    pm = a.get("by") == st.PM
    kind = f.get("kind")
    if kind == "task":
        state = f["status"].replace("_", " ") if f.get("status") else \
            "deleted since"
        return ("the PM filed %s from this, %s on %s" if pm else
                "filed as %s, %s on %s") % (a["ref"], state, day(a["at"]))
    if kind == "kb":
        return "%s the convention %s on %s%s" % (
            "the PM added" if pm else "added as", a["ref"], day(a["at"]),
            "; briefs include it from now on" if f.get("exists") else
            " (removed since)")
    if kind == "goal":
        return "proposed as roadmap goal #%s on %s, %s" % (
            a["ref"], day(a["at"]), f.get("state") or "deleted since")
    if kind == "setting":
        now = ""
        if "value" in f:
            now = ", now %r" % (f["value"],)
            if "set" in f:
                now += " (as suggested)" if f["set"] else \
                    " (suggested %r)" % (f["suggested"],)
        return "%s the setting %s on %s%s" % (
            "the PM went to" if pm else "went to", a["ref"], day(a["at"]),
            now)
    return "done on %s" % day(a["at"])


def cmd_dismiss(ctx, args):
    by = _who(ctx, "react")
    iid = ir.resolve(ctx.conn, ctx.project, args.insight)
    writer = text_mask.cli_writer()
    text = _text(args.reason)
    out = ir.react(ctx.conn, ctx.project, iid, "dismissed", text, by=by,
                   writer=writer)
    text_mask.cli_warn(writer, text)
    return out, _folded_line(out["insight"]) + (
        "\nThe analyst won't raise it again unless its evidence changes, "
        "and then it says what changed.")


def cmd_wrong(ctx, args):
    by = _who(ctx, "react")
    iid = ir.resolve(ctx.conn, ctx.project, args.insight)
    writer = text_mask.cli_writer()
    text = _text(args.reason)
    out = ir.react(ctx.conn, ctx.project, iid, "wrong", text, by=by,
                   writer=writer)
    text_mask.cli_warn(writer, text)
    return out, _folded_line(out["insight"]) + (
        "\nSaved to the knowledge base as a correction (%s). The analyst "
        "reads it on every run and must not repeat the claim."
        % ir.CORRECTIONS)


def cmd_undo(ctx, args):
    by = _who(ctx, "react")
    iid = ir.resolve(ctx.conn, ctx.project, args.insight)
    out = ir.react(ctx.conn, ctx.project, iid, "undo", by=by,
                   writer=text_mask.cli_writer())
    lines = [_folded_line(out["insight"])]
    if out["corrections"] and out["corrections"].get("removed"):
        lines.append("Its correction was removed from %s." % ir.CORRECTIONS)
    for a in out["kept"]:
        lines.append("Undo doesn't undo what was done from it: %s."
                     % acted_line(a))
    return out, "\n".join(lines)


def cmd_act(ctx, args):
    by = _who(ctx, "act")
    iid = ir.resolve(ctx.conn, ctx.project, args.insight)
    # N counts from 1, as people do; the store and the routes use the
    # action's 0-based index.
    args.action = ir.index_of(ctx.conn, ctx.project, iid, args.action)
    if args.dry_run:
        d = dict(ir.draft(ctx.conn, ctx.project, iid, args.action))
        d["number"] = d["action"] + 1
        lines = ["%s (action %d of insight #%d), would be:" % (
            d["label"], d["number"], d["insight"])]
        fields = "\n".join("  %s: %s" % (k, v)
                           for k, v in d["fields"].items())
        lines.append(ref_fence.block(  # the analyst's words, for an agent
            "  The fields", fields, "what the analyst wrote"))
        return d, "\n".join(lines)
    writer = text_mask.cli_writer()
    fields = {k: getattr(args, k) for k in ("slug", "title", "priority",
                                            "sprint") if getattr(args, k)
              is not None}
    kind = _kind(ctx, iid, args.action) if (
        args.detail is not None or args.label) else None
    if args.detail is not None:
        fields[_DETAIL.get(kind, "detail")] = _text(args.detail)
    if args.label:
        fields[_LABELS.get(kind, "labels")] = cli._label_args(args.label)
    out = ir.act(ctx.conn, ctx.project, iid, args.action, by=by,
                 writer=writer, ref=args.ref, **fields)
    text_mask.cli_warn(writer, *[v for v in fields.values()
                                 if isinstance(v, str)])
    acted = out["insight"]["acted"][-1]
    text = acted_line(acted)
    if (out["made"] or {}).get("kind") == "setting":
        text += "\npm doesn't change settings from here: change it in " \
                "Settings (pm project set)."
    return out, text[0].upper() + text[1:]


# --detail and --label, by the action's kind (the draft's field names).
_DETAIL = {"file_task": "detail", "convention": "body", "goal": "goal"}
_LABELS = {"file_task": "labels", "convention": "tags"}


def _kind(ctx, iid, action):
    return ir.draft(ctx.conn, ctx.project, iid, action)["kind"]


def cmd_memory(ctx, args):
    _who(ctx, "show")
    m = ir.memory(ctx.conn, ctx.project)
    return m, ref_fence.block(  # the user's corrections, for an agent
        "The analyst's memory", ir.memory_text(ctx.conn, ctx.project)
        .rstrip("\n"), "what the user wrote about earlier insights")


def add_to(sub):
    """Add the reaction commands to ``pm insights``'s subparsers."""
    d = cli.add_command(sub, "dismiss", cmd_dismiss,
                        "you: dismiss an insight, with a reason if you like; "
                        "the analyst won't raise it again unless its "
                        "evidence changes")
    d.add_argument("insight", metavar="INSIGHT", help="#N or its key")
    d.add_argument("reason", metavar="REASON", nargs="?", default="",
                   help="why (optional; '-' reads stdin)")
    w = cli.add_command(sub, "wrong", cmd_wrong,
                        "you: mark an insight wrong; what is wrong goes to "
                        "the knowledge base page analyst-corrections, which "
                        "every analyst run reads")
    w.add_argument("insight", metavar="INSIGHT", help="#N or its key")
    w.add_argument("reason", metavar="REASON",
                   help="what is wrong with it ('-' reads stdin)")
    u = cli.add_command(sub, "undo", cmd_undo,
                        "you: show a dismissed or wrong insight again (what "
                        "was done from it stays)")
    u.add_argument("insight", metavar="INSIGHT", help="#N or its key")
    a = cli.add_command(sub, "act", cmd_act,
                        "you or the PM: take an insight's action (file the "
                        "task, add the convention or the roadmap goal, or "
                        "record the setting) and record it")
    a.add_argument("insight", metavar="INSIGHT", help="#N or its key")
    a.add_argument("action", nargs="?", type=int, default=None, metavar="N",
                   help="the action's number, 1 for the first, as pm "
                        "insights show lists them (default: the first not "
                        "taken yet)")
    a.add_argument("--ref", metavar="REF",
                   help="link what exists instead: a task or knowledge base "
                        "slug, a roadmap goal id, a setting")
    a.add_argument("--slug", help="the new task's or entry's slug")
    a.add_argument("--title")
    a.add_argument("--detail", metavar="TEXT",
                   help="the task's detail or the page's body ('-' reads "
                        "stdin)")
    a.add_argument("--priority", choices=st.PRIORITIES)
    a.add_argument("--sprint", metavar="NAME")
    a.add_argument("--label", action="append", default=[], metavar="NAME",
                   help="the task's labels or the page's tags")
    a.add_argument("--dry-run", action="store_true",
                   help="show what it would file, write nothing")
    cli.add_command(sub, "memory", cmd_memory,
                    "what the next analyst run is told about your "
                    "reactions: the corrections page and the dismissed keys")
