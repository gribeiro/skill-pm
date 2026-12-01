"""QA Sprint 19 (qa-s19-home): run ``pm ARGV`` (a ``pm home migrate
--rollback``) in this process and hold it while it holds ``BEGIN
EXCLUSIVE`` on the new database, right after its "nothing written since"
check and before the freeze (rollback-freeze-before-move-aside: the gap a
waiting writer used to commit in).

``QA_S19_HOLD=SECONDS``: write ``$QA_S19_READY``, sleep SECONDS, go on.

Refuses to run unless HOME is a temp folder and PM_SECRETS=file (the s15
guard, as scripts/qa/s15_migrate_kill.py). Standard library only.
"""

import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts", "qa"))

import s15_standalone_lib as lib  # noqa: E402


def main():
    home = os.environ.get("HOME") or ""
    lib.guard(dict(os.environ), os.path.dirname(home))
    secs = float(os.environ.get("QA_S19_HOLD") or 3)
    from pmtool import home_migrate as hm
    orig = hm._new_db_problems

    def held(conn, new_db, marker):
        out = orig(conn, new_db, marker)
        ready = os.environ.get("QA_S19_READY")
        if ready:
            with open(ready, "w") as f:
                f.write("held")
        time.sleep(secs)
        return out
    hm._new_db_problems = held
    from pmtool.cli import main as pm_main
    return pm_main(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
