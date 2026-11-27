#!/usr/bin/env python3
"""Copy the representative Sprint 10 pages screenshots from the test run's
temp folder into docs/qa/shots/sprint-10/pages/ (bug shots are written
there directly).

    python3 scripts/qa/s10_copy_shots.py [SRC_DIR]

SRC_DIR defaults to <tmp>/pm-qa-s10-pages/tests (test_board_pages_s10.py).
"""

import pathlib
import shutil
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
DEST = ROOT / "docs" / "qa" / "shots" / "sprint-10" / "pages"
NAMES = ("settings-board-1440-light", "settings-board-390-dark",
         "settings-qa-on-1440-light", "tx-plain-1440-dark",
         "tx-mixed-grown-1440-light", "tx-plain-live-grown-1440-light",
         "prefs-browser-b-1440", "board-rail-off-1440-light",
         "retest-squad-web-390-dark")


def main():
    src = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else \
        pathlib.Path(tempfile.gettempdir()) / "pm-qa-s10-pages" / "tests"
    DEST.mkdir(parents=True, exist_ok=True)
    missing = []
    for n in NAMES:
        f = src / (n + ".png")
        if f.is_file():
            shutil.copyfile(f, DEST / f.name)
            print("copied", f.name)
        else:
            missing.append(f.name)
    # Bug shot written by s10_refresh_debug.py --sheet.
    bug = src.parent / "auto-refresh-reload-under-sheet-1440-light.png"
    if bug.is_file():
        shutil.copyfile(bug, DEST / bug.name)
        print("copied", bug.name)
    else:
        missing.append(bug.name)
    if missing:
        print("missing:", ", ".join(missing), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
