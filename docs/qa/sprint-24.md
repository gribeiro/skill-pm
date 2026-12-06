# Sprint 24 QA

Tested `main` at `7325f201cd96df89b73ad80ee5571f83e42b4649`, which was also the starting HEAD of `pm/qa-sprint-24`. The existing [QA checklist](checklist.md) was used with the targeted brief's suite, cost, and masking limits. An isolated `pm qa delivered 'Sprint 24'` reported no sprint, so the PM's full `qa-sprint-24-delivered.txt` export supplied the 34 done definitions. The six deliveries without a merge SHA were checked against those definitions. Eleven historical Insights SHAs in the export are outside the current ancestry. The table gives their corresponding first-parent main merges. Logs and captures are under the worker's `qa-sprint-24/` scratchpad folder.

## Deliveries

| Delivery | Verdict | Main merge | Evidence |
| --- | --- | --- | --- |
| `insights-design` | Pass | 34814c8a | Read the design and opened the first mock in Chrome. The rich, empty and acted views rendered in the three viewport bands and both themes. |
| `insights-mock-approval` | Fail to verify | — | The delivery export says the roadmap goal was approved. The analyst task brief quotes approval of the second design on 29 Nov. The first mock's approval or requested amendments are absent from the available records. The mock renders. The findings, actions and replacement-page checks are recorded separately below. |
| `insights-findings` | Pass | 5be1e7ac | `test_findings` exercised bug areas, repeated KB problems, flakes, rework, waits, early lead exits and cost outliers, plus the no-finding case. CLI JSON matched HTTP and both rejected invalid windows. The historical full gate was outside this run. |
| `insights-findings-followup` | Pass | 0c91f81d | `test_findings_followup` verified task/request linkage and state, evidence trails, claim/detail and empty or short history. `TestFixedStatements` pinned 24 statements at both sizes. Reviewed `docs/insights.md` and the CLI index diff at delivery. The historical full gate was outside this run. |
| `insights-design-2` | Pass | 9f1aa114 | Read `docs/design/insights-2.md`, rendered the mock's six selectable states in Chrome and reviewed sample captures. The downstream analyst brief records the PM's account of the user's approval on 29 Nov. The original screenshot review itself was not independently observable. |
| `insights-store` | Pass | 7f4472b1 | `test_insights_store.DoneWhen` round-tripped five insights and three reactions via the CLI and checked “Also on” across runs. `Migration` preserved pre-existing rows during additive upgrade and checked idempotence. The PM's historical backup was outside worker access. |
| `insights-check` | Pass | fe7f017a | `test_insights_check` rejected uncited figures, missing quotes, rounding mismatches and wrong derivations. The mock's five fixtures were accepted. |
| `insights-analyst-run` | Pass | ee75e3a8 | `test_insights_run` with the fake analyst checked three insights, dropped a rogue insight, showed the failure reason after a crash, started a run at close and checked $2/40-turn defaults and cap handling. `docs/insights-store.md` records $1.77 for the first real run. |
| `insights-reactions` | Pass | b33e2a8d | `test_insights_reactions` verified the wrong-insight KB entry and its inclusion in the next fake prompt. A dismissed key without “what changed” was refused. Act and undo cases passed. |
| `insights-page-2` | Pass with QA bug | b3e0056c | `test_insights_page` checked old modules and endpoint removed, the revised sprint strip link, analyst-first content, receipt focus, and open evidence through a poll. `test_insights_ask_page` kept a typed question through a poll. The 54-case matrix initially failed six reading-state subtests, passed unchanged on retry, and the new checks covered both running states with controlled launch grace and the All Projects state across all six width/theme combinations. See QA-1. |
| `gh1-skill-codex-output-and-folders` | Pass | 0da2ebaf59ea | `test_skill_runtime` passed multi-MiB Codex output, usage and bounded memory checks, and project-relative read paths with both fake runners. `test_skill_schedule_tick` covered scheduled output and folder parity. The 16 KiB skip rule is in the docs and the landed commits contain `Fixes #1`. |
| `gh2-gh3-skill-answer-length-and-line-breaks` | Pass | bae45380171c | `test_skill_runtime` and `test_skill_needs` exercised route and CLI UTF-8 boundaries, refusal text, and CRLF/control normalization intact in the resumed fake runner. Chrome typed and sent two lines. The shared limit is pinned across board, runtime and docs. Both `Fixes #2` and `Fixes #3` are in the delivered history. |
| `insights-uncapped` | Pass | a28b4ba0 | `TestUncapped` and `TestCliAndApiAgree` put the merge-conflict finding beyond the cap and verified text/JSON/API parity. Re-importing the merge-conflicts entry and its three attempts from the saved project KB export into the isolated database also yielded `came_back:merge-conflicts-on-shared-lists` via `pm insights --window all --all --json`. The saved export predates sprint close. |
| `insights-dialogue` | Pass | 21b675f2 | `test_insights_ask` and `test_insights_ask_page` confirmed the checked answer appeared after a poll, receipt focus and typed-question preservation, and the sixth-question refusal, in fake data and Chrome. |
| `host-trial-prints-a-codex-start-command-without` | Pass | fe0e6562810b | `HostTrialScriptTest.test_printed_codex_start_matches_the_checklist` matched the sandbox flag in the printed dry-run command without starting Codex. |
| `host-trial-report-says-the-board-works-when-its` | Pass | — | `Sprint25CLI.test_host_report_needs_the_board_database_path` passed for an isolated serve record with a served request and no database entry. |
| `squads-page-offers-start-for-a-lead-whose-reposi` | Pass | 6cddfe057e07 | `SquadTypeRouteTest.test_repository_override_agrees_with_cli` matched CLI and board types, acceptance, origin, digest and disclosure. Chrome showed the disabled Start and the repository text. |
| `squads-summary-says-nothing-needs-you-while-a-sq` | Pass | — | `SquadsPageTypeChromeTest.test_repo_override_card_summary_and_disclosure` showed “press needs you because …” and the acceptance command with disabled Start at 390 and 1440. |
| `qa-task-lists-every-delivery` | Pass | 030301744417 | `BigSprintQATaskTest` checked 40 long deliveries in one brief, the shortening notice and command, full definitions via the CLI, and no repair from planning a closed sprint. The recovery command appears in the CLI reference and sprint guidance. |
| `header-differs-between-board-and-the-other-views` | Pass | 3b378637ff6d | `TestSameHeaderInChrome` passed the cross-view row and folding checks at 1024, 1440 and 1600 px. `TestSameHeaderStatic` passed. |
| `default-codex-host-trial-passes-a-discovered-mod` | Pass | bf9f97038858 | `HostTrialScriptTest.test_codex_worker_argv_with_default_and_explicit_model` and the Sprint 25 dry-run probe omitted `--model` for default Codex and preserved explicit selection. |
| `pm-merge-of-several-branches-does-not-name-the-f` | Pass | 8553e0e71bda | `test_merge_names_failing_tests` checked the exhausted batch result and event, output tail, and attribution for supplied fake test failures. |
| `desktop-header-hides-the-words-inbox-triage-and` | Pass | 379f6134cdc5 | `TestHeaderOneRowInChrome.test_words_rule` passed with pointer input and two-digit counts at 1440 px. |
| `browser-test-test-needs-show-all-last-row-fails` | Pass | — | `TestNeedsShowAllLastRowInChrome` passed both scroll cases. Source review confirmed the under-one-pixel tolerance. |
| `qa-knowledge-base-suite-still-expects-the-old-wo` | Pass | 69aaf4ecd3f7 | All 52 targeted `kb-s16` tests passed with current worker and lead language, including the fenced report. |
| `pm-skill-s-qa-at-sprint-end-text-offers-budget-a` | Pass | — | Read the “QA at sprint end” paragraph and checked `AgentIsRefusedPastTheCap` against temporary data. The skill and CLI agree on who can change the cap and which flags agents may pass. |
| `stats-100-ms-and-pm-status-start-up-cpu-120-ms-t` | Pass on documented recheck | 8fe88b360d53 | The merged recheck gives 45/48 ms cold stats and 88 ms status CPU at quiet load on its latest revision. On this revision, the same scripts and 5,000-task/50,000-event fixture gave 390.7/454.2 ms cold stats and 312.0 ms status CPU (284.0 ms with plugins disabled). One-minute load was 27–30, so this run does not settle the quiet-load target. See `bench.log`. |
| `qa-test-qa-test-cli-s19-kbbriefonanemptybase-sti` | Pass | 4c4d7f505d24 | `KbBriefOnAnEmptyBase` passed with fenced worker instructions and automatic recording of the test report. |
| `phone-the-ask-the-pm-button-covers-a-roadmap-goa` | Pass | 8b62d5e7f285 | `TestRoadmapPhoneProgress` showed uncovered progress at initial scroll at 390 px in both themes. |
| `host-trial-report-credits-an-empty-archive-with` | Pass | — | `Sprint25CLI.test_trial_report_requires_archive_content_when_item_count_is_positive` and `test_host_trial_evidence` checked a zero-byte archive reduces the credit despite a positive count. |
| `phone-the-ask-the-pm-button-covers-part-of-the-s` | Pass | 577b3e9bd83b | `TestPhoneFabPageEnd` confirmed the Squads setup command and final content remained clear at 390 px in both themes. |
| `lead-and-pm-knowledge-briefs-no-longer-say-what` | Pass | 1f2af8d01fce | `KbBriefOnAnEmptyBase.test_setup_page_only_and_every_reader_told_how_to_record` found the “Worth an entry” line once each for lead and PM and found `pm kb add`. Cross-checked `docs/kb/design.md`. |
| `phone-access-schedule-history-lists-run-ids-of-s` | Pass | 4d239fbe0e8c | `ScheduleLanTest.test_source_runs_are_hidden_from_schedule_reads_on_network` passed, including history and last_attempt from a local seeded board. |
| `two-qa-tests-still-fail-on-main-mergelockpertarg` | Pass | 1bc808d2e4ea | Both named methods passed. Compared their fixtures against the merge diff, which expects Review before and after contention or plugin refusal. Also ran the three revised Inbox cases with owner `you`. |

## Bugs to file

No tasks were filed from this worker. QA-1 is a test failure. The seeded production behavior passed on retry and under the controlled running-state check.

- **QA-1 · Insights state sweep can time out its own running analyst fixture** · **P0** against the delivery's required green state matrix. Run `PM_BROWSER_TESTS=1 python3 -m unittest -v tests.test_insights_page.TestInsightsPageInChrome.test_1_every_state_at_every_width_and_mode` on a busy machine, or delay the first read of the seeded `reading` project beyond 60 seconds from setup. Expected the existing insights with “The analyst is reading the project: QA reports, 4 of 7.” Actual board copy was “The analyst stopped before it finished: it was started but its process never ran” at all six width/theme combinations. The fixture creates an in-progress row without recording a process. The normal settlement path expires the fake run before the assertions. The same test passed on retry. See `chrome.log`, `chrome-retry.log` and `new-final.log` in the worker scratchpad.

## Claimed outcomes

The isolated `pm kb list --claimed` returned zero. The supplied brief named the first 30 claims and gave full attempt text for two other linked entries. The task store stayed untouched. Use the observed result for each fully specified claim below when recording it. A related delivery check alone cannot establish the scope of a claim whose attempt text is unavailable.

| Entry | Attempt | Delivery | Observation |
| --- | --- | --- | --- |
| `board-ui-spike` | 1 | `gh2-gh3-skill-answer-length-and-line-breaks` | Unverified as claimed. Saved-job Chrome question flow passed. |
| `kb-gh2-gh3-skill-answer-length-and-line-brea-1-4` | 1 | `gh2-gh3-skill-answer-length-and-line-breaks` | Unverified as claimed. 32,000-byte accepted and 32,001-byte refused route/CLI cases passed. |
| `kb-gh2-gh3-skill-answer-length-and-line-brea-1-5` | 1 | `gh2-gh3-skill-answer-length-and-line-breaks` | Unverified as claimed. Multiline resume and Chrome send passed. |
| `qa-tests-pin-what-main-changes` | 1 | `gh2-gh3-skill-answer-length-and-line-breaks` | Unverified as claimed. Limit in docs, UI and runtime matched. |
| `written-files-get-real-invisible-characters` | 1 | `gh2-gh3-skill-answer-length-and-line-breaks` | Unverified as claimed. Literal CRLF and control-character fixture normalized to the expected answer. |
| `kb-gh1-skill-codex-output-and-folders-1-1` | 1 | `gh1-skill-codex-output-and-folders` | Unverified as claimed. Long fake Codex output with preserved usage passed. |
| `kb-gh1-skill-codex-output-and-folders-1-2` | 1 | `gh1-skill-codex-output-and-folders` | Unverified as claimed. Bounded memory and scheduled-run checks passed. |
| `kb-gh1-skill-codex-output-and-folders-1-3` | 1 | `gh1-skill-codex-output-and-folders` | Unverified as claimed. Both fake runners resolved project-relative inputs. |
| `kb-qa-knowledge-base-suite-still-expects-the-1-2` | 1 | `qa-knowledge-base-suite-still-expects-the-old-wo` | Unverified as claimed. KB suite passed 52/52. |
| `qa-tests-pin-what-main-changes` | 5 | `qa-knowledge-base-suite-still-expects-the-old-wo` | Unverified as claimed. Fenced worker and lead expectations passed. |
| `kb-host-trial-prints-a-codex-start-command-w-1-1` | 1 | `host-trial-prints-a-codex-start-command-without` | Unverified as claimed. Host trial dry-run printed the prescribed flag. |
| `kb-host-trial-prints-a-codex-start-command-w-1-2` | 1 | `host-trial-prints-a-codex-start-command-without` | Unverified as claimed. Host checklist and dry-run agreed. |
| `board-ui-spike` | 2 | `phone-the-ask-the-pm-button-covers-a-roadmap-goa` | Unverified as claimed. Chrome checked 390 px roadmap progress in both themes. |
| `conv-browser-sweep-before-closing-a-sprint` | 3 | `squads-page-offers-start-for-a-lead-whose-reposi` | Unverified as claimed. Targeted Chrome ran the repository override; the full browser sweep was outside scope. |
| `kb-phone-the-ask-the-pm-button-covers-a-road-1-3` | 1 | `phone-the-ask-the-pm-button-covers-a-roadmap-goa` | Unverified as claimed. The 390 px roadmap progress checks passed. |
| `kb-qa-sprint-22-1-7` | 2 | `squads-page-offers-start-for-a-lead-whose-reposi` | Unverified as claimed. The repository override disabled Start and the disclosure matched. |
| `kb-qa-sprint-22-1-8` | 2 | `squads-page-offers-start-for-a-lead-whose-reposi` | Unverified as claimed. The repository override counted in the Squads summary. |
| `kb-qa-task-lists-every-delivery-1-1` | 1 | `qa-task-lists-every-delivery` | Unverified as claimed. 40-task brief and uncropped delivered definitions passed. |
| `qa-tests-pin-what-main-changes` | 2 | `squads-page-offers-start-for-a-lead-whose-reposi` | Unverified as claimed. Squads override paired route and Chrome checks passed. |
| `qa-tests-pin-what-main-changes` | 4 | `phone-the-ask-the-pm-button-covers-a-roadmap-goa` | Unverified as claimed. Roadmap phone regression test passed. |
| `browser-test-expects-header-item-at-a-width` | 2 | `header-differs-between-board-and-the-other-views` | Unverified as claimed. Cross-view Chrome header check passed. |
| `kb-header-differs-between-board-and-the-othe-1-4` | 1 | `header-differs-between-board-and-the-other-views` | Unverified as claimed. Header controls agreed across the tested views. |
| `kb-header-differs-between-board-and-the-othe-1-5` | 1 | `header-differs-between-board-and-the-other-views` | Unverified as claimed. Header fit checks passed at 1024, 1440 and 1600 px. |
| `kb-header-differs-between-board-and-the-othe-1-6` | 1 | `header-differs-between-board-and-the-other-views` | Unverified as claimed. Chrome parity and the 1440 px words rule passed. |
| `kb-header-differs-between-board-and-the-othe-1-7` | 1 | `header-differs-between-board-and-the-other-views` | Unverified as claimed. Header parity and the selected mobile checks passed. |
| `kb-qa-sprint-21-2-3` | 2 | `header-differs-between-board-and-the-other-views` | Unverified as claimed. The original named cross-view Chrome test passed. |
| `qa-tests-pin-what-main-changes` | 8 | `header-differs-between-board-and-the-other-views` | Unverified as claimed. The static and Chrome header tests passed. |
| `kb-default-codex-host-trial-passes-a-discove-1-3` | 1 | `default-codex-host-trial-passes-a-discovered-mod` | Unverified as claimed. Default Codex worker argv omitted its model flag. |
| `kb-qa-sprint-25-rest-1-4` | 2 | `default-codex-host-trial-passes-a-discovered-mod` | Unverified as claimed. The named Sprint 25 dry-run probe passed. |
| `kb-qa-test-qa-test-cli-s19-kbbriefonanemptyb-1-2` | 1 | `qa-test-qa-test-cli-s19-kbbriefonanemptybase-sti` | Unverified as claimed. The named empty-KB brief test passed. |
| `kb-two-qa-tests-still-fail-on-main-mergelock-1-3` | 1 | `two-qa-tests-still-fail-on-main-mergelockpertarg` | Held. Both named methods passed with the fixture in Review before and after the refusal. |
| `kb-two-qa-tests-still-fail-on-main-mergelock-1-4` | 1 | `two-qa-tests-still-fail-on-main-mergelockpertarg` | Held on the diagnosis. The three Sprint 11 checks pass with owner `you`. Base already has the corrected fixtures. |
| Unavailable (33 of 55) | — | — | No claim record in the supplied extracts or isolated store. |
| Unavailable (34 of 55) | — | — | No claim record in the supplied extracts or isolated store. |
| Unavailable (35 of 55) | — | — | No claim record in the supplied extracts or isolated store. |
| Unavailable (36 of 55) | — | — | No claim record in the supplied extracts or isolated store. |
| Unavailable (37 of 55) | — | — | No claim record in the supplied extracts or isolated store. |
| Unavailable (38 of 55) | — | — | No claim record in the supplied extracts or isolated store. |
| Unavailable (39 of 55) | — | — | No claim record in the supplied extracts or isolated store. |
| Unavailable (40 of 55) | — | — | No claim record in the supplied extracts or isolated store. |
| Unavailable (41 of 55) | — | — | No claim record in the supplied extracts or isolated store. |
| Unavailable (42 of 55) | — | — | No claim record in the supplied extracts or isolated store. |
| Unavailable (43 of 55) | — | — | No claim record in the supplied extracts or isolated store. |
| Unavailable (44 of 55) | — | — | No claim record in the supplied extracts or isolated store. |
| Unavailable (45 of 55) | — | — | No claim record in the supplied extracts or isolated store. |
| Unavailable (46 of 55) | — | — | No claim record in the supplied extracts or isolated store. |
| Unavailable (47 of 55) | — | — | No claim record in the supplied extracts or isolated store. |
| Unavailable (48 of 55) | — | — | No claim record in the supplied extracts or isolated store. |
| Unavailable (49 of 55) | — | — | No claim record in the supplied extracts or isolated store. |
| Unavailable (50 of 55) | — | — | No claim record in the supplied extracts or isolated store. |
| Unavailable (51 of 55) | — | — | No claim record in the supplied extracts or isolated store. |
| Unavailable (52 of 55) | — | — | No claim record in the supplied extracts or isolated store. |
| Unavailable (53 of 55) | — | — | No claim record in the supplied extracts or isolated store. |
| Unavailable (54 of 55) | — | — | No claim record in the supplied extracts or isolated store. |
| Unavailable (55 of 55) | — | — | No claim record in the supplied extracts or isolated store. |

## Tests run

| Suite | Command | Result |
| --- | --- | --- |
| hosts-s14 | `python3 -m unittest discover -s tests/qa -t . -p test_hosts_s14.py` | 29 passed, exit 0 |
| kb-s16 | `python3 -m unittest discover -s tests/qa -t . -p test_kb_s16.py` | 52 passed, exit 0 |
| Backend delivery modules and named QA methods | Command below | 411 passed, exit 0. Includes all 42 tests in the masking contract. |
| Chrome delivery methods | Command below | 33 tests, 31 passed, 1 method failed in 6 subtests, 1 skip, exit 1. See QA-1. |
| Host, role, squad and Inbox methods | Command below | 11 passed, exit 0 |
| Chrome retry and repository override | Command below | 2 passed, exit 0 |
| New QA regression | `PM_BROWSER_TESTS=1 python3 -m unittest -v tests.qa.test_sprint24_insights` | 3 passed, exit 0. 60 mock, 12 running-state and 6 All Projects combinations. |
| Performance probes | Three commands below | Exit 0. Five measurements per path on the supplied fixtures. See the performance delivery row. |
| Suite-table checks | `python3 scripts/run_tests.py test_qa_targeted` | 16 passed, exit 0 |
| Common guards | Command below | 197 passed, exit 0 |
| Changelog | `python3 scripts/changelog.py check` | 39 fragments passed, exit 0 |
| Reference | `python3 scripts/reference.py --check` | 118 fragments and 695 entries passed, exit 0 |
| Contrast | `python3 scripts/contrast_check.py` | 24,200 checks across 22 themes passed, exit 0 |

Exact grouped invocations from the worktree, with the worker's temporary environment sourced first.

```sh
python3 -m unittest -v tests.test_findings tests.test_findings_followup tests.test_insights_store tests.test_insights_check tests.test_insights_run tests.test_insights_reactions tests.test_insights_ask tests.test_skill_runtime tests.test_skill_schedule_tick tests.test_skill_needs tests.test_skills_store tests.test_host_trial tests.test_host_trial_evidence tests.test_lead_controls_type tests.test_qa_task_lists_every_delivery tests.test_merge_names_failing_tests tests.test_skill_schedules tests.test_masking_contract tests.qa.test_cli_s19.KbBriefOnAnEmptyBase tests.qa.test_cli_sprint10.MergeLockPerTarget.test_same_target_excludes tests.qa.test_cli_sprint11.PluginsDocFreeze.test_the_freeze_session_of_section_11
PM_BROWSER_TESTS=1 python3 -m unittest -v tests.test_insights_page tests.test_insights_ask_page tests.test_skills_board_run.SkillBoardRunsInChrome.test_run_stop_failure_and_question_across_viewports_and_themes tests.test_board_nits_from_demo_shots.TestSameHeaderStatic tests.test_board_nits_from_demo_shots.TestSameHeaderInChrome tests.test_board_leftovers_4.TestHeaderOneRowInChrome.test_words_rule tests.test_needs_show_all_last_row tests.test_roadmap_phone_progress tests.test_phone_fab_page_end tests.test_squads_list_rows.SquadsRowsSeededChromeTest.test_1_every_state_word_sentence_and_action tests.test_squads_list_rows.SquadsRowsSeededChromeTest.test_2_page_head
python3 -m unittest -v tests.test_squads_page_type.SquadTypeRouteTest.test_repository_override_agrees_with_cli tests.qa.test_cli_sprint25.Sprint25CLI.test_host_report_needs_the_board_database_path tests.qa.test_cli_sprint25.Sprint25CLI.test_trial_report_requires_archive_content_when_item_count_is_positive tests.qa.test_cli_sprint25.Sprint25CLI.test_trial_default_omits_model_from_codex_exec tests.test_qa_cap_at_launch.AgentIsRefusedPastTheCap tests.qa.test_cli_sprint11.FeedNoiseAndInboxWording.test_inbox_says_events_in_the_feeds_words tests.qa.test_cli_sprint11.InboxLimitRetest.test_limit_below_one_is_refused_both_ways tests.qa.test_cli_sprint11.InboxLimitRetest.test_no_contradicting_nothing_waiting_line
PM_BROWSER_TESTS=1 python3 -m unittest -v tests.test_squads_page_type.SquadsPageTypeChromeTest.test_repo_override_card_summary_and_disclosure tests.test_insights_page.TestInsightsPageInChrome.test_1_every_state_at_every_width_and_mode
python3 scripts/run_tests.py test_agent_guard test_ps_callers test_readme test_reference_merge test_board_core_split test_parallel_features test_server_static test_board_phone test_stylesheet_numbers test_release test_agent_text_quoted test_sprint_names_in_messages test_cli_index test_routes
python3 scripts/spike/bench_serve.py build "$PMWORK/bench" 5000 50000
python3 scripts/spike/bench_serve.py time "$PMWORK/bench/big.db" demo 5
python3 scripts/spike/bench_cpu.py 5 "$PMWORK/bench/demo.db" bookings
```

Browser artifacts include `shots/mock-insights-rich-390-dark.png`, `shots/mock-insights-2-real-1440-light.png`, `shots/mock-insights-2-dialogue-390-dark.png`, and `shots/active-reading-390-dark.png`. The captures are in the worker scratchpad alongside the logs.

## Not run, and why

| Suite | Reason |
| --- | --- |
| `board-core` | its Covers cell is empty |
| `board-kb-s16` | covers nothing this sprint changed |
| `board-pages` | its Covers cell is empty |
| `board-pages-s10` | its Covers cell is empty |
| `board-pages-s11` | its Covers cell is empty |
| `board-pages-s12` | its Covers cell is empty |
| `board-s10` | its Covers cell is empty |
| `board-s11` | its Covers cell is empty |
| `board-s12` | its Covers cell is empty |
| `board-s13` | its Covers cell is empty |
| `board-s14` | its Covers cell is empty |
| `board-s18` | its Covers cell is empty |
| `board-scroll-bottom` | its Covers cell is empty |
| `board-themes-s15` | covers nothing this sprint changed |
| `cli-s15` | its Covers cell is empty |
| `cli-sprint10` | its Covers cell is empty |
| `cli-sprint11` | its Covers cell is empty |
| `cli-sprint12` | its Covers cell is empty |
| `cli-sprint13` | its Covers cell is empty |
| `cli-sprint14` | its Covers cell is empty |
| `cli-sprint9` | its Covers cell is empty |
| `guard-server-s18` | its Covers cell is empty |
| `nudges-s18` | its Covers cell is empty |
| `roadmap-s18` | covers nothing this sprint changed |
| `security-s11` | its Covers cell is empty |
| `security-s12` | its Covers cell is empty |
| `security-s13` | its Covers cell is empty |
| `security-s14` | its Covers cell is empty |
| `security-s15` | its Covers cell is empty |
| `security-s18` | its Covers cell is empty |
| `standalone-s15` | its Covers cell is empty |

- Full `scripts/check.sh`, all-QA, and full browser sweep were outside this targeted run. Landing owns the full product check. The route-absent Chrome check skipped because this build has the reaction routes.
- `insights-user-check` carried over. The user's judgment of suggestions against the current project needs its own task and real project data.
- No additional masking suites, live provider runs, or live-board checks. Existing fake-runner tests and saved evidence covered the safe paths.
- The six no-SHA deliveries have no changed-path inventory. Their definitions are covered in the delivery table.
- An independent quiet-load performance verdict was unavailable. The benchmark ran under concurrent system load, including CPU-heavy file events, media analysis, and other Python processes.

## Changed paths outside the selected suite globs

The delivery brief counted 673 uncovered task/path pairs from its merge records. Those event records are unavailable in the isolated store. Reapplying the suite table to the supplied SHAs' first-parent diffs yields 277 pairs below. This is a coverage inventory. Delivery-level tests are recorded above. The new `insights-s24` row in the suite table covers the mock trees and active-state rendering paths on future sprints.

| Delivery | Uncovered paths from its supplied SHA |
| --- | --- |
| `insights-design` | `README_AGENTS.md`<br>`docs/design/insights.md`<br>`docs/design/mocks/insights/data.js`<br>`docs/design/mocks/insights/index.html`<br>`docs/design/mocks/insights/insights.css`<br>`docs/design/mocks/insights/mock.css`<br>`docs/design/mocks/insights/mock.js` |
| `insights-findings` | `README_AGENTS.md`<br>`changes/insights-findings.md`<br>`docs/insights.md`<br>`pmtool/cli_index.json`<br>`pmtool/findings.py`<br>`pmtool/insights_cli.py`<br>`pmtool/routes/findings.py`<br>`skills/pm/SKILL.md`<br>`tests/test_findings.py` |
| `insights-findings-followup` | `README_AGENTS.md`<br>`changes/insights-findings-followup.md`<br>`docs/insights.md`<br>`pmtool/assistant.py`<br>`pmtool/cli.py`<br>`pmtool/cli_index.json`<br>`pmtool/db.py`<br>`pmtool/findings.py`<br>`pmtool/findings_followup.py`<br>`pmtool/request_cli.py`<br>`pmtool/requests_store.py`<br>`pmtool/routes/findings.py`<br>`pmtool/routes/requests.py`<br>`pmtool/routes/tasks.py`<br>`tests/test_findings.py`<br>`tests/test_findings_followup.py` |
| `insights-design-2` | `README_AGENTS.md`<br>`docs/design/insights-2.md`<br>`docs/design/mocks/insights-2/charts.js`<br>`docs/design/mocks/insights-2/data.js`<br>`docs/design/mocks/insights-2/findings-data.js`<br>`docs/design/mocks/insights-2/findings.js`<br>`docs/design/mocks/insights-2/index.html`<br>`docs/design/mocks/insights-2/insights2.css`<br>`docs/design/mocks/insights-2/mock.js` |
| `insights-store` | `README_AGENTS.md`<br>`changes/insights-store.md`<br>`docs/insights-store.md`<br>`docs/insights.md`<br>`docs/storage.md`<br>`pmtool/cli_index.json`<br>`pmtool/db.py`<br>`pmtool/insights_cli.py`<br>`pmtool/insights_store.py`<br>`pmtool/insights_store_cmd.py`<br>`pmtool/pm_gate.py`<br>`pmtool/project_rename.py`<br>`pmtool/routes/insights_store.py`<br>`pmtool/secret_columns.py`<br>`pmtool/static/insights-store-feed.js`<br>`pmtool/text_mask.py`<br>`tests/test_insights_store.py`<br>`tests/test_migration_rows.py` |
| `insights-check` | `README_AGENTS.md`<br>`changes/insights-check.md`<br>`docs/insights-check.md`<br>`docs/insights-store.md`<br>`pmtool/insights_check.py`<br>`pmtool/insights_check_text.py`<br>`pmtool/insights_store.py`<br>`tests/fixtures/insights_check/mock_insights.json`<br>`tests/insights_check_seed.py`<br>`tests/test_insights_check.py`<br>`tests/test_insights_store.py` |
| `insights-analyst-run` | `README_AGENTS.md`<br>`changes/insights-analyst-run.md`<br>`docs/insights-store.md`<br>`pmtool/cli_index.json`<br>`pmtool/insights_run.py`<br>`pmtool/insights_run_cli.py`<br>`pmtool/insights_store_cmd.py`<br>`pmtool/launch_claim.py`<br>`pmtool/routes/insights_run.py`<br>`pmtool/routes/insights_store.py`<br>`pmtool/static/settings-insights.js`<br>`pmtool/templates/insights_analyst_example.json`<br>`pmtool/templates/insights_analyst_prompt.md`<br>`tests/__init__.py`<br>`tests/fake_analyst.py`<br>`tests/test_insights_run.py` |
| `insights-reactions` | `README_AGENTS.md`<br>`changes/insights-reactions.md`<br>`docs/insights-store.md`<br>`pmtool/cli.py`<br>`pmtool/insights_reactions.py`<br>`pmtool/insights_reactions_cmd.py`<br>`pmtool/insights_store.py`<br>`pmtool/insights_store_cmd.py`<br>`pmtool/routes/insights_reactions.py`<br>`pmtool/static/insights-store-feed.js`<br>`pmtool/text_mask.py`<br>`tests/test_insights_reactions.py` |
| `insights-page-2` | `README.md`<br>`README_AGENTS.md`<br>`changes/insights-page-2.md`<br>`docs/design/direction.md`<br>`docs/insights.md`<br>`pmtool/insights.py`<br>`pmtool/routes/insights.py`<br>`pmtool/static/ask.js`<br>`pmtool/static/css/540-insights.css`<br>`pmtool/static/css/545-insights-2.css`<br>`pmtool/static/css/580-board-leftovers-5.css`<br>`pmtool/static/insights-cards.js`<br>`pmtool/static/insights-charts.js`<br>`pmtool/static/insights-findings.js`<br>`pmtool/static/insights-geom.js`<br>`pmtool/static/insights-over.js`<br>`pmtool/static/insights-react.js`<br>`pmtool/static/insights-receipts.js`<br>`pmtool/static/insights-run.js`<br>`pmtool/static/insights-traces.js`<br>`pmtool/static/insights-trend.js`<br>`pmtool/static/insights-view.js`<br>`pmtool/static/insights.js`<br>`scripts/qa/s12_core_probe.py`<br>`scripts/theme_audit.py`<br>`tests/fixtures/insights_mock.json`<br>`tests/insights_page_seed.py`<br>`tests/qa/test_board_s12.py`<br>`tests/qa/test_board_s13.py`<br>`tests/qa/test_cli_sprint12.py`<br>`tests/qa/test_cli_sprint13.py`<br>`tests/test_board_fixes_s12.py`<br>`tests/test_board_leftovers_5.py`<br>`tests/test_board_leftovers_6.py`<br>`tests/test_design_page_heads_meta.py`<br>`tests/test_findings.py`<br>`tests/test_insights.py`<br>`tests/test_insights_page.py`<br>`tests/test_leftovers_s15_fix_round.py`<br>`tests/test_request_assistant.py`<br>`tests/test_s15_test_infra.py` |
| `gh1-skill-codex-output-and-folders` | `changes/gh1-skill-codex-output-and-folders.md`<br>`docs/skill-board.md`<br>`pmtool/skill_runtime.py`<br>`tests/skill_fakes.py`<br>`tests/test_skill_runtime.py`<br>`tests/test_skill_schedule_tick.py` |
| `gh2-gh3-skill-answer-length-and-line-breaks` | `README_AGENTS.md`<br>`changes/gh2-gh3-skill-answer-length-and-line-breaks.md`<br>`docs/skill-board.md`<br>`docs/spikes/skill-board.md`<br>`pmtool/needs_ask.py`<br>`pmtool/skill_cli.py`<br>`pmtool/skill_run_cmd.py`<br>`pmtool/skill_runtime.py`<br>`pmtool/skills.py`<br>`pmtool/static/skill-answer.js`<br>`reference/skills-run-engine.md`<br>`tests/skill_fakes.py`<br>`tests/test_skill_needs.py`<br>`tests/test_skill_runtime.py`<br>`tests/test_skills_board_run.py`<br>`tests/test_skills_store.py` |
| `insights-uncapped` | `README_AGENTS.md`<br>`changes/insights-uncapped.md`<br>`docs/insights.md`<br>`pmtool/cli_index.json`<br>`pmtool/findings.py`<br>`pmtool/insights_cli.py`<br>`pmtool/routes/findings.py`<br>`tests/test_findings.py` |
| `insights-dialogue` | `README_AGENTS.md`<br>`changes/insights-dialogue.md`<br>`docs/insights-store.md`<br>`docs/storage.md`<br>`pmtool/db.py`<br>`pmtool/insights_ask.py`<br>`pmtool/insights_ask_cmd.py`<br>`pmtool/insights_ask_run.py`<br>`pmtool/insights_run.py`<br>`pmtool/insights_store.py`<br>`pmtool/insights_store_cmd.py`<br>`pmtool/launch_claim.py`<br>`pmtool/pm_gate.py`<br>`pmtool/project_rename.py`<br>`pmtool/routes/insights_ask.py`<br>`pmtool/routes/insights_store.py`<br>`pmtool/secret_columns.py`<br>`pmtool/static/css/546-insights-ask.css`<br>`pmtool/static/insights-ask-feed.js`<br>`pmtool/static/insights-ask.js`<br>`pmtool/static/insights-cards.js`<br>`pmtool/static/insights.js`<br>`pmtool/templates/insights_ask_prompt.md`<br>`pmtool/text_mask.py`<br>`tests/fake_analyst.py`<br>`tests/test_insights_ask.py`<br>`tests/test_insights_ask_page.py`<br>`tests/test_insights_store.py` |
| `host-trial-prints-a-codex-start-command-without` | `changes/host-trial-prints-a-codex-start-command-without.md`<br>`docs/hosts-checklist.md`<br>`scripts/host_trial.sh`<br>`scripts/host_trial_report.py`<br>`tests/test_host_trial.py`<br>`tests/test_host_trial_evidence.py` |
| `squads-page-offers-start-for-a-lead-whose-reposi` | `README_AGENTS.md`<br>`changes/squads-page-offers-start-for-a-lead-whose-reposi.md`<br>`docs/design/squads.md`<br>`docs/squad-types.md`<br>`pmtool/routes/squad_actions.py`<br>`pmtool/routes/squad_archive.py`<br>`pmtool/routes/squad_create.py`<br>`pmtool/routes/squad_type_text.py`<br>`pmtool/routes/squads.py`<br>`pmtool/squad_actions.py`<br>`pmtool/squad_type_use.py`<br>`pmtool/squads.py`<br>`pmtool/static/squad-state.js`<br>`pmtool/static/squad-type-words.js`<br>`pmtool/static/squad-type.js`<br>`pmtool/static/squads.js`<br>`reference/squads-page-type.md`<br>`tests/squads_rows_seed.py`<br>`tests/test_lead_controls_type.py`<br>`tests/test_squad_new.py`<br>`tests/test_squad_new_chrome.py`<br>`tests/test_squad_type_grants.py`<br>`tests/test_squad_type_on_squads.py`<br>`tests/test_squads_list_rows.py`<br>`tests/test_squads_page_type.py` |
| `qa-task-lists-every-delivery` | `README_AGENTS.md`<br>`changes/qa-task-lists-every-delivery.md`<br>`pmtool/qa.py`<br>`pmtool/qa_cli.py`<br>`reference/qa-task-lists-every-delivery.md`<br>`skills/pm/SKILL.md`<br>`tests/test_agent_text_quoted.py`<br>`tests/test_hosts.py`<br>`tests/test_qa_task_lists_every_delivery.py` |
| `header-differs-between-board-and-the-other-views` | `changes/header-differs-between-board-and-the-other-views.md`<br>`pmtool/static/nav-room.js`<br>`tests/test_board_nits_from_demo_shots.py` |
| `default-codex-host-trial-passes-a-discovered-mod` | `changes/default-codex-host-trial-passes-a-discovered-mod.md`<br>`docs/hosts-checklist.md`<br>`pmtool/codex_models.py`<br>`scripts/host_trial.sh`<br>`scripts/host_trial_report.py`<br>`tests/test_codex_models.py`<br>`tests/test_host_neutral_wording.py`<br>`tests/test_host_trial.py`<br>`tests/test_host_trial_evidence.py`<br>`tests/test_host_trial_real_agent.py` |
| `pm-merge-of-several-branches-does-not-name-the-f` | `changes/pm-merge-of-several-branches-does-not-name-the-f.md`<br>`pmtool/merge_train.py`<br>`tests/test_merge_names_failing_tests.py` |
| `desktop-header-hides-the-words-inbox-triage-and` | `changes/desktop-header-hides-the-words-inbox-triage-and.md`<br>`pmtool/static/css/800-nav-room.css` |
| `qa-knowledge-base-suite-still-expects-the-old-wo` | `tests/qa/test_kb_s16.py`<br>`tests/test_needs_show_all_last_row.py` |
| `stats-100-ms-and-pm-status-start-up-cpu-120-ms-t` | `docs/spikes/tech-stack.md` |
| `qa-test-qa-test-cli-s19-kbbriefonanemptybase-sti` | `changes/qa-test-qa-test-cli-s19-kbbriefonanemptybase-sti.md`<br>`tests/qa/test_cli_s19.py` |
| `phone-the-ask-the-pm-button-covers-a-roadmap-goa` | `changes/phone-the-ask-the-pm-button-covers-a-roadmap-goa.md`<br>`changes/pm-skill-s-qa-at-sprint-end-text-offers-budget-a.md`<br>`pmtool/static/css/809-roadmap-phone-progress.css`<br>`skills/pm/SKILL.md`<br>`tests/test_roadmap_phone_progress.py` |
| `phone-the-ask-the-pm-button-covers-part-of-the-s` | `changes/phone-the-ask-the-pm-button-covers-part-of-the-s.md`<br>`pmtool/static/fab-room.js`<br>`tests/test_phone_fab_page_end.py` |
| `lead-and-pm-knowledge-briefs-no-longer-say-what` | `changes/lead-and-pm-knowledge-briefs-no-longer-say-what.md`<br>`docs/kb/design.md`<br>`tests/qa/test_cli_s19.py` |
| `phone-access-schedule-history-lists-run-ids-of-s` | `changes/phone-access-schedule-history-lists-run-ids-of-s.md`<br>`pmtool/skill_schedules.py`<br>`tests/test_skill_schedules.py` |
| `two-qa-tests-still-fail-on-main-mergelockpertarg` | `changes/two-qa-tests-still-fail-on-main-mergelockpertarg.md`<br>`tests/qa/test_cli_sprint10.py`<br>`tests/qa/test_cli_sprint11.py` |
