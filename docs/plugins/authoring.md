# Writing a pm plugin

A plugin is a directory with a `pm-plugin.json` manifest, optionally a
Python module with `setup(api)`, and optionally board files under
`static/`. It can add `pm` commands, react to committed events, refuse
merges and run starts, serve API routes and add things to the board. This
guide walks through the example plugin in `examples/plugins/hello/`; the
design and the reasons behind it are in `docs/plugins/design.md`.

Plugins are local code that runs as you, with your files and git access.
pm does not sandbox them (see [Trust](#trust)).

## 1. Start from the example

```
examples/plugins/hello/
  pm-plugin.json     the manifest: what the plugin is and what it provides
  plugin.py          setup(api): the command, the event hook, the route
  static/hello.js    the board module: a card chip, a command-menu entry, keys,
                     a page (/hello) and its header link
```

Copy it somewhere outside pm's own directories and rename it: the
directory name must equal the manifest's `name`
(`^[a-z][a-z0-9-]{1,31}$`).

What `hello` does:

| part | where | what |
| --- | --- | --- |
| `pm hello [NAME]` | `plugin.py`, `api.command` | prints how many new tasks it has greeted in the project |
| hook on `task_add` | `plugin.py`, `api.on_event` | appends each committed new task to `<pm home>/plugin-data/hello/greeted.jsonl` |
| `GET /api/x/hello/greeted` | `plugin.py`, `api.route` | the greeted tasks as JSON (`?project=` filters) |
| card chip | `static/hello.js`, `board.cardChip` | a "hello" chip on greeted tasks' cards |
| command-menu entry | `static/hello.js`, `board.command` | "Say hello" shows the count |
| keys | `static/hello.js`, `board.shortcut` and `board.goKey`; `provides.keys` | <kbd>Y</kbd> and <kbd>G</kbd> then <kbd>Y</kbd> say hello too |
| page and header link | `static/hello.js`, `board.page` and `board.navLink`; `provides.pages` | `/hello` lists the greeted tasks; a "Hello" link in the header where it has room, "Go to Hello" in the command menu |

## 2. Install, enable, check

Run these yourself, in a terminal (see [Trust](#trust) for why an agent
can't):

```
$ pm plugin add examples/plugins/hello      # copies it to <pm home>/plugins/hello/
$ pm plugin enable hello                    # pins its digest; it runs from now on
$ pm plugin doctor                          # mounts it and reports problems
$ pm task add try-it "Try the plugin"
$ pm hello Ada
Hello, Ada! 1 new task(s) greeted in servicepm.
```

- `pm plugin add PATH --enable` does both steps; `--link` symlinks the
  directory instead of copying it (handy while developing); `--replace`
  overwrites an installed copy.
- `<pm home>` is `$PM_HOME`, else the directory holding the DB
  (`~/.skillpm` by default; `pm home status` shows it).
- The enable record pins a digest of the plugin's files. After editing an
  installed (or linked) plugin it shows as `changed` and stops loading
  until you run `pm plugin enable NAME` again.
- `pm plugin list`, `pm plugin info NAME`, `pm plugin disable NAME`
  (`--this-project` for one project only) and `pm plugin remove NAME` work
  even when a plugin is broken: `pm plugin ...` never runs plugin code
  (except `doctor`, on purpose).
- A running board (`pm serve`) picks up enabling and disabling within a
  few seconds, without a restart. Settings > Plugins on the board can turn
  installed plugins on and off, but installing stays `pm plugin add`.

## 3. The manifest

```json
{
  "manifest": 1,
  "name": "hello",
  "version": "1.0.0",
  "description": "Example plugin: a command, an event hook, an API route and a board module with a page.",
  "pm": ">=0.2.0",
  "api": 1,
  "entry": "plugin.py",
  "provides": {
    "commands": ["hello"],
    "hooks": ["event:task_add"],
    "routes": [{"method": "GET", "path": "greeted"}],
    "static": ["hello.js"],
    "keys": ["y", "g y"],
    "pages": ["/hello"]
  }
}
```

The complete field reference is the tables in `docs/plugins/design.md`,
section 4 ("The manifest": fields, `provides` keys, the settings schema)
and section 10 (the `pm` and `requires` version-range grammar). The rules
that trip people up:

- `provides` is a contract. Registering anything in `setup` that isn't
  declared there (a command, an `event:<glob>` hook, a route's exact
  method and path, a runner) fails the plugin with a clear error.
  Declaring something you never register is fine.
- `static` and `css` paths are relative to `<plugin>/static/` and must
  exist; only declared files are served.
- `entry` is needed only if the plugin has Python. A plugin can be board
  files alone.
- Unknown fields are ignored with a warning in `pm plugin doctor`.
- `keys` lists the board keys your modules register: `"y"` for
  `board.shortcut({key: "y"})`, `"g y"` for `board.goKey({key: "y"})`.
  Nothing enforces it at run time; `pm plugin doctor` checks these (and
  the literal keys it finds in your modules) against the board's own, see
  [Keys](#keys).
- `pages` lists the board pages your modules add with `board.page()`:
  `"/hello"`, one lower-case path segment. The board server serves the
  board at a mounted plugin's pages; see
  [Pages and header links](#pages-and-header-links).

## 4. The Python side

`setup(api)` runs once per process, when the plugin mounts (in every `pm`
command, and in the board server). Keep it fast: it is on the start-up
path of every `pm` invocation, and `doctor` warns over 200 ms. `api` is a
`PluginAPI` (`pmtool/plugins/api.py`; design section 7):

| call | what |
| --- | --- |
| `api.command(name, func, help, configure=None)` | `pm <name>`. `func(ctx, args) -> (data, text)`: `data` is what `--json` prints, `text` the normal output. `configure(parser)` adds arguments. Raise `ValueError`/`KeyError` for user errors (`pm: error: ...`, exit 2) |
| `api.on_event(kinds, func, timeout=5.0)` | `func(hctx, event)` for each committed event whose kind matches (a kind, a glob like `sprint_*`, or a list) |
| `api.before_merge(func, ...)`, `api.before_run_start(func, ...)` | return `Veto("reason")` (from `pmtool.plugins`) to refuse; see design 7.2 |
| `api.route(method, path, func)` | `METHOD /api/x/<name>/<path>`; `func(req)` returns a JSON value (200) or `(status, value)`. `path` may have `{placeholders}` |
| `api.settings(conn, project)`, `api.set_setting(...)` | the settings declared in the manifest, stored as prefs `plugin.<name>.<key>` |
| `api.log(message)`, `api.data_dir`, `api.on_unmount(func)` | a line in the plugins log; `<pm home>/plugin-data/<name>/` for your files; cleanup |

Things to know:

- **Event hooks see committed events only**, after the command's output
  is written (CLI) or after the response is sent (board server), in the
  process that wrote the event. A command that fails and rolls back
  dispatches nothing. `event` is `{"id", "ts", "project", "task_id",
  "kind", "data"}`; `hctx.conn` is a fresh DB connection, opened on first
  use and closed after the hook. Events your hook logs are not dispatched
  again.
- **Write routes get the board's write guards for free**: a POST or PUT
  route you register is checked like every other board write (Host,
  Origin, the page token in `X-PM-Token`, JSON body, loopback clients
  only) before your `func` runs. Call it from your board module with
  `board.api`, which sends the token; a script or agent calling it with
  `curl` is refused with 403, as for the board's own routes.
- **Hooks run with a timeout** in a separate thread; a hook that is still
  running when the timeout is reached is no longer waited for, and from
  then on `hctx.conn` raises `HookCancelled` and refuses every statement.
- **Keep files out of the plugin directory**: write to `api.data_dir`.
  Writing into the plugin directory changes its digest and the plugin
  stops loading until it is re-enabled.
- **`conn` is a raw SQLite connection.** `ctx.conn` (a command),
  `hctx.conn` (a hook) and `req.conn` (a route) are standard-library
  `sqlite3` connections (`db.connect()`'s `db.Connection`, with rows as
  `sqlite3.Row`) on the one database every `pm` process and the board
  share. You can rely on: the WAL journal (readers never block the
  writer), a busy timeout of 10 s (`db.BUSY_TIMEOUT_S`: a write waits
  that long for the write lock), foreign keys on, and the schema already
  migrated. Prefer the `api.*` calls and the storage functions of
  `docs/storage.md` to raw SQL: the tables can change between releases,
  the functions are what stays. When you must read and then write (a
  claim, a counter), do both inside `db.write_tx(conn)`, which takes the
  write lock before the block reads; for several reads that must agree,
  use `db.read_tx(conn)` (one snapshot); see `docs/storage.md`, "Making a
  claim atomic". Don't: hold a transaction open across slow work (a
  subprocess, network, a long loop: every other writer waits behind it,
  and a hook's timeout doesn't release it), change the schema (`CREATE`,
  `ALTER`, `DROP`, `PRAGMA user_version`: keep your own data in
  `api.data_dir` or the plugin settings), change the connection's
  settings (`PRAGMA journal_mode`, `busy_timeout`, `foreign_keys`), or
  close a connection you were given (pm closes it).
- **Depend on the API, not on pm internals.** `PluginAPI`, `HookContext`,
  `Request`, `Veto`, the `ctx` of a command and the storage functions of
  `docs/storage.md` are what stays stable; importing other `pmtool`
  modules works but may break with a pm upgrade.

## 5. The board side

Every file in `provides.static` is an ES module served at
`/x/<name>/<file>`; the board imports it after its own modules and calls
its `mount(board)` export. Files in `provides.css` are added as
stylesheets; scope their selectors under `[data-plugin="<name>"]` or
`.plugin-<name>` and use the board's CSS custom properties: no colour,
font, font size, radius or shadow written by hand, so the board's themes
restyle your plugin too (the built-in plugins are held to this by
`tests/test_themes.py`).

A plugin cannot ship a theme. Its stylesheets are added after the page has
loaded, so a theme from a plugin would paint the default theme first and
then switch; a theme is one data file in `pmtool/static/themes/` instead
([docs/design/themes.md](../design/themes.md), Plugins).

```js
export function mount(board) {
  board.cardChip(function (task) { return task.priority === "P0" ? "urgent" : null; });
  board.command({ title: "Say hello", run: function () { window.alert("hello"); } });
}
```

`board` is documented in `docs/plugins/design.md`, section 7.4a ("Board
API"), and at the top of `pmtool/static/plugins.js`. In short:

| member | what |
| --- | --- |
| `board.api(method, path, body)` | a promise of the JSON of `/api/x/<name>/<path>` (rejects with the server's error message); writes carry the page token for you |
| `board.onEvents(fn)` | `fn(events)` with each poll's new events |
| `board.command(spec)` | a command-menu row `{title, run(ctx), keywords?, hint?, when?(ctx)}`; `ctx.task` is the selected task |
| `board.shortcut(spec)` | `{key, title, run(e)}`: one lower-case letter or digit; the board's own keys win (see [Keys](#keys)) |
| `board.goKey(spec)` | `{key, title, run()}`: <kbd>G</kbd> then that letter, listed in the G hint; throws if the board (or another plugin) has the letter |
| `board.reservedKeys()` | `{keys: [{key, where}], go_keys: [{key, what}]}`: the board's own keys (also in `GET /api/plugins` as `reserved_keys`) |
| `board.cardChip(fn)` | `fn(task)` returns `null`, a text or `{text, title, className?, label?, row?}`; applied on each board render |
| `board.detailSection(spec)` | `{title, render(box, task)}`: a section of the task sheet |
| `board.sprintStrip(fn)` | `fn(sprint, inSquad)` after each render of the sprint strip |
| `board.onRender(fn)`, `board.refresh()` | `fn()` after each board render (one added after the board rendered, as from `mount`, also runs once at once for the board already drawn) / re-apply the card chips now |
| `board.settingsSection(spec)` | `{title, build(box), render?(box)}` under Settings > Plugins |
| `board.page(spec)` | `{path, title, render(box)}`: a page of its own at one of `provides.pages` (see [Pages and header links](#pages-and-header-links)) |
| `board.navLink(spec)` | `{title, href}`: a link in the header's views; from 1024 px the header makes room for it on every view |
| `board.name`, `board.el`, `board.enc`, `board.state`, `board.findTask` | the plugin's name and the board's DOM and state helpers |

An `onRender` hook runs on every page, but a panel it puts in `main .wrap`
shows on board views only: the other pages (Squads, Inbox, Triage,
Insights, Roadmap, Settings, plugin pages) hide every child of `main .wrap`
but their own section.

Every registration returns an `off()` function, and all of them are
removed when the plugin is disabled or fails, so `mount` doesn't need to
return an `unmount` unless it holds other resources (timers, listeners on
`document`). Build DOM with `board.el` and `textContent`, never
`innerHTML` (task titles and notes are user text). The board's CSP
(`default-src 'self'`) allows only same-origin scripts, styles and
requests, so a module can't load code or call services elsewhere.

### Keys

The board's own keys come first: a plugin's `board.shortcut` runs only
when the board leaves the key alone, so a key the board uses on a focused
card (for example <kbd>I</kbd>, pin the peek) or on a page (<kbd>H</kbd>,
snooze in the Inbox) doesn't reach the plugin there. The list is derived
from the shortcuts dialog (`pmtool/static/shortcuts/*.html`,
`pmtool/plugins/keys.py`): `board.reservedKeys()` and `GET /api/plugins`'s
`reserved_keys` give each plain key with the dialog sections it works in,
and the letters taken after <kbd>G</kbd>. A plugin shortcut on one of them
logs a console warning and says where it doesn't work in the shortcuts
dialog; `pm plugin doctor` reports it as a `key_clash` problem.
`board.goKey` refuses a taken letter.

### Pages and header links

A plugin can have pages of its own, as `/inbox` and `/insights` are the
board's:

```js
board.page({ path: "/hello", title: "Hello", render: function (box) {
  box.append(board.el("p", null, "Hi there"));
} });
board.navLink({ title: "Hello", href: "/hello" });
```

- **Declare the path** in `provides.pages` (`["/hello"]`). The board
  server serves the board (`index.html`) at the pages of mounted plugins,
  so the page opens from the address bar, a reload or a bookmark; opened
  that way it says "Loading…" until your module mounts, and that the page
  is not available if it never does. `board.page()` throws for a path
  that isn't declared.
- **Don't shadow the board.** A path the board has itself (`/`,
  `/squads`, `/squad`, `/settings`, `/triage`, `/inbox`, `/insights`,
  `/api`, `/x`, `/css`, ...: `pmtool/plugins/pages.py` `builtin_paths()`)
  is not served, isn't listed in `GET /api/plugins`'s `pages` and is
  refused by `board.page()`; `pm plugin doctor` reports it as a
  `page_clash` problem, and also a page two plugins declare (the first to
  mount keeps it).
- **What the page gets.** While it shows, the board hides its own parts
  (the sprint strip, the lanes, the search and filter row, the board
  pickers and Needs you: one rule for every plugin page,
  `html.view-plugin` in `css/600-plugin-pages.css`); the header keeps the
  project picker and the views. `render(box)` runs each time the page
  opens, into an emptied box under an `h2` of your `title`, which takes
  focus; the tab title becomes "TITLE · SkillPM". Polls don't re-run it:
  update the box yourself from `board.onEvents`. "Go to TITLE" joins the
  command menu.
- **The header link** (`board.navLink`) joins the views after Board,
  Squads and Insights and follows the header's rule for view links
  (`docs/design/direction.md`, Header, "View links first";
  `static/nav-room.js`): it never pushes the header onto a second row.
  From 1024 px it shows on every view in the same place. On a full row
  (the board's) the header's later items give way for it first, such as
  labels, the page buttons' words, the mode switch and Show closed. Only if they
  can't make room is it hidden, and then "Go to TITLE" in the command
  menu is the way there. With one plugin link that never happens at
  1024 px and up; a second or third link may be hidden at 1024 px.

Three built-in plugins are complete examples of board modules:
`pmtool/plugins/builtin/burnup/` (the sprint strip's burn-up graph),
`pmtool/plugins/builtin/gitlinks/` (the cards' git chips and the task
sheet's Code section) and `pmtool/plugins/builtin/kb/` (the knowledge
base: a page with its header link, write routes, and the task sheet's
Knowledge section; a main module that imports helper modules with
relative paths).

## 6. Testing a plugin

Tests never touch the real database or your installed plugins: point
`PM_DB` and `PM_HOME` at a temp directory. The fixtures in
`tests/test_plugin_support.py` do that for you:

- `PluginTestCase` sets `PM_DB` and `PM_HOME`, gives you `self.user` (the
  user plugin dir), `self.repo`, `self.marks` (a dir for side-effect
  files), `self.kernel()` (a `Kernel` over the temp dirs) and
  `self.read_log()`, and resets the kernel and the imported plugin
  modules afterwards.
- `make_plugin(base, name, code, **manifest_fields)` writes a plugin
  directory (handy for small inline test plugins).
- `tests/test_plugin_board.py`'s `BoardPluginTestCase` adds a real board
  server on port 0 and HTTP helpers (`self.json`, `self.request`,
  `self.rows()`).

`tests/test_plugin_example.py` is a complete example: it copies `hello`
into the temp user dir, enables it with `pmtool.plugins.state.enable`,
runs `cli.main([...])` in process, checks the hook after a `pm task add`,
calls the route on a real server, and runs the install steps with the real
`bin/pm`. For that last part, set `PM_PLUGIN_TRUST=1` and remove the agent
markers `CLAUDECODE`, `ANTIGRAVITY_AGENT`, `CODEX_THREAD_ID` and `PM_AGENT`
from the environment: `PM_PLUGIN_TRUST=1` replaces the terminal check of
`pm plugin add|enable` (for tests and your own scripts, and only when
`PM_DB` is not your real database) but never overrides an agent marker
(`plugin_trust.AGENT_ENVS` in `pmtool/plugin_trust.py`).
`tests/test_plugin_example_freeze.py` does the same for the `freeze`
example (`examples/plugins/freeze/`, a vetoing `before_merge` hook with
project settings; design section 11).

Copy a plugin before importing it in tests (as `pm plugin add` does):
importing it in place writes `__pycache__` into your source tree.

## 7. Trust

- Nothing runs until you add **and** enable it. A plugin directory in a
  repository (`<repo>/.pm/plugins/<name>/`) only shows up as `available`;
  cloning or checking out code never runs a plugin.
- `pm plugin add` and `pm plugin enable` refuse when an agent marker
  (`CLAUDECODE`, `ANTIGRAVITY_AGENT`, `CODEX_THREAD_ID` or `PM_AGENT`) is
  set or stdin or stdout is not a terminal, so an agent with `Bash(pm *)` can't install
  or enable code on your behalf. There is no flag to skip it; run the
  command yourself (in Claude Code, prefix it with `!`). `disable`,
  `remove`, `list`, `info` and `doctor` always work.
- The enable records are the prefs `plugins.enabled` and
  `plugins.disabled`; `pm prefs set|unset` and `PUT /api/prefs` refuse
  them. Plugin settings (`plugin.<name>.<key>`) stay writable.
- The digest pin means a changed plugin stops loading until you enable it
  again.

### Plugins built from a suggestion

Insights can suggest a plugin for work the project keeps repeating
(`pm insights plugins`; the design is
`docs/spikes/plugin-suggestions.md`). When you choose **Create it**, pm
files one task, `plugin-<name>`, for the PM to plan; its brief tells the
worker to build a project plugin in `.pm/plugins/<name>/` (a
`pm-plugin.json` and a `plugin.py`, as in this guide) and never to run
`pm plugin add` or `pm plugin enable` or write a `plugins.*` pref.

The plugin arrives disabled:

- `pm merge` of that task reads `.pm/plugins/<name>/pm-plugin.json` from
  the merge commit with git, as JSON only (nothing in the folder is
  checked out, imported or run), and logs a `plugin_suggestion` event
  `{action: "arrived", id, plugin, version, digest, task}`. The digest is
  the one `pm plugin enable` will pin, so you can check that what you
  read is what you enable. The merge line says what arrived and how to
  read it; the Activity feed says "The plugin NAME arrived; it is not
  enabled". With no manifest in the merge, `pm merge` prints a warning
  and still merges. A merge into a squad branch records nothing (the
  plugin is not on the base branch yet).
- Nothing is registered: no `plugins.enabled` record, no
  `plugins.disabled` entry. The plugin is `available`, origin `project`,
  in `pm plugin list`, like any plugin committed to a repository.
- To use it, read `.pm/plugins/<name>/`, then run `pm plugin enable
  <name>` in a terminal in the repository. As always, agents are refused.
  Settings > Plugins from suggestions lists the arrived plugins you have
  not enabled yet, with that command, their task and the suggestion's
  evidence; `pm insights plugins` shows "arrived (not enabled until you
  run pm plugin enable NAME)" and, once you have, "enabled on DATE".
- The detectors offer a command, a check (a before-merge or
  before-run-start veto) and a board panel. They never offer a test
  runner or a model runner (pm has no call site for `boot.test_runner`
  or `boot.model_runner` yet) or a veto that needs more than 120 seconds;
  a plugin of another kind that a worker builds on such a task arrives
  the same way, with nothing special.

## 8. Safe mode

`PM_NO_PLUGINS=1` (environment) or `pm --no-plugins <command>` (one
command) runs pm with no plugin loaded and says so on stderr. Use it when a
plugin gets in the way: its commands disappear, its hooks and vetoes don't
run. `pm plugin doctor` under `PM_NO_PLUGINS=1` only resolves, without
importing anything. The board server started with `PM_NO_PLUGINS=1`
serves no plugin routes or files and reports `safe_mode: true` in
`GET /api/plugins`.

## 9. When something fails

A broken plugin is reported and skipped; pm and the board carry on.

- **`pm plugin doctor`** mounts everything enabled and reports load
  errors (import errors, exceptions in `setup`, undeclared registrations),
  `changed` and `incompatible` plugins, missing or out-of-range
  dependencies, command conflicts, board keys the board uses itself
  (`key_clash`) and pages that are the board's own or another plugin's
  (`page_clash`). It exits 1 when it finds a problem;
  `--log` always shows the tail of the log.
- **`pm plugin list`** shows each plugin's status (`mounted`, `failed`,
  `blocked`, `changed`, `invalid`, ...) and **`pm plugin info NAME`** its
  last error.
- **The plugins log**, `<pm home>/plugins/plugins.log`, has the
  tracebacks (they never reach command output or HTTP clients) and your
  `api.log` lines.
- **A command that crashes** prints `pm: error: plugin NAME crashed in
  command X: TypeError: ...` and exits 2.
- **A hook that raises or times out** is logged and recorded as a
  `plugin_error` event (`{plugin, point, error}`) that shows in the
  board's Activity feed; the command's result is unaffected. A raising
  before hook allows the merge unless it was registered with
  `on_error="deny"`. Refusals are `plugin_veto` events.
- **A route that raises** answers 500 `{"error": "plugin NAME failed in
  route GET /path: TypeError", "plugin": NAME}`; `KeyError` is a 404 and
  `ValueError` a 400, with your message.
- **A board module that fails** to import, or whose `mount` or callback
  throws, shows a banner on the board ("Plugin NAME failed (...). The
  board works without it.") linking to Settings > Plugins; details are in
  the browser console. A card chip function that throws is dropped until
  the plugin reloads.
