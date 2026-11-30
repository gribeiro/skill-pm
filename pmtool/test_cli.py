"""``pm test [PATH] [--timeout SECONDS]``: run ``test_cmd`` in a work tree.

Lets a headless worker run the project's tests in its own worktree with
one ``pm`` call (allowed by ``Bash(pm *)``), since Bash runs in the lead's
cwd and ``cd X && ...`` is denied. PATH (default: cwd) must be inside the
project's repository: the main checkout or one of its linked worktrees.

Flaky tests the run reports (``FLAKY: <id> :: <error>`` lines, see
:mod:`pmtool.flaky`) come back as ``flaky: [{test, error}]`` (only when
there are any) and a warning line each; they are not filed in triage
(``pm merge`` does that).

Read-only: no event is logged. Exit code 0 when the tests pass, 1 when
they fail or time out (rc -1), 2 for pm's own errors.
"""

import os

from pmtool import cli, flaky, gitops, ref_fence
from pmtool.gitops import GitError

TAIL_LINES = 40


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


def cmd_test(ctx, args):
    if args.timeout is not None and args.timeout <= 0:
        raise ValueError("--timeout must be a positive number of seconds")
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
    test_cmd = (proj.get("test_cmd") or "").strip()
    if not test_cmd:
        raise ValueError(
            "project %r has no test_cmd (set one with `pm project set "
            "--test-cmd CMD`)" % ctx.project)

    ref_root = ctx.repo_root()
    if _common_dir(path_root) != _common_dir(ref_root):
        raise ValueError(
            "%s is not in a work tree of project %r's repository (%s: its "
            "main checkout or one of its worktrees)"
            % (path, ctx.project, gitops.main_worktree(ref_root)))

    r = gitops._run_cmd(path, test_cmd, timeout=args.timeout or 900)
    rc = r["returncode"]
    data = {
        "project": ctx.project,
        "cwd": path,
        "test_cmd": test_cmd,
        "returncode": rc,
        "seconds": r["seconds"],
        "output": r["output"],
    }
    found = flaky.parse(r["output"])
    if found:
        data["flaky"] = found
    ctx.exit_code = 0 if rc == 0 else 1
    verdict = "PASS" if rc == 0 else "FAIL (rc %s)" % rc
    lines = ["$ %s" % test_cmd, "in %s" % path, ""]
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
    p.add_argument("--timeout", type=float, metavar="SECONDS",
                   help="kill the tests after this long (default: 900)")
