#!/usr/bin/env python3
"""Check one board theme against the theme contract (docs/design/themes.md).

Usage:
    scripts/theme_check.py ID [--no-browser] [--no-pages] [--jobs N]
    scripts/theme_check.py --all [--no-browser] [--no-pages] [--jobs N]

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
import concurrent.futures
import os
import pathlib
import subprocess
import sys
import tempfile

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
    # Added after the themes were built (theme-shots-qa): Simple view, its
    # Ask button, the phone row from 320 px with a plugin link, the
    # pickers, and the Knowledge page.
    "test_simple_view.TestSimpleViewInChrome",
    "test_simple_ask.TestAskButtonInChrome",
    "test_simple_ask.TestOneRowWithSimpleViewInChrome",
    "test_board_fixes_s13.TestPickerScrollsInChrome",
    "test_board_fixes_s13.TestPluginLinkPhoneInChrome",
    "test_board_fixes_s13.TestGroupNamesInChrome",
    "test_kb_board.TestKBPageInChrome",
    "test_kb_board.TestKBEmptyInChrome",
)


def run(cmd, env=None):
    print("$ " + " ".join(cmd), flush=True)
    return subprocess.run(cmd, cwd=str(ROOT), env=env).returncode


def browser_checks(tid, pages=True):
    """One theme's Chrome checks, its output captured: (theme, failed steps, log)."""
    env = dict(os.environ, PM_THEME=tid, PM_BROWSER_TESTS="1")
    out, failed = [], []
    # One run_tests call per sweep: given names, run_tests makes them one
    # unit, and a unit is stopped after 15 minutes.
    # A class that fails is rerun once on its own (run_tests prints FLAKY
    # when only the retry passed: on a loaded machine the Chrome checks'
    # waits can run out).
    steps = [(name, [sys.executable, "scripts/run_tests.py", "--retry-failed", "1", name])
             for name in LAYOUT_SWEEPS]
    if pages:
        steps.append(("pages", [sys.executable, "scripts/theme_audit.py", "--theme", tid]))
    for name, cmd in steps:
        with tempfile.TemporaryFile("w+") as f:
            code = subprocess.run(cmd, cwd=str(ROOT), env=env, stdout=f, stderr=subprocess.STDOUT).returncode
            f.seek(0)
            out.append("$ PM_THEME=%s %s\n%s" % (tid, " ".join(cmd[1:]), f.read()))
        if code:
            failed.append("%s: %s" % (tid, name))
    return tid, failed, "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("id", nargs="?", help="theme id (a file in pmtool/static/themes/, or default)")
    ap.add_argument("--all", action="store_true", help="every theme")
    ap.add_argument("--no-browser", action="store_true", help="skip the Chrome layout sweeps")
    ap.add_argument("--no-pages", action="store_true", help="skip the rendered-page audit (scripts/theme_audit.py)")
    ap.add_argument("--jobs", type=int, default=2, help="themes checked at once with --all (default 2)")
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
        # Each theme in its own processes (the sweeps share no state, and
        # one theme's Chrome checks are serial), --jobs themes at a time.
        with concurrent.futures.ThreadPoolExecutor(max(1, args.jobs)) as pool:
            futs = [pool.submit(browser_checks, tid, not args.no_pages) for tid in ids]
            for fut in concurrent.futures.as_completed(futs):
                tid, bad, log = fut.result()
                print(log, flush=True)
                print("theme %s: %s" % (tid, "FAILED (%s)" % ", ".join(bad) if bad else "ok"), flush=True)
                failed += bad
    print("theme check: " + ("FAILED (%s)" % ", ".join(failed) if failed else "ok"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
