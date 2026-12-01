# Plugin system for pm: design

Status: design for squad `plugins` (tasks: kernel, CLI, hooks, board). It
describes code that does not exist yet. Where it names existing code
(`pmtool/cli.py`, `pmtool/db.py`, ...) it refers to the code as of the v7
storage merge (`2f00c57`).

The short version: a plugin is a directory holding a `pm-plugin.json`
manifest and a Python module with `setup(api)`. A small kernel
(`pmtool/plugins/kernel.py`) discovers plugins in three places, mounts the
enabled ones in dependency order, and records everything each one registers
so it can unmount it again. Plugins add CLI commands, react to committed
events, veto merges and run starts, serve API routes and board modules, and
provide model and test runners. Every call into plugin code is guarded: a
broken plugin is reported and skipped, never a broken `pm`.

## 1. Goals and non-goals

### Goals

1. **Extend pm without editing core files.** Today a new command means a
   line in `cli.PLUGINS`, a new API route means edits to `_api_get`,
   `_route_exists` and `_allow_header` in `server.py`, and a board module
   means edits to `index.html` and `app.js`. Parallel squads keep colliding
   on exactly those lists. A plugin touches none of them.
2. **A broken plugin never breaks pm or the board.** Bad manifest, import
   error, exception in `setup`, crashing or hanging hook, failing route,
   throwing JS module: each is contained and reported (`pm plugin list`,
   `pm plugin doctor`, `<pm home>/plugins/plugins.log`, a board banner).
   `PM_NO_PLUGINS=1` is a safe mode that loads nothing.
3. **Explicit trust.** Plugins are local code run as the user. Nothing runs
   until the user adds and enables it; nothing is enabled because it
   appeared in a repository.
4. **Removable and replaceable, not only additive.** Plugins mount and
   unmount at runtime (the long-running board server re-syncs without a
   restart), declare dependencies, and can replace another plugin
   (`replaces`), so built-in features can later move out of core.
5. **Standard library only**, like the rest of pm. Manifests are JSON,
   versions are compared by a tiny parser, no `packaging`, no `jsonschema`.
6. **The event log stays the integration bus.** Plugins observe the same
   `events` rows the board and the PM read; they don't get a second channel.
7. **Claude-Code-style `hooks.json` files keep working** through a
   built-in bridge plugin.

### Non-goals (v1)

- No marketplace, registry or network install. `pm plugin add` takes a
  local path; discovery is by convention (directories).
- No sandbox or permission system. A plugin can do anything the user can.
  The trust model is about *who decided to run it*, not about confining it.
- No plugin-owned DB migrations. Plugins keep state in prefs
  (`plugin.<name>.*`) or in their data dir. A plugin that needs tables waits
  for a later design (it would append a migration, per `docs/storage.md`).
- No overriding or wrapping of core commands (`task`, `merge`, ...) and no
  adding options to existing parsers. Plugins add new top-level commands
  only. Vetoing hooks cover the "stop this" cases.
- No enabling plugins from the board. Trust decisions happen in the CLI.
- No hot reload inside one CLI invocation (it lives for milliseconds).
- No new event kinds for plugin bookkeeping in v1 (each kind needs a feed
  sentence in `static/feed.js`, owned elsewhere; see open questions).

## 2. Layout

```
pmtool/plugins/__init__.py        public names: Veto, PluginError, API_VERSION
pmtool/plugins/boot.py            never-raising facade the core calls into
pmtool/plugins/manifest.py        load + validate pm-plugin.json (no imports)
pmtool/plugins/kernel.py          discover, resolve, mount, unmount, dispatch
pmtool/plugins/state.py           enable/disable records (prefs), digests
pmtool/plugins/api.py             PluginAPI, HookContext, Request objects
pmtool/plugins/hooks.py           event observer + flush, before hooks (7.2)
pmtool/plugins/builtin/<name>/    plugins shipped with pm (hooks-bridge, ...)
pmtool/plugin_cli.py              `pm plugin ...`
examples/plugins/freeze/          the minimal plugin of section 11
examples/plugins/hello/           the example of docs/plugins/authoring.md
tests/test_plugin_*.py            kernel, manifest, CLI, hooks, server tests
```

`boot.py` imports nothing from `pmtool` at module level and wraps every
public function in `try/except Exception`, logging to the plugins log. The
core only ever calls `boot.*`, so even a bug in the kernel itself cannot
take `pm` down: the worst case is "no plugins this run".

Naming note: `cli.PLUGINS` already exists and lists the *built-in command
modules* (`pmtool.gc`, `pmtool.runs_cli`, ...). It is unrelated to this
system; this doc never means that list when it says "plugin" (see open
questions for a rename).

## 3. Where plugins live

The kernel looks in three places. Each subdirectory that contains a
`pm-plugin.json` is a candidate; the directory name must equal the
manifest's `name`.

| origin | directory | trusted by default | default enabled |
|---|---|---|---|
| `builtin` | `pmtool/plugins/builtin/<name>/` | yes (ships with pm) | if the manifest says `"default_enabled": true` |
| `user` | `<pm home>/plugins/<name>/` | after `pm plugin add` + `enable` | no |
| `project` | `<repo root>/.pm/plugins/<name>/` | never; enable pins a digest | no |

`<pm home>` follows the rule `server.state_dir()` already uses: `$PM_HOME`
if set, else the directory holding the DB (`db.db_path().parent`,
`~/.skillpm` by default; `pmtool/home.py` resolves it). So with a test `PM_DB`, plugins live next to
the test DB. Plugin data (caches, files a plugin writes) goes in
`<pm home>/plugin-data/<name>/`, never inside the plugin directory, so the
plugin's digest stays stable. `api.data_dir` creates it on first use.

`<repo root>` is `gitops.repo_root(ctx.repo)` in the CLI. The board server
has no single repo, so for project plugins it uses the absolute path pinned
in the enable record (section 5).

The same name may exist in several origins. Listing shows all of them; only
the one pinned by the enable record (or the built-in, if no record) mounts.

Discovery reads directories and JSON only; it never imports plugin code.
`pm plugin list` therefore works even when every plugin is broken.

## 4. The manifest: `pm-plugin.json`

### Fields

| field | type | required | meaning |
|---|---|---|---|
| `manifest` | int | yes | manifest schema version; the kernel supports `1` |
| `name` | string | yes | `^[a-z][a-z0-9-]{1,31}$`; equals the directory name |
| `version` | string | yes | the plugin's own version, dotted numbers (`1.2.0`) |
| `description` | string | yes | one line, at most 200 characters |
| `pm` | string | yes | pm version range, e.g. `">=0.2.0,<0.4"` (section 10) |
| `api` | int | yes | plugin API version the code is written for; kernel supports `1` |
| `entry` | string | if any Python is provided | path (relative, inside the plugin dir) of the module with `setup(api)`; a package's `__init__.py` is fine |
| `requires` | object | no | `{plugin-name: version-range}` that must be mounted first |
| `replaces` | list | no | plugin names this one stands in for (section 9) |
| `default_enabled` | bool | no | honoured for origin `builtin` only |
| `provides` | object | no | the declared surface, below |
| `settings` | object | no | settings schema, below |

`provides` keys (all lists; omitted = empty):

| key | items | registered by |
|---|---|---|
| `commands` | top-level command names (`[a-z][a-z0-9-]*`) | `api.command(...)` |
| `hooks` | `"event:<kind glob>"`, `"before_merge"`, `"before_run_start"` | `api.on_event`, `api.before_merge`, `api.before_run_start` |
| `routes` | `{"method": "GET"/"POST"/"PUT", "path": "a/b"}` | `api.route(...)` |
| `static` | board ES modules, paths relative to `<plugin>/static/` | declarative, no Python |
| `css` | stylesheets, paths relative to `<plugin>/static/` | declarative |
| `model_runners` | runner names (`^[a-z0-9._-]{1,32}$`, as `models._RUNNER_RE`) | `api.model_runner(...)` |
| `test_runners` | runner names (same pattern) | `api.test_runner(...)` |
| `keys` | board keys the modules register: `"y"` (`board.shortcut`) or `"g y"` (`board.goKey`) | declarative; `pm plugin doctor` checks them against the board's own keys (`pmtool/plugins/keys.py`) |
| `pages` | board pages the modules add with `board.page()`: `"/hello"` (one lower-case path segment) | the server serves the board (`index.html`) there while the plugin is mounted; a path the board has itself is not served and `pm plugin doctor` reports a `page_clash` (`pmtool/plugins/pages.py`) |

`provides` is a contract, enforced both ways: registering something not
declared raises `PluginError` inside `setup` (so the plugin fails to mount,
with a clear message), and `pm plugin list` can show what a plugin does
without importing it. Declared commands are also checked for collisions
before import.

### Settings schema

A deliberately small subset of JSON Schema, one entry per setting:

```json
"settings": {
  "frozen": {"type": "boolean", "default": false, "scope": "project",
             "description": "Refuse merges in this project"},
  "max_open": {"type": "integer", "default": 5, "minimum": 1, "maximum": 50},
  "channel": {"type": "string", "default": "", "max_length": 80},
  "mode": {"type": "string", "enum": ["warn", "block"], "default": "warn"}
}
```

- Keys: `^[a-z0-9_-]{1,32}$`, and the pref key (`plugin.<name>.<key>`, or
  `plugins.<name>.<key>` for a trusted one) at most 64 characters (the
  `prefs.KEY_RE` limit); the manifest check enforces both.
- `type`: `string`, `boolean`, `integer`, `number`, `array`, `object`.
  Optional: `default` (required for non-`string` types), `enum`, `minimum`,
  `maximum`, `max_length`, `description`, `scope` (`global`, `project` or
  `both`, default `both`), `trusted` (boolean: the setting decides what
  code runs; see "Trust-gated settings" in section 5) and `set_with` (the
  command that changes it, shown when `pm prefs` refuses it).
- Values are stored as prefs `plugin.<name>.<key>` (trusted ones as
  `plugins.<name>.<key>`) with `prefs.set_pref`,
  so they get the prefs rules for free: JSON, at most 16 KiB, project
  overrides global (`prefs.get_prefs` merges), `pref_set`/`pref_unset`
  events. A stored value that fails the schema is ignored (default used)
  and reported by `pm plugin doctor`; it never raises in the plugin.

### Example manifest (every field)

```json
{
  "manifest": 1,
  "name": "release-train",
  "version": "1.3.0",
  "description": "Batch reviewed tasks into scheduled release merges.",
  "pm": ">=0.2.0,<0.4",
  "api": 1,
  "entry": "release_train/__init__.py",
  "requires": {"hooks-bridge": ">=1.0"},
  "replaces": [],
  "provides": {
    "commands": ["train"],
    "hooks": ["event:merge", "event:status", "before_merge"],
    "routes": [
      {"method": "GET", "path": "status"},
      {"method": "POST", "path": "depart"}
    ],
    "static": ["train.js"],
    "css": ["train.css"],
    "model_runners": [],
    "test_runners": ["pytest-summary"]
  },
  "settings": {
    "window": {"type": "string", "default": "17:00", "scope": "project",
               "description": "Daily departure time (local)"},
    "hold_p0": {"type": "boolean", "default": true,
                "description": "Never hold P0 tasks for the train"}
  }
}
```

## 5. Enable/disable state and trust

### Records (prefs)

State lives in the `prefs` table through the real API in `pmtool/prefs.py`
(`set_pref(conn, scope, key, value, project=None)`, `get_pref`,
`list_prefs`, `unset_pref`). Two keys:

- `plugins.enabled` (scope `global`): a JSON object
  `{name: {"origin", "path", "digest", "version", "enabled_at"}}`.
  `path` is the absolute plugin directory, `digest` is
  `"sha256:<hex>"` over the directory (below), `enabled_at` is `db.now()`.
  Built-in plugins with `default_enabled` need no record.
- `plugins.disabled` (scope `global`, or `project` for one pm project): a
  JSON list of names. It wins over both `default_enabled` and
  `plugins.enabled`. `pm plugin disable NAME --project` writes the project
  layer, which lets one project opt out of a globally enabled plugin.

Both are read once per process with `prefs.list_prefs(conn, "global")` (and
`list_prefs(conn, "project", project)` when a project is known). ~300 bytes
per record keeps us far below the 16 KiB value cap for any sane number of
plugins. Writes go through `prefs.set_pref`, so they log `pref_set` and show
in the feed with no new event kind.

The kernel never creates the DB just to read plugin state: if
`db.db_path()` does not exist yet, only default-enabled built-ins mount.

### Digest pinning

`digest` = sha256 over the sorted relative paths and contents of every file
in the plugin directory, skipping dotfiles and `__pycache__` (the same walk
as `server.code_fingerprint`), capped at 2 MiB of content (bigger: refuse to
enable). At mount time the kernel recomputes it; a mismatch puts the plugin
in state `changed` and it does not mount until `pm plugin enable NAME` is
run again. This matters most for project plugins (a `git pull` can change
them) but applies to user plugins too. Built-ins are not hashed.

### Trust rules

1. Plugins are local code run as the user, with the user's files, keys and
   git access. pm does not sandbox them.
2. **Explicit add, explicit enable.** `pm plugin add PATH` copies a
   directory into `<pm home>/plugins/<name>/` (refusing to overwrite unless
   `--replace`) and does *not* enable it unless `--enable` is passed.
   `pm plugin enable NAME` writes the record. Project plugins are never
   copied; enabling one pins its path and digest.
3. **Never auto-enabled from a repo.** A `.pm/plugins/` directory only makes
   plugins show up as `available` in `pm plugin list`, with origin
   `project` and the repo path. Cloning or checking out a branch runs
   nothing.
4. **Agents don't grant trust.** Workers and squad leads are allowed
   `Bash(pm *)`, so the trust-granting commands (`pm plugin add|enable`,
   the hooks-bridge's `pm hooks add`) refuse unless the user runs them at a
   terminal, with a message telling the user to run it themselves.
   `list`, `info`, `doctor` and `pm hooks list` always work;
   `disable`, `remove` and `pm hooks remove` work for the user (no
   terminal needed) and
   refuse under an agent marker (`plugin_trust.agent_problem`): turning a
   plugin off is the user's choice too, and an agent that turned off the
   built-in `kb` hid the knowledge base from every later brief
   (qa-bug-kb-agent-can-turn-kb-off). (Open question 9.) The exact check is
   `plugin_trust.trust_problem` (see "The trust check" below).
5. **The board can't grant trust.** `PUT /api/prefs` refuses keys in the
   reserved `plugins.` namespace (open question 7), which holds the enable
   records and the trust-gated settings. The board may later toggle a
   plugin the user already trusted, under the rule in "The board and
   trust" below, and nothing more.
6. `pm plugin list` always shows `name`, `version`, `origin`, `path`,
   `state` and a one-line `provides` summary, so the user can see what is
   running and from where.

### The trust check

`pmtool/plugin_trust.py`, `trust_problem()`, in this order:

1. A host agent marker set (`plugin_trust.HOST_AGENT_ENVS`: `CLAUDECODE`,
   `ANTIGRAVITY_AGENT` or `CODEX_THREAD_ID`): refused (a Claude Code,
   Antigravity or Codex session is running pm). Secret masking reads the
   same markers (`plugin_trust.AGENT_ENVS`, `text_mask.agent_env`).
2. `PM_AGENT` set: refused. `squad_runtime.lead_env` puts `PM_AGENT=1`
   into the environment of every agent process pm starts (squad leads,
   `pm worker` runs, the request assistant: all three build their env
   with it), and their children inherit it. It exists because those
   environments drop the host markers (so the child isn't mistaken for the
   parent host session), which left "no terminal" as the only signal.
3. Otherwise stdin **and** stdout must both be terminals.
   `PM_PLUGIN_TRUST=1` skips this step only when pm is not using the real
   database: `PM_DB` is set and names another file (compared with
   `os.path.samefile`, so a symlink or hard link to the real DB counts as
   the real DB), and pm's home (`PM_HOME`, else the DB's directory: where
   user plugins are installed) isn't the real home. The real DB is
   `~/.skillpm/pm.db`, the older `~/.servicepm/pm.db` and `~/.claude/pm/pm.db`, or where `pm home
   migrate --to` moved it (`home.default_db_paths`), under both `$HOME` and
   the home directory from the password database. So tests and temp databases can grant trust from a
   script, and the real database can never get trust granted without a
   terminal, whatever the environment says.

Nothing overrides 1 or 2, and there is no command-line flag.

### Trust-gated settings

Some settings decide what code runs: the hooks-bridge's `files` lists the
`hooks.json` files whose commands it runs. Writing one is granting trust,
so a manifest marks such a setting `"trusted": true` (optionally with
`"set_with"`, the command that changes it, used in refusal messages):

- It is stored as `plugins.<name>.<key>` (in the reserved namespace,
  `manifest.setting_pref_key`) instead of `plugin.<name>.<key>`, so `pm
  prefs set|unset` and `PUT /api/prefs` refuse it (403). The refusal says
  which command to run, e.g. "plugins.hooks-bridge.files is a trust-gated
  setting of plugin hooks-bridge (it decides what code runs), so only you
  can change it: run `pm hooks add|remove PATH` yourself in a terminal".
  The old `plugin.<name>.<key>` key of an installed plugin's trust-gated
  setting is refused the same way.
- Only the plugin writes it, with `api.set_setting`, from its own command,
  which must call `plugin_trust.trust_problem()` first when the change
  makes more code run (`pm hooks add` does; `pm hooks remove` checks only
  `plugin_trust.agent_problem()`, as `pm plugin disable` does). pm has no
  generic "set a plugin setting" command.
- Migration: a value stored under the old `plugin.<name>.<key>` key is
  ignored (`pm plugin doctor`/`info` note it) and moved to the new key by
  the next `pm plugin enable NAME`, which is trust-checked and prints the
  value it moved so the user can check it (`plugin_trust.migrate_settings`;
  a value already at the new key wins and the old one is dropped).

### The board and trust

The board may get a Settings control to turn an already-added plugin on or
off: that is the user acting in their own browser. Any such route (none
exists yet) must follow this rule:

- It only toggles `plugins.disabled` (global or one project's), with
  `state.disable`/`state.undisable`. It never writes `plugins.enabled`
  (no new record, no re-pin), never installs or removes a plugin, never
  writes a trust-gated setting, never calls `migrate_settings`.
- "Enable" works only for a plugin the user already trusted from a
  terminal: it has a record in `plugins.enabled` whose digest still
  matches (state isn't `changed`), or it is a `default_enabled` built-in.
  Anything else is refused (4xx) with a message naming `pm plugin enable
  NAME`.
- It is a write route, so the server's Origin check applies; it also
  requires the `Origin` header to be present (browsers send it on
  `fetch` writes) and loopback clients only (`guard=`).
- Its tests use `tests/plugin_trust_asserts.py`:
  `BoardTrustAssertions.assert_board_cannot_grant_trust(request, dbfile,
  trusted_keys, toggle, added, not_added)` checks the prefs API refusals,
  that a never-enabled plugin can't be enabled, that a cross-origin write
  is refused, that disable/enable round-trips only through
  `plugins.disabled`, and that no enable record or trust-gated setting
  changed (`trust_snapshot`).

The worst a script that can reach the board can do through it is turn
back on a plugin the user had trusted and then disabled.

### What this does and doesn't protect against

Plugins and hook commands are local code run as the user, and so is every
agent pm starts. These checks stop accidents and casual bypass: an agent
running `pm plugin enable`, `pm hooks add` or `pm prefs set` because it
seemed helpful, or a web page posting to the board. They do not stop a
determined local process running as the user, which can:

- edit the real database (`~/.skillpm/pm.db`) with `sqlite3` (the enable records and
  trust-gated settings are ordinary rows), or edit a plugin's files and
  re-pin nothing (the digest check catches that one: the plugin stops
  mounting until re-enabled);
- unset `PM_AGENT` and the host markers (`CLAUDECODE`,
  `ANTIGRAVITY_AGENT`, `CODEX_THREAD_ID`), which is why step 3 exists;
- give `pm` a pseudo-terminal (`script -q /dev/null pm plugin enable X`
  makes stdin and stdout terminals), or edit `~/.zshrc` and wait;
- edit pm's own code.

None of that is something pm can prevent from inside the same user
account; the defence there is the agent's own permission settings (what
its Bash tool may run). Running `pm` through Claude Code (even with `!`)
may not give it a terminal: then run the command in a terminal window.

States shown by `pm plugin list`: `available` (found, not enabled),
`enabled` (record present, will mount), `mounted`/`failed`/`blocked`
(after a load; `blocked` = a dependency is missing, disabled or failed),
`changed` (digest mismatch), `invalid` (bad manifest), `incompatible` (pm
or API version), `replaced` (another enabled plugin `replaces` it),
`disabled` (in `plugins.disabled`), `unmounted` (unmounted at runtime by
`kernel.unmount`). A `requires` version mismatch is `blocked` too. The last
load outcome per plugin is
kept in `<pm home>/plugins/status.json`, rewritten only when it changes.

## 6. The kernel

### Lifecycle

```
discover -> validate manifests -> resolve -> load -> mount  ...  unmount
```

1. **Discover**: scan the three directories (section 3). JSON only.
2. **Validate** (`manifest.load(path) -> Manifest`, raises
   `ManifestError`): schema, name/dir match, `pm` and `api` compatibility,
   settings keys, `provides` shapes, static/css files exist under
   `static/`, entry path stays inside the directory.
3. **Resolve**: the wanted set = default-enabled built-ins + `plugins.enabled`
   records - `plugins.disabled` - `replaced`; check digests; check
   `requires` (present in the wanted set, version in range); order
   topologically (Kahn's algorithm, ties broken by name, so the order is
   deterministic). Every plugin in a cycle is `failed: dependency cycle`.
   Declared command names that collide with a built-in command or an
   earlier plugin fail that plugin only (built-ins always win).
4. **Load**: import the entry with
   `importlib.util.spec_from_file_location("pm_plugin_<name_with_underscores>", path,
   submodule_search_locations=[dirname(path)] if it is a package's
   __init__.py)` and register it in `sys.modules` under that name. (The
   package's own directory, not the plugin directory, so `from . import x`
   finds the package's siblings.)
5. **Mount**: call `module.setup(api)` with a `PluginAPI` bound to that
   plugin. Every registration goes through `api`, and the kernel records it
   in per-plugin tables (commands, event hooks, before hooks, routes,
   runners, unmount callbacks). Static modules and CSS from the manifest are
   recorded too.
6. **Unmount** (`kernel.unmount(name)`): dependents first (reverse
   topological order, they become `blocked`), then the plugin's
   `api.on_unmount` callbacks (guarded), then removal of all its recorded
   registrations, then `sys.modules` entries under `pm_plugin_<name>`.

The kernel is a per-process singleton keyed on `(db_path(), pm home)`;
when either changes (tests set a new `PM_DB`) it unmounts everything and
starts over. `setup` runs once per process; CLI commands are re-applied to
each new argparse tree (tests call `cli.main` many times in one process),
which is why `api.command` takes a `configure(parser)` callback rather than
returning a parser.

### Contexts

The kernel runs in two kinds of process:

- `cli`: every `pm ...` invocation (including those made by workers and
  squad leads). Mounted from `cli.build_parser` via `boot.mount_cli(sub)`.
- `server`: `pm serve`. Mounted from `BoardServer.__init__` via
  `boot.mount_server(server)`. The server calls `boot.sync()` at most every
  2 seconds (from the request path): if `plugins.enabled`/`plugins.disabled`
  changed, it unmounts and mounts the difference, so enabling or disabling
  a plugin takes effect on the running board without a restart.

In `server`, `api.command` is recorded but never applied; in `cli`, routes
and static files are recorded but never served. A plugin doesn't need to
know where it runs (`api.context` says, if it cares).

### Failure isolation

Every entry into plugin code goes through `kernel.guard(plugin, point, fn,
*args)`, which catches `Exception` and `SystemExit` (not
`KeyboardInterrupt`), logs one line plus the traceback to
`<pm home>/plugins/plugins.log`, and records `last_error` for
`pm plugin list`/`doctor`. It returns `(True, result)` or `(False,
exception)`; with `timeout=` it runs `fn` in a daemon thread (below). A
before hook that *raises* `Veto` comes back as `(False, Veto(...))`, so the
caller checks for that before applying `on_error`.

| failure | effect |
|---|---|
| invalid manifest | plugin `invalid`; others unaffected |
| import error or exception in `setup` | its partial registrations are rolled back; plugin `failed`; dependents `blocked` |
| `setup` slower than 200 ms | mounted, but `doctor` warns (CLI startup cost) |
| command handler raises `ValueError`/`KeyError`/`PMError`/`GitError` | normal pm user error: `pm: error: ...`, exit 2 |
| command handler raises anything else | `pm: error: plugin NAME crashed in command X: TypeError: ...`, exit 2, traceback only in the log |
| event hook raises or times out | logged; other hooks and the command's result unaffected |
| before hook raises or times out | treated per its `on_error` (`"allow"` by default, see 7.2) |
| route handler raises | the server's `_dispatch` mapping: `KeyError` 404, `ValueError` 400, other 500 `{"error": "internal error: T"}`; no traceback to the client |
| board module fails to import or `mount` throws | caught in the board; a small banner "plugin NAME failed to load"; the board works |
| test runner raises | falls back to running `test_cmd` the plain way (`gitops._run_cmd`), with a warning |
| the kernel itself raises | `boot` swallows it; pm runs with no plugins this time |

Python hooks get timeouts by running in a daemon thread and
`thread.join(timeout)`. A timed-out thread can't be killed; it keeps running
until it returns or the process exits, but pm no longer waits for it. That's
why `HookContext.conn` is opened lazily *inside* the hook thread (sqlite3
connections are bound to their thread). The store's path is resolved when
the hook is called, and on a timeout the guard cancels the hook's context:
`hctx.conn` then raises `HookCancelled`, and a connection the hook already
opened is refused every new statement (an authorizer), so a late hook
writes nothing and never opens a store `PM_DB` names later. Command hooks (subprocesses, from
the bridge) are killed with their process group like `gitops._kill_group`.

`PM_NO_PLUGINS=1` skips discovery entirely. `pm plugin ...` commands never
import plugin code (except `pm plugin doctor`, which does so on purpose
and reports), so the user can always list, disable and remove.

## 7. Extension points

All of these are methods of `PluginAPI` (`pmtool/plugins/api.py`), the only
object a plugin receives. API version 1:

```python
class PluginAPI:
    name: str                 # "freeze"
    version: str              # from the manifest
    origin: str               # "builtin" | "user" | "project"
    root: str                 # absolute plugin directory
    context: str              # "cli" | "server"
    data_dir: str             # <pm home>/plugin-data/<name>/ (created on use)

    def log(self, message: str) -> None: ...
    def settings(self, conn, project: str | None = None) -> dict: ...
    def set_setting(self, conn, key: str, value, project: str | None = None) -> None: ...

    def command(self, name: str, func, help: str | None = None,
                configure=None) -> None: ...
    def on_event(self, kinds, func, timeout: float = 5.0) -> None: ...
    def before_merge(self, func, timeout: float = 10.0,
                     on_error: str = "allow") -> None: ...
    def before_run_start(self, func, timeout: float = 10.0,
                         on_error: str = "allow") -> None: ...
    def route(self, method: str, path: str, func) -> None: ...
    def model_runner(self, name: str, runner) -> None: ...
    def test_runner(self, name: str, func) -> None: ...
    def on_unmount(self, func) -> None: ...
```

`settings(conn, project)` returns every declared setting: the stored value
(`prefs.get_prefs(conn, project)`, key `api.pref_key(key)`: `plugin.<name>.<key>`,
or `plugins.<name>.<key>` for a trusted setting), validated, else the
default. `set_setting` validates against the schema and calls
`prefs.set_pref(conn, scope, api.pref_key(key), value, project)` with
`scope = "project" if project else "global"`; `None` unsets.

### 7.1 CLI commands

pm's command contract (`cli.py` docstring) is: a handler is
`handler(ctx, args) -> (data, text)`, `data` is what `--json` prints,
`text` the human output, user errors are `ValueError`/`KeyError`/
`GitError`/`PMError`, and parsers are made with `cli.add_command(subparsers,
name, func, help)` so they accept `-p/--project`, `--repo`, `--json`.
Built-in modules (`runs_cli.register`, `squad_cli.register`) follow it, and
`cli.build_parser` calls each `register(sub)` from `cli.PLUGINS`.

Plugins use the same contract:

```python
def setup(api):
    def configure(p):              # p: the argparse parser for `pm hello`
        p.add_argument("--loud", action="store_true")
    api.command("hello", cmd_hello, "say hello", configure=configure)

def cmd_hello(ctx, args):          # ctx: cli.Context (conn, project, repo, json)
    return {"ok": True}, "HELLO" if args.loud else "hello"
```

For each declared command the kernel calls
`p = cli.add_command(sub, name, guarded_func, help)` then `configure(p)`
(guarded: a failing `configure` drops that command with a log line). For a
group, `configure` adds subparsers with `cli.add_command(rsub, ...)` exactly
as `runs_cli.register` does. Before adding, the kernel checks
`name in sub.choices` (argparse raises on duplicate subparser names in
Python 3.11+); a collision drops the plugin command, never a built-in.

`ctx.exit_code` works as for `pm test`. `--help` lists plugin commands with
their help prefixed `[plugin NAME]`.

### 7.2 Event hooks

#### Post-commit event hooks

```python
api.on_event(kinds, func, timeout=5.0)
# kinds: a kind ("merge"), a glob ("sprint_*"), or a list of them; each must
#        be covered by an "event:<glob>" entry in provides.hooks
def func(hctx, event): ...         # return value ignored
```

`event` is a row as `db.list_events` returns it: `{"id", "ts", "project",
"task_id", "kind", "data"}` with `data` already parsed. `hctx` is a
`HookContext`: `project`, `context` (`"cli"`/`"server"`), `repo` (the CLI's
`ctx.repo` or None), `conn` (lazy, own connection, closed after the hook),
`plugin` (the `PluginAPI`).

Hooks see **committed** events only. Every write in pm logs its event with
`db._log(conn, project, kind, task_id, data)` inside the caller's
transaction (`with conn:`), so `_log` is too early: the transaction may still
roll back. The design:

1. `db._log` gets one observer call after its `INSERT` (open question 3):
   `if _on_log is not None: _on_log(cur.lastrowid)`. `_on_log` is `None`
   unless the kernel has at least one event hook mounted, so pm without
   plugins pays nothing.
2. `boot.note_event(event_id)` appends the id to a **thread-local** list
   (the board server runs one connection per request thread; a shared list
   would let thread B look for thread A's not-yet-committed rows).
3. At a flush point, `boot.flush_events(context)` takes the list, opens a
   fresh connection, and reads `SELECT * FROM events WHERE id IN (...)`.
   Rolled-back inserts are simply absent. (Implementation note: a rollback
   also rolls back `sqlite_sequence`, so sqlite can hand a rolled-back id
   to the next insert, possibly another process's. The observer therefore
   passes the kind too, `_on_log(cur.lastrowid, kind)`, and a row whose
   kind doesn't match what was noted is skipped. `note_event(id)` without a
   kind still works.) What is found is dispatched in
   id order to the matching hooks, in plugin dependency order.
4. Flush points: the end of `cli.main` (after the output is written, so
   hooks don't delay what the user sees, and on the error path too, since a
   failing command may already have committed events), and the end of each
   board request in `BoardHandler._dispatch` (after the response is sent).

Each event is dispatched exactly once, by the process that wrote it: a
worker's `pm task move` dispatches in that worker's `pm` process, a board
drag in the server. Events written by code that never reaches a flush point
(scripts calling `pmtool.db` directly) are not dispatched; that is
acceptable for v1.

Limits: per-hook `timeout` (default 5 s, max 60 s, and never more than
what is left of the flush budget); a total budget of 15 s
per flush, after which remaining dispatches are skipped and logged; events
logged *by hooks* during a flush are not dispatched again (no feedback
loops in v1); at most 1000 ids per flush (older ones dropped with a log
line, which only matters for bulk operations like `pm gc`).

#### Vetoing hooks: before-merge and before-run-start

```python
from pmtool.plugins import Veto

api.before_merge(func, timeout=10.0, on_error="allow")
api.before_run_start(func, timeout=10.0, on_error="allow")

def func(hctx, req):
    return None                    # allow
    return Veto("reason")          # refuse (raising Veto("reason") works too)
```

`req` for `before_merge` (built by the caller, see open question 4):

```python
{"kind": "merge" | "integrate",   # pm merge / pm squad integrate
 "project": "claude-pm",
 "slug": "fix-login",             # None for integrate
 "task": {...},                   # db.get_task row; None for integrate
 "branch": "pm/fix-login",        # what is being merged
 "target": "main" | "squad/api",  # where it goes
 "squad": "api" | None,
 "force": False,                  # pm merge --force
 "no_tests": False}
```

`req` for `before_run_start`:
`{"project", "slug", "task", "model", "note", "force"}` (the arguments of
`runs.start_run`).

Semantics:

- Hooks run in plugin dependency order, then registration order. The first
  `Veto` stops the chain; the caller raises
  `PMError("merge refused by plugin NAME: reason")` (exit 2, nothing merged,
  no tests run), so the PM agent sees the reason in the usual error line.
- They run *before* any git work or test run, so a veto is cheap and leaves
  nothing to undo.
- `on_error="allow"` (default): a hook that raises or exceeds `timeout` is
  logged and treated as allow, so a broken plugin can't block all merges.
  `on_error="deny"` makes it fail closed with `Veto("plugin NAME failed:
  ...")`, for policy plugins that must not be bypassed by crashing.
- `timeout` default 10 s, max 120 s.
- Implementation: `boot.before(point, req, context)` returns None or the
  `Veto` (with `.plugin`); `boot.before_merge(ctx, task, args, kind=...,
  branch=..., target=..., squad=...)` and `boot.before_run_start(ctx,
  task, args)` build `req` and raise the `PMError`. A failure of the plugin
  system itself (not of a hook) allows.
- Hook failures go to the plugins log and the plugin's `error` (rewritten
  to `status.json` after the flush or before-call), and are logged as
  `plugin_error` events (`hooks.PLUGIN_ERROR_EVENTS`, on). A veto is
  logged as a `plugin_veto` event (on the task, if any: `{plugin, reason,
  action, message, slug|branch, target, squad}`). Both have Activity-feed
  sentences in `pmtool/static/plugin-events.js`.
- `pm merge --force` does not bypass vetoes (open question 5); `pm
  --no-plugins` / `PM_NO_PLUGINS=1` does. The batch path
  (`merge_train._batch`) asks per task and drops a vetoed one with
  `reason: "plugin_veto"`. `pm worker launch` asks `before_run_start`
  too.

### 7.3 API routes

```python
api.route(method, path, func)      # method: "GET" | "POST" | "PUT"
def func(req): ...                 # returns a JSON-able object (200), or (status, obj)
```

Routes are namespaced: `api.route("GET", "status", f)` in plugin
`release-train` serves `GET /api/x/release-train/status`. Path
segments may be literals or `{name}` placeholders (`"tasks/{slug}"`); each
`(method, path)` must be declared in `provides.routes`. Namespacing means
two plugins can never collide with each other or with core routes.

`req` (a `Request`): `method`, `parts` (path segments after the plugin
name, unquoted as `BoardHandler._api_parts` does), `params` (placeholder
values), `query` (`BoardHandler._split` style, last value wins), `body`
(for POST/PUT: already parsed by `BoardHandler._read_json`, with all its
guards: JSON content type, 64 KiB cap, Origin check via `_check_origin`),
`conn` (a connection from `server.connect()`, closed after), `repo_hint`
(`server.repo_hint`), `plugin`.

Errors follow `BoardHandler._dispatch`: `KeyError` 404, `ValueError` 400,
`HTTPError` as given, anything else 500 without a traceback.

The server also serves `GET /api/plugins` (the list the board loads, with
`modules: [url...]` and `css: [url...]` of mounted plugins; 7.4a).
`kernel.board_payload()` returns the same URLs for mounted and failed
plugins.

Routes and static files are registered through the conflict-free route
table (`pmtool/routes/plugins.py`) under `/api/x/...` and served under
`/x/...`; see 7.4a and `docs/plugins/core-wiring.md` for the one server
hook still needed.

### 7.4 Board static modules and CSS

Files live in `<plugin>/static/` and are served at
`/x/<name>/<path>` using the existing `server.resolve_static(path,
root=<plugin>/static)` (it already rejects traversal, dotfiles and symlinks
out of `root`). Same origin, so the CSP `default-src 'self'` that
`BoardHandler._send` sets allows them with no change.

A module is an ES module exporting `mount`:

```js
// <plugin>/static/train.js, served as /x/release-train/train.js
export function mount(board) {
  // board.api(method, path, body): fetch wrapper scoped to /api/x/<name>/
  // board.onEvents(fn):    called with each poll's new events (as runs.js/feed.js get them)
  // board.el, board.state: the helpers core.js exports
  // plus the conflict-free-lists registries once they land (panels, card badges, shortcuts)
  var off = board.onEvents(function (events) { /* ... */ });
  return function unmount() { off(); };
}
```

After its own startup, `app.js` fetches `GET /api/plugins`, adds a
`<link rel="stylesheet">` per css URL, and for each module does
`import(url).then(m => m.mount && m.mount(board))` inside `try/catch` and
`.catch()`, showing a banner on failure. When a later `GET /api/plugins`
(re-fetched on `pref_set` events whose key starts with `plugins.`) drops a
plugin, the board calls the stored `unmount` and removes its CSS; a newly
enabled plugin is imported then. Exact board API is the board task's job.

CSS rules: selectors must be scoped under `.plugin-<name>` or
`[data-plugin="<name>"]` and should use the design squad's CSS custom
properties rather than literal colours. (A `pm plugin check` that warns
about unscoped selectors was planned; it is not written, see section 8.) Plugin CSS is loaded after `app.css`.

### 7.4a Board: as implemented

The board task changed the sketch of 7.3 and 7.4 in a few places. Code:
`pmtool/plugins/board.py` (logic), `pmtool/routes/plugins.py` (thin
`@route` registrations), `pmtool/static/plugins.js` (loader and the board
API below), `pmtool/static/plugins-chips.js` (where card chips go),
`pmtool/static/plugins-settings.js` (Settings > Plugins),
`pmtool/static/css/250-plugins.css`. Tests: `tests/test_plugin_board.py`.
Plugin files are served through the hook in `server._static`
(`docs/plugins/core-wiring.md`, patch 1, applied).

**Namespaces.** Plugin routes are `METHOD /api/x/<plugin>/<path>` and
plugin files `GET /x/<plugin>/<file>` (the first sketch had
`/api/plugins/<name>/...` and `/plugins/<name>/...`; the kernel's
recorded URLs and `kernel.board_payload()` use `/x/` too), so a plugin can
never shadow a core route or file,
and `/api/plugins` stays free for the list and the toggle. Routes may have
up to six segments after the plugin name (`pmtool/routes/plugins.py`
registers one route per depth and method, GET/POST/PUT).

**Routes.** The core's write guards apply to plugin writes: the Origin
check, then *loopback clients only*, then the JSON-object body. A handler
returns a JSON value (200) or `(status, value)`; `req` is a
`pmtool.plugins.api.Request` whose `conn` is opened on first use and
closed after the handler, plus `client_address`. `KeyError` is a 404,
`ValueError` a 400, `HTTPError` as given; anything else (also
`SystemExit`, a bad return value, or a value that isn't JSON) is a 500
`{"error": "plugin NAME failed in route GET /path: TypeError", "plugin"}`
with no traceback; the traceback goes to the plugins log and the message to
the plugin's `error`. A wrong method on a plugin path is a 405 with the
plugin's methods in `Allow`.

**Files.** Only files a *mounted* plugin declares in `provides.static` or
`provides.css` are served, re-checked with `server.resolve_static` against
`<plugin>/static/` (no `..`, dotfiles, NUL, encoded separators, symlinks
out). `.js`/`.mjs` go out as `text/javascript`, `.css` as `text/css`, with
the core's CSP and `nosniff` headers.

**`GET /api/plugins`** returns `{"plugins": [...], "safe_mode": bool}`,
one row per installed plugin name (the copy that would mount): `name`,
`version`, `origin`, `description`, `enabled` (as `pm plugin list`),
`status` (the server's live state: `mounted`, `failed`, `blocked`, ...,
else the resolved one: `available`, `disabled`, `changed`, `invalid`, ...),
`error`, `can_enable` and `enable_note` (why the board can't enable it),
and for mounted plugins `modules` and `css` (`/x/<name>/<file>` URLs). It
forces a `boot.sync()`, so the list is never older than the enable state.

**Settings toggle** (supervisor's decision: the user acting on the
loopback board). `PUT /api/plugins/<name>` `{"enabled": bool}`, Origin
checked and loopback only, answers `{"plugin", "enabled", "changed":
[names], "plugins": [...]}`. It never runs plugin code and never uses
`plugin_cli`'s TTY gate; it writes the same records through
`state.enable`/`state.undisable`/`state.disable` (global scope):

- enable: allowed for a built-in, for a user plugin (installed with
  `pm plugin add`), and for any plugin whose enable record pins it with an
  unchanged digest (then only `plugins.disabled` changes, the pin is kept).
  Refused (400) for an invalid or incompatible plugin, a pinned plugin
  whose files changed since it was enabled (re-trust with `pm plugin enable
  NAME` in a terminal), and a project plugin with no record. The plugins it
  `requires` are enabled too, by the same rules, dependencies first; a
  missing or out-of-range dependency refuses the whole toggle before
  anything is written.
- disable: the enabled plugins that depend on it first (furthest first),
  then the plugin; the enable record is kept.
- adding plugins stays `pm plugin add PATH` (CLI only).

**Mounting.** The server's kernel is mounted lazily by the first plugin
request (`board.server_kernel()`) and re-synced at most every
`boot.SYNC_INTERVAL` seconds by plugin routes and files; unmounting a
plugin removes its routes and files at once. The board refetches
`GET /api/plugins` when a poll brings a `pref_set`/`pref_unset` of a
`plugins.*` key, every 30 s while the tab shows, and when Settings >
Plugins opens; a plugin no longer `mounted` is unloaded (its `unmount`
runs, its registrations and `<link>`s go).

**Board API.** `plugins.js` (order 900, after every core module) imports
each module URL with `import(url + "?v=<version>")` and calls its
`mount(board)`. The import, its rejection, `mount()`, the returned
`unmount()` and every callback below are wrapped: a failure shows a banner
("Plugin NAME failed (...). The board works without it.", with a link to
Settings > Plugins) and the board carries on. `board` has:

| member | what |
|---|---|
| `board.name` | the plugin's name |
| `board.api(method, path, body)` | `fetch` of `/api/x/<name>/<path>` with the board's JSON handling (`path` is not encoded; use `board.enc` on segments) |
| `board.onEvents(fn)` | `fn(events)` with each poll's new events |
| `board.command(spec)` | a command-menu row: `{id?, title, keywords?, hint?, when?(ctx), run(ctx)}` (`ctx.task` is the selected task), listed under "Plugin: NAME" |
| `board.shortcut(spec)` | `{key, title, run(e)}`: one lower-case letter or digit, no modifier, not while typing or with a dialog open; the board's own keys win (a reserved key logs a warning and the dialog says where it doesn't work). Listed under "Plugins" in the shortcuts dialog |
| `board.goKey(spec)` | `{key, title, run()}`: G then that letter, in the G hint; throws when the letter is taken |
| `board.reservedKeys()` | `{keys: [{key, where}], go_keys: [{key, what}]}`, from the shortcuts dialog's files (`pmtool/plugins/keys.py`; also `GET /api/plugins`'s `reserved_keys`) |
| `board.detailSection(spec)` | `{title, render(box, task)}`: a section of the task sheet, before Recent events; `render` runs when the sheet opens or its task changes; returning `false` hides it |
| `board.cardChip(fn)` | `fn(task)` returns `null`, a text, or `{text, title, className?, label?, row?}`: a chip in the card's meta row. `className` replaces the default `plugin-chip` class (style it in the plugin's CSS), `label` is appended to the card's description (what screen readers say after the title), `row: true` puts the chip in the card's run row instead, after the run chips. A chip function that throws is dropped until the plugin reloads |
| `board.sprintStrip(fn)` | `fn(sprint, inSquad)` after each render of the sprint strip (`sprint.js` calls `ui.renderSprintPlugins`, if `plugins.js` is loaded): `sprint` is the strip's sprint row, or `null` when it shows no single sprint; `inSquad` is true when the board is filtered to a squad. A hook registered later is called at once with the last arguments |
| `board.onRender(fn)` | `fn()` after each board render, before the card chips are applied. A hook added after the board rendered (plugins load after the first render) also runs once for the board already drawn, after `mount()` returns, unless a render ran it first; never before the first render |
| `board.refresh()` | re-apply the card chips now (when the plugin's own data changed between renders) |
| `board.settingsSection(spec)` | `{title, build(box), render?(box)}`: a block under the list in Settings > Plugins; `build` once, `render` after every poll |
| `board.page(spec)` | `{path, title, render(box)}`: a board page at `path`, one of the plugin's `provides.pages` the server serves (`GET /api/plugins` lists them as `pages`); throws otherwise. While it shows, the board hides its strip, lanes and filter row (one rule, `css/600-plugin-pages.css`); `render(box)` runs each time the page opens, into an emptied box under an `h2` of `title`. "Go to TITLE" joins the command menu (`static/plugin-pages.js`) |
| `board.navLink(spec)` | `{title, href}`: a link in the header's views; it shows only where the header row has room for it (measured: no other item narrower or on another row, no overflow, 16 px to spare), else the command menu's "Go to TITLE" is the way there |
| `board.el`, `board.enc`, `board.state`, `board.findTask` | the `core.js` helpers |

`board.page` and `board.navLink` (with `provides.pages`) were added by
`board-leftovers-6`: with them a page like Insights could be a plugin.

`board.sprintStrip`, `board.onRender`, `board.refresh` and the
`className`/`label`/`row` fields of a card chip were added by
`plugins-builtin` (section 9), so the built-in `burnup` and `gitlinks`
modules keep the board looking as it did when they were core modules.

Each `board.*` registration returns an `off()` function; all of a
plugin's registrations are removed when it unloads. Bad arguments throw in
`mount()` (so they show in the banner). Plugin modules may also
`import ... from "/core.js"` and the other board modules, as core features
do; that is unsupported across pm versions, like importing `pmtool`
internals from Python.

### 7.5 Model runners

`models.py` stores a `runner` per model (`^[a-z0-9._-]{0,32}$`; `agent` =
the Agent tool's `model` parameter; "others are defined by the
model-registry feature"). A plugin can provide a runner name:

```python
api.model_runner("ollama-cli", OllamaRunner())

class OllamaRunner:
    def check(self, model: dict) -> list:
        """Problems with a `models` row (models.get_model shape) for this
        runner; [] = usable. Called by `pm model add/update` and doctor."""
    def launch(self, model: dict, req: dict) -> dict:
        """req: {"prompt", "cwd", "session_id", "max_turns", "budget_usd",
        "allowed_tools", "env"}. Returns {"argv": [...], "env": {...}} for
        the caller to spawn (as squad_runtime._spawn does); never spawns
        itself and never sees an API key except via env names."""
```

`kernel.model_runner(name) -> runner | None`. The registry decides when to
call it; coordinating the exact call site with the `model-registry` task is
open question 11. Built-in runner names (`agent`) can't be taken.

### 7.6 Test runners

`test_cmd` is a shell string run by `gitops._run_cmd(cwd, cmd, timeout)` in
`gitops.merge_branch`, `run_tests_in_worktree`, `run_tests_on_merge` and
`test_cli.cmd_test`. A test runner wraps that run:

```python
api.test_runner("pytest-summary", run)

def run(cwd: str, test_cmd: str, timeout: float) -> dict:
    """Must return at least {"returncode": int, "output": str, "seconds":
    float} (the _run_cmd shape); may add "summary": {"passed", "failed",
    "skipped", "failures": [...]} which pm test --json and merge events
    pass through."""
```

Selection: project pref `tests.runner` (`pm prefs set tests.runner
pytest-summary`); unset = today's behaviour. If the named runner isn't
mounted, or raises, pm warns and runs `test_cmd` the plain way, so a broken
runner never turns into a false pass or a blocked merge. The call site
(one indirection in `gitops`) is open question 10.

### 7.7 Unmount callbacks

`api.on_unmount(func)` with `func() -> None`: close files, stop threads.
Called (guarded) before the plugin's registrations are removed.

## 8. The `pm plugin` CLI (for the plugin-cli task)

```
pm plugin list [--all]                 name, version, origin, state, provides, path
pm plugin show NAME                    manifest, record, last error, settings
pm plugin add PATH [--enable] [--replace]
pm plugin remove NAME                  user origin only: disable + delete the copy
pm plugin enable NAME [--origin builtin|user|project]
pm plugin disable NAME [--project]
pm plugin config NAME [KEY [VALUE|--unset]] [--global]
pm plugin check PATH                   validate a manifest, import it in isolation
pm plugin doctor                       load everything enabled, report problems, tail the log
```

All accept `--json`. `enable` resolves `NAME` across origins and refuses if
ambiguous without `--origin`; it prints which other plugins must also be
enabled for `requires`, but never enables them itself (trust is explicit).

### As implemented (`pmtool/plugin_cli.py`)

The plugin-cli task changed a few points of the sketch above:

```
pm plugin list [--all]                 name, version, origin, enabled, status, provides
pm plugin info NAME [--origin O]       manifest, enable record, settings, last error
pm plugin add PATH [--link] [--enable] [--replace]
pm plugin enable NAME [--origin O]
pm plugin disable NAME [--this-project]
pm plugin remove NAME
pm plugin doctor [--log]
```

- `info`, not `show`. `config` and `check` are not written yet.
- `add --link` symlinks the directory instead of copying it. The digest pin
  still applies, so after editing a linked plugin it is `changed` until
  `pm plugin enable NAME` is run again. A copy skips `.git`, `__pycache__`
  and `*.pyc`. A directory over the 2 MiB digest cap is refused.
- `enable NAME` **does** enable the plugins NAME `requires` (recursively,
  each pinned like NAME), after checking that all of them are installed,
  usable and in range, and before writing anything. The output lists them
  (`greet requires base; enabling it too: base 1.0.0 (user, was
  available)`). Nothing is prompted. The trust gate below covers the
  dependencies too.
- `disable NAME` first disables the enabled plugins that depend on NAME,
  directly or not, furthest first, and lists them. `--this-project`
  writes the project layer for `-p/--project` (or the detected project).
  It is not called `--project` because `-p/--project NAME` is pm's global
  option.
- `remove NAME` only removes user plugins (`<pm home>/plugins/NAME`). If
  NAME's enable record pins the user copy, it disables NAME and its
  dependants and drops the record. NAME stays in `plugins.disabled`, so a
  built-in or project copy of the same name doesn't start running in its
  place. A linked plugin only loses its link. `plugin-data/NAME` is kept.
- `doctor` mounts everything enabled, in-process. It reports load errors,
  `changed`/`incompatible` plugins, missing, disabled or out-of-range
  dependencies, and conflicts. A conflict is two enabled plugins declaring
  the same command, model runner or test runner, or a plugin command that
  is a built-in pm command. Routes are namespaced per plugin (7.3), so they
  can't collide. Invalid manifests of plugins that aren't enabled, manifest
  warnings and slow `setup` come out as warnings. Doctor exits 1 when it
  finds a problem (2 stays for pm's own errors, as with `pm test`). With
  `PM_NO_PLUGINS=1` it only resolves, without importing anything.
- Trust gate (rule 4, open question 9: trust is granted by the user
  only): `add` and `enable` (and the bridge's `pm hooks add`) refuse when
  `CLAUDECODE`, `ANTIGRAVITY_AGENT`, `CODEX_THREAD_ID` or `PM_AGENT` is
  set, or stdin or stdout is not a terminal. There is no flag to skip it.
  `PM_PLUGIN_TRUST=1` skips the terminal check only on a non-default
  `PM_DB` (tests, temp databases); it never overrides those markers
  (`plugin_trust.trust_problem`,
  section 5). `enable` also moves the plugin's trust-gated settings from
  their old keys and says so.
- `pm plugin ...` never mounts plugins (`cli._mount_plugins` skips it), so
  a plugin that hangs or crashes at import can always be listed, disabled
  and removed.

## 9. Built-in features as plugins

### 9.1 As done (`plugins-builtin`)

The two candidates below are built-in plugins now, both
`"default_enabled": true`, trusted by origin (no enable record, no trust
step; `pm plugin disable NAME` or the Settings toggle turns them off).
Behaviour is unchanged apart from the API paths. The libraries stay where
they were, because other core code imports them: `pmtool/burnup.py`
(`pm stats --burnup`, `qa`) and `pmtool/gitlinks.py` (`assistant`, the
relations routes). Only the board parts moved, with `git mv`:

| was | now |
|---|---|
| `pmtool/routes/burnup.py` (`GET /api/burnup`) | `pmtool/plugins/builtin/burnup/plugin.py` (`GET /api/x/burnup?project=&sprint=`) |
| `pmtool/static/burnup.js` | `.../burnup/static/burnup.js` (`/x/burnup/burnup.js`) |
| `pmtool/static/css/160-burnup.css` | `.../burnup/static/burnup.css` (rules unchanged) |
| `pmtool/routes/code.py` (`GET /api/code/<project>[/<slug>]`) | `pmtool/plugins/builtin/gitlinks/plugin.py` (`GET /api/x/gitlinks/<project>[/<slug>]`) |
| `pmtool/static/code.js` | `.../gitlinks/static/code.js` (`/x/gitlinks/code.js`) |
| `pmtool/static/css/130-code.css` | `.../gitlinks/static/code.css` (rules unchanged) |

- **No legacy aliases.** The board was the only client of `/api/burnup`
  and `/api/code/...`, so the old paths are gone (no `legacy_routes`
  field). The answers are the same: the handlers call the same library
  functions (`burnup.burnup`, `gitlinks.api`), and `KeyError`/`ValueError`/
  `HTTPError` map to the same 404/400 as before.
- **Burn-up on the board.** The `#burnup` section stays in `index.html`
  (hidden until drawn). `sprint.js` no longer imports `burnup.js`; it calls
  `ui.renderSprintPlugins(sprint, inSquad)` when `plugins.js` registered it,
  and `burnup.js` takes those calls through `board.sprintStrip` (new). Its
  unmount hides the section, so disabling the plugin removes the graph.
- **Git links on the board.** `board.js` and `detail.js` no longer import
  `code.js` (a scope exception: their static imports would otherwise break
  the board when the module moved). The chip is a `board.cardChip` with the
  new `className` (`run-chip code [merged]`, so the moved CSS applies),
  `label` (the card description's ", 3 commits") and `row: true` (in the
  run row, as before). The Code section is a `board.detailSection`
  rendered before Recent events, as before; `index.html`'s empty
  `#detail-code-wrap` is gone. `board.onRender` (new) replaces the call
  from `board.js`'s render and `board.refresh` (new) replaces its
  `ui.render()` when chips change. The caches in `gitlinks.py` already key
  on the newest event, so the plugin has no event hook.
- **No cost in the CLI.** Routes and board files are only used by the
  server, so `boot.wanted()` (the CLI's check before building a kernel)
  counts a default-enabled built-in only if it provides commands, hooks or
  runners (`boot.CLI_PROVIDES`): a plain `pm` command still builds no
  kernel and imports no plugin code. When some other plugin is enabled,
  the two are mounted too (their `setup` only records routes). The board
  server mounts them lazily on the first plugin request
  (`GET /api/plugins`, which `plugins.js` makes at start).
- **Load order.** Plugin stylesheets are `<link>`s added after the core
  ones, so the moved rules now come after every `static/css/` file instead
  of at 130/160 (their selectors are the features' own).
- **Off.** Disabled (or `PM_NO_PLUGINS=1`): the routes are 404, the
  modules and stylesheets leave `GET /api/plugins` and `/x/...`, the board
  shows no burn-up, chips or Code section, and everything else works.
- Tests: `tests/test_plugin_builtin.py` (API answers equal the library
  functions, served modules, disabling, safe mode); the features' existing
  tests (`tests/test_server_burnup.py`, `tests/test_gitlinks.py`) stayed
  put with the new paths.

### 9.2 The plan, as first written

Built-ins ship in `pmtool/plugins/builtin/<name>/` with
`"default_enabled": true`. Two candidates, chosen because they are leaf
features that nothing else depends on:

**Burn-up graph** (`pmtool/burnup.py`):
today it is spread over `burnup.py` (pure computation over events:
`burnup(conn, project, sprint=None, now=None)`, `fmt_text`),
`stats_cli.py` (`pm stats --burnup`), `server.py` (`_burnup`,
`/api/burnup`, `_route_exists`), `static/burnup.js` (+ its
`modulepreload` in `index.html`, import and `onEvents` wiring in `app.js`,
call from `sprint.js`) and burn-up rules in `app.css`. As a plugin
`builtin/burnup/`: `burnup.py` moves in unchanged; `api.route("GET", "",
...)` serves it; `static/burnup.js` moves to the plugin's `static/` and
mounts into a sprint-strip slot from the registries; `pm stats --burnup`
stays as a thin shim that calls the plugin (or says "burnup plugin is
disabled"), since plugins can't add options to core commands.
`/api/burnup` stays as a legacy alias for one release (a built-in-only
manifest field `legacy_routes`).

**Git links** (`pmtool/gitlinks.py`):
`gitlinks.api(conn, parts, hint)` is already a route handler in all but
name (served as `/api/code/<project>[/<slug>]`), and `static/code.js` is a
self-contained board module. It keeps caches with a TTL and an event
signature; as a plugin it can instead `api.on_event(["merge", "push",
"update", "status"], ...)` in the server context to clear its cache
(`gitlinks.clear_cache()`).

Preconditions for either move: the conflict-free-lists registries have
landed (so a plugin module can occupy a board slot), the kernel is stable,
and the feature's tests move to `tests/test_plugin_builtin_<name>.py`
unchanged except for imports. A user who wants a different burn-up writes a
plugin with `"replaces": ["burnup"]`: when both are enabled the built-in
goes to state `replaced` and doesn't mount.

## 10. Versioning

Three independent version numbers:

1. **Manifest schema** (`"manifest": 1`). The kernel lists the versions it
   reads (`MANIFEST_VERSIONS = (1,)`). New optional fields don't bump it;
   unknown fields are ignored with a `doctor` warning. A change that alters
   the meaning of an existing field bumps it, and the kernel keeps reading
   the old one.
2. **pm version range** (`"pm": ">=0.2.0,<0.4"`), checked against
   `pmtool.__version__` (`pm --version`). Grammar: comma-separated
   clauses, each an operator in `>= > <= < == !=` followed by a dotted
   number (`1`, `1.2`, `1.2.3`; missing parts are 0). No pre-release tags.
   Out of range: state `incompatible`, not mounted. The same grammar is used
   for `requires` ranges against other plugins' `version`.
3. **Plugin API version** (`"api": 1`). The kernel supports
   `API_VERSIONS = (1,)` and exports `pmtool.plugins.API_VERSION = 1`.
   Additive changes (new `PluginAPI` methods, new keys in `req`/`event`
   dicts) don't bump it. Removing or changing a signature bumps it to 2, and
   the kernel keeps an adapter for `api: 1` for at least one minor pm
   release.

Plugins should depend only on `PluginAPI`, `HookContext`, `Request`,
`Veto`, the `cli.Context` handed to commands, and the documented storage
functions of `docs/storage.md`. Importing other `pmtool` internals works
(it's all local Python) but is unsupported across pm versions.

## 11. A minimal complete plugin: `freeze`

Blocks merges in a project while it is frozen. Exercises a command, a
vetoing hook, an event hook and project-scoped settings. It ships in
`examples/plugins/freeze/` (the two files below, verbatim) and installs
with `pm plugin add examples/plugins/freeze --enable`. For a walk-through
of a plugin with a route and a board module as well, see
`examples/plugins/hello/` and [`authoring.md`](authoring.md).

`examples/plugins/freeze/pm-plugin.json`:

```json
{
  "manifest": 1,
  "name": "freeze",
  "version": "1.0.0",
  "description": "Refuse merges into a project while it is frozen.",
  "pm": ">=0.2.0",
  "api": 1,
  "entry": "plugin.py",
  "provides": {
    "commands": ["freeze"],
    "hooks": ["before_merge", "event:merge"]
  },
  "settings": {
    "frozen": {"type": "boolean", "default": false, "scope": "project",
               "description": "Refuse merges in this project"},
    "reason": {"type": "string", "default": "", "scope": "project",
               "max_length": 200}
  }
}
```

`examples/plugins/freeze/plugin.py`:

```python
"""pm plugin `freeze`: `pm freeze on|off|status`; merges are refused while on."""

from pmtool.plugins import Veto


def setup(api):
    def cmd_freeze(ctx, args):
        ctx.require_project()
        if args.state in ("on", "off"):
            api.set_setting(ctx.conn, "frozen", args.state == "on",
                            project=ctx.project)
            api.set_setting(ctx.conn, "reason",
                            args.reason if args.state == "on" else None,
                            project=ctx.project)
        s = api.settings(ctx.conn, ctx.project)
        text = "%s is %s" % (ctx.project,
                             "frozen" if s["frozen"] else "not frozen")
        if s["frozen"] and s["reason"]:
            text += ": " + s["reason"]
        return ({"project": ctx.project, "frozen": s["frozen"],
                 "reason": s["reason"]}, text)

    def configure(p):
        p.add_argument("state", nargs="?", default="status",
                       choices=("on", "off", "status"))
        p.add_argument("--reason", default="",
                       help="why (shown when a merge is refused)")

    def refuse_when_frozen(hctx, req):
        s = api.settings(hctx.conn, req["project"])
        if s["frozen"]:
            return Veto("%s is frozen%s; run `pm freeze off` to thaw"
                        % (req["project"],
                           " (%s)" % s["reason"] if s["reason"] else ""))
        return None

    def note_merge(hctx, event):
        api.log("merged %s into %s" % (event["data"].get("branch"),
                                       event["data"].get("base")))

    api.command("freeze", cmd_freeze, "freeze or thaw merges in a project",
                configure=configure)
    api.before_merge(refuse_when_frozen, timeout=2.0)
    api.on_event("merge", note_merge)
```

Session:

```
$ pm freeze on --reason "release candidate"
servicepm is frozen: release candidate
$ pm merge fix-login
pm: error: merge refused by plugin freeze: servicepm is frozen (release candidate); run `pm freeze off` to thaw
$ pm freeze off
servicepm is not frozen
```

Tests (`tests/test_plugin_example_freeze.py`) set `PM_DB` and `PM_HOME` to
temp paths, `pm plugin add` the example with the terminal check skipped by
`PM_PLUGIN_TRUST=1` (honoured only when `PM_DB` is not the real database;
`pmtool/plugin_trust.py`, section 5), and run this session with the
worktree's `bin/pm` in a temp git repository, checking the merge event
hook's line in the plugins log.

## 12. Claude-Code-style `hooks.json` bridge

A built-in plugin `pmtool/plugins/builtin/hooks-bridge/` (not
default-enabled) runs command hooks written in the Claude Code `hooks.json`
layout:

```json
{
  "hooks": {
    "PostEvent": [
      {"matcher": "merge|push",
       "hooks": [{"type": "command",
                  "command": "$PM_PLUGIN_ROOT/notify.sh", "timeout": 30}]}
    ],
    "PreMerge": [
      {"hooks": [{"type": "command", "command": "./scripts/release-gate.sh"}]}
    ],
    "PreRunStart": [
      {"matcher": ".*", "hooks": [{"type": "command", "command": "check-budget"}]}
    ]
  }
}
```

- **Event names**: `PostEvent` (each committed event, via `api.on_event("*")`),
  `PreMerge` (via `api.before_merge`) and `PreRunStart` (via
  `api.before_run_start`). Other Claude Code event names (`PreToolUse`,
  `Stop`, ...) are ignored with a `doctor` warning, so a file can be shared.
- **Matcher**: a regular expression `re.fullmatch`ed against the **event
  kind** (`merge`, `status`, `sprint_close`, ...; for `PreMerge` the kind is
  `merge` or `integrate`, for `PreRunStart` it is `run_start`). Missing or
  `""` or `"*"` matches everything.
- **Only `type: "command"`** entries run; other types are skipped with a
  warning.
- **Input**: JSON on stdin: `{"hook_event_name", "project", "cwd",
  "event"}` for `PostEvent` (the event row), `{"hook_event_name", "project",
  "cwd", "request"}` for the `Pre*` ones (the `req` dict of 7.2).
  Environment: `PM_PROJECT`, `PM_EVENT_KIND`, `PM_PLUGIN_ROOT` (directory
  of the hooks file), and `CLAUDE_PROJECT_DIR` (repo root, or the cwd) for
  compatibility.
- **Run**: `shell=True` in the repo root (CLI) or the hooks file's directory
  (server), new process group, `timeout` seconds (default 30 for
  `PostEvent`, 10 for `Pre*`, max 120), killed on timeout, output capped at
  `gitops.OUTPUT_LIMIT`.
- **Exit codes** as in Claude Code: `0` ok; `2` blocks a `Pre*` (stderr is
  the reason shown in the veto); any other code is a non-blocking error
  (logged). JSON on stdout `{"decision": "block", "reason": "..."}` also
  blocks. For `PostEvent`, exit 2 is just logged. Timeouts and crashes are
  `on_error="allow"` unless the entry sets `"on_error": "deny"` (a pm
  extension).
- **Which files**: only files in the bridge's `files` setting, each
  `{"path": absolute path, "digest": "sha256:..."}`, added with the
  bridge's own command `pm hooks add PATH` (which computes the digest and,
  like `pm plugin add`, refuses unless the user runs it at a terminal;
  `pm hooks list|remove PATH` always work). `files` is a trust-gated
  setting (`"trusted": true`), stored as `plugins.hooks-bridge.files`, so
  `pm prefs` and `PUT /api/prefs` can't write it (section 5). A plain path
  without a digest is unpinned and skipped; a changed
  file is skipped until re-added. Exit codes other than 0 and 2, and
  failures to start, count as crashes (so `"on_error": "deny"` applies).
  `PostEvent` commands also stop being waited for at the flush budget. Typical: `<pm home>/hooks.json` and `<repo>/.pm/hooks.json`. A
  repo's hooks file is never picked up just by existing.

## 13. Implementation order

1. **kernel** (`manifest.py`, `state.py`, `kernel.py`, `api.py`, `boot.py`,
   `__init__.py`): discovery, validation, resolution, mount/unmount, guards,
   settings, commands. Tests with fixture plugins in a temp dir. Needs open
   questions 1 and 2.
2. **CLI** (`plugin_cli.py`): section 8. Needs 8 and 9.
3. **hooks**: event observer + flush, before hooks, the bridge plugin, the
   `freeze` example. Needs 2, 3, 4, 5.
4. **board**: routes, static, `/api/plugins`, the board loader. Needs 6 and
   7, or the conflict-free-lists registries.
5. Later: test runners (10), model runners (11), moving burn-up/git links.

## Open questions for the supervisor

Answered in the task `plugins-xs-design-questions`; the core wiring for 1-5,
7, 8, 12 and 14 is applied on main by `plugins-core-wiring` (`cli.py`,
`db.py`, `merge_train.py`, `squad_merge.py`, `runs_cli.py`,
`worker_runtime.py`, `server.py` (`_api`: flush + sync after each API
request; `cmd_serve`: mount), `prefs.py`/`prefs_cli.py`/`routes/prefs.py`,
`paths.py`). With no plugin enabled the CLI builds no kernel
(`boot.wanted()`). 6 (board routes and static), 10 and 11 are left to the
squad's later tasks. The text below is as the squad wrote it. Line numbers
are against `2f00c57`.

1. **CLI startup hook** (`pmtool/cli.py`, `build_parser`, after the
   `for mod in PLUGINS:` loop, line 1427, before `return parser`):

   ```python
       from pmtool.plugins import boot
       boot.mount_cli(sub)
   ```

   A local import keeps `import pmtool.cli` free of plugin code.
   `boot.mount_cli` never raises.

2. **CLI flush point** (`pmtool/cli.py`, `main`, line 1455): rename the
   current `main` to `_main` and add:

   ```python
   def main(argv=None):
       try:
           return _main(argv)
       finally:
           from pmtool.plugins import boot
           boot.flush_events("cli")
   ```

   This runs after the output is written and on error paths too (a failed
   command may have committed events). It is also where before-hook
   `PMError`s already flow through `_fail` unchanged.

3. **Event observer in `db._log`** (`pmtool/db.py`, line 433): a
   module-level `_on_log = None` next to `_log`, and after the `INSERT`
   (before `return cur.lastrowid`):

   ```python
       if _on_log is not None:
           _on_log(cur.lastrowid, kind)
   ```

   The kernel sets `db._on_log = boot.note_event` only while an event hook
   is mounted. `boot.note_event` only appends to a thread-local list and
   never raises. OK to put this in `db.py`, or would you rather put it in
   `log_event` only (it would miss the `_log` calls inside larger
   transactions, e.g. `prefs.set_pref`, `models.add_model`)?

4. **Merge and run-start veto points**:
   - `pmtool/cli.py`, `cmd_merge`, after the `_merge_guard(t)` block
     (line 1253) and before `if getattr(args, "into", None):`:

     ```python
         from pmtool.plugins import boot
         boot.before_merge(ctx, t, args)
     ```

     (`boot.before_merge` builds the `req` of 7.2 from `t` and `args`,
     including `target` = `args.into` or the base, and raises `PMError` on a
     veto.)
   - `pmtool/squad_merge.py`, `cmd_integrate`, right before
     `r = gitops.merge_branch(root, base, sbranch, ...)` (line 150):
     `boot.before_merge(ctx, None, args, branch=sbranch, target=base,
     squad=sq["name"])` with `kind = "integrate"`.
   - `pmtool/runs_cli.py`, `cmd_run_start`, after `t = cli._get_task(...)`
     (line 29): `boot.before_run_start(ctx, t, args)`. (`runs.start_run`
     has no `ctx` and is only called from here.)

   Should integrate (`pm squad integrate`) be vetoable at all, or only task
   merges?

5. **Does `pm merge --force` bypass plugin vetoes?** Proposal: no;
   `--force` keeps its current meaning (skip `_merge_guard` only), and a
   user who needs to bypass a plugin disables it (`pm plugin disable NAME
   --project`). Alternative: a separate `--no-hooks` flag.

6. **Server mounting** (`pmtool/server.py`). *Superseded:* the board task
   uses the route table (`/api/x/<plugin>/...`, `pmtool/routes/plugins.py`)
   and needs only the `_static` hook for `/x/<plugin>/...` in
   `docs/plugins/core-wiring.md`. The original proposal, kept for the
   record:
   - `BoardServer.__init__`, after `self.url = ...` (line 217):
     `from pmtool.plugins import boot; boot.mount_server(self)` (two lines).
   - `_api_get`, first lines (line 411, before the `_route_exists` check):

     ```python
             if parts and parts[0] == "plugins":
                 return boot.api(self, "GET", parts[1:], query, None)
     ```

   - `_post` and `_put`, before the 404/405 branches (lines 348 and 361):

     ```python
             if parts and parts[0] == "plugins":
                 self._check_origin()
                 status, obj = boot.api(self, self.command, parts[1:], {},
                                        self._read_json())
                 self._send_json(status, obj)
                 return
     ```

   - `_route_exists` (line 619): `or parts[0] == "plugins"`; `_allow_header`:
     `"GET, HEAD, POST, PUT"` for `/api/plugins/...`.
   - `_static` (line 600), first line:
     `full = boot.resolve_static(path) if path.startswith("/plugins/") else resolve_static("/" if _is_page_route(path) else path)`
     (`boot.resolve_static` calls `server.resolve_static(rest,
     root=<plugin>/static)`).
   - `_dispatch` (line 276): add `finally: boot.flush_events("server")` and
     a rate-limited `boot.sync()`.
   - `app.js`: the loader of 7.4 (board task, in `static/`, outside our
     files).

7. **Reserved pref namespace**: `PUT /api/prefs` (`server._put_prefs`, after
   the required-field checks, line 585) and `pm prefs set|unset`
   (`prefs_cli.py`) should refuse keys starting with `plugins.`:
   `if str(body["key"]).startswith("plugins."): raise HTTPError(403,
   "plugin trust is managed with `pm plugin`", field="key")`. Otherwise a
   web page or an agent with `Bash(pm *)` could write the enable records.
   (`plugin.<name>.*` settings stay editable.) Alternatively enforce it in
   `prefs.set_pref` with an `allow_reserved=False` parameter the kernel
   passes as True. *Approved* by the supervisor and applied (a 403 from
   `PUT /api/prefs`, exit 2 from `pm prefs`; patch 2 of
   `docs/plugins/core-wiring.md`).

8. **Register `pm plugin`**: add `"pmtool.plugin_cli"` to `cli.PLUGINS`
   (line 37). And README: `tests/test_readme.py` requires every `docs/`
   file and every subcommand to be named in `README.md`, which is outside
   the squad's files. **This task's `docs/plugins/design.md` already makes
   `test_docs_are_mentioned` fail** until README gets a line such as
   (in the docs list, after the `docs/storage.md` entry, line 408):
   `- \`docs/plugins/design.md\`: design of the plugin system (kernel, manifest, trust model, extension points); not implemented yet.`
   The plugin-cli task will need the same for `pm plugin`. Who edits
   README: the supervisor at merge, or may the squad touch those lines?

9. **Agents and trust**: OK that `pm plugin add|enable` refuse when stdin
   is not a TTY or `CLAUDECODE` is set? It means the PM (an agent session) can never
   enable a plugin on the user's behalf; the user runs it with `!`. Is a
   `--i-trust-this` escape hatch wanted, or is that the point?

10. **Test runner call site**: proposal: `gitops.TEST_RUNNER = None` plus a
    `gitops.run_tests(cwd, cmd, timeout)` that calls it when set (falling
    back to `_run_cmd`), used in `merge_branch` (line 849),
    `run_tests_in_worktree`, `run_tests_on_merge` and `test_cli.cmd_test`
    (line 65). The CLI sets it per process from the project's `tests.runner`
    pref. OK, or should `test_cmd` itself name the runner (e.g.
    `runner:pytest-summary -q`)?

11. **Model runner contract**: the `model-registry` task (in
    `pmtool/models.py`) defines what non-`agent` runners are. Is the
    `check(model)` / `launch(model, req) -> {argv, env}` shape of 7.5
    compatible with its plan, and should `models._clean` accept only
    built-in or mounted runner names?

12. **Event kinds for plugins**: v1 adds none (enable/disable log
    `pref_set`). Do you want `plugin_veto` (a merge or run start refused by
    a plugin, on the task) in the feed? It needs a sentence in
    `static/feed.js` and possibly `TASK_KINDS` in `static/poll.js`.

13. **Naming**: rename `cli.PLUGINS` (built-in command modules) to
    `cli.COMMAND_MODULES` to avoid confusion with this system? Purely
    cosmetic; the doc works either way.

14. **`<pm home>` helper**: `server.state_dir()` holds the `$PM_HOME` / DB
    dir rule. The kernel shouldn't import `server` (it imports `cli`, which
    will import the kernel). Move `state_dir()` to `pmtool/storage.py` or
    `db.py`, or let the kernel keep its own three-line copy?
