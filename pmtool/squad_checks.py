"""What checks a squad's work in place of "the tests pass": its type's
``check`` command, its Done-when checklist at review, and the user's
acceptance before a merge (docs/squad-types.md, "What checks a squad's
work"; docs/spikes/squad-types.md, section 2 and follow-up 3).

**The command** (:func:`plan`): on the four paths that run the project's
``test_cmd`` (``pm test``, ``pm review``, ``pm merge``, with or without
``--into squad/NAME``, and ``pm squad integrate``), the work of a squad
whose type has a ``check`` runs that command instead, the same way
``test_cmd`` runs (``gitops._run_cmd``: the same working directory,
timeout and environment), and the output says which check ran and where
it came from. A type with no ``check`` (``build`` and ``qa`` among them)
runs the project's ``test_cmd`` exactly as before. Work in no squad runs
the project's command.

**Safety.** A check is a shell command pm runs on this computer, written
in a type file that may come from the user's pm home or the repository.
It runs only when the type is built in (pm's own) or the user accepted
that exact file (its digest, :mod:`pmtool.squad_grants`), which is what
:func:`pmtool.squad_type_use.resolve` decides. A squad whose type pm can't
use (not accepted, changed since, broken, unknown) is refused at the
test step with that sentence: pm runs neither its check nor the project's
command in its place. A check that holds text pm masks is refused too:
pm never runs a command it can't show.

**Nothing to run.** A type with no check whose review doesn't list
``tests`` (``design``, ``research``, ``writing``), in a project with no
``test_cmd``: the paths say "nothing was run" and what reviews the work
instead (:func:`nothing_sentence`), never "tests passed". The merge is
not refused for that alone.

**The checklist** (:func:`checklist`): ``pm review`` prints the type's
Done-when items (every type but ``build``) for the lead to answer, with
their evidence, in a comment on the task (spike section 2: "the run's
verdict and a comment"); pm records nothing more and checks no answer.

**The user's acceptance** (:func:`acceptance_problem`): a task of a squad
whose type lists ``user`` in ``review`` is merged only after the user said
to merge that branch as it is now: an answer in Needs you that says to
merge ("Merge it" on "Merge this?", or a merge choice of a ``pm task ask``
question), tied to the branch head and less than
:data:`pmtool.needs_ask.MERGE_ANSWER_MINUTES` old, the same rule that keeps
"Merge this?" from being asked again. Only the user answers (``pm task
answer`` and the board's answer refuse agents). ``pm merge --force`` does
not skip it.

Imported lazily by the commands that use it. Standard library only."""

import contextlib

from pmtool import db

PROJECT, TYPE, NONE = "project", "type", "none"
TESTS = "tests"
# What reviews the work instead of tests, per review kind (spike section 2).
INSTEAD = {
    "checklist": "the type's Done-when checklist, answered at review "
                 "(`pm review` prints it)",
    "agent": "a review by a worker other than the author",
    "user": "the user's acceptance (\"Merge this?\" in Needs you)",
}


def _origin(t):
    if t.get("built_in"):
        return "pm's built-in type"
    return {"user": "your own file", "project": "the repository's file"}.get(
        t.get("origin"), "a file")


def plan(conn, project, squad, repo, test_cmd, what, skip=False):
    """What checks squad ``squad``'s work on path ``what`` (``pm test``,
    ``pm review``, ``pm merge``, ``pm squad integrate``): ``{squad, type,
    origin, built_in, digest, review, delivers, items, user, source, cmd,
    shown, nothing}``.

    ``source``: ``type`` (the type's check runs), ``project`` (the
    project's ``test_cmd``, also when there is none: ``cmd`` None) or
    ``none`` (nothing runs and nothing tests the work: ``nothing`` says
    what reviews it instead). ``cmd``: the command to run, None with
    ``skip`` (``--no-tests``). ``shown``: the output names the check (a
    type's check, or nothing to run); False keeps the output as it was
    before types had checks. ``squad`` None, or a squad that no longer
    exists: the project's command. :class:`pmtool.cli.PMError` when the
    squad's type can't be used, or its check holds masked text."""
    test_cmd = (test_cmd or "").strip() or None
    out = {"squad": None, "type": None, "origin": None, "built_in": None,
           "digest": None, "review": None, "delivers": None, "items": [],
           "user": False, "source": PROJECT,
           "cmd": None if skip else test_cmd, "shown": False,
           "nothing": None, "skipped": bool(skip), "check": None,
           "checklist": False}
    if not squad:
        return out
    from pmtool import squads
    sq = squads.get_squad(conn, project, squad)
    if sq is None:
        return out
    from pmtool import squad_type_use
    _, res = squad_type_use.of_squad(conn, project, sq["name"], repo)
    out["squad"] = sq["name"]
    if not res["usable"]:
        raise _error("%s ran nothing for squad %s: its type can't be used, "
                     "and pm runs neither a check from it nor the project's "
                     "test command in its place: %s"
                     % (what, sq["name"], res["problem"]))
    t = res["type"]
    out.update(type=t["name"], origin=t["origin"], built_in=t["built_in"],
               digest=t["digest"], review=list(t["review"]),
               delivers=t["delivers"], items=list(t["done_items"]),
               user="user" in t["review"],
               checklist=squad_type_use.adds_text(res))
    if t.get("check"):
        from pmtool import text_mask
        if text_mask.MASK in t["check"]:
            raise _error("%s ran nothing for squad %s: the check of its type "
                         "%s holds text pm masks (it looks like a secret), "
                         "and pm never runs a command it can't show you: "
                         "move the secret out of %s and accept the file "
                         "again" % (what, sq["name"], t["name"],
                                    _path(t)))
        out.update(source=TYPE, cmd=None if skip else t["check"],
                   check=t["check"], shown=True)
    elif not test_cmd and TESTS not in t["review"]:
        out.update(source=NONE, cmd=None, shown=True,
                   nothing=nothing_sentence(sq["name"], t, project))
    return out


def _path(t):
    from pmtool import squad_types
    return squad_types._shown_path(t.get("path"))


def _error(text):
    from pmtool import cli
    return cli.PMError(text)


def for_task(ctx, t, what, skip=False, squad=None, repo=None):
    """:func:`plan` for task ``t`` (its squad, or ``squad``)."""
    proj = db.get_project(ctx.conn, ctx.project) or {}
    if repo is None:
        repo = _repo(ctx)
    return plan(ctx.conn, ctx.project, squad or t.get("squad"), repo,
                proj.get("test_cmd"), what, skip)


def _repo(ctx):
    try:
        return ctx.repo_root()
    except Exception:  # noqa: BLE001 - no repository: built-in and user types
        return None


def nothing_sentence(squad, t, project):
    """Why nothing runs for squad ``squad`` of type ``t``, and what reviews
    its work instead."""
    instead = [INSTEAD[k] for k in t["review"] if k in INSTEAD]
    return ("nothing was run: type %s of squad %s names no check and project "
            "%s has no test command, so nothing checked the work here; it "
            "is reviewed by %s instead" % (
                t["name"], squad, project,
                "; ".join(instead) if instead else "nobody"))


# ---------------------------------------------------------------- text

def source_line(p, user=None):
    """``check: ...``: which check ran and where it came from (a type's
    check), or the nothing-was-run sentence; None when the output says
    nothing new (:func:`plan`'s ``shown`` False)."""
    if not p["shown"]:
        return None
    if p["source"] == NONE:
        return "check: " + p["nothing"]
    from pmtool import ref_fence
    cmd = ref_fence.quote(p["check"], 300, user=user, plain="`%s`")
    return ("check: %s, from type %s (%s, %s) of squad %s, %s instead of the "
            "project's test command" % (
                cmd, p["type"], _origin(p), p["digest"], p["squad"],
                "skipped (--no-tests)" if p["skipped"] else "run"))


def verdict_word(p):
    """``check`` for a type's check, ``tests`` for the project's."""
    return "check" if p["source"] == TYPE else "tests"


def none_text(p, no_tests):
    """What the one-line summary says when nothing ran: ``tests skipped``,
    ``check skipped``, ``no test_cmd`` (as before) or ``nothing was run``."""
    if no_tests:
        return "%s skipped" % verdict_word(p)
    if p["source"] == NONE:
        return "nothing was run"
    return "no test_cmd"


def public(p):
    """The ``check`` object of the commands' ``--json`` (only when
    ``shown``): ``{source, squad, type, origin, digest, cmd, ran, nothing}``."""
    return {"source": p["source"], "squad": p["squad"], "type": p["type"],
            "origin": p["origin"], "digest": p["digest"],
            "cmd": p["check"] if p["source"] == TYPE else p["cmd"],
            "ran": p["cmd"] is not None, "nothing": p["nothing"]}


def event_field(p):
    """``{"check": ...}`` for a merge's or an integration's event when the
    output names the check, else ``{}`` (the event as before)."""
    return {"check": public(p)} if p["shown"] else {}


@contextlib.contextmanager
def failing(p):
    """Around a merge that runs ``p``'s command: a failing type check
    refuses the merge as failing tests do, with its output, saying it was
    the type's check."""
    from pmtool import gitops
    try:
        yield
    except gitops.MergeError as e:
        if p["source"] != TYPE or not e.info.get("tests"):
            raise
        text = str(e).replace("tests failed after merging",
                              "the check of squad %s (type %s) failed after "
                              "merging" % (p["squad"], p["type"]), 1)
        text = text.replace("Test output tail:", "Check output tail:", 1)
        raise gitops.MergeError(text, **e.info) from None


# ---------------------------------------------------------------- checklist

def checklist(p, slug):
    """``{type, items, record}`` of the squad's type for ``pm review``
    (None for a task in no squad, or a ``build`` squad)."""
    if not p.get("checklist"):
        return None
    return {"type": p["type"], "items": list(p["items"]),
            "record": "pm comment add %s" % slug}


def checklist_lines(c, slug, p, user=None):
    """The checklist as ``pm review`` prints it: the items fenced for an
    agent reader (a type file's words), then how to record the answers."""
    from pmtool import ref_fence
    body = "\n".join("- " + x for x in c["items"])
    head = ("done when (type %s of squad %s): answer each item yes or no, "
            "with its evidence" % (p["type"], p["squad"]))
    if user is None:
        user = ref_fence.for_user()
    if user:
        lines = [head + ":"] + ["  - " + x for x in c["items"]]
    else:
        lines = [ref_fence.wrap(head, body, "the Done-when items of "
                                "the type's file")]
    tail = ("record your answers in a comment on the task (`pm comment add "
            "%s \"...\"`, one line per item) and sum them up in the run's "
            "verdict (`pm run finish %s --verdict ...`); pm checks no "
            "answer" % (slug, slug))
    if p["user"]:
        tail += (", the user's acceptance does: this type is reviewed by "
                 "the user, so the task is merged only after they say "
                 "\"Merge it\" (move it to review owned by you)")
    lines.append(tail)
    return lines


# ---------------------------------------------------------------- the user

def acceptance_problem(conn, project, t, root, p):
    """Why task ``t`` can't be merged yet for lack of the user's acceptance
    (its squad's type is reviewed by ``user``), or None. The user accepted
    when the task's latest answer in Needs you said to merge this branch,
    at the commit it points at now, less than 24 hours ago."""
    if not p["user"]:
        return None
    from pmtool import gitops, needs_ask as na, usage_mask
    branch = t.get("branch") or "pm/" + t["slug"]
    head = None
    try:
        head = gitops.run_git(root, "rev-parse", "--verify", "--quiet",
                              "refs/heads/%s^{commit}" % branch) or None
    except Exception:  # noqa: BLE001 - no head: nothing was accepted
        head = None
    ans = na.state_of(conn, project, t)["answer"]
    d = (ans or {}).get("data") or {}
    said = bool(ans) and d.get("merge") and d.get("branch") == branch
    why = None
    if said and head and d.get("head") == head:
        if na._minutes(ans["ts"], db.now()) <= na.MERGE_ANSWER_MINUTES:
            return None
        why = ("the user's \"Merge it\" is more than %d hours old"
               % (na.MERGE_ANSWER_MINUTES // 60))
    elif said:
        why = ("the user said to merge %s at commit %s, and it is at %s "
               "now" % (branch, usage_mask.own((d.get("head") or "?")[:7]),
                        usage_mask.own((head or "?")[:7])))
    sentence = ("task %s can't be merged yet: type %s of squad %s is reviewed "
                "by the user (review: user), and %s. Move it to review owned "
                "by you (`pm task move %s review --owner you`): Needs you "
                "asks the user \"Merge this?\", and their \"Merge it\" for "
                "the branch as it is then lets the merge go ahead. Only the "
                "user answers; --force doesn't skip this"
                % (t["slug"], p["type"], p["squad"],
                   why or "the user hasn't said to merge this branch",
                   t["slug"]))
    return sentence
