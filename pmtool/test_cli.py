"""``pm test [PATH] [--task SLUG] [--timeout SECONDS] [--only NAME]``: run
``test_cmd`` in a work tree.

Lets a headless worker run the project's tests in its own worktree with
one ``pm`` call (allowed by ``Bash(pm *)``), since Bash runs in the lead's
cwd and ``cd X && ...`` is denied. PATH (default: cwd) must be inside the
project's repository: the main checkout or one of its linked worktrees.

Flaky tests the run reports (``FLAKY: <id> :: <error>`` lines, see
:mod:`pmtool.flaky`) come back as ``flaky: [{test, error}]`` (only when
there are any) and a warning line each; they are not filed in triage
(``pm merge`` does that).

Work of a squad (PATH has a task's branch checked out, or ``squad/NAME``)
whose type has a ``check`` runs that command instead, the same way, and
the output says which check it is and where it came from; a squad whose
type pm can't use is refused (:mod:`pmtool.squad_checks`). ``--task
SLUG`` names the work instead (its squad), for a PATH whose checkout
doesn't say (a detached head); PATH holding another squad's branch is
refused.

``--only NAME`` (repeatable) runs only those tests: the checked names go
to the stored command in ``$PM_TEST_ONLY``, never into its text, and only
for a project that says its command reads it (:mod:`pmtool.test_only`).

The tests are killed after ``--timeout`` seconds, else the project's
test time limit (``pm project set --test-timeout``,
:mod:`pmtool.test_timeout`; 900 by default).

Read-only: no event is logged. Exit code 0 when the tests pass, 1 when
they fail or time out (rc -1), 2 for pm's own errors.
"""

import os

from pmtool import cli, flaky, gitops, ref_fence
from pmtool.gitops import GitError

TAIL_LINES = 40
# After "[pm] test command timed out ...": this run's limit is --timeout,
# or the project's (gitops.TIMEOUT_HINT).
_TIMEOUT_HINT = ("To allow longer, pass --timeout SECONDS, or run: %s"
                 % gitops.TIMEOUT_RAISE_COMMAND)


def _common_dir(root):
    try:
        out = gitops.run_git(root, "rev-parse", "--path-format=absolute",
                             "--git-common-dir")
    except GitError:
        return None
    return os.path.realpath(out) if out else None


def _tail(output, lines=TAIL_LINES):
    rows = output.rstrip("\n").splitlines()
    if len(rows) <= lines:
        return rows
    return ["[... %d earlier lines; --json has the full output]"
            % (len(rows) - lines)] + rows[-lines:]


def _repo(ctx):
    try:
        return ctx.repo_root()
    except Exception:  # noqa: BLE001 - checked below with its own message
        return None


def _squad_of(ctx, path_root):
    """The squad of the work checked out at ``path_root``: the squad of
    the task whose branch it is, or ``squad/NAME``'s; None for anything
    else (the base, a detached head, a task in no squad)."""
    try:
        branch = gitops.run_git(path_root, "rev-parse", "--abbrev-ref",
                                "HEAD")
    except GitError:
        return None
    if branch.startswith("squad/") and len(branch) > len("squad/"):
        return branch[len("squad/"):]
    from pmtool import db
    for t in db.list_tasks(ctx.conn, ctx.project):
        if (t.get("branch") or "pm/" + t["slug"]) == branch:
            return t.get("squad")
    return None


def _task_squad(ctx, slug, path_root, found):
    """The squad of task ``slug`` (``--task``): found from the task, not
    from what PATH has checked out (a detached head, a copy). Refused when
    PATH has another squad's work checked out."""
    t = cli._get_task(ctx, slug)
    squad = t.get("squad")
    if found and found != squad:
        raise ValueError(
            "%s has the work of squad %s checked out, and task %s is %s: "
            "run pm test in the task's own worktree" % (
                path_root, found, t["slug"],
                "in squad %s" % squad if squad else "in no squad"))
    return squad


def cmd_test(ctx, args):
    if args.timeout is not None and args.timeout <= 0:
        raise ValueError("--timeout must be a positive number of seconds")
    from pmtool import test_only
    only = test_only.check(getattr(args, "only", None)) or None
    path = os.path.realpath(os.path.expanduser(args.path or os.getcwd()))
    if not os.path.isdir(path):
        raise ValueError("not a directory: %s" % path)
    path_root = gitops.repo_root(path)
    if path_root is None:  # the one sentence and command (no_repo)
        from pmtool import no_repo
        raise no_repo.error(path)

    # The project's repo: --repo, else the cwd's repo, else PATH's own.
    explicit_repo = getattr(args, "repo", None)
    if explicit_repo is None and gitops.repo_root(os.getcwd()) is None:
        ctx.repo = path
    proj = ctx.require_project()
    # The work's squad (the task whose branch PATH has checked out, or the
    # squad branch): its type's check runs instead of test_cmd
    # (pmtool/squad_checks.py); pm refuses a type it can't use.
    from pmtool import squad_checks
    squad = _squad_of(ctx, path_root)
    if getattr(args, "task", None):
        squad = _task_squad(ctx, args.task, path_root, squad)
    p = squad_checks.plan(ctx.conn, ctx.project, squad, _repo(ctx),
                          proj.get("test_cmd"), "pm test")
    test_cmd = p["cmd"]
    if not test_cmd:
        if p["source"] == squad_checks.NONE:
            raise ValueError(p["nothing"])
        raise ValueError(
            "project %r has no test_cmd (set one with `pm project set "
            "--test-cmd CMD`)" % ctx.project)

    if only:
        if p["source"] != squad_checks.PROJECT:
            raise ValueError(
                "--only passes test names to the project's test command, and "
                "the type of squad %s runs its own check instead, which takes "
                "none: run pm test without --only" % p["squad"])
        if not test_only.enabled(ctx.conn, ctx.project):
            raise ValueError(test_only.refusal(ctx.project))

    ref_root = ctx.repo_root()
    if _common_dir(path_root) != _common_dir(ref_root):
        raise ValueError(
            "%s is not in a work tree of project %r's repository (%s: its "
            "main checkout or one of its worktrees)"
            % (path, ctx.project, gitops.main_worktree(ref_root)))

    from pmtool import test_timeout
    r = gitops._run_cmd(path, test_cmd,
                        timeout=test_timeout.for_ctx(ctx, args.timeout),
                        hint=_TIMEOUT_HINT, only=only)
    rc = r["returncode"]
    data = {
        "project": ctx.project,
        "cwd": path,
        "test_cmd": test_cmd,
        "returncode": rc,
        "seconds": r["seconds"],
        "output": r["output"],
    }
    if only:
        data["only"] = only
    found = flaky.parse(r["output"])
    if found:
        data["flaky"] = found
    ctx.exit_code = 0 if rc == 0 else 1
    verdict = "PASS" if rc == 0 else "FAIL (rc %s)" % rc
    lines = ["$ %s" % test_cmd, "in %s" % path, ""]
    if p["shown"]:  # a type's check: which one, and where it came from
        data["check"] = squad_checks.public(p)
        lines = ["$ %s" % ref_fence.quote(test_cmd, 300, plain="%s"),
                 "in %s" % path, squad_checks.source_line(p), ""]
    if only:  # checked names: letters, digits, '_', '.', '/'
        lines.insert(2, "only: %s (in $%s)" % (" ".join(only),
                                                test_only.ENV))
    tail = _tail(r["output"])
    if tail and not ref_fence.for_user():  # the tests' words: fenced
        tail = [ref_fence.wrap("The output (last %d lines)" % TAIL_LINES,
                               "\n".join(tail), "what the tests printed")]
    lines += tail
    lines += ["", "(%.1fs)" % r["seconds"], verdict]
    lines += flaky.text_lines(found)
    return data, "\n".join(lines)


def register(subparsers):
    p = cli.add_command(
        subparsers, "test", cmd_test,
        "run the project's test_cmd in PATH (a work tree of its repo); "
        "exit 0 pass, 1 fail")
    p.add_argument("path", nargs="?", metavar="PATH",
                   help="directory to run in: the main checkout or a "
                        "worktree of the project's repo (default: cwd)")
    p.add_argument("--task", metavar="SLUG",
                   help="whose work PATH holds: its squad's type decides "
                        "the check, whatever PATH has checked out")
    p.add_argument("--only", action="append", metavar="NAME",
                   help="run only this test module, class, test or file "
                        "(repeatable): passed to the test command in "
                        "$PM_TEST_ONLY, for a project whose command reads "
                        "it (pm prefs set test.only true)")
    p.add_argument("--timeout", type=float, metavar="SECONDS",
                   help="kill the tests after this long (default: the "
                        "project's test time limit, 900 unless pm project "
                        "set --test-timeout changed it)")
