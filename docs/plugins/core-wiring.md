# Plugins: core wiring still needed

The plugin board feature (task `plugins-board`) is new files only:
`pmtool/plugins/board.py`, `pmtool/routes/plugins.py`,
`pmtool/static/plugins.js`, `pmtool/static/plugins-settings.js`,
`pmtool/static/css/250-plugins.css`. The route table, `/modules.js` and the
stylesheet list pick those up by themselves. Two things couldn't be done
from new files; the second is applied on main, the first is still pending:

1. Serving a plugin's board modules and stylesheets at
   `/x/<plugin>/<file>`. A route's answer is always JSON
   (`BoardHandler._api` calls `_send_json`), and the browser refuses to run
   a module script that isn't served with a JavaScript type, so the files
   need a hook in the static file path of `server.py` (patch 1). Until it
   lands, everything else works (plugin API routes, `GET /api/plugins`, the
   Settings > Plugins toggles, unmounting), and the board's loader gets a
   404 for each plugin module: `plugins.js` catches it, shows the "plugin
   NAME failed" banner, and the board keeps working.
2. Keeping the plugin enable records out of reach of the generic prefs
   writers (`PUT /api/prefs`, `pm prefs set|unset`; patch 2, **applied**).

## Patch 1: serve `/x/<plugin>/...` (required, pending)

File `pmtool/server.py`, method `BoardHandler._static`. Anchor: the first
line of the method body, `if path == "/" + board_assets.GENERATED:`.
Insert three lines before it:

```diff
     def _static(self, path):
+        from pmtool.plugins import board as plugin_board
+        if plugin_board.serve_static(self, path):
+            return
         if path == "/" + board_assets.GENERATED:
             self._send(200, board_assets.modules_js().encode("utf-8"),
                        "text/javascript; charset=utf-8")
             return
```

`serve_static(handler, path)` returns False at once for any path not
starting with `/x/`, so nothing else changes. For `/x/...` it answers with
`handler._send(200, body, content_type)` (so the CSP, `nosniff` and
`no-store` headers are the core's) or raises `HTTPError(404)`, which
`_dispatch` turns into the usual JSON 404. It serves only files that a
*mounted* plugin declares in `provides.static`/`provides.css`, and checks
each one again with `server.resolve_static(..., root=<plugin>/static)`
(no `..`, dotfiles, NUL, encoded separators, or symlinks out of the
plugin's `static/`). Content types: `.js`/`.mjs` are
`text/javascript; charset=utf-8`, `.css` is `text/css; charset=utf-8`.
Writes to `/x/...` keep their current 404/405 from `_write`.

The import is local so that `import pmtool.server` never imports plugin
code; `pmtool.plugins.board` imports only `pmtool.plugins.api` at module
level.

Test: `tests/test_plugin_board.py` installs exactly these lines with
`mock.patch.object(server.BoardHandler, "_static", _static_with_hook)`
(see `_static_with_hook` at the top of that file) and covers served files,
types, HEAD, and the refused paths (`TestPluginStatic`);
`tests/test_plugin_example.py` reuses the same setup for the example
plugin. When the patch lands, drop the monkeypatch from
`BoardPluginTestCase.setUp`; the tests should pass unchanged.
`TestCoreWiringDoc` checks that this document still shows the lines the
test installs.

## Patch 2: reserve the `plugins.` pref namespace (applied)

Design open question 7, approved by the supervisor, and applied on main by
`plugins-core-wiring` in a slightly different form than first proposed
here. The enable records (`plugins.enabled`, `plugins.disabled`) are
ordinary prefs; without this, `PUT /api/prefs` (any same-origin page) and
`pm prefs set|unset` (any agent with `Bash(pm *)`) could write them and
skip every trust check. As applied:

- `pmtool/prefs.py`: `RESERVED_PREFIX = "plugins."`, `reserved(key)` and
  `check_writable(key)` (raises `PermissionError` for a reserved key).
- `pmtool/routes/prefs.py`, `put_prefs`: a reserved key, set or unset
  (`value: null`), answers **403** with `field: "key"` (not the 400 this
  document first proposed).
- `pmtool/prefs_cli.py`: `pm prefs set|unset` call `_writable(key)`, which
  turns the `PermissionError` into `pm: error: plugins.enabled is reserved:
  ...`, exit 2.
- Reading (`GET /api/prefs`, `pm prefs get`) stays allowed, and plugin
  settings (`plugin.<name>.<key>`, singular `plugin.`) stay writable. The
  plugin system itself (`pmtool/plugins/state.py`) calls `prefs.set_pref`
  directly and is unaffected.
- Tests: `tests/test_plugin_wiring.py` (`ServerTest.test_reserved_prefs`,
  `TrustAndPrefsTest.test_agents_cannot_enable`).

## Not needed (for the record)

- **Mounting at server start** (`boot.mount_server(self)` in
  `BoardServer.__init__`, design open question 6). `board.server_kernel()`
  mounts the server's kernel on the first plugin request and re-syncs it
  (`boot.sync()`, at most every 2 s; `GET /api/plugins` and the Settings
  toggle force it). If the wiring branch adds the call anyway, nothing
  changes: the lazy path sees a loaded kernel and only syncs.
- **`/modules.js` / `index.html`** (`board_assets.py`). The board loads
  plugin modules with dynamic `import()` from `plugins.js`, which reads the
  module URLs from `GET /api/plugins`; stylesheets are `<link>` elements it
  adds and removes. CSP `default-src 'self'` allows both (same origin).
- **`server._api` dispatch / `_route_exists` / `Allow`** (open question
  6). The route table matches whole paths, so `pmtool/routes/plugins.py`
  registers `x/<plugin>`, `x/<plugin>/<p1>`, ... up to six segments after
  the plugin name, for GET, POST and PUT.
