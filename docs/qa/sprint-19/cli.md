# QA Sprint 19: the CLI side (qa-s19-cli)

Task `qa-s19-cli`, branch `pm/qa-s19-cli` (from `squad/qa` at
`d2f1371e`), 2026-12-01. New tests: `tests/qa/test_cli_s19.py`, helpers
`scripts/qa/s19_cli_lib.py`. Everything ran in temp worlds (temp `HOME`,
`PM_DB`, `PM_HOME`, `PM_INSIGHTS_AUTO=0`, `PM_SECRETS=file`, a scripted
fake claude behind `PM_CLAUDE_BIN`; our own `pm serve` on port 0, stopped
in cleanup; helper processes through `proc_guard`). The machine's load
average was about 100, so only the new module and the cited QA classes
ran, one process tree at a time; no full suite.

## Runs

| Run | Command | Result |
| --- | --- | --- |
| New module | `python3 scripts/qa/run_modules.py OUT test_cli_s19.py` | 16 tests OK, 1 expected failure (`qa-bug-kb-confirm-twice-adds-duplicate-outcome`), 94 s |
| Cited, squad messages and wakes | `run_modules.py -k RunningLeadDelivery -k StoppedLeadWake -k FailedWakeSaid -k Rights -k UnreadCounts OUT test_nudges_s18.py` | 27 tests OK, 0 expected failures (the four Sprint 18 bugs it marked pass now), 189 s |
| Cited, roadmap rights | same `-k` on `test_roadmap_s18.py` (`TestRights`) | 17 tests OK, 148 s |

## One row per task

| Task | Result | Evidence |
| --- | --- | --- |
| `squad-msg-store` | pass | `test_nudges_s18.UnreadCounts.test_counts_per_reader`, `Rights.test_who_may_do_what`, `Rights.test_board_has_no_ask_route_and_writes_as_you` ok |
| `squad-msg-lead` | pass | `test_nudges_s18.RunningLeadDelivery` 5/5 (every lead command leads with a new message once, `pm merge` too, the fake lead reads at the next boundary and answers) ok |
| `fix-s18-lead-messages` | pass | `RunningLeadDelivery.test_concurrent_reads_by_the_lead_show_a_message_once`, `.test_lead_output_lost_mid_read_keeps_the_message` ok, no longer expectedFailure |
| `qa-bug-lead-parallel-reads-show-message-twice` | pass | `RunningLeadDelivery.test_concurrent_reads_by_the_lead_show_a_message_once` ok |
| `qa-bug-lead-message-lost-when-output-unread` | pass | `RunningLeadDelivery.test_lead_output_lost_mid_read_keeps_the_message` ok |
| `squad-wake-never-silent` | pass | `test_nudges_s18.StoppedLeadWake` 8/8 (incl. under load) and `FailedWakeSaid` 10/10 ok |
| `qa-bug-wake-at-cap-says-exit-status-0` | pass | `FailedWakeSaid.test_resumed_lead_at_a_cap_is_said`, `_at_budget_cap_says_budget`, `_at_turn_cap_says_turn_cap` ok |
| `qa-bug-wake-startup-death-quotes-traceback-heade` | pass | `FailedWakeSaid.test_startup_death_notice_names_the_error`, `.test_detached_wake_dies_at_startup` ok |
| `squad-say-never-launched` | pass | `FailedWakeSaid.test_never_launched_is_said` ok |
| `squad-msg-real-run` | **fail** | Done definition "the run is written up in docs/qa/ and problems are filed": no docs/qa/ page holds the run (only the task's notes; `docs/qa/sprint-19.md` lists it as not tested). Filed `qa-bug-squad-msg-real-run-not-written-up` (P0, a done definition broken) |
| `needs-you-simple-ask` | pass | New: `NeedsYouBuiltIn` (each built-in question shown and answered by the CLI: review with and without a branch, blocked, yours, a squad's escalation; Keep it is not delivered; the PM's `pm request wait` exits 0 with the answers, `pm status` leads with them, the user's `pm task answers` marks nothing, the PM's does, the wait exits 1 after; undo refused once read), `NeedsYouAskApi` (ask rights and validation; answer and undo by our server's API and by the CLI, the state each leaves; Send it back needs words, Drop needs a confirm, Look at it first is no answer; an undone answer never reaches the PM; a lead's question answered on the board reaches the lead's own `pm next`, not the PM, and then reads as read with no undo) |
| `request-wait-restarts-on-new-code` | pass | New: `RequestWaitFollowsAMerge`: a PM's wait started from a temp git clone of pm follows a real `git merge --no-ff` of new `pmtool` code into the clone (same pid, re-executed), then reports a request added after: exit 0, `restarts` 1, only the time left |
| `insights-act-counts-from-one` | pass | New: `InsightsActCountsFromOne`: `pm insights show` says action 1 and 2 (never 0); `act ID 2 --dry-run` is the convention (`number` 2); 0 and 3 refused naming "N must be 1 to 2", a one-action insight "N must be 1"; action 1 files the task (as the PM); dry runs and refusals file nothing |
| `roadmap-show-fence-for-agents` | pass | New: `RoadmapShowFenced`: for the PM, a lead, a worker, the product owner run, the request assistant, a sub-agent and another host session, every marker of a crafted vision, owner message, goal and title (fence ends of 3 to 40 backticks, indented ends, `~~~`, headings, forged dialogue) is inside the fence read the CommonMark way; the user reads it plain; `--json` keeps the text; `pm request show` the same for agents |
| `qa-bug-pm-roadmap-env-widens-rights` | pass | `test_roadmap_s18.TestRights` 17/17 ok, incl. `test_pm_roadmap_marker_never_widens`, `test_user_with_pm_roadmap_is_narrowed_to_the_owner` |
| `kb-import-test-in-lead-session` | pass (cited, not run) | Product test `tests/test_kb_import.py` `TestEndToEnd.setUp` drops the inherited agent markers (`tests.test_roadmap.MARKERS`) before its `--author pm` steps (read only; the product suite was not run) |
| `host-trial-no-analyst` | pass (cited, not run) | `scripts/host_trial.sh` sets `insights.auto false` for the trial project; product tests `tests/test_host_trial.py` `HostTrialScriptTest.test_creates_the_project_and_prints_the_prompt` (says so, `prefs get insights.auto` is false) and `HostTrialReportTest.test_report_fills_the_codex_column` (its sprint close starts no analyst run) (read only) |
| `pm kb confirm` | pass, 1 bug | New: `KbConfirm`: refused, nothing written, for the worker on its own change, a worker as qa or pm, the request assistant, the product owner run, another squad's lead as qa or pm, a sub-agent of the PM as pm; refused with no outcome yet, empty or blank `--observed`, an unknown attempt or entry; allowed for the user as qa, QA's own worker run and QA's lead as qa, another squad's lead as lead (each an observation, the claim kept); a refutation keeps the claim and leaves `--claimed`. Idempotence: a second identical confirm records a second identical outcome: `qa-bug-kb-confirm-twice-adds-duplicate-outcome` (P2, expectedFailure) |
| kb how-to-record brief on an empty base | pass | New: `KbBriefOnAnEmptyBase`. "Empty" now means pm's own `setup` page only (a new project's `pm kb list` is that page, 0 attempts): the brief carries it and still tells the worker, lead, PM and QA how to record (`pm kb add`, "a cause that will come back", the worker's attempt and outcome lines, the PM's "also one that recorded nothing") |
| `pm squad archive` / `restore` | pass | New: `SquadArchive`: a lead (its own squad or another), a worker and the assistant refused; the PM archives; hidden from `squad list` (with the count line), `status --squads`, `squad ps`, listed with `--archived`; history kept (`squad show`, the thread, the task stays in the squad); `squad say`, a new task in it and `squad launch` refused naming `pm squad restore`, nothing stored; restore by the PM, a second restore refused. Guards: an in-progress task refuses it (naming the task and `--yes`), a running (fake) lead refuses it; `--yes` stops the lead first (process gone, event `stopped`) |
| `pm roadmap item move` and run order | pass | New: `RoadmapMove`: every agent (PM, lead, worker, owner, assistant) refused, `--dry-run` and `--undo` too; an active sprint's goal refused, nothing ahead of it; a removed goal (and `--before` it) refused naming restore; nothing to undo refused; a dry run writes nothing; proposed, approved and planned goals move, a planned one takes its sprint; already there writes nothing. The PM: see `nudge-must-be-tested-from-the-reader` #4 below, and a goal it plans later lands in the user's order |

The `pm sprint start --out-of-order` rule was not filed or re-tested here
(`roadmap-shows-pm-saw-order` owns it). No masking was tested (frozen).

## Bugs filed (Sprint 20, labels qa + bug)

| Slug | Priority | Test |
| --- | --- | --- |
| `qa-bug-squad-msg-real-run-not-written-up` | P0 | the doc check above |
| `qa-bug-kb-confirm-twice-adds-duplicate-outcome` | P2 | `KbConfirm.test_confirming_twice_adds_nothing_the_second_time` (expectedFailure) |

## Knowledge base

| Entry, attempt (task) | Recorded with `--author qa` |
| --- | --- |
| `message-over-stdout-once` 1 (fix-s18-lead-messages) | confirmed worked (RunningLeadDelivery; its text says StoppedLeadWake 9/9, the run was 8/8, total 27 right) |
| `nudge-must-be-tested-from-the-reader` 1 (needs-you-simple-ask) | confirmed worked (NeedsYouBuiltIn, NeedsYouAskApi) |
| `nudge-must-be-tested-from-the-reader` 2 (needs-you-simple-ask) | confirmed mixed |
| `nudge-must-be-tested-from-the-reader` 3 (request-wait-restarts-on-new-code) | corrected unknown to worked (RequestWaitFollowsAMerge) |
| `nudge-must-be-tested-from-the-reader` 4 (roadmap-reorder-pm) | confirmed worked (RoadmapMove), without the sprint start refusal |
| `headless-lead-ends-turn` 5 (squad-msg-real-run) | unknown: a real lead's live run is outside QA's rules and its write-up is missing |

## Notes

- `pm kb confirm --author qa` from a non-tty user records `host: script`,
  `writer: agent` in its provenance; not filed (provenance only).
- The worker's refusal says the claim comes from its task "where it was made
  and merged" even when nothing was merged; wording only, not filed.
