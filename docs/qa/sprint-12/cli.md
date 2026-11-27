# QA Sprint 12: CLI and backend done definitions (qa-s12-cli)

- Main tested: `2f4b40a` (Merge pm/board-leftovers-6; `git -C <worktree>
  rev-parse --short main`). Branch `pm/qa-s12-cli` = `squad/qa` (QA's
  token-aware helpers, b4b0a03) with main merged in (already contained);
  only QA files changed.
- How: every check runs the worktree's `bin/pm` in a subprocess with a
  throwaway `PM_DB`, `PM_HOME` and `HOME` and throwaway git repos (the
  `S9Case`/`S10Case` fixtures); `PM_AGENT`/`CLAUDECODE` dropped from the
  child. Servers are `pm serve --port 0` or `pm serve --ensure --port 0`
  under the temp `PM_HOME`, never 8765; API writes carry the page token read
  from our own server's `<meta name="pm-write-token">`. The request
  assistant is `tests/fake_assistant.py` behind a `claude` name (or a
  missing `PM_CLAUDE_BIN` for failed requests). Board JS (sprint.js,
  feed.js / feed-rows.js / requests.js) runs in Node 18 on real API data.
  Product test modules run in child processes with temp `PM_DB`, `PM_HOME`,
  `HOME`, `TMPDIR`.
- `pm test /Users/gribeiro/projects/.pm-worktrees/servicepm/qa-s12-cli`
  (scripts/check.sh) on that tree: PASS (compile, changelog, logo, tests,
  smoke), 113.8 s, 1953 tests OK (skipped=89), run while test_cli_sprint12
  ran alongside (with its CPU burners): one FLAKY, passed on retry,
  `test_mask_gaps.Performance.test_large_single_tokens` (url-safe,
  transcript; a wall-clock ratio, 0.39 not < 0.34), filed to triage #53.

## Module results

`python3 scripts/qa/run_modules.py OUTDIR MODULE` (each module alone, cwd
the worktree; imports resolve there):

| Module | Result on 2f4b40a | Edits |
| --- | --- | --- |
| `test_cli_sprint9.py` | 61 tests, OK, 68 s | none |
| `test_cli_sprint10.py` | 46 tests, OK, 114 s | none |
| `test_cli_sprint11.py` | 35 tests, OK, 125 s (no expectedFailure left: qa-bug-inbox-sprint-change-wording's marker was removed by qa-s11-report) | none |
| `test_cli_sprint12.py` (new) | 41 tests, OK (expected failures=4, one per bug filed): 104 s alone, 138 s alongside `pm test` | first run: 10 test-side failures, all wrong expectations of mine (below), fixed; 4 turned into the filed bugs |

No test-side failure came from an intended change in the three earlier
modules; nothing to comment there. Note: `run_modules.py`'s summary line
counts "expected failures=4" as `failures=4` too (its regex matches inside
"expected failures"); the log's last line, `OK (expected failures=4)`, is
the result.

First-run corrections in test_cli_sprint12 (my expectations, not product
changes): `/api/insights` without a project is a 400, not 404; a closed
sprint's insights count only the tasks still in it (a carried task moved
on); `pm sprint update` strips the trailing newline of a stdin body; `pm
sprint show` puts "latest update" after the counts line when the sprint has
no milestone; the header buttons on `/squads` are made by inbox.js /
triage.js / requests.js, not in index.html; direction.md words the search
row rule "From 641 to 839 px"; `pm request list --open` also lists the new
(never assisted) requests; the fake hung server had to be reaped so `pm
serve --stop` does not see a zombie.

## Results: Sprint 12 tasks

Class names are in `tests/qa/test_cli_sprint12.py`.

| Task | Result | Command / steps | Notes |
| --- | --- | --- | --- |
| sprint-milestones | pass | `SprintMilestonesCli`: `pm milestone add` text ("added milestone Launch (target ...)") and JSON (every field), duplicate / case clash / reserved `-` / bad dates (`2026-02-30`, `tomorrow`) refused (exit 2, `{"error"}` both ways); `list` (open first, `--open`), `show` (sprints, per-sprint done/total, duplicates counted apart, ratio, overdue with a past target, "no sprints yet" hint); `pm sprint add --milestone` (case-insensitive, unknown milestone refuses and adds no sprint), `pm sprint set --milestone M` / `-`, errors, one `sprint_milestone` event per change and none for a no-op; `pm sprint list` grouped ("Milestone ..." then "No milestone:"), JSON `milestone` per sprint plus `milestones`; `pm sprint show` milestone line and JSON; `pm status` milestone line under the sprint line and JSON `milestone` (null without an active sprint or for a sprint in no milestone); totals agree with `pm stats --sprint all`. `update` (rename, goal, target `-` clears, nothing-changed, clashes, events); `close` refused while a sprint is open (exact message for 2 and for 1 open sprint), `--force` closes with event `{forced: true, open_sprints}`, already closed, closed milestone takes no sprint (add or set), `reopen`, close with every sprint closed needs no force; `remove` detaches sprints; `move` (top/after/before/bottom, "already there" writes nothing, next-to-itself, unknown, argparse needs one of four, open ones stay first). `SprintMilestonesApi`: `GET /api/milestones/demo` equals `pm milestone list --json`; every write without the token 403 (`X-PM-Token-Refused: missing`), with a wrong one 403 (`wrong`, not echoed), nothing written; POST add 201 / 400 with `field` (empty, taken, bad target, non-string, unknown field) / 404; update (rename + clear target, `changed`), 400 for `{}`, 404 for unknown/non-numeric id; close 409 ("Launch still has 1 open sprint: S1."), `force` must be a bool, force closes, 400 when closed; reopen; `POST /api/sprint-milestone` put/out/404 `field` sprint or milestone/400 (closed milestone, bad types); move by id (`moved`, order, 404/400 `field`, `{}` and self 400) | Observation filed to triage (#52): milestone progress (like `pm stats`) leaves a reopened duplicate out while the sprint strip and burn-up count it. The browser part is the board QA's. |
| board-insights | pass | `BoardInsightsApi`: three sprints (two closed, one active) with runs (one reworked), a duplicate, labels and priorities: `GET /api/insights?range=all` scope = the closed sprints; per sprint `tasks`, `done`, `duplicates`, `rework_tasks`, `rework_rate`, ok/finished runs equal `pm stats --sprint all --json`'s groups, `cycle.n` and `median` equal the median of stats' per-task `cycle_seconds`; first pass, done by priority, totals, label groups (overlapping, "(no label)"), slowest without duplicates or the open sprint. `pm stats --by X --json` for all five groupings has the same `sprints`, `totals`, `models`, `slowest`, `scope` and that grouping; text header and the label note; `--last 1`, `range=3`, `sprint=S3`. Errors: `range=7` 400 `field` range, unknown sprint/project 404, no project 400; `--last` without `--by`, `--by` + `--burnup`, `--sprint` + `--last`, `--last 0`, unknown sprint, `--by colour` all exit 2 | `pm stats --sprint all` includes the open sprint, Insights does not (by design: closed sprints only). |
| sprint updates (sprint-updates, earlier sprint; re-checked as asked) | pass (caveat) | `SprintUpdatesCli`: `pm sprint update` (active sprint by default, NAME, `--author you`, body from stdin or `--text -`), text "posted update #1 on S1: At risk", JSON shape and UTC `created`; `pm sprint updates` (newest first, text and JSON, "no updates on S3 yet"); `pm sprint show` `latest_update` (text and JSON, null without one); errors (empty text, empty stdin, unknown sprint, no active sprint, bad `--health`, missing `--health`); events. `pm sprint close` posts the retro as an update: off-track ("Sprint closed: 1 done, 2 carried over to S2, 1 blocked."), at risk ("1 carried over (unscheduled)"), on track; keeps an update posted in the last 5 minutes (JSON `update: null`, text "update: kept the one posted in the last 5 minutes"). SKILL.md names `pm sprint update`. `SprintUpdatesApi`: GET project / sprint lists equal the CLI; POST 201 as `you`, 400 `field` health/body (bad health, blank, over 16 KiB), unknown field 400, unknown sprint 404, no token 403; DELETE of the PM's 403, wrong sprint / unknown / non-numeric id 404, no token 403, own update deleted (event logged) | Caveat: the old done definition says "pm sprint show lists them"; `pm sprint show` shows the latest only and `pm sprint updates` lists them all. |
| board-leftovers-5 | pass | Its seven sub-tasks (rows below) on main; `ProductTestsOfTheSprint` runs test_board_leftovers_5, test_board_leftovers_6, test_insights and test_sprint_updates in a child process: OK (Chrome classes skipped) | |
| plugin-reserved-keys | pass | `PluginReservedKeysAndPages`: `GET /api/plugins` `reserved_keys`: I lists "On a card" (the pinned peek), 1-5, c f g s t u x are reserved, G keys i n s t. A user plugin declaring `i`, `g n`, `y`, `g y` and calling `board.shortcut({key: "s"})` in its module: `pm plugin doctor` exit 1 with three `key_clash` problems (I, G then N "Open Insights", S from the module), none for Y; text "problem: qakeys (user): key_clash: key I is the board's"; the shipped `hello` example has no problem; `provides.keys` with `Y` / `ctrl+k` refused at `pm plugin add` ("is not a lower-case letter") | The peek's "0s" item: test_board_leftovers_5 `TestPeekZeroSeconds` (Node) passes in `ProductTestsOfTheSprint`. |
| carried-over-reopened-duplicates | pass | `CarriedOverReopenedDuplicates`: real closed sprint S1 (a done, b a duplicate reopened, c open, d a done duplicate) closed with `--carry-to S2` (retro carried b, c): sprint.js `carriedOver()` in Node on `/api/sprints` + `/api/tasks` = 2 (b counts), `countTasks()` of S2 = 2; c then closed as a duplicate: 1 and 1; the burn-up's scope of S2 equals the strip's count | |
| flaky-serve-stale-restart | pass | `FlakyServeStale`: `test_serve_stale.TestEnsureRestartsStale.test_text_output_says_restarted` 10 times in one process: 10 OK; again with one `while True: pass` per CPU running: 10 OK; the module's last run (both again) was alongside `pm test` | Same for `TestStatusStale.test_status_reports_stale` (insights-milestones-leftovers item 8). |
| requests-count-stops-at-50 | pass, 1 bug (P2) | `RequestsCountPast50`: 2 requests with `--no-assistant`, then 54 whose assistant can't start (missing `PM_CLAUDE_BIN`): `GET /api/requests` has the newest 50 (ids 56..7, all failed), `older` = `{count: 6, need_you: 4}`; rows needing you + `older.need_you` = 54 = the Inbox's Waiting request items; `pm request list --open` lists all 56; requests.js adds `older.need_you`. 1 request: `older` zero; unknown project 404 `field` project | **qa-bug-request-list-stops-at-50** (P2): the panel's "pm request list shows them all." is not true: `pm request list` stops at 50 too, silently; `test_pm_request_list_shows_them_all` (expectedFailure). |
| insights-milestones-leftovers | pass | Item 3: `PUT /api/prefs` `board.insights` `{range, by}` refused without the token (403), saved with it, read back by `GET /api/prefs` and `pm prefs get`; insights.js uses that pref and no local/sessionStorage. Item 5: test_board_leftovers_5 `TestMostReworkNamesARealGroup` (Node) in `ProductTestsOfTheSprint`. Item 6: README "has six sections", no "four sections". Item 7: `POST /api/sprint-milestone` (`SprintMilestonesApi`). Item 8: `TestStatusStale.test_status_reports_stale` 10x alone and under load (`FlakyServeStale`). Item 2: board-leftovers-6's plugin pages (below) | Items 1 and 4 (header, the cycle axis drawing) are the board QA's; 4's `cycleTop()` runs in the product test. |
| tablet-header-leftovers (non-UI parts) | pass | `ServedBoardHtml.test_tablet_header_assets`: theme.js is a classic script in `<head>` and sets `activity-rail-hidden` (item 5); the hidden `<select id="project">` stays in the page; project-picker.js, filters-order.js and combobox.js are served and imported by `/modules.js` (items 1, 2); scripts/board_shots.py starts Chrome with `--window-size=1280,800` (item 4); direction.md says the search row is two lines from 641 to 839 px (item 3, board-leftovers-6 item 6) | Layout and focus order are the board QA's. |
| qa-bug-squads-direct-load-no-inbox | pass (served side) | `ServedBoardHtml.test_squads_page_has_the_header_buttons`: `/squads?project=demo`, `/squads` and `/squad/web?project=demo` serve byte-for-byte the board page (same token); `/modules.js` imports inbox.js, triage.js, requests.js, which make `#inbox-open`, `#triage-open`, `#requests-toggle`; served poll.js has the fix `state.ready = true; ui.render();` | The buttons are built in the browser, so whether they show is the board QA's check. |
| qa-fixes-s11-a: qa-bug-inbox-sprint-change-wording | pass | `InboxWordsLikeTheFeed.test_every_sprint_change_reads_the_same`: sprint changes none -> "Sprint 1", "Sprint 2" -> none, "S1" -> "S2" and one with a priority change, each on a task sent to you: every event under every `/api/inbox` item has feed.js `describeEvent()`'s sentence (Node); no "sprint Sprint" anywhere; names without the word keep it ("sprint S1 → S2"). test_cli_sprint11's `test_a_sprint_change_reads_the_same_in_the_inbox` passes too | |
| board-leftovers-6 | pass, 3 bugs (P2) | Landed on main (2f4b40a). Item 1 (plugin pages): `PluginReservedKeysAndPages.test_pages_served_listed_and_clashes`: a plugin declaring `/qa-page` and `/inbox`, another `/qa-page`: `pm plugin doctor` `page_clash` for `/inbox` and a problem for the second plugin's `/qa-page`; `/api/plugins` lists `pages: ["/qa-page"]` for the first only; `/qa-page` and `/qa-page/` serve the board page with a token, `/inbox` stays the board's, an unknown page 404, a disabled plugin's page 404. Item 2 (milestone move): CLI and API above. Item 4: `ServeEnsureAndToken.test_status_on_a_hung_server_is_quick`: a recorded process that is a "pm serve" and accepts but never answers: `pm serve --status --json` `{running: true, answering: false}` in under 6 s (about 1 s), the exact text, the record kept; `--stop` stops it. Item 5: `InboxWordsLikeTheFeed`: the close's note has `via: close`, no feed row, worded "The PM closed request N" in feed.js and the Inbox; closing with a new status (declined) gives one "closed" row, no "The PM replied" in any row. Item 6: direction.md (above). Items 3 and 7 (Tab order, durShort) are board / Node: test_board_leftovers_6 passes in `ProductTestsOfTheSprint` | **qa-bug-request-close-no-feed-row** (P2): `pm request close N --status planned` on a request the assistant already planned logs no request_update, so the feed has no row for the close at all; **qa-bug-inbox-close-says-pm-replied** (P2): the Inbox item still reads "Request 1 closed. The PM replied" (pm_heard counts the note); **qa-bug-readme-milestones-reorder** (P2): README still says "Milestones can't be reordered yet." and its API table has no `.../move`. |
| write token, from the CLI side | pass | `ServeEnsureAndToken.test_ensure_status_stop_and_the_token`: `--status` before (text "pm: board server not running", JSON running/answering false); `--ensure --port 0 --json` (not 8765, reused false), again (reused, same pid), text prints the URL; `--status --json` running, answering, not stale, build, text line; the page token is only in the page: not in `/api/info` (`{pid, db, url, build}`), serve.json or serve.log; a POST without it 403 "missing" (message says to use pm), with it 201 and the task is in the CLI; `pm merge m1` with the server recorded: `board` = `{restarted: false, url, reason: null}` (its checks are GETs); `--stop --json` stopped, record removed, second `--stop` "no board server running"; a new server has a new token and the old one is refused ("wrong"). Bad `--host 0.0.0.0`, `--port 70000`, `--ensure --status` refused. No CLI command writes to a server: the only HTTP the CLI does is `server._probe` (GET `/api/info`, `/api/projects`), used by `pm serve --ensure/--status/--stop` and `pm merge` / `pm squad integrate`'s board refresh | Token attacks are qa-s12-security's. |
| qa-sprint-11, qa-s11-security, qa-s11-cli, qa-s11-board-core, qa-s11-board-pages, qa-s11-report | pass (CLI modules) | QA itself: their CLI modules re-run in full on 2f4b40a (table above): test_cli_sprint9/10/11 all OK, no marker left to remove | The board and security modules are re-run by qa-s12-board-core / board-pages / security. |

Tally: 14 rows, all pass (one with a caveat); 4 bugs filed (all P2, none
breaks a done definition); 2 triage items (an observation and a flaky
test).

## Bugs filed

| Slug | Priority | Task | What |
| --- | --- | --- | --- |
| qa-bug-request-list-stops-at-50 | P2 | requests-count-stops-at-50 | `pm request list` stops at the newest 50 with no note, while the Requests panel says it "shows them all" |
| qa-bug-request-close-no-feed-row | P2 | board-leftovers-6 (request close note) | Closing a request in the status it already has (planned) leaves no Activity row at all |
| qa-bug-inbox-close-says-pm-replied | P2 | board-leftovers-6 (request close note) | The Inbox item of a closed request still says "The PM replied" |
| qa-bug-readme-milestones-reorder | P2 | board-leftovers-6 (milestone move) | README says milestones can't be reordered; the move route is not in its API table |

## Triage items filed

| # | Item |
| --- | --- |
| 52 | Milestone progress and `pm stats` leave a reopened duplicate out; the sprint strip and the burn-up count it |
| 53 | Flaky test: `test_mask_gaps.Performance.test_large_single_tokens` (url-safe, transcript), failed once under load in `pm test` |

## Not covered / caveats

- Browser rendering (sprint strip milestone line, picker groups, Insights
  charts, Settings > Milestones, header buttons on /squads, plugin page
  "Loading…") is the board QA's.
- The hung-server case uses a stand-in process (named `pm`, run with
  `serve`, accepting and never answering), not a real stuck `pm serve`.
- `--ensure`'s restart of a stale server is covered by the product tests
  (`test_serve_stale`, run 20x above), not by a code change here.
