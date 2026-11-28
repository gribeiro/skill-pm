"""Which ``pm serve`` processes are running on a home, however they were
started (``pm serve`` in a terminal or the detached ``pm serve --ensure``).

``serve.json`` records only the ``--ensure`` server, so ``pm home migrate``
could not see a board started in a terminal and moved the database from
under it (qa-bug-migrate-misses-foreground-pm-serve). Every board server
now holds a file of its own, ``<home>/serve-running/<pid>.json``, with an
exclusive ``flock`` on it for as long as it runs. The kernel drops the lock
when the process ends, however it ends (Ctrl-C, SIGKILL, a crash), so a
file whose lock can be taken is a leftover, never a server: no pid checks,
no pid reuse to worry about. A clean exit removes the file; a leftover is
removed by the next server that starts on the home.

Standard library only; imports nothing from ``pmtool``.
"""

import fcntl
import json
import os

FOLDER = "serve-running"

_HELD = {}  # path -> open file object holding the lock (this process)


def _folder(home_dir):
    return os.path.join(os.path.abspath(home_dir), FOLDER)


def _locked_by_someone(path):
    """True when another process holds ``path``'s lock."""
    try:
        f = open(path, "r", encoding="utf-8")
    except OSError:
        return False
    try:
        fcntl.flock(f.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
    except OSError:
        return True
    finally:
        f.close()  # closing drops the shared lock just taken
    return False


def _entries(home_dir):
    folder = _folder(home_dir)
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    return [os.path.join(folder, n) for n in names if n.endswith(".json")]


def running(home_dir):
    """``[{pid, url, port, db, started}]`` for each board server running on
    ``home_dir`` (a live lock holder) other than this process."""
    out = []
    for p in _entries(home_dir):
        if p in _HELD:
            continue  # this process's own server
        if not _locked_by_someone(p):
            continue
        try:
            with open(p, encoding="utf-8") as f:
                info = json.load(f)
        except (OSError, ValueError):
            info = {}
        if not isinstance(info, dict):
            info = {}
        if not info.get("pid"):
            try:
                info["pid"] = int(os.path.basename(p)[:-5])
            except ValueError:
                info["pid"] = None
        out.append(info)
    return out


def hold(home_dir, info):
    """Record this process as a board server on ``home_dir`` until it
    exits (or :func:`release`). Removes leftovers of servers that are gone.
    Never raises: a home that can't be written still serves."""
    folder = _folder(home_dir)
    path = os.path.join(folder, "%d.json" % os.getpid())
    try:
        os.makedirs(folder, mode=0o700, exist_ok=True)
        for p in _entries(home_dir):
            if p != path and not _locked_by_someone(p):
                try:
                    os.unlink(p)
                except OSError:
                    pass
        for _ in range(5):
            # Lock before writing (never truncate an unlocked file another
            # server could take for a leftover), then make sure the name
            # still is this file: a server cleaning up at the same moment
            # may have removed it between the open and the lock.
            fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o600)
            f = os.fdopen(fd, "w", encoding="utf-8")
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            try:
                same = os.path.samestat(os.fstat(f.fileno()), os.stat(path))
            except OSError:
                same = False
            if same:
                break
            f.close()
        else:
            return None
        f.truncate(0)
        json.dump(dict(info, pid=os.getpid()), f, sort_keys=True)
        f.write("\n")
        f.flush()
    except OSError:
        return None
    _HELD[path] = f
    return path


def release(path):
    """Remove this process's record (a clean stop); the folder goes too
    when it is left empty."""
    f = _HELD.pop(path, None)
    if f is None:
        return
    try:
        os.unlink(path)
    except OSError:
        pass
    f.close()
    try:
        os.rmdir(os.path.dirname(path))
    except OSError:
        pass
