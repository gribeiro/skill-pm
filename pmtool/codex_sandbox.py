"""The ``codex`` runner's sandbox: a setting of the registered model.

``options.sandbox`` on a model is ``none`` (the default when unset),
``workspace-write`` or ``read-only``; ``pm worker launch`` passes
:func:`flag` as ``codex exec --sandbox``. With ``none`` the worker runs
with no Codex sandbox (``danger-full-access``), so it can commit on its
branch: Codex keeps ``.git`` read-only under ``workspace-write`` even in a
writable root, and a worktree's git folder is inside the main
repository's ``.git`` (docs/spikes/mixed-model-routing.md, 4.1). A user
who sets a sandbox gets the launch with :func:`warning`; any other value
is refused (:func:`setting`) before anything is created. Standard
library only.
"""

DEFAULT = "none"
FLAGS = {"none": "danger-full-access", "workspace-write": "workspace-write",
         "read-only": "read-only"}

FULL_ACCESS = ("sandbox: none: a Codex worker on this model runs with your "
               "full file and network access")
CONFINES = ("A Codex worker runs with your full file and network access: "
            "only its brief's rules, pm's role checks and the review stand "
            "between it and the rest of your machine, as for a Claude "
            "worker.")


def setting(m):
    """Model row ``m``'s sandbox: ``none``, ``workspace-write`` or
    ``read-only`` (unset or empty: ``none``). ValueError for any other
    value."""
    return _value((m.get("options") or {}).get("sandbox"),
                  "model %s " % m["name"])


def check_option(value):
    """For ``pm model add|update``: ValueError when ``options.sandbox`` is
    set to anything but the three values."""
    _value(value, "")


def _value(value, who):
    if value is None or value == "":
        return DEFAULT
    if not isinstance(value, str) or value not in FLAGS:
        raise ValueError("%soptions.sandbox must be none, workspace-write "
                         "or read-only" % who)
    return value


def flag(value):
    """``codex exec --sandbox``'s value for a setting."""
    return FLAGS[value]


def warning(value, worktree):
    """What a launch says first for a sandboxed worker, or None for
    ``none``."""
    if value == DEFAULT:
        return None
    text = ("sandbox %s: Codex keeps .git read-only there, so this worker "
            "can't commit; its work stays uncommitted in %s and pm can't "
            "review or merge it" % (value, worktree))
    if value == "read-only":
        text += ", and can't change files"
    return text


def lines(value, worktree=None):
    """The lines a model or a launch shows about its sandbox."""
    if value == DEFAULT:
        return [FULL_ACCESS, CONFINES]
    out = ["sandbox: %s" % value]
    if worktree is not None:
        out.append("warning: " + warning(value, worktree))
    else:
        out.append("a Codex worker on this model can't commit: Codex keeps "
                   ".git read-only in its %s sandbox%s" % (
                       value, ", and it can't change files"
                       if value == "read-only" else ""))
    return out
