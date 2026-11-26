"""pm plugin system (see docs/plugins/design.md).

Public names a plugin may import: :class:`Veto`, :class:`PluginError`,
:data:`API_VERSION`. Everything else lives in the submodules:

- ``manifest``: load and validate ``pm-plugin.json`` (never imports code);
- ``state``: enable/disable records in prefs, digests, the plugins log;
- ``kernel``: discover, resolve, mount, unmount, the contributions registry;
- ``api``: ``PluginAPI`` (what ``setup(api)`` receives), ``HookContext``,
  ``Request``;
- ``boot``: the never-raising facade the core calls into.

This module imports nothing from ``pmtool`` so ``from pmtool.plugins import
Veto`` is free. Standard library only.
"""

API_VERSION = 1
API_VERSIONS = (1,)
MANIFEST_VERSIONS = (1,)


class PluginError(Exception):
    """A plugin used the API wrongly (e.g. registered something it did not
    declare in ``provides``). Raised inside ``setup``, it fails that plugin's
    mount with this message."""


class Veto(Exception):
    """Refusal from a before-hook: return ``Veto("reason")`` or raise it."""

    def __init__(self, reason=""):
        super().__init__(reason)
        self.reason = str(reason)

    def __repr__(self):
        return "Veto(%r)" % (self.reason,)
