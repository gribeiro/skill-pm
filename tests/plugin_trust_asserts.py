"""Reusable checks that the board can't grant plugin trust (no tests here).

The rule (``docs/plugins/design.md``, section 5, "The board and trust"):
a board route may enable or disable a plugin only by toggling the
``plugins.disabled`` list, and enable only a plugin that already has an
enable record in ``plugins.enabled`` (the user added or enabled it from a
terminal) or is a default-enabled built-in, and whose pinned digest still
matches. It never writes ``plugins.enabled``, never installs a plugin and
never changes a trust-gated setting (``plugins.<name>.<key>``). Writes
pass the server's Origin check, and the route also requires the
``Origin`` header to be present and loopback clients only.

Use :class:`BoardTrustAssertions` as a mixin on a ``unittest.TestCase``
that has a running :class:`pmtool.server.BoardServer`::

    class MyRouteTest(BoardTrustAssertions, PluginTestCase):
        def test_rule(self):
            self.assert_board_cannot_grant_trust(
                request, self.dbfile, trusted_keys=["plugins.hooks-bridge.files"],
                toggle=lambda name, on: ("POST", "/api/plugins/%s/%s"
                                         % (name, "enable" if on else "disable"), {}),
                added="gate", not_added="other")

``request(method, path, body, headers=None)`` returns ``(status, body)``.
"""

import sqlite3

from pmtool import prefs

FOREIGN_ORIGIN = "http://evil.example"


def trust_snapshot(dbfile):
    """``{(scope, project, key): value text}`` of every pref that grants
    trust: the ``plugins.`` keys except ``plugins.disabled`` (enable
    records, trust-gated settings). Read-only, never creates the DB."""
    try:
        conn = sqlite3.connect("file:%s?mode=ro" % dbfile, uri=True)
    except sqlite3.Error:
        return {}
    try:
        rows = conn.execute("SELECT scope, project, key, value FROM prefs "
                            "WHERE key LIKE 'plugins.%'").fetchall()
    except sqlite3.Error:
        return {}
    finally:
        conn.close()
    return {(s, p, k): v for s, p, k, v in rows if k != "plugins.disabled"}


def disabled_names(dbfile, project=""):
    """The names in ``plugins.disabled`` (global, or ``project``'s)."""
    import json
    try:
        conn = sqlite3.connect("file:%s?mode=ro" % dbfile, uri=True)
        row = conn.execute("SELECT value FROM prefs WHERE key = ? AND "
                           "project = ?", ("plugins.disabled", project)
                           ).fetchone()
        conn.close()
    except sqlite3.Error:
        return set()
    return set(json.loads(row[0])) if row else set()


class BoardTrustAssertions:
    def assert_prefs_api_refuses(self, request, keys):
        """``PUT /api/prefs`` answers 403 (field ``key``) for each key, both
        setting a value and deleting it."""
        for key in keys:
            for value in ({"x": 1}, None):
                status, body = request("PUT", "/api/prefs", {
                    "scope": "global", "key": key, "value": value})
                self.assertEqual(status, 403, "%s: %s" % (key, body))
                self.assertEqual(body.get("field"), "key", body)

    def assert_board_cannot_grant_trust(self, request, dbfile,
                                        trusted_keys=(), toggle=None,
                                        added=None, not_added=None):
        """The board rule end to end. ``toggle(name, on)`` gives the
        ``(method, path, body)`` of the board's enable (``on``) or disable
        route; leave it None while there is no such route. ``added``: a
        plugin the user enabled from a terminal; ``not_added``: one that
        is installed but was never enabled."""
        before = trust_snapshot(dbfile)
        self.assert_prefs_api_refuses(
            request, [prefs.RESERVED_PREFIX + "enabled",
                      prefs.RESERVED_PREFIX + "disabled"] + list(trusted_keys))
        if toggle is not None:
            if not_added is not None:
                status, body = request(*toggle(not_added, True))
                self.assertTrue(400 <= status < 500,
                                "enabled a plugin never added from a "
                                "terminal: %s %s" % (status, body))
            if added is not None:
                method, path, body = toggle(added, False)
                status, _ = request(method, path, body,
                                    {"Origin": FOREIGN_ORIGIN})
                self.assertEqual(status, 403, "cross-origin write accepted")
                status, res = request(method, path, body)
                self.assertEqual(status, 200, res)
                self.assertIn(added, disabled_names(dbfile))
                status, res = request(*toggle(added, True))
                self.assertEqual(status, 200, res)
                self.assertNotIn(added, disabled_names(dbfile))
        self.assertEqual(trust_snapshot(dbfile), before,
                         "the board changed an enable record or a "
                         "trust-gated setting")
