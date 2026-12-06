# Sprint 25 QA

Base `154a65f724e8d827cf49166835de8f695184751b`, the local `main`
snapshot from which `pm/qa-sprint-25` started. `runs-show-runner` landed
through another branch. Its implementation commit `c5d8a8ae` is an ancestor
of this base.

The brief says 36 delivered tasks. It ends in the middle of the 23rd
entry, `hosts-codex-subagents-inherit-model`. The table covers those 23.
The first pass also identified related work from Git history. The second
pass below uses the 15 supplied done definitions and supersedes the
provisional verdicts for their overlaps.

Live Codex and Antigravity sprints are **not testable** under this
worker's instructions. No real host or model ran. The Claude Code
column in the host checklist identifies its evidence as prior use and
tests. A fresh baseline run by the PM is still unverified. The isolated
walk-throughs exercised the trial setup, fake executable launches, and
real Git worktrees in throwaway repositories on this machine.

## Delivered tasks

“Pass” covers the stated evidence. “Not testable” identifies an unrun
acceptance condition. A failure in a required condition takes precedence
over a passing subset.

| Task | Verdict | Steps and results |
| --- | --- | --- |
| `hosts-checklist` | **Not testable** | `Sprint25CLI.test_trial_project_prompt_and_home_status`: `host_trial.sh --host codex` built Textkit, installed the Codex skill in the trial HOME, chose the fake catalog's first model, emitted the same prompt it saved, and Textkit's tests exited 0. `README_AGENTS.md` links the checklist and documents both scripts. The checked-in Claude Code column identifies its basis as earlier tests and project use. Full project check is reserved for landing. |
| `hosts-trial-prompt-home-status-rule` | **Pass** | Generated prompt names only the Data folder and database as trial-local and says external `Install:` and `pm runs from:` paths are expected. Trial `pm home status` printed the trial DB and checkout root. The host checklist and the two named prompt-line product tests agree. |
| `hosts-codex-sandbox-git-readonly` | **Fail** | `Sprint25CLI.test_git_folder_orientation`: chmod 555 on a throwaway repo's `.git` gave one diagnostic and JSON `git_not_writable.path`. Restored its mode. The skill tells the PM to stop and report, including when creating a worktree fails. Official docs confirm the interactive and headless sandbox choices. The trial's printed Codex startup command omits the documented full-access flag. See Bugs to file. No live sandbox probe. |
| `hosts-trial-worker-launch-needs-terminal-optin` | **Pass** | In the isolated trial, `--allow-real-agent` with a Codex session marker exited 2 before creating the destination. `TrialRealAgentLaunchTest` also exercised no opt-in, self-set env refusal, simulated user terminal opt-in, and launch against a fake executable. Trial report setup wrote `allow_real_agent: false` without opt-in. |
| `mixed-routing-spec` | **Pass** | Read sections 2–8 and 10. It chooses model host aliases for native workers and registered runners for the others, gives explicit per-model fallback rules, addresses sandbox, preflight, caps, results and limits, and lists ten build tasks with dependencies. Section 10 records alternatives and the decisions against them. |
| `model-slots` | **Pass** | `TheLimit`: three shared slots and four sol slots, fifth sol refused, a fourth shared Opus run still allowed as specified, freeing a sol slot permits a new run. `TheLine`: two free sol slots and three ready tasks in status, one wait wake per situation. `TestStatementBudget` held. Independent Chrome test added a pool, entered 4 and removed it with keys at 390/1024/1440 in both themes. |
| `codex-runner-full-access` | **Pass** | Independent `worker launch --dry-run --json` and recorded fake exec argv had `--sandbox danger-full-access` and omitted `--model` when no id was registered. The preset printed `sandbox: none` and the full access sentence. `test_codex_sandbox` also pinned the id argument, workspace-write warning and malformed old model refusal before worktree/run. |
| `route-launch-plan` | **Pass** | Real `pm route --sprint --host` text and JSON gave different launch plans for the two simulated hosts, a label rule and an explicit model, and named the missing executable without running it. The explicit fallback selected the fallback's host model. `RouteLaunchBudget` passed the batch read bound. |
| `workers-ended-wake-pm` | **Pass** | `Sprint25CLI.test_wait_wakes_once_and_failure_quotes_runner`: an existing wait with `--interval 0.2` woke less than two seconds after the fake runner's exit file, with one `needs_pm.workers_ended` item and a closed failed run. The next zero-time wait timed out. After successful handoff the task merged to Done. |
| `codex-runner-preflight` | **Pass** | Login refusal left no `pm/*` branch or run. A separate failing fake quoted its own error in the saved verdict. `TimeLimitTest.test_a_run_past_its_deadline_fails_with_time_limit` passed with an actual fake process and a shortened deadline. |
| `runs-show-runner` | **Pass** | CLI read `(subagent, codex)` for a host-started run and `(codex, null)` for the launched run. The Chrome sheet showed `gpt-6.2-sol (codex)`, `routed to opus` and plain `opus` for an old run across the viewport/theme matrix. |
| `card-route-chip` | **Pass** | Independent Chrome seed: explicit and rule-routed tasks showed Codex, the ordinary task had no chip, and the missing runner had the failed style. At 1024 px, the model and runner shared the same vertical coordinate in both themes. The total chip height was 26 px, so checking height alone gave a false indication of wrapping. |
| `codex-model-discover` | **Pass** | Fake catalog was listed then registered. Simulated worker registration was refused, the bundled-fallback sentence appeared when refresh failed, re-registering preserved the row, and the fake run's exit 0 verified the discovered model. Real trial generation from a fake catalog used its slug for task 3. `test_codex_models` also covered collisions and a missing command. |
| `skill-mixed-routing` | **Not testable** | Read the skill's three `launch.how` paths, the no-silent-fallback rule and `workers_ended` instructions. No `fallback_model` step. Neutral wording and reference checks passed. A fresh agent's answer to the scenario requires a live agent run. |
| `task-moves-to-review-when-worker-ends` | **Pass** | Launched the fake Codex runner. With no board or PM refresh, polled the disposable SQLite DB until the row became `review` / `pm`. The task had “worker ended (exit 0, 1 commit): ready for review”; `pm merge --no-push` made it Done and landed the expected file. A separate nonzero exit closed as failed and stayed In progress. Exit 0 with no new commit also stayed In progress and gave the no-commit note. |
| `needs-sent-answers-collapse` | **Pass** | Real Tab and Enter reached the focus-visible “Hide answers” button, changed it to “Show 2 answers” and set `aria-expanded=false`. The list was hidden and remained hidden after Chrome reload. Clicking the toggle restored both Undo buttons. Screenshots cover all six width and theme combinations. |
| `settings-hide-projects` | **Pass** | Through Settings > Projects, switched “Show blog on the board” off in a two-project database. The picker dropped blog and fell back to its only visible project. Reload kept the blog card absent. `pm -p blog task list` still showed the task. Restored blog from Settings and selected All projects, where the task returned. Product store/CLI/API checks passed as well. |
| `kb-records-itself` | **Pass** | Read the knowledge docs, skill and worker brief sections. The independent fake runner printed a knowledge report about the seeded `setup` entry. The wrapper recorded one attempt and a tested merge recorded one outcome without any `pm kb` command. Named tests covered a no-report finish, malformed/unknown entries, repeat writes, unreviewed entries, test failure, rework/abandonment and preserving manually observed outcomes. |
| `subagents-count-as-the-pm` | **Not testable** | Fixture-based host-marker gate, `kb import --author`, spike author and `hooks remove` cases passed. Runtime verification of which markers actual host sub-agents inherit requires launching them. |
| `codex-transcripts-and-host-on-events` | **Not testable** | Detached from real Codex data: copied a rollout fixture into temp HOME and attached by child thread. `pm log --json` recorded `host_session=codex:qa-pm` and a `role_refused` event after a second claim exited 1. Trial project DB guard tests passed using throwaway paths. Antigravity trial behavior was excluded. |
| `gate-holds-under-python-m` | **Pass** | With host enforcement enabled, a simulated worker got exit 2 running `python3 -m pmtool.cli` for merge, sprint start and recover. The user still started the sprint. The gate matrix and alternate entry points also passed. |
| `hosts-codex-transcripts-no-cost` | **Pass** | Temp Codex rollout fixture gave 20,000 input tokens, 15,000 cached and 1,000 output. CLI said “cost not known” before setting the fixture model's registry price and “cost $0.0275” afterwards. The trial report's step 11 describes the token-only case. |
| `hosts-codex-subagents-inherit-model` | **Not testable** | The rest of the done definition was cut off. Attachment populated `model_used` from the fixture, and the targeted Codex record tests passed for inherit and explicit alias. A real sub-agent's actual model was outside this run. |

The Codex CLI reference lists the sandbox flag both globally and for
`exec`. Non-interactive mode defaults to read-only. The agent approvals
reference says the default workspace-write policy protects both `.git`
and a worktree's resolved Git directory. [Codex CLI reference](https://learn.chatgpt.com/docs/developer-commands?surface=cli) · [Non-interactive mode](https://learn.chatgpt.com/docs/non-interactive-mode) · [Agent approvals and protected paths](https://learn.chatgpt.com/docs/agent-approvals-security#protected-paths-in-writable-roots)

## First-pass evidence from Git history

| Task or commit | Verdict | Evidence |
| --- | --- | --- |
| `hosts-trial-report-overclaims-review` | **Pass** | Actual report CLI did not mark review as working for the empty trial. Supplementary `ReviewStepRuleTest` distinguishes verdict-only hand review from a later PM review or merge per task. |
| `hosts-trial-report-other-steps-evidence` | **Fail** | An empty trial did not overclaim. A trial with a fresh `serve.json` that omitted `db` and a served-request line in `serve.log` did earn “works” for step 5. Its database could not be verified. The supplementary sub-agent, worker, archive and merge evidence cases passed. |
| `trial-prompt-follows-launch-plan` | **Pass** | Generated Codex prompt says to call `route --sprint --json` and obey `launch.how`. Fake Codex with no Claude selected the discovered Codex choice and no expected CLI launch in step 9. |
| `run-start-follows-launch-plan` | **Pass** | `RunStartLaunchPlan` passed launch/none refusal, explicit choice and host fallback checks. The independent route and Codex-run tests verified the public entry points. |
| `slots-check-atomic` | **Pass** | `test_slots_check_atomic` passed races involving two launches, two run starts, a pending reservation, shared pools and a spawn failure releasing its slot. |
| `idle-slots-show-every-pool` | **Not testable in full** | `TwoIdlePools` passed status, wait and hold with both pools and one action sentence. The separate browser advice banner matrix was outside the independent Chrome pass. |
| `model-form-codex-preset` | **Not testable in full** | Fake-executable API and local form wiring checks passed. Chrome form tests at 1440 light and 390 dark passed. Live catalog and network-device behavior were outside this evidence. |
| `display-hide-runs-keeps-route-chip` | **Pass** | Changed Run badges via Display at 1024 px in both themes. The running badge disappeared, the route chip stayed and the card height was unchanged. |
| `needs-show-all-last-row-cut-off` | **Fail (test assertion)** | At 390 px with the second-to-last form open, the last row ended at 844.078125 CSS px with a viewport ending at 844. The strict test failed twice, in both themes. A direct Chrome check hit-tested the last choice and captured it fully visible. See Bugs to file. |
| `hidden-project-activity-wording` | **Not testable in full** | Project hiding and restoring passed in Chrome. The Activity wording Chrome case passed. The terminal picker was not exercised. |

## Checklist and evidence

| Section | Verdict | Evidence |
| --- | --- | --- |
| 1. Delivered tasks | **Pass for coverage** | The first pass recorded the 23 entries it received, including one truncated definition. The second pass gives a verdict on each of the 15 entries in its follow-up brief. |
| 2. Project tests | **Not run** | The worker brief reserves the full project check for landing. |
| 3. Use the product | **Pass** | Public CLI invocations in throwaway Git repos and actual Chrome clicks and keys on the local test board. |
| 4. Regression | **Targeted** | Two new QA modules and named related tests. The prior QA suites, their load test and the full suite were outside this run. |
| 5. Bugs | **Reported below** | The QA worker has no task-store write access. |
| 6. Report | **Pass** | This report and its independent tests. |
| 7. Board and CLI | **Targeted** | Card route and runs sheet, Settings slots and visibility, receipts, CLI success and failure cases. No unrelated drag, authentication or LAN sweep. |
| 8–10. Earlier sprints | **Not run** | This is a targeted Sprint 25 run. |
| 11. Since Sprint 19 | **Targeted** | Each test command used temp storage and bounded processes. Masking frozen, with the existing contract test run once. |

Chrome used `scripts/board_shots.py` through the QA CDP harness with a
mock keychain, reduced motion and an allocated loopback port. Fresh
browser profiles isolated the journeys. Inspected all 32 screenshots
in the matrix below using the six contact sheets. The screenshots and logs are in
the `qa-sprint-25` scratchpad. In `shots/`, the matrix pairs width
`390`, `1024` or `1440` with theme `light` or `dark`.

| Surface | Screenshot names |
| --- | --- |
| Explicit and rule-routed cards | `route-<width>-<theme>.png` |
| Runs sheet | `runs-<width>-<theme>.png` |
| Needs you receipts | `receipts-folded-<width>-<theme>.png`, `receipts-open-<width>-<theme>.png` |
| Model slot settings | `slots-<width>-<theme>.png` |
| Hidden/visible project | `projects-hidden-1024-light.png`, `projects-restored-1024-light.png` |

The standing checklist already exists. Its full-suite and every-module
instructions predate targeted sprint QA. This run followed the newer
worker brief and left the shared checklist untouched.

### Commands and results

All commands were run after sourcing the worker's temp environment from
the common brief. For the lists below, the command prefix is
`python3 scripts/run_tests.py --jobs 1` unless stated otherwise.

- `--qa qa.test_cli_sprint25`: 12 tests, exit 0, two expected failures.
- `PM_BROWSER_TESTS=1 QA_SHOTS_DIR=<scratch>/shots python3 scripts/run_tests.py --qa --jobs 1 qa.test_board_sprint25`: 5 tests, exit 0.
- Required guards, 238 tests, exit 0, including the single masking contract run:
  `test_agent_guard test_ps_callers test_readme test_reference_merge test_board_core_split test_parallel_features test_server_static test_board_phone test_stylesheet_numbers test_release test_agent_text_quoted test_sprint_names_in_messages test_cli_index test_routes test_masking_contract`.
- Supplemental acceptance checks, 119 passing tests and one loader error from a misnamed budget class:
  `test_host_trial_real_agent.TrialRealAgentLaunchTest test_host_trial.HostTrialScriptTest.test_home_status_rule_stops_only_on_the_data test_host_trial.HostTrialScriptTest.test_checklist_states_the_same_rule test_host_trial.ReviewStepRuleTest test_host_trial_evidence test_host_neutral_wording test_batch_reads test_route_launch.RouteLaunchBatchReads test_status_line_fence test_model_slots.TheLine test_model_slots.TheLimit test_slots_check_atomic test_idle_slots_pools.TwoIdlePools test_kb_run_records test_codex_preflight.TimeLimitTest.test_a_run_past_its_deadline_fails_with_time_limit test_subagent_marker.SubagentMarkerAuthors test_subagent_marker.HooksRemoveIsTheUsers test_gate_entry_points`.
- Corrected budget selector and additional checks, 59 tests, exit 0:
  `test_route_launch.RouteLaunchBudget test_route_launch.RunStartLaunchPlan test_codex_sandbox test_codex_models test_run_model_used.CodexRunRecordTest test_run_model_used.TrialReportRanOnTest test_subagent_marker.SubagentMarkerTable test_trial_guard`.
- Additional route-map, marker, project and model-form checks, 40 tests, exit 0:
  `test_host_trial.HostTrialScriptTest.test_codex_without_claude_expects_no_worker_launch test_subagent_marker.SubagentMarkerGate test_status_line_fence test_card_route.CardRouteMap test_card_route.CardRouteBudget test_card_route.CardRouteStatic test_settings_hide_projects.TestHiddenFlagStore test_settings_hide_projects.TestProjectSetHidden test_settings_hide_projects.TestHiddenApi test_settings_hide_projects.TestHiddenModules test_model_form_codex.TestCodexDiscoverRoute test_model_form_codex.TestCodexTestRoute test_model_form_codex.TestCodexFormStatic`.
- Chrome product checks with `PM_BROWSER_TESTS=1` and `PM_SHOTS_DIR=<scratch>/shots`:
  `test_needs_sent_answers_collapse test_needs_show_all_last_row test_settings_hide_projects.TestHideProjectInChrome test_card_route.CardRouteInChrome.test_follows_the_sheet_model_with_one_request_and_focus_kept`.
  10 test methods, exit 1 from two form-open subtests in one method.
  All other methods passed, including sending and undoing an answer while
  receipts were collapsed, Activity wording and preserving focus after a
  Model change. A separate two-method run of `test_needs_show_all_last_row`
  reproduced both failures. A direct Chrome replay of those two cases
  gave two successful final-choice hit tests (exit 0).
- `PM_BROWSER_TESTS=1 PM_SHOTS_DIR=<scratch>/shots python3 scripts/run_tests.py --jobs 1 test_model_form_codex.TestCodexPresetInChrome.test_1440_light test_model_form_codex.TestCodexPresetInChrome.test_390_dark`: 2 tests, exit 0.
- Post-edit file guards `test_readme test_release.RealTreeTest.test_version_only_where_the_script_bumps_it`: 17 tests, exit 0.
- `python3 scripts/changelog.py check`, `python3 scripts/reference.py --check` and `python3 scripts/contrast_check.py`: exit 0. Contrast covered 24,200 pairs across 22 themes.

## Delivered tasks, second pass

Tested the product code in local main snapshot
`154a65f724e8d827cf49166835de8f695184751b`, already in this worktree.
The follow-up brief gives 15 done definitions. Antigravity and live
agents were excluded. Codex and Claude Code host markers and executables
were simulated. Board journeys used actual Chrome with the
`scripts/board_shots.py` CDP client, a mock keychain and a disposable
loopback board.

| Task | Verdict | Steps and results |
| --- | --- | --- |
| `hosts-trial-codex-model-id-rejected` | **Fail** | With the fake catalog present, ordinary trial setup chose its first slug and the task's dry run passed `--model qa-s25-sol`. An explicit `--cli-model qa-explicit` passed precisely that id. A preset registered with no model id omitted the flag. No hard-coded rejected id was found. The checklist describes discovery and the launch argv; the flag for choosing a specific id is in the script help. |
| `hosts-trial-report-overclaims-review` | **Pass** | In the report CLI fixture two closed runs with verdicts but no review said “works with limits: reviewed outside pm”. One PM review still left a limit. Adding a PM merge check for the second task produced “works”. A reply after both runs closed retained “no worker was running then”. |
| `worker-launch-failure-says-why` | **Fail** | Four failing launches used a fake Codex `error`, a fake Codex `turn.failed`, a fake Claude stream result and a fake plain command. `pm worker ps`, the run's verdict and the Chrome Runs table all showed the last error, quoted on one line and rendered as text. The separate `note` kept the launch label. |
| `hosts-trial-report-other-steps-evidence` | **Fail** | Invented data mirrored the saved first trial's two sub-agent runs and one unlaunched task. The report limited credit for missing branch commits, missing launch opt-in and merges that were only in notes. Parent records and populated archives earned credit. A request on the correct board earned credit. A wrong database was rejected. Missing database metadata still earned credit (first-pass evidence). An emptied archive with an existing positive item count also earned “works”. No second-pass change to the step 11 or 14 rules. |
| `run-start-follows-launch-plan` | **Pass** | Simulated Claude Code with a present Codex executable got the route's `worker_launch` command in the refusal. With the executable missing it got the route's reason. Neither recorded a run. `--model opus` and `--as-subagent` started and kept their supplied notes. A plain terminal started the routed model. The skill's command row documents all paths in one sentence. |
| `trial-prompt-follows-launch-plan` | **Pass** | With both fakes on PATH, generated prompts told each host to follow `route --sprint --json` and report `none` with its reason. Claude Code expected task 3 on the Codex runner. Codex expected task 3 on the discovered sub-agent model and task 1 on Opus through Claude. The report used the per-host `step9` entry, including the null case. Both prompts retained the home-status sentence and real-agent opt-in rule. |
| `idle-slots-show-every-pool` | **Pass** | `pm pm hold` listed shared and named ready tasks in pool order. Status printed the start-a-worker sentence once. Removing the model cap restored the legacy one-line format in the CLI and board. In Chrome, shared preceded the named pool and both rows fit at 390 and 1440 px, light and dark. |
| `slots-check-atomic` | **Pass** | A two-thread barrier released a real CLI run start and fake worker launch for one slot. One recorded a run. The other exited 2 with the pool limit and no run. Removing per-model slots allowed further shared runs under the shared cap. |
| `model-form-codex-preset` | **Pass** | Keyboard-only actions at 390 and 1440 px in both themes selected “Codex (the codex program)”, showed the full-access sentence before saving, and found the fake catalog's model. The catalog entry appeared in the registry only after confirmation. A saved blank model id stayed blank. Test invoked the version and login checks and reported “Codex uses its default”. The CLI refused simulated worker registration. The browser route treats its authenticated local user as the user and refuses network devices or requests without a write token. |
| `rework-means-a-failed-or-abandoned-run-and-a-ver` | **Pass** | Two `ok` runs were excluded from `pm stats --sprint` rework. A failed run followed by success and an abandoned run followed by success counted. `pm run finish --replace-verdict --verdict` replaced only the latest closed verdict and emitted `run_verdict`. The `sent_back` finding cited the failure and omitted the corrected success verdict. |
| `readme-gifs` | **Not testable in full** | All three README GIFs existed at the requested locations, decoded to distinct frames with FFmpeg and carried the infinite-loop extension. The single retake command is `python3 scripts/board_gifs.py`; the fragment introduced by the delivery is in the released changelog. The required full `scripts/check.sh` was reserved for landing. |
| `pm-update-gate-outside-a-project` | **Fail** | With a non-PM Codex session and a plain folder, `pm update` exited 2 from the install-wide PM gate. Worker, lead and sub-agent remained refused. The product tests intentionally expect this refusal, contrary to the supplied done definition. |
| `needs-show-all-last-row-cut-off` | **Pass** | At 390 and 1024 px, light and dark, activated Show all with the keyboard, opened the second-to-last form, and scrolled to the bottom. The final row fit the visible strip within one CSS pixel and every choice passed a center hit test. The exact-coordinate product assertion still failed at 390 px by 0.078125 CSS px in both themes, as the first pass reported. |
| `display-hide-runs-keeps-route-chip` | **Pass** | At 390, 1024 and 1440 px in both themes, Display > Run badges hid the running badge. Explicit and failed-style chips remained, the default-routed card stayed without a chip, and card heights were unchanged. The rule is in `230-display.css`. |
| `the-check-reports-sleeps-and-outside-cpu-use-wit` | **Pass** | A one-test `scripts/run_tests.py --retry-failed 1` probe failed, advanced the clock by 42 s and then passed. Its FLAKY line was immediately followed by the sleep duration and the fake outside renderer's 20.1% CPU. An isolated `pm merge --no-push` ran that same check and saved both in `data.tests.machine`. The targeted timeout tests check reporting before teardown. |

### Second-pass commands and evidence

Commands below used the common brief's temp environment. Named
`scripts/run_tests.py` groups used `--jobs 1`. Full project checks and
the previous QA suites were reserved for landing. Masking was frozen
and only its existing contract ran.

- `python3 scripts/run_tests.py --qa --jobs 1 -v qa.test_cli_sprint25`:
  23 tests, exit 0, with five expected failures including the two
  carried over from the first pass. An earlier 20-test worker run
  also exited 0 before the three report tests were added.
- `python3 scripts/run_tests.py --qa --jobs 1 qa.test_delivery_sprint25`:
  2 tests, exit 0. A real FFmpeg decode and sampled frames confirmed
  request submission through Done, a sent Needs you answer, and a
  planned Roadmap sprint changing order.
- Required guards, 238 tests, exit 0, with the single masking contract:
  `test_agent_guard test_ps_callers test_readme test_reference_merge
  test_board_core_split test_parallel_features test_server_static
  test_board_phone test_stylesheet_numbers test_release
  test_agent_text_quoted test_sprint_names_in_messages test_cli_index
  test_routes test_masking_contract`.
- Related checks, 59 tests, exit 0:
  `test_qa test_qa_targeted test_check_machine
  test_merge_flaky.SingleMergeTest.test_merge_keeps_diagnostics_even_before_the_output_tail
  test_model_form_codex.TestCodexDiscoverRoute.test_registers_only_the_confirmed_new_ones
  test_model_form_codex.TestCodexDiscoverRoute.test_the_agent_guard_refuses_a_codex_found_from_a_temp_home
  test_model_form_codex.TestCodexTestRoute test_model_form_codex.TestCodexFormStatic
  test_demo_story.BoardShotsFlags.test_readme_demos_exist_and_loop test_readme_roadmap_shot`.
- Additional checks, 13 tests, exit 0:
  `test_model_form_codex.TestCodexDiscoverRoute.test_bad_bodies_and_the_token
  test_model_form_codex.TestCodexStaysOnThisComputer.test_a_device_on_the_network_is_refused_each_one
  test_idle_slots_pools.TwoIdlePools test_slots_check_atomic`.
- Three deliberate strict failures, exit 1, with expected-failure
  markers disabled in memory for
  `test_trial_default_omits_model_from_codex_exec`,
  `test_non_pm_host_passes_update_gate_outside_project` and
  `test_trial_report_requires_archive_content_when_item_count_is_positive`.
  See `strict.log`. Standalone fake-runner probes for the final run
  note and actual `exec` argv exited 0. See `worker-note.log` and
  `trial-argv.log`.
- `python3 scripts/changelog.py check` (repeated after adding the
  fragment), `python3 scripts/reference.py --check` and
  `python3 scripts/contrast_check.py` all exited 0. Contrast covered
  24,200 pairs across 22 themes.

- `PM_BROWSER_TESTS=1 QA_SHOTS_DIR=<scratch>/shots python3 scripts/run_tests.py --qa --jobs 1 -v qa.test_board_sprint25`:
  10 tests, seven passed and three had fixture setup or selector errors
  (exit 1). The earlier 9-test run also exited 1 on fixture errors.
  After correcting the fixtures,
  `PM_BROWSER_TESTS=1 QA_SHOTS_DIR=<scratch>/shots python3 -m unittest -v
  tests.qa.test_board_sprint25.Sprint25Board.test_codex_model_form_by_keyboard
  tests.qa.test_board_sprint25.Sprint25Board.test_show_all_exposes_the_last_question_and_choices
  tests.qa.test_board_sprint25.Sprint25WorkerFailureBoard` ran the three
  affected tests, all passed, exit 0.
- `PM_BROWSER_TESTS=1 PM_SHOTS_DIR=<scratch>/product-shots python3 scripts/run_tests.py --jobs 1 -v
  test_needs_show_all_last_row test_display_hide_runs`: three methods,
  exit 1. On the first run the output directory was missing. After
  creating it and rerunning, the Display matrix and Needs you End test
  passed. The form-open method retained the two known subpixel assertions
  at 390 px.
- Pre-fix Display replay in Chrome at 1024 px light: loaded the
  `b4fc267c^1` version of `230-display.css` into its existing sheet via
  CSSOM. Toggling Run badges hid the route chip, which would fail the
  visibility assertion. The replay exited 0 after confirming the
  counterexample and saved `display-before-fix-1024-light.png`.
  An initial inline-style replay did not apply the old stylesheet.
  See `display-before-retry.log`.

The scratchpad folder `qa-sprint-25-rest` retains the logs and screenshots
under `shots/`. Width and theme are in each filename, and the worker
screenshots are named for the fake runner cases.

| Surface | Screenshot names |
| --- | --- |
| Display > Run badges | `display-hidden-<width>-<theme>.png` |
| Idle worker pools | `idle-pools-<width>-<theme>.png` |
| Settings > Models | `codex-{form,found,tested}-<width>-<theme>.png` |
| Needs you, last row | `needs-last-<width>-<theme>.png` |
| Failed worker runs | `worker-<case>.png` |

The slowest guard batch took 632 seconds with one job. A process snapshot
during testing showed `fseventsd`, Brave and XProtect among the busiest
outside processes, alongside other workers' test runs. No machine sleep
was reported outside the simulated check.

## Bugs to file

### P0 · The host trial prints a Codex start command without the required sandbox flag

- Delivered task: `hosts-codex-sandbox-git-readonly`.
- Steps: with a temp HOME and fake Codex executable on PATH, run
  `bash scripts/host_trial.sh --host codex --dir <temp>/trial --dry-run`.
  Compare the “Start it:” command to **Before the trial**, step 3 in
  `docs/hosts-checklist.md`. The QA regression is
  `Sprint25CLI.test_printed_codex_start_matches_checklist`.
- Expected: the printed command makes `.git` writable as the checklist
  prescribes, using `codex -s danger-full-access`.
- Actual: the printed command ends with bare `codex`, leaving the result
  to the host's configured default. The same start text is printed after
  trial creation.


### P2 · Needs you clipping test fails on a fraction of a pixel

- Delivered task: `needs-show-all-last-row-cut-off`.
- Steps: run `PM_BROWSER_TESTS=1 python3 scripts/run_tests.py --jobs 1
  test_needs_show_all_last_row` in a temp environment. In Chrome at
  390 × 844 px, choose Show all, open the second-to-last question and
  scroll the final row to the bottom. Repeat in both themes.
- Expected: the last question and its buttons are visible and operable,
  and the browser test passes in both themes.
- Actual: the strict assertion compares a row edge of `844.078125` to a
  viewport edge of `844` and fails. The final “Other” button remained
  fully visible and hit-tested at its center in both themes in a separate
  Chrome replay. Evidence in `needs-retry.log`, `needs-geometry.log` and
  `shots/needs-subpixel-390-{light,dark}.png`.

### P0 · Host trial report marks a board working without evidence of its database

- Delivered task: `hosts-trial-report-other-steps-evidence`.
- Steps: create an isolated trial with `host_trial.sh --host codex`.
  Write `pmhome/serve.json` with the trial port and creation timestamp
  while omitting `db`. Write one `GET / HTTP/1.1` line to
  `pmhome/serve.log`. Run `python3 scripts/host_trial_report.py --trial
  <trial> --host codex --json`. The fixture is replayed by
  `Sprint25CLI.test_host_report_needs_the_board_database_path`.
- Expected: step 5 reports that the database could not be verified.
- Actual: step 5 says “works: the trial's board was recorded on port
  8790, serve.log records a served request”. It treats a missing database
  path as sufficient. See `findings.log`.

### P0 · Default Codex host trial passes a discovered model instead of using the CLI default

- Delivered task: `hosts-trial-codex-model-id-rejected`.
- Steps: run `Sprint25CLI.test_trial_default_omits_model_from_codex_exec`
  without its expected-failure marker. With a fake Codex catalog whose
  first slug is `qa-s25-sol`, generate a Claude Code trial with no
  `--cli-model`. File task 3 using `trial.json`'s model name and run
  `<trial>/bin/pm --json worker launch probe --brief <brief> --dry-run`.
- Expected: the default Codex worker argv has no `--model` and the host
  checklist explains how to name a specific model when desired.
- Actual: the trial registers and routes its first discovered slug, so
  the worker passes `--model qa-s25-sol`. The explicit override works
  via `--cli-model ID`, which is documented in the script help. The
  checklist describes discovery without naming that flag. See `strict.log`.

### P0 · Host trial report credits an empty archive with a positive recorded item count

- Delivered task: `hosts-trial-report-other-steps-evidence`.
- Steps: replay `Sprint25CLI.test_trial_report_requires_archive_content_when_item_count_is_positive`
  without its expected-failure marker. Seed two finished runs with
  `run_transcript` events, each with a path and `items: 1`. Empty the
  second archive and run `python3 scripts/host_trial_report.py --trial
  <trial> --host codex --json`.
- Expected: step 10 reports a limit identifying the empty archive.
- Actual: “works: 2 of 2 runs, each archived by pm with its items”.
  The file existence and recorded count are enough to earn credit.
  See `strict.log`.

### P0 · A non-PM host is refused when running pm update outside a project

- Delivered task: `pm-update-gate-outside-a-project`.
- Steps: run `Sprint25CLI.test_non_pm_host_passes_update_gate_outside_project`
  without its expected-failure marker. With an uninstalled temp home,
  `PM_HOSTS=1`, an unclaimed `CODEX_THREAD_ID=qa-s25-observer` and a
  plain working directory outside any project, run `pm update`.
- Expected: pass the PM gate and reach update's own no-install
  diagnostic in the fixture. Workers, leads and sub-agents stay refused.
- Actual: exit 2 with “pm finds no project here to check the role in:
  this session is the PM of no project on this computer”. Commit
  `765d936e` deliberately implements that gate. This is a mismatch with
  the supplied acceptance condition. See `strict.log`.

### P0 · A failed worker's run note keeps the launch label and omits the error

- Delivered task: `worker-launch-failure-says-why`.
- Steps: in the Sprint 25 isolated fixture, register the fake Codex
  runner, add a task and run `pm worker launch failure-note --brief
  <brief> --model qa-s25-sol` with `S25_MODE=error`. Wait for the
  fake process to exit, then run `pm --json run list failure-note`.
- Expected: the run record's `note` includes the quoted one-line runner
  error, as specified in the supplied done definition.
- Actual: `note` is still `pm worker launch (codex)`. The separate
  `verdict` is `pm worker: exited with an error (exit 1): "QA Sprint 25
  runner refused this model"`. See `worker-note.log`. The host
  checklist describes the implemented split between the launch note and
  the verdict.
