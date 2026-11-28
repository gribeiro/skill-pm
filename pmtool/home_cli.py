"""``pm home status`` and ``pm home migrate``: where pm keeps its data, and
moving it from ``~/.claude/pm`` to the ServicePM home (``pmtool.home``,
``pmtool.home_migrate``; docs/storage.md, "Where pm's files live")."""

import os

from pmtool import cli, home, home_migrate as hm
from pmtool.cli import PMError

STATE_TEXT = {
    "override": "set by the environment",
    "old": "in the old home inside Claude Code's folder; a migration is "
           "available",
    "migrating": "a migration has started and not finished",
    "migrated": "migrated to the ServicePM home",
    "home": "in the ServicePM home",
    "fresh": "nothing yet; the first pm command creates it here",
}


def _tilde(path):
    h = home.user_home()
    if path and (path == h or path.startswith(h + os.sep)):
        return "~" + path[len(h):]
    return path


def status_text(s):
    lines = ["Data: %s (%s)" % (_tilde(s["home"]), STATE_TEXT[s["state"]]),
             "  database: %s%s" % (_tilde(s["db"]), "" if s["db_exists"]
                                   else " (not created yet)"),
             "  chosen because: %s" % s["why"]]
    if s["migrated"]:
        lines.append("  moved from %s at %s" % (_tilde(s["migrated"]["from"]
                                                       or "?"),
                                                s["migrated"]["at"]))
    j = s["journal"]
    if j:
        lines.append("Migration from %s to %s: %s, stopped after step %s "
                     "(started %s)." % (_tilde(j["from"] or "?"),
                                        _tilde(j["to"] or "?"),
                                        j["state"].replace("_", " "),
                                        j["step"] or "(none)", j["started"]))
        lines.append("Every other pm command refuses until you run `pm home "
                     "migrate` (finish it) or `pm home migrate --rollback` "
                     "(undo it).")
    if s["migration_available"]:
        lines.append("Migration available to %s: stop `pm serve`, squad "
                     "leads and workers, then run `pm home migrate "
                     "--dry-run` and `pm home migrate`." % _tilde(s["dest"]))
    inst = s["install"]
    if inst["app_target"]:
        lines.append("Install: %s -> %s" % (_tilde(inst["app"]),
                                            _tilde(inst["app_target"])))
    lines.append("pm runs from: %s" % _tilde(inst["running_from"]))
    lines += [w for w in s["warnings"]]
    return "\n".join(lines)


def cmd_status(ctx, args):
    s = hm.status()
    return s, status_text(s)


def _env_set():
    return [v for v in ("PM_DB", "PM_HOME") if os.environ.get(v)]


def _endpoints(args):
    """``(old, dest)`` for this migration (a resumed one's from its
    journal)."""
    s = hm.status()
    to = os.path.abspath(os.path.expanduser(args.to)) if args.to else None
    j = s["journal"]
    if j:
        if to and to != os.path.abspath(j["to"] or ""):
            raise PMError("a migration to %s is in progress: finish it "
                          "(`pm home migrate`) or roll it back first"
                          % j["to"])
        return j["from"], j["to"], s
    if args.rollback:
        if s["state"] == "migrated":
            return s["migrated"]["from"], s["home"], s
        raise PMError("there is no migration to roll back (data: %s)"
                      % s["home"])
    if s["state"] != "old":
        raise PMError("nothing to migrate: the data is %s (%s)"
                      % (STATE_TEXT[s["state"]], s["home"]))
    return s["old_home"], to or s["new_home"], s


def _plan_text(p):
    lines = ["Would move %s to %s." % (_tilde(p["from"]), _tilde(p["to"])),
             "  database: %s (%s), copied with SQLite's backup API, then "
             "checked" % (_tilde(p["from_db"]), hm._human(p["db_bytes"]))]
    if p["copy"]:
        lines.append("  copy: " + ", ".join(
            "%s (%s)" % (c["name"], hm._human(c["bytes"]))
            for c in p["copy"]))
    for s in p["skip"]:
        lines.append("  leave: %s (%s)" % (s["name"], s["why"]))
    paths = p.get("paths") or {}
    if paths:
        lines.append("  stored paths into the old home:")
        for col in sorted(paths):
            c = paths[col]
            lines.append("    %-28s %s" % (col, ", ".join(
                "%d %s" % (c[k], {"json": "rewritten (in JSON)",
                                  "path": "rewritten (a path)",
                                  "text": "left as written (free text)"}[k])
                for k in ("json", "path", "text") if c.get(k))))
    else:
        lines.append("  stored paths into the old home: none")
    lines.append("  space: needs about %s, %s free" % (
        hm._human(p["bytes"]), hm._human(p["free"])))
    if p.get("dest_state") == "resume":
        lines.append("  resumes the interrupted migration there")
    lines.append("Afterwards the old home keeps its files, plus moved.json "
                 "pointing here; its database refuses writes.")
    for w in p["warnings"]:
        lines.append("Note: " + w)
    if p["problems"]:
        lines.append("Would refuse:")
        lines += ["  " + x for x in p["problems"]]
    else:
        lines.append("Every check passed. Run `pm home migrate%s` to do it."
                     % ("" if p["to"] == home.new_home() else
                        " --to " + _tilde(p["to"])))
    return lines


def cmd_migrate(ctx, args):
    env = _env_set()
    if env:
        raise PMError("%s %s set: pm home migrate moves the default home "
                      "only; unset %s and run it again" % (
                          " and ".join(env), "is" if len(env) == 1 else
                          "are", " and ".join(env)))
    old, dest, s = _endpoints(args)
    if not args.dry_run:  # it writes both homes: the installed app only
        from pmtool import install_guard
        install_guard.check(os.path.join(old, home.DB_NAME))
    if args.rollback:
        if args.dry_run:
            return ({"rollback": True, "from": old, "to": dest},
                    "Would roll back the migration from %s to %s: move what "
                    "it created in %s aside, let the old database take "
                    "writes again and remove the pointer." % (
                        _tilde(old), _tilde(dest), _tilde(dest)))
        lines = []
        r = hm.rollback(old, dest, out=lines.append)
        lines.append("Rolled back: pm uses %s again." % _tilde(old))
        if r["aside"]:
            lines.append("What the migration created is in %s."
                         % _tilde(r["aside"]))
        return r, "\n".join(lines)
    include = not args.no_backups
    if args.dry_run:
        p = hm.preflight(old, dest, include)
        if p["problems"]:
            ctx.exit_code = 1
        return dict(p, dry_run=True), "\n".join(_plan_text(p))
    lines = []
    r = hm.migrate(old, dest, include, out=lines.append)
    lines.append("Done: pm now uses %s." % _tilde(r["db"]))
    lines.append("The old home %s is left as it was, with moved.json "
                 "pointing here; its database refuses writes. To undo: "
                 "`pm home migrate --rollback`." % _tilde(old))
    return r, "\n".join(lines)


def register(subparsers):
    p = cli.add_command(subparsers, "home", None,
                        "where pm keeps its data, and moving it to the "
                        "ServicePM home")
    sub = p.add_subparsers(dest="home_command", metavar="COMMAND",
                           required=True)
    cli.add_command(sub, "status", cmd_status,
                    "where the database and pm's files are, why, and "
                    "whether a migration is available or in progress")
    m = cli.add_command(sub, "migrate", cmd_migrate,
                        "move the data from ~/.claude/pm to ~/.servicepm "
                        "(or --to PATH); resumes an interrupted migration")
    m.add_argument("--dry-run", action="store_true",
                   help="check everything and print the plan; change "
                        "nothing")
    m.add_argument("--to", metavar="PATH",
                   help="the new home (default ~/.servicepm); an empty "
                        "local folder outside any synced folder")
    m.add_argument("--no-backups", action="store_true",
                   help="leave backups/ and the database's secrets backups "
                        "in the old home")
    m.add_argument("--rollback", action="store_true",
                   help="undo an interrupted or finished migration (a "
                        "finished one only before the new database is "
                        "written to)")
