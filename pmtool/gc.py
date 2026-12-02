"""``pm gc [--apply]``: clean up worker worktrees after their branches merge.

Workers create worktrees at ``~/projects/.pm-worktrees/<project>/<slug>`` on
branch ``pm/<slug>``. ``gc`` looks at every worktree of the repo under that
root and classifies it:

``active``    its task is ``in_progress`` in the DB (never touched)
``squad``     the integration worktree (``_squad-NAME``, or any worktree on
              ``squad/NAME``) of a squad that still exists (never touched
              unless ``--squads`` is given; once the squad is removed it is
              classified like any other)
``dirty``     uncommitted or untracked changes
``gone``      its branch was deleted, or git reports it prunable
``merged``    its branch (or detached HEAD) is fully merged into the base
``unmerged``  it has commits the base does not

Without ``--apply`` nothing changes. With ``--apply`` only ``merged`` and
``gone`` worktrees are removed (``git worktree remove``, never forced, then
``git worktree prune``), empty parent directories under the root are
deleted (the project directory itself too, when it ends up empty:
``removed_root``), merged ``pm/*`` branches are deleted with
``git branch -d`` and a ``gc`` event is logged.

``--squads`` also considers ``squad`` worktrees: one is removable
(``retire: true``) when its branch has no commits that the base lacks, it is
clean, and no task of the squad is ``in_progress`` or ``review``; otherwise
``reason`` says why it is kept. With ``--apply`` only the worktree goes: the
squad, its tasks and the ``squad/NAME`` branch stay, and the next
``pm merge --into squad/NAME`` re-creates the worktree from the branch.
The project's QA squad (``pm project set --qa``) is permanent: gc never
removes the squad, and keeps its integration worktree (``reason``
``permanent QA squad``) even with ``--squads``.

Images (:mod:`pmtool.images`): files with no row and drafts older than
24 hours are counted (``images: N unused files (SIZE) and M drafts older
than 24 hours would be removed (pm gc --apply)``; ``--json``: ``images:
{orphans, drafts, bytes, removed}``) and removed with ``--apply`` (the
``gc`` event gains the same counts); never an attached image.
Standard library only.
"""

import os

from pmtool import cli, db, gitops
from pmtool.gitops import GitError

REMOVABLE = ("merged", "gone")


def default_root(project):
    return os.path.join(os.path.expanduser("~"), "projects", ".pm-worktrees",
                        project)


def _real(path):
    return os.path.realpath(os.path.expanduser(path))


def _under(path, root):
    """True if ``path`` is strictly inside ``root`` (both real paths)."""
    try:
        return path != root and os.path.commonpath([path, root]) == root
    except ValueError:
        return False


def _active_keys(ctx):
    """Branches and slugs of the project's in_progress tasks."""
    if db.get_project(ctx.conn, ctx.project) is None:
        return set(), set()
    branches, slugs = set(), set()
    for t in db.list_tasks(ctx.conn, ctx.project, status="in_progress"):
        branches.add(t["branch"] or "pm/" + t["slug"])
        slugs.add(t["slug"])
    return branches, slugs


def _squad_names(ctx):
    """Names of the project's existing squads."""
    if db.get_project(ctx.conn, ctx.project) is None:
        return set()
    from pmtool import squads
    return {s["name"] for s in squads.list_squads(ctx.conn, ctx.project)}


def squad_of(wt, squad_names):
    """Name of the existing squad whose integration worktree ``wt`` is."""
    branch = wt["branch"] or ""
    if branch.startswith("squad/") and branch[len("squad/"):] in squad_names:
        return branch[len("squad/"):]
    name = os.path.basename(wt["path"].rstrip(os.sep))
    if name.startswith("_squad-") and name[len("_squad-"):] in squad_names:
        return name[len("_squad-"):]
    return None


def _busy_squads(ctx):
    """Squads with a task in ``in_progress`` or ``review``."""
    if db.get_project(ctx.conn, ctx.project) is None:
        return set()
    busy = set()
    for status in ("in_progress", "review"):
        for t in db.list_tasks(ctx.conn, ctx.project, status=status):
            if t.get("squad"):
                busy.add(t["squad"])
    return busy


def _qa_squad(ctx):
    """The project's QA squad name while QA is on, else None."""
    if db.get_project(ctx.conn, ctx.project) is None:
        return None
    from pmtool import qa
    cfg = qa.settings(ctx.conn, ctx.project)
    return cfg["squad"] if cfg["enabled"] else None


def squad_retire_reasons(repo, base, wt, squad, busy_squads):
    """Why squad integration worktree ``wt`` must stay ([] = removable)."""
    reasons = []
    if squad in busy_squads:
        reasons.append("squad has work in progress")
    if wt["prunable"] or not os.path.isdir(wt["path"]):
        return reasons
    if gitops.worktree_dirty(wt["path"]):
        reasons.append("dirty")
    ref = wt["branch"] or wt["head"]
    if not ref or (wt["branch"] and
                   not gitops.branch_exists(repo, wt["branch"])):
        reasons.append("branch %s missing" % (wt["branch"] or "(detached)"))
        return reasons
    ahead = gitops.branch_commits(repo, base, ref)
    if ahead:
        reasons.append("ahead of %s by %d" % (base, ahead))
    return reasons


def is_squad_worktree(wt, squad_names):
    """True if ``wt`` is the integration worktree of an existing squad."""
    if not squad_names:
        return False
    name = os.path.basename(wt["path"].rstrip(os.sep))
    if name.startswith("_squad-") and name[len("_squad-"):] in squad_names:
        return True
    branch = wt["branch"] or ""
    return (branch.startswith("squad/") and
            branch[len("squad/"):] in squad_names)


def classify(repo, base, wt, active_branches=(), active_slugs=(),
             squad_names=()):
    """State of one worktree entry from :func:`gitops.list_worktrees`."""
    branch = wt["branch"]
    if branch in active_branches or \
            os.path.basename(wt["path"]) in active_slugs:
        return "active"
    if is_squad_worktree(wt, squad_names):
        return "squad"
    if wt["prunable"] or not os.path.isdir(wt["path"]):
        return "gone"
    if gitops.worktree_dirty(wt["path"]):
        return "dirty"
    if branch is None:  # detached: judge the checked-out commit
        if not wt["head"]:
            return "unmerged"
        return ("merged" if gitops.branch_commits(repo, base, wt["head"]) == 0
                else "unmerged")
    if not gitops.branch_exists(repo, branch):
        return "gone"
    return ("merged" if gitops.branch_commits(repo, base, branch) == 0
            else "unmerged")


def _remove_empty_parents(path, root):
    parent = os.path.dirname(path)
    while _under(parent, root):
        try:
            os.rmdir(parent)  # only succeeds when empty
        except OSError:
            break
        parent = os.path.dirname(parent)


def cmd_gc(ctx, args):
    root_dir = _real(args.root or default_root(ctx.project))
    entries = gitops.list_worktrees(ctx.repo_root())
    main_wt = entries[0]["path"] if entries else ctx.repo_root()
    base = cli._base_branch(ctx, main_wt)
    here = _real(ctx.repo)
    active_branches, active_slugs = _active_keys(ctx)
    squad_names = _squad_names(ctx)
    with_squads = bool(getattr(args, "squads", False))
    busy = _busy_squads(ctx) if with_squads else set()
    qa_squad = _qa_squad(ctx) if with_squads else None

    results = []
    for wt in entries[1:]:
        path = _real(wt["path"]) if os.path.exists(wt["path"]) else wt["path"]
        if not _under(path, root_dir):
            continue
        state = classify(main_wt, base, wt, active_branches, active_slugs,
                         squad_names)
        item = {"path": wt["path"], "branch": wt["branch"], "state": state,
                "action": "kept"}
        if state == "squad":
            item["note"] = "squad integration worktree"
            if with_squads:
                sq = squad_of(wt, squad_names)
                reasons = squad_retire_reasons(main_wt, base, wt, sq, busy)
                if sq == qa_squad:
                    reasons.insert(0, "permanent QA squad")
                item["squad"] = sq
                item["retire"] = not reasons
                item["reason"] = "; ".join(reasons) or None
        if os.path.isdir(path) and (here == path or _under(here, path)):
            item["note"] = "current worktree"
        results.append(item)

    def removable(item):
        if item.get("note") == "current worktree":
            return False
        if item.get("retire"):
            return True
        return item["state"] in REMOVABLE and not item.get("note")

    pruned = removed_root = False
    branches_deleted = []
    # Images no row needs (pmtool/images.py): every project's, as the
    # folder is shared. Counted on a dry run; removed with --apply.
    from pmtool import images
    img = images.sweep(ctx.conn, apply=bool(args.apply))
    img["applied"] = bool(args.apply)
    if args.apply:
        for item in results:
            if not removable(item):
                continue
            path = item["path"]
            try:
                if os.path.isdir(path):
                    # A deleted branch leaves HEAD unborn, so git sees every
                    # file as staged; classify() already verified (via the
                    # reflog) that nothing is really uncommitted.
                    gone_branch = bool(item["branch"]) and \
                        not gitops.branch_exists(main_wt, item["branch"])
                    gitops.remove_worktree(main_wt, path, force=gone_branch)
            except GitError as e:
                item["error"] = str(e)
                continue
            item["action"] = "removed"
            _remove_empty_parents(_real(path), root_dir)
        gitops.prune_worktrees(main_wt)
        pruned = True
        try:
            if os.path.isdir(root_dir) and not os.listdir(root_dir):
                os.rmdir(root_dir)
                removed_root = True
        except OSError:
            pass
        for item in results:
            b = item["branch"]
            if (item["action"] != "removed" or not b or
                    not b.startswith("pm/") or
                    not gitops.branch_exists(main_wt, b) or
                    gitops.branch_commits(main_wt, base, b) != 0):
                continue
            try:
                gitops.delete_branch(main_wt, b)
                item["branch_deleted"] = True
                branches_deleted.append(b)
            except GitError as e:
                item["branch_deleted"] = False
                item["error"] = str(e)
        db.log_event(ctx.conn, ctx.project, "gc", None, {
            "root": root_dir,
            "removed": [i["path"] for i in results
                        if i["action"] == "removed"],
            "branches_deleted": branches_deleted,
            "kept": len([i for i in results if i["action"] == "kept"]),
            "squads": with_squads,
            "removed_root": removed_root,
            "images": {k: img[k] for k in ("orphans", "drafts", "bytes",
                                            "removed", "checked")},
        })

    data = {"project": ctx.project, "root": root_dir, "base": base,
            "apply": bool(args.apply), "worktrees": results,
            "squads": with_squads, "pruned": pruned,
            "removed_root": removed_root,
            "images": {k: img[k] for k in ("orphans", "drafts", "bytes",
                                            "removed", "checked")}}
    lines = []
    for i in results:
        extra = ""
        if i.get("note"):
            extra = "  (%s)" % i["note"]
        if i.get("reason"):
            extra += "  kept: %s" % i["reason"]
        elif i.get("retire") and i["action"] != "removed":
            extra += "  removable (branch merged into %s)" % base
        if i.get("branch_deleted"):
            extra += "  (branch deleted)"
        if i.get("error"):
            extra += "  error: %s" % " ".join(i["error"].split())
        lines.append("%-8s %-7s %s  %s%s" % (i["state"], i["action"],
                                             i["branch"] or "(detached)",
                                             i["path"], extra))
    if not results:
        lines.append("no worktrees under %s" % root_dir)
    elif not args.apply and any(removable(i) for i in results):
        lines.append("(dry run; pass --apply to remove merged/gone worktrees)")
    if removed_root:
        lines.append("removed empty directory %s" % root_dir)
    if not with_squads and any(i["state"] == "squad" for i in results):
        lines.append("(squad integration worktrees are kept; pass --squads "
                     "to remove merged ones)")
    if images.sweep_line(img):
        lines.append(images.sweep_line(img))
    return data, "\n".join(lines)


def register(subparsers):
    p = cli.add_command(subparsers, "gc", cmd_gc,
                        "remove worktrees whose branches are merged or gone")
    p.add_argument("--apply", action="store_true",
                   help="really remove merged/gone worktrees (and images "
                        "no question or answer needs)")
    p.add_argument("--squads", action="store_true",
                   help="also remove integration worktrees (_squad-NAME) of "
                        "existing squads whose squad/NAME branch is fully "
                        "merged into the base, that are clean, and whose "
                        "squad has no in_progress/review task; keeps the "
                        "squad, its tasks and the branch (the next "
                        "`pm merge --into squad/NAME` re-creates the "
                        "worktree)")
    p.add_argument("--root", metavar="DIR",
                   help="worktree root (default: "
                        "~/projects/.pm-worktrees/<project>)")
