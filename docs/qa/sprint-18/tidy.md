# QA Sprint 18: tidy the QA suites for the current main

Task `qa-s18-tidy`, branch `pm/qa-s18-tidy`. Run 1 (cut off by a usage
limit, its work checkpoint-committed) and run 2 (this file), 2026-11-29.
Main merged into the branch twice: `723c362` (run 1, main at `e670be5`)
and `75629cf` (run 2, main at `cd18a64`; no conflicts). Main's own updates
to `test_board_s12/s13`, `test_cli_sprint12/13` and `s12_core_probe.py`
(`b4f89bf`) are kept as main wrote them; this run only adds to them where
they still drove the old Insights page.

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
| `scripts/qa/board_pages_qa.py`, `scripts/qa/s12_core_sweep.py` | The same 405 probe line is not recorded as a page / console error (`CAPS_PROBE`), so every module on these harnesses (`test_board_s12` CoreSweep: 18 findings, all this line) treats it alike | Same reason as the row above. |
| `scripts/qa/run_modules.py` | `--browser` sets `PM_BROWSER_TESTS=1`; agent markers dropped from the child | To run the Chrome modules headless without an env prefix. |
| `tests/qa/test_cli_sprint12.py` | `test_insights_pref_round_trip`: the `board.insights` pref is in `insights-findings.js` (`{window}`) | The pref moved with the page's window control in `insights-page-2` (`b4f89bf`). |
| `tests/qa/test_cli_sprint12.py` | `test_reserved_keys_api_and_doctor_key_clash`: go keys `i k n r s t` | G then R opens the Roadmap since `roadmap-view` (`4a21d0c`, merged `821bb4a`). |
| `tests/qa/test_cli_sprint12.py` | `test_ensure_status_stop_and_the_token`: `/api/info` keys add `code` and `self_restart` (the token still in none of them) | `self_restart` since `board-restarts-itself-when-stale` (`2599dc8`, merged `49f4fbd`); `code` (the running checkout) since `fix-s18-real-home-guard` (`9fb78f2`, merged `47db96b`). |
| `tests/qa/test_kb_s16.py` | `test_design_guide_readme` looks for `pm kb` in README's whole first section, not its first 3,000 characters | The Features section grew past 3,000 characters with the Sprint 18-19 features; the `pm kb` line is still there (README line 32). |
| `tests/qa/test_board_pages_s11.py` | `HeaderWords`: on the Board at 1440-1599 the Inbox, Triage and Requests words may be gone, always all three together; on `/settings` and `/triage` they show | "View links first" (`01f258e`, `static/nav-room.js`, docs/design/direction.md): on the Board's full row the view links take room first and one step drops the three words. Seen gone on `/` at 1440 on `cd18a64`. |
| `tests/qa/test_board_s11.py` | `test_squads_page_hides_sprint_picker_and_show_closed`: on the Board, Show closed shows or has given way (`data-room~=closed`) | Same rule: a later step drops Show closed (Settings > Board has it); seen at 1024. |
| `tests/qa/test_board_s12.py` | `CarriedOverDuplicate`: when Show closed has given way, the same checkbox is switched by script | Same rule (seen at 1024 dark). |
| `tests/qa/test_board_pages_s12.py` | `test_link_command_menu_and_back`: the Hello link shows on the Board at 1024 | "View links first" (`01f258e`): a plugin's link shows on every view from 1024 px, the Board included; it used to be hidden there. The command menu's Go to Hello is still checked. |
| `scripts/qa/s15_board_lib.py` | Theme look: the card's meta row is checked against the body font, the sprint strip's shadow against `--shadow-panel` (none unless a theme sets it) | Design pass 2 (`c771e58`, merged `5f6d71e`; docs/design/direction.md: "figures in the body font, flat panels"): `.meta` is `--font-figures` (= the body font) and panels use `--shadow-panel: none`. |
| `scripts/qa/s18_board_lib.py`, `tests/qa/test_board_s18.py` | `tab_walk` records the stops it did not mark (`strays`) in the results JSON | Diagnostics for a Tab-walk miss on Squads at 1440 seen once in the full run (see Results). |
| `scripts/qa/s18_roadmap_lib.py`, `tests/qa/test_nudges_s18.py` | `P = (`, `EVIDENCE_DIR = ` spacing | Typos. |

### New tests for the regressions found

| File | Test | Bug |
| --- | --- | --- |
| `tests/qa/test_standalone_s15.py` | `HomeRaces.test_migrate_checked_before_another_ran_refuses_after_it` (expectedFailure); `test_two_migrations_at_once` leaves a `[0, 0]` where both said Done to it | `qa-bug-migrate-after-preflight-redoes-migration` |
| `scripts/qa/s15_migrate_kill.py` | `QA_S15_KILL=gate:SECONDS`: hold a migrate between its checks and its lock until `$QA_S15_GO` exists | (the deterministic repro) |
| `scripts/qa/s15_standalone_probe.py` | probes `two_migrations`, `redo_after_preflight` (logs in `docs/qa/sprint-15/standalone-logs/`) | same |
| `tests/qa/test_board_s18.py` | `SurfaceDetails.test_bug_plugin_board_panel_shows_on_squads` (expectedFailure); a `KNOWN` entry for the Squads page head it moves | `qa-bug-plugin-board-panel-shows-on-squads` |
| `scripts/qa/s18_tidy_squads_probe.py` | the Squads page watched for 45 s | same |
| `tests/qa/test_board_s14.py` | `SimpleViewWidths.test_bug_phone_filters_taller_than_screen` (expectedFailure); `test_every_width_and_theme` and `test_combined_options_at_390_and_1024` leave 390 px to it | `qa-bug-phone-filters-taller-than-screen` |
| `scripts/qa/s18_tidy_simple_probe.py` | the phone header with Filters open, measured | same |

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

On `pm/qa-s18-tidy` (main `cd18a64` merged), final run of each module
(after its fixes; `--browser` for the Chrome ones):

| Module | Ran | Result | Expected failures (open bugs) | Seconds |
| --- | --- | --- | --- | --- |
| `test_cli_sprint9.py` | 61 | OK | 0 | 56 |
| `test_cli_sprint10.py` | 46 | OK | 0 | 87 |
| `test_cli_sprint11.py` | 35 | OK | 0 | 54 |
| `test_cli_sprint12.py` | 41 | OK (3 stale pins fixed) | 0 | 210 |
| `test_cli_sprint13.py` | 14 | OK | 0 | 61 |
| `test_cli_sprint14.py` | 53 | OK | 0 | 181 |
| `test_cli_s15.py` | 34 | OK | 0 | 142 |
| `test_kb_s16.py` | 51 | OK (1 stale pin fixed) | 0 | 203 |
| `test_roadmap_s18.py` | 34 | OK | 1 (`qa-bug-pm-roadmap-env-widens-rights`) | 211 |
| `test_nudges_s18.py` | 38 | OK | 0 (5 removed: all pass) | 192 |
| `test_security_s11.py` | 150 | OK | 0 | 259 |
| `test_security_s12.py` | 313 | OK, 39 skipped (strict/browser) | 0 | 12 |
| `test_security_s13.py` | 404 | OK, 54 skipped | 0 | 21 |
| `test_security_s14.py` | 182 | OK, 3 skipped | 0 | 45 |
| `test_security_s15.py` | 105 | OK, 1 skipped | 0 | 37 |
| `test_security_s18.py` | 391 | OK, 18 skipped | 132 (masking round 8 and `qa-bug-run-failure-detail-masked-whole`, being fixed by supervisor workers: kept) | 44 |
| `test_hosts_s14.py` | 29 | OK | 0 | 39 |
| `test_standalone_s15.py` | 86 | OK | 1 (`qa-bug-migrate-after-preflight-redoes-migration`) | 239 |
| `test_guard_server_s18.py` | 49 | OK, 1 skipped (by design: `ParseTimeNoLink.test_fresh_home_with_app_link`) | 0 (6 removed: all pass, in both homes) | 143 |
| `test_board_s18.py` | 31 | OK | 8 (the 7 open board bugs, `qa-bug-plugin-board-panel-shows-on-squads`) | 660 |
| `test_board_s12.py` | 24 | OK | 0 | 1919 |
| `test_board_core.py` | 29 | OK | 0 | 161 |
| `test_board_kb_s16.py` | 10 | OK | 0 | 47 |
| `test_board_pages.py` | 57 | OK | 0 | 216 |
| `test_board_pages_s10.py` | 31 | OK | 0 | 195 |
| `test_board_pages_s11.py` | 32 | OK | 0 | 403 |
| `test_board_pages_s12.py` | 29 | OK | 0 | 398 |
| `test_board_s10.py` | 37 | OK | 0 | 269 |
| `test_board_s11.py` | 27 | OK | 0 | 488 |
| `test_board_s13.py` | 18 | OK | 0 | 310 |
| `test_board_s14.py` | 44 | OK | 1 (`qa-bug-phone-filters-taller-than-screen`) | 780 |
| `test_board_scroll_bottom.py` | 5 | OK | 0 | 36 |
| `test_board_themes_s15.py` | 34 | OK | 0 | 370 |

`pm test` on the worktree: PASS (3,359 tests, 170 s), with one FLAKY
product test, `test_host_trial.HostTrialReportTest.test_report_fills_the_codex_column`
(the host trial's sprint close started the Insights analyst, `claude -p`):
not QA code, filed to triage #109.

Not reproduced: in the first full `test_board_s18` run (two other suites
and a probe running at once) `Keyboard.test_tab_reaches_every_control`
missed 17 stops of the Squads list at 1440 (56 presses for 36 stops). Run
alone, and in the second full run, every stop was reached (36 of 36), with
no stray stop; `tab_walk` now records strays so a repeat says where focus
went. Treated as load, not filed.

## Bugs filed

| Slug | Priority | One line | Test |
| --- | --- | --- | --- |
| `qa-bug-migrate-after-preflight-redoes-migration` | P0 | A `pm home migrate` that passed its checks before another one finished takes the lock after it and runs the whole migration again, copying the frozen old database over the new one: a task written after the move is lost (7 -> 6 tasks). Happens on its own about 1 round in 5 with two migrations at once | `test_standalone_s15.HomeRaces.test_migrate_checked_before_another_ran_refuses_after_it` |
| `qa-bug-phone-filters-taller-than-screen` | P1 | At 390 x 844 the sticky header with Filters open is 1,124 px tall: Views, Display, Simple view, the search box, the chips and the label filter are below the screen and stay there when the page scrolls | `test_board_s14.SimpleViewWidths.test_bug_phone_filters_taller_than_screen` |
| `qa-bug-plugin-board-panel-shows-on-squads` | P2 | After the board's refetch on `/squads` (about 15 s) a plugin's board panel (`board.onRender`) shows above the Squads list and moves its head 20 px down; Inbox, Triage and Insights hide it | `test_board_s18.SurfaceDetails.test_bug_plugin_board_panel_shows_on_squads` |

Triage #109 (not QA code): the flaky host-trial product test above.
