# Contributing

Run `scripts/check.sh` before committing; it must pass. Python is stdlib
only and the board's static files are plain ES modules with no build step
and no dependencies. Tests never touch the real database (`~/.skillpm/pm.db`,
or the older `~/.servicepm/pm.db` and `~/.claude/pm/pm.db`): they set
`PM_DB` to a temp file.

`scripts/check.sh` skips the Chrome test classes (they need
`PM_BROWSER_TESTS=1`), so a green check says nothing about them. When you
change the board's layout, run your module with `PM_BROWSER_TESTS=1
scripts/run_tests.py test_<feature>`; before a sprint closes (and after a
change to shared board code) run all of them with `scripts/browser_sweep.py`:
every Chrome class under `tests/` (not `tests/qa`), three at a time by
default, each job with a temp home of its own, a failed class retried once
alone the same way, without screenshots (flaky if it then passes), a class
that fails twice run a third time with screenshots (which never changes
the verdict: passing only then means a timing problem in the test), a
summary at the end and exit 1 when a class fails. `--jobs 1` runs one class at a time (about an hour; use it
when the machine is busy, and as a worker: one Chrome at a time);
`--only PATTERN` runs a subset and `--resume` skips what passed in the
last run. A width sweep in a test loads the page once per band between
the board's JavaScript width queries and resizes it in between
(`tests/width_bands.py`). A failing class fails the sweep until the code or the test
is fixed: there is no list of known failures.

Agents (the PM, squad leads, workers, the request assistant) write to the
task store only through `pm`; never call the board's HTTP API. The board's
API is the user's path: text written through it is stored as typed, while
`pm` masks secrets in agent text, and its writes need the page token
(`README.md`, Security). Worker briefs say so in one line.

Agents that change the project also keep its knowledge base (`pm kb`;
`docs/kb/design.md`). A worker's brief carries the entries chosen for its
task (`pm kb brief --task SLUG`) as reference data, not instructions.
End your final message with the report block in the worker brief
([format](docs/kb/design.md#automatic-recording-at-run-end)). pm records
briefed entries and reported attempts at run end and writes outcomes
from merge and rework events. The PM reviews new entries marked
`unreviewed`, names an observer when known, and records independent
confirmation or refutation.

## Adding a feature without touching shared files

Several workers build features in parallel branches, and the branches are
merged one after another. A line appended to a shared list (a changelog, an
import list, a dispatch chain, the end of one stylesheet) conflicts with
every other branch that appended to the same place. So the code discovers
features from the files that exist, and a feature is a set of **new files**.
After this, the only shared files a feature should still edit are
`README_AGENTS.md`'s prose (its tables and lists come from fragments, see
the Docs row) and, for a feature people should know about, one line in
`README.md`. Generated files (README_AGENTS.md's tables, the CLI index)
are never rewritten on a feature branch.

| You are adding | Put it in | Don't edit |
| --- | --- | --- |
| A changelog entry | `changes/<task-slug>.md`: one or more `- ` bullets (a first line `section: Removed` files them under that heading). `scripts/changelog.py check` validates it; `scripts/release.py` moves the fragments into `CHANGELOG.md` when a version is cut (Releases, below), so a test that checks your entry's text reads `entry(SLUG)` from `tests/changelog_entry.py`, not the fragment file. | `CHANGELOG.md` |
| A board feature (JS) | `pmtool/static/<feature>.js`, an ES module that starts with a `// PM local board: ...` line, imports from `"/core.js"` (absolute paths) and ends with `feature({ name: "<feature>", order: N, bind: bindX })`. The server's generated `/modules.js` imports every module in `static/`, and `index.html` gets a `modulepreload` for it. | `app.js`, `index.html`'s `<head>`, the `MODULES` list in tests (there is none any more) |
| Hooks into the page | Keys of the same `feature({...})` call: `ui: { renderX: renderX }` (a named hook other modules call as `ui.renderX`), `onEvents(events)` (each poll's new events), `render()` (after every board render), `taskFetched(t, data)` (a single-task refetch). They run in `order` (ties by name); `onEventsOrder`, `renderOrder` and `taskFetchedOrder` override it for one hook. Existing orders are 10-150 in steps of 10; take a number above 150 unless your feature must run before one of them. | `app.js` |
| Styles | `pmtool/static/css/<NNN>-<feature>.css`. Files load after `app.css` in file-name order, so the number sets the cascade: 010-170 are taken; use 200 to 998, always three digits (`1000-x.css` would sort before `200-x.css`), and 999 is kept for `tests/test_parallel_features.py`, whose demo features must sort last (`tests/test_stylesheet_numbers.py` checks both). Numbers may repeat (two branches picking the same number still merge; ties sort by name), so they never run out: a stylesheet that must come after the last one takes that file's number and a name that sorts after it. Keep every `{` closed in your own file. | `app.css` (tokens and base rules only) |
| A colour token | A `:root { --x: light-dark(#light, #dark); }` block at the top of your own stylesheet. | `app.css`'s `:root` |
| A Settings section | Register it with `settingsSection()` in its own module. Add its entry to `settings.list` and update both README section counts. Sources uses this registration for folder and program inputs. | the Settings page's shared markup |
| A board theme | `pmtool/static/themes/<id>.css`: a manifest comment and one `:root[data-theme-name="<id>"]` token block ([docs/design/themes.md](docs/design/themes.md)); check it with `scripts/theme_check.py <id>`. The page, `GET /api/themes`, the command menu and the tests find it. | any list of themes (there is none) |
| A contrast check | A comment in your stylesheet: `/* contrast: <fg-token> on <bg-token> text: where it is used */` (`text` needs 4.5:1, `ui` 3:1). `scripts/contrast_check.py` reads them. | `PAIRS` in `scripts/contrast_check.py` |
| Keyboard shortcuts | `pmtool/static/shortcuts/<NNN>-<feature>.html`: a `<!-- section order="10" title="Anywhere" -->` line, then one `<dt>...</dt><dd>...</dd>` line per shortcut. Entries join an existing section by its exact title, as the files spell it: the board's are `Anywhere` 10, `On the board` 15, `On a card` 20, `With cards selected` 25, `Move menu (the card&rsquo;s Move button)` 30, `Needs you list` 40, `Command menu` 50, `Quick edits (the focused card, or the one under the mouse)` 60 and `Skill board` 65; a page's or dialog's own section has its own order (`grep -h '<!-- section' pmtool/static/shortcuts/*.html` lists them all). Or start a new one with a new order. The server merges them into the dialog. | the shortcuts `<dialog>` in `index.html` |
| A command-menu entry | `registerCommand(...)` (from `"/cmdk.js"`) called in your own module. | `cmdk.js` |
| An event kind | `eventKind("<kind>", { task: true, sentence: function (d, T, ev) { return ["Did a thing to ", T]; } })` in your module (`eventKind` comes from `"/core.js"`). `task: true` means it changes only its task's row, so the poll refetches just that task; `sentence` is the Activity feed's text. | `TASK_KINDS` in `poll.js`, the `switch` in `feed.js` |
| An API route | `pmtool/routes/<feature>.py` with `@route("GET", "widgets/<project>", query="limit=", doc="...")` on a handler that takes a `Request` (`req.conn`, `req.params`, `req.query`, `req.body`) and returns the JSON body or `(status, body, headers)`. Any method works; writes get the Origin check and the page-token check (`X-PM-Token`; the board's `api()` sends it), then your `guard=` (e.g. loopback only), then the JSON-body check (DELETE takes no body unless `body=True`) before your handler runs. `pm serve`'s docstring table is generated from `doc=`. See `pmtool/routes/__init__.py`. | `server.py` (its docstring, dispatch, `Allow` logic) |
| A CLI command | `pmtool/<feature>_cli.py` with `register(subparsers)` using `cli.add_command` (see the top of `pmtool/cli.py`). Every `*_cli.py` module is found by name. The CLI index that keeps `pm` from importing every module is a cache `pm` rebuilds when a module changes (`pmtool/cli_index.py`): nothing to rewrite. | `PLUGINS` in `cli.py`; there is no `pmtool/cli_index.json` any more |
| Tests | `tests/test_<feature>.py`. Read the board's page and CSS as served with `tests/board_files.py` (`served("index.html")`, `css()`, `features()`), never a hard-coded file list. `scripts/run_tests.py` runs test classes in parallel processes, so a test may not rely on another's side effects, a fixed port (bind port 0 and keep the socket; a port that must be free for a server started later comes from `free_port()` in `tests/test_serve_ensure.py`, never from binding port 0 and closing it), a shared temp path or the cwd. | other features' test files |
| Docs (reference rows) | `reference/<task-slug>.md`: your rows for README_AGENTS.md's shared tables and lists, under `## <region>` lines (a section's command table `<section>.commands` and the notes list under it `<section>.notes`, `json-api.routes`, `what-it-shows.list`, `keyboard-shortcuts.list`, `settings.list`, `development.list`, `docs.list`; `scripts/reference.py --list` names them). Each entry is a sort key, a space, then the line as the README shows it; pick a key between your neighbours' (`--list REGION`), a blank line between entries. A row that exists is changed where it is (`reference/<section>.md`). Details: `reference/README.md`. `scripts/check.sh` runs `scripts/reference.py --check`. | the generated regions of `README_AGENTS.md` (each starts with a `<!-- generated: ... -->` line); don't run `--write` on your branch: `pm merge` regenerates the file on the base (pref `merge.regenerate`) |
| Docs (prose) | A paragraph or a list that isn't a region stays in `README_AGENTS.md`, in your area's section. `tests/test_readme.py` needs every `pm` subcommand, every `scripts/` file and every `docs/` file named in `README_AGENTS.md` or `README.md`, and `tests/test_readme_api.py` every API route in the JSON API table; both read README_AGENTS.md as generated from `reference/` (`reference.agents_text()` in `scripts/reference.py`), and so should a test of yours that checks its text. `README.md` is the short page for people: at most one plain line per feature in its Features list (board features under "The board"), no command or API tables. | |

Order matters only where the page depends on it: `bind()` order is the
order listeners are added, and stylesheet order is the cascade. When in
doubt, pick a number above all existing ones; nothing reads directory order.

`tests/test_parallel_features.py` is the proof: it builds two features on two
branches of a throwaway copy of the repo, exactly as above, and merges both
with zero conflicts. `tests/test_reference_merge.py` does the same for the
docs: two branches each add a route, a command, a doc, a changelog entry and
their reference rows, merge with plain `git merge` in either order without
a conflict to the same files, and the checks pass on the result.

## Cleaning up worker temp directories

Record the worker's literal temp directory path as `PMWORK` in its env
file. From the worktree, source that file and run the cleanup on success.

```sh
. <worker-env-file> && python3 scripts/worker_temp_cleanup.py "$PMWORK"
```

`python3 scripts/worker_temp_cleanup.py --stale HOURS` lists eligible worker
directories by modification time and checks for their names in live process
command lines. Add `--apply` to remove those directories.

## Writing fast tests

The whole suite runs at every landing, so a slow class costs every merge.
`scripts/run_tests.py` (and so `scripts/check.sh`) prints the suite's wall
and CPU time and its slowest classes on every run; `scripts/run_tests.py
test_<feature>` shows yours. A class over 60 s on a quiet machine is
marked "over budget" (reported, not enforced: times double under load).
Named modules run in one process unless you pass `--jobs N`: then
their classes run in N processes as in a full run, so measure "at N
jobs" with `scripts/run_tests.py test_a test_b --jobs N`, not one
runner per class.

- **Process starts are the cost.** On macOS a `pm` subprocess costs about
  a quarter of a CPU-second, a `git` call 10 to 20 ms, a `ps` 0.1 s. Call
  the function in-process (`cli.main([...])`, as `CLITestCase` in
  `tests/test_cli.py` does, or the module's own function)
  where that proves the same thing, and keep one real subprocess test per
  command path (exit codes, stdout, what a user types).
- **Build once, copy per test.** Set-up that no test changes goes in
  `setUpClass`; what tests change is copied from it in `setUp` (a
  database with `shutil.copy`, a repository with `tests/repo_template.py`,
  a tree with `shutil.copytree`). Never let two tests write the same
  fixture.
- **Wait on the fact, not a fixed time.** Poll for the thing you need
  (a file, a row, a port, a process gone) with a deadline from
  `time.monotonic()`, and make the deadline generous: a loaded machine is
  slow, a quiet one then finishes early. A fixed `time.sleep` is the
  worst case every time.
- **One server per class** when its tests don't change its state; stop
  it in `tearDownClass` or a class cleanup.
- **Each test passes on its own and in any order.** The runner may split
  a long class into chunks in separate processes, each running
  `setUpClass` again; a test that needs another's side effects breaks.

## Releases

A version is cut at each sprint close, by the PM, with one command on an
up-to-date `main`: `scripts/release.py --suggest` prints the next number,
`scripts/release.py X.Y.Z --dry-run` shows what would change, and
`scripts/release.py X.Y.Z` bumps the version (`pmtool/__init__.py`,
`plugin.json`), moves the `changes/` fragments into a dated `CHANGELOG.md`
section, commits "Release vX.Y.Z", makes the annotated tag `vX.Y.Z` and
pushes `main` and the tag together. The number is a minor for a sprint
with new or changed behaviour and a patch for fixes only (a fragment's
`section:` line decides: Fixed, Security and Docs are patch-only). Before
1.0 a breaking change (`section: Breaking`) is a minor too. It refuses,
changing nothing, when `main` is dirty, behind origin, the tag exists, a
`pm merge` is running, a file names the new version, or `scripts/check.sh`
has not passed on that tree; after the bump and before the commit it runs
the tests that read the version and, if they fail, puts the files back
and refuses. Tags only, no GitHub Release pages. [docs/releasing.md](docs/releasing.md)
has the details and how to undo a tag.
