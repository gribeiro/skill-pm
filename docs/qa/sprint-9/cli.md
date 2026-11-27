# QA Sprint 9: CLI and backend done definitions (qa-s9-cli)

- Main tested: `6800a9c` (worktree `pm/qa-s9-cli` with main merged in;
  first pass on `0e5eaaf`, all results identical). Main moved on to
  `1ee2c26` while this report was written; that wasn't re-run.
- `pm test` (scripts/check.sh) on that tree: PASS (compile, changelog,
  tests, smoke; 211.6 s on a machine running other suites; 141.7 s on
  `0e5eaaf`).
- QA tests: `python3 -m unittest discover -s tests/qa -t .` from the repo
  root: 61 tests, OK (expected failures=1), 386 s.
- How: every check runs the worktree's `bin/pm` in a subprocess with a
  throwaway `PM_DB`, `PM_HOME`, `HOME` (so worktrees land in the temp dir)
  and `PM_SECRETS=file`, in throwaway git repos; `PM_AGENT`/`CLAUDECODE`
  are dropped from the child (and set again on purpose for the trust
  checks). Merges use `--no-push --no-serve`; API checks start their own
  `pm serve --port 0`. Error paths are checked both ways: `--json` gives
  exit 2 and one `{"error": ...}` document, plain gives exit 2 and
  `pm: error:` on stderr (`S9Case.fails`). Probing helper:
  `scripts/qa/s9_probe.py`; done definitions dumped with
  `scripts/qa/s9_cli_defs.py`.
- Export/import: `pm board export|import` no longer exists (removed
  before Sprint 9, see docs/storage.md), so the "export/import
  round-trips" parts of storage-foundations, task-labels and
  task-relations have nothing to test; noted, not counted as failures.
- Browser parts of task-relations, task-templates, task-auto-archive,
  sprint-updates and feed-quiet-prefs belong to the board QA reports
  (board-core.md, board-pages.md); this report covers their CLI/API.

## Results

| Task | Result | Command / steps (test in tests/qa/test_cli_sprint9.py) | Notes |
| --- | --- | --- | --- |
| storage-foundations | pass | `StorageFoundations`: fresh temp DB has comments, sprint_updates, views, favourites, inbox_state, prefs, requests, request_messages, models (+ has_key, key_hint, no key column), projects.archive_after_days = 14, models seeded haiku/opus/sonnet; `pm comment add` over 16 KiB and `--author robot` fail with exit 2; `pm task drop --yes` cascades comments; `PUT/GET /api/prefs` work, `plugins.*` refused, an over-size value is a 400 | tests/test_storage.py exists and passes in check.sh. No export/import command any more (see above). |
| tests-faster | pass (caveat) | `TestsFaster`: `scripts/run_tests.py --help` has `--jobs` and `--serial`, check.sh calls it, README documents parallel/serial (`CHECK_JOBS`, `CHECK_SERIAL`); a full `python3 scripts/run_tests.py` on `0e5eaaf`: 1398 tests, OK (skipped=1), 10 jobs, 431.5 s, of which 241.7 s is test_check_script (it runs check.sh itself) | The 3x claim can't be re-measured fairly: the suite has grown (about 750 tests then, 1398 now) and several QA workers were running suites at the same time. check.sh took 141.7 s and 211.6 s here. |
| conflict-free-lists | pass | `ConflictFreeLists`: changes/ fragments + scripts/changelog.py run by check.sh, pmtool/routes/, split static/css/, CONTRIBUTING.md "Adding a feature without touching shared files", tests/test_parallel_features.py; every `pmtool/*_cli.py` is in the computed `cli.PLUGINS` | Screenshot diff and demo-branch test are covered by the delivered tests in check.sh. |
| merge-train | pass | `MergeTrain`: `pm merge a b c d` (one conflicting pair) merges in priority order, drops one conflicting branch, runs tests once, one `merge_batch` event; a branch adding broken.txt is bisected out and the rest land; dirty checkout, no slugs and an unknown slug are refused (exit 2, main unchanged); `pm merge --prepare a b` leaves tasks in progress | Held-task refusal covered by tests/test_merge_train.py. `pm merge --ready` with nothing ready exits 1 with an empty result (by design). |
| plugins-design | pass | `PluginDocs.test_design_doc`: docs/plugins/design.md has manifest (`pm-plugin.json` JSON example), a minimal `def setup(api)` plugin, mount/unmount, trust, `PM_NO_PLUGINS`, "Open questions" | |
| plugins-kernel | pass | `PluginsKernel`: plugins raising at import and at mount are added and enabled, `pm task add` still works, `pm plugin doctor` exits 1 naming both errors (text and `--json`); a plugin requiring a missing plugin can't be enabled; an invalid manifest is refused by `pm plugin add`; a disabled plugin's code is never imported | Cycles / version checks covered by tests/test_plugin_kernel.py. |
| plugins-xs-readme | pass | `PluginDocs.test_readme_names_docs_plugins`: README names `docs/plugins/` | |
| plugins-trust-gaps | pass | `PluginsTrust`: `pm plugin add` without a TTY and without `PM_PLUGIN_TRUST` is refused; with `PM_AGENT=1` or `CLAUDECODE=1` add/enable are refused even with `PM_PLUGIN_TRUST=1`; `pm prefs set plugins.*`, `plugin.hooks-bridge.files` and `plugins.hooks-bridge.files` refused; `pm hooks add` refused under `PM_AGENT=1`; design.md documents PM_AGENT and the limits | The real-DB rule (trust needs a terminal when PM_DB is the default DB) is not exercised here (QA never points pm at the real DB); covered by tests/test_plugin_trust.py. |
| test-fail-shadow | pass | `TestFailShadow`: tests/test_testcase_shadow.py exists and passes when run on its own; this QA file shadows no TestCase name | |
| task-labels (CLI/API) | pass | `TaskLabels`: `task add --label Bug --label ux` (lowercased), `task list --label`, `next --label`, `task update --add-label/--remove-label/--labels`, labels in `task show --json`; 33-char label refused on add and update; `GET /api/tasks/demo/a` has labels, `POST /api/tasks/demo/a {"labels"}` edits them, a 40-char label is a 400 | Non-ASCII labels (`café`) are refused with a clear message. |
| triage-inbox | pass | `TriageInbox`: `triage add --from --source worker`, `list` counts, `accept --priority --slug` makes a backlog task, `decline` needs `--reason`, `duplicate ID SLUG` comments on the task, `snooze --until`, `reopen`; unknown id/slug and a bad time are exit 2 | Accepting an accepted item and accepting onto an existing slug are refused with clear messages (probe). |
| task-relations (CLI) | pass (P2 bug filed) | `TaskRelations`: `--parent` on add/update, one level only, no cycles, unknown parent refused; parent with open children not in `pm next`; `progress` N of M; `pm status` says "Ready to close (all sub-tasks done): p" and leaves it open; `relate dup duplicate orig` moves dup to done, keeps detail, notes "Duplicate of orig"; related/unrelate; self-relation and bad kind refused | Bug `qa-bug-relate-reverse-duplicate-message` (P2): `pm task relate d2 duplicate d1` after `d1 duplicate d2` says "mark d2 a duplicate of d2 instead" (`test_reverse_duplicate_message`, expectedFailure). Triage #27: marking a parent with open children a duplicate leaves the children under a done duplicate. |
| task-templates (CLI) | pass | `TaskTemplates`: `template list` has bug, feature, board-feature, spike, follow-up (+ chore); `template show bug` has the Done-when section; `task add --template bug` gets its labels/skeleton, `--priority P0` overrides; unknown template exit 2; `task lint` exits 1 on unfilled `[[...]]`; a user template (PM_HOME/templates/tasks) and a project one (.pm/templates/tasks, beats built-in) are listed with their origin | |
| task-auto-archive (CLI) | pass | `TaskAutoArchive`: a task done "in January" (status event backdated in the temp DB) is left out of `task list` (counted in `archived`), shown by `--archived` and `--all`, `task show` says archived, hidden from `pm status` unless `--archived`; `--archive-after 0` shows it again; -1 and `abc` refused; moving it out of done un-archives it | 3651 days refused too (limit 3650). |
| sprint-updates (CLI) | pass | `SprintUpdates`: `sprint update --health at-risk --text`, text from stdin, `sprint updates --json` newest first, `sprint show` shows the latest, `sprint_update` event; bad health, unknown sprint, over-size text, empty text and no active sprint are exit 2 | |
| model-registry | pass | `ModelRegistry`: add/show/list/update/disable/enable/remove against a local stub provider; `set-key` from stdin (never a flag); `model test` calls `GET /v1/models` with `Bearer <key>`; `--api-key-env` wins when set; a 401 that echoes the key back is not printed; the planted key is in no CLI output, `--json`, `pm log`, the DB file or after remove the secrets file; secrets.json is 0600; presets, http/https only, duplicates, in-use and disabled-model guards; dead server exits 1; `PUT/DELETE /api/models/NAME/key` and `GET /api/models` never return the key; `POST /api/models` with a `file://` base URL is a 400 | |
| worker-runner | pass | `WorkerRunner`: a `command` model with a fake runner; `worker launch --dry-run` shows argv/env names only; launch puts the worktree under `$HOME/projects/.pm-worktrees/demo/w1`, records run #1, the runner gets the key in its env only; `worker ps` exited / failed (exit 3 -> run outcome failed); `worker stop` closes a sleeping run as abandoned; `worker logs` (and `--raw`) redact the key even when the runner prints it; `pm recover` shows no key; unknown task/model and logs with no run are exit 2 | Docs name which runner CLIs were tried (worker_runtime.py docstring: codex "not tried against a real codex binary"). |
| plugins-cli | pass | `PluginsCli`: `plugin list` (built-in burnup/gitlinks enabled, `--all` adds hooks-bridge), `add`, `enable`, `info` (text + json), command in `pm --help`, `doctor` clean, `disable` removes the command, `remove`; info/enable unknown, add missing path, remove built-in, add twice are exit 2; `--replace` works | |
| plugins-hooks | pass | `PluginsHooks`: a test plugin vetoes `pm run start` (also with `--force`), logs `plugin_veto`; `pm --no-plugins` bypasses it and says so on stderr; it vetoes `pm merge` (also with `--force`) and in a batch the vetoed task is dropped with reason plugin_veto; a hook raising on `comment_add` doesn't break `pm comment add`; hooks-bridge: `pm hooks add hooks.json` (PostEvent on task_add ran, PreRunStart exit 2 blocked `pm run start` with the hook's stderr), `pm hooks remove` lifts it | Timeouts covered by tests/test_plugin_hooks.py. |
| plugins-xs-design-questions | pass | Answers are in the task notes; their effects checked: `--no-plugins`/`PM_NO_PLUGINS` (stderr note), reserved `plugins.` prefs, pmtool/paths.py, merge-train batch veto, `--force` not bypassing vetoes (see plugins-hooks) | Decision task; no product code of its own. |
| plugins-xs-wiring | pass | `PluginDocs.test_core_wiring_doc_and_paths` + plugins-cli/hooks rows: `pm plugin` is a command, plugin commands mount into `pm --help`, events reach hooks, merge/run-start vetoes work | Applied by plugins-core-wiring. |
| plugins-core-wiring | pass | `PluginsExample`, `PluginsHooks`: the example plugin's command and hook and a veto work end to end against a temp DB; `PM_NO_PLUGINS=1` and `--no-plugins` unmount everything | |
| plugins-xs-builtin-choice | pass | `PluginsOnTheBoard.test_libraries_kept`: pmtool/burnup.py and pmtool/gitlinks.py stay as libraries, built-in plugin dirs exist | Decision task. |
| plugins-example | pass | `PluginsExample.test_hello_end_to_end`: `plugin add examples/plugins/hello`, `enable`, `doctor`, `task add`, `pm hello Ada` -> "Hello, Ada! 1 new task(s) greeted in demo.", `--json` greeted 1, gone under `--no-plugins`/`PM_NO_PLUGINS`; on a real `pm serve --port 0`: `/api/x/hello/greeted` lists the task, `/api/plugins` lists `/x/hello/hello.js`, which is served | docs/plugins/authoring.md exists. |
| plugins-builtin | pass | `PluginsOnTheBoard`: `/api/x/burnup?project=demo&sprint=S1` answers 200 and burnup lists modules; after `pm plugin disable burnup` the route is a 404 and no module is listed | Board rendering is in the board QA reports. |
| qa-on-sprint-close | pass | `QaOnSprintClose`: `project set --qa` creates squad qa with the default scope and shows it in `project show`; closing "Sprint 1" with a done task creates `qa-sprint-1` for squad qa in the next sprint whose brief has the delivered task and its done definition, `qa.launch_cmd` set; closing again is refused and no second QA task exists; `--no-qa` keeps the squad and creates nothing; docs/qa/checklist.md exists; README documents `pm project set --qa` | `--qa-squad "Bad Name!"` is silently normalised to `bad-name` (fine). |
| merge-off-main | pass | `MergeOffMain`: `pm merge bad` whose test fails leaves main's sha, a clean status, no MERGE_HEAD, no extra worktree and the task not done; a passing single merge lands and marks done | The second-process read of the base ref during a failing integrate is covered by tests/test_merge_off_main.py. |
| rename-to-servicepm | pass | `RenameToServicePM`: README's heading is the ServicePM logo (alt "ServicePM") and the prose says "ServicePM (`pm`)", index.html title starts "ServicePM", secrets_store SERVICE is still claude-pm, `pm --help` still says `usage: pm` and never "claude-pm" | The heading is an `<h1>` logo, not a "# ServicePM" text line. |
| project-rename-command | pass | `ProjectRename`: a project with tasks, a dependency, a sprint, a comment and a triage item: `--dry-run` changes nothing; the rename moves everything (no rows left under the old id, task ids rewritten, deps kept, other projects untouched); pm inside the repo finds the new id; a worktree under `.pm-worktrees/demo/a` moves to `.pm-worktrees/renamed/a` and branch pm/a stays; existing NEW, invalid NEW, unknown OLD and OLD == NEW are refused | The running-worker / open-request refusal is covered by tests/test_project_rename.py (an open request would start the assistant). |
| feed-quiet-prefs | pass | `FeedQuietPrefs`: static/feed-quiet.js registers pref_set, pref_unset, inbox_*, favourite_move as `{ quiet: true }`; `pm prefs set/unset` still log `pref_set`/`pref_unset` (`pm log`); `GET /api/events?skip=pref_set,pref_unset` leaves them out; empty pref key is exit 2 | The "nothing added to the feed in a browser" part is for the board QA. |
| assistant-test-flake | pass | `AssistantTestFlake`: `TestRuntime.test_crash` run 5 times in a row (alongside the rest of this suite) passes; assistant.py builds the failure detail with "exit status" | A related older backlog bug, flaky-assistant-test-crash, is still open in the DB; this task seems to have fixed it (PM may close it). |
| liveness-ps-failure | pass | `LivenessPsFailure`: `squad launch api --dry-run --budget 0` -> budget null, no `--max-budget-usd`, note "same as --no-budget"; `--no-budget` -> null; `--budget 3` passes the cap; `--budget -1`, `--budget 1 --no-budget`, unknown squad and resume of a never-launched lead are exit 2; SKILL.md has "never end your turn while a worker is running" | The ps-failure simulation and needs_resume flag are covered by tests/test_squad_liveness.py and tests/test_squad_needs_resume.py. |

Tally: 32 pass, 0 fail. One P2 bug filed against task-relations (a wrong
error message; the done definition itself holds).

## Bugs filed

| Slug | Priority | Task | What |
| --- | --- | --- | --- |
| qa-bug-relate-reverse-duplicate-message | P2 | task-relations | `pm task relate d2 duplicate d1` (d1 already a duplicate of d2) suggests "mark d2 a duplicate of d2 instead" |

## Observations (triage)

- #27: marking a parent with open sub-tasks a duplicate leaves the
  children under a done duplicate, with no warning.
- The older backlog bug `flaky-assistant-test-crash` looks fixed by
  assistant-test-flake.
