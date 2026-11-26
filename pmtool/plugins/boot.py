"""The never-raising facade the core calls into (design section 2, 6).

Nothing from ``pmtool`` is imported at module level and every public
function catches ``Exception``, logs it to the plugins log and returns a
neutral value, so even a bug in the kernel means "no plugins this run",
never a broken ``pm``. ``PM_NO_PLUGINS=1`` turns everything into a no-op
(nothing is discovered, nothing imported).

The core calls it from ``cli.build_parser`` (:func:`wanted`,
:func:`mount_cli`), ``cli.main`` (:func:`flush_events`), ``pm serve``
(:func:`mount_server`), the board's API dispatch (:func:`sync`,
:func:`flush_events`) and the veto points (:func:`before_merge`,
:func:`merge_veto`, :func:`before_run_start`).
"""

import json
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


# What a CLI process can use from a plugin; routes, static and css are
# only served by the board server (design section 6, "Contexts").
CLI_PROVIDES = ("commands", "hooks", "model_runners", "test_runners")


def _builtin_default_enabled(builtin_dir, context=None):
    """True if a built-in plugin's manifest says ``default_enabled``
    (reads the JSON only). With ``context="cli"``, only built-ins that
    provide something a CLI process uses count (``CLI_PROVIDES``), so the
    default-enabled board features (burnup, gitlinks) don't make every
    ``pm`` command build a kernel and import them."""
    try:
        names = os.listdir(builtin_dir)
    except OSError:
        return False
    for name in names:
        path = os.path.join(builtin_dir, name, "pm-plugin.json")
        try:
            with open(path, encoding="utf-8") as f:
                raw = json.load(f)
            if raw.get("default_enabled") is not True:
                continue
            if context != "cli":
                return True
            prov = raw.get("provides") or {}
            if any(prov.get(k) for k in CLI_PROVIDES):
                return True
        except (OSError, ValueError, AttributeError):
            continue
    return False


def wanted():
    """Cheap check the CLI makes before :func:`mount_cli`: True if a
    kernel already exists in this process, a plugin has an enable record,
    or a built-in plugin with CLI commands, hooks or runners is enabled by
    default. With nothing of that enabled pm never builds a kernel, imports
    no plugin code and installs no event observer. Never raises (False on
    any problem)."""
    if disabled():
        return False
    try:
        from pmtool.plugins import kernel as kernel_mod
        if kernel_mod.peek() is not None:
            return True
        from pmtool.plugins import state
        if state.read().enabled:
            return True
        return _builtin_default_enabled(kernel_mod.BUILTIN_DIR, "cli")
    except Exception as e:
        _log("boot.wanted failed: %s: %s" % (type(e).__name__, e), e)
        return False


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
        _observe(k)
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
        _observe(k)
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
        _observe(k)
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
        from pmtool.plugins import hooks
        from pmtool.plugins import kernel as kernel_mod
        hooks.remove_observer()
        hooks.discard()
        kernel_mod.reset()
    except Exception as e:
        _log("boot.reset failed: %s: %s" % (type(e).__name__, e), e)


# ------------------------------------------------------------------ hooks
# Design section 7.2; the logic is in pmtool.plugins.hooks.

def _observe(k):
    """Set or clear the ``db._on_log`` observer for kernel ``k``."""
    try:
        from pmtool.plugins import hooks
        hooks.install_observer(k)
    except Exception as e:
        _log("boot: event observer not installed: %s: %s"
             % (type(e).__name__, e), e)


def note_event(event_id, kind=None):
    """The ``db._on_log`` observer: remember a just-logged event id for
    this thread's next :func:`flush_events`. Never raises."""
    try:
        from pmtool.plugins import hooks
        hooks.note_event(event_id, kind)
    except Exception:
        pass


def flush_events(context="cli", repo=None, kernel=None):
    """Dispatch this thread's committed events to the event hooks (call
    after the transaction committed: end of ``cli.main``, end of a board
    request). Returns the counts dict of ``hooks.flush_events``, or None.
    Never raises."""
    try:
        from pmtool.plugins import hooks
        if disabled():
            hooks.discard()
            return None
        return hooks.flush_events(context, kernel=kernel, repo=repo)
    except Exception as e:
        _log("boot.flush_events failed: %s: %s" % (type(e).__name__, e), e)
        return None


def before(point, req, context="cli", repo=None, kernel=None):
    """Ask the ``point`` hooks (``"before_merge"``/``"before_run_start"``)
    about ``req``. None = allowed; else the :class:`Veto` (``.plugin``,
    ``.reason``). A failure inside the plugin system itself allows (fails
    open, like a hook with ``on_error="allow"``). Never raises."""
    if disabled():
        return None
    try:
        from pmtool.plugins import hooks
        return hooks.before(point, req, context, kernel=kernel, repo=repo)
    except Exception as e:
        _log("boot.before %s failed: %s: %s" % (point, type(e).__name__, e),
             e)
        return None


def _active(point, k):
    if disabled():
        return None
    if k is None:
        k = kernel()
    if k is None or not k.before_hooks(point):
        return None
    return k


def _ctx_repo(ctx):
    try:
        return ctx.repo_root()
    except Exception:
        return getattr(ctx, "repo", None)


def merge_request(ctx, task, args, kind="merge", branch=None, target=None,
                  squad=None):
    """The ``req`` dict of design 7.2 for ``pm merge`` (``kind="merge"``,
    ``task`` a ``db.get_task`` row) or ``pm squad integrate``
    (``kind="integrate"``, ``task`` None, ``branch``/``target``/``squad``
    given)."""
    task = dict(task) if task else None
    slug = task["slug"] if task else None
    into = (getattr(args, "into", None) or "").strip() or None
    if branch is None and task:
        branch = task.get("branch") or "pm/" + slug
    if target is None:
        if into:
            target = into
        else:
            try:
                from pmtool import cli
                target = cli._base_branch(ctx, ctx.repo_root())
            except Exception:
                target = None
    if squad is None:
        if into and into.startswith("squad/"):
            squad = into[len("squad/"):]
        elif task:
            squad = task.get("squad")
    return {"kind": kind, "project": ctx.project, "slug": slug, "task": task,
            "branch": branch, "target": target, "squad": squad,
            "force": bool(getattr(args, "force", False)),
            "no_tests": bool(getattr(args, "no_tests", False))}


def _refuse(message):
    from pmtool.cli import PMError
    raise PMError(message)


def _log_veto(ctx, task, action, veto, message, req):
    """Record a refusal as a ``plugin_veto`` event (on the task, if any),
    so it shows in the board's Activity feed. Never raises."""
    try:
        from pmtool import db
        data = {"plugin": getattr(veto, "plugin", None),
                "reason": getattr(veto, "reason", ""), "action": action,
                "message": message}
        for key in ("slug", "branch", "target", "squad", "model"):
            if req.get(key) is not None:
                data[key] = req[key]
        db.log_event(ctx.conn, ctx.project, "plugin_veto",
                     task["id"] if task else None, data)
    except Exception as e:
        _log("plugin_veto event not logged: %s: %s" % (type(e).__name__, e),
             e)


def merge_veto(ctx, task, args, kind="merge", branch=None, target=None,
               squad=None, kernel=None):
    """Ask the before_merge hooks about one merge (``kind="merge"``, a
    task row) or squad integration (``kind="integrate"``). None when
    allowed, else ``{"plugin", "reason", "message"}`` (``message`` is
    ``"merge refused by plugin NAME: reason"``), after logging a
    ``plugin_veto`` event. Never raises; any failure of the plugin system
    itself allows. The batch path of ``pm merge`` uses this directly."""
    try:
        k = _active("before_merge", kernel)
        if k is None:
            return None
        from pmtool.plugins import hooks
        task = dict(task) if task else None
        req = merge_request(ctx, task, args, kind, branch, target, squad)
        veto = hooks.before("before_merge", req, "cli", kernel=k,
                            repo=_ctx_repo(ctx))
        if veto is None:
            return None
        message = hooks.refusal(veto, kind)
        _log_veto(ctx, task, kind, veto, message, req)
        return {"plugin": getattr(veto, "plugin", None),
                "reason": getattr(veto, "reason", ""), "message": message}
    except Exception as e:
        _log("boot.before_merge failed: %s: %s" % (type(e).__name__, e), e)
        return None


def before_merge(ctx, task, args, kind="merge", branch=None, target=None,
                 squad=None, kernel=None):
    """Core call site for ``pm merge`` / ``pm squad integrate``: build the
    request, ask the before_merge hooks, and raise ``PMError("merge refused
    by plugin NAME: reason")`` on a veto. Returns None when allowed; any
    failure of the plugin system itself allows. ``--force`` does not skip
    this (only ``PM_NO_PLUGINS=1`` / ``pm --no-plugins`` does)."""
    veto = merge_veto(ctx, task, args, kind, branch, target, squad, kernel)
    if veto:
        _refuse(veto["message"])
    return None


def before_run_start(ctx, task, args, kernel=None):
    """Core call site for ``pm run start``: ask the before_run_start hooks
    with ``{"project", "slug", "task", "model", "note", "force"}`` and
    raise ``PMError("run start refused by plugin NAME: reason")`` on a
    veto. Returns None when allowed."""
    message = None
    try:
        k = _active("before_run_start", kernel)
        if k is None:
            return None
        from pmtool.plugins import hooks
        task = dict(task) if task else None
        req = {"project": ctx.project,
               "slug": task["slug"] if task else None, "task": task,
               "model": getattr(args, "model", None),
               "note": getattr(args, "note", None),
               "force": bool(getattr(args, "force", False))}
        veto = hooks.before("before_run_start", req, "cli", kernel=k,
                            repo=_ctx_repo(ctx))
        if veto is not None:
            message = hooks.refusal(veto, "run_start")
            _log_veto(ctx, task, "run_start", veto, message, req)
    except Exception as e:
        _log("boot.before_run_start failed: %s: %s" % (type(e).__name__, e),
             e)
        return None
    if message:
        _refuse(message)
    return None
