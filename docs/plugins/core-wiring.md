# Plugins: core wiring still needed

The plugin board feature (task `plugins-board`) is new files only:
`pmtool/plugins/board.py`, `pmtool/routes/plugins.py`,
`pmtool/static/plugins.js`, `pmtool/static/plugins-settings.js`,
`pmtool/static/css/250-plugins.css`. The route table, `/modules.js` and the
stylesheet list pick those up by themselves. Two things can't be done from
new files:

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
   writers (`PUT /api/prefs`, `pm prefs set|unset`; patch 2).

## Patch 1: serve `/x/<plugin>/...` (required)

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
types, HEAD, and the refused paths (`TestPluginStatic`). When the patch
lands, drop the monkeypatch from `BoardPluginTestCase.setUp`; the tests
should pass unchanged. `TestCoreWiringDoc` checks that this document still
shows the lines the test installs.

## Patch 2: reserve the `plugins.` pref namespace (required)

Design open question 7, approved by the supervisor. The enable records
(`plugins.enabled`, `plugins.disabled`) are ordinary prefs, so today
`PUT /api/prefs` (any same-origin page) and `pm prefs set|unset` (any agent
with `Bash(pm *)`) can write them and skip every trust check. Both must
refuse keys that start with `plugins.`, for setting *and* unsetting.
Reading (`GET /api/prefs`, `pm prefs get`) stays allowed, and plugin
settings (`plugin.<name>.<key>`, singular `plugin.`) stay writable. The
plugin system itself (`pmtool/plugins/state.py`) calls `prefs.set_pref`
directly and is unaffected.

### 2a. `pmtool/routes/prefs.py`, `put_prefs`

Anchor: the end of the required-field loop,
`raise HTTPError(400, "field %r is required" % k, field=k)`. Insert after
the loop (before `project = body.get("project")`):

```diff
     for k in ("scope", "key", "value"):
         if k not in body:
             raise HTTPError(400, "field %r is required" % k, field=k)
+    if str(body["key"]).startswith("plugins."):
+        raise HTTPError(400, "pref keys starting with 'plugins.' are "
+                        "reserved: plugins are enabled and disabled with "
+                        "`pm plugin` or in Settings > Plugins", field="key")
     project = body.get("project")
```

A 400 with `field: "key"` (like the other bad-key answers of this route)
rather than a 403, so the board shows it next to the field.

### 2b. `pmtool/prefs_cli.py`, `cmd_prefs_set` and `cmd_prefs_unset`

Add a helper after `_parse_value` and call it first in both commands. A
`ValueError` is pm's user error: `pm: error: ...`, exit 2.

```diff
 def _parse_value(raw):
     ...
         return raw
 
 
+def _writable(key):
+    """Refuse the reserved ``plugins.`` keys (the plugin enable records)."""
+    if str(key).startswith("plugins."):
+        raise ValueError("pref keys starting with 'plugins.' are reserved: "
+                         "use `pm plugin enable|disable NAME`")
+
+
 def cmd_prefs_get(ctx, args):
```

```diff
 def cmd_prefs_set(ctx, args):
+    _writable(args.key)
     scope, project = _scope(ctx, args)
```

```diff
 def cmd_prefs_unset(ctx, args):
+    _writable(args.key)
     scope, project = _scope(ctx, args)
```

### 2c. Tests, `tests/test_storage.py`

In `TestPrefsAPI.test_errors`, after `self.put(["not", "an", "object"], 400)`:

```python
        for key in ("plugins.enabled", "plugins.disabled", "plugins.x"):
            for value in ({"evil": {}}, None):
                body = self.put({"scope": "global", "key": key,
                                 "value": value}, 400)
                self.assertEqual(body["field"], "key")
                self.assertIn("reserved", body["error"])
        self.put({"scope": "project", "project": "alpha",
                  "key": "plugins.disabled", "value": ["x"]}, 400)
        # Plugin settings (plugin.<name>.<key>) stay writable.
        self.put({"scope": "global", "key": "plugin.freeze.frozen",
                  "value": True})
        self.assertNotIn("plugins.enabled", self.get("/api/prefs")["prefs"])
```

In `TestPrefsCLI.test_get_set_unset`, after the `unknown project` check:

```python
        for argv in (("set", "--global", "plugins.enabled", "{}"),
                     ("set", "plugins.disabled", '["x"]'),
                     ("unset", "--global", "plugins.enabled")):
            code, _, err = self.run_pm("-p", "demo", "prefs", *argv)
            self.assertEqual(code, 2, argv)
            self.assertIn("reserved", err)
        code, out, _ = self.run_pm("-p", "demo", "--json", "prefs", "get")
        self.assertNotIn("plugins.enabled", json.loads(out)["prefs"])
        code, _, _ = self.run_pm("-p", "demo", "prefs", "set", "--global",
                                 "plugin.freeze.frozen", "true")
        self.assertEqual(code, 0)
```

`pm plugin enable/disable` and the Settings toggle keep working: their
tests (`tests/test_plugin_cli.py`, `tests/test_plugin_board.py`) write the
records through `pmtool.plugins.state`, not through these entry points.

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

