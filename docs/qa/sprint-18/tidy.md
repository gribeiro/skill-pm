# QA Sprint 18: tidy the QA suites for the current main

Task `qa-s18-tidy`, branch `pm/qa-s18-tidy`. Run 1 (cut off by a usage
limit, its work checkpoint-committed) and run 2 (this file), 2026-11-29.
Main merged into the branch twice: `723c362` (run 1, main at `e670be5`)
and `75629cf` (run 2, main at `cd18a64`). No conflicts in QA files.

Every module ran with `python3 scripts/qa/run_modules.py` (the browser
modules with `--browser`, new in this run: it sets `PM_BROWSER_TESTS=1`),
each `pm` and board server on a temp `HOME`, `PM_DB`, `PM_HOME`,
`PM_SECRETS=file`, free ports.

## Changes, each with its reason

### Run 1

| File | Change | Reason |
| --- | --- | --- |
| `tests/qa/test_nudges_s18.py` | 5 expectedFailures removed (`RunningLeadDelivery.test_concurrent_reads_by_the_lead_show_a_message_once`, `.test_lead_output_lost_mid_read_keeps_the_message`, `FailedWakeSaid.test_resumed_lead_at_budget_cap_says_budget`, `.test_resumed_lead_at_turn_cap_says_turn_cap`, `.test_startup_death_notice_names_the_error`) | Fixed by `fix-s18-lead-messages` (`8f9bfeb`); the four bugs are done. |
| `tests/qa/test_nudges_s18.py` | `test_never_launched_is_said` also checks the text thread's `Lead: not started` | New in `fix-s18-lead-messages` (`8f9bfeb`, docs/squad-messages.md 12.5); was triage #91. |
| `tests/qa/test_guard_server_s18.py` | 6 expectedFailures removed (`test_plugin_doctor`, `test_foreground_serve_writes_nothing_in_the_real_home`, `test_ensure_from_a_copy_leaves_the_installed_board_alone`, `test_ensure_from_a_copy_starts_nothing_on_the_real_home`, `test_database_in_a_subfolder_of_the_real_home`, `test_newer_rollback_journal_database_left_as_it_was`); `EveryLeafCommand.KNOWN = ()` | Fixed by `fix-s18-real-home-guard` (`47db96b`); the four bugs are done. |
| `tests/qa/test_guard_server_s18.py` | `test_ensure_from_a_copy_leaves_the_installed_board_alone` catches `(ValueError, KeyError)` | A refused `pm --json serve --ensure` now prints `{"error": ...}` (no `pid`) since `47db96b`. |
| `scripts/qa/*`, `tests/qa/test_cli_sprint9.py` | Every real-data guard lists `~/.skillpm` (and its `pm.db`) before `~/.servicepm` and `~/.claude/pm`: `board_pages_qa`, `s9_probe`, `s11_secrets_lib`, `s14_hosts_lib` (doc), `s15_batch_capture`, `s15_board_lib`, `s15_cli_lib`, `s15_standalone_lib` (doc), `s16_kb_lib`, `s18_guard_lib`, `s18_nudges_lib`, `s18_roadmap_lib` | The data home is `~/.skillpm` since `skillpm-home` (`2ed3399`). |
| `scripts/qa/s18_guard_lib.py`, `tests/qa/test_guard_server_s18.py` | The fake real home is `~/.skillpm` (with `app` link); new classes `NonInstalledCopiesRefusedServicePM`, `PathTricksServicePM`, `InstalledPathWorksServicePM` rerun the guard on a home from before the rename (`~/.servicepm` holding the data and the app link, not migrated) | `2ed3399`: the guard must hold for both homes (`install_guard.py`, `home.app_link`). |
| `tests/qa/test_standalone_s15.py` | `EveryCommandRefuses.FIX`: full argument lines for `insights add`, `roadmap ask`, `roadmap answer`, `roadmap item move`, `squad ask`, `squad answer`; the lookup tries 3-word commands too | See "EveryCommandRefuses" below. |
| `tests/qa/test_standalone_s15.py` | `HomeKills.test_random_external_sigkill` seeds 1,200 files, not 400 | 400 files migrated in 0.198 s on `e670be5`, under the test's 0.2 s kill window floor: the test measured nothing. A test-timing change, not a product change. |
| `tests/qa/test_cli_sprint9.py` | `PluginsCli`: `pm --help` checks the epilog's `pm plugin list` and `pm hello --help`; a disabled plugin's command fails | `pm --help` no longer lists plugin commands (it would open the database): `real-db-migration-guard` (`604b8cc`). |

### Run 2

| File | Change | Reason |
| --- | --- | --- |
| every QA env builder (`board_pages_qa`, `s9_probe`, `s11_secrets_lib`, `s15_batch_capture`, `s15_board_lib`, `s15_standalone_lib`, `s16_kb_lib`, `s18_guard_lib` x2, `test_cli_sprint9`, `test_cli_sprint11`) | `PM_INSIGHTS_AUTO=0` | `pm sprint close` starts the Insights analyst (a `claude` run) since `insights-analyst-run` (`e670be5`); `tests/__init__.py` sets it for product tests, and a QA helper that builds its own env or runs outside the tests package (`scripts/qa/*_probe.py`) did not. Builders that copy `os.environ` inside the tests package already had it; it is explicit now where pm can close a sprint. |
| `tests/qa/test_board_s18.py` | `page_errors()` ignores Chrome's log line for `GET /api/insights/<p>/0/react` answering 405 (or 404) | Not a bug: the rebuilt Insights page probes whether this pm has the reaction routes with a GET that answers 405 when the POST route exists and 404 when it does not (`pmtool/static/insights-react.js` `probe()`; `insights-reactions` `1422d61`, `insights-page-2` `b4f89bf`). The route is `POST insights/<project>/<insight>/react`. This was run 1's last open failure (the 405 at every width). |
| `scripts/qa/s18_board_lib.py` | The Insights surface is ready when `.ins-findings .fnd-body` exists (was `main svg, .insights-empty`) | The old charts page went in `b4f89bf`. |
| `tests/qa/test_board_s12.py` | `test_comment_ask_new_task_view_pref`: the Insights pref write is the findings' window control (`.fnd-window button[data-window=sprint/all]`, pref `board.insights`); `fresh()` waits for `.ins-findings` | The range control (`.ins-range`) and panels went with the old page (`b4f89bf`); the window control replaces the range. |
| `scripts/qa/s12_core_sweep.py` | The three Insights surfaces look at the new page (findings loaded, every "and N more" evidence list open, a project with nothing closed) | Same (`b4f89bf`): `.ins-panel`, `.ins-tip`, `.ins-table-toggle` no longer exist. |
| `scripts/qa/run_modules.py` | `--browser` sets `PM_BROWSER_TESTS=1`; agent markers dropped from the child | To run the Chrome modules headless without an env prefix. |
| `scripts/qa/s18_roadmap_lib.py`, `tests/qa/test_nudges_s18.py` | `P = (`, `EVIDENCE_DIR = ` spacing | Typos. |

## EveryCommandRefuses: decision

Pinned, not filed. `pm roadmap ask` / `pm insights add` (and `roadmap
answer`, `roadmap item move`, `squad ask`, `squad answer`) have a required
argparse group (`--file | --data`, `--to | --up | --down`). With the bare
line the test built, argparse exits 2 with its usage error before pm opens
anything, so the migration message is never reached; that is the same for
every command's usage error, nothing is read or written (the test's tree
and row counts prove it), and the exit code is the same 2. The test now
gives those commands a full line, and each reaches the migration refusal.

## Results

RESULTS

## Bugs filed

BUGS
