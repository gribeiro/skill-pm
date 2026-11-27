"""PM_THEME=<id>: the board's Chrome checks under one theme.

``tests.test_board_leftovers_3.Browser`` (the page driver most Chrome
checks use) calls :func:`apply` on its page, so with ``PM_THEME=harbor``
every page it opens has that theme before the first paint, as a device
whose own pick is that theme. ``scripts/theme_check.py <id>`` runs the
layout sweeps this way (docs/design/themes.md, "Check a theme")."""
import json
import os

from pmtool import themes


def theme():
    """The theme id from PM_THEME, or None (the default theme)."""
    t = (os.environ.get("PM_THEME") or "").strip()
    if not t or t in (themes.DEFAULT_ID, "all"):
        return None  # "all": tests/test_theme_layout.py sweeps every theme
    if t not in themes.theme_ids():
        raise ValueError("PM_THEME=%s: no pmtool/static/themes/%s.css (themes: %s)"
                         % (t, t, ", ".join(themes.theme_ids())))
    return t


def script(theme_id):
    """A script for Page.addScriptToEvaluateOnNewDocument: this device's
    pick is ``theme_id`` (theme.js reads it before the first paint)."""
    return "try { localStorage.setItem('pm-theme-name', %s); } catch (e) {}" % json.dumps(theme_id)


def apply(cdp):
    """Pick PM_THEME's theme on every document this CDP page loads."""
    t = theme()
    if t:
        cdp.call("Page.addScriptToEvaluateOnNewDocument", source=script(t))
    return t
