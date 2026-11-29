"""``pm insights ask|answer``: a question about an insight and the analyst's
checked answer (:mod:`pmtool.insights_ask`, :mod:`pmtool.insights_ask_run`;
docs/insights-store.md, section 14)::

    pm insights ask INSIGHT TEXT [--wait S]  (you: ask the analyst about an
                                              insight; it answers under it)
    pm insights answer --data JSON|--file F  (the analyst session pm started
                                              for a question: its answer,
                                              checked before it shows)

``INSIGHT`` is its number (``#12``) or its key (the newest finished
run's). The PM reads the questions and answers in ``pm insights show``.
Mounted under ``pm insights`` by :func:`pmtool.insights_store_cmd.add_to`.
Who may run what comes from who the caller is, never from a flag.
"""

import sys

from pmtool import cli, insights_ask as qa, insights_ask_run as qr
from pmtool import insights_store as st, text_mask
from pmtool.insights_store_cmd import plain


def question_lines(q, pad="   "):
    """A question and what became of it, as the CLI prints it."""
    from pmtool.insights_store_cmd import day
    out = ["%sQ#%d, you, %s: %s" % (pad, q["id"], day(q["asked"]),
                                    " ".join(q["text"].split()))]
    if q["state"] == "running":
        out.append(pad + "  the analyst is answering")
    elif q["answer"]:
        out.append("%s  analyst, %s: %s" % (pad, day(q["answer"]["at"]),
                                            plain(q["answer"]["text"])))
    elif q["failure"]:
        f = q["failure"]
        out.append(pad + "  " + (qa.STOPPED % f["reason"].rstrip(".")
                                 if f["kind"] == "stopped" else qa.REFUSED))
    return out


def cmd_ask(ctx, args):
    ctx.require_project()
    c = st.caller(ctx.conn, ctx.project)
    by = qa.check(c, "ask")
    from pmtool import insights_reactions as ir
    iid = ir.resolve(ctx.conn, ctx.project, args.insight)
    writer = text_mask.cli_writer()
    text = sys.stdin.read() if args.text == "-" else args.text
    q = qr.ask(ctx.conn, ctx.project, iid, text, by=by, writer=writer,
               hint=ctx.repo)
    text_mask.cli_warn(writer, text)
    if args.wait and q["state"] == "running":
        q = qr.wait(ctx.conn, ctx.project, q["id"], args.wait)
    ins = st.get_insight(ctx.conn, ctx.project, iid)
    lines = ["asked the analyst about insight #%d (%s): question #%d"
             % (ins["id"], ins["key"], q["id"])]
    lines += question_lines(q, "")
    if q["state"] == "running":
        lines.append("Its answer shows under the insight when pm has checked "
                     "it (pm insights show).")
    left = ins["ask"]["left"] if ins.get("ask") else 0
    lines.append("%d of %d questions left for this insight." % (
        left, qa.MAX_QUESTIONS))
    return {"question": q, "insight": ins}, "\n".join(lines)


def _input(args):
    from pmtool import assistant
    if args.data is not None:
        return assistant.load_input(args.data)
    if args.file == "-":
        return assistant.load_input(sys.stdin.read())
    with open(args.file, encoding="utf-8") as f:
        return assistant.load_input(f.read())


def cmd_answer(ctx, args):
    ctx.require_project()
    c = st.caller(ctx.conn, ctx.project)
    qa.check(c, "answer")
    qid = qa.marked_question()
    if not qid:
        raise st.Refused("%s must name the question this analyst session "
                         "answers: pm sets it when it starts the session"
                         % qa.QUESTION_ENV)
    res = qa.answer(ctx.conn, ctx.project, qid, _input(args),
                    repo=ctx.repo)
    q = res["question"]
    if res["problems"]:
        raise ValueError("the answer to question #%d was not stored: %s. %s"
                         % (qid, "; ".join(res["problems"]),
                            "It was refused twice, so it is not shown: the "
                            "user sees that you could not support it. Stop "
                            "here." if q["state"] == "failed" else
                            "Fix it and send it once more; a second refusal "
                            "means it is not shown"))
    return {"question": q}, "stored your answer to question #%d: it shows " \
        "under the insight now" % qid


def add_to(sub):
    """Add ``ask`` and ``answer`` under ``pm insights``."""
    a = cli.add_command(sub, "ask", cmd_ask,
                        "you: ask the analyst a question about an insight; "
                        "it answers under it from the same evidence, checked "
                        "like the insight (at most %d per insight)"
                        % qa.MAX_QUESTIONS)
    a.add_argument("insight", help="the insight: #12, 12 or its key")
    a.add_argument("text", help="your question ('-' reads stdin)")
    a.add_argument("--wait", type=float, default=0, metavar="SECONDS",
                   help="wait up to SECONDS for the answer")
    n = cli.add_command(sub, "answer", cmd_answer,
                        "the analyst session for a question only: its "
                        "answer, checked before it shows")
    g = n.add_mutually_exclusive_group(required=True)
    g.add_argument("--file", metavar="PATH", help="JSON file ('-' reads "
                                                  "stdin)")
    g.add_argument("--data", metavar="JSON", help="the JSON itself: {text, "
                                                  "receipts}")
