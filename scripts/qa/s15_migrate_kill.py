"""QA Sprint 15 (qa-s15-standalone): run ``pm ARGV`` in this process and
SIGKILL it (a real ``kill -9`` of itself: no ``finally``, no flush) at a
chosen point of ``pm home migrate``, or hold it there.

``QA_S15_KILL``:

* ``step:NAME`` - right after migration (or rollback) step NAME is
  journalled (``pmtool.home_migrate.STEPS``, ``rb_moved``,
  ``rb_unfrozen``);
* ``atomic:BASENAME:N`` - inside the Nth atomic JSON write of BASENAME
  (``migration.json``, ``moved.json``, ``migrated.json``): the temp file
  is written and synced, the rename never happens;
* ``copy2:N`` - before the Nth file copy of the files step;
* ``hold:NAME:SECONDS`` - sleep SECONDS after step NAME (writes
  ``$QA_S15_READY`` first), so other processes can race a migration that
  is known to be in progress;
* ``gate:SECONDS`` - after the preflight checks, before the migration
  lock: write ``$QA_S15_READY``, wait until ``$QA_S15_GO`` exists (at
  most SECONDS), then go on.

Refuses to run unless HOME is a temp folder and PM_SECRETS=file (the same
guard as s15_standalone_lib). Standard library only.
"""

import os
import signal
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts", "qa"))

import s15_standalone_lib as lib  # noqa: E402


def _die():
    os.kill(os.getpid(), signal.SIGKILL)
    time.sleep(10)


def main():
    home = os.environ.get("HOME") or ""
    root = os.path.dirname(home)  # Box: <tmp>/user
    lib.guard(dict(os.environ), root)
    spec = os.environ.get("QA_S15_KILL") or ""
    kind, _, rest = spec.partition(":")
    from pmtool import home as h
    from pmtool import home_migrate as hm
    if kind in ("step", "hold"):
        name, _, secs = rest.partition(":")
        orig = hm._fault

        def fault(step):
            if step == name:
                if kind == "step":
                    _die()
                ready = os.environ.get("QA_S15_READY")
                if ready:
                    with open(ready, "w") as f:
                        f.write(step)
                time.sleep(float(secs or 5))
            return orig(step)
        hm._fault = fault
    elif kind == "atomic":
        base, _, nth = rest.partition(":")
        seen = [0]
        orig = h.write_json_atomic

        def atomic(path, data):
            if os.path.basename(path) == base:
                seen[0] += 1
                if seen[0] == int(nth or 1):
                    import json
                    folder = os.path.dirname(path)
                    os.makedirs(folder, exist_ok=True)
                    tmp = "%s.tmp-%d" % (path, os.getpid())
                    with open(tmp, "w", encoding="utf-8") as f:
                        json.dump(data, f)
                        f.flush()
                        os.fsync(f.fileno())
                    _die()
            return orig(path, data)
        h.write_json_atomic = atomic
    elif kind == "copy2":
        import shutil
        n = [0]
        orig = shutil.copy2

        def copy2(src, dst, *a, **kw):
            n[0] += 1
            if n[0] == int(rest or 1):
                _die()
            return orig(src, dst, *a, **kw)
        shutil.copy2 = copy2
        orig_tree = shutil.copytree

        def copytree(src, dst, *a, **kw):
            if len(a) >= 3:  # copytree's own recursion: positional
                a = a[:2] + (copy2,) + a[3:]
            else:
                kw["copy_function"] = copy2
            return orig_tree(src, dst, *a, **kw)
        shutil.copytree = copytree
    elif kind == "gate":
        # Between the preflight checks and the migration lock (qa-s18-tidy):
        # write $QA_S15_READY, then wait (at most SECONDS) until the file
        # $QA_S15_GO exists, then take the lock as usual.
        orig = hm._Run.flock

        def flock(self):
            ready, go = os.environ.get("QA_S15_READY"), os.environ["QA_S15_GO"]
            if ready:
                with open(ready, "w") as f:
                    f.write("gate")
            end = time.monotonic() + float(rest or 60)
            while not os.path.exists(go) and time.monotonic() < end:
                time.sleep(0.05)
            return orig(self)
        hm._Run.flock = flock
    elif spec:
        sys.exit("bad QA_S15_KILL %r" % spec)
    from pmtool.cli import main as pm_main
    return pm_main(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
