#!/usr/bin/env python3
"""Check one board theme against the theme contract (docs/design/themes.md).

Usage:
    scripts/theme_check.py ID [--no-browser] [--jobs N]
    scripts/theme_check.py --all [--no-browser] [--jobs N]

Runs, for ``pmtool/static/themes/<ID>.css`` (``default`` is app.css):

1. the file's contract checks (``pmtool.themes.problems``: manifest,
   allowed and required tokens, bounds, bundled fonts);
2. ``scripts/contrast_check.py --theme ID``: every contrast pair, the focus
   ring on each surface and the status colour differences, in both modes;
3. with Chrome (unless ``--no-browser``), the layout sweeps with
   ``PM_THEME=ID PM_BROWSER_TESTS=1``: tests/test_theme_layout.py and the
   header, search-row, tag and phone sweeps in LAYOUT_SWEEPS, each opening
   the board in that theme before the first paint (tests/theme_env.py).

Exits non-zero when any step fails. ``--all`` checks every theme file
(the layout sweeps once, with PM_THEME=all, through test_theme_layout).
Set PM_SHOTS_DIR to keep the sweeps' screenshots. Standard library only.
"""

import argparse
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pmtool import themes  # noqa: E402

# The Chrome checks a theme's fonts, sizes and radii could break: the
# header on one row, 44 px touch targets, the search row's lines, tags that
# ellipsize, the phone layout's bottom bar.
LAYOUT_SWEEPS = (
    "test_theme_layout",
    "test_header_tablet_widths.TestTabletHeaderInChrome",
    "test_board_leftovers_4.TestHeaderOneRowInChrome",
    "test_board_leftovers_4.TestTagsEllipsizeInChrome",
    "test_board_leftovers_4.TestPhoneBottomInChrome",
    "test_board_leftovers_5.TestSearchRowInChrome",
    "test_board_fixes_s12.TestSearchRowLongLabelInChrome",
    "test_leftovers_s13.TestSearchRowEveryFilterInChrome",
)


def run(cmd, env=None):
    print("$ " + " ".join(cmd), flush=True)
    return subprocess.run(cmd, cwd=str(ROOT), env=env).returncode


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("id", nargs="?", help="theme id (a file in pmtool/static/themes/, or default)")
    ap.add_argument("--all", action="store_true", help="every theme")
    ap.add_argument("--no-browser", action="store_true", help="skip the Chrome layout sweeps")
    ap.add_argument("--jobs", type=int, default=2, help="parallel test processes (default 2)")
    args = ap.parse_args(argv)
    known = [themes.DEFAULT_ID] + themes.theme_ids()
    if args.all == bool(args.id):
        ap.error("give a theme id or --all")
    if args.id and args.id not in known:
        ap.error("no theme %r (themes: %s)" % (args.id, ", ".join(known)))
    ids = known if args.all else [args.id]
    failed = []
    for tid in ids:
        if tid != themes.DEFAULT_ID:
            probs = themes.problems(tid)
            for p in probs:
                print("FAIL " + p)
            if probs:
                failed.append("%s: contract" % tid)
    cmd = [sys.executable, "scripts/contrast_check.py"]
    for tid in ids:
        cmd += ["--theme", tid]
    if run(cmd):
        failed.append("contrast")
    if not args.no_browser:
        env = dict(os.environ, PM_THEME="all" if args.all else args.id, PM_BROWSER_TESTS="1")
        sweeps = ["test_theme_layout"] if args.all else list(LAYOUT_SWEEPS)
        if run([sys.executable, "scripts/run_tests.py", "--jobs", str(args.jobs)] + sweeps, env):
            failed.append("layout sweeps")
    print("theme check: " + ("FAILED (%s)" % ", ".join(failed) if failed else "ok"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
