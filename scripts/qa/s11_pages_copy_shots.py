#!/usr/bin/env python3
"""Copy the Sprint 11 pages QA screenshots named in
docs/qa/sprint-11/board-pages.md (the bug shot and one representative set)
from the test run's folder into docs/qa/shots/sprint-11/pages/.

    python3 scripts/qa/s11_pages_copy_shots.py [SRC_DIR]

SRC_DIR defaults to <tmp>/pm-qa-s11-pages/tests (test_board_pages_s11.py).
"""

import pathlib
import shutil
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
DEST = ROOT / "docs" / "qa" / "shots" / "sprint-11" / "pages"
SHOTS = (
    # the bug
    "s11-model-remove-confirm-1440-light",
    # representative set
    "s11-model-form-key-1440-light",
    "s11-milestone-close-confirm-1440-light",
    "s11-model-form-390-dark",
    "s11-header-words-1440-mouse",
    "s11-header-words-1366-mouse",
    "s11-touch-header-1440-dark",
    "s11-inbox-qa-bugs-1440-light",
    "s11-inbox-summary-1440-light",
    "s11-inbox-activity-link-1024-dark",
    "s11-feed-triage-1440-light",
    "s11-requests-planned-waiting-1440-light",
    "s11-requests-replied-1440-light",
    "s11-reload-note-detail-1440-light",
    "s11-reload-note-typed-1440-light",
    "s11-reload-note-ask-1440-light",
    "s11-state-milestone-edit-390-dark",
    "inbox-390-light",
    "settings-milestones-1024-dark",
)


def main(argv):
    src = pathlib.Path(argv[0]) if argv else (
        pathlib.Path(tempfile.gettempdir()) / "pm-qa-s11-pages" / "tests")
    DEST.mkdir(parents=True, exist_ok=True)
    missing = []
    for name in SHOTS:
        f = src / (name + ".png")
        if f.exists():
            shutil.copyfile(str(f), str(DEST / f.name))
        else:
            missing.append(name)
    print("copied %d to %s" % (len(SHOTS) - len(missing), DEST))
    if missing:
        print("missing:", ", ".join(missing))
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
