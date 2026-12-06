# QA Sprint 20: archive squads and keep their history

**Base:** local `main` at `154a65f724e8d827cf49166835de8f695184751b`.
The QA worktree started at this same commit. The merge hashes in the
sprint brief include pre-landing hashes. For example, the two archive
deliveries on first-parent main are `a2967428` and `8d21ea8c`.
Run 2 recovered tests and logs from run 1, then retested the new modules
and selected regressions with a fresh temporary home.

**Final coverage:** 84 of 84 delivered tasks have a verdict. The first table
records the first pass. The second pass below covers the other 18 on
main at `4c4d7f50`.

**First-pass coverage:** the saved brief names 23 of the stated 84 deliveries and
ends during `theory-prior-work`. The available scratchpad contains
61 task snapshots labelled Sprint 20, 18 of which overlap with the
brief. That gives 66 distinct named rows below. A snapshot establishes
sprint membership. A first-parent merge, the brief, or specific evidence
in the row establishes what could be checked. The full closed-sprint
roster and the current KB were unavailable under the real-store exclusion.
The current brief builder reproduces the truncation with a synthetic
84-task sprint. I could not account for the other 18 rows or establish that every snapshot
was in the final delivered set. Parent snapshots also name subtasks
without a separate delivery record. Their checks are covered where
evidence exists under the parent.

**Result terms:** *Pass* is an observed check with the evidence stated.
*Fail* is a reproduced failure or a missing required artifact.
*Not testable* records the particular missing evidence, unrun scenario,
or prohibited environment. The full project command is left to landing
for all rows.

## First-pass summary

| Pass for stated evidence | Fail | Not testable in full | Frozen | Named rows |
| --- | --- | --- | --- | --- |
| 34 | 7 | 22 | 3 | 66 |

The main archive-and-restore path passed. The failed rows include known
limits from historical evidence, a stale regression assertion, an
incomplete long-sprint brief, and the two performance thresholds.

## First-pass checklist

| Section | Result | Evidence |
| --- | --- | --- |
| Delivered tasks | Not testable in full | Verified on main. The brief and scratchpad identify 66 of the stated 84. |
| Project test command | Not run this pass (targeted run) | The worker brief reserves `scripts/check.sh` for landing. Named runs and whole-tree guards are listed below. |
| Browser | Pass for the named scenarios | Headless Chrome/CDP through `board_shots.py`. Roadmap and Updates at 390, 1024 and 1440 px in light and dark. Squads archive, Undo, warning, toggle, restore and history exercised with the existing Chrome and prior-sprint QA classes. |
| CLI and API | Pass for archive | Real `pm` and a local board on a free port. Checked plain-text lists, JSON errors, and task and message history. |
| Accessibility | Pass for the named controls | Roadmap arrow keys, Home and End, label and overflow. Squads archive keyboard and poll, plus the contrast guard. Full board focus and accessibility tree sweep left unchecked. |
| Regression | Targeted run with one failure | Sprint 19 empty-KB wording failed on current main. See Bugs to file. Full old QA regression, under-load suite and complete browser sweep were left out. |
| Secrets | Not tested (frozen) | Existing `test_masking_contract` ran once in run 1, 42 tests passed. |
| Real home and real agents | Not testable | Used a temporary HOME, PM_HOME, PM_DB, file secrets, and disabled automatic Insights. No live migration, live board, or agent session was used. |
| Bugs and report | Pass for this worktree | Reproduction details below. The PM handles task and KB writes. |

The standing [checklist](checklist.md) exists. Its full project command
and all-QA regression instructions should point to the current targeted
policy and the full release pass. The suite table is also a starter with
unmapped modules. This pass leaves both shared files alone.

## Delivered task results

| Task | Verdict | Evidence or remaining check |
| --- | --- | --- |
| `squad-archive-core` | Pass | `qa.test_cli_s20.Sprint20ArchiveAcrossClients` archived a done squad in the CLI, checked list/ps/status and API defaults plus opt-ins, kept direct task, run and thread reads, refused a write with exit 2 and the restore command, and restored via the board API. `qa.test_cli_s19.SquadArchive` also exercised guard and archived-squad removals. Current docs describe the same commands and routes. |
| `squads-page-design` | Not testable in full | Read [the design](../design/squads.md) and verified its interactive mock and light/dark screenshots exist. Main contains the design landing. The PM's actual review record was unavailable. |
| `squads-page-actions` | Pass | Fake-lead route tests in `test_squad_actions` exercised start, stop, resume, refusals and races. Board evidence for Start/Stop/Resume and double click is in the sweep log. |
| `squad-types-spike` | Not testable in full | [The spike](../spikes/squad-types.md) starts with Decision, inventories file/function assumptions, then covers five types, custom types, non-code delivery, and follow-ups with done definitions. Exhaustiveness of the inventory and the full check remain unverified. |
| `qa-bug-squad-msg-real-run-not-written-up` | Fail in part | Searched `docs/` on both `main` and `squad/qa`. [The write-up](sprint-19/squad-msg-real-run.md) exists on both and documents the running lead changing course and stopped-lead messages #20/#21. It explicitly records that stopped-lead change of course was never tried, cost is unknown, and no live lead question was seen. The supplied evidence requirement is incomplete. |
| `squad-archive-board` | Pass | Chrome `test_squad_archive_board` exercised archive and Undo, warnings and Cancel, toggle persistence, restore, scope conflicts, direct archived squad history, keyboard and poll. The independent Sprint 19 QA archive matrix passed 8 tests at 390, 1024 and 1440 px in both modes. |
| `kb-outcome-claimed-until-observed` | Not testable in full | Run 1 exercised `test_kb_basis` on temporary entries. Run 2 passed its Chrome claim display class. Same-minute outcomes in the live store were outside scope. |
| `browser-test-sweep` | Not testable in full | `browser_sweep.py --list` produced 211 class names in run 1. A targeted serial execution discovered and ran its four named classes, all listed in the final summary. Full sweep completion across every class remains unverified. |
| `move-data-to-skillpm` | Not testable | The real data directory, project rename, live board, and host app links are explicitly outside this pass. The two-migration and fake-home tests cover portable behavior only. |
| `flaky-two-migrations-together` | Pass on repeat | Run 1 and run 2 both passed `MigrateAfterMigrateTest.test_two_migrations_started_together`. The separate QA `SkillpmHome.test_two_migrations_at_once` also passed. These are successful retries without a reliability estimate. |
| `tech-stack-spike` | Fail in part | [The spike](../spikes/tech-stack.md) has the Decision, measurements, three recommendations and follow-up tasks. The delivery commit `b224c3a5` also edits `README_AGENTS.md`, whereas the literal scope says one document. A temporary project moved the actual checked-in report to Done as a spike and `pm kb list --tag spike` returned `tech-stack-spike`. Live KB was outside scope. |
| `readme-agents-from-fragments` | Pass | `test_reference_merge.PlainGitMerge` merged both branch orders in temp repos with generated references built in the result. Current `reference.py --check` passes. The current CLI index is a runtime cache, which current CLI-index guards exercised. |
| `kb-spike-overwrites-linked-page` | Pass on the fixed base | `test_kb_spike.TestLinkedPageIsNotTheTarget` ran the merge and hand-save paths on a spike linked to a different page. The old page stayed intact and the new page existed. A separate historical checkout was not used to re-create the pre-fix failure. |
| `release-tags` | Pass | `test_release` used a temporary repository for refuse, dry-run, failed-push simulation and full-tree no-push release. Checked [Releases](../../CONTRIBUTING.md#releases) for the documented flow. No remote release was attempted. |
| `pm-update-command` | Pass | Independent `qa.test_home_s19.UpdateMain` and `UpdateRefusals` exercised throwaway tags, local-commit refusal, check/dry-run, ordering, lock and rollback. `test_update` covered update paths and failed fetch. The original fragment has gone into the release changelog. |
| `auto-update-daily` | Pass | `test_auto_update` supplied fake-clock temporary-install evidence for default, disabled, busy and idle cases. `qa.test_board_s20` checked default-on, installed version, toggle/save and API readback in Chrome. |
| `roadmap-dialogue-resize` | Pass | `qa.test_board_s20` verified real mouse drag, arrows, Home/End, reload persistence, double-click reset, and no horizontal overflow. Looked at all 12 Roadmap and Settings screenshots. The selected `TestClampSweepInChrome` class passed, including a saved width that had to be clamped. |
| `no-pm-session-alert-while-pm-runs` | Not testable in full | `test_pm_presence.Presence` exercised live, quiet, resumed and dead PID cases in run 1. The complete Ask the PM banner flow with an active loop and the historical cause note were not independently checked. |
| `kb-skill-review-step-records-knowledge` | Pass | Read the titled Knowledge base section in [PM skill review](../../skills/pm/SKILL.md), including the recurring cause and no-branch investigation path. `test_kb_starts_from_empty` checks the wording. |
| `kb-empty-brief-tells-how-to-record` | Fail against the Sprint 20 wording | A fresh project with only `setup` lacks `pm kb attempt ENTRY --change` in the worker brief, twice reproduced. Main's later `kb-records-itself` deliberately instructs workers to report instead. The regression expectation still refers to manual recording. |
| `kb-spike-page-while-in-review` | Pass on targeted regression | `test_kb_starts_from_empty` exercised branch and file, marked page, dependent brief, merge updating one page, and refusals. Current skill describes the in-review and merge behavior. |
| `kb-starts-from-empty` | Fail against the Sprint 20 wording | The current end-to-end test passes with report ingestion and an in-review spike. The independent fresh-project QA case still fails the original worker-brief requirement, so the original aggregate criteria cannot all pass on main. |
| `theory-prior-work` | Not testable in full | [The notes](../paper/notes/prior-work.md) contain more than twelve cited entries, quotes, comparison and limitations. Opened twelve sample primary pages spread across the notes, including [ChatDev](https://arxiv.org/abs/2307.07924), [Agent Skills](https://agentskills.io/home), and [Reflexion](https://arxiv.org/abs/2303.11366). The saved done definition is cut off, and this sample did not verify every quote or reference. Antigravity material was excluded. |
| `answered-question-asked-again` | Pass on targeted regression | `test_needs_answer_returns` exercised previous status and owner after answering, including the original task returned to review and an explicit user move taking precedence. |
| `board-nits-from-demo-shots` | Not testable in full | Sampled Roadmap and Settings screenshots. The individual changes and pre-fix comparisons were not replayed. |
| `browser-sweep-parallel` | Not testable | Ran a serial selected sweep. No pair of complete serial/parallel runs or 25-minute measurement. |
| `demo-seed-believable` | Pass on targeted regression | `test_demo_story.StoryShape` exercised the story fixture's tasks, sprints, squad, requests, roadmap and history. |
| `install-from-worktree-moves-install` | Pass on scratch installs | `test_install.WorktreeAndAgentInstallTest` used throwaway repos, temporary home and filesystem stubs to check worktree and agent refusal, plus uninstall ownership. |
| `kb-starter-entry-on-setup` | Pass on fresh-project path | The independent Sprint 19 CLI test reached its later wording assertion after verifying the fresh project contained exactly the `setup` page with zero attempts. Edit-preservation and settings refresh were not independently replayed. |
| `lan-device-starts-agents-one-rule` | Pass on targeted regression | Route table and device action fixtures passed. They exercise the guard with simulated callers and fake agents. No live LAN board was involved. |
| `logo-hover-animation` | Pass | `test_logo_draw` exercised hover, keyboard focus, motion preference, touch and polling in Chrome, plus the unchanged asset and still end frame assertions. |
| `mask-promise-uuid-after-name-kept` | Not tested (frozen) | Contract run only. |
| `mask-url-password-before-markdown` | Not tested (frozen) | Contract run only. |
| `masker-promise-written-down` | Not tested (frozen) | Contract run only. |
| `no-real-agent-from-a-temp-home` | Pass | `qa.test_cli_s20.Sprint20SprintCloseWithoutAnalyst` closed a temporary sprint with QA and the Insights preference on. JSON reported `PM_INSIGHTS_AUTO=0`, the sprint was closed, and no fake executable invocation was recorded. |
| `pm-leaves-worker-slots-idle` | Pass on targeted regression | `test_idle_slots` exercised the free-slot line/field, readiness and grace policy on a temporary project. |
| `pm-startup-imports` | Fail on status CPU target | Official five-sample CPU benchmark with the `bookings` demo measured `pm status` at 197.4 ms and `pm --version` at 28.8 ms median. Targets are 120 and 60 ms respectively. Both selected import tests passed. |
| `pm-update-stray-higher-tag-blocks` | Pass on targeted regression | Temporary-origin `test_update.StrayTagTest` and `qa.test_home_s19.UpdateMain.test_numeric_order_and_tags_that_do_not_count` exercised candidate ordering/eligibility. |
| `qa-bug-board-data-says-pm-db-set-under-ensure` | Not testable in full | `TestSettingsInChrome.test_data_says_where_once` passed. The independent `serve --ensure` restoration path was not replayed in this run. |
| `qa-bug-docs-readme-roadmap-shot-predates-move` | Not testable in this pass | Fresh Roadmap screenshots were checked, without comparing the README image chronology to its expected fixture. |
| `qa-bug-kb-confirm-twice-adds-duplicate-outcome` | Pass on targeted QA | `qa.test_cli_s19.KbConfirm` exercised a repeated observation with an event count check in a throwaway KB. |
| `qa-bug-kb-import-heading-says-observed` | Not testable in full | `test_kb_basis.ImportExport` ran round trips. The named prior QA assertion for the preview heading was not independently replayed. |
| `qa-bug-release-check-record-shared-tmp` | Pass on targeted QA | `qa.test_home_s19.ReleaseCheckRecordRace` passed the concurrent check-record probe. |
| `qa-bug-squad-card-unread-stays-after-reading` | Pass | `qa.test_board_s19.SquadThread` passed in Chrome, including the regression where an older counts fetch arrives after a message read. |
| `qa-bug-storage-doc-guard-rule-names-servicepm` | Pass on targeted QA | `qa.test_home_s19.StorageDocs` passed. [Storage](../storage.md) names `~/.skillpm` as current, and documents prior homes separately. The reference guards passed. |
| `qa-runs-targeted-with-a-cap` | Fail on large sprint | The existing focused cases covered mapping, full-only opt-in and cap settings. An independent 84-task fixture emitted 19 task rows and cut out the selected suite, cost cap and report instructions. See Bugs to file. |
| `quote-others-words-in-list-commands` | Pass on targeted regression | `test_agent_text_quoted` ran role, user plain text, and JSON cases. Pre-fix comparison was not replayed. |
| `roadmap-goal-per-sprint-and-leftovers` | Not testable in full | Visible planned sprint and no-goal fixtures in Chrome. The leftover reassignment workflow was not independently replayed. |
| `roadmap-shows-pm-saw-order` | Pass | `RoadmapApi` and `PmOrderChrome` passed the waiting/acknowledged state and the width/theme checks. |
| `s20-fences-and-guards` | Not testable in full | Agent text and route guards ran. No complete subtask run of leftover views and guards. |
| `s20-flaky-tests` | Not testable in full | Board restart and QA target classes ran in run 1. The prescribed 20 repetitions for each of five flaky cases were not run. |
| `s20-header-and-phone` | Not testable in full | Inspected the header at the three widths on Roadmap and Updates. The narrow Filters class passed. The non-board Activity scenario was not selected. |
| `s20-small-design` | Not testable in full | Roadmap and Updates were sampled in Chrome. The Settings Chrome class also passed. The Knowledge page-head and sprint statistics labels did not have a dedicated verification. |
| `serve-lan-with-passcode` | Not testable in this pass | Local test servers used loopback and free ports. The LAN join/deny matrix was not selected. |
| `squad-note-without-waking-lead` | Pass on targeted regression | `HeldNoteAgentTest` and `HeldNoteBoardTest` exercised notes to a deliberately stopped lead, resume delivery, and waking after an unplanned end through fake executables. |
| `squad-type-on-squads` | Pass on targeted regression | `test_squad_type_on_squads` exercised stored type, lead/worker text, resumes and the QA type on fake launches. |
| `squad-types-files` | Pass on targeted regression | `test_squad_types` built-ins, precedence, CLI, and parse refusal cases passed. They cover repo/home/built-in lookup and invalid file errors. |
| `squads-list-rows` | Pass on targeted Chrome | Selected seeded and action classes exercised state words, action placement, layout, names/keyboard order, stable rows and double clicks. |
| `squads-page-data` | Pass on targeted regression | `test_squads_page_data` exercised state order, unknown liveness, API/CLI parity, cumulative spend and large-log polling. |
| `stats-without-decoding-every-event` | Fail on uncached latency | On 5,000 tasks and 50,000 events, supplied benchmark medians were 165.7 ms default and 141.0 ms all sprints with the cache reset, 16.6 and 23.7 ms warm. Reference JSON matched for all five sprint scopes. |
| `sweep-closed-leftovers-stale-test` | Not testable in this pass | Three isolated browser repetitions of that class were not run. |
| `test-update-sleeps-70-seconds` | Not testable in full | Update tests passed in run 1. No isolated before/after timing or named observer rerun for this claim. |
| `theme-per-project` | Not testable in full | Both themes were exercised on two projects. The preference priority and fresh-device behavior were not independently replayed. |

### Second pass on main

Base `4c4d7f505d24a8a28990a5bb1c544d62d6467b1b`. Compared the 84 slugs in the full delivery list against the first table. The 18 rows below account for the entire difference. The original rows retain their first-pass evidence and verdicts. A passing replay of a historical flake means it passed in this run. The machine-wide reliability claim would need repeated runs.

| Task | Verdict | Evidence or remaining check |
| --- | --- | --- |
| `theory-evidence` | Pass for the repository evidence | Read [evidence.md](../paper/notes/evidence.md), sections 1–8. At its pinned SHA `f91e6dd`, reproduced 1,518 commits, 680 merges, 290 first-parent commits, 256 task merges with 256 distinct subjects, and 342 merges that brought branches up to date. Sections 7 and 8 identify committed reports whose underlying live-store counts are irreproducible and spell out one project, one user, one model family and the lack of a controlled comparison. QA did not consult the underlying live sources. |
| `theory-paper-draft` | Not testable in full | Read the [paper](../paper/harness-within-a-harness.md) and traced history, incidents and related-work samples to the linked notes. Main has 40 URL-bearing references and 4,754 body words with fenced diagrams excluded, 19.97 minutes at the paper review's 238 words per minute. Opening a reference verifies availability. Some factual sentences and the excluded Antigravity material still lack independent claim-level verification. The paper's statement about access to the web also disagrees with the prior-work notes. See Bugs to file. |
| `theory-paper-review` | Fail | [review.md](../paper/notes/review.md) has 40 reference rows, C1–C82, a verdict, and changes visible in `git show 8269a99c`. The review itself says it had no web access and §8 leaves seven quotes and paraphrases for the PM to recheck. Its own verdict says two incident placeholders were still open. The subsequent verification delivery supplies the source audit and fills both incident paragraphs. |
| `theory-xs-web-tools` | Not testable | The decision itself was required in the task's notes. Git history and the paper's prior-work notes show that the survey used a fetch tool. The option and decision in the task record require the excluded store. |
| `readme-paste-for-agent` | Pass | Opened the single fenced prompt above Features. Its clone URL matches Install, it mentions `./install.sh` and `/pm`, and its Codex variant is `$pm`. Ran `bin/pm --version`, `bin/pm home status --help`, `bin/pm serve --help` and `bash install.sh --help`. The two named paths point to local parts of the documented install and `skills/pm/SKILL.md` exists. The installer was opened in help mode. |
| `theory-xs-docs-paper-reference` | Pass | Confirmed [README_AGENTS.md](../../README_AGENTS.md) names `docs/paper/` and its notes folder with `evidence.md` present. `test_readme` is included in the guard run. |
| `theory-paper-verify` | Fail in part | [verification.md](../paper/notes/verification.md) has 40 opened-reference rows and B1–B39 with findings and changes. No incident placeholder remains. Independently reopened 39 non-Antigravity reference entries, including the two sources under [6] and [13]. The Duke chapter downloaded as a 16-page PDF. Checked sample claims and quotes against the source pages. The final paper's access statement conflicts with the survey's own documented method. See Bugs to file. The historical incident accounts themselves were outside independent verification. |
| `flaky-self-restart-broken-build` | Pass on repeat | Ran `TestSelfRestart.test_broken_new_build_keeps_the_old_server` against a disposable checkout and board. The same PID served the broken-build error and the restored source cleared it. The original failure did not recur in this run. |
| `flaky-settings-key-put` | Not testable in full | Opened Settings > Models with a fresh Chrome profile and disposable board three times. DevTools opened and the page loaded each time. The named key-handling scenario was excluded under this run's frozen secret coverage. |
| `leftovers-roadmap-settings` | Not testable in full | Independent CLI replay checked the blocked sprint delete's two remedies and the successful user deletion returning the goal to the PM. Read `request_waiting.note_pm_check` and ran its caller test. [Roadmap](../roadmap.md) records the later one-goal rule and how legacy shared sprints are read. In Chrome at 390 and 1440 the Project settings had the named groups, Data showed a single PM_DB explanation, and Show keyboard shortcuts was under Board. The remaining live Insight grouping, run costs, merge file bookkeeping and original timing observations were outside this replay. |
| `leftovers-design-consistency` | Not testable in full | Compared the current [design direction](../design/direction.md) with the board, Knowledge and Squads surfaces. Chrome showed the Knowledge entry sentence and the one-line board/squad stats treatment. The board header still uses the visible shorthand “Knowledge”. The design list includes product decisions, copy and layout questions, and live run cost evidence. A single fixed target for all 13 items was unavailable. |
| `leftovers-s19-views-and-guards` | Pass for checked behavior | Real Chrome project switch with one delayed Triage response checked empty interim rows and a single outstanding fetch. The initial shell is hidden by default until routing selects a board. The migration QA command fixture supplies `roadmap ask --data '{}'`, and the five named QA helper guards include `~/.skillpm` on inspection. The named repository provenance test passed. Insight dismissal accepts an omitted reason in the CLI and board form. |
| `sprint-stats-label` | Pass | Chrome rendered the stats, including avg cycle, with no visible “Sprint stats” heading. A squad board uses “Whole sprint, all squads”. Checked board and squad at 390, 1024 and 1440 px in light and dark. |
| `kb-entry-page-head` | Pass for sampled views | Opened the seeded Packing guide through its deep link at 390, 1024 and 1440 px in both modes. The Knowledge page sentence stayed visible. Compared positions of shared primary links with Squads at 1440 px. |
| `fence-agent-text-in-status-lines` | Pass | Created and answered a multi-line question, approved a roadmap goal and ran `task answers --no-mark`, `status`, `next`, `request wait --timeout 0` and `orient` as a simulated Codex PM. The markers appeared in a quotation or a reference-data block, with neither marker outside that boundary. |
| `activity-toggle-on-non-board-views` | Pass for sampled views | In real Chrome, used Activity on the board and squad board and confirmed the rail was visible. Squads, Roadmap, Insights, Knowledge, Inbox, Triage and Settings hid the control. The phone Ask the PM button follows the view rule. Inspected the authoring docs for limits on panels in the board's main wrapper. |
| `phone-filters-menu-too-long` | Pass for checked behavior | Real input at 390 × 844 in both modes opened Filters and reached its foot. Close filters restored focus. Two Esc presses dismissed Activity and Filters in order. The focused selection-bar check covered 360 × 640, with scrollable actions and the floating button out of the way. A mobile OS keyboard was outside this Chrome check. |
| `header-words-at-1440` | Fail | In real Chrome at 1440 px with mouse and ordinary two-digit counts, all three words hid. The one-row and accessible-name cases passed. See Bugs to file. |
| `flaky-browser-timeouts` | Pass on replay only | In Chrome, the named font swap, gallery wrapping and failed wake startup methods passed. The original full sweep and timeout frequency were outside the selected run. |
| `flaky-insights-run-rights` | Pass on replay only | `TestRights.test_every_write_outside_its_rights_is_refused` passed against its scripted analyst; the run reached Done and the disallowed writes were refused. |
| `flaky-model-registry-guards` | Pass on replay only | `TestModelAPI.test_guards` passed against its disposable listener. The original connection reset did not recur. |

### Related Roadmap checks from the first pass

These three checks came from the recovered context. The supplied roster
does not list them as separate deliveries.

| Task | Verdict | Evidence or remaining check |
| --- | --- | --- |
| `roadmap-reorder-board` | Not testable in full | `TestDragAndUndoInChrome` and `TestKeyboardAndMenuInChrome` passed. Separate refusal, warning and phone classes were not selected. |
| `roadmap-reorder-pm` | Pass on the wait path | `WaitWakes.test_a_wait_started_before_the_move_is_woken` passed on a temporary project. `RoadmapApi` confirmed the readback. The remaining override and docs assertions were not selected. |
| `roadmap-reorder-store` | Pass on targeted QA | `qa.test_cli_s19.RoadmapMove` exercised the public move and undo workflow in a temporary project. |

### Second-pass checklist

| Section | Verdict | Evidence |
| --- | --- | --- |
| Delivery roster | Pass | 84 unique supplied slugs and 84 unique verdict rows across both passes. |
| CLI and browser | Targeted | Two independent CLI tests and Chrome tests at 390, 1024 and 1440 px in light and dark. |
| Accessibility | Targeted | Checked focus return and Escape order in Filters, the header names when words collapse, and ran the contrast guard. |
| Whole-project regression | Reserved for landing | Named modules and guards below. The full `scripts/check.sh`, CPU load probe and repeated full browser sweep were excluded. |
| QA expected-failure markers | Verified | Sprint 25 notes below. |

## Claimed outcomes

These are notes for the PM to use when recording observations. The live
entries were never opened or updated. Results from related fixture tests
are identified as such, and uncovered claims remain unchecked.

| Entry and attempt | Observation | Suggested disposition |
| --- | --- | --- |
| `home-migration-never-two-dbs` 6 | Both independent QA and product fixtures passed simultaneous migration checks. The claimed real migration and host links could not be inspected. | Unchecked for the real move |
| `flaky-serve-tests-port-and-identity` 9 | `test_serve_self_restart` ran in run 1. No 20-repeat observation across the original set. | Unchecked |
| `slow-board-reads-n-plus-1` 2 | The official synthetic fixture returned identical reference JSON in five scopes. Medians were below 100 ms warm and exceeded it after a cache reset. | Mixed |
| `kb-spike-overwrites-linked-page` 1 | `TestLinkedPageIsNotTheTarget` exercised a related page on both merge and manual save. Each preserved that page and saved the task's page separately. | Held in the fixture |
| `kb-brief-frame-injection` 2 | `test_agent_text_quoted` checked agent output versus user and JSON output. Current text before and after the fences was checked in that suite. | Held in the fixture |
| `role-pid-stale-after-resume` 1 | `test_pm_presence.Presence` returned busy for a resumed PM between waits and nobody after process exit. | Held for presence |
| `secret-masking-forms-keep-slipping` 10 | Not tested (frozen). | Unchecked |
| `kb-empty-brief-is-a-dead-start` 1 | Current empty/seeded briefs give the worker a report block. The fresh-project independent test fails the old manual-attempt instruction. Main changed the recording interface later. | Mixed against the original wording |
| `secret-masking-forms-keep-slipping` 11 | Not tested (frozen). | Unchecked |
| `secret-masking-forms-keep-slipping` 12 | Not tested (frozen). | Unchecked |
| `pm-held-slots-for-own-housekeeping` 1 | `test_idle_slots` ran idle/hold branches and their explanatory field. | Held in the fixture |
| `browser-sweep-takes-too-long` 1 | The selected serial sweep finished, 4 classes passed in 3.4 minutes. The whole-suite serial/parallel comparison and target speed were not measured. | Unchecked |
| `double-launch-race-in-one-server` 1 | `test_squad_actions.BoardRaceTest` and the browser double-click scenario used a fake lead and verified a single launch. | Held in the fixture |
| `squad-spend-is-cumulative-per-session` 1 | `test_squads_page_data.SpendTest`: one resumed session contributed its final cumulative cost, with the second session added once. CLI and API totals agreed. | Held in the fixture |
| `needs-answer-returns-to-prev` 1 | `test_needs_answer_returns` returned an answered task to Review and preserved the user's later explicit move in the competing case. | Held in the fixture |
| `api-golden-holds-install-path` 1 | `test_batch_reads.TestOutputsAsBefore` matched the stored API goldens from this linked worktree. The fixture's built-in type carries no checkout path. | Held in the fixture |
| `vanishing-line-moves-the-button` 1 | Seeded Squads Chrome class passed its row-position assertion when a state change replaced the sentence. | Held in Chrome |
| `version-replace-hits-timings` 1 | Current `tests/test_update.py` contains a 0.1 s poll and intentional bounded lock-holder helpers, without a 70.x s sleep. The run 1 update cases completed without the 70 s injected sleep. The original diff was not replayed. | Held on current main |
| `sprint-close-in-temp-project-launches-real-agent` 1 | No observer named. Independently closed a temp sprint with QA on and Insights configured on. `PM_INSIGHTS_AUTO=0` took precedence and the invocation record stayed absent. Earlier behavior was not exercised. | Held for the guarded current case |
| `sprint-close-in-temp-project-launches-real-agent` 2 | The public probe tested the environment recipe. `test_agent_guard.InsightsGuardTest` also puts a safe marker executable first on PATH, checks the product refusal and checks the absent marker. The named real-install observer path is excluded. | Held in the temp-home fixture |

## Suites and evidence

All browser checks used one headless Chrome at a time for this task.
Width and theme labels in the screenshots come from Chrome emulation.
The screenshots and raw logs live in the task scratchpad under
`qa-sprint-20/`. Relevant filenames:

- `shots/s20-roadmap-{390,1024,1440}-{light,dark}.png` and
  `shots/s20-settings-{390,1024,1440}-{light,dark}.png` (12 checked).
- `shots/archive-undo-{390,1024,1440}.png`,
  `shots/archive-warning-{390,1024,1440}.png`, and
  `shots/archived-shown-{390,1024,1440}.png` (9 checked). The top
  crops show layout but omit portions of the warning, toast or archived
  group in some images. The browser assertions cover those controls.
- `run2-focus.log`: `python3 scripts/run_tests.py --qa qa.test_board_s20 qa.test_cli_s20 qa.test_board_s19.SquadThread test_squad_archive_board` with `PM_BROWSER_TESTS=1`, 25 tests passed. This was before adding the sprint-close case and list assertions.
- `run2-cli.log`: `python3 scripts/run_tests.py --qa qa.test_cli_s20 qa.test_cli_s19.KbBriefOnAnEmptyBase`, 2 passed and 1 failed. Both final Sprint 20 CLI tests passed. The Sprint 19 test failed on the original brief wording.
- `run2-final-cli.log`: `python3 scripts/run_tests.py --qa qa.test_cli_s20`, both final tests passed, including the seeded run-history readback.
- `run2-archive.log`: `PM_BROWSER_TESTS=1 python3 scripts/run_tests.py --qa qa.test_board_s19.SquadArchive`, 8 passed.
- `run2-secondary.log`: `python3 scripts/run_tests.py --qa qa.test_cli_s19.RoadmapMove qa.test_home_s19.StorageDocs qa.test_home_s19.UpdateFromACopy qa.test_home_s19.ReleaseCheckRecordRace test_squad_note_held.HeldNoteAgentTest test_squad_note_held.HeldNoteBoardTest test_roadmap_reorder_pm.WaitWakes.test_a_wait_started_before_the_move_is_woken test_roadmap_reorder_pm.RoadmapApi test_kb_starts_from_empty`, 31 passed.
- `run2-install-types.log`: `python3 scripts/run_tests.py test_install.WorktreeAndAgentInstallTest test_squad_types.SquadTypeBuiltinsTest test_squad_types.SquadTypePrecedenceTest test_squad_types.SquadTypeCLITest test_squad_types.SquadTypeParseTest.test_every_refusal`, 27 passed.
- `run2-golden.log`: `python3 scripts/run_tests.py test_batch_reads.TestOutputsAsBefore qa.test_no_orphans_s20.KilledMidLoad.test_sigkill_leaves_no_watched_helper`, 3 passed. Only the watched-sleeper case ran from the orphan module.
- `run2-startup-lan-tests.log`: `python3 scripts/run_tests.py test_startup_imports.StartupImportsTest.test_status test_startup_imports.StartupImportsTest.test_version test_lan_rules.LanRulesRouteTableTest test_lan_rules.LanRulesStartFromADeviceTest`, 10 passed.
- `run2-startup-bookings.log`: `python3 scripts/spike/bench_cpu.py 5 <temp>/demo-perf.db bookings` on the demo fixture, exit 0. `run2-startup.log` holds the separate empty-ish project sample (143.8 ms status, 29.8 ms version).
- `run2-stats-compare.log`, `run2-stats-official.log`: `python3 scripts/spike/bench_serve.py compare <temp>/pm.db demo` and `python3 scripts/spike/bench_serve.py time <temp>/pm.db demo 3`, both exit 0. `run2-stats.log` holds the initial independent HTTP probe with neutral padding events before replacing them with the sampled event mix.
- `run2-brief-cap.log`: direct `qa.build_brief` probe on 84 synthetic deliveries, reproduced the cut.
- `run2-spike-cli.log`: in a temporary repository, added the checked-in spike report, moved `tech-stack-spike` to Done, and verified its slug from `pm kb list --tag spike --json`. Exit 0.
- `independent-regression.log`: run 1 QA classes `qa.test_home_s19.UpdateMain`, `UpdateRefusals`, `qa.test_cli_s19.KbBriefOnAnEmptyBase`, `SquadArchive`. 13 passed and 1 failed (same empty-brief assertion).
- Recovered run 1 logs with successful summaries for the related
  product suites are `product-core.log` (110 tests, 1 skipped),
  `product-other.log` (143), `presence-kb.log` (32, 3 skipped),
  `claims.log` (118, 3 skipped), and `claims-more.log` (36, 3 skipped).
  The retained output shows selected class and test names but does not
  capture the complete command lines.
- `contract.log`: `test_masking_contract`, 42 passed. One run only.
- `browser-inventory.log`: `scripts/browser_sweep.py --list`, 211 entries.
- `run2-sweep.log`: `python3 scripts/browser_sweep.py --jobs 1 --state <scratch>/sweep-s20.json --only test_squads_list_rows.SquadsRowsSeededChromeTest --only test_squads_list_rows.SquadsRowsActionsChromeTest --only test_roadmap_resize.TestClampSweepInChrome --only test_kb_basis.TestClaimedOnThePage`. All 4 classes passed, 6 Chrome launches and 86 page loads.
- `run2-more.log`: `python3 scripts/run_tests.py test_stats_batch_reads test_kb_spike.TestLinkedPageIsNotTheTarget test_squad_actions test_home_migrate_races.MigrateAfterMigrateTest.test_two_migrations_started_together test_insights_run.TestSprintClose.test_no_run_when_off qa.test_home_s19.SkillpmHome.test_two_migrations_at_once qa.test_cli_s19.SquadArchive qa.test_cli_s19.KbConfirm`, 44 passed.
- `run2-nearby.log`: `PM_BROWSER_TESTS=1 python3 scripts/run_tests.py test_roadmap_move_board.TestDragAndUndoInChrome test_roadmap_move_board.TestKeyboardAndMenuInChrome test_roadmap_pm_order.PmOrderChrome test_logo_draw test_demo_story.StoryShape test_s20_settings.TestSettingsInChrome test_phone_filters_narrow.TestPhoneFiltersNarrowInChrome`, 33 passed.
- `run2-guards.log`: `python3 scripts/run_tests.py test_agent_guard test_ps_callers test_readme test_reference_merge test_board_core_split test_parallel_features test_server_static test_board_phone test_stylesheet_numbers test_release test_agent_text_quoted test_sprint_names_in_messages test_cli_index test_routes`, 196 passed.
- `run2-contrast.log`: `python3 scripts/contrast_check.py`, 24,200 pairs across 22 themes, zero below threshold.
- `python3 scripts/changelog.py check`: one fragment, exit 0.
- `python3 scripts/reference.py --check`: 109 fragments, 667 entries, exit 0.

### Second-pass evidence and test results

Logs and screenshots are in the worker's scratchpad folder
`qa-sprint-20-rest`. The new independent tests are
`tests/qa/test_cli_s20_rest.py` and `tests/qa/test_board_s20_rest.py`.

- `python3 scripts/run_tests.py --qa --jobs 1 -v qa.test_cli_s20_rest`
  ran 2 tests, exit 0 on the final run (`cli-rerun.log`). The earlier
  fixture expected inline quotation in `task answers`. The command now
  puts its answers in a reference-data block, so the final test checks
  both supported boundaries.
- `PM_BROWSER_TESTS=1 QA_SHOTS_DIR=<scratch>/shots python3 scripts/run_tests.py --qa --jobs 1 -v qa.test_board_s20_rest`
  ran 4 tests, exit 0 on the final run (`browser-final.log`). Earlier
  runs had fixture issues with an overlapping Activity drawer and
  ambiguous Knowledge selectors and URLs.
- `python3 scripts/run_tests.py --qa --jobs 1 -v qa.test_cli_sprint25`
  ran 23 tests, exit 0 with one expected failure (`s25.log`).
- `python3 scripts/run_tests.py --qa --jobs 1 -v qa.test_delivery_sprint25`
  ran 2 tests, exit 0 (`s25-linked.log`).
- `PM_BROWSER_TESTS=1 QA_SHOTS_DIR=<scratch>/s25-shots python3 scripts/run_tests.py --qa --jobs 1 -v qa.test_board_sprint25`
  ran 10 tests, exit 0 (`s25-board.log`). Both Sprint 25 board and
  delivery modules import the changed CLI fixture.
- `python3 scripts/run_tests.py --jobs 1 -v test_serve_self_restart.TestSelfRestart.test_broken_new_build_keeps_the_old_server test_insights_run.TestRights.test_every_write_outside_its_rights_is_refused test_model_registry.TestModelAPI.test_guards test_status_line_fence test_triage_reload test_insights_store.States.test_the_check_reads_the_repo_pm_was_given test_s20_leftovers`
  ran 17 tests, exit 0 (`targeted.log`).
- `PM_BROWSER_TESTS=1 python3 scripts/run_tests.py --jobs 1 -v test_board_leftovers_4.TestHeaderOneRowInChrome test_s15_test_infra.TestGalleryFontSwapInChrome test_settings_gallery_design.TestGalleryWordsInChrome test_squad_wake_never_silent.WakeFailsInChrome.test_2_wake_dies_at_startup`
  ran 7 tests with 1 failure, exit 1 (`browser-targeted.log`).
  The failing case was the 1440 px header words check.
- `PM_BROWSER_TESTS=1 PM_SHOTS_DIR=<scratch>/shots python3 scripts/run_tests.py --jobs 1 -v test_header_pin.TestHeaderPinInChrome.test_selection_bar_is_one_row test_header_pin.TestHeaderPinInChrome.test_close_at_the_foot`
  ran 2 tests, exit 0 (`phone-targeted.log`).
- `python3 scripts/run_tests.py --jobs 1 test_agent_guard test_ps_callers test_readme test_reference_merge test_board_core_split test_parallel_features test_server_static test_board_phone test_stylesheet_numbers test_release test_agent_text_quoted test_sprint_names_in_messages test_cli_index test_routes test_masking_contract`
  ran 239 tests, exit 0 (`guards.log`). This included the one run of the existing
  masking contract.
- `python3 scripts/changelog.py check` checked 26 fragments, exit 0.
  `python3 scripts/reference.py --check` checked 116 fragments and 692
  entries, exit 0. `python3 scripts/contrast_check.py` checked 24,200
  pairs across 22 themes, exit 0 (`checks.log`).
- `bin/pm --version`, `bin/pm home status --help`, `bin/pm serve --help`
  and `bash install.sh --help` each exited 0 (`checks.log`). Git counts,
  paper table checks and the downloaded course PDF's type are recorded
  in `docs-audit.log`. Three Chrome startup/navigation probes passed
  (`chrome-startup.log`). Direct Chrome Settings and desktop header
  measurements are in `probe-board-rerun.log`.

| Surface | Screenshots under `shots/` |
| --- | --- |
| Board and squad sprint stats | `{board,squad}-stats-<width>-<theme>.png` |
| Knowledge entry | `knowledge-entry-<width>-<theme>.png` |
| Phone Filters and selection toolbar | `filters-open-390-<theme>.png`, `phone-selected-360-<theme>.png` |
| Header reproduction and Settings | `probe-board-1440-light.png`, `probe-settings-<section>-<width>-<theme>.png` |

The Sprint 25 CLI suite now runs four fixed cases as ordinary tests.

- `test_printed_codex_start_matches_checklist`
- `test_host_report_needs_the_board_database_path`
- `test_trial_default_omits_model_from_codex_exec`
- `test_trial_report_requires_archive_content_when_item_count_is_positive`

The fixtures use the public `trial-cli` alias and write the transcript
format SkillPM produces, a `pm-transcript` header and a `pm-item`
record. The empty-archive case first verifies that the valid pair
earns full credit, then removes one archive's contents and checks that
the report names that run. The ordinary Sprint 25 outside-project update
expectation still fails against the install-wide role gate, so its pin
remains. The older Sprint 19 gate test expects the opposite result.
The Claude and Codex marker cases refused and left the disposable
install intact. Its Antigravity case was outside this run, so that
multi-host pin remains. Generated masking pins were outside this audit.

The full project check, full browser sweep, the load test, Antigravity
and live agent, host and task-store evidence were outside this pass.
The slow checks ran with one runner job. A process sample showed
`fseventsd`, Chrome and other workers' Python runs using CPU during
the test run.

## Related QA artifacts

Existing [CPU-burner](sprint-20/cpu-burners.md),
[header counts](sprint-20/header-counts.md),
[status/review](sprint-20/status-review-pins.md), and
[test wording](sprint-20/unpin.md) notes were preserved. The orphan helper
regression was spot-checked with the watched-sleeper case. The full
closed-sprint roster came from the second-pass brief.

## Bugs to file

### P0 — A long QA brief drops delivered tasks and its selected suite

- **Delivered task** `qa-runs-targeted-with-a-cap`.
- **Steps** On main call `pmtool.qa.build_brief({"name": "Sprint QA sample"}, tasks, [], "qa", "main", suites=["Run the archive regression suite."], cap=10)` with 84 dictionaries. Give each a slug `item-00` through `item-83`, title `Delivered test fixture`, merge SHA `0123456789ab`, and a done definition consisting of `Done when ` followed by 18 copies of `the named operation succeeds. `.
- **Expected** All delivered slugs remain available to the worker and the selected suite, cap and report instructions are present.
- **Actual** The text says `Delivered (84)` and stops after 19 task rows with `... (brief shortened)`. Suite, cap and report instructions follow the cut. This sprint's supplied brief reproduced the effect after 23 task rows. `run2-brief-cap.log` records the isolated reproduction.

### P0 — Uncached stats misses its 100 ms target on the 5,000-task fixture

- **Delivered task** `stats-without-decoding-every-event`.
- **Steps** In a temp environment, build the 5,000-task, 50,000-event demo using `scripts/spike/bench_serve.py build <temp> 5000 50000`. Run `time <temp>/big.db demo 3` and `compare <temp>/big.db demo` with the same script. Compare the cold and warm rows, keeping load visible.
- **Expected** The stated budget is under 100 ms. Stats output matches the old implementation.
- **Actual** At load 37.4, cold default requests took 160.3–183.3 ms, median 165.7 ms. Cold all-sprints requests took 126.9–150.3 ms, median 141.0 ms. The medians were 16.6 and 23.7 ms warm, and all reference comparisons matched. The test fixture used the documented demo task generator and padded from seeded event rows with random seed 1. See `run2-stats-official.log`.

### P0 — Status exceeds its 120 ms CPU startup target on the demo

- **Delivered task** `pm-startup-imports`.
- **Steps** Seed a temporary database with `scripts.demo_story.seed_story`. Run `python3 scripts/spike/bench_cpu.py 5 <temp>/demo-perf.db bookings`.
- **Expected** Median child CPU time is at most 120 ms for status and 60 ms for the version command.
- **Actual** At one-minute load 39.5 to 38.9, median child CPU time was 197.4 ms for status and 28.8 ms for the version command. A second fixture with a new project also exceeded the status bound at 143.8 ms. Import checks passed. See `run2-startup-bookings.log` and `run2-startup.log`.

### P0 — The real squad-message run record lacks the stopped-lead course change and cost

- **Delivered task** `qa-bug-squad-msg-real-run-not-written-up`.
- **Steps** On main and `squad/qa`, run `git grep -inE 'squad-msg-real-run|real squad run' <ref> -- docs`. Open [the recovered write-up](sprint-19/squad-msg-real-run.md), then read “Part 2” and “What the done definition asks”.
- **Expected** The write-up records a stopped lead waking, answering and changing course, the run's cost and problems with task references.
- **Actual** Messages #20/#21 document the reply and no work started as requested. They do not document a change of course. The cost was not captured. The page records existing issue/triage references where available. Completion of a new real run is beyond the worker's authorization.

### P0 — The tech-stack spike delivery changed a second tracked file

- **Delivered task** `tech-stack-spike`.
- **Steps** Run `git show --format= --name-only b224c3a5` on main.
- **Expected** The task's done definition limits the branch to the spike document.
- **Actual** The deliverable commit also added a reference line to `README_AGENTS.md`. This is a historical scope discrepancy. The central document is present.

### P2 — Sprint 19's empty-KB QA test still expects the superseded manual commands

- **Delivered tasks** `kb-empty-brief-tells-how-to-record`, `kb-starts-from-empty`. The stale QA test predates the later main change `71fd9c14` (`kb-records-itself`).
- **Steps** In a temporary environment, run `python3 scripts/run_tests.py --qa qa.test_cli_s19.KbBriefOnAnEmptyBase`. It creates a fresh project with only the setup page and reads `pm kb brief --task widget --for worker`.
- **Expected** The older QA case expects the pair of manual `pm kb attempt` and `pm kb outcome` instructions. A current regression should exercise the reporting format and retention after ingestion.
- **Actual** Main supplies `PM-KB-REPORT` instructions, and the old literal assertion fails before checking the remainder of the brief. Reproduced in `independent-regression.log` and `run2-cli.log`.


### P2 — The phone Ask the PM button covers the Roadmap goal's progress text

- **Delivered task** `roadmap-dialogue-resize` (adjacent phone layout observation).
- **Steps** Open Roadmap at 390 px with the seeded long “Squads page revamp” goal used by `qa.test_board_s20`. Leave the page at its initial scroll position. See `shots/s20-roadmap-390-light.png` and `shots/s20-roadmap-390-dark.png`.
- **Expected** The fixed button leaves the visible goal's progress text legible.
- **Actual** The button covers part of the visible progress line in both screenshots. The page has no horizontal overflow. No product code was changed.

### P0 · The desktop header hides all three words with ordinary content

- Delivered task `header-words-at-1440`, also required by `s20-header-and-phone`.
- Steps. In a disposable environment, run `PM_BROWSER_TESTS=1 python3 scripts/run_tests.py --jobs 1 test_board_leftovers_4.TestHeaderOneRowInChrome.test_words_rule`. In another Chrome session seed a project and an active sprint named “Reminders and waitlist”, two-digit Triage, Needs you and Requests counts, and the default links. Open the board at 1440 × 900 with a mouse.
- Expected. Inbox, Triage and Requests show their words together at that width with ordinary content. The row fits.
- Actual. The row fits, but all three words are visually hidden. The fitter records `labels needs mode closed names words`. Reproduced with both the product fixture and independently seeded records. See `probe-board-rerun.log` and `shots/probe-board-1440-light.png`.
- Environment. macOS, headless Chrome, main `4c4d7f50`.

### P0 · The paper's adversarial review leaves its primary-source checks open

- Delivered task `theory-paper-review`.
- Steps. Open `docs/paper/notes/review.md` on main and read sections 8–9. Check the paper revision at `8269a99c` with `git show 8269a99c:docs/paper/harness-within-a-harness.md`.
- Expected. The review verifies every reference against its source and closes the review's requested checks.
- Actual. The review records that it lacked web access, leaves seven quotes and the source paraphrases for the PM to verify, and records two open incident placeholders at that delivery. The separate `theory-paper-verify` landing later supplied the source verification table and filled the incident paragraphs.

### P2 · The paper and its survey give different accounts of who had web access

- Delivered task `theory-paper-verify`, also affects `theory-paper-draft`.
- Steps. Read “Written and checked by the same system” in §5 and the introduction under References in `docs/paper/harness-within-a-harness.md`. Read “How to read these notes” in `docs/paper/notes/prior-work.md`.
- Expected. The paper's account of how the sources were gathered agrees with its survey and bibliography.
- Actual. §5 says only the final citation check had web access. The bibliography says the survey opened the sources earlier, and the survey describes its web searches, fetch tool and source reads.
