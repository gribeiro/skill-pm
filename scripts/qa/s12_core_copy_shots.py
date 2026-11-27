#!/usr/bin/env python3
"""Copy the screenshots docs/qa/sprint-12/board-core.md names from a run of
tests/qa/test_board_s12.py ($TMPDIR/pm-qa-s12-core-shots) into
docs/qa/shots/sprint-12/core/ (qa-s12-board-core).

    python3 scripts/qa/s12_core_copy_shots.py [SRC]

Only the listed shots (bug evidence and one representative per surface),
named surface-width-theme; a missing one is reported, not fatal.
"""

import pathlib
import shutil
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
DEST = ROOT / "docs" / "qa" / "shots" / "sprint-12" / "core"

# name in the run -> name in the repo
SHOTS = {
    # board-insights
    "insights-1440-light": "insights-1440-light",
    "insights-1024-dark": "insights-1024-dark",
    "insights-390-dark": "insights-390-dark",
    "insights-empty-1440-light": "insights-empty-1440-light",
    "insights-one-sprint-1440-dark": "insights-one-sprint-1440-dark",
    "insights-qa-tooltip-1440-light": "insights-qa-tooltip-1440-light",  # qa-bug-insights-one-plural-wording
    # header-tablet-widths, tablet-header-leftovers
    "tablet-board-641-light-mouse": "header-board-641-light-mouse",
    "tablet-board-1023-dark-touch": "header-board-1023-dark-touch",
    "tablet-settings-768-light-touch": "header-settings-768-light-touch",
    "tablet-filters-open-768-mouse": "header-filters-open-768-light-mouse",
    "search-row-shop-904-light-mouse": "search-row-904-light-mouse",  # qa-bug-search-row-wraps-with-long-label
    "search-row-shop-960-light-touch": "search-row-960-light-touch",  # same bug
    "search-row-shop-768-light-mouse": "search-row-768-light-mouse",
    # requests-count-stops-at-50, carried-over-reopened-duplicates
    "requests-112-1440-dark": "requests-112-1440-dark",
    "carried-strip-1440-light": "carried-strip-1440-light",
    # peek-follow-ups
    "pinned-peek-1440-light": "pinned-peek-1440-light",
    # Sprint 11 bugs re-tested
    "squads-direct-1440-light": "squads-direct-1440-light",
    "header-words-1280-mouse": "header-words-1280-light-mouse",
}


def main(argv):
    src = pathlib.Path(argv[0]) if argv else pathlib.Path(tempfile.gettempdir()) / "pm-qa-s12-core-shots"
    DEST.mkdir(parents=True, exist_ok=True)
    missing = []
    for name, to in SHOTS.items():
        p = src / (name + ".png")
        if not p.exists():
            missing.append(name)
            continue
        shutil.copyfile(p, DEST / (to + ".png"))
        print("copied", to)
    for m in missing:
        print("missing", m)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
