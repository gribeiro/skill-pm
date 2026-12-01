"""Squad integration branches: ``pm merge --into`` and ``pm squad integrate``.

Each squad's lead PM merges its workers' branches into ``squad/<name>``,
checked out in a dedicated integration worktree at
``~/projects/.pm-worktrees/<project>/_squad-<name>`` (the main checkout
stays on the base). The supervisor PM then reviews ``squad/<name>``
against the base and merges it there with ``pm squad integrate NAME``.

Behaviour:

- ``squad/<name>`` is created from the base the first time work is merged
  into it; its worktree is created (or re-created, e.g. after ``pm gc``
  removed it once fully merged) on demand.
- A merge into a squad branch is built and tested in a temporary worktree
  (like ``pm merge``, see :func:`gitops.merge_branch`); the integration
  worktree's ``squad/<name>`` is only fast-forwarded to it once
  ``test_cmd`` passes, so it never points at an untested merge. It marks
  the task done and deletes the worker branch and worktree. It is never
  pushed.
- ``pm squad integrate`` refuses when the squad branch has nothing new or
  would conflict (a merge check, no trial test run); otherwise it builds
  the merge in a temporary worktree, runs ``test_cmd`` once there, and
  only then fast-forwards the base in the main checkout (a failure leaves
  the base untouched); it keeps ``squad/<name>`` for further work, and
  pushes the base only through the usual ``auto_push`` path. The project
  pref ``merge.test_in_checkout`` restores testing in the real checkout.

Registered from :mod:`pmtool.squad_cli` (``pm squad integrate``);
``--into`` is an option of ``pm merge`` in :mod:`pmtool.cli`.
"""

import os

from pmtool import (cli, db, flaky, gitops, merge_train, squad_checks,
                    squads)
from pmtool.cli import PMError

BRANCH_PREFIX = "squad/"


def squad_branch(name):
    return BRANCH_PREFIX + name


def integration_path(project, name):
    """Where squad ``name``'s integration worktree lives."""
    from pmtool import gc  # gc imports cli; keep the import lazy
    return os.path.join(gc.default_root(project), "_squad-" + name)


def _require_squad(ctx, name):
    sq = squads.get_squad(ctx.conn, ctx.project, name)
    if sq is None:
        raise PMError("no squad %r in project %r" % (name, ctx.project))
    return sq


def _output(r):
    return r["tests"]["output"] if r["tests"] else ""


def _tests_brief(tests):
    return ({"returncode": tests["returncode"], "seconds": tests["seconds"]}
            if tests else None)


# ---------------------------------------------------------------- merge --into

def merge_into_squad(ctx, args, t):
    """``pm merge SLUG --into squad/NAME`` (called from ``cli.cmd_merge``)."""
    into = args.into.strip()
    if not into.startswith(BRANCH_PREFIX) or len(into) == len(BRANCH_PREFIX):
        raise PMError("--into must name a squad integration branch "
                      "(squad/NAME), got %r" % into)
    sq = _require_squad(ctx, into[len(BRANCH_PREFIX):])
    target = squad_branch(sq["name"])
    if t.get("squad") and t["squad"] != sq["name"]:
        raise PMError("task %s belongs to squad %s, not %s"
                      % (t["slug"], t["squad"], sq["name"]))
    root = gitops.main_worktree(ctx.repo_root())
    base = cli._base_branch(ctx, root)
    if target == base:
        raise PMError("--into %s is the base branch" % target)
    branch = t["branch"] or "pm/" + t["slug"]
    if not gitops.branch_exists(root, branch):
        raise PMError("branch %r does not exist in %s" % (branch, root))
    # The squad's type's check instead of test_cmd, checked by cmd_merge
    # with the user's acceptance (pmtool/squad_checks.py).
    chk = getattr(args, "squad_check", None) or cli._squad_check(
        ctx, args, t, into)
    test_cmd = chk["cmd"]

    wt = gitops.ensure_worktree(root, target,
                                integration_path(ctx.project, sq["name"]),
                                base)
    from pmtool import test_timeout
    with squad_checks.failing(chk):
        r = gitops.merge_branch(
            root, base, branch, test_cmd=test_cmd, into=target,
            timeout=test_timeout.for_ctx(ctx),
            message="Merge %s into %s: %s" % (branch, target, t["title"]),
            test_in_checkout=merge_train.test_in_checkout(ctx))
    short = r["merge_sha"][:7]
    db.update_task(ctx.conn, ctx.project, t["slug"], status="done",
                   notes="Merged into %s (%s)" % (target, short))
    tests = _tests_brief(r["tests"])
    db.log_event(ctx.conn, ctx.project, "merge", t["id"], {
        "branch": branch, "base": base, "into": target, "squad": sq["name"],
        "integration_worktree": wt["path"], "merge_sha": r["merge_sha"],
        "head_before": r["head_before"], "tests": tests,
        "worktree": r["worktree"], "worktree_removed": r["worktree_removed"],
        "branch_deleted": r["branch_deleted"], "warnings": r["warnings"],
        **squad_checks.event_field(chk)})
    data = {"project": ctx.project, "slug": t["slug"], "branch": branch,
            "base": base, "into": target, "squad": sq["name"],
            "integration_worktree": wt["path"],
            "created_branch": wt["created_branch"],
            "created_worktree": wt["created_worktree"],
            "merge_sha": r["merge_sha"], "tests": tests,
            "worktree_removed": r["worktree_removed"],
            "branch_deleted": r["branch_deleted"],
            "warnings": r["warnings"], "push": None}
    if chk["shown"]:
        data["check"] = squad_checks.public(chk)
    extra = []
    ttext = cli._check_text(args, chk, tests, extra)
    lines = []
    if wt["created_branch"]:
        lines.append("created %s from %s" % (target, base))
    if wt["created_worktree"]:
        lines.append("created integration worktree %s" % wt["path"])
    lines.append("merged %s into %s (%s) in %s, %s; %s done"
                 % (branch, target, short, wt["path"], ttext, t["slug"]))
    lines += extra
    if r["worktree_removed"]:
        lines.append("removed worktree %s" % r["worktree"])
    lines += ["warning: " + w for w in r["warnings"]]
    flaky.report(ctx, args, data, lines, _output(r),
                 "pm merge %s --into %s (%s, %s)"
                 % (t["slug"], target, branch, short), from_task=t["slug"])
    return data, "\n".join(lines)


# ---------------------------------------------------------------- integrate

def cmd_integrate(ctx, args):
    """``pm squad integrate NAME``: review squad/NAME, merge it into base.

    Holds the merge locks of both squad/NAME and the base (taken in
    :func:`merge_train.merge_lock`'s fixed order), so it waits for, or
    excludes, a ``pm merge --into squad/NAME`` and merges into the base."""
    wait, leftover = merge_train.parse_wait(getattr(args, "wait", None))
    if leftover is not None:  # `pm squad integrate --wait NAME`
        if args.squad is not None:
            raise ValueError("--wait must be a number of seconds, got %r"
                             % leftover)
        args.squad = leftover
    if args.squad is None:
        raise PMError("pm squad integrate needs a squad NAME")
    ctx.require_project()
    sq = _require_squad(ctx, args.squad)
    sbranch = squad_branch(sq["name"])
    root = gitops.main_worktree(ctx.repo_root())
    base = cli._base_branch(ctx, root)
    if not gitops.branch_exists(root, sbranch):
        raise PMError("branch %r does not exist in %s (merge work into it "
                      "with `pm merge SLUG --into %s`)"
                      % (sbranch, root, sbranch))
    if not gitops.branch_exists(root, base):
        raise PMError("base branch %r does not exist in %s" % (base, root))
    proj = db.get_project(ctx.conn, ctx.project) or {}
    # The squad's type's check instead of test_cmd; a type pm can't use is
    # refused before anything runs (pmtool/squad_checks.py).
    chk = squad_checks.plan(ctx.conn, ctx.project, sq["name"],
                            ctx.repo_root(), proj.get("test_cmd"),
                            "pm squad integrate", skip=args.no_tests)
    test_cmd = chk["cmd"]
    from pmtool.plugins import boot
    boot.before_merge(ctx, None, args, kind="integrate", branch=sbranch,
                      target=base, squad=sq["name"])

    from pmtool import board_refresh  # before the merge (its docstring)
    with merge_train.merge_lock(ctx.project, [sbranch, base], wait=wait):
        data, lines = _integrate_locked(ctx, args, sq, sbranch, root, base,
                                        proj, chk)
    board_refresh.after_merge(args, data, lines)
    return data, "\n".join(lines)


def _integrate_locked(ctx, args, sq, sbranch, root, base, proj, chk):
    test_cmd = chk["cmd"]
    # Merge check only: the tests run once, on the real merge below
    # (merge_branch tests it aside and only then moves the base).
    rv = gitops.review(root, base, sbranch)
    if rv["commits"] == 0:
        raise PMError("%s has no commits that are not on %s; nothing to "
                      "integrate" % (sbranch, base))
    if not rv["merge"]["clean"]:
        raise PMError(_conflict_message(ctx, root, sq, sbranch, base,
                                        rv["merge"]["conflicts"]))
    from pmtool import test_timeout
    with squad_checks.failing(chk):
        r = gitops.merge_branch(
            root, base, sbranch, test_cmd=test_cmd, keep_branch=True,
            timeout=test_timeout.for_ctx(ctx),
            message="Merge %s into %s" % (sbranch, base),
            test_in_checkout=merge_train.test_in_checkout(ctx),
            regenerate_cmd=merge_train.regenerate_cmd(ctx))
    tests = _tests_brief(r["tests"])
    review = {"commits": rv["commits"], "files": len(rv["files"]),
              "log": rv["log"]}
    push = None
    if proj.get("auto_push") and not args.no_push:
        push = cli._push_base(ctx, root, base, None, r)
    before = _ready_slugs(ctx)
    db.log_event(ctx.conn, ctx.project, "squad_integrate", None, {
        "squad": sq["name"], "branch": sbranch, "base": base,
        "merge_sha": r["merge_sha"], "head_before": r["head_before"],
        "commits": rv["commits"], "files": len(rv["files"]),
        "tests": tests, "push": push, "warnings": r["warnings"],
        **squad_checks.event_field(chk)})
    released, rlines = _released(ctx, before)
    data = {"project": ctx.project, "squad": sq["name"], "branch": sbranch,
            "base": base, "merge_sha": r["merge_sha"],
            "head_before": r["head_before"], "tests": tests,
            "review": review, "branch_kept": True,
            "warnings": r["warnings"], "push": push, "released": released}
    if r["regenerated"]:     # only with the pref merge.regenerate
        data["regenerated"] = r["regenerated"]
    if chk["shown"]:
        data["check"] = squad_checks.public(chk)
    extra = []
    ttext = cli._check_text(args, chk, tests, extra)
    lines = ["integrated %s into %s (%s): %d commit(s), %d file(s), %s; "
             "%s kept" % (sbranch, base, r["merge_sha"][:7], rv["commits"],
                          len(rv["files"]), ttext, sbranch)] + extra
    note = gitops.regenerate_note(r["regenerated"])
    if note:
        lines.append(note)
    if push and push["pushed"]:
        lines.append("pushed %s to %s" % (base, push["remote"]))
    lines += rlines
    lines += ["warning: " + w for w in r["warnings"]]
    flaky.report(ctx, args, data, lines, _output(r),
                 "pm squad integrate %s (%s into %s, %s)"
                 % (sq["name"], sbranch, base, r["merge_sha"][:7]))
    return data, lines


def _conflict_message(ctx, root, sq, sbranch, base, conflicts):
    """Refusal text for an integrate that would conflict: how to resolve
    it in the squad's integration worktree, which is re-created if it is
    gone (``pm gc --squads`` retires it once merged). Nothing else changes:
    not the base, the squad branch, the DB or the event log."""
    head = "merging %s into %s would conflict in: %s" % (
        sbranch, base, ", ".join(conflicts) or "(unknown files)")
    try:
        wt = gitops.ensure_worktree(root, sbranch,
                                    integration_path(ctx.project, sq["name"]),
                                    base)
    except gitops.GitError as e:
        return ("%s; to resolve, check out %s in a worktree (could not "
                "create %s: %s), merge %s into it, fix the conflicts, commit, "
                "and run `pm squad integrate %s` again"
                % (head, sbranch, integration_path(ctx.project, sq["name"]),
                   " ".join(str(e).split()), base, sq["name"]))
    made = (" (created integration worktree %s)" % wt["path"]
            if wt["created_worktree"] else "")
    return ("%s; to resolve, in the integration worktree%s run "
            "`cd %s && git merge %s`, fix the conflicts and commit, then run "
            "`pm squad integrate %s` again"
            % (head, made, wt["path"], base, sq["name"]))


def _ready_slugs(ctx):
    return {t["slug"]: t.get("squad")
            for t in db.ready_tasks(ctx.conn, ctx.project, sprint="*")}


def _released(ctx, before):
    """Tasks that became ready since ``before`` (:func:`_ready_slugs`), by
    squad (:data:`squads.SUPERVISOR` for none or a removed squad), and a
    text line per squad with a resume hint when its lead isn't running."""
    records = {s["name"]: s for s in squads.list_squads(ctx.conn,
                                                        ctx.project)}
    released = {}
    for slug, squad in _ready_slugs(ctx).items():
        if slug not in before:
            key = squad if squad in records else squads.SUPERVISOR
            released.setdefault(key, []).append(slug)
    lines = []
    for name in sorted(released):
        released[name].sort()
        line = "released: %s: %s" % (name, ", ".join(released[name]))
        sq = records.get(name)
        if sq is not None and sq["archived"]:
            line += " (archived: pm squad restore %s)" % name
        elif sq is not None and not squads.lead_running(sq):
            line += " (resume: %s)" % squads.resume_cmd(sq)
        lines.append(line)
    return released, lines


def register(ssub):
    """Add ``integrate`` to the ``pm squad`` subparsers."""
    p = cli.add_command(ssub, "integrate", cmd_integrate,
                        "review a squad's integration branch and merge it "
                        "into the base")
    p.add_argument("squad", metavar="NAME", nargs="?")
    merge_train.add_wait_arg(p)
    flaky.add_no_triage_arg(p)
    p.add_argument("--no-tests", action="store_true",
                   help="skip the project's test command")
    p.add_argument("--no-push", action="store_true",
                   help="don't push the base this time (with auto_push on)")
    p.add_argument("--no-serve", action="store_true",
                   help="don't restart the board server when the merge "
                   "changed its code")
