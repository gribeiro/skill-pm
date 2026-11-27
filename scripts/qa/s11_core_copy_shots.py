#!/usr/bin/env python3
"""Copy Sprint 11 board-core screenshots into the repo:
``python3 scripts/qa/s11_core_copy_shots.py [SRC_DIR...]``.

SRC_DIRs default to the test module's shot dir (``test_board_s11.py``:
``$TMPDIR/pm-qa-s11-core-shots``) and ``$TMPDIR/pm-qa-s11-core-sweep``
(``board_qa.py sweep --s11 --out``). Copies the bug shots and one
representative set (listed below) into docs/qa/shots/sprint-11/core/;
prints what is missing."""

import pathlib
import shutil
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
DEST = ROOT / "docs" / "qa" / "shots" / "sprint-11" / "core"

# (source name, name in the repo)
WANT = [
    # bug: qa-bug-header-inbox-word-1280
    ("header-words-1280-mouse.png", "header-words-1280-mouse.png"),
    ("header-words-1440-mouse.png", "header-words-1440-mouse.png"),
    # bug: qa-bug-squads-direct-load-no-inbox
    ("squads-direct-1440-light.png", "squads-direct-1440-light.png"),
    ("squads-via-tab-1440-light.png", "squads-via-tab-1440-light.png"),
    # board-peek
    ("peek-1440-light.png", "peek-1440-light.png"),
    ("peek-1024-dark.png", "peek-1024-dark.png"),
    ("peek-none-390-dark.png", "peek-none-390-dark.png"),
    # board-closed-leftovers
    ("squads-header-390-light.png", "squads-header-390-light.png"),
    ("squads-header-1024-dark.png", "squads-header-1024-dark.png"),
    ("all-projects-closed-shown-1440-light.png", "all-projects-closed-shown-1440-light.png"),
    ("long-names-390-dark.png", "long-names-390-dark.png"),
    ("long-names-1024-light-touch.png", "long-names-1024-light-touch.png"),
    ("long-names-1440-dark.png", "long-names-1440-dark.png"),
    # leftovers-from-board-leftovers-3
    ("phone-toast-dark.png", "phone-toast-390-dark.png"),
    ("phone-bulk-confirm-light.png", "phone-bulk-confirm-390-light.png"),
    # leftovers-from-the-first-qa-fix-batch
    ("header-counts3-1024-light-touch.png", "header-counts3-1024-light-touch.png"),
    ("header-counts3-1440-dark-touch.png", "header-counts3-1440-dark-touch.png"),
    ("tags-ellipsis-1024-light.png", "tags-ellipsis-1024-light.png"),
    # qa-fixes-s10-b re-test
    ("phone-lanes-review-390-light.png", "phone-lanes-review-390-light.png"),
    ("phone-swimlanes-backlog-390-dark.png", "phone-swimlanes-backlog-390-dark.png"),
    ("phone-list-all-390-light.png", "phone-list-all-390-light.png"),
    # board-leftovers-4: model form
    ("model-form-edit-1440-light.png", "model-form-edit-1440-light.png"),
]


def main(argv):
    tmp = pathlib.Path(tempfile.gettempdir())
    srcs = [pathlib.Path(a) for a in argv] or [tmp / "pm-qa-s11-core-shots", tmp / "pm-qa-s11-core-sweep"]
    DEST.mkdir(parents=True, exist_ok=True)
    missing = []
    for src, dst in WANT:
        for d in srcs:
            p = d / src
            if p.is_file():
                shutil.copyfile(p, DEST / dst)
                print("copied", p, "->", DEST / dst)
                break
        else:
            missing.append(src)
    for m in missing:
        print("missing:", m)
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
