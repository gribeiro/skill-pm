"""Plugin pages (docs/plugins/authoring.md, "Pages and header links").

A plugin declares the board pages its modules add with ``board.page()`` in
its manifest, ``provides.pages: ["/hello"]`` (one path segment,
``^/[a-z][a-z0-9-]{0,31}$``). The board server serves ``index.html`` at a
mounted plugin's declared page (``server._is_page_route`` asks
:func:`is_plugin_page`), so the page opens from the address bar, a reload
or a bookmark, as ``/insights`` does. A page may not shadow one of the
board's own paths (:func:`builtin_paths`): such a page is not served,
``GET /api/plugins`` doesn't list it, ``board.page()`` refuses it, and
``pm plugin doctor`` reports a ``page_clash`` problem; two plugins
declaring the same page get a ``conflict`` (the first to mount keeps it).
Standard library only.
"""

import os
import re

from pmtool import board_assets

PATH_RE = re.compile(r"^/[a-z][a-z0-9-]{0,31}$")
# The board's own first path segments besides the feature pages
# (board_assets.page_routes()): its views and the API and plugin prefixes.
CORE_PATHS = ("/", "/squads", "/squad", "/settings", "/triage", "/api",
              "/x")


def builtin_paths(static=None):
    """The board's own top-level paths: its views, the pages features add
    with ``pageRoute()`` (``/inbox``, ``/insights``), the API and plugin
    prefixes and the directories of ``static/`` (``/css``, ...)."""
    static = static or board_assets.STATIC_DIR
    out = set(CORE_PATHS) | board_assets.page_routes(static)
    for n in os.listdir(static):
        if not n.startswith(".") and os.path.isdir(os.path.join(static, n)):
            out.add("/" + n)
    return out


def declared(manifest):
    return list((manifest.provides.get("pages") or []) if manifest else [])


def clashes(manifest, builtin=None):
    """``[message, ...]``: the plugin's pages that are the board's own."""
    builtin = builtin_paths() if builtin is None else builtin
    return ["page %s is the board's own; it is not served (pick another "
            "path)" % p for p in declared(manifest) if p in builtin]


def served(k, builtin=None):
    """``{path: plugin name}``: the pages of the kernel's mounted plugins
    that the server serves, in mount order (a path the board has, or an
    earlier plugin took, is left out)."""
    out = {}
    if k is None:
        return out
    builtin = builtin_paths() if builtin is None else builtin
    for name in list(k.mounted):
        p = k.plugins.get(name)
        for path in declared(getattr(p, "manifest", None)):
            if path not in builtin and path not in out:
                out[path] = name
    return out


def is_plugin_page(path):
    """True if ``path`` (``/hello`` or ``/hello/``) is a mounted plugin's
    page. Never raises; False in safe mode."""
    path = path[:-1] if len(path) > 1 and path.endswith("/") else path
    if not PATH_RE.match(path):
        return False
    try:
        from pmtool.plugins import board
        return path in served(board.server_kernel())
    except Exception:
        return False
