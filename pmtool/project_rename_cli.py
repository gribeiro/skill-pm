"""``pm project rename OLD NEW``: change a project's id everywhere (see
:mod:`pmtool.project_rename`)."""

import argparse

from pmtool import cli, project_rename as pr


def _home(path):
    import os
    home = os.path.expanduser("~")
    if path and (path == home or path.startswith(home + os.sep)):
        return "~" + path[len(home):]
    return path


def _tables_text(tables):
    if not tables:
        return "  (no rows)"
    return "\n".join("  %-24s %6d" % (k, v) for k, v in sorted(tables.items()))


def _plan_text(p):
    lines = ["Database (%d rows; %d task ids):" % (
        sum(p["tables"].values()), p["task_ids"]), _tables_text(p["tables"]),
        "  events.data              %6d  (task ids, project names and "
        "moved paths inside event data)" % p["event_data"]]
    if p["db_only"]:
        lines.append("Files: none (--db-only: folders, worktrees and the git "
                     "config stay as they are)")
        return lines
    lines.append("Folders:")
    for f in p["folders"]:
        lines.append("  %s %s -> %s%s" % (
            "move" if f["exists"] else "none", _home(f["from"]),
            _home(f["to"]), "" if f["exists"] else "  (doesn't exist)"))
    for o in p["other_folders"]:
        lines.append("  keep %s  (not a pm folder; left as it is)" % _home(o))
    lines.append("Worktrees (git worktree move; branches keep their names):")
    if not p["repo"]:
        lines.append("  no repository found for this project, so no "
                     "worktrees are moved (run from inside the repo, or "
                     "pass --repo PATH)")
    for w in p["worktrees"]:
        lines.append("  %s %s -> %s%s" % (
            "move" if w["move"] else "keep", _home(w["from"]),
            _home(w["to"]), "" if w["move"] else "  (%s)" % w["reason"]))
    if p["repo"] and not p["worktrees"]:
        lines.append("  none under %s" % _home(p["worktree_root"]["from"]))
    for x in p["worktrees_left"]:
        lines.append("  keep %s  (not a worktree of the repo; left as it is)"
                     % _home(x))
    m = p["mapping"] or {}
    lines.append("Finding the project from the repo:")
    if not m.get("repo"):
        lines.append("  no repository found: inside the repo, run "
                     "`git config %s %s` afterwards"
                     % (cli.PROJECT_CONFIG, p["to"]))
    elif m["action"] == "set":
        lines.append("  git config %s %s in %s (pm inside the repo then "
                     "finds %s, not %s from the folder name)"
                     % (cli.PROJECT_CONFIG, m["value"], _home(m["repo"]),
                        p["to"], m["folder"]))
    elif m["action"] == "unset":
        lines.append("  git config --unset %s in %s (the folder name gives "
                     "%s again)" % (cli.PROJECT_CONFIG, _home(m["repo"]),
                                    p["to"]))
    else:
        lines.append("  nothing to change: %s already finds %s"
                     % (_home(m["repo"]), p["to"]))
    return lines


def _next_text(r):
    m = r.get("mapping") or {}
    lines = ["Next:"]
    if m.get("repo"):
        lines.append("  - pm commands run inside %s find %s by themselves; "
                     "elsewhere pass -p %s" % (_home(m["repo"]), r["to"],
                                               r["to"]))
    else:
        lines.append("  - pass -p %s (or set `git config %s %s` in the "
                     "repo)" % (r["to"], cli.PROJECT_CONFIG, r["to"]))
    lines.append("  - restart squad leads and the PM session so they use "
                 "%s (pm squad start NAME)" % r["to"])
    lines.append("  - an open board switches to %s by itself; restart "
                 "`pm serve` if it runs older code" % r["to"])
    lines.append("  - to undo: pm project rename %s %s (or restore the "
                 "backup)" % (r["to"], r["from"]))
    return lines


def _steps_text(steps):
    lines = []
    for s in steps:
        what = s["what"]
        if s["kind"] == "mapping":
            target = "unset" if s["to"] is None else s["to"]
            lines.append("  %-8s %s: %s" % (s["status"], what, target))
        elif s["to"]:
            lines.append("  %-8s %s -> %s" % (s["status"], _home(s["from"]),
                                             _home(s["to"])))
        else:
            lines.append("  %-8s remove %s" % (s["status"], _home(s["from"])))
        if s.get("error"):
            lines.append("           error: %s" % s["error"])
    return lines


def cmd_project_rename(ctx, args):
    old, new = args.old.strip(), args.new.strip()
    conn = ctx.conn
    if args.dry_run:
        p = pr.plan(conn, old, new, ctx.repo, db_only=args.db_only)
        p["dry_run"] = True
        lines = ["Dry run: renaming project %s to %s would change:"
                 % (old, new)] + _plan_text(p)
        if p["blockers"]:
            lines.append("Refused without --force while:")
            lines += ["  - " + b for b in p["blockers"]]
        lines.append("Nothing was changed. A real run first backs up the "
                     "database to <db dir>/backups/.")
        return p, "\n".join(lines)
    r = pr.rename(conn, old, new, ctx.repo, force=args.force,
                  db_only=args.db_only)
    lines = ["Renamed project %s to %s." % (old, new),
             "Backup of the database: %s" % r["backup"]]
    if r["forced"]:
        lines.append("Forced past: " + "; ".join(r["blockers"]))
    lines += _plan_text(r)
    if r["steps"]:
        lines.append("Files (journal: %s):" % r["journal"])
        lines += _steps_text(r["steps"])
    if not r["ok"]:
        todo = [s for s in r["steps"] if s["status"] != "done"]
        done = [s for s in r["steps"] if s["status"] == "done"]
        lines.append("A file step failed. The database is renamed; these "
                     "steps are not done. To finish, fix the error and "
                     "run:")
        lines += ["  " + s["finish"] for s in todo]
        lines.append("To undo instead: run the commands below, then copy "
                     "the backup over the database (with the board and pm "
                     "stopped):")
        lines += ["  " + s["undo"] for s in reversed(done)]
        lines.append("  cp %s %s" % (r["backup"], pr._db_file(conn)))
        ctx.exit_code = 1
    lines += _next_text(r)
    return r, "\n".join(lines)


def _project_group(sub):
    """The ``pm project`` command's own subcommand list."""
    parser = sub.choices["project"]
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return action
    raise RuntimeError("pm project has no subcommands")


def register(sub):
    p = cli.add_command(_project_group(sub), "rename", cmd_project_rename,
                        "rename a project id everywhere (tasks, events, "
                        "folders, worktrees)")
    p.add_argument("old", metavar="OLD", help="the project's current name")
    p.add_argument("new", metavar="NEW", help="its new name")
    p.add_argument("--dry-run", dest="dry_run", action="store_true",
                   help="print the plan and change nothing")
    p.add_argument("--force", action="store_true",
                   help="rename even while leads, workers, runs, request "
                        "assistants or a merge are active")
    p.add_argument("--db-only", dest="db_only", action="store_true",
                   help="rename in the database only (leave folders, "
                        "worktrees and the git config as they are)")
