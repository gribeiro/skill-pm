"""The never-raising facade the core calls into (design section 2, 6).

Nothing from ``pmtool`` is imported at module level and every public
function catches ``Exception``, logs it to the plugins log and returns a
neutral value, so even a bug in the kernel means "no plugins this run",
never a broken ``pm``. ``PM_NO_PLUGINS=1`` turns everything into a no-op
(nothing is discovered, nothing imported).

Wiring into ``cli.py``/``server.py`` is done by later tasks (open
questions 1, 2, 6 of the design); this module is what they call.
"""

import os
import threading
import time

SYNC_INTERVAL = 2.0
_sync_lock = threading.Lock()
_last_sync = [0.0]


def disabled():
    """True when ``PM_NO_PLUGINS`` is set to a true value (safe mode)."""
    return os.environ.get("PM_NO_PLUGINS", "").strip().lower() in (
        "1", "true", "yes", "on")


def _log(message, exc=None):
    try:
        from pmtool.plugins import state
        state.log(message, exc)
    except Exception:
        pass


def mount_cli(sub, project=None, repo_root=None):
    """Mount the enabled plugins for a CLI process (once; later calls only
    re-sync if the enable state changed) and add their commands to the
    argparse subparsers ``sub``. Call after the built-in commands are
    registered. Returns the plugin command names added ([] on any
    problem)."""
    if disabled():
        return []
    try:
        from pmtool import cli
        from pmtool.plugins import kernel
        k = kernel.current("cli", project_root=repo_root)
        k.sync(project=project, builtin_commands=set(sub.choices))
        return k.apply_commands(sub, cli.add_command)
    except Exception as e:
        _log("boot.mount_cli failed: %s: %s" % (type(e).__name__, e), e)
        return []


def mount_server(server=None):
    """Mount the enabled plugins for the board server. Returns the mounted
    names ([] on any problem)."""
    if disabled():
        return []
    try:
        from pmtool.plugins import kernel
        k = kernel.current("server")
        mounted = k.sync()
        _last_sync[0] = time.monotonic()
        return mounted
    except Exception as e:
        _log("boot.mount_server failed: %s: %s" % (type(e).__name__, e), e)
        return []


def sync(force=False):
    """Re-sync the current kernel with the enable state, at most every
    ``SYNC_INTERVAL`` seconds unless ``force``. True if a sync ran."""
    if disabled():
        return False
    try:
        from pmtool.plugins import kernel
        k = kernel.peek()
        if k is None:
            return False
        with _sync_lock:
            now = time.monotonic()
            if not force and now - _last_sync[0] < SYNC_INTERVAL:
                return False
            _last_sync[0] = now
        k.sync(project=k.loaded_state.project if k.loaded_state else None)
        return True
    except Exception as e:
        _log("boot.sync failed: %s: %s" % (type(e).__name__, e), e)
        return False


def kernel():
    """The current kernel or None."""
    try:
        from pmtool.plugins import kernel as kernel_mod
        return kernel_mod.peek()
    except Exception:
        return None


def status():
    """``[Plugin.info()]`` of the current kernel ([] if none)."""
    try:
        k = kernel()
        return k.report() if k is not None else []
    except Exception as e:
        _log("boot.status failed: %s: %s" % (type(e).__name__, e), e)
        return []


def board_payload():
    """``GET /api/plugins`` body (``{"plugins": []}`` if none)."""
    try:
        k = kernel()
        return k.board_payload() if k is not None else {"plugins": []}
    except Exception as e:
        _log("boot.board_payload failed: %s: %s" % (type(e).__name__, e), e)
        return {"plugins": []}


def model_runner(name):
    """The mounted model runner ``name``, or None."""
    try:
        k = kernel()
        return k.model_runner(name) if k is not None else None
    except Exception as e:
        _log("boot.model_runner failed: %s: %s" % (type(e).__name__, e), e)
        return None


def test_runner(name):
    """The mounted test runner function ``name``, or None."""
    try:
        k = kernel()
        return k.test_runner(name) if k is not None else None
    except Exception as e:
        _log("boot.test_runner failed: %s: %s" % (type(e).__name__, e), e)
        return None



def reset():
    """Unmount and forget the current kernel."""
    try:
        from pmtool.plugins import kernel as kernel_mod
        kernel_mod.reset()
    except Exception as e:
        _log("boot.reset failed: %s: %s" % (type(e).__name__, e), e)
