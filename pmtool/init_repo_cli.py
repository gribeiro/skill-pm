"""``pm project init-repo [--dry-run] [--many-files] [--user-said TEXT]``:
make the project's plain folder a git repository and a first commit, with
the user's consent (:mod:`pmtool.init_repo`; docs/plain-folders.md).

Who may run it: the user, checked as ``pm plugin enable`` is
(``plugin_trust.trust_problem``: no agent marker and a terminal, or
``PM_PLUGIN_TRUST=1`` on a database that isn't the real one). An agent
in a host session (Claude Code, Codex, Antigravity) only when the user
told it to in so many words, quoted with ``--user-said``; the words go
into the first commit's message. An agent pm started (``PM_AGENT``: a
squad lead, a worker run) never. ``--dry-run`` works for anyone and
writes nothing."""

import os

from pmtool import cli

HOW = ("it makes the folder a git repository and commits its files, and "
       "pm never does that unasked")


def _refuse_agent(folder, user_said):
    """PMError unless this caller may make the repository."""
    from pmtool import no_repo, plugin_trust, usage_mask
    usage_mask.own(folder)
    cmd = no_repo.COMMAND
    if os.environ.get(plugin_trust.AGENT_ENV):
        raise cli.PMError(
            "`%s` is the user's decision: %s. %s is set, so an agent pm "
            "started (a squad lead or a worker run) is running this, and "
            "such an agent never makes a repository, even with --user-said. "
            "Ask the PM to ask the user; `%s --dry-run` shows what it "
            "would do and writes nothing" % (cmd, HOW, plugin_trust.AGENT_ENV,
                                             cmd))
    if user_said is not None:
        if not user_said.strip():
            raise ValueError("--user-said must quote what the user told you")
        return
    why = plugin_trust.trust_problem()
    if not why:
        return
    if plugin_trust.agent_problem():
        raise cli.PMError(
            "`%s` is the user's decision: %s (%s). Ask the user whether to "
            "make %s a repository: they run `%s` themselves in a terminal, "
            "or tell you to in so many words, and then you run it with "
            "--user-said \"their words\". `%s --dry-run` shows what it "
            "would do and writes nothing" % (cmd, HOW, why, folder, cmd, cmd))
    raise cli.PMError(
        "`%s` is the user's decision: %s, so only you can do it (%s). Run "
        "`%s` yourself in a terminal; `--dry-run` shows what it would do "
        "and writes nothing" % (cmd, HOW, why, cmd))


def cmd_init_repo(ctx, args):
    from pmtool import init_repo, usage_mask
    folder = os.path.abspath(ctx.repo)
    usage_mask.own(folder)
    if not args.dry_run:
        _refuse_agent(folder, args.user_said)
    why = init_repo.refusal(folder)
    if why:
        raise cli.PMError(why)
    project = ctx.project
    p = init_repo.plan(folder, project, many_files=args.many_files)
    lines = init_repo.plan_text(p, args.dry_run)
    data = {"dry_run": bool(args.dry_run), "plan": p, "made": None}
    if p["refused"]:
        raise cli.PMError(p["refused"])
    if args.dry_run:
        lines.append("Nothing was written. To make it, run `pm project "
                     "init-repo` (the user's command).")
        return data, "\n".join(lines)
    problem = init_repo.identity_problem()
    if problem:
        raise cli.PMError(problem)
    made = init_repo.make(p, user_said=args.user_said)
    data["made"] = made
    lines.append("made: commit %s on %s, %d file(s) in it"
                 % (made["commit"][:12], made["branch"], made["committed"]))
    if made["changed"]:
        lines.append("warning: these files changed while pm worked (pm "
                     "didn't change them; something else did): %s"
                     % ", ".join(made["changed"][:init_repo.SHOW]))
    else:
        lines.append("your files: all %d unchanged (size and time checked "
                     "before and after)" % made["unchanged"])
    lines.append("Next: `pm orient` describes the repository; workers can "
                 "now get their own copies and branches.")
    return data, "\n".join(lines)


def _project_group(sub):
    try:
        return cli.subcommands(sub, "project")
    except KeyError:
        raise RuntimeError("pm project has no subcommands")


def register(sub):
    p = cli.add_command(_project_group(sub), "init-repo", cmd_init_repo,
                        "make this plain folder a git repository with a "
                        "first commit (the user's command; shows what it "
                        "will do first)")
    p.add_argument("--dry-run", dest="dry_run", action="store_true",
                   help="show what it would do and write nothing (anyone "
                        "may run this)")
    p.add_argument("--many-files", dest="many_files", action="store_true",
                   help="go on in a folder of more than %d files"
                        % 10000)
    p.add_argument("--user-said", dest="user_said", metavar="TEXT",
                   help="an agent only: the user's own words telling you "
                        "to make it (they go into the first commit's "
                        "message)")
