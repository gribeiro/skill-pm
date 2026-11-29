"""``/api/build``: whether this server runs the code that is on disk.

The page (``static/stale.js``) reloads itself when ``build`` changes (the
server restarted itself, or was restarted after a merge), says "Updating
the board…" while a self-restart is due, and shows "The board server is
out of date" only when ``stale`` stays true and the server can't fix it:
it runs in a terminal, or its new code failed to start.
"""

import threading
import time

from pmtool.routes import route

CACHE_SECONDS = 2.0
_lock = threading.Lock()
_cache = {"at": None, "disk": None}


def disk_build():
    """``code_fingerprint()`` of the package on disk, cached briefly so
    several open tabs polling at once hash the files only once."""
    from pmtool import server
    with _lock:
        now = time.monotonic()
        if _cache["at"] is None or now - _cache["at"] >= CACHE_SECONDS:
            _cache["disk"] = server.code_fingerprint()
            _cache["at"] = now
        return _cache["disk"]


@route("GET", "build", doc="""{build, disk, stale, self_restart,
       restarting, waiting, restart_error, failed_build, attempts}:
       ``build`` is the code this server started with, ``disk`` the code on
       disk now; ``stale`` when they differ. A server started by ``pm serve
       --ensure`` restarts itself (``self_restart``): ``restarting`` while
       it is about to, ``waiting`` says why it can't yet (a merge in the
       checkout), ``restart_error`` why the new code failed to start
       (``failed_build``); see ``pmtool/serve_handover.py``""")
def build(req):
    running = req.server.build
    watcher = getattr(req.server, "watcher", None)
    # A self-restarting server's own view (what it acts on), else cached.
    disk = watcher.disk.get() if watcher is not None else disk_build()
    if watcher is not None and disk != running:
        watcher.wake.set()  # look now rather than at the next timer tick
    out = {"build": running, "disk": disk, "stale": running != disk}
    status = getattr(req.server, "restart_status", None)
    out.update(status(disk) if status else {"self_restart": False})
    return out
