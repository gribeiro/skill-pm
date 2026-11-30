"""``pm update``: move the install to the newest released version
(:mod:`pmtool.update`, imported only when the command runs;
docs/releasing.md, "Updating an install").

Exit codes: 0 updated, already the newest, a development checkout ahead of
the newest release, or (``--check``, ``--dry-run``) it would update; 1
refused, with one sentence (nothing changed); 2 pm's own errors (a usage
error, an unfinished ``pm home migrate``).
"""

import os
import sys

from pmtool import cli


def cmd_update(ctx, args):
    from pmtool import update
    r = update.run(to=args.to, check=args.check, dry_run=args.dry_run)
    ctx.exit_code = update.exit_code(r)
    if r["state"] != "updated":
        return r, update.text(r)
    # The checkout now holds the new version while this process still runs
    # the old one: print and end here, so nothing of the new version is
    # imported into it (pmtool/update.py's docstring).
    if ctx.json:
        cli._emit_json(r)
    else:
        sys.stdout.write(update.text(r) + "\n")
    sys.stdout.flush()
    sys.stderr.flush()
    ctx.close()
    os._exit(ctx.exit_code)


def register(subparsers):
    p = cli.add_command(subparsers, "update", cmd_update,
                        "move the install (~/.skillpm/app's checkout) to "
                        "the newest released vX.Y.Z tag on origin")
    p.add_argument("--check", action="store_true",
                   help="only say what is installed, the newest release "
                        "and whether pm update would apply it or why not")
    p.add_argument("--dry-run", action="store_true",
                   help="every check, then what it would do; change "
                        "nothing")
    p.add_argument("--to", metavar="vX.Y.Z",
                   help="go to this released version instead of the newest "
                        "(also an older one, from a released commit and "
                        "not past a database migration)")
