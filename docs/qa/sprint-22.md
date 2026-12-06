# QA Sprint 22

**Squads for any kind of project.** Tested main at
`154a65f724e8d827cf49166835de8f695184751b`, the commit checked out
when `pm/qa-sprint-22` started. All fixture repositories, databases,
install links, boards, and agent substitutes were disposable. Chrome used
a mock Keychain and a loopback server with an OS-assigned port. User-mode
commands used the CLI's test trust flag against the isolated database.
Separate agent-mode invocations exercised the refusals.

Some merge SHAs in the brief exist locally on a different history. The
table names the corresponding reachable merges or implementation commits
used for the path audit. The shared checklist already existed. Of 17 deliveries, 13 passed, one
failed, and three were not testable in full.

## Delivered tasks

| Task | Reachable change | Verdict | Evidence |
| --- | --- | --- | --- |
| `squad-types-core` | `c5de1849`, `02f100cc` | Pass | `pm squad type show` returned Lead, Worker, Done when and delivery for build, QA, design, research and writing. Accepted a custom document type and read its rules in the lead argv and `pm squad type brief`. In a second fixture, an actual `pm squad launch` started a bounded fake lead that saw the writing prompt and produced a document. Review reported that nothing ran, the user accepted the document, the document reached the fixture's main branch and its task was done. Document delivery still uses Git for transport. |
| `kb-setup-test-fails-from-installed-checkout` | `7892e704` | Pass | The existing installed-link assertion passed. An independent CLI probe ran `pm kb show setup` from checkout code, added `~/.skillpm/app` under the fixture HOME and ran `pm kb setup` again. The setup page changed from “pm runs from a checkout that is not the installed app” to “pm runs from the installed app.” The user's installed checkout was not used. |
| `squad-type-checks` | `2fd6e70d` | Pass | A harmless type check and project test command wrote different markers. `pm test`, `pm review`, `pm merge --into squad/press` and `pm squad integrate --no-serve` each wrote one type marker and no project marker. Review printed “The printer has approved a proof.” A forced merge was refused before acceptance, an agent could not answer, and the user's “Merge it” allowed it. |
| `squad-type-grants` | `2fce733b` | Not testable in full | Unaccepted type, missing grant, agent acceptance/grant and changed-file refusal all registered on the CLI. Acceptance printed the complete file, and the changed-file refusal printed both independently computed digests. Lead argv had WebFetch and WebSearch only after grant. Actual Claude tool enforcement requires the real launch excluded by this brief. |
| `folder-init-repo` | `4c27e6e1` | Pass | `pm orient` returned `git: null` in JSON, named `pm project init-repo` in text and flagged both fixture iCloud Drive and Dropbox paths. An agent was refused. A user-mode command created one commit containing the original file, preserving its bytes, mode and mtime. The synced-folder fixture's existing warning test also passed. |
| `squads-page-type` | `edf4f85f` | Pass | Headless Chrome at 390, 1024 and 1440 CSS px in light and dark. The custom type badge appeared on both surfaces and clicking the disclosure showed the three sections. The literal string `<b data-s22-probe>Literal lead text</b>` appeared without a matching DOM element. Space closed the disclosure, its accessibility region was named “Squad type programme” and the squad page fit the viewport. |
| `squad-types-skill` | `04fd8648` | Pass | Compared the merge's removed lead paragraph with `pm squad type show qa`. The type owns the QA-specific lead steps. The squad-lead section of `skills/pm/SKILL.md` has a generic type paragraph, the plain-folder bullet asks the user, and `reference/squad-types-skill.md` supplies the generated reference section. |
| `type-check-allow-list-and-leftovers` | `e9be5570` | Pass | Lead and worker dry-run argv had no Bash entry for either marker-writing check. A detached task checkout ran the type check with `pm test PATH --task invite`. With the type changed to build, `pm merge --prepare invite` ran the project marker once. |
| `plain-folder-must-not-create-stray-project` | `46d82741` | Pass | In a new folder named `unexpected`, an agent's `pm task add` returned 2 and `pm status --json` still reported `exists: false`. `pm orient` read the folder normally. An explicit `-p plain` allowed creation, a subsequent implicit write worked there, and `pm squad archive press` returned no open items in the known plain folder. |
| `pm-start-up-costs-168-ms-cpu-per-call-tests-star` | `fb2306c8` | Pass | Alternated 12 warmed samples per side of `python3 bin/pm -p timing --json status`, with separate compatible fixture DBs. Median child user plus system CPU fell from 42.8 to 36.5 ms, about 15%. The JSON fields and their values matched. |
| `test-insights-ask-runs-a-whole-fake-analyst-run` | `23c9110a` | Pass | Counted `Asking._make_world` calls while running all four `TestAnswers` cases. They passed with one finished fake analyst run built by the class. Each test copied the fixture into its own directory. |
| `test-real-home-guard-s-three-sweeps-start-636-au` | `2cb2b719` | Pass | Built the fixture copy with bytecode, then made a source-only control. Seven CLI reads each with bytecode writes disabled gave equal output and median CPU of 109.37 ms from source and 34.12 ms from precompiled code. Enumerating leaf commands yielded 255 per layout on this main, 765 across three layouts. The change reduces CPU per process and leaves the sweep count and assertions in place. The full three-layout sweep was outside the measured sample. |
| `update-tests-still-slowest` | `9aadbf1b` | Pass | Five classes built both fixtures against the same main product files. All 36 cases per side passed. CPU fell from 62.46 s to 34.60 s (44.6%). All 40 module test IDs were preserved and direct test assertion calls increased from 156 to 159, with none removed in the AST comparison. See timings below. |
| `lead-controls-know-the-type` | `238138f8` | Fail | Start was visibly disabled for the unaccepted home type at all six widths/modes. The disclosure caret was visible in the default UI font at those sizes. The page summary nevertheless said “Nothing needs you” for a squad waiting on type acceptance. With a repo-local `writing.md` override, `pm squad show press --json` reported `origin: project, usable: false`, while Chrome offered Start and the text endpoint returned `origin: built-in`. See Bugs to file. |
| `type-grants-worker-tools-and-board` | `434f800c` | Not testable in full | Granted worker argv contained WebFetch and WebSearch in both tool lists. Chrome showed a read-only Needs you item with `pm squad type accept programme`; the API returned kind `setup`, no questions and the same command. Acceptance and grants are terminal actions by the delivered design. Actual Claude tool limits remain unverified. |
| `test-check-stops-cleanly-checkstops-fake-tests-d` | `ba4cc4a5` | Pass | Five `CheckStops` cases and the separate watchdog clock-jump test passed. The fake-suite SIGKILL case injects a +900 s wall jump before the sleepers report ready and verifies that their PIDs die after the check process. Only the three-test fake copy of `check.sh` ran. |
| `four-single-flakes` | `e2b47e58` | Not testable in full | Reran three identified cases: the Node thread-opening promise, the serve helper's readiness record, and the starting squad fixture with the wall TTL disabled. All passed. The merge's changelog and diff name and change three cases. The supplied detail gives no fourth distinct case. |

Product tests referenced by done definitions are left to landing when they
require the full project check. Antigravity and real model sessions were
excluded. The six carried-over tasks were outside this pass.

## Checklist

| Section | Verdict | Evidence |
| --- | --- | --- |
| 1. Delivered tasks | Fail | All 17 rated above. The repository override still misleads the board. |
| 2. Project tests | Not run | The brief leaves the full `scripts/check.sh` and `pm test` with that project command to landing. The selected guards, named evidence and regression runs are below. |
| 3. Use the product | Pass for exercised paths | CLI with JSON and text, shell markers for checks, user and agent paths, bounded fake lead, isolated Chrome and keyboard disclosure. |
| 4. Regression | Fail | Roadmap and the eligible Hosts cases passed. KB regression had seven failing test methods on the current main. |
| 5. Bugs | Pass | Reproductions and severities below for PM triage. |
| 6. Report | Pass | This report, one regression module and one changelog note. |
| 7. SkillPM board and CLI | Pass for exercised paths | Six viewport/mode combinations each for `/squads` and `/squad/press` plus the Needs you row and repository-override probe. No drag surface changed. |
| 8–11. Standing regressions | Scoped | The suite map chose Hosts, KB and Roadmap. The masking contract ran once. Other legacy suites and the whole-repo browser sweep were excluded. |

### Chrome matrix

| CSS width | Light Squads | Dark Squads | Light squad | Dark squad |
| --- | --- | --- | --- | --- |
| 390 | Pass | Pass | Pass | Pass |
| 1024 | Pass | Pass | Pass | Pass |
| 1440 | Pass | Pass | Pass | Pass |

Screenshots are in the QA scratchpad `qa-sprint-22/shots/`, named
`squads-WIDTH-MODE.png`, `squad-press-WIDTH-MODE.png`,
`needs-you-1440-light.png` and `repo-override-1440-light.png`.
The matrix exercises the default theme in both color modes. The contrast
script covers all shipped themes. The approach uses real pointer/touch and
keyboard events. It does not certify every tab stop on the surrounding
board or run the full browser sweep.

### Update measurements

| Class | Tests per build | Old wall (s) | Current wall (s) |
| --- | ---: | ---: | ---: |
| RefusalTest | 19 | 32.26 | 14.88 |
| MainCaseTest | 7 | 13.61 | 7.09 |
| StrayTagTest | 5 | 13.22 | 7.76 |
| ToTest | 4 | 10.08 | 6.80 |
| BoardRestartTest | 1 | 5.04 | 4.15 |
| All | 36 | 74.21 | 40.69 |

Measured alone in a single Python process with `RUSAGE_SELF` plus reaped
child CPU, using `9aadbf1b^1:tests/test_update.py` versus the current
fixture code. Both test drivers executed the same current product code.
For RefusalTest, nineteen fixture copies fell from 12.82 s wall and
12.26 s CPU to 0.30 s wall and 0.29 s CPU. Fixture-level Git fell from
7.15 s wall and 4.25 s CPU to 3.97 s wall and 3.44 s CPU. The 25
`pm update` invocations were 5.92 s wall and 4.13 s CPU before and
6.03 s wall and 4.25 s CPU after. Those intervals overlap setup where
appropriate and do not sum to the whole class.

In a separate profiled successful update
(`MainCaseTest.test_behind_by_one_tag`, 1 passed), the product's
`run` used 402 ms wall and 347 ms CPU, including 221/202 ms for
planning, 2/1 ms for SQLite backup, 24/22 ms for the switch, 5/5 ms
within the switch to invalidate stale bytecode, and 127/93 ms for the
board refresh check. The fixture builds its CLI/bytecode before the test.
This update path does not invoke a standalone compile or self-check step.
The measured savings are in the tests' fixtures.

## Claimed outcomes

The PM can record these independently observed results with `pm kb confirm`.
The original entries were supplied in the task brief. The live KB was
outside this pass, so no confirmation was written there.

| Entry | Attempt | Observer in brief | Result to record |
| --- | ---: | --- | --- |
| `pm-error-masks-own-digests` | 1 | Worker test run | Worked. The independent CLI changed-type refusal printed both exact SHA-256 digests computed directly from the fixture's old and new bytes. |
| `machine-sleep-jumps-the-wall-clock` | 3 | None | Worked. `CheckStops.test_sigkill_of_check_sh_alone` and `WatchdogStopsHelpers.test_a_machine_sleep_does_not_pass_the_deadline` passed on the fake tree with injected wall-clock jumps. |
| `machine-sleep-jumps-the-wall-clock` | 5 | None | Worked for the identified fixture. `EveryStateTest.test_api_and_cli_agree_on_every_state` kept the seeded squad starting. An independent API probe aged the same fixture by 900 s and observed `starting` with the fixture patch, `not_started` with the 120 s TTL restored. |
| `check-wall-time` | 4 | None | Worked. The five-class run had the same 36 executed tests per side and took 44.6% less CPU. The product update time in RefusalTest was essentially unchanged within this sample. |

## Tests and checks run

| Command or selection | Result |
| --- | --- |
| `python3 -m unittest discover -s tests/qa -t . -p test_roadmap_s18.py` | 34 passed, exit 0. |
| `kb-s16` via `unittest` discovery for `test_kb_s16.py` | 44 ran, 7 test methods failed (16 failure records including subtests), exit 1. Eight cases devoted to frozen masking or cross-host Antigravity markers were filtered. |
| `hosts-s14` via `unittest` for `test_hosts_s14.py` | 7 passed, exit 0. Selected `InstallFlags.test_path_note`, `InstalledContent.test_codex_and_claude_skill`, `InstalledContent.test_installed_pm_runs_with_temp_db`, and `PluginTrustMarkers` methods `test_add_and_enable_each_marker_each_form`, `test_terminal_only_no_override`, `test_no_terminal_no_override_refused`, `test_hooks_add_each_marker`. Used PM_AGENT, CLAUDECODE and CODEX_THREAD_ID for the two parametrized marker methods. Omitted Antigravity, frozen masking, and combined/default installer cases that involve Antigravity. |
| `PM_BROWSER_TESTS=1 python3 -m unittest -v tests.qa.test_squad_types_s22` | 5 passed, exit 0, including six Chrome subtests. |
| `python3 -m unittest -v` focused product tests listed below | 11 passed, exit 0. |
| `python3 -m unittest tests.test_masking_contract` | 42 passed, exit 0, one run. |
| `python3 scripts/run_tests.py test_agent_guard test_ps_callers test_readme test_reference_merge test_board_core_split test_parallel_features test_server_static test_board_phone test_stylesheet_numbers test_release test_agent_text_quoted test_sprint_names_in_messages test_cli_index test_routes` | 196 tests, exit 0, serial. |
| `python3 scripts/run_tests.py test_readme` after writing the report | 16 tests, exit 0. |
| `python3 scripts/changelog.py check` | One fragment, exit 0. |
| `python3 scripts/reference.py --check` | 109 fragments, 667 entries, exit 0. |
| `python3 scripts/contrast_check.py` | 24,200 pairs, 22 themes, zero failures, exit 0. |
| Independent scratch probes | Repo override reproduced in Chrome, fake lead document flow passed, startup and precompiled copy comparison passed, four Insights tests passed with one build, update comparison passed 36/36 per side plus one phase-profile run. |

Roadmap and KB overlapped. Hosts began after they finished. Slow runs
coincided with machine sleep and other work on the machine. The guard
runner reported 33,379.8 s of sleep, and the CPU sample showed active
filesystem indexing, other QA workers and ordinary browser processes.
No host sleep, service change or process from another worker was induced
by QA. The final process check excluded the PM-owned launcher for this
worker and found no QA-started processes.

Focused unittest selectors:

- `tests.test_check_stops_cleanly.CheckStops`
- `tests.test_helpers_end_with_their_test.WatchdogStopsHelpers.test_a_machine_sleep_does_not_pass_the_deadline` (the one case added by the Sprint 22 clock fix)
- `tests.test_needs_setup.NeedsSetupNodeTest.test_the_row`
- `tests.test_serve_lifeline.ServeProcsTest.test_finds_and_stops_a_real_one`
- `tests.test_squads_page_data.EveryStateTest.test_api_and_cli_agree_on_every_state`
- `tests.test_folder_init_repo.SyncedFolderTest.test_orient_and_init_repo_warn_and_never_block`
- `tests.test_kb_setup.TestWherePmRuns.test_the_installed_app_is_named_by_its_link`

## Not run, and why

| Suite | Why |
| --- | --- |
| `board-core` | Covers cell is empty |
| `board-kb-s16` | Covers nothing this sprint changed |
| `board-pages` | Covers cell is empty |
| `board-pages-s10` | Covers cell is empty |
| `board-pages-s11` | Covers cell is empty |
| `board-pages-s12` | Covers cell is empty |
| `board-s10` | Covers cell is empty |
| `board-s11` | Covers cell is empty |
| `board-s12` | Covers cell is empty |
| `board-s13` | Covers cell is empty |
| `board-s14` | Covers cell is empty |
| `board-s18` | Covers cell is empty |
| `board-scroll-bottom` | Covers cell is empty |
| `board-themes-s15` | Covers nothing this sprint changed |
| `cli-s15` | Covers cell is empty |
| `cli-sprint10` | Covers cell is empty |
| `cli-sprint11` | Covers cell is empty |
| `cli-sprint12` | Covers cell is empty |
| `cli-sprint13` | Covers cell is empty |
| `cli-sprint14` | Covers cell is empty |
| `cli-sprint9` | Covers cell is empty |
| `guard-server-s18` | Covers cell is empty |
| `nudges-s18` | Covers cell is empty |
| `security-s11` | Covers cell is empty |
| `security-s12` | Covers cell is empty |
| `security-s13` | Covers cell is empty |
| `security-s14` | Covers cell is empty |
| `security-s15` | Covers cell is empty |
| `security-s18` | Covers cell is empty |
| `standalone-s15` | Covers cell is empty |

The carried-over tasks were `squad-types-example`, `grant-dogfood`,
`qa-sprint-20`, `qa-sprint-21`, `qa-helpers-end-with-their-test` and
`qa-recheck-squad-msg-real-run-write-up`. The single watchdog method
listed earlier belongs to the delivered clock fix's diff. The broader
helper suite remains carried over. Product-wide checks, a real Claude
trial and the browser sweep were also outside this pass.

## Changed paths with no matching suite

Paths are from the first-parent Git diff of each listed change. A landing diff can include a batched change also listed
under its own task. The task evidence above names the new checks and targeted existing tests
used to cover behavior outside the suite map. Generated reference and
changelog paths are covered by their repository guards.

| Task | Paths with no matching QA suite |
| --- | --- |
| `squad-types-core` | `README_AGENTS.md`, `changes/squad-type-on-squads.md`, `changes/squad-types-files.md`, `docs/squad-types.md`, `pmtool/qa.py`, `pmtool/squad_cli.py`, `pmtool/squad_runtime.py`, `pmtool/squad_type_use.py`, `pmtool/squad_types.py`, `pmtool/squad_types_cli.py`, `pmtool/squads.py`, `pmtool/templates/squads/build.md`, `pmtool/templates/squads/design.md`, `pmtool/templates/squads/qa.md`, `pmtool/templates/squads/research.md`, `pmtool/templates/squads/writing.md`, `pmtool/worker_runtime.py`, `reference/squad-commands.md`, `reference/squad-type-on-squads.md`, `reference/squad-types-files.md`, `tests/agent_text_world.py`, `tests/fixtures/batch_reads/api_squad_core.json`, `tests/fixtures/batch_reads/api_squads.json`, `tests/fixtures/batch_reads/api_squads_s2.json`, `tests/test_agent_text_quoted.py`, `tests/test_batch_reads.py`, `tests/test_squad_type_on_squads.py`, `tests/test_squad_types.py`, `tests/test_startup_imports.py` |
| `kb-setup-test-fails-from-installed-checkout` | `changes/kb-setup-test-fails-from-installed-checkout.md`, `tests/test_kb_setup.py` |
| `squad-type-checks` | `README_AGENTS.md`, `changes/squad-type-checks.md`, `docs/needs-you.md`, `docs/squad-types.md`, `pmtool/cli.py`, `pmtool/merge_train.py`, `pmtool/squad_checks.py`, `pmtool/squad_merge.py`, `pmtool/squad_runtime.py`, `pmtool/squad_type_use.py`, `pmtool/test_cli.py`, `reference/squad-type-checks.md`, `tests/test_squad_type_checks.py` |
| `squad-type-grants` | `README_AGENTS.md`, `changes/squad-type-grants.md`, `docs/squad-types.md`, `pmtool/prefs.py`, `pmtool/routes/prefs.py`, `pmtool/squad_cli.py`, `pmtool/squad_grants.py`, `pmtool/squad_grants_cli.py`, `pmtool/squad_runtime.py`, `pmtool/squad_type_use.py`, `pmtool/squad_types_cli.py`, `pmtool/static/squad-grants-feed.js`, `reference/json-api.md`, `reference/squad-commands.md`, `reference/squad-type-grants.md`, `tests/fixtures/batch_reads/api_squad_core.json`, `tests/fixtures/batch_reads/api_squads.json`, `tests/fixtures/batch_reads/api_squads_s2.json`, `tests/test_agent_text_quoted.py`, `tests/test_squad_type_grants.py`, `tests/test_squad_type_on_squads.py` |
| `folder-init-repo` | `README_AGENTS.md`, `changes/folder-init-repo.md`, `docs/plain-folders.md`, `pmtool/cli.py`, `pmtool/init_repo.py`, `pmtool/init_repo_cli.py`, `pmtool/no_repo.py`, `pmtool/test_cli.py`, `reference/folder-init-repo.md`, `skills/pm/SKILL.md`, `tests/test_agent_text_quoted.py`, `tests/test_cli.py`, `tests/test_folder_init_repo.py`, `tests/test_startup_imports.py`, `tests/test_status_all.py`, `tests/test_test_cmd.py` |
| `squads-page-type` | `README_AGENTS.md`, `changes/squads-page-type.md`, `docs/design/squads.md`, `docs/squad-types.md`, `pmtool/routes/squad_type_text.py`, `pmtool/static/css/878-squad-type.css`, `pmtool/static/squad-lead-actions.js`, `pmtool/static/squad-page-head.js`, `pmtool/static/squad-type-words.js`, `pmtool/static/squad-type.js`, `pmtool/static/squads.js`, `reference/squads-page-type.md`, `tests/squads_rows_seed.py`, `tests/test_squad_page_head.py`, `tests/test_squads_page_type.py` |
| `squad-types-skill` | `README_AGENTS.md`, `changes/squad-types-skill.md`, `docs/squad-types.md`, `reference/squad-types-skill.md`, `skills/pm/SKILL.md`, `tests/test_qa_targeted.py`, `tests/test_squad_type_on_squads.py`, `tests/test_squad_types_skill.py` |
| `type-check-allow-list-and-leftovers` | `changes/type-check-allow-list-and-leftovers.md`, `docs/squad-types.md`, `pmtool/merge_train.py`, `pmtool/squad_runtime.py`, `pmtool/squad_type_use.py`, `pmtool/test_cli.py`, `reference/type-check-allow-list-and-leftovers.md`, `tests/test_squad_type_checks.py`, `tests/test_type_check_leftovers.py` |
| `plain-folder-must-not-create-stray-project` | `README_AGENTS.md`, `changes/plain-folder-must-not-create-stray-project.md`, `changes/type-grants-worker-tools-and-board.md`, `docs/needs-you.md`, `docs/plain-folders.md`, `docs/squad-types.md`, `pmtool/cli.py`, `pmtool/init_repo.py`, `pmtool/milestone_cli.py`, `pmtool/needs_ask.py`, `pmtool/no_repo.py`, `pmtool/request_cli.py`, `pmtool/routes/needs_ask.py`, `pmtool/squad_archive.py`, `pmtool/squad_cli.py`, `pmtool/squad_setup.py`, `pmtool/squads_archive_cli.py`, `pmtool/static/css/831-needs-setup.css`, `pmtool/static/needs-rows.js`, `pmtool/static/needs-setup.js`, `pmtool/worker_runtime.py`, `reference/plain-folder-must-not-create-stray-project.md`, `reference/type-grants-worker-tools-and-board.md`, `tests/test_folder_init_repo.py`, `tests/test_needs_setup.py`, `tests/test_plain_folder_stray_project.py`, `tests/test_worker_type_grants.py` |
| `pm-start-up-costs-168-ms-cpu-per-call-tests-star` | `changes/pm-start-up-costs-168-ms-cpu-per-call-tests-star.md`, `pmtool/assistant.py`, `pmtool/cli.py`, `pmtool/comment_cli.py`, `pmtool/db.py`, `pmtool/gitlinks.py`, `pmtool/milestone_cli.py`, `pmtool/milestones.py`, `pmtool/models.py`, `pmtool/needs_ask.py`, `pmtool/needs_ask_cli.py`, `pmtool/needs_pm.py`, `pmtool/own_idents.py`, `pmtool/pm_gate.py`, `pmtool/prefs.py`, `pmtool/ref_fence.py`, `pmtool/request_cli.py`, `pmtool/request_waiting.py`, `pmtool/requests_store.py`, `pmtool/routing.py`, `pmtool/squad_reach.py`, `pmtool/squad_runtime.py`, `pmtool/task_templates.py`, `pmtool/transcripts.py`, `tests/test_startup_imports.py` |
| `test-insights-ask-runs-a-whole-fake-analyst-run` | `changes/test-insights-ask-runs-a-whole-fake-analyst-run.md`, `tests/test_insights_ask.py` |
| `test-real-home-guard-s-three-sweeps-start-636-au` | `changes/test-real-home-guard-s-three-sweeps-start-636-au.md`, `tests/test_real_home_guard.py` |
| `update-tests-still-slowest` | `changes/update-tests-still-slowest.md`, `tests/test_update.py` |
| `lead-controls-know-the-type` | `changes/lead-controls-know-the-type.md`, `docs/design/squads.md`, `pmtool/squad_actions.py`, `pmtool/static/squad-lead-actions.js`, `pmtool/static/squad-state.js`, `pmtool/static/squad-type.js`, `reference/lead-controls-know-the-type.md`, `tests/fixtures/batch_reads/api_squad_core.json`, `tests/fixtures/batch_reads/api_squads.json`, `tests/fixtures/batch_reads/api_squads_s2.json`, `tests/test_lead_controls_type.py`, `tests/test_squads_page_type.py` |
| `type-grants-worker-tools-and-board` | `changes/type-grants-worker-tools-and-board.md`, `docs/needs-you.md`, `docs/squad-types.md`, `pmtool/cli.py`, `pmtool/needs_ask.py`, `pmtool/routes/needs_ask.py`, `pmtool/squad_setup.py`, `pmtool/static/css/831-needs-setup.css`, `pmtool/static/needs-rows.js`, `pmtool/static/needs-setup.js`, `pmtool/worker_runtime.py`, `reference/type-grants-worker-tools-and-board.md`, `tests/test_needs_setup.py`, `tests/test_worker_type_grants.py` |
| `test-check-stops-cleanly-checkstops-fake-tests-d` | `changes/test-check-stops-cleanly-checkstops-fake-tests-d.md`, `scripts/proc_watch.py`, `tests/clock_jump.py`, `tests/test_check_stops_cleanly.py`, `tests/test_helpers_end_with_their_test.py` |
| `four-single-flakes` | `changes/four-single-flakes.md`, `tests/test_needs_setup.py`, `tests/test_serve_lifeline.py`, `tests/test_squads_page_data.py` |

## Paths covered by the selected suites

- **hosts-s14** `pmtool/hosts.py`.
- **kb-s16** `pmtool/kb.py`, `pmtool/kb_brief.py`, `pmtool/kb_cli.py`, `pmtool/kb_spike.py`.
- **roadmap-s18** `pmtool/roadmap.py`, `pmtool/roadmap_order.py`.

## Bugs to file

### P0 · A repository override leaves Start available for a lead that cannot launch

- Delivered task `lead-controls-know-the-type`.
- Steps. In a disposable Git project, add squad `press` with
  `pm squad add press --scope '*.txt' --type writing`. Copy the writing
  type to `.pm/templates/squads/writing.md` and change its description
  without accepting it. Run `pm --json squad show press` with that
  repository as its checkout. Open `/squads?project=demo` and fetch
  `GET /api/squad-types/writing` on a disposable board for the same project.
- Expected. The board reports the override or that its status is unknown,
  and does not offer an apparently available Start.
- Actual. The CLI reports a project type with `usable: false`. The board
  offers Start and shows the built-in file. The board text endpoint loads
  types without a repository, so the effective type and the disclosed
  type can disagree. This limitation is also documented in
  `docs/squad-types.md`.
- Evidence. `qa-sprint-22/workflow.log` and
  `qa-sprint-22/shots/repo-override-1440-light.png` under the scratchpad.

### P1 · Squads says “Nothing needs you” while a type waits for acceptance

- Delivered task `lead-controls-know-the-type`.
- Steps. Create a custom type under the temporary PM_HOME, assign it to
  squad `press` and leave that digest unaccepted. Open the Squads list.
  Then open `/squad/press` and look at its Needs you strip.
- Expected. The Squads summary identifies that `press` needs a terminal
  action from the user.
- Actual. The summary says “Nothing needs you. 3 squads: 3 not started.”
  The `press` card disables Start and asks the user to run
  `pm squad type accept programme`. The squad page's Needs you strip has
  the same action. The summary uses lead-state keys and does not count the
  separate type refusal.
- Evidence. `qa-sprint-22/shots/squads-1440-light.png` and
  `qa-sprint-22/shots/needs-you-1440-light.png` in the scratchpad.

### P2 · The KB regression suite still asserts the pre-report worker and lead instructions

- Related Sprint 22 task `pm-start-up-costs-168-ms-cpu-per-call-tests-star`
  selected the KB suite via its KB paths. The failing expectation comes
  from a later change, `d524d609`, which records worker knowledge from a
  fenced final report and task events.
- Steps. In a disposable environment run
  `python3 -m unittest tests.qa.test_kb_s16.TestBriefs.test_every_role_text_and_json`.
  The related methods in `TestBriefs`, `TestInjectionPoints` and
  `TestEndToEnd` are exercised by the Sprint 22 KB selection.
- Expected. The regression suite checks that the data fence remains intact
  and verifies the current instructions and recording outputs.
- Actual. It rejects “End your final message with this fenced knowledge
  base report.” as an invalid line after the data fence, expects the old
  lead heading “How to use it (you plan, review and decide rework”, and
  expects the old direct-write or outcome reminders. Seven test methods
  failed with 16 failure records including subtests. No product fence
  escape was demonstrated by these failures.
- Evidence. `qa-sprint-22/kb.log` in the scratchpad.

### P2 · The four-flake delivery provides a reproduction for only three cases

- Delivered task `four-single-flakes`.
- Steps. Run `git diff e2b47e58^1 e2b47e58 --stat` and read
  `git show e2b47e58:changes/four-single-flakes.md`. Compare the cases
  named there with the original task's title and visible detail.
- Expected. The deliverable names the four original failing test IDs and
  records each diagnosis or why it could not be made.
- Actual. The fragment and changed files cover the Node `opened` race,
  the fake server's readiness and a starting squad's TTL. The supplied
  detail repeats the `opened` symptom and does not identify the fourth.
  This is missing evidence, with no fourth regression demonstrated.
