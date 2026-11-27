# QA Sprint 13: CLI re-test, pm request list and close, duplicate counts (qa-s13-cli)

- Main tested: `3040580` (Merge pm/board-fixes-s12; contains cli-fixes-s12
  `53e8080` and board-leftovers-6 `2f4b40a`). Branch `pm/qa-s13-cli` from
  main; only QA files changed.
- How: as Sprint 12. Every check runs the worktree's `bin/pm` in a
  subprocess with a throwaway `PM_DB`, `PM_HOME`, `HOME` and git repo (the
  `S10Case` fixture). Servers are `pm serve --port 0` on that DB, never
  8765, and API writes carry our own server's page token. The request
  assistant is `tests/fake_assistant.py` behind a `claude` name. Board JS
  (feed.js / feed-rows.js / requests.js through
  `tests/test_board_leftovers_4.run_feed`, sprint.js `countTasks()` /
  `carriedOver()`, insights-geom.js `durShort()`) runs in Node on real
  `/api/events`, `/api/tasks` and `/api/sprints` data.
- New module: `tests/qa/test_cli_sprint13.py`.
- `pm test /Users/gribeiro/projects/.pm-worktrees/servicepm/qa-s13-cli`
  (scripts/check.sh): PASS (compile, changelog, logo, tests, smoke),
  181.7 s, with test_cli_sprint13 running alongside (it took 324 s then,
  104 s alone).

## Module results

`python3 scripts/qa/run_modules.py OUTDIR MODULE` (each module alone, cwd
the worktree). The summary line's `failures=` also counts expected failures
(a known quirk of its regex). The log's last line is the result.

| Module | Result on 3040580 | Edits |
| --- | --- | --- |
| `test_cli_sprint9.py` | 61 tests, OK, 136 s | none |
| `test_cli_sprint10.py` | 46 tests, OK, 289 s | none |
| `test_cli_sprint11.py` | first run 35 tests, 2 errors; after the edit 35 tests, OK, 82 s | 2 tests updated for an intended change (below) |
| `test_cli_sprint12.py` | 41 tests, OK, no expected failures left, 107 s | 4 `expectedFailure` markers removed (below) |
| `test_cli_sprint13.py` (new) | 15 tests, OK (expected failures=1, the bug filed), 104 s | first runs: 4 wrong expectations of mine, fixed (below) |

**Sprint 11 edits.** `RequestsWaitingOnPm.test_filed_tasks_closed_without_a_reply`
and `.test_failed_assistant_stays_open_until_closed` read the close note
("Closed as planned." / "Closed as declined.") from `pm_replies`.
cli-fixes-s12 (d6199b6, qa-bug-inbox-close-says-pm-replied) took the note
out of `pm_replies` on purpose: it is not a reply. It stays in `messages`
as kind `close`. Both tests now check that `pm_replies` is empty and that
the note is in `messages` as kind `close`.

**Sprint 12 tidy.** The markers were removed from
`RequestsCountPast50.test_pm_request_list_shows_them_all`,
`InboxWordsLikeTheFeed.test_inbox_item_of_a_closed_request_says_no_reply`,
`.test_request_close_with_the_same_status_has_a_row` and
`ReadmeMilestones.test_readme_says_milestones_can_be_reordered`. Their
comments now name cli-fixes-s12 (53e8080). All four pass on main.
`SprintMilestonesCli.test_sprints_progress_status_and_duplicates`
(done-duplicate counts) still passes under the new rule.

**My first-run errors in test_cli_sprint13.** (1) I took the Requests
panel's "K need you" to mean "waiting on the PM". It counts requests that
wait on the user's answer or failed (requests.js `attention()`). (2) `pm
sprint show`'s counts line is not line 2 when the sprint has a milestone.
(3) My expected totals for the duplicate scenario were off by one, because
h was already open before it became a duplicate. (4) `pm milestone show`
says "1 task" in the singular, and `pm status` lists its lane counts
blocked-first.

## Fixed bugs, re-tested on main

Class names are in `tests/qa/test_cli_sprint13.py` unless noted.

| Bug | Result | How |
| --- | --- | --- |
| qa-bug-request-list-stops-at-50 | pass | `RetestFixedBugs.test_request_list_stops_at_50`: 52 requests `--no-assistant`. `pm request list --json` has 52 and `more: 0`. The text has 52 `#N` rows and no "not listed" line. `/api/requests` gives 50 plus `older.count` 2, which makes 52, so the panel's "pm request list shows them all." is true. Also `test_cli_sprint12::RequestsCountPast50::test_pm_request_list_shows_them_all`, now unmarked. |
| qa-bug-request-close-no-feed-row | pass | `RetestFixedBugs.test_request_close_no_feed_row`: the fake assistant files a task (status planned), then `pm request close 1 --status planned`. `/api/events` through feed.js shows exactly one row, "Request 1 closed as planned", from `request_update` with `via: close`. No "The PM replied". Also the s12 test, now unmarked. |
| qa-bug-inbox-close-says-pm-replied | pass | `RetestFixedBugs.test_inbox_close_says_pm_replied`: the request is planned, then closed `--status declined`. In `/api/inbox` item `request:1`, neither the summary nor any event says "The PM replied", and `pm_heard` is null. `pm request show` has `pm_heard` null, `pm_replies` `[]`, and the note in the thread as kind `close` (also in the text view). Also the s12 test, now unmarked. |
| qa-bug-readme-milestones-reorder | pass | `RetestFixedBugs.test_readme_milestones_reorder`: README no longer says "can't be reordered". It names Move up / Move down, `/api/milestones/<project>/<id>/move` and `pm milestone move NAME`. Also the s12 test, now unmarked. |
| reopened-duplicate-in-milestone-progress | pass | `RetestFixedBugs.test_reopened_duplicate_in_milestone_progress`: with a reopened duplicate in the milestone's sprint, the milestone line (`tasks` 1 of 3, duplicates 0), the strip (`countTasks` 1/3) and `pm stats` (3, 1, 0) agree. The full matrix is under "Duplicate counts" below. |
| activity-feed-pm-request-close-on-a-waiting-requ (board-leftovers-6) | pass | `RetestFixedBugs.test_close_on_a_waiting_request_one_row`: a request waiting on the PM, `pm request close --status planned`. The feed has one row, "Request 1 closed as planned" (plus the request's own add row), not two. |
| leftovers-from-board-leftovers-5 (board-leftovers-6) | pass (CLI items) | Item 5: `RetestFixedBugs.test_leftovers_dur_short_in_days`, where `durShort()` in Node gives 216 h as "9d", 9 d 3 h as "9d 3h", 48 h as "2d" and 24 h as "24h". Items 2 and 4 pass in the test_cli_sprint12 re-run (`SprintMilestonesCli.test_remove_and_move`, `SprintMilestonesApi.test_close_reopen_move_and_sprint_milestone`, `ServeEnsureAndToken.test_status_on_a_hung_server_is_quick`). Items 1, 3 and 6 are the board's (qa-s13-board). |

## Regressions: pm request list

`RequestList.test_counts_0_1_50_51_120` (one DB that grows): **pass**.

- 0 requests: `--json` `requests: []`, `more: 0`. The text says "no
  requests". `--waiting` says "no requests waiting on the PM".
- 1, 50, 51, 120: every request is listed, newest first, ids contiguous,
  and the text has one `#N` row each, with no "not listed" line. `--waiting`
  equals `--open` (`open` and `waiting` both true) and lists all n.
- `--limit 50` at 120: the newest 50 (120..71), `more: 70`, and the text
  ends "70 older requests not listed: raise --limit (now 50) or drop it to
  list them all." `--limit 119` says "1 older request not listed".
  `--limit 120` and `--limit 500` give `more: 0`. `--limit 0` is refused
  ("at least 1"), `--waiting --limit 5` is refused ("doesn't go with
  --open"), and `--limit x` is an argparse error.
- `--status declined` lists exactly the closed-declined ones, newest
  first. With `--limit 1` it gives one plus `more: 1`. `--status new` gives
  116, and `--status working` says "no requests". `--status` with
  `--waiting` is an argparse error. Closed requests leave `--waiting`.
- Board: `/api/requests` holds the CLI's newest 50 (same ids). `older.count`
  is 70, and 50 + 70 is the CLI's 120. `older.need_you` equals the rows past
  the 50 in the CLI list whose phase is waiting or failed. So the panel line
  "N older requests not listed (K need you). pm request list shows them
  all." is true.

## Regressions: pm request close

`RequestClose` (feed.js in Node on `/api/events`, `/api/inbox`):
**pass**, 4 tests.

| Case | Feed rows (inFeed) | "The PM replied" | Inbox item / `pm request show` |
| --- | --- | --- | --- |
| waiting (`--no-assistant`), `--status planned` / `declined` / `answered` | one: "Request N closed as planned" / "Request N closed" / "Request N closed as answered" | none | summary without it, `pm_heard` null, `pm_replied` false, not waiting |
| acked first (`pm request ack`, not waiting), each status | one close row | one (the ack, which is a reply) | summary ends "The PM replied", `pm_heard` replied |
| already in the status: assistant-planned closed `planned`; `[instruction]` request closed in the status it had | one close row | none | no "The PM replied" |
| closed twice (`declined`, `declined`) | two rows, one per command ("Request N closed" twice) | none | one close note in the thread (the second close finds it not waiting) |
| `declined` then `answered` | "Request N closed", "Request N closed as answered" | none | |
| `--task t1 --task t2 --task t1` | one row: "Request N closed as planned, 2 tasks linked" | none | `task_slugs` `[t1, t2]` (no repeat) |
| reply then close (`pm request reply`, then `close --status planned`) | one reply row, one close row | exactly one (the real reply) | no close note (the reply had already stopped it waiting), `pm_heard` replied, `pm_replies` the reply only, summary ends "The PM replied" |
| unknown id `999`, `abc`, `0`; `--task nope`; `--status new` | none | | exit non-zero, `{"error"}` naming the id or slug, "pm: error:" with no traceback. `--status new` is an argparse error. No event written by any refusal. |

Every Inbox event's summary equals its feed sentence (feed.js
`describeEvent`).

Note: a second close of an already-closed request gives a second identical
row. That is "one row per close" as cli-fixes-s12 defines it (`via: close`
always logs), so I did not file it.

## Duplicate counts: every counter

`DuplicateCounts.test_open_done_reopened_moved`: **pass**.
`.test_pm_status_head_agrees_with_its_milestone_line`: **expected
failure** (bug below).

Scenario: milestones M1 and M2. S1 (M1, active), S2 (M2), S3 (no
milestone). Tasks a..h in S1: a done; b, d, g done duplicates (d is a
duplicate of the open c); c, e, f, h open. Each cell is total / done /
duplicates. "=" means every counter in the first group agreed (all
checked):

| Step | Sprint | pm sprint show (json, text) / pm sprint list (json, text) / pm stats --sprint / /api/insights?sprint= / milestone sprint row / sprint.js countTasks | milestone show / list `tasks` |
| --- | --- | --- | --- |
| start | S1 | = 5 / 1 / 3 ("1 done, 3 duplicates left out") | M1 5 / 1 / 3; burn-up S1 scope 5, completed 1 |
| b reopened; h made a duplicate then reopened | S1 | = 6 / 1 / 2 | M1 6 / 1 / 2 |
| done duplicate d and reopened b moved to S2 | S1 / S2 | = 5 / 1 / 1; = 1 / 0 / 1 | M1 5 / 1 / 1; M2 1 / 0 / 1 |
| S2 moved to milestone M1 | | | M1 6 / 1 / 2; M2 0 / 0 / 0 |
| b moved to done again (a done duplicate again) | S2 | = 0 / 0 / 2 | M1 5 / 1 / 3 |
| `pm sprint close S1 --carry-to S2` | S1 (closed) | = 1 / 1 / 1; strip carried 4 | retro: done [a], carried [c, e, f, h], duplicates [g], text "Closed as duplicates: g"; burn-up S1 scope 5 = strip 1 + 4 carried = retro done + carried; completed 1 = retro done; `/api/insights?range=all` S1 1 / 1 / 1 |
| after the carry | S2 | = 4 / 0 / 2 | M1 5 / 1 / 3; burn-up S2 (started) scope 4 |
| g (done duplicate in closed S1) reopened | S1 | = 2 / 1 / 0 | M1 6 / 1 / 2; stored retro still duplicates [g]; burn-up S1 scope 6 (= strip 2 + 4), completed 2 |
| g moved to S3 | S3 | = 1 / 0 / 0 (no milestone row) | M1 5 / 1 / 2 |

Where counters differ, they differ by a documented rule, except `pm status`:

- **Closed sprint, strip vs the rest.** The strip adds the carried-over
  tasks (sprint.js `carriedOver()`). `pm sprint show`, `pm stats`,
  Insights and milestone progress count the tasks in the sprint now.
  Documented in sprint.js and in milestones.py ("each task counts once,
  where it is now").
- **Retro.** Stored at the close; it does not follow later reopens.
- **Burn-up of a closed sprint.** It is as of the close, so its completed
  count differs from the strip's done once a task is reopened. One edge
  case: after the close, a reopened done duplicate counts in the burn-up as
  completed at the close (2), while that close's retro says 1 done plus
  duplicate g. burnup.py filters history by the task's duplicate status
  now. Each module documents its own rule, so I sent this to triage as an
  observation (#58), not as a bug.
- **pm status.** It counts lanes: every done task in Done, done duplicates
  included (S1: total 8, "4 done"). Its own milestone line says "1 of 5
  tasks done (20%)", and nothing says why they differ. README's one-rule
  list does not name `pm status`. Filed: qa-bug-status-counts-done-duplicates.

## Bugs filed

| Slug | Priority | Test |
| --- | --- | --- |
| qa-bug-status-counts-done-duplicates | P2 | `tests/qa/test_cli_sprint13.py::DuplicateCounts::test_pm_status_head_agrees_with_its_milestone_line` (expectedFailure) |

To triage: #58 (the burn-up of a closed sprint counts a duplicate reopened
after the close as completed at the close; observation).

No P0: every delivered task's done definition holds.
