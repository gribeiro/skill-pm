# QA Sprint 19: report

Sprint 19 ("Talk to a squad: messages between you, the PM and a squad
lead"), 62 delivered tasks. This is the final report: it replaces the
partial one `qa-s19-land-what-is-done` wrote on 2026-12-01 and folds in the
five QA parts and the Sprint 20 process fix:

| Part | Task | Report |
| --- | --- | --- |
| CLI, squad messages, small fixes, new commands | `qa-s19-cli` | [sprint-19/cli.md](sprint-19/cli.md) |
| Security without masking (network login gate, `pm update`, agent refusals) | `qa-s19-security` | [sprint-19/security.md](sprint-19/security.md) |
| SkillPM home, real-home guard, `pm update`, release script | `qa-s19-home` | [sprint-19/home.md](sprint-19/home.md) |
| The board in Chrome | `qa-s19-board` | [sprint-19/board.md](sprint-19/board.md), [board-evidence.md](sprint-19/board-evidence.md) |
| Old suites against the current main | `qa-s19-tidy` | [sprint-19/tidy.md](sprint-19/tidy.md) |
| QA helpers that outlived a killed test | `qa-test-under-load-leaves-cpu-burners` | [sprint-20/cpu-burners.md](sprint-20/cpu-burners.md) |
| The real squad-message run (added 2026-12-01, not by QA) | `qa-bug-squad-msg-real-run-not-written-up` | [sprint-19/squad-msg-real-run.md](sprint-19/squad-msg-real-run.md) |
| This report, the three Squads classes re-run | `qa-s19-report` | this file |

**Base:** `squad/qa` at **`9518c618`** (2026-12-01; main of 2026-12-01
merged, with the five QA parts). The parts tested on these mains: board run
2 on `73c66b0`, home on `9716bdb` then re-run with main of 2026-12-01, cli
from `d2f1371e`, security from `e689300e`, tidy on `73c66b0` then main of
2026-12-01. This report re-ran three board classes on `9518c618`.

**How this pass ran:** a targeted run, not a full one. The machine's load
average was about 100 the whole time and the QA squad worked under a cap of
60 USD, so each part ran only its new module and the classes it cites, one
process tree and one headless Chrome at a time. No full suite ran (see
"Suites run and not run").

**Masking frozen by the user on 2026-11-30: not tested; the contract test runs in every merge.**

## Summary

| | Passed | Failed | Not tested | Rows |
| --- | --- | --- | --- | --- |
| Delivered product tasks | 41 | 1 | 11 | 53 |
| New features | 5 | 2 | 0 | 7 |
| Checklist sections | 7 | 0 | 4 | 11 |
| **All rows** | **53** | **3** | **15** | **71** |

The 9 QA tasks among the 62 delivered are listed apart, not rated. Open
bugs from this pass: one P0 (a done definition: `squad-msg-real-run`'s
write-up), one P1 (`pm update` by a host agent outside a project), one P2
(`pm kb confirm` twice), plus the masking P2 `qa-bug-overmask-path-dotted-code-after-name`
left in the backlog by the freeze.

## Results per delivered task

From `python3 scripts/qa/s9_sprint_tasks.py 'Sprint 19'` (62). "Where"
names the part's report; its row there has the steps.

### Product tasks (53)

| # | Task | Result | Where | Evidence |
| --- | --- | --- | --- | --- |
| 1 | `squad-msg-store` | passed | cli | `test_nudges_s18.UnreadCounts.test_counts_per_reader`, `Rights.test_who_may_do_what`, `Rights.test_board_has_no_ask_route_and_writes_as_you` |
| 2 | `squad-msg-lead` | passed | cli | `test_nudges_s18.RunningLeadDelivery` 5/5 |
| 3 | `squad-msg-board` | passed | board | `test_board_s19.SquadThread` 5 OK on 2026-12-01 (the unread race `qa-bug-squad-card-unread-stays-after-reading` fixed and its mark removed) |
| 4 | `qa-bug-lead-parallel-reads-show-message-twice` | passed | cli | `RunningLeadDelivery.test_concurrent_reads_by_the_lead_show_a_message_once` |
| 5 | `qa-bug-lead-message-lost-when-output-unread` | passed | cli | `RunningLeadDelivery.test_lead_output_lost_mid_read_keeps_the_message` |
| 6 | `qa-bug-checkout-plugin-doctor-writes-real-home` | passed | home | `test_home_s19.GuardInEachHome` |
| 7 | `qa-bug-guard-misses-real-home-subfolders` | passed | home | `GuardInEachHome` (`backups/`, `PM_HOME` subfolder, three homes) |
| 8 | `qa-bug-checkout-serve-writes-real-home` | passed | home | `ServeFromACopy` |
| 9 | `fix-s18-lead-messages` | passed | cli | the two `RunningLeadDelivery` tests above, no longer expectedFailure |
| 10 | `fix-s18-real-home-guard` | passed | home | its four bugs, rows 6-8 and 33 |
| 11 | `qa-bug-provider-key-prefixes-unknown` | NOT tested | - | masking frozen |
| 12 | `qa-bug-secret-names-subscription-key-passcode-se` | NOT tested | - | masking frozen |
| 13 | `qa-bug-secret-continued-on-next-line-kept` | NOT tested | - | masking frozen |
| 14 | `qa-bug-key-body-lines-with-prefix-kept` | NOT tested | - | masking frozen |
| 15 | `qa-bug-url-password-before-markdown-brace-semico` | NOT tested | - | masking frozen |
| 16 | `qa-bug-password-separators-arrow-qeq-set-kept` | NOT tested | - | masking frozen |
| 17 | `qa-bug-generated-value-read-as-regex-or-empty-qu` | NOT tested | - | masking frozen |
| 18 | `masking-judge-every-token` | NOT tested | - | masking frozen |
| 19 | `qa-bug-migrate-after-preflight-redoes-migration` | passed | home | `test_migrate_checked_before_another_finished_refuses`, `test_two_migrations_at_once` (re-run 2026-12-01) |
| 20 | `squad-msg-real-run` | **failed** at QA's check; since then written up | cli | Done definition "the run is written up in docs/qa/ and problems are filed": no docs/qa/ page held the run. P0 `qa-bug-squad-msg-real-run-not-written-up`. The real run itself is outside QA's rules (a real lead). Since then: run on 2026-11-29, written up on 2026-12-01 from the record in [sprint-19/squad-msg-real-run.md](sprint-19/squad-msg-real-run.md) (running lead: seen; stopped lead: woken and answered, no change of course asked; a lead's question to the user: not seen; cost: not recorded). Not yet re-checked by QA |
| 21 | `squad-wake-never-silent` | passed | cli, board | `test_nudges_s18.StoppedLeadWake` 8/8, `FailedWakeSaid` 10/10; board `WakeNeverSilent` (see "The three Squads classes") |
| 30 | `rename-to-skillpm` | passed | board | `Rename`: 10 views x 3 widths x 2 modes (run 2, `73c66b0`) |
| 31 | `skillpm-home` | passed | home | every point; its two P2s fixed 2026-11-30, tests pass 2026-12-01 |
| 32 | `needs-you-simple-ask` | passed | board, cli | board `NeedsYou` 8 kinds at 390/1024/1440 light and dark; CLI `test_cli_s19.NeedsYouBuiltIn`, `NeedsYouAskApi` |
| 33 | `qa-bug-newer-schema-db-switched-to-wal` | passed | home | `NewerSchema` (header bytes unchanged) |
| 34 | `serve-ensure-from-worktree` | passed | home | `EnsureFromAnotherWorktree` |
| 35 | `readme-screenshots` | passed | board | `DocsVsBoard` 7 OK on 2026-12-01 (P2 `qa-bug-docs-readme-roadmap-shot-predates-move` fixed) |
| 36 | `qa-bug-run-failure-detail-masked-whole` | NOT tested | - | masking frozen |
| 37 | `squads-list-board-on-top` | passed | board | `BoardVsSquads` re-run on `9518c618` (see "The three Squads classes") |
| 38 | `qa-bug-nav-later-link-stays-after-one-gives-way` | passed | board | `HeaderRule`: 13 widths x 11 views (`73c66b0`) |
| 39 | `qa-bug-phone-sprint-name-cut-mid-word` | passed | board | `PhoneAndEllipsis`, 390 light and dark |
| 40 | `request-wait-restarts-on-new-code` | passed | cli | `test_cli_s19.RequestWaitFollowsAMerge` (same pid re-executed after a real `git merge`) |
| 41 | `fix-s18-board-docs` | passed | board | through its parts (rows 38, 39, 47, 55-59) |
| 42 | `insights-act-counts-from-one` | passed | cli | `InsightsActCountsFromOne` |
| 43 | `host-trial-no-analyst` | passed (read, not run) | cli | `scripts/host_trial.sh` sets `insights.auto false`; product tests `tests/test_host_trial.py` cover it (read only; the product suite was not run) |
| 44 | `roadmap-show-fence-for-agents` | passed | cli | `RoadmapShowFenced`: 7 agent roles, fence ends of 3-40 backticks, `~~~`, forged dialogue |
| 45 | `small-fixes-s19` | passed | cli | rows 42, 43, 44 |
| 46 | `rollback-freeze-before-move-aside` | passed | home | `RollbackFreeze` (re-run 2026-12-01) |
| 47 | `qa-bug-phone-filters-taller-than-screen` | passed | board | `PhoneAndEllipsis`, 390 light and dark |
| 48 | `qa-bug-generated-full-ascii-values-kept-round-8` | NOT tested | - | masking frozen |
| 50 | `qa-bug-wake-at-cap-says-exit-status-0` | passed | cli | `FailedWakeSaid.test_resumed_lead_at_a_cap_is_said`, `_at_budget_cap_says_budget`, `_at_turn_cap_says_turn_cap` |
| 51 | `qa-bug-wake-startup-death-quotes-traceback-heade` | passed | cli | `FailedWakeSaid.test_startup_death_notice_names_the_error`, `.test_detached_wake_dies_at_startup` |
| 52 | `squad-say-never-launched` | passed | cli | `FailedWakeSaid.test_never_launched_is_said` |
| 53 | `kb-import-test-in-lead-session` | passed (read, not run) | cli | `tests/test_kb_import.py` `TestEndToEnd.setUp` drops the inherited agent markers (read only) |
| 54 | `qa-bug-pm-roadmap-env-widens-rights` | passed | cli | `test_roadmap_s18.TestRights` 17/17 |
| 55 | `qa-bug-ellipsis-cuts-words-in-update-and-triage` | passed | board | `PhoneAndEllipsis`, 4 themes |
| 56 | `qa-bug-phone-show-requests-command-does-nothing` | passed | board | `PhoneAndEllipsis`, 390 light and dark |
| 57 | `qa-bug-docs-readme-pass2` | passed | board | `DocsVsBoard` 2026-12-01 |
| 58 | `qa-bug-docs-readme-agents-pass2` | passed | board | `DocsVsBoard` 2026-12-01 |
| 59 | `qa-bug-docs-contributing-shortcut-sections` | passed | board | `DocsVsBoard` 2026-12-01 |
| 60 | `qa-bug-plugin-board-panel-shows-on-squads` | passed | board | `BoardVsSquads.test_squads_alone_with_fast_timers` on `9518c618` |
| 61 | `qa-bug-insights-page-test-stale-none-state` | NOT tested | - | a product test's fix; the product suite and `tests/test_insights_page.py` (Chrome) were not run in this targeted pass |
| 62 | `qa-bug-plugin-render-hook-waits-for-next-render` | passed | board | `PluginRenderHook`, 1024 dark and 1440 light (`73c66b0`) |

Board rows not marked otherwise are from board run 2 on `73c66b0`
(2026-11-30); since then only `SquadThread`, `DocsVsBoard` (2026-12-01) and
the three Squads classes (this report) were re-run.

### QA's own tasks (9, not rated)

`qa-sprint-18` (22), `qa-s18-nudges` (23), `qa-s18-guard-server` (24),
`qa-s18-design` (25), `qa-s18-roadmap` (26), `qa-s18-security` (27),
`qa-s18-tidy` (28), `qa-s18-report` (29), `qa-s18-followup` (49): QA work,
reported in [sprint-18.md](sprint-18.md).

## New features in scope

| Feature | Result | Where | Evidence |
| --- | --- | --- | --- |
| `pm update` (`pm-update-command`, 9716bdb; PM-only b0cbe49; daily auto-update) | **failed** (1 P1) | home, security | User path passes: main case, `--check`, `--dry-run`, numeric tag order, every refusal, the lock, a migration, the board restart, the backup (`test_home_s19.Update*`, `UpdateAsUserAndAgent`); agents refused inside a project; the switch off runs 0 git commands (`AutoUpdateSwitch`). Fails: a host agent that is not the PM moves the install with plain `pm update` outside any project (`test_security_s19...test_host_agent_outside_a_project_refused`, expectedFailure, P1 `qa-bug-pm-update-host-agent-outside-project`) |
| kb how-to-record brief on an empty base | passed | cli | `test_cli_s19.KbBriefOnAnEmptyBase`: "empty" is now pm's own `setup` page only, and the brief still tells worker, lead, PM and QA how to record |
| `pm kb confirm` | **failed** (1 P2) | cli | `KbConfirm`: every refusal and allowed caller as designed; a refutation keeps the claim. A second identical confirm adds a second outcome: P2 `qa-bug-kb-confirm-twice-adds-duplicate-outcome` (expectedFailure) |
| `pm squad archive` / `restore` | passed | cli, board | CLI `test_cli_s19.SquadArchive` (rights, hidden lists, history kept, refusals naming restore, guards, `--yes`); board `SquadArchive` (see "The three Squads classes") |
| `pm roadmap item move` and run order | passed | cli, board | CLI `RoadmapMove` (every agent refused, active goal fixed, removed goal, dry run, undo); board `RoadmapMove` 390/1024/1440 light and dark (`73c66b0`). `pm sprint start --out-of-order` not re-tested (`roadmap-shows-pm-saw-order` owns it) |
| Release script `scripts/release.py` (`release-tags`) | passed | home | dry runs and `--suggest`, 13 refusals (`ReleaseDryRun`, `ReleaseRefusals`); the shared-tmp race P2 fixed 2026-11-30 (`ReleaseCheckRecordRace` passes). Never run without `--dry-run` (by rule) |
| Network login gate (`pm serve --lan`) | passed | security | `LanGateWithoutPasscode` (160 routes x with/without a forged token, pages, 351 static files, websocket upgrades, 17 path tricks x 6 methods, Host and forged cookies), `LanLoginLimitsLogoutRestart` (login, wrong-try limits, logout, restart). Not tested: the global limit of 30 tries (needs a second client address) |

## The three Squads classes (re-run for this report)

The Squads page was redesigned as rows (`6c54df3`, changes/squads-list-rows.md)
after board run 2. Re-run on `9518c618`, one class at a time, one headless
Chrome (`python3 scripts/qa/run_modules.py --browser -k CLASS OUT test_board_s19.py`):

| Class | Result | Notes |
| --- | --- | --- |
| `BoardVsSquads` | 2 OK after one intended change | First run: `test_squads_alone_with_fast_timers` OK (only `#squads-view` in main .wrap, the board never drawn on /squads); `test_one_view_after_every_way` failed at all three widths, "timed out waiting for Open board on web's card": the row has no "Open board" button since `6c54df3`, the squad's name is the link to its board (`static/squads.js` `make()`). The test now clicks the name link (commit `37d08e1d`); re-run: OK at 1440 light, 1024 dark, 390 light (46 s). Not a product regression |
| `SquadArchive` | 8 OK (105 s) | Archive and Undo, hidden with the count line, Show archived, Restore, the open-work warning, the archived squad's page, the squad filter: 390/1024/1440 light and dark; the toggle kept across a reload |
| `WakeNeverSilent` | 2 OK (24 s) | "Can't be reached" with the reason in the thread: removed folder at 1440 light and 390 dark, wake dies at startup at 1024 light |

## Checklist sections (docs/qa/checklist.md)

| Section | Result | Why / evidence |
| --- | --- | --- |
| 1. Delivered tasks | passed | Every one of the 53 product tasks has a row above; 41 passed, 1 failed, 11 not tested (10 masking, 1 product test fix) |
| 2. Tests (`pm test`) | not run this pass (targeted run) | Load average about 100 and a 60 USD cap: no full `scripts/check.sh` from QA |
| 3. Use the product as a user would | passed | Board in Chrome at 390/1024/1440 light and dark (board run 2 and the re-runs), the CLI against temp worlds (cli, home, security), keyboard and AX names (`KeyboardAndNames`, `73c66b0`) |
| 4. Regression (earlier QA scripts) | not run this pass (targeted run) | Only the classes each part cites; see "Suites run and not run" |
| 5. Bugs | passed | Each bug filed as its own qa+bug task, below |
| 6. Report | passed | This file and the six part reports; regression tests in the five new modules |
| 7. This repo: board and CLI | passed | Temp `PM_DB`/`PM_HOME`/`HOME`, own server on free ports, never 8765; done definitions against main; board surfaces at three widths and both modes; real drags (`RoadmapMove`, `73c66b0`); CLI error paths. Its "every tests/qa module in full" and Secrets points were not run (targeted run; masking frozen) |
| 8. Since Sprint 14 | not run this pass (targeted run) | No Sprint 14 module re-run; `test_hosts_s14` 29 OK on `pm/qa-s19-home` (install.sh's new usage line) is the only one |
| 9. Since Sprint 15 | not run this pass (targeted run) | Only parts: `test_kb_s16` 52 OK and `test_standalone_s15` Install*, HomeKills, HomeRaces 26 OK (2026-12-01); themes, races and the masking convergence pass not run |
| 10. Since Sprint 18 | passed (in part) | Squad messages and wakes (`test_nudges_s18`, 27 OK), owner rights (`test_roadmap_s18.TestRights`, 17 OK), the real-home guard (`test_home_s19`, three homes). Not run: `test_guard_server_s18`, `test_board_s18` (stopped mid-module in tidy), masking every round (frozen) |
| 11. Since Sprint 19 (new in this report) | passed | Applied in this pass: helpers through `proc_guard` (`test_no_orphans_s20` 5 OK), masking frozen, targeted runs, `PM_INSIGHTS_AUTO=0`, the kb `setup` page |

## Knowledge base outcomes QA recorded

All recorded with `--author qa` (observed), from the part reports:

| Entry, attempt | Verdict | By which test | Part |
| --- | --- | --- | --- |
| `message-over-stdout-once` 1 (fix-s18-lead-messages) | confirmed worked | `test_nudges_s18.RunningLeadDelivery` | cli |
| `nudge-must-be-tested-from-the-reader` 1 (needs-you-simple-ask) | confirmed worked | `NeedsYouBuiltIn`, `NeedsYouAskApi` | cli |
| `nudge-must-be-tested-from-the-reader` 2 (needs-you-simple-ask) | confirmed mixed | same | cli |
| `nudge-must-be-tested-from-the-reader` 3 (request-wait-restarts-on-new-code) | corrected unknown to worked | `RequestWaitFollowsAMerge` | cli |
| `nudge-must-be-tested-from-the-reader` 4 (roadmap-reorder-pm) | confirmed worked (without the sprint start refusal) | `test_cli_s19.RoadmapMove` | cli |
| `headless-lead-ends-turn` 5 (squad-msg-real-run) | unknown | a real lead's run is outside QA's rules; its write-up was missing (written up since, from the record: [squad-msg-real-run.md](sprint-19/squad-msg-real-run.md)) | cli |
| `pm-update-moves-install-to-release-tag` 1 (auto-update-daily) | confirmed worked, with its scope | `AutoUpdateSwitch`, `UpdateAsUserAndAgent` | security |
| `pm-update-moves-install-to-release-tag` 2 | confirmed worked | `test_home_s19.Update*` | land-what-is-done |
| `pm-update-moves-install-to-release-tag` (page) | matched every observation | `Update*` | home |
| `home-migration-never-two-dbs` 5 (rollback freeze) | confirmed worked | `RollbackFreeze` 2/2 | home |
| `home-migration-never-two-dbs` 7 (two migrations race) | confirmed worked | 4 rounds plus the gated case | home |
| `conv-safety-real-db-board-keychain` 2 | corrected to worked | `GuardInEachHome`, `ServeFromACopy`, `NewerSchema` | home |
| `board-server-stale-after-merge` 1 | confirmed mixed (keep-alive break not re-tested) | `EnsureFromAnotherWorktree`, `pm update`'s board restart (`Update*`) | home |
| `file-state-tmp-rename-race` 2 | mixed (the `.tmp` pattern came back in `scripts/release.py`, since fixed) | `ReleaseCheckRecordRace` | home |
| `board-shows-on-another-view` 1 | confirmed worked | `BoardVsSquads` (9716bdb, held on 73c66b0) | board |
| `header-overflow-untested-widths` 11 | confirmed worked | `HeaderRule` | board |
| `conv-chrome-real-key-events` 1 | confirmed worked | `PhoneAndEllipsis.test_requests_command_on_a_phone` | board |
| `board-counts-overwritten-by-stale-fetch` 1 | confirmed | the 2026-12-01 re-runs (`SquadThread` unread mark) | land-what-is-done |
| `serve-ensure-child-env-looks-like-user-override` 1 | confirmed | the 2026-12-01 re-runs (`SettingsDataApi`) | land-what-is-done |
| `orphaned-test-processes-burn-the-machine` | new entry (the cause and the fix) | `test_no_orphans_s20` | cpu-burners |

No claimed outcome to confirm: the network login entries
(`conv-agent-routes-carry-the-lan-rule`, `form-post-origin-null-under-no-referrer`,
`conv-handover-stops-every-listener`), the release-check race and storage-doc
fixes; `kb-import-is-a-claim` was already observed.

## Masking

Masking frozen by the user on 2026-11-30: not tested; the contract test runs in every merge.

## Bugs filed this pass (qa + bug, Sprint 20)

From `pm task list --label bug --json` (via `scripts/qa/s18_bugs.py
2026-11-28`), the ones found by `qa-s19-*` and `qa-test-under-load*`:

| Slug | Priority | Status | Found by | Test |
| --- | --- | --- | --- | --- |
| `qa-bug-squad-msg-real-run-not-written-up` | P0 | backlog | qa-s19-cli | the docs/qa/ check ([cli.md](sprint-19/cli.md)) |
| `qa-bug-pm-update-host-agent-outside-project` | P1 | backlog | qa-s19-security | `test_security_s19.UpdateAsUserAndAgent.test_host_agent_outside_a_project_refused` (expectedFailure) |
| `qa-bug-kb-confirm-twice-adds-duplicate-outcome` | P2 | backlog | qa-s19-cli | `test_cli_s19.KbConfirm.test_confirming_twice_adds_nothing_the_second_time` (expectedFailure) |
| `qa-test-under-load-leaves-cpu-burners` | P0 | done | the user (QA's own helpers) | `test_no_orphans_s20` ([cpu-burners.md](sprint-20/cpu-burners.md)) |
| `qa-bug-squad-card-unread-stays-after-reading` | P1 | done | qa-s19-board | `SquadThread.test_bug_squad_card_unread_stays_after_reading` (passes) |
| `qa-bug-docs-readme-roadmap-shot-predates-move` | P2 | done | qa-s19-board | `DocsVsBoard.test_bug_readme_roadmap_shot_predates_move` (passes) |
| `qa-bug-kb-import-heading-says-observed` | P1 | done | qa-s19-tidy | `test_kb_s16.TestImport.test_imported_observation_heading_says_the_file_says` (passes) |
| `qa-bug-board-data-says-pm-db-set-under-ensure` | P2 | done | qa-s19-home | `SettingsDataApi.test_api_home_offers_the_move_ensure_board` (passes) |
| `qa-bug-release-check-record-shared-tmp` | P2 | done | qa-s19-home | `ReleaseCheckRecordRace.test_concurrent_record_pass` (passes) |
| `qa-bug-storage-doc-guard-rule-names-servicepm` | P2 | done | qa-s19-home | `StorageDocs.test_guard_rule_paragraph_names_the_skillpm_home` (passes) |
| `qa-bug-overmask-path-dotted-code-after-name` | P2 | backlog (no sprint: masking frozen) | qa-s19-tidy | `test_security_s12.TextMasking.test_keep_path`, `.test_keep_module_path`; `test_security_s13.TextMasking.test_keep_code_hash_call` (expectedFailure) |

Triage items (not bugs) from home.md: #138 (one off-branch tag blocks
every update; since a243193 it is ignored and named), #139 (install.sh from
a worktree, `--uninstall` from any checkout); from cpu-burners.md: #231
(product tests whose helpers depend on cleanup alone).

## Suites run and not run

Run in this pass (each alone, one process tree, one Chrome):

| Suite | Result | Part |
| --- | --- | --- |
| `test_cli_s19` | 16 OK, 1 expected failure | cli |
| `test_nudges_s18` RunningLeadDelivery, StoppedLeadWake, FailedWakeSaid, Rights, UnreadCounts | 27 OK | cli |
| `test_roadmap_s18` TestRights | 17 OK | cli |
| `test_security_s19` | 13 OK, 1 expected failure | security |
| `test_home_s19` | 47: 45 OK, 2 failures from a QA helper import, fixed, then the 6 re-run OK | home, land-what-is-done |
| `test_hosts_s14` | 29 OK | home |
| `test_standalone_s15` Install*, HomeKills, HomeRaces | 26 OK | home |
| `test_board_s19` (whole module, `73c66b0`) | 56: 54 OK, 2 expected failures | board run 2 |
| `test_board_s19` SquadThread, DocsVsBoard (2026-12-01) | 12 OK after one intended change | land-what-is-done |
| `test_board_s19` BoardVsSquads, SquadArchive, WakeNeverSilent (`9518c618`) | see above | this report |
| `test_cli_sprint12` | 41 OK | tidy |
| `test_kb_s16` | 52 OK | tidy |
| `test_board_s13` GroupedPickers, DuplicateCounts | 11 OK | tidy |
| `test_board_s11`, `test_board_scroll_bottom` (`73c66b0`) | 27 run, 1 CDP timeout; 5 OK | tidy run 2 |
| `test_no_orphans_s20` | 5 OK | cpu-burners |
| one class per lib `proc_guard` touched (7 classes) and `test_cli_sprint9`/`10` classes | 31 OK and OK | cpu-burners |

Not run, and why: every other `tests/qa` module in full (`test_cli_sprint9`
to `14`, `test_board_core`, `test_board_pages*`, `test_board_s10`-`s14`,
`test_board_themes_s15`, `test_board_kb_s16`, `test_cli_s15`,
`test_guard_server_s18`, `test_board_s18`), the masking modules
(`test_security_s11`-`s15`, `test_security_s18`: frozen), the product suite
(`pm test`), and the `test_board_s19` classes other than the five re-run on
the new main (Rename, NeedsYou, PluginRenderHook, PhoneAndEllipsis,
RoadmapMove, HeaderRule, KeyboardAndNames: last passed on `73c66b0`).
Reason: a targeted run under a 60 USD cap with the machine's load average
about 100; a full pass is about 3-4 hours of Chrome and CPU.

## Left

- `qa-bug-squad-msg-real-run-not-written-up` (P0): the real squad run was
  written up on 2026-12-01 from the record
  ([sprint-19/squad-msg-real-run.md](sprint-19/squad-msg-real-run.md));
  QA to re-check it. Not in the record, so not in the page: the cost, a
  lead's question to the user, a change of course asked of a stopped lead.
- The `test_board_s19` classes not re-run on the new main, and the old
  modules tidy changed in run 1 (`test_cli_s15`, `test_cli_sprint11`/`14`,
  `test_board_core`, `test_board_kb_s16`, `test_board_pages_s10`), at the
  next pass without a load or cost limit.
- The masking items, when the user lifts the freeze.
