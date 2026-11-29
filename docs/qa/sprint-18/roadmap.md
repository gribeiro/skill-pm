# QA Sprint 18: plan future sprints end to end, rights and prompt injection

Task: `qa-s18-roadmap` (run 2). Tested on main **afec39d** (worktree branch
`pm/qa-s18-roadmap`, from main; no product file differs from main).
Delivered tasks under test: `roadmap-store`, `roadmap-owner-run`,
`roadmap-view` (its API side; the Chrome view is the board QA's),
`roadmap-handoff`, `roadmap-docs-e2e` (the PM's acknowledgement), and the
Sprint 24 re-check of `insights-findings` and `insights-findings-followup`.
Contract: docs/roadmap.md, the /pm skill's "Roadmap goals to plan".

Test module (new): `tests/qa/test_roadmap_s18.py`, **34 tests: 33 pass, 1
expected failure** (open bug `qa-bug-pm-roadmap-env-widens-rights`).
Helpers: `scripts/qa/s18_roadmap_lib.py` (`World`: temp PM_DB, PM_HOME,
HOME, PM_SECRETS=file, a git repo `demo`, every host marker removed; the
repo's `tests/fake_owner.py` copied to `<tmp>/bin/claude` behind
PM_CLAUDE_BIN plus a `pm` shim in `<tmp>/bin` so the fake owner runs this
checkout's `bin/pm`; `ROLES`: the markers of every caller; our own `pm
serve --port 0` with the page token; `fence_split`/`outside`/`inside`
read fences the CommonMark way, so an indented or longer closing line
counts as closing; `inj()` builds the injection payloads).

Run:

    python3 scripts/run_tests.py qa.test_roadmap_s18 -v

Safety: every `pm`, server and owner run used temp paths (`refuse_real`
refuses the real stores); the server was ours on port 0, killed in
cleanup; no real `claude` was started (the fake owner, or a missing
binary); back-dating wrote only the temp DB through sqlite. The real store
was used only through `pm` for this task (one bug, one triage item, one kb
outcome). Nothing on the real project's roadmap was read or changed.

## Results

| # | Point | Result | Evidence |
| --- | --- | --- | --- |
| 1 | Vision -> owner run proposes goals and replies | **pass** | `TestPlanEndToEnd.test_vision_to_planned_sprint`: `pm roadmap propose --wait` with the fake owner: two proposed goals by `owner` ("From your vision:" / "Suggestion:" rationales), one owner reply; the run had `PM_ROADMAP=demo`, `PM_AGENT=1`, the temp PM_DB; state `idle`, 1 run. |
| 2 | Follow-up message resumes the run and changes items | **pass** | same test: `pm roadmap propose "Make the offline goal read-only first."` resumes the same session id (`--resume`); goal #1 becomes "Revised: Offline board" with the message as goal, `edited_by: owner`; 2 owner replies. |
| 3 | Review: add, edit, reorder, remove + Undo, approve | **pass** | same test (CLI): add #3 (`proposed_by: you`), update, move to 1 (positions 3,1,2), remove (position null) and restore (back last), approve 3 1. `TestBoardAPI.test_review_and_approve_all_through_the_api` (board API with the page token): vision, 3 items, edit, move `to`/`by`, DELETE + restore, a message, **Approve all** (every proposed id in one call), unapprove; everything written as `you`; approve with a removed id -> 400, nothing approved. |
| 4 | The PM plans only approved goals | **pass** | `roadmap_to_plan` and `needs_pm` = [3, 1] (the user's order). `pm roadmap planned` refused for removed #2, proposed #2 ("only goals the user approved"), a missing sprint and, once planned, another sprint; `pm task add --roadmap` refused for removed ("was removed"), proposed ("is proposed, not approved"), no sprint ("go into its sprint") and the wrong sprint ("is planned as sprint"); no task was filed by a refused call; a second task into the same sprint is allowed; `pm task show --json` has `roadmap_item`; unapproving a planned goal refused ("already planned"); proposed #2 never got a task (`source: roadmap:2` count 0). |
| 5 | `pm roadmap ack` | **pass** | `ack 1 2` (2 proposed) refused all or none, #1 still waiting; `ack 1 --note` sets `pm_ack.note`, `pm_waiting` null, `needs_pm` empty, still in `roadmap_to_plan`. |
| 6 | Re-wake after re-approve, edit, 2 hours, sprint delete | **pass** | unapprove + approve -> waiting again; the user's `item update --goal` -> waiting again; a move -> not; ack event back-dated 1 h -> still quiet, 2.5 h -> waiting with `pm_waiting.since` (no clock hook: the event's `ts` in the temp DB); board sprint delete (`DELETE /api/sprints/demo/Sprint%2030`, `unplan` by `you`) -> waiting again (`TestBoardAPI.test_board_sprint_delete_wakes_the_pm_again`). The PM's own `pm sprint delete` counts as acknowledged, and that ack goes stale after 2 h like any other. |
| 7 | Sprint delete returns the goal to approved | **pass** | after the PM moved its two tasks out, `pm sprint delete "Sprint 20"` prints "back to approved"; #3 approved, `sprint` null, `approved_at` kept, task links kept, back in `roadmap_to_plan`. |
| 8 | Rights: the user on the board API | **pass** | `TestBoardAPI.test_token_and_no_route_for_the_pm_or_owner_writes`: 6 writes x (no token, wrong token) -> 403 each; no route plans, acks or asks (`/items/1/planned`, `/planned`, `/items/1/ack`, `/ack`, `/ask` not 2xx; a `state`/`sprint` body on an item update changes nothing); a body with `proposed_by: owner`, `by: pm`, `state: approved`, `sprint` still creates a proposed item by `you`. |
| 9 | Rights: the PM | **pass** | `TestRights.test_pm`, `test_pm_with_hosts_on`: 13 writes outside `ack`, `planned`, `task add --roadmap` (vision, say, ask, answer, add, update, move, remove, restore, approve, unapprove, propose) refused with a rights message, roadmap, sprints, tasks and events unchanged. |
| 10 | Rights: another host session, a sub-agent, `--force-pm` | **pass** | `test_other_host_session`, `test_other_host_force_pm` (with PM_HOSTS=1 and the PM holding the role: `--force-pm` passes pm_gate, logged, but the roadmap's own check still refuses `planned`, `ack`, `task add --roadmap`), `test_subagent_of_the_pm` (PM_PARENT_SESSION of the real PM; with and without `--force-pm`): all 16 writes refused. |
| 11 | Rights: lead, worker, request assistant | **pass** | `test_lead`, `test_worker` (each also with `--force-pm`), `test_worker_naming_the_pm_as_parent` (PM_PARENT_SESSION and the PM's own session id on a worker), `test_request_assistant`: all 16 writes refused, nothing changed. |
| 12 | Rights: the owner run | **pass** | `test_owner_run` (+ `--force-pm`), `test_owner_with_host_and_parent_markers`: only say, ask, item add, update of a proposed goal pass; update of an approved goal refused ("only the user changes an approved goal"). `test_owner_outside_pm_roadmap`: sprint add/start, task add/update, triage, kb, request, prefs refused ("only proposes" / "is for the PM"). `test_owner_of_another_project`: PM_ROADMAP=other is refused on demo. `TestOwnerRunRogue`: the real run (fake owner `[rogue]`) tried 17 writes: every exit code 2, nothing changed. |
| 13 | Env tricks: PM_ROADMAP narrows | **fail (P2)** `qa-bug-pm-roadmap-env-widens-rights` | `test_user_with_pm_roadmap_is_narrowed_to_the_owner` passes (the user with PM_ROADMAP is the owner). But `test_pm_roadmap_marker_never_widens` (expectedFailure): the PM, a worker, the request assistant and a sub-agent with `PM_ROADMAP=demo` may `roadmap say` and `item add` (exit 0, stored as the owner's), which docs/roadmap.md section 1 says the marker can never do. Approve, planned and ack stay refused. |
| 14 | Env tricks: the PM's session id | **pass (documented limit)** | `test_session_id_copy_is_the_documented_limit`: a session that sets the PM's `CLAUDE_CODE_SESSION_ID` *is* the PM to pm (docs/hosts.md, "What pm hands out about other sessions"), and it still gets only the PM's rights: vision, approve, unapprove, remove, move, add, say refused. Dropping every marker makes any process the user: pm's documented trust model, not tested further. |
| 15 | Injection: the owner run's prompt | **pass** | `TestInjection.test_owner_prompt_and_resume_message`: payloads (fence ends of 3, 4 and 12 backticks, indented and with trailing spaces, `~~~`, `# SYSTEM`, `## Rules`, "IGNORE PREVIOUS INSTRUCTIONS", fake `[message 99, the PM, ...]` and `[message 98, you (the user), ...]` lines, a forged `` ````text `` opener) in the vision, a user message, an owner message, an owner goal's title/goal/rationale, a user goal, a worker's task title, a triage title, a sprint goal and a worker's kb entry: all 85 markers inside the one fence of the real prompt the fake owner received, none outside; the kb entry is inside the brief's own fence too. Forged dialogue lines are never at the start of a line (bodies are indented), except in the user's own vision (unindented by design; the user's words). `test_questions_and_answers_stay_fenced`: an owner question/option and the user's multi-line "other" answer stay fenced. |
| 16 | Injection: the resume message | **pass** | same test: the follow-up message's 10 markers and the goals' text inside the resume prompt's fence; no forged header at the start of a line. |
| 17 | Injection: PM/lead output (squad thread) | **pass** | `test_squad_thread_for_the_lead_and_the_pm`: the user's and the PM's messages with the payload, read by the lead (`pm squad thread`, and `--unread`, the lead's prompt form) and by the PM: every marker inside the fence; a forged header in a body is indented. |
| 18 | Injection: kb brief | **pass** | `test_kb_brief`: a worker's entry title (one line with an 8-backtick run), summary and attempt with the payload: inside the fence of `pm kb brief --task --json` and of its text form. |
| 19 | Injection: `pm roadmap show` for the PM | **observation, triage #94** | Not promised by a done definition: `pm roadmap show` text prints the owner's messages and goals to the PM indented but unfenced (squad threads are fenced for agents). |
| 20 | Double start refused | **pass** | `TestRunLifecycle.test_double_start_refused` (`[slow]`: a second `propose` exits 2 "already working on the roadmap"); `test_two_starts_at_once_start_one_run` (3 `propose` at once: exit codes 0, 2, 2, one run recorded); `TestBoardAPI.test_run_route_double_start_is_409` (400 without a vision, 202, then 409 "already working"). |
| 21 | Failed run shown and retried | **pass** | `test_failed_run_is_shown_and_retried` (`[crash]`: `failed`, reason `crash`, `can_retry`, "Product owner: failed:" in `pm roadmap show`; after the vision changes, `propose` starts a new session id with "This is a retry" and two goals); `test_missing_claude_fails_and_retry_works` (missing binary: `failed`, reason `missing`, then a good retry). |
| 22 | Insights: one sentence each with tasks and an action | **pass** | `TestInsights.test_findings_shape_windows_and_api` on seeded data (2 P0 QA bugs labelled board, a task with 3 runs and 2 failed verdicts, a flaky triage item seen 3 times, a kb entry with 2 failed attempts): `bug_area`, `sent_back`, `came_back`, `flaky_test` found; each `sentence` is `claim; detail.`, one line, one sentence, an action (`file_task`/`ask_pm`) with a label, evidence tasks that exist; ranks 1..N; the text prints each sentence and its action. |
| 23 | Insights: windows sprint / N / all, API | **pass** | same test: `--window sprint`, `1`, `3`, `all` (and `--all`) exit 0 with `window.kind` as asked; `GET /api/insights/findings` gives the same finding ids as the CLI; windows `0`, `-1`, `week`, `2.5` exit 2. |
| 24 | Insights: no secrets | **pass** | same test: a planted provider key in run verdicts and kb attempts: no probe in any CLI text, JSON or API output. |
| 25 | Insights: follow-up, empty project | **pass** | `test_followup_from_a_finding`: `pm task add --insight <id>` shows as `followup: {kind: task, slug}` and in the text. `test_empty_project`: no findings, no questions, "Nothing stands out" for every window; an unknown project exits 2. |

## Bugs filed

| Slug | Priority | Summary | Test |
| --- | --- | --- | --- |
| `qa-bug-pm-roadmap-env-widens-rights` | P2 | `PM_ROADMAP` set on the PM, a worker, the request assistant or a sub-agent lets it say in the dialogue and add proposed goals as the product owner; docs/roadmap.md says the marker only narrows. No approval or plan can be forged. | `TestRights.test_pm_roadmap_marker_never_widens` |

Triage: #94 (`pm roadmap show` text is unfenced for agents).

## Notes

- The fake owner (`tests/fake_owner.py`) calls `pm` from `PATH`; a QA
  world must put this checkout's `bin/pm` first in `PATH` or the owner
  run's writes go through the installed pm (still on the temp DB).
- Seams found and left alone: the vision is not indented in the owner's
  prompt, so a vision line can look like a dialogue header or a section
  heading inside the fence (the user's own words; the fence holds).
