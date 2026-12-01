# QA Sprint 19: PARTIAL report

**This report is partial.** The user stopped the Sprint 19 QA run on
2026-11-30 (machine load and cost). Only three of its parts were finished
(tidy, home, board); the squad message store and lead, the masking items
and several small fixes were **not tested**. The table below says, for each
task Sprint 19 delivered, whether QA tested it and with what result. Written
by `qa-s19-land-what-is-done` on 2026-12-01 from:

- `docs/qa/sprint-19/tidy.md` (branch `pm/qa-s19-tidy`, this branch),
- `docs/qa/sprint-19/home.md` (branch `pm/qa-s19-home`),
- `docs/qa/sprint-19/board.md` and `board-evidence.md` (branch `pm/qa-s19-board`),
- and the runs of 2026-12-01 on each branch with squad/qa (main of that
  day plus the QA process-guard fix) merged.

## Results per delivered task

Sprint 19 delivered 62 tasks (`python3 scripts/qa/s9_sprint_tasks.py
'Sprint 19'`).

### Tested and passed

| Task | Where | Notes |
| --- | --- | --- |
| `skillpm-home` | home | Every point; the two P2 bugs QA filed (Settings > Data under `--ensure`, docs/storage.md's rule) were fixed on 2026-11-30 and their tests pass on 2026-12-01 |
| `qa-bug-migrate-after-preflight-redoes-migration` | home | Gated migrate refuses; re-run 2026-12-01 OK |
| `rollback-freeze-before-move-aside` | home | `RollbackFreeze`, re-run 2026-12-01 OK |
| `fix-s18-real-home-guard` | home | With its four bugs below, in all three homes |
| `qa-bug-checkout-plugin-doctor-writes-real-home` | home | `GuardInEachHome` |
| `qa-bug-guard-misses-real-home-subfolders` | home | `GuardInEachHome` |
| `qa-bug-checkout-serve-writes-real-home` | home | `ServeFromACopy` |
| `qa-bug-newer-schema-db-switched-to-wal` | home | `NewerSchema` |
| `serve-ensure-from-worktree` | home | `EnsureFromAnotherWorktree` |
| `rename-to-skillpm` | board | 10 views x 3 widths x 2 modes (run 2, main `73c66b0`) |
| `needs-you-simple-ask` | board | Board side only: 8 kinds answered in the strip at 390 / 1024 / 1440, light and dark. The CLI and store side was not tested |
| `squad-msg-board` | board | Passed except the unread race (P1 `qa-bug-squad-card-unread-stays-after-reading`), fixed 2026-11-30; `SquadThread` 5 OK on 2026-12-01 |
| `squad-wake-never-silent` | board | "Can't be reached" with the reason, at 3 width/mode combinations |
| `squads-list-board-on-top` | board | 3 combinations |
| `qa-bug-plugin-board-panel-shows-on-squads` | board | 1440 light |
| `qa-bug-plugin-render-hook-waits-for-next-render` | board | 1024 dark, 1440 light |
| `qa-bug-nav-later-link-stays-after-one-gives-way` | board | 13 widths x 11 views |
| `qa-bug-phone-sprint-name-cut-mid-word` | board | 390 light and dark |
| `qa-bug-phone-filters-taller-than-screen` | board | 390 light and dark |
| `qa-bug-phone-show-requests-command-does-nothing` | board | 390 light and dark |
| `qa-bug-ellipsis-cuts-words-in-update-and-triage` | board | 4 themes |
| `qa-bug-docs-readme-pass2` | board | `DocsVsBoard`, 2026-12-01 OK |
| `qa-bug-docs-readme-agents-pass2` | board | same |
| `qa-bug-docs-contributing-shortcut-sections` | board | same |
| `fix-s18-board-docs` | board | Through its parts above |
| `readme-screenshots` | board | Failed on `73c66b0` (P2 `qa-bug-docs-readme-roadmap-shot-predates-move`); fixed 2026-11-30, passes on 2026-12-01 |

The board results other than `SquadThread` and `DocsVsBoard` are from run
2 on main `73c66b0` (2026-11-30); the Squads page was redesigned since
(rows, page head), so those classes were not re-run on the new main.

### Tested and failed

None open. The five bugs Sprint 19 QA filed against these tasks were all
fixed on 2026-11-30 and pass now (see "Marks removed" below).

### NOT tested

| Task | Why |
| --- | --- |
| `squad-msg-store` | The squad-message part of the run (store, CLI, rights) never ran |
| `squad-msg-lead` | same |
| `qa-bug-lead-parallel-reads-show-message-twice` | same |
| `qa-bug-lead-message-lost-when-output-unread` | same |
| `fix-s18-lead-messages` | same |
| `squad-msg-real-run` | same (needs a real squad run, out of QA's safety rules) |
| `squad-say-never-launched` | same |
| `qa-bug-provider-key-prefixes-unknown` | Masking is frozen (conv-masking-is-frozen): no masking re-test |
| `qa-bug-secret-names-subscription-key-passcode-se` | same |
| `qa-bug-secret-continued-on-next-line-kept` | same |
| `qa-bug-key-body-lines-with-prefix-kept` | same |
| `qa-bug-url-password-before-markdown-brace-semico` | same |
| `qa-bug-password-separators-arrow-qeq-set-kept` | same |
| `qa-bug-generated-value-read-as-regex-or-empty-qu` | same |
| `qa-bug-generated-full-ascii-values-kept-round-8` | same |
| `masking-judge-every-token` | same |
| `qa-bug-run-failure-detail-masked-whole` | same |
| `request-wait-restarts-on-new-code` | Not reached before the stop |
| `insights-act-counts-from-one` | same |
| `host-trial-no-analyst` | same |
| `roadmap-show-fence-for-agents` | same |
| `small-fixes-s19` | same (the three above) |
| `qa-bug-wake-at-cap-says-exit-status-0` | same |
| `qa-bug-wake-startup-death-quotes-traceback-heade` | Only indirectly: the board's "wake dies at startup" case shows a reason, the traceback header text itself was not checked |
| `kb-import-test-in-lead-session` | Not reached |
| `qa-bug-pm-roadmap-env-widens-rights` | Not reached |
| `qa-bug-insights-page-test-stale-none-state` | Not reached (a product test fix) |

QA's own tasks in the sprint (`qa-sprint-18`, `qa-s18-nudges`,
`qa-s18-guard-server`, `qa-s18-design`, `qa-s18-roadmap`,
`qa-s18-security`, `qa-s18-tidy`, `qa-s18-report`, `qa-s18-followup`)
are QA work, not product, and are not rated here.

## The old suites the stopped run re-ran

The tidy part re-ran old QA modules after merging main `73c66b0`
(details in `docs/qa/sprint-19/tidy.md`). The last logs
(`/tmp/qa-s19-tidy-run2f`):

| Module | Result |
| --- | --- |
| `test_board_s11` | 27 run, 1 error (`TouchHeaderCounts`, a CDP socket timeout under load) |
| `test_board_s13` | 18 run, 2 errors (`DuplicateCounts`: CDP timeout; `GroupedPickers`: Show closed gives way on the Board's row, an intended change, test fixed) |
| `test_board_scroll_bottom` | 5 OK |
| `test_board_s18` | stopped mid-module (the DocsVsBoard tests it reached passed) |

Earlier in run 2 (tidy.md's table): `test_kb_s16`, `test_board_kb_s16`,
`test_board_core`, `test_board_pages_s10`, `test_cli_s15`,
`test_hosts_s14`, `test_cli_sprint11/12/14`, `test_security_s12/s13`
were brought in line with main's intended changes. The old suites were
not re-run again on 2026-12-01 (by instruction); only the modules each
branch changed.

## Runs on 2026-12-01 (squad/qa merged into each branch, no conflicts)

| Branch | Run | Result |
| --- | --- | --- |
| `pm/qa-s19-tidy` | `test_cli_sprint12` | 41 OK |
| `pm/qa-s19-tidy` | `test_kb_s16` | 52 OK (TestMasking passes) |
| `pm/qa-s19-tidy` | `test_board_s13` GroupedPickers, DuplicateCounts (Chrome) | 11 OK |
| `pm/qa-s19-home` | `test_home_s19` | 47: 45 OK and 2 failures from a QA helper import, fixed, then 6 OK |
| `pm/qa-s19-home` | `test_hosts_s14` | 29 OK (usage line pinned to "... or --force", 0dcb760) |
| `pm/qa-s19-home` | `test_standalone_s15` Install*, HomeKills, HomeRaces | 26 OK |
| `pm/qa-s19-board` | `test_board_s19` SquadThread, DocsVsBoard (Chrome) | 12 run, 1 intended change (the lead's question is now the row's state, 6c54df3), fixed: SquadThread 5 OK, DocsVsBoard 7 OK |

## Marks removed (qa-remove-expected-failure-marks)

| Test | Bug | Result |
| --- | --- | --- |
| `test_board_s19.SquadThread.test_bug_squad_card_unread_stays_after_reading` | `qa-bug-squad-card-unread-stays-after-reading` | pass |
| `test_board_s19.DocsVsBoard.test_bug_readme_roadmap_shot_predates_move` | `qa-bug-docs-readme-roadmap-shot-predates-move` | pass |
| `test_kb_s16.TestImport.test_imported_observation_heading_says_the_file_says` | `qa-bug-kb-import-heading-says-observed` | pass (removed in tidy run 2) |
| `test_home_s19.SettingsDataApi.test_api_home_offers_the_move_ensure_board` | `qa-bug-board-data-says-pm-db-set-under-ensure` | pass |
| `test_home_s19.StorageDocs.test_guard_rule_paragraph_names_the_skillpm_home` | `qa-bug-storage-doc-guard-rule-names-servicepm` | pass |
| `test_home_s19.ReleaseCheckRecordRace.test_concurrent_record_pass` | `qa-bug-release-check-record-shared-tmp` | pass |

Also from the task's notes (install-update-safety, 0dcb760):
`UpdateRefusals.test_tag_not_on_the_default_branch` expects the side
tag ignored and named by `pm update --check` (pass);
`test_uninstall_from_another_checkout` expects the link kept and "Left
..." (pass); `s14_hosts_lib` and `s15_standalone_lib` pass `--force` in a
linked worktree. `pm update` being PM-only (b0cbe49) needed no change:
QA's update tests run without agent markers.

## Bugs and triage

No new bug. No masking finding (masking tests were not touched).

## Knowledge base

Confirmed (observed by qa, `qa-s19-land-what-is-done`):
`board-counts-overwritten-by-stale-fetch` 1,
`serve-ensure-child-env-looks-like-user-override` 1,
`pm-update-moves-install-to-release-tag` 2. The release-check race fix and
the storage-doc fix have no claimed attempt to confirm;
`kb-import-is-a-claim` was already observed.

## Left

- The NOT tested rows above, first the squad message store and lead.
- The board classes other than SquadThread and DocsVsBoard on the
  redesigned Squads page (BoardVsSquads, SquadArchive, WakeNeverSilent
  first).
- The old modules tidy changed in run 1 and early run 2 were not re-run
  on 2026-12-01.
