"""``pm kb``: the project's knowledge base (storage and rules:
:mod:`pmtool.kb`; design: ``docs/kb/design.md``).

::

    pm kb add SLUG TITLE [--kind problem|page] [--summary S] [--body B]
                         [--tag T]... [--link TASK]...
    pm kb attempt ENTRY --change C [--rationale R] [--predicted P]
                        [--file PATH]... [--outcome STATUS [--observed O]]
    pm kb outcome ENTRY ATTEMPT STATUS [--observed O] [--correct]
                        [--observed-by TASK[#RUN]]
    pm kb confirm ENTRY ATTEMPT --observed O [--status STATUS]
                        [--observed-by TASK[#RUN]]
    pm kb list [--kind K] [--tag T] [--task SLUG] [--removed]
    pm kb list --claimed [--task SLUG]
    pm kb show ENTRY [--history]
    pm kb search WORDS... [--kind K] [--limit N]
    pm kb edit ENTRY [--title T] [--summary S] [--body B] [--kind K]
                     [--tag T]... [--untag T]...
    pm kb remove ENTRY [--purge]
    pm kb restore ENTRY
    pm kb link ENTRY TASK
    pm kb unlink ENTRY TASK
    pm kb export [ENTRY...] [--history] [--format markdown|import]
                 [--out FILE]
    pm kb import FILE [--dry-run] [--author ROLE]
    pm kb brief [--task SLUG] [--run N] [--max-chars N] [--for ROLE]
    pm kb spike SLUG|--all [--from FILE] [--decision D] [--entry E]
                           [--dry-run] [--force]   (pmtool/kb_spike.py)

The writing commands also take the provenance options ``--author``,
``--task``, ``--run``, ``--model`` and ``--commit`` (defaults from the
worker variables pm sets: ``PM_WORKER_TASK``, ``PM_WORKER_RUN``,
``PM_WORKER_MODEL``). ``--summary``, ``--body``, ``--change``,
``--rationale``, ``--predicted`` and ``--observed`` read a file with
``@PATH`` (``@-``: standard input).

The knowledge base is the built-in plugin ``kb``: when it is off for the
project (``pm plugin disable kb [--this-project]``, ``--no-plugins``)
every ``pm kb`` command says so and exits 2. JSON shapes are in
README_AGENTS.md ("Knowledge base"). Standard library only.
"""

import json
import os
import re
import subprocess
import sys

from pmtool import cli, db, kb, kb_brief, kb_import, kb_review, ref_fence, \
    text_mask

WHAT = "what agents and people working on this project recorded"

OFF = ("the knowledge base is off: %s. Turn it on with `pm plugin enable kb`"
       " in a terminal (or Settings > Plugins on the board); its entries are"
       " kept while it is off")


def _require_on(ctx):
    reason = kb.off_reason(ctx.conn, ctx.project,
                           no_plugins=bool(getattr(ctx.args, "no_plugins",
                                                   False)))
    if reason:
        raise cli.PMError(OFF % reason)


def _read(value, field):
    """``@PATH`` reads a file (``@-``: stdin); anything else is the text."""
    if not isinstance(value, str) or not value.startswith("@") or \
            len(value) == 1:
        return value
    path = value[1:]
    if path == "-":
        return sys.stdin.read()
    try:
        with open(os.path.expanduser(path), encoding="utf-8") as f:
            return f.read()
    except OSError as e:
        raise ValueError("--%s: cannot read %s: %s"
                         % (field, path, e.strerror or e))


def _commit(ctx, value):
    """A commit hash as given, or a ref (``HEAD``, a branch) resolved in
    the repo."""
    if value is None:
        return None
    v = value.strip()
    if re.match(r"^[0-9a-fA-F]{7,40}$", v):
        return v.lower()
    try:
        out = subprocess.run(["git", "rev-parse", "--verify", "--quiet",
                              v + "^{commit}"], cwd=ctx.repo,
                             capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        out = None
    if out is None or out.returncode != 0 or not out.stdout.strip():
        raise ValueError("--commit: %r is not a commit hash or a ref of "
                         "the repo" % (v,))
    return out.stdout.strip()


def _writer(args):
    return text_mask.cli_writer(None if getattr(args, "author", None) == "you"
                                else getattr(args, "author", None))


def _prov(ctx, args, writer):
    # --author pm/lead/qa says the work was checked at review: only who
    # the caller is decides whether it may say so (pmtool/kb_review.py).
    kb_review.check(ctx.conn, ctx.project, getattr(args, "author", None))
    task, run = getattr(args, "prov_task", None), getattr(args, "run", None)
    if getattr(args, "observed_by", None):
        # Who saw it: the outcome comes from that task (and run), which
        # makes it an observation when it isn't the change's own task
        # (kb.outcome_basis, rule 2).
        if task or run:
            raise ValueError("--observed-by names the task (and run) the "
                             "outcome comes from: leave out --task and "
                             "--run")
        who = getattr(args, "author", None) or (
            "you" if writer == text_mask.USER else None)
        if who not in kb.CHECKED_BY:
            raise ValueError("--observed-by is for the PM, a squad lead, QA "
                             "or you (--author pm, lead or qa): an agent's "
                             "own observation comes from its own task and "
                             "run (PM_WORKER_TASK, --task)")
        task, run = kb.observed_by(ctx.conn, ctx.project, args.observed_by)
    return kb.provenance(ctx.conn, ctx.project, writer=writer,
                         author=getattr(args, "author", None),
                         task=task, run=run,
                         model=getattr(args, "model", None),
                         commit=_commit(ctx, getattr(args, "commit", None)))


def _ensure_project(ctx):
    ctx.ensure_project()


# ---------------------------------------------------------------- text

def _counts_text(e):
    return kb.counts_text(e["counts"], e.get("claims"), e["attempts"])


def _rows(entries, extra=None):
    if not entries:
        return []
    w = max(len(e["slug"]) for e in entries)
    lines = []
    for e in entries:
        line = "%-7s  %-*s  %s" % (e["kind"], w, e["slug"],
                                   ref_fence.quote(e["title"], 200))
        if e["tags"]:
            line += "  [%s]" % ", ".join(e["tags"])
        c = _counts_text(e)
        if c:
            line += "  (%s)" % c
        lines.append(line)
        if extra:
            lines.extend(extra(e))
    return lines


def _attempt_text(slug, a):
    o = a["outcome"]
    s = "attempt %d on %s recorded" % (a["seq"], slug)
    if o:
        s += ": %s, %s" % (o["status"], kb.basis_label(o))
        if a["awaiting"]:
            s += ("\nnote: an outcome recorded with its attempt is a claim "
                  "until someone else observes it (pm kb confirm %s %d)%s"
                  % (slug, a["seq"], _observer_note(o)))
    else:
        s += "; record what happened with `pm kb outcome %s %d STATUS " \
             "--observed ...`" % (slug, a["seq"])
    return s


# ---------------------------------------------------------------- commands

def cmd_add(ctx, args):
    _require_on(ctx)
    _ensure_project(ctx)
    writer = _writer(args)
    summary, body = _read(args.summary, "summary"), _read(args.body, "body")
    e = kb.add_entry(ctx.conn, ctx.project, args.slug, args.title,
                     kind=args.kind, summary=summary or "", body=body or "",
                     tags=args.tag, tasks=args.link, writer=writer,
                     prov=_prov(ctx, args, writer))
    text_mask.cli_warn(writer, args.title, summary, body)
    return e, "added %s %s: %s" % (e["kind"], e["slug"],
                                   ref_fence.quote(e["title"], 200))


def cmd_attempt(ctx, args):
    _require_on(ctx)
    ctx.require_project()
    if args.observed is not None and args.outcome is None:
        raise ValueError("--observed goes with --outcome STATUS (or use "
                         "`pm kb outcome` later)")
    writer = _writer(args)
    texts = {f: _read(getattr(args, f), f)
             for f in ("change", "rationale", "predicted", "observed")}
    a = kb.add_attempt(ctx.conn, ctx.project, args.entry, texts["change"],
                       rationale=texts["rationale"] or "",
                       predicted=texts["predicted"] or "", files=args.file,
                       outcome=args.outcome, observed=texts["observed"] or "",
                       writer=writer, prov=_prov(ctx, args, writer),
                       expected_observer=args.observer)
    text_mask.cli_warn(writer, *texts.values())
    return dict(a, entry=db._clean_slug(args.entry)), \
        _attempt_text(db._clean_slug(args.entry), a)


def cmd_outcome(ctx, args):
    _require_on(ctx)
    ctx.require_project()
    writer = _writer(args)
    observed = _read(args.observed, "observed")
    a = kb.record_outcome(ctx.conn, ctx.project, args.entry, args.attempt,
                          args.status, observed=observed or "",
                          correct=args.correct, writer=writer,
                          prov=_prov(ctx, args, writer),
                          expected_observer=args.observer)
    text_mask.cli_warn(writer, observed)
    slug = db._clean_slug(args.entry)
    return dict(a, entry=slug), _outcome_text(slug, a)


def _outcome_text(slug, a):
    o = a["outcome"]
    text = "attempt %d on %s: %s, %s" % (a["seq"], slug, o["status"],
                                         kb.basis_label(o))
    if len(a["outcomes"]) > 1:
        text += " (%s %s; the earlier outcome is kept)" % (
            "confirms" if a["outcomes"][-2]["status"] == o["status"]
            else "corrects", a["outcomes"][-2]["status"])
    if a["awaiting"]:
        text += ("\nnote: this is a claim until someone else observes it: "
                 "QA, the user or a later run confirms or refutes it with "
                 "`pm kb confirm %s %d --observed ...`%s"
                 % (slug, a["seq"], _observer_note(o)))
    return text


def _observer_note(o):
    if o.get(kb.EXPECT_KEY):
        return "; to be observed by: %s" % o[kb.EXPECT_KEY]
    return ("; no observer named (--observer \"QA: <task>\" or \"real use: "
            "<when>\" says who will see it)")


def cmd_confirm(ctx, args):
    _require_on(ctx)
    ctx.require_project()
    writer = _writer(args)
    observed = _read(args.observed, "observed")
    a = kb.confirm(ctx.conn, ctx.project, args.entry, args.attempt,
                   observed or "", status=args.status, writer=writer,
                   prov=_prov(ctx, args, writer))
    slug = db._clean_slug(args.entry)
    if a.get("already_recorded"):
        o = a["outcome"]
        return dict(a, entry=slug), (
            "attempt %d on %s: already recorded, nothing added (its current "
            "outcome is %s, %s, with the same observed text)"
            % (a["seq"], slug, o["status"], kb.basis_label(o)))
    text_mask.cli_warn(writer, observed)
    return dict(a, entry=slug, already_recorded=False), \
        _outcome_text(slug, a)


def _claimed_rows(rows):
    lines = []
    for r in rows:
        bits = ["%s #%d" % (r["entry"], r["attempt"]), r["status"],
                kb.claimer_words(r), r["created"]]
        task = r["attempt_task"] or r["task"]
        if task:
            bits.append("task %s%s" % (task, " run %d" % r["run"]
                                       if r["run"] and task == r["task"]
                                       else ""))
        bits.append("merged %s" % r["merge_sha"][:12] if r["merge_sha"]
                    else "not merged")
        bits.append("to be observed by: %s"
                    % ref_fence.quote(r[kb.EXPECT_KEY], 200)
                    if r[kb.EXPECT_KEY] else "NO OBSERVER NAMED")
        lines.append("  ".join(bits))
    return lines


def cmd_claimed(ctx, args):
    rows = kb.claimed_outcomes(ctx.conn, ctx.project,
                               tasks=[args.task] if args.task else None)
    data = {"project": ctx.project, "claimed": rows}
    if not rows:
        return data, "no claimed outcomes waiting to be observed%s" % (
            " for task %s" % args.task if args.task else "")
    nobody = sum(1 for r in rows if not r[kb.EXPECT_KEY])
    head = ["%d claimed outcome%s not yet observed, oldest first (confirm or "
            "refute: pm kb confirm ENTRY N --observed ... [--status failed]):"
            % (len(rows), "" if len(rows) == 1 else "s")]
    if nobody:
        head.append("%d name%s no observer: nothing is set to check %s, so "
                    "%s until the next surprise." % (
                        nobody, "s" if nobody == 1 else "", "it" if nobody == 1
                        else "them", "it stays a claim" if nobody == 1
                        else "they stay claims"))
    return data, "\n".join(head + _claimed_rows(rows))


def cmd_list(ctx, args):
    _require_on(ctx)
    ctx.require_project()
    if args.claimed:
        if args.kind or args.tag or args.removed:
            raise ValueError("--claimed lists outcomes, not entries: it "
                             "takes --task only")
        return cmd_claimed(ctx, args)
    rows = kb.list_entries(ctx.conn, ctx.project, kind=args.kind,
                           tag=args.tag, task=args.task,
                           removed=args.removed)
    data = {"project": ctx.project, "entries": rows}
    if not rows:
        return data, ("no removed entries" if args.removed else
                      "no knowledge base entries yet (add one with `pm kb "
                      "add SLUG TITLE`)")
    return data, "\n".join(_rows(rows))


def cmd_show(ctx, args):
    _require_on(ctx)
    ctx.require_project()
    e = kb.get_entry(ctx.conn, ctx.project, args.entry,
                     with_history=args.history)
    # An agent's read is logged (quiet: kb_read) for the later evaluation.
    kb_brief.log_read(ctx.conn, ctx.project, e["slug"],
                      text_mask.cli_writer())
    text = kb.entry_markdown(e, history=args.history).rstrip()
    # An agent reads the whole entry inside one reference-data fence.
    return e, ref_fence.block("Knowledge base entry %s" % e["slug"], text,
                              WHAT)


def cmd_brief(ctx, args):
    _require_on(ctx)
    ctx.require_project()
    task = run = None
    if args.task:
        task = cli._get_task(ctx, args.task)["slug"]
    if args.run is not None:
        if task is None:
            raise ValueError("--run needs --task")
        run = kb._seq(args.run)
    elif task is not None:
        from pmtool import runs
        open_runs = [r["run"] for r in runs.list_runs(ctx.conn, ctx.project,
                                                       task)
                     if r["finished"] is None]
        run = open_runs[-1] if open_runs else None
    # pm's own page learns the repository the first time the knowledge
    # base is read from inside it (a project set up from the board alone).
    from pmtool import kb_setup
    kb_setup.record_root(ctx.conn, ctx.project, ctx.repo)
    b = kb_brief.build(ctx.conn, ctx.project, task=task, run=run,
                       role=args.role, max_chars=args.max_chars)
    if b["mode"] == "empty":
        return b, "no knowledge base entries yet (nothing to brief)"
    return b, b["text"].rstrip()


def cmd_search(ctx, args):
    _require_on(ctx)
    ctx.require_project()
    query = " ".join(args.words)
    rows = kb.search(ctx.conn, ctx.project, query, kind=args.kind,
                     limit=args.limit)
    data = {"project": ctx.project, "query": query, "results": rows}
    if not rows:
        return data, "nothing matches %r" % query

    def extra(e):
        out = ["         matched: %s" % ", ".join(e["matched"])]
        if e["snippet"]:
            out.append("         " + ref_fence.quote(e["snippet"], 200))
        return out
    return data, "\n".join(_rows(rows, extra))


def cmd_edit(ctx, args):
    _require_on(ctx)
    ctx.require_project()
    writer = _writer(args)
    summary, body = _read(args.summary, "summary"), _read(args.body, "body")
    e = kb.edit_entry(ctx.conn, ctx.project, args.entry, title=args.title,
                      summary=summary, body=body, kind=args.kind,
                      add_tags=args.tag, remove_tags=args.untag,
                      writer=writer, prov=_prov(ctx, args, writer))
    text_mask.cli_warn(writer, args.title, summary, body)
    if not e["changed"]:
        return e, "nothing changed in %s" % e["slug"]
    return e, "edited %s: %s" % (e["slug"], ", ".join(e["changed"]))


def cmd_remove(ctx, args):
    _require_on(ctx)
    ctx.require_project()
    writer = text_mask.cli_writer()
    prov = _prov(ctx, args, writer)
    if args.purge:
        res = kb.purge_entry(ctx.conn, ctx.project, args.entry,
                             writer=writer, prov=prov)
        return res, "purged %s and its %d attempts for good" % (
            res["entry"], res["attempts"])
    e = kb.remove_entry(ctx.conn, ctx.project, args.entry, writer=writer,
                        prov=prov)
    return e, "removed %s (undo: pm kb restore %s)" % (e["slug"], e["slug"])


def cmd_restore(ctx, args):
    _require_on(ctx)
    ctx.require_project()
    writer = text_mask.cli_writer()
    e = kb.restore_entry(ctx.conn, ctx.project, args.entry, writer=writer,
                         prov=_prov(ctx, args, writer))
    return e, "restored %s" % e["slug"]


def _link(on):
    def cmd(ctx, args):
        _require_on(ctx)
        ctx.require_project()
        writer = _writer(args)
        fn = kb.link_task if on else kb.unlink_task
        res = fn(ctx.conn, ctx.project, args.entry, args.task_slug,
                 writer=writer, prov=_prov(ctx, args, writer))
        if res["linked"]:
            text = "%s %s %s" % ("linked" if on else "unlinked",
                                 res["entry"], res["task"])
        else:
            text = "%s %s linked to %s" % (res["entry"], "already" if on
                                           else "was not", res["task"])
        return res, text
    return cmd


def cmd_export(ctx, args):
    _require_on(ctx)
    ctx.require_project()
    if args.format == "import":
        if args.history:
            raise ValueError("--history goes with the Markdown export; the "
                             "import format has no history")
        left = []
        doc = kb_import.export(ctx.conn, ctx.project, args.entries,
                               left_out=left)
        text = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
        data = {"project": ctx.project, "format": "import", "document": doc,
                "path": None, "left_out": left}
        note = _left_out_note(left)
    else:
        text = kb.export_markdown(ctx.conn, ctx.project, args.entries,
                                  history=args.history)
        data = {"project": ctx.project, "markdown": text, "path": None}
    if args.out:
        path = os.path.abspath(os.path.expanduser(args.out))
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        data["path"] = path
        if args.format == "import" and note:
            return data, "wrote %s; %s" % (path, note)
        return data, "wrote %s" % path
    if args.format == "import":
        if note and not ctx.json:
            print("pm: %s" % note, file=sys.stderr)
        if not ref_fence.for_user():  # still JSON; no bidi passes
            text = json.dumps(doc, indent=2, ensure_ascii=True) + "\n"
        return data, text.rstrip()
    if not text:
        return data, "no knowledge base entries yet"
    return data, ref_fence.block("The knowledge base, as Markdown",
                                 text.rstrip(), WHAT)


def _left_out_note(left):
    """The words for pm's own setup page left out of an import file."""
    if not left:
        return ""
    return ("left out pm's own setup page (%s): its facts are this "
            "project's; the other project gets its own from `pm kb setup`"
            % ", ".join(left))


def _source(ctx, path):
    """The file's name as recorded: relative to the repo when it is in it,
    else its base name (never a home-directory path)."""
    from pmtool import gitops
    try:
        root = gitops.repo_root(ctx.repo)
    except Exception:  # not a repo: fine
        root = None
    real = os.path.realpath(path)
    if root and real.startswith(os.path.realpath(root) + os.sep):
        return os.path.relpath(real, os.path.realpath(root))
    return os.path.basename(path)


def cmd_import(ctx, args):
    _require_on(ctx)
    # --author names who runs the import: pm, lead and qa only for who the
    # caller is, as for every other kb write (pmtool/kb_review.py).
    kb_review.check(ctx.conn, ctx.project, args.author)
    path = os.path.abspath(os.path.expanduser(args.file))
    parsed = kb_import.parse(kb_import.load(path))
    if parsed["project"] and parsed["project"] != ctx.project:
        raise ValueError("%s is for project %s, not %s (run with -p %s, or "
                         "change its \"project\")" % (
                             args.file, parsed["project"], ctx.project,
                             parsed["project"]))
    if not args.dry_run:
        _ensure_project(ctx)
    planned = kb_import.plan(ctx.conn, ctx.project, parsed)
    writer = _writer(args)
    importer = {"writer": writer,
                "author": args.author or ("you" if writer == text_mask.USER
                                          else "agent"),
                "host": kb.detect_host(writer)}
    source = _source(ctx, path)
    if not args.dry_run:
        kb_import.apply(ctx.conn, ctx.project, planned, source, importer)
    data = dict(kb_import.to_json(planned), project=ctx.project,
                file=source, dry_run=bool(args.dry_run))
    return data, kb_import.report(planned, ctx.project, source, args.dry_run)


# ---------------------------------------------------------------- parser

def _prov_opts(p, author=True):
    g = p.add_argument_group("provenance (recorded with the write)")
    if author:
        g.add_argument("--author", choices=kb.CLI_AUTHORS,
                       help="who is writing (default: you at a terminal, "
                            "worker in a worker run, else agent); pm, lead "
                            "and qa only for the session in that role")
    g.add_argument("--task", dest="prov_task", metavar="SLUG",
                   help="the task this came from (default: "
                        "$PM_WORKER_TASK)")
    g.add_argument("--run", metavar="N",
                   help="the task's run number (default: $PM_WORKER_RUN)")
    g.add_argument("--model", metavar="NAME",
                   help="the model that did the work (default: "
                        "$PM_WORKER_MODEL)")
    g.add_argument("--commit", metavar="SHA|REF",
                   help="the commit it refers to (a hash, or a ref such "
                        "as HEAD resolved in the repo)")


def _observer_opt(p):
    p.add_argument("--observer", metavar="TEXT",
                   help="who will observe this claim, and where: \"QA: "
                        "qa-sprint-20\", \"real use: the first real pm home "
                        "migrate --rollback\" (shown with the claim; a claim "
                        "naming nobody stands out in pm kb list --claimed)")


def _observed_by_opt(p):
    p.add_argument("--observed-by", metavar="TASK[#RUN]",
                   help="the task (and run) whose work observed it, such "
                        "as QA's task or a later run that used the change: "
                        "the outcome is recorded as coming from there, "
                        "which makes it an observation (not with --task)")


def register(subparsers):
    p = cli.add_command(subparsers, "kb", None,
                        "the project's knowledge base: recurring problems "
                        "with every attempt and outcome, and wiki pages")
    sub = p.add_subparsers(dest="kb_command", metavar="SUBCOMMAND",
                           required=True)

    a = cli.add_command(sub, "add", cmd_add,
                        "add an entry: a recurring problem or a page")
    a.add_argument("slug", metavar="SLUG")
    a.add_argument("title", metavar="TITLE")
    a.add_argument("--kind", choices=kb.KINDS, default="problem")
    a.add_argument("--summary", metavar="TEXT",
                   help="the diagnosis (problem) or a one-paragraph "
                        "summary (page); @PATH reads a file")
    a.add_argument("--body", metavar="TEXT",
                   help="the page text (or notes); @PATH reads a file")
    a.add_argument("--tag", action="append", default=[], metavar="TAG")
    a.add_argument("--link", action="append", default=[], metavar="TASK",
                   help="link a task of the project (repeatable)")
    _prov_opts(a)

    t = cli.add_command(sub, "attempt", cmd_attempt,
                        "append an attempt (a change and why) to an entry")
    t.add_argument("entry", metavar="ENTRY")
    t.add_argument("--change", required=True, metavar="TEXT",
                   help="what was changed or tried")
    t.add_argument("--rationale", metavar="TEXT", help="why")
    t.add_argument("--predicted", metavar="TEXT",
                   help="what it should do, written before checking")
    t.add_argument("--file", action="append", default=[], metavar="PATH",
                   help="a file it touched (repeatable)")
    t.add_argument("--outcome", choices=kb.STATUSES,
                   help="record the outcome now too")
    t.add_argument("--observed", metavar="TEXT",
                   help="what happened (with --outcome)")
    _observer_opt(t)
    _prov_opts(t)

    o = cli.add_command(sub, "outcome", cmd_outcome,
                        "record what an attempt did (once; --correct adds "
                        "a correction)")
    o.add_argument("entry", metavar="ENTRY")
    o.add_argument("attempt", metavar="ATTEMPT", help="its number")
    o.add_argument("status", metavar="STATUS", choices=kb.STATUSES,
                   help=", ".join(kb.STATUSES))
    o.add_argument("--observed", metavar="TEXT",
                   help="the evidence: what happened")
    o.add_argument("--correct", action="store_true",
                   help="correct the recorded outcome (both are kept)")
    _observed_by_opt(o)
    _observer_opt(o)
    _prov_opts(o)

    cf = cli.add_command(sub, "confirm", cmd_confirm,
                         "record what someone other than the change's "
                         "author saw: confirm a claimed outcome, or refute "
                         "it with --status (the claim is kept)")
    cf.add_argument("entry", metavar="ENTRY")
    cf.add_argument("attempt", metavar="ATTEMPT", help="its number")
    cf.add_argument("--observed", required=True, metavar="TEXT",
                    help="what you saw and where: the test and its result, "
                         "the report; @PATH reads a file")
    cf.add_argument("--status", choices=kb.STATUSES,
                    help="what you saw, when it isn't the claimed status "
                         "(failed, mixed, unknown: a refutation)")
    _observed_by_opt(cf)
    _prov_opts(cf)

    ls = cli.add_command(sub, "list", cmd_list,
                         "list entries, most recently updated first")
    ls.add_argument("--kind", choices=kb.KINDS)
    ls.add_argument("--tag", metavar="TAG")
    ls.add_argument("--task", metavar="SLUG",
                    help="entries linked to this task")
    ls.add_argument("--removed", action="store_true",
                    help="the removed entries instead")
    ls.add_argument("--claimed", action="store_true",
                    help="the claimed outcomes nobody else has observed "
                         "yet, oldest first, with their task and merge "
                         "(with --task: that task's)")

    s = cli.add_command(sub, "show", cmd_show,
                        "an entry with every attempt and outcome")
    s.add_argument("entry", metavar="ENTRY")
    s.add_argument("--history", action="store_true",
                   help="also every add, edit, link and removal, with who "
                        "and when (JSON: before and after)")

    q = cli.add_command(sub, "search", cmd_search,
                        "plain-text search over titles, tags, summaries, "
                        "pages and attempts")
    q.add_argument("words", nargs="+", metavar="WORD")
    q.add_argument("--kind", choices=kb.KINDS)
    q.add_argument("--limit", type=int, default=20)

    e = cli.add_command(sub, "edit", cmd_edit,
                        "change an entry's title, summary, page, kind or "
                        "tags (recorded with before and after)")
    e.add_argument("entry", metavar="ENTRY")
    e.add_argument("--title", metavar="TEXT")
    e.add_argument("--summary", metavar="TEXT")
    e.add_argument("--body", metavar="TEXT")
    e.add_argument("--kind", choices=kb.KINDS)
    e.add_argument("--tag", action="append", default=[], metavar="TAG",
                   help="add a tag (repeatable)")
    e.add_argument("--untag", action="append", default=[], metavar="TAG",
                   help="remove a tag (repeatable)")
    _prov_opts(e)

    r = cli.add_command(sub, "remove", cmd_remove,
                        "remove an entry (you only; undo with restore)")
    r.add_argument("entry", metavar="ENTRY")
    r.add_argument("--purge", action="store_true",
                   help="delete a removed entry and its history for good")
    _prov_opts(r, author=False)

    rs = cli.add_command(sub, "restore", cmd_restore,
                         "bring back a removed entry (you only)")
    rs.add_argument("entry", metavar="ENTRY")
    _prov_opts(rs, author=False)

    for name, on, helptext in (("link", True, "link an entry to a task"),
                               ("unlink", False,
                                "remove an entry's link to a task")):
        lk = cli.add_command(sub, name, _link(on), helptext)
        lk.add_argument("entry", metavar="ENTRY")
        lk.add_argument("task_slug", metavar="TASK")
        _prov_opts(lk)

    b = cli.add_command(sub, "brief", cmd_brief,
                        "the knowledge an agent should start with: whole "
                        "entries chosen for a task, within a size limit")
    b.add_argument("--task", metavar="SLUG",
                   help="the task the brief is for (linked entries first, "
                        "then its labels and words)")
    b.add_argument("--run", metavar="N",
                   help="the task's run (default: its open run), named in "
                        "the instructions")
    b.add_argument("--max-chars", type=int, metavar="N",
                   help="size limit in characters (default %d; everything "
                        "while the whole base fits in %d)"
                        % (kb_brief.DEFAULT_MAX_CHARS,
                           kb_brief.SMALL_BASE_CHARS))
    b.add_argument("--for", dest="role", choices=kb_brief.ROLES,
                   default="worker",
                   help="who reads it: sets the instructions (default "
                        "worker)")

    im = cli.add_command(sub, "import", cmd_import,
                         "add entries, attempts and outcomes from a JSON "
                         "file (idempotent; never changes what is stored)")
    im.add_argument("file", metavar="FILE",
                    help="the import file (format: docs/kb/guide.md)")
    im.add_argument("--dry-run", action="store_true",
                    help="print what would be added and write nothing")
    im.add_argument("--author", choices=kb.CLI_AUTHORS,
                    help="who is running the import (recorded in the "
                         "events; the rows carry the file's claims)")
    from pmtool import kb_spike, kb_setup
    kb_spike.register(sub)
    kb_setup.register(sub)

    x = cli.add_command(sub, "export", cmd_export,
                        "entries as Markdown (all live entries if none "
                        "given)")
    x.add_argument("entries", nargs="*", metavar="ENTRY")
    x.add_argument("--history", action="store_true")
    x.add_argument("--format", choices=("markdown", "import"),
                   default="markdown",
                   help="markdown (to read), or import: the JSON `pm kb "
                        "import` reads, every outcome with who saw it")
    x.add_argument("--out", metavar="FILE", help="write to a file")
