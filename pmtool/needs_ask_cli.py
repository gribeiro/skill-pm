"""``pm task ask``, ``pm task answer`` and ``pm task answers``: Needs you
as questions (:mod:`pmtool.needs_ask`, docs/needs-you.md).

* ``pm task ask SLUG --data JSON`` (the PM, or a squad's lead about its own
  squad's task): put a question with choices to the user; the task moves
  to them.
* ``pm task answer SLUG`` (the user): shows the question waiting on task
  SLUG; with ``--choice``/``--text`` (or ``--data``) answers it, with
  ``--image PATH`` (repeatable) attaching image files
  (:mod:`pmtool.image_delivery`); ``--undo`` takes the last answer back
  while its reader hasn't read it.
* ``pm task answers`` (the PM): the user's answers it hasn't read, which
  it then has read (``--no-mark``: only show them).
"""

import sys

from pmtool import cli, needs_ask as na  # text_mask: where it is used


def _input(args):
    from pmtool import assistant
    if args.data is not None:
        return assistant.load_input(args.data)
    if args.file is None:
        return None
    if args.file == "-":
        return assistant.load_input(sys.stdin.read())
    with open(args.file, encoding="utf-8") as f:
        return assistant.load_input(f.read())


def _caller(ctx):
    from pmtool import squad_messages as sm
    return sm.caller(ctx.conn, ctx.project)


def cmd_ask(ctx, args):
    ctx.require_project()
    c, slug = _caller(ctx), cli._slug(args.slug)
    if c["as"] == "pm":
        by, squad = na.PM, None
    elif c["as"] == "lead" and c.get("squad"):
        by, squad = na.LEAD, c["squad"]
    elif c["as"] == "you":
        raise na.Refused("`pm task ask` puts a question to you from the PM "
                         "or a squad's lead; to ask the PM something, use "
                         "pm request add \"...\" or Ask the PM on the board")
    else:
        raise na.Refused("`pm task ask` is the PM's and the squad leads', "
                         "and this is %s: a worker reports to its lead "
                         "with pm comment add" % c["who"])
    data = _input(args)
    if data is None:
        raise ValueError(na.ASK_HELP)
    from pmtool import question_images as qi
    out, shots = qi.ask_with(
        ctx.conn, ctx.project, args.image, by, "task_ask",
        lambda: na.ask(ctx.conn, ctx.project, slug, data, by=by,
                       squad=squad),
        lambda o: {"task_id": o["task"]["id"], "event_id": o["ask"],
                   "event": o["ask"]}, hint=ctx.repo)
    out["images"] = shots
    if by == na.LEAD:
        how = ("the answer comes in your squad's thread (pm squad thread "
               "%s --unread)" % squad)
    else:
        how = ("the answer leads pm status, pm next and pm request wait "
               "until you read it with pm task answers")
    return out, ("asked the user about %s%s; it waits on them in Needs "
                 "you. Go on with other work: %s"
                 % (slug, qi.with_words(len(shots)), how))


def _show(item):
    lines = ["%s asks about %s (%s):" % (item["asker"]["label"],
                                          item["task"]["slug"],
                                          item["task"]["title"])]
    for i, q in enumerate(item["questions"], 1):
        lines.append("  %s%s" % ("%d. " % i if len(item["questions"]) > 1
                                 else "", q["question"]))
        n = 0
        for o in q["options"]:
            if o.get("open"):
                continue
            n += 1
            lines.append("    %d  %s: %s" % (n, o["label"],
                                             o["description"]))
        if q.get("other"):
            lines.append("       or your own words with --text")
    if item.get("context"):
        lines.append("  Note: %s" % item["context"])
    lines.append("Answer with pm task answer %s --choice N [--text "
                 "\"...\"]" % item["task"]["slug"] +
                 ("" if len(item["questions"]) == 1 else
                  " for each question in order (repeat --choice), or "
                  "--data '{\"answers\": [...]}'"))
    return "\n".join(lines)


def _pick(q, value):
    """A --choice value (a number or a label) -> the label."""
    opts = [o for o in q["options"] if not o.get("open")]
    if value.isdigit():
        n = int(value)
        if not 1 <= n <= len(opts):
            raise ValueError("--choice %s: pick 1 to %d" % (value, len(opts)))
        return opts[n - 1]["label"]
    for o in q["options"]:
        if o["label"].lower() == value.lower():
            return o["label"]
    raise ValueError("--choice %r is not one of: %s" % (
        value, ", ".join(o["label"] for o in opts)))


def cmd_answer(ctx, args):
    from pmtool import text_mask
    ctx.require_project()
    c, slug = _caller(ctx), cli._slug(args.slug)
    if c["as"] != "you":
        raise na.Refused("`pm task answer` is the user's: an answer in "
                         "Needs you is theirs to give, on the board or in "
                         "a terminal, and this is %s" % c["who"])
    writer = text_mask.cli_writer()
    files_given = list(args.image or ())
    if files_given and args.undo:
        raise ValueError("--image goes with an answer, not with --undo")
    if args.undo:
        out = na.undo(ctx.conn, ctx.project, slug, writer=writer)
        return out, "took back your answer on %s: it waits on you again" \
            % slug
    item = na.find(ctx.conn, ctx.project, "task:" + slug, hint=ctx.repo)
    data = _input(args)
    if data is None and not args.choice and args.text is None:
        if files_given:
            raise ValueError("--image goes with an answer: give --choice "
                             "or --text (or --data) too")
        return {"item": item}, _show(item)
    if data is None:
        qs = item["questions"]
        picks = list(args.choice or [])
        if len(picks) > len(qs):
            raise ValueError("%d --choice for %d question(s)"
                             % (len(picks), len(qs)))
        data = []
        for i, q in enumerate(qs):
            sel = [_pick(q, picks[i])] if i < len(picks) else []
            other = args.text if i == len(qs) - 1 and args.text else ""
            data.append({"selected": sel, "other": other})
    from pmtool import image_delivery
    files = image_delivery.store_user_files(ctx.conn, files_given)
    try:
        out = na.answer(ctx.conn, ctx.project, "task:" + slug, data,
                        writer=writer, confirm=args.confirm, hint=ctx.repo,
                        files=files)
    except na.NeedsConfirm as e:
        image_delivery.discard(files)
        raise ValueError("%s Run it again with --confirm to go ahead."
                         % e.text) from None
    except BaseException:
        image_delivery.discard(files)  # rolled back: no row keeps them
        raise
    text = "answered %s: %s%s. %s" % (
        slug, out["choice"], image_delivery.count(len(files)), out["said"])
    if out.get("reader") == na.LEAD:
        from pmtool import squad_reach
        state = squad_reach.kick(ctx.conn, ctx.project, out["squad"],
                                 repo=ctx.repo)
        out["lead"] = state
        text += squad_reach.kick_text(state, out["squad"])
    if out.get("reader"):
        text += " Until it's read: pm task answer %s --undo" % slug
    return out, text


def cmd_answers(ctx, args):
    ctx.require_project()
    from pmtool import needs_pm
    rows = na.unread_for_pm(ctx.conn, ctx.project)
    who = needs_pm.for_pm(ctx.conn, ctx.project)
    marked = 0
    if rows and who == "pm" and not args.no_mark:
        marked = na.mark_read(ctx.conn, ctx.project, rows)
    if not rows:
        return {"answers": [], "marked": 0}, \
            "no answers from the user waiting on you"
    act = ("Act on each now (pm merge, pm task move ..., a worker with the "
           "user's words)%s." % ("" if marked else "; nothing was marked "
                                 "read: only the PM's own pm task answers "
                                 "does"))
    from pmtool import image_delivery as idl, ref_fence
    if ref_fence.for_user():
        lines = []
        for a in rows:
            lines.append(na.line(a, user=True))
            if a.get("images"):
                lines.append("  images: " + idl.user_paths(a["images"]))
        return {"answers": rows, "marked": marked}, "\n".join(lines + [act])
    # An agent reads the questions (a worker's, a lead's or its own) and
    # the user's answers whole, inside a reference-data fence, with the
    # path of each image the user attached (docs/spikes/needs-you-images.md,
    # section 7).
    pics = any(a.get("images") for a in rows)

    def one(a):
        s = "task %s:\n    question: %s\n    answer: %s" % (
            a["task"], str(a["question"]).replace("\n", "\n    "),
            na.answer_words(a).replace("\n", "\n    "))
        imgs = a.get("images") or []
        if imgs:
            s += "\n    images (%d):\n" % len(imgs) + "\n".join(
                "        " + idl.line(i) for i in imgs)
        return s
    body = "\n".join(one(a) for a in rows)
    return {"answers": rows, "marked": marked}, ref_fence.wrap(
        "The user's answers to %d question%s" % (
            len(rows), "" if len(rows) == 1 else "s"), body,
        idl.FENCE_WHAT if pics else
        "the questions as they were asked and the user's answers, which "
        "say what to do with each task within your rules") + "\n" + (
        idl.SENTENCE + "\n" if pics else "") + act


def register(subparsers):
    tsub = cli.subcommands(subparsers, "task")
    a = cli.add_command(tsub, "ask", cmd_ask,
                        "ask the user a question with choices about a task "
                        "(the PM, or a lead about its squad's task); the "
                        "task moves to them in Needs you")
    a.add_argument("slug")
    src = a.add_mutually_exclusive_group()
    src.add_argument("--data", metavar="JSON",
                     help='{"questions": [{header, question, options: '
                          '[{label, description}], multi_select?}]}, 1 to '
                          '3 questions of 2 to 4 options')
    src.add_argument("--file", metavar="FILE", help="the same JSON from a "
                     "file (- for stdin)")
    a.add_argument("--image", action="append", default=[], metavar="PATH",
                   help="an image to show with the question (PNG, JPEG, "
                        "WebP or GIF; repeat for up to 6): an agent's from "
                        "the project's repository, a worktree or the temp "
                        "folder, never from a pm home")

    w = cli.add_command(tsub, "answer", cmd_answer,
                        "show or answer the question waiting on you about "
                        "a task (the user)")
    w.add_argument("slug")
    w.add_argument("--choice", action="append", metavar="N|LABEL",
                   help="the choice, by number or label (repeat for each "
                        "question)")
    w.add_argument("--text", metavar="TEXT",
                   help="your own words (with a choice that asks for them, "
                        "or instead of one)")
    w.add_argument("--confirm", action="store_true",
                   help="go ahead with a choice that throws work away")
    w.add_argument("--undo", action="store_true",
                   help="take back your last answer while it hasn't been "
                        "read")
    w.add_argument("--image", action="append", metavar="PATH",
                   help="attach an image file to your answer (PNG, JPEG, "
                        "WebP or GIF; repeat for each, at most 6; never a "
                        "file in pm's data home)")
    wsrc = w.add_mutually_exclusive_group()
    wsrc.add_argument("--data", metavar="JSON",
                      help='{"answers": [{"selected": [label], "other": '
                           '"..."}]}, one per question')
    wsrc.add_argument("--file", metavar="FILE", help="the same JSON from a "
                      "file (- for stdin)")

    r = cli.add_command(tsub, "answers", cmd_answers,
                        "the user's answers you haven't read (the PM); "
                        "reading them here marks them read")
    r.add_argument("--no-mark", dest="no_mark", action="store_true",
                   help="show them without marking them read")
