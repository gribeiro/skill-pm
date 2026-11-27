#!/usr/bin/env python3
"""Copy the Sprint 12 pages screenshots worth keeping (the bug shots and one
per new surface) from a test run into docs/qa/shots/sprint-12/pages/,
renamed surface-width-theme.

    python3 scripts/qa/s12_pages_copy_shots.py [SRC_DIR]

SRC_DIR defaults to <tmp>/pm-qa-s12-pages/tests (test_board_pages_s12.py's).
"""

import pathlib
import shutil
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
DEST = ROOT / "docs" / "qa" / "shots" / "sprint-12" / "pages"

# source name (without .png) -> committed name
KEEP = {
    # bug shots
    "s12-sprint-picker-1440-light": "sprint-picker-1440-light",
    "s12-model-remove-escape-1440-light": "model-remove-escape-1440-light",
    "s12-milestone-add-server-down-1440-light": "milestone-add-server-down-1440-light",
    "s12-skip-link-hello-1440-light": "skip-link-hello-1440-light",
    "s12-update-pop-tab-out-1440-light": "update-pop-tab-out-1440-light",
    "s12-phone-no-lane-tabs-390-light": "phone-no-lane-tabs-390-light",
    # the re-test of qa-bug-models-remove-confirm-order
    "s12-model-remove-local-llama-1440-light": "model-remove-nokey-1440-light",
    "s12-model-remove-gpt-qa-390-dark": "model-remove-key-390-dark",
    # one per surface
    "s12-milestone-confirm-1024-dark": "milestone-confirm-1024-dark",
    "s12-strip-milestone-390-dark": "strip-milestone-390-dark",
    "s12-strip-overdue-1440-light": "strip-overdue-1440-light",
    "s12-update-delete-confirm-1440-light": "update-delete-confirm-1440-light",
}


def main(argv):
    src = pathlib.Path(argv[0]) if argv else pathlib.Path(tempfile.gettempdir()) / "pm-qa-s12-pages" / "tests"
    DEST.mkdir(parents=True, exist_ok=True)
    missing = []
    for name, out in KEEP.items():
        f = src / (name + ".png")
        if not f.exists():
            missing.append(name)
            continue
        shutil.copyfile(str(f), str(DEST / (out + ".png")))
        print("%s -> %s (%d KB)" % (f.name, out + ".png", f.stat().st_size // 1024))
    if missing:
        print("missing:", ", ".join(missing), file=sys.stderr)
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
