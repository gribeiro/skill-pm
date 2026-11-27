#!/usr/bin/env python3
"""Copy the Sprint 14 board QA screenshots worth keeping from a test run's
directory (default <tmp>/pm-qa-s14-board/tests, where
tests/qa/test_board_s14.py writes them) into docs/qa/sprint-14/shots/.

Usage: python3 scripts/qa/s14_board_copy_shots.py [SRC_DIR]
"""

import pathlib
import shutil
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
DEST = ROOT / "docs" / "qa" / "sprint-14" / "shots"

KEEP = (
    # Simple view at every width and theme
    "s14-simple-390-light", "s14-simple-390-dark", "s14-simple-768-light", "s14-simple-1024-dark",
    "s14-simple-1440-light", "s14-simple-1440-dark", "s14-simple-1920-dark",
    "s14-simple-filters-open-390-light", "s14-simple-all-sprints-1440-light", "s14-simple-cmdk-1440-dark",
    "s14-simple-group-label-1440-light", "s14-simple-list-1440-light", "s14-simple-list-grouped-390-dark",
    "s14-simple-filters-1440-light", "s14-simple-commands-1024-dark", "s14-simple-hello-390-light",
    "s14-simple-hello-1440-light",
    # bugs
    "s14-bug-requests-command-simple-1440-light", "s14-bug-display-popover-simple-1440-light",
    "s14-bug-owner-stripe-simple-1440-light", "s14-bug-cmdk-highlight-1440-light",
    # request-planner-mode
    "s14-planner-requests-1440-light", "s14-planner-requests-1024-dark", "s14-planner-ask-list-390-light",
    "s14-planner-ask-box-1440-light", "s14-planner-inbox-1440-light",
    # re-tests and leftovers
    "s14-picker-scrolled-header-1440", "s14-picker-scrolled-sheet-390", "s14-bulk-sprint-menu-1440-light",
    "s14-phone-filters-hello-row-390-light", "s14-search-row-904-every-filter-light",
    "s14-sprint-delete-line-1440-light",
)


def main(argv):
    src = pathlib.Path(argv[0]) if argv else pathlib.Path(tempfile.gettempdir()) / "pm-qa-s14-board" / "tests"
    DEST.mkdir(parents=True, exist_ok=True)
    missing = []
    for name in KEEP:
        f = src / (name + ".png")
        if f.exists():
            shutil.copyfile(str(f), str(DEST / f.name))
        else:
            missing.append(name)
    print("copied %d of %d to %s" % (len(KEEP) - len(missing), len(KEEP), DEST))
    for m in missing:
        print("missing:", m)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
