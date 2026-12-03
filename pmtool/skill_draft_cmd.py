"""``pm skill draft``: a saved job drafted from your words
(:mod:`pmtool.skill_draft`; docs/skill-board.md, "Draft a saved job from
words").

``start``, ``answer``, ``save``, ``cancel``, ``retry`` and ``discard`` are
yours only (:data:`pmtool.pm_gate.USER_ONLY`: "Only you can change saved
jobs."). ``list`` and ``show`` read. ``ask`` and ``propose`` are the
drafting assistant's only: the run started for that draft
(:func:`pmtool.skill_draft.check_caller`). Standard library only.
"""

import json
import sys

from pmtool import cli, ref_fence, skills, text_mask
from pmtool import skill_draft as sd

INPUT_BYTES = 64 * 1024


def _id(text):
    return sd.check_id(text)


def _input(args, what="JSON"):
    try:
        if args.data is not None:
            raw = args.data
        elif args.file == "-":
            raw = sys.stdin.read(INPUT_BYTES + 1)
        else:
            with open(args.file, encoding="utf-8") as f:
                raw = f.read(INPUT_BYTES + 1)
    except (OSError, UnicodeDecodeError):
        raise ValueError("Could not read the %s file." % what) from None
    if len(raw) > INPUT_BYTES:
        raise ValueError("Use at most 64 KiB of JSON.")
    try:
        return json.loads(raw)
    except (ValueError, RecursionError) as e:
        raise ValueError("not valid JSON: %s" % e) from None


def _ctx(ctx):
    return {"hint": ctx.repo}


def fmt_job(job):
    out = ["    title: " + job["title"], "    slug: " + job["slug"]]
    if job["description"]:
        out.append("    description: " + job["description"])
    out += ["    model: %s" % (job["model"] or "(choose one before running)"),
            "    limits: %d minutes, %s" % (
                job["max_minutes"], "no spend limit"
                if job["budget_cents"] is None
                else "spend limit %d cents" % job["budget_cents"]),
            "    commands: " + (", ".join(job["commands"]) or "(none)"),
            "    reads: " + (", ".join(job["read_folders"]) or "(no folders)"),
            "    writes: " + (", ".join(job["write_folders"])
                            or "(no folders)"),
            "    instructions:",
            "      " + job["instructions"].replace("\n", "\n      ")]
    return out


def fmt_view(v):
    out = ["draft #%d (%s): %s" % (v["id"], v["status"], v["label"]),
           "  created %s, updated %s" % (v["created"], v["updated"]),
           "  description: " + v["description"].replace("\n", "\n    ")]
    for a in v["answers"]:
        for x in a["answers"]:
            picked = x["selected"] + (["Other: " + x["other"]]
                                      if x["other"] else [])
            out.append("  you answered %s: %s" % (x["header"],
                                                  "; ".join(picked)))
    if v["questions"]:
        out.append("  waiting on your answer to round %d (pm skill draft "
                   "answer %d --round %d --data JSON):"
                   % (v["questions"]["round"], v["id"],
                      v["questions"]["round"]))
        for i, q in enumerate(v["questions"]["questions"], 1):
            out.append("    %d. %s: %s" % (i, q["header"], q["question"]))
            out += ["       - %s%s" % (o["label"], ": " + o["description"]
                                       if o["description"] else "")
                    for o in q["options"]]
    if v["understood"]:
        out.append("  understood: " + v["understood"])
    if v["job"]:
        out.append("  draft:" if v["status"] == "drafted" else "  saved as:")
        out += fmt_job(v["job"])
    out += ["  assumption: " + a for a in v["assumptions"]]
    if v["failure"]:
        out.append("  failed: %s Your description is kept: pm skill draft "
                   "retry %d tries again." % (v["failure"]["message"],
                                              v["id"]))
    if v["cost_usd"] is not None:
        out.append("  assistant: $%.4f, %d turns" % (v["cost_usd"],
                                                     v["turns"]))
    if v["can_save"]:
        out.append("  next: pm skill draft save %d (or discard %d)"
                   % (v["id"], v["id"]))
    return "\n".join(out)


def _show_text(v):
    if ref_fence.for_user():
        return fmt_view(v)
    # An agent (the drafting assistant, the PM) reads what the user and
    # the drafting assistant wrote inside a reference-data fence.
    return ref_fence.wrap("Draft #%d" % v["id"], fmt_view(v),
                          "the saved job draft as the user and the drafting "
                          "assistant wrote it")


def cmd_start(ctx, args):
    from pmtool import skill_draft_run as run
    ctx.require_project()
    if (args.text is None) == (args.file is None):
        raise ValueError("give the description as TEXT or with --file")
    if args.file is not None:
        try:
            if args.file == "-":
                text = sys.stdin.read(sd.DESCRIPTION_MAX * 4 + 1)
            else:
                with open(args.file, encoding="utf-8") as f:
                    text = f.read(sd.DESCRIPTION_MAX * 4 + 1)
        except (OSError, UnicodeDecodeError):
            raise ValueError("Could not read the description file.") from None
    else:
        text = args.text
    writer = text_mask.cli_writer()
    v = run.start(ctx.conn, ctx.project, text, writer=writer, **_ctx(ctx))
    text_mask.cli_warn(writer, text)
    return {"draft": v}, "started draft #%d: %s" % (v["id"], v["label"])


def cmd_list(ctx, args):
    ctx.require_project()
    rows = [sd.row(v) for v in sd.list_views(ctx.conn, ctx.project)]
    lines = ["#%d  %-9s  %s  %s" % (r["id"], r["status"], r["label"],
                                    ref_fence.quote(" ".join(
                                        r["description"].split())[:72]))
             for r in rows]
    return ({"project": ctx.project, "drafts": rows},
            "\n".join(lines) or "No saved job drafts.")


def cmd_show(ctx, args):
    ctx.require_project()
    did = _id(args.id)
    sd.require(ctx.conn, ctx.project, did)
    if args.wait:
        from pmtool import skill_draft_run as run
        v = run.wait(ctx.conn, ctx.project, did, args.wait)
    else:
        v = sd.view(ctx.conn, ctx.project, did)
    return {"draft": v}, _show_text(v)


def cmd_answer(ctx, args):
    from pmtool import skill_draft_run as run
    ctx.require_project()
    did = _id(args.id)
    sd.require(ctx.conn, ctx.project, did)
    data = _input(args)
    round_ = args.round
    if isinstance(data, dict):
        if round_ is None and isinstance(data.get("round"), int):
            round_ = data["round"]
        data = data.get("answers")
    v = run.answer(ctx.conn, ctx.project, did, data, round_=round_,
                   **_ctx(ctx))
    return {"draft": v}, "answered draft #%d: %s" % (did, v["label"])


def cmd_save(ctx, args):
    ctx.require_project()
    did = _id(args.id)
    sd.require(ctx.conn, ctx.project, did)
    job, writer = None, None
    if args.file is not None:
        from pmtool import skill_cli
        job, writer = skill_cli.read_json(args.file), text_mask.cli_writer()
    try:
        out = sd.save(ctx.conn, ctx.project, did, job=job, writer=writer)
    except skills.Invalid as e:
        if not ctx.json:
            raise
        ctx.exit_code = cli._fail(str(e), False)
        return {"error": str(e), "field": e.field}, ""
    if writer is not None:
        text_mask.cli_warn(writer, *(out["job"][f] for f in skills.TEXT_LIMITS))
    return out, "Saved %s (%s) from draft #%d" % (
        out["job"]["title"], out["job"]["slug"], did)


def cmd_cancel(ctx, args):
    ctx.require_project()
    did = _id(args.id)
    sd.require(ctx.conn, ctx.project, did)
    v = sd.cancel(ctx.conn, ctx.project, did)
    return {"draft": v}, "cancelled draft #%d" % did


def cmd_retry(ctx, args):
    from pmtool import skill_draft_run as run
    ctx.require_project()
    did = _id(args.id)
    sd.require(ctx.conn, ctx.project, did)
    v = run.retry(ctx.conn, ctx.project, did, **_ctx(ctx))
    return {"draft": v}, "draft #%d: %s" % (did, v["label"])


def cmd_discard(ctx, args):
    ctx.require_project()
    did = _id(args.id)
    sd.require(ctx.conn, ctx.project, did)
    out = sd.discard(ctx.conn, ctx.project, did)
    return out, "discarded draft #%d" % did


def cmd_ask(ctx, args):
    ctx.require_project()
    did = _id(args.id)
    sd.require(ctx.conn, ctx.project, did)
    out = sd.record_questions(ctx.conn, ctx.project, did, _input(args))
    return out, ("recorded round %d of questions on draft #%d; end your "
                 "turn now" % (out["round"], did))


def cmd_propose(ctx, args):
    ctx.require_project()
    did = _id(args.id)
    sd.require(ctx.conn, ctx.project, did)
    out = sd.record_draft(ctx.conn, ctx.project, did, _input(args))
    return out, ("recorded the draft of saved job %s on draft #%d; the user "
                 "reviews it now" % (out["slug"], did))


def _json_args(p):
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--file", metavar="PATH",
                   help="JSON file ('-' reads stdin)")
    g.add_argument("--data", metavar="JSON", help="the JSON itself")


def register(commands):
    root = cli.add_command(commands, "draft", None,
                           "Draft a saved job from your words")
    sub = root.add_subparsers(dest="draft_cmd", metavar="COMMAND",
                              required=True)
    s = cli.add_command(sub, "start", cmd_start, "Describe a saved job in "
                        "your words; an assistant asks and drafts it")
    s.add_argument("text", nargs="?", default=None, metavar="TEXT")
    s.add_argument("--file", metavar="PATH",
                   help="read the description from a file ('-': stdin)")
    cli.add_command(sub, "list", cmd_list, "List this project's drafts")
    s = cli.add_command(sub, "show", cmd_show, "Show a draft: its "
                        "questions, its draft or why it failed")
    s.add_argument("id", metavar="ID")
    s.add_argument("--wait", type=float, default=0, metavar="SECONDS",
                   help="first wait up to SECONDS while it is being written")
    s = cli.add_command(sub, "answer", cmd_answer,
                        "Answer a draft's open questions")
    s.add_argument("id", metavar="ID")
    s.add_argument("--round", type=int, metavar="N",
                   help="the round you answer (refused if it changed)")
    _json_args(s)
    s = cli.add_command(sub, "save", cmd_save, "Save a ready draft as a "
                        "saved job")
    s.add_argument("id", metavar="ID")
    s.add_argument("--file", metavar="PATH", help="your edited saved job "
                   "JSON instead of the draft's ('-': stdin)")
    for name, fn, text in (
            ("cancel", cmd_cancel, "Stop the assistant writing a draft"),
            ("retry", cmd_retry, "Try a failed or cancelled draft again"),
            ("discard", cmd_discard, "Throw a draft away")):
        s = cli.add_command(sub, name, fn, text)
        s.add_argument("id", metavar="ID")
    s = cli.add_command(sub, "ask", cmd_ask, "Drafting assistant only: ask "
                        "the user multiple-choice questions")
    s.add_argument("id", metavar="ID")
    _json_args(s)
    s = cli.add_command(sub, "propose", cmd_propose, "Drafting assistant "
                        "only: record the saved job draft")
    s.add_argument("id", metavar="ID")
    _json_args(s)
