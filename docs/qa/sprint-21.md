# Sprint 21 QA — Squads

Main tested at `154a65f7` from `pm/qa-sprint-21`, which started at the
same commit. Run 2 resumed an interrupted run. The recovered probes and
logs used the same product revision. Chrome ran headless against
throwaway projects on loopback and dynamically allocated ports.

The launch brief ends mid-definition after naming 24 of 41 tasks.
The table identifies those 24 and reconstructs 17 from the named claims
and first-parent sprint window ending at `8bda8ba4`. The later installed
KB setup release blocker was checked as an adjacent task. For recovered
rows the merge's stated scope substitutes for the missing done
definition. Some SHAs in the brief name the landed change rather than
main's merge commit. The aggregate Squads task and held-thread follow-up
had no SHA in the brief.

## Delivered work

**34 passed, 2 failed, 5 not testable** in this pass.

A pass covers the evidence in its row. Landing owns the prescribed full check. Load reached 47 during the Chrome
run, with other Python and Chrome workers and `fseventsd` active. A partial observation
cannot establish the full done definition and is marked **Not testable**
where a material acceptance condition remains open.

| # | Task | Verdict | Evidence |
| --- | --- | --- | --- |
| 1 | `squads-page-build` | **Not testable** | Independent CDP sweep compared the 15 row/head states and controls across 10 viewport/theme combinations at 360, 390, 640, 1024 and 1440 px. Created typed squads, followed Needs you, used Messages, and archived and restored a squad. The product Chrome cases drove Answer, Start, Stop and Resume. Exercising every action in every applicable state and the full check remain open. |
| 2 | `release-leaves-main-red-version-named` | Pass | `test_plugin_kernel` 39 and `test_version` 3 passed. The release guard checks project versions for literal references and stages the next bump in an isolated fixture. |
| 3 | `squad-types-board` | Pass | Created one squad for every built-in type and one custom type accepted in the throwaway project. Verified the new row, focus on its name, and the type badge on its page. |
| 4 | `squad-page-head` | Pass | Opened each of the 15 seeded heads through its row link at 1440 px light and dark. Verified its status phrase and action labels matched the row. Reviewed representative head screenshots. |
| 5 | `squads-phone` | Pass | Measured the full list and every seeded head at 360, 390 and 640 px in both modes. The page, rows and head stayed within the viewport. Compared the 390 px mock and product in both modes. The stacked row and head action order matched. The product also shows New squad, the type badge and the live sprint strip. |
| 6 | `thread-header-for-held-lead` | Pass | Opened a stopped lead's thread on the phone, sent a note, and reopened after navigation. The header and receipt consistently said the lead stays stopped. `HeldNeedsYouTest` checked both held and unheld answers through the API. |
| 7 | `squads-rows-seeded-chrome-test-fails-on-main` | Pass | The named Chrome class passed all nine cases. The historical fix also changed narrow Filters link spacing, documented in the changelog. |
| 8 | `release-checks-the-bumped-tree` | Pass | `test_release.BumpedTreeTest` exercised the bumped-tree checks and rollback, including a doc naming the next version, in isolated fixtures. `docs/releasing.md` describes the gate. |
| 9 | `board-static-files-not-refetched` | Pass | Cold Chrome load and immediate reload measured below. `test_static_cache` passed its HTTP traces and temporary asset rewrite regression. |
| 10 | `check-sh-fork-server-ends-with-its-parent` | Pass | Recovered `test_check_stops_cleanly` 10/10 on tiny fake trees, including TERM/INT/HUP, one-process SIGKILL, outer timeout and the optional deadline. See claims below. |
| 11 | `merge-test-time-limit-setting` | Pass | Real `pm project set/show`, refusal of a fraction, reset to 900 and a one-second timeout through real `pm test` with a harmless test command. The hint named `pm project set --test-timeout`. Settings saved 78 and restored it on navigation. `test_test_timeout` exercised merge, prepare and review plumbing. |
| 12 | `fab-steps-aside-test-fails-after-phone-filters` | **Fail** | Real mouse opened Filters at 390 px. The New task button yielded while Needs you crossed it and returned after scrolling past. The named FAB test passed. Its old setup expected the strip to enter the FAB band just by opening Filters. Current screenshots show the open panel and the scrolled position in both modes. The required module is red on main: its header parity check failed 29 assertions on retry. See Bugs to file. The all-class browser sweep and historical pre-fix reproduction were outside this targeted pass. |
| 13 | `test-suite-time-budget` | **Not testable** | `test_suite_time_budget` exercised setup-inclusive timing, scheduling and leftover cleanup. The guard run demonstrated wall/CPU accounting. A quiet-machine before/after comparison, 30-class profile and full-suite 25% target were unmeasured. |
| 14 | `qa-cap-not-sidestepped-at-launch` | Pass | Independent CLI dry runs refused an agent at 38 against a cap of 37 and refused `--no-budget`; 36 was accepted. `test_qa_cap_at_launch` 18/18 covered terminal override, fake board starts, resume and wake. |
| 15 | `migrate-loser-message-and-flaky-summary` | Pass | Recovered `LoserMessageTest` 2/2 and `test_flaky_guards` 10 pass, 2 skipped. `test_shots_deadline` tested a stalled evaluation at the shared deadline. |
| 16 | `tech-stack-spike-figures` | Pass | Recounted 300 merges using `git show --cc --format= --name-only` for the combined-diff proxy and a first-parent set plus the documented subject prefixes for classification. Both `47bbb35` and `4f303da` yielded 117, split 3 into main, 111 main into a branch, and 3 other. The spike and paper agree. The old split is explicitly identified as historical in both docs. |
| 17 | `squads-rows-wake-cause-and-turn-cap` | Pass | Row stated the missing grant and the 400-turn limit. Clicking design's “1 task needs you” link produced only `de-rev` with Needs you active. Design §18 names CSS 876. |
| 18 | `qa-cap-reserved-and-settings-field` | Pass | Agent writes via `pm prefs set` and `pm project set` refused with user ownership named. Settings saved 42 and restored it on navigation. Recovered `test_qa_cap_reserved` covered API/role checks. Full historical QA suite unverified. |
| 19 | `sprint-names-in-error-text-and-qa-plan` | Pass | Naming guard and `test_qa_plan_stored_names` verified the sprint-name sites and executed the generated launch line against a throwaway project with a shell function that recorded the argument vector. |
| 20 | `board-first-load-reads-too-much` | Pass | Chrome startup counts below and a sprint switch using the live search picker retained the appropriate cards and avoided requesting the full task list again. Historical benchmark uses a larger fixture. |
| 21 | `failed-wake-notice-names-a-runnable-command` | Pass | `test_failed_wake_notice_command` verified the row and thread command from their common builder, plus parsing and refusal paths. The seeded Chrome row showed the reason. The two Chrome cases in this module were skipped on run 1. |
| 22 | `board-kb-confirm-twice-adds-duplicate` | Pass | Repeated a POST through the token-protected board route for a throwaway entry. Both replies were 200, the retry reported it was already recorded, and one observation remained alongside the original claim. Recovered product tests covered refutation and changed observations. |
| 23 | `ps-rule-leftovers` | Pass | Whole-tree `test_ps_callers` guard passed. `test_kick_lead_unknown` 9/9 checked that a boxed-in process query defers wake and retries when it can answer. |
| 24 | `phone-filters-page-links-take-four-lines-at-360` | Pass | Independent Chrome measured Hello and Knowledge present, at most three nav rows, minimum 44 px targets and no horizontal overflow at 360/390, light and dark. |
| 25 | `browser-sweep-py-retry-with-screenshots-hides-ti` | Pass | Recovered `test_browser_sweep` 26/26, including matching initial and retry options plus a separate screenshot run whose result leaves the verdict failed. |
| 26 | `phone-sprint-picker-cut-at-360` | Pass | Chrome narrow Sprint picker regression and the QA phone layout check. |
| 27 | `phone-filters-pickers-44-on-touch` | Pass | Independent Chrome measured Project, Squad and Sprint at least 44 px tall on a coarse pointer, at 360/390 in both modes. |
| 28 | `flaky-codex-subagents-act-for-the-pm` | **Not testable** | Two synthetic Codex subagents remained grouped under their PM after backdating their heartbeats 15 minutes with a widened connection window. The installed-home end-to-end fixture leaves the PM paths unset and was left out. |
| 29 | `api-needs-sends-125-kb-full-questions-for-every` | Pass | `test_needs_strip_reads` checked limited rows and retained counts. Historical Chrome profile reduced the startup payload from 125 KB to 11.6 KB and suppressed refresh on comments. |
| 30 | `board-start-small-duplicate-fetches-prefs-twice` | Pass | Slow-response startup trace examined duplicate requests, git links and project preferences, and lazy theme loading. See claim row. |
| 31 | `wall-clock-windows-count-a-machine-sleep-as-elap` | **Not testable** | The sleep claim fixture and the synthetic connected-session window passed. A real machine slept during run 1, though the run collected no controlled before/after measurement across all the test fakes. |
| 32 | `phone-ask-button-covers-advice-card` | Pass | Phone banner and FAB coverage on Chrome, alongside the independent Filters and FAB measurements. |
| 33 | `needs-answer-and-undo-responses-still-return-the` | Pass | `test_needs_strip_reads` checked both mutations and verified brief payload with rows, full payload for the older request shape, and counts/answer behavior. Historical response sizes were 124.2 → 12.2 KB on answer, 125.3 → 11.7 KB on undo. |
| 34 | `test-roadmap-e2e-testchrome-leaves-5-processes-r` | Pass | Forced equal-second equal-size version switch passed 2/2. The fake owner cleanup check and the full Roadmap Chrome path passed 1/1 each. See the survivor check under Commands and results. |
| 35 | `board-start-leftovers-theme-name-preload-fetches` | Pass | Chrome startup/follow-up checks exercised the theme-name request, shared first event fetch, and feed/event catch-up. |
| 36 | `a-hung-but-alive-launch-keeps-its-claim-for-ever` | Pass | Focused stuck-claim tests exercised the user recovery wording, checked refusal to release a live claim prematurely, and covered the stored launch state without starting a real agent. |
| 37 | `there-is-no-way-to-rename-a-sprint-the-roadmap-a` | Pass | Real CLI dry-run preserved the task's sprint, a conflicting name was refused, and a rename updated the task. `test_sprint_rename` covered persisted references and the schema walk. |
| 38 | `label-filter-is-a-native-select-at-1024-and-1440` | Pass | Chrome compared rendered label and Sprint picker geometry at both widths/themes with the label stylesheet on and off. |
| 39 | `stuck-launch-leftovers` | Pass | Focused stuck/unset tests and process caller guard checked row reason, locked-write refusal and liveness paths. |
| 40 | `wording-leftovers-cap-thread-rename` | **Not testable** | Focused Python tests covered cap and stuck-retry wording. Simple-view rename focus and retro rendering were not independently exercised by the new QA module. |
| 41 | `skill-step-7-follows-resume-reason` | **Fail** | Step 7 gives the right directions. The earlier “QA at sprint end” instruction tells the same PM that budget overrides are available, while the real CLI refuses them. See Bugs to file. |

Adjacent release blocker `kb-setup-test-fails-from-installed-checkout`:
`test_kb_setup` ran in the focused group. No installed checkout was used.

## Browser measurements and evidence

The QA browser module drives Chrome via `scripts/board_shots.py` and
`scripts/qa/board_qa.py`. Resource Timing separates resource entries,
transfer bytes including response headers, and encoded body bytes
transferred. A static entry may be a successful cache validation.

| Fixture and phase | Static entries | Transfer bytes | Body bytes |
| --- | ---: | ---: | ---: |
| Historical 300-task board, pre-cache first load and reload (delivery brief) | 337 | about 2.1 MB | not separately recorded |
| QA seeded board, Chrome cache cleared | 398 | 2,637,821 | 2,518,421 |
| QA seeded board, immediate reload | 398 | 119,400 | 0 |

The cold QA load recorded 29 API calls and 89,080 encoded API body bytes
by the time the board rendered. The cache changelog also records about 2.3 MB before and 170 KB after on
its test fixture. The delivery benchmark for its 300-task
fixture reported first load 37 calls / 629 KB → 34 / 449 KB and sprint
switch 4 / 8.5 KB on either side. These are different fixtures and
measurement windows. The QA switch recorded one API response by the first
render of the selected sprint, `/api/stats`, with 1,280 encoded body bytes.
The active-sprint fixture card disappeared and the older sprint card appeared.

Screenshots are in the worker scratchpad under `qa-sprint-21/shots-final-run2/`.
Representative files reviewed include `list-demo-390-dark.png`,
`list-demo-1440-light.png`, `head-design-390-dark.png` and
`held-thread-390-dark.png`. The layout sweep tested the other states
with DOM geometry. The `mock-*-390-*.png` images are the checked-in design mock rendered in Chrome. The held thread read “The lead was stopped by you and
stays stopped: your messages are stored; resume it to have it read them.”
Its message receipt read “Stored. The lead was stopped by you and stays
stopped. Resume it to have it read this.”

## Claimed outcomes

These are the observations for the PM to record using
`pm kb confirm ENTRY N --observed "<observation>" --author qa`, with
`--status mixed` where indicated. The real task store was outside this run.

| Entry | Attempt | QA verdict | Observation |
| --- | ---: | --- | --- |
| `orphaned-test-processes-burn-the-machine` | 3 | Worked | `test_check_stops_cleanly` passed 10/10 on tiny test trees. Each path checked for recorded survivor PIDs. |
| `machine-sleep-jumps-the-wall-clock` | 1 | Mixed | `ClaimAcrossASleepTest` passed 2/2 and delayed Codex subagents appeared under their PM using synthetic CLI session markers. The installed-home scenario remained outside this verification. |
| `render-fetch-again-flag-asks-twice` | 1 | Worked | All four `StartFetchOnceInChrome` cases passed, including one fetch per resource with delayed responses and intermediate renders. |
| `machine-sleep-jumps-the-wall-clock` | 2 | Mixed | Claim survival and dead-holder recovery passed the simulated clock jump. Both backdated subagents stayed connected in a 60-minute window. Other test clocks and a controlled hardware sleep were unverified. |
| `browser-test-expects-header-item-at-a-width` | 1 | Worked | QA clicked Filters at 390 px and scrolled the actual strip into the FAB's path in both themes. The FAB yielded and came back. |
| `ps-args-unread-reads-as-dead` | 2 | Worked | `test_kick_lead_unknown` 9/9 and the process caller guard passed. |
| `stale-pyc-same-second-same-size` | 1 | Worked | `SwitchInOneSecondTest` 2/2 forced a shared mtime and checked the public version after switching. |
| `orphaned-test-processes-burn-the-machine` | 4 | Mixed | `TestOwnerRunsEndWithTheClass` 1/1 on a fake owner, the full Chrome owner flow passed on current main, and the end-of-run process scan is recorded below. The historical five-survivor baseline was unmeasured. |
| `check-wall-time` | 3 | Not testable | No observer named. Focused scheduler tests and runner wall/CPU counters passed. Whole-suite before/after on a quiet machine was outside the allowed run. |

## Checklist and runs

| Section | Result | Evidence |
| --- | --- | --- |
| 1. Delivered work | Partial | Named and recovered work above, with limits on definitions and historical evidence. |
| 2. Project tests | Targeted | Existing project check left to landing. Ran `pm test` only with the QA fixture's harmless command. |
| 3. Use as a user would | Targeted | Real keys and mouse in Chrome plus real CLI calls in text and JSON. No real host execution. |
| 4. Earlier regressions | Targeted | New QA modules and named product cases below. The all-sprint QA sweep was left out. The safe prior QA process checks were re-run. |
| 5. Bugs | Reported below | The PM owns filing and recording observations. |
| 6. Report | Pass | This report and two reusable QA modules. |
| 7. Repo checks | Targeted | Free ports, fixture databases, phone/tablet/desktop Chrome, contrast, CLI failures. Drag-and-drop changes were outside the Sprint 21 evidence checked. |
| 8–10. Older feature suites | Targeted | No general replay of older sprints. |
| 11. Safety and process checks | Pass | Temp homes, file-backed secrets, offline board or fake runners, bounded helper processes. The existing masking contract ran once. |

The checklist already existed. Its full-regression instruction in §7
would benefit from pointing to §11's targeted-run rule. The new QA suite
commands can be added to the shared suite matrix when the PM integrates
the Sprint 21 report.

### Commands and results

- `python3 -m unittest -v tests.qa.test_sprint21_cli` — 5 passed, exit 0.
- `python3 scripts/run_tests.py test_readme` after staging — 16 passed, exit 0.
- `python3 -m unittest -v tests.qa.test_no_orphans_s20.KilledMidLoad.test_sigkill_leaves_no_watched_helper tests.qa.test_no_orphans_s20.NoBurnerPerCpu` — 4 passed, exit 0. The separate mid-load case was left out.
- `python3 scripts/changelog.py check` — 1 fragment valid, exit 0. `python3 scripts/reference.py --check` — 109 fragments, 667 entries, exit 0. `python3 scripts/contrast_check.py` — 24,200 pairs across 22 themes, zero failures, exit 0.
- `python3 scripts/run_tests.py test_agent_guard test_ps_callers test_readme test_reference_merge test_board_core_split test_parallel_features test_server_static test_board_phone test_stylesheet_numbers test_release test_agent_text_quoted test_sprint_names_in_messages test_cli_index test_routes --jobs 2` — 196 passed (51.7 s wall, 88 s CPU, exit 0).
- `python3 scripts/run_tests.py test_masking_contract` — 42 passed, exit 0.
- `python3 scripts/run_tests.py test_launch_claim_stuck test_launch_claim_unset test_needs_strip_reads test_qa_plan_stored_names test_shots_deadline test_suite_time_budget test_wording_leftovers_cap_thread_rename test_kb_setup --jobs 2` — 95 run, 89 passed, 6 Chrome skips, exit 0.
- `PM_BROWSER_TESTS=1 python3 -m unittest -v` with
  `tests.test_squads_list_rows.SquadsRowsSeededChromeTest`,
  `tests.test_squads_list_rows.SquadsRowsActionsChromeTest`,
  `tests.test_squad_thread_held`, `tests.test_board_nits_from_demo_shots`,
  `tests.test_board_start_fetch_once.StartFetchOnceInChrome`,
  `tests.test_label_picker_wide.TestLabelPickerWideInChrome`,
  `tests.test_phone_sprint_picker`, `tests.test_fab_room_banners`,
  `tests.test_board_start_leftovers.StartLeftoversInChrome` and
  `tests.test_needs_strip_reads` — 65 run, 64 passed, one error, exit 1.
  The neighboring `TestSameHeaderInChrome` timed out in Chrome's WebSocket
  waiting for `Emulation.setDeviceMetricsOverride`; it never reached a
  layout assertion on that iteration.
- `PM_BROWSER_TESTS=1 python3 -m unittest -v tests.test_board_nits_from_demo_shots.TestSameHeaderInChrome` — one test, 29 failing subtests, exit 1 (98.250 s).
- `PM_BROWSER_TESTS=1 python3 -m unittest -v tests.qa.test_sprint21_squads` — first final-fixture run had 8 passing cases and 3 QA harness failures. The archive confirm selector pointed to the button group instead of the panel, the KB fixture had no prior claim, and the sprint selection looked only at the first option. A targeted repeat of the three corrected cases passed, exit 0. The full repeat passed 11/11 in 160.107 s, exit 0.
- `PM_BROWSER_TESTS=1 python3 -m unittest -v tests.test_roadmap_e2e.TestChrome` — 1 passed, exit 0.
- The 390 px mock capture and the Board/Roadmap comparison both used the same Chrome client and exited 0. The latter captured 1024 px with a mouse and 1440 px with touch emulation.
- The final `ps` scan returned zero QA processes matching the temp directory and worktree, excluding the invoking process tree and PM worker wrapper. The existing browser helper emitted a Python `ResourceWarning` about its watchdog handle during the run.
- Recovered focused runs (`python3 -m unittest -v` against each listed module/class). All exited 0. Numbers are run/skip.
  - `test_check_stops_cleanly` 10/0, `test_launch_claim.ClaimAcrossASleepTest` 2/0, `test_kick_lead_unknown` 9/0, `test_update.SwitchInOneSecondTest` 2/0, `test_roadmap_e2e.TestOwnerRunsEndWithTheClass` 1/0.
  - `test_flaky_guards` 12/2, `test_home_migrate_races.LoserMessageTest` 2/0, `test_qa_cap_at_launch` 18/0, `test_qa_cap_reserved` 14/2, `test_test_timeout` 20/2, `test_sprint_rename` 16/2.
  - `test_failed_wake_notice_command` 15/2, `test_static_cache` 13/2, `test_browser_sweep` 26/0, `test_kb_board_confirm_once` 7/2, `test_plugin_kernel` 39/0, `test_version` 3/0.

## Bugs to file

### Non-Board views show a different desktop header and the Sprint 21 module fails

- **Severity and task** — P0, `fab-steps-aside-test-fails-after-phone-filters`.
  Its done definition requires the whole `test_board_nits_from_demo_shots`
  module to pass. Its FAB case passed separately within that module.
- **Steps** — On main `154a65f7`, run
  `PM_BROWSER_TESTS=1 python3 -m unittest -v tests.test_board_nits_from_demo_shots.TestSameHeaderInChrome`
  with the test's throwaway `bookings` board. Compare Board and Roadmap
  at 1024 px with a mouse, then at 1440 px with touch emulation.
- **Expected** — The header uses the Board's give-way steps and visible
  controls across views for the same project and viewport, with an
  exception for the current page's own link.
- **Actual** — At 1024 px with a mouse, Roadmap and five other non-Board
  views show an extra Skill board link. At 1024 px with touch, five
  non-Board views show an extra Insights link. At 1440 px with touch the
  mode switch appears off Board while the Board has folded it away.
  The isolated retry reported 29 subtest failures across 1024, 1440
  and 1600 px. The Skill board link was introduced after Sprint 21
  (`e4c4042b`). The introducing commit for the full parity regression
  was unverified.
- **Evidence** — `header-retry-run2.log` and paired Board/Roadmap evidence
  in `product-shots-run2/` (`header-parity-board-1024-light.png` and
  `header-parity-roadmap-1024-light.png`) in the worker scratchpad.

### The sprint-close instructions give the PM an override the QA cap rejects

- **Severity and task** — P1, `skill-step-7-follows-resume-reason`
  (also relevant to `qa-cap-not-sidestepped-at-launch`).
- **Steps** — Open [the PM skill](../../skills/pm/SKILL.md) and find
  “QA at sprint end.” Read the sentence that ends “unless you pass
  `--budget` or `--no-budget`,” then read supervisor step 7. In an isolated
  project with a cap of 37 and a squad of type `qa`, run
  `PM_AGENT=1 pm -p qa-sprint21 --json squad launch audit --dry-run --no-budget`
  and repeat with `--budget 38` in place of `--no-budget`.
- **Expected** — Both skill sections tell agent readers that only the user
  can raise the cap and that the two overrides are refused in this case.
- **Actual** — Step 7 gives the correct rule. The earlier instruction
  addresses the same PM reader and expressly offers both overrides. Both
  dry runs exited 2 and named the cap, as exercised by
  `Sprint21CliAcceptance.test_qa_budget_rejects_agent_writes_and_above_cap_launch`.
