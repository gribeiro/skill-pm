"""``pm home status`` and ``pm home migrate``: where pm keeps its data, and
moving it from an older home (``~/.servicepm``, or the oldest,
``~/.claude/pm``) to the SkillPM home, ``~/.skillpm`` (``pmtool.home``,
``pmtool.home_migrate``; docs/storage.md, "Where pm's files live")."""

import os

from pmtool import cli, home, home_migrate as hm
from pmtool.cli import PMError

STATE_TEXT = {
    "override": "set by the environment",
    "old": "an older home, not moved yet: a move to the SkillPM home is "
           "available",
    "migrating": "a migration has started and not finished",
    "migrated": "the SkillPM home; moved here by pm home migrate",
    "home": "the SkillPM home",
    "fresh": "nothing yet; the first pm command creates it here",
}


def _tilde(path):
    h = home.user_home()
    if path and (path == h or path.startswith(h + os.sep)):
        return "~" + path[len(h):]
    return path


def _when(at):
    return (at or "?").replace("T", " ").replace("Z", " UTC")


def _history_text(hist):
    """``~/.claude/pm -> ~/.servicepm (2026-11-28 ...) -> ~/.skillpm (...)``"""
    if not hist:
        return None
    parts = [_tilde(hist[0]["from"])]
    for x in hist:
        parts.append("%s (moved %s)" % (_tilde(x["to"]), _when(x["at"])))
    return " -> ".join(parts)


def status_text(s):
    size = (" (%s)" % hm._human(s["db_bytes"])) if s["db_exists"] else \
        " (not created yet)"
    lines = ["Data: %s (%s)" % (_tilde(s["home"]), STATE_TEXT[s["state"]]),
             "  database: %s%s" % (_tilde(s["db"]), size),
             "  chosen because: %s" % s["why"]]
    hist = _history_text(s.get("history"))
    if hist:
        n = len(s["history"])
        lines.append("  history: %s" % hist)
        lines.append("  %s left as %s, %s refusing writes." % (
            "the older home is" if n == 1 else "the older homes are",
            "it was" if n == 1 else "they were",
            "its database" if n == 1 else "their databases"))
    if s.get("rollback_available") and s["migrated"]:
        lines.append("  to undo the last move: `pm home migrate --rollback` "
                     "(puts the data back in %s; refused once anything new "
                     "is written here)" % _tilde(s["migrated"]["from"] or "?"))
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
        lines.append("Next: stop `pm serve`, squad leads and workers, then "
                     "run `pm home migrate --dry-run` to see the plan and "
                     "`pm home migrate` to move the data to %s."
                     % _tilde(s["dest"]))
    inst = s["install"]
    if inst["app_target"]:
        lines.append("Install: %s -> %s" % (_tilde(inst["app"]),
                                            _tilde(inst["app_target"])))
    if inst.get("hosts_via_old_app"):
        lines.append("Host links still go through the old home's app link "
                     "(%s): run ./install.sh in %s to point them at %s." % (
                         ", ".join(_tilde(p) for p in
                                   inst["hosts_via_old_app"]),
                         _tilde(inst["app_target"] or inst["running_from"]),
                         _tilde(os.path.join(s["new_home"], home.APP_LINK))))
    lines.append("pm runs from: %s" % _tilde(inst["running_from"]))
    last = s.get("last_update")
    if last:
        lines.append("Last update: %s to %s, %s%s." % (
            last.get("from"), last.get("to"), _when(last.get("at")),
            "; database backup %s" % _tilde(last["backup"])
            if last.get("backup") else ""))
    lines += [w if w.lower().startswith("warning") else "Warning: " + w
              for w in s["warnings"]]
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


_KIND = {"json": "rewritten (in JSON)", "path": "rewritten (a path)",
         "text": "left as written (free text)"}


def _mode(path):
    try:
        return " (keeps its mode 0%o)" % (os.stat(path).st_mode & 0o777)
    except OSError:
        return ""


def _plan_text(p):
    """The dry run's plan: what is copied, linked, rewritten and left
    behind, what happens afterwards and how to undo it."""
    old, to = _tilde(p["from"]), _tilde(p["to"])
    lines = ["Plan: move pm's data from %s to %s (dry run: nothing is "
             "changed)." % (old, to),
             "Copied to %s (%s keeps its files as they are):" % (to, old),
             "  database        %s (%s): SQLite's backup API, then checked "
             "(integrity, schema version, rows and a hash per table)"
             % (_tilde(p["from_db"]), hm._human(p["db_bytes"]))]
    for c in p["copy"]:
        extra = _mode(os.path.join(p["from"], c["name"])) \
            if c["kind"] == "secrets" else ""
        lines.append("  %-15s %s%s" % (
            c["name"] + ("/" if c["kind"] in ("folder", "backup") and
                         os.path.isdir(os.path.join(p["from"], c["name"]))
                         else ""), hm._human(c["bytes"]), extra))
    link = p.get("link") or {}
    if link.get("action") == "make":
        lines += ["Linked:", "  %s -> %s (the installed app, as %s)" % (
            _tilde(link["dest"]), _tilde(link["target"]),
            _tilde(link["from"]))]
    elif link.get("action") == "keep":
        lines += ["Linked:", "  %s is already there (-> %s): kept" % (
            _tilde(link["dest"]), _tilde(link.get("dest_target") or "?"))]
    lines.append("Rewritten in the copy only (paths into %s become %s):"
                 % (old, to))
    paths = p.get("paths") or {}
    if paths:
        lines.append("  in the database:")
        for col in sorted(paths):
            c = paths[col]
            lines.append("    %-26s %s" % (col, ", ".join(
                "%d %s" % (c[k], _KIND[k]) for k in ("json", "path", "text")
                if c.get(k))))
    else:
        lines.append("  in the database: none")
    rew = p.get("rewrites") or []
    if rew:
        lines.append("  in %d state file%s: %s%s" % (
            len(rew), "" if len(rew) == 1 else "s", ", ".join(rew[:8]),
            ", and %d more" % (len(rew) - 8) if len(rew) > 8 else ""))
    else:
        lines.append("  in state files: none")
    lines.append("Left in %s, not copied:" % old)
    if p["skip"]:
        for x in p["skip"]:
            lines.append("  %-15s %s" % (x["name"], x["why"]))
    else:
        lines.append("  nothing")
    lines.append("Space: needs about %s, %s free." % (
        hm._human(p["bytes"]), hm._human(p["free"])))
    if p.get("dest_state") == "resume":
        lines.append("This resumes the interrupted migration there.")
    lines += [
        "Afterwards:",
        "  pm uses %s. %s keeps every file, plus moved.json pointing to %s; "
        "its database refuses writes, so nothing can write to both."
        % (_tilde(p["to_db"]), old, to)]
    inst = p.get("install") or {}
    if inst.get("hosts_via_old_app"):
        lines.append("  Host links (%s) keep working through %s; run "
                     "./install.sh afterwards to point them at %s." % (
                         ", ".join(_tilde(x) for x in
                                   inst["hosts_via_old_app"]),
                         _tilde(link.get("from") or os.path.join(
                             p["from"], home.APP_LINK)),
                         _tilde(link.get("dest") or os.path.join(
                             p["to"], home.APP_LINK))))
    lines += [
        "  To undo: `pm home migrate --rollback` (moves what it made in %s "
        "aside into rolled-back-<time>/, lets %s's database take writes "
        "again, removes moved.json; refused once anything new is written "
        "to %s)." % (to, old, _tilde(p["to_db"])),
        "  If it is interrupted, every other pm command refuses until "
        "`pm home migrate` finishes it or `pm home migrate --rollback` "
        "undoes it."]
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
    # It reads (the dry run) or writes both homes: the installed app only.
    from pmtool import install_guard
    install_guard.check(os.path.join(old, home.DB_NAME))
    install_guard.check(os.path.join(dest, home.DB_NAME))
    if args.rollback:
        if args.dry_run:
            # The rollback's own checks, read-only (it makes them again
            # under the migration lock).
            p = hm.rollback_preflight(old, dest)
            lines = ["Would roll back the migration from %s to %s: move "
                     "what it created in %s aside, let the old database "
                     "take writes again and remove the pointer." % (
                         _tilde(old), _tilde(dest), _tilde(dest))]
            if p["problems"]:
                ctx.exit_code = 1
                lines.append("Would refuse:")
                lines += ["  " + x for x in p["problems"]]
            return dict(p, rollback=True, dry_run=True), "\n".join(lines)
        lines = []
        r = hm.rollback(old, dest, out=lines.append)
        lines.append("Rolled back: pm uses %s again." % _tilde(old))
        if os.path.islink(os.path.join(dest, home.APP_LINK)):
            lines.append("%s is kept (the installed app's link; pm ignores "
                         "it while %s holds no data)." % (
                             _tilde(os.path.join(dest, home.APP_LINK)),
                             _tilde(dest)))
        if r["aside"]:
            lines.append("What the migration created is in %s."
                         % _tilde(r["aside"]))
        return r, "\n".join(lines)
    include = not args.no_backups
    if args.dry_run:
        p = hm.preflight(old, dest, include)
        if p.get("moved"):
            # Moved since `pm home status` looked: as for a moved home.
            raise PMError(p["moved"])
        p["install"] = s["install"]
        if p["problems"]:
            ctx.exit_code = 1
        return dict(p, dry_run=True), "\n".join(_plan_text(p))
    lines = []
    r = hm.migrate(old, dest, include, out=lines.append)
    lines.append("Done: pm now uses %s." % _tilde(r["db"]))
    lines.append("The old home %s is left as it was, with moved.json "
                 "pointing here; its database refuses writes. To undo: "
                 "`pm home migrate --rollback`." % _tilde(old))
    if s["install"].get("hosts_via_old_app"):
        lines.append("Host links still go through %s: run ./install.sh in "
                     "your checkout to point them at %s." % (
                         _tilde(os.path.join(old, home.APP_LINK)),
                         _tilde(os.path.join(dest, home.APP_LINK))))
    return r, "\n".join(lines)


def register(subparsers):
    p = cli.add_command(subparsers, "home", None,
                        "where pm keeps its data, and moving it from an "
                        "older home to ~/.skillpm")
    sub = p.add_subparsers(dest="home_command", metavar="COMMAND",
                           required=True)
    cli.add_command(sub, "status", cmd_status,
                    "where the database and pm's files are, why, and "
                    "whether a migration is available or in progress")
    m = cli.add_command(sub, "migrate", cmd_migrate,
                        "move the data from ~/.servicepm (or ~/.claude/pm) "
                        "to ~/.skillpm (or --to PATH); resumes an "
                        "interrupted migration")
    m.add_argument("--dry-run", action="store_true",
                   help="check everything and print the plan; change "
                        "nothing")
    m.add_argument("--to", metavar="PATH",
                   help="the new home (default ~/.skillpm); an empty "
                        "local folder outside any synced folder")
    m.add_argument("--no-backups", action="store_true",
                   help="leave backups/ and the database's secrets backups "
                        "in the old home")
    m.add_argument("--rollback", action="store_true",
                   help="undo an interrupted or finished migration (a "
                        "finished one only before the new database is "
                        "written to)")
