# QA Sprint 11: CLI and backend done definitions (qa-s11-cli)

- Main tested: `41ed064` (Merge pm/mask-agent-text-on-board; `git -C
  <worktree> rev-parse --short main`). Branch `pm/qa-s11-cli` = main plus
  the QA files only; no product file changed.
- `pm test /Users/gribeiro/projects/.pm-worktrees/servicepm/qa-s11-cli`
  (scripts/check.sh) on that tree: PASS (compile, changelog, logo, tests,
  smoke), 175.9 s, with test_cli_sprint10 and test_cli_sprint11 running
  alongside.
- Full CLI modules on that tree (`python3 -m unittest discover -s
  tests/qa -t <worktree> -p MODULE`):

| Module | First run on 41ed064 | After this pass |
| --- | --- | --- |
| `test_cli_sprint9.py` | 61 tests, OK, 170 s | unchanged (no edits needed) |
| `test_cli_sprint10.py` | 46 tests, OK, 223 s (no expectedFailure left: all three Sprint 10 markers were removed by qa-s10-report) | 46 tests, OK, 369 s (with the badge assertions added; under load) |
| `test_cli_sprint11.py` (new) | 35 tests: 1 test-side failure (the old-route scan found this report quoting the routes; QA's own files now left out) | 35 tests, OK (expected failures=1: qa-bug-inbox-sprint-change-wording), 201 s |

- How: every check runs the worktree's `bin/pm` in a subprocess with a
  throwaway `PM_DB`, `PM_HOME` and `HOME` and throwaway git repos (the
  `S9Case`/`S10Case` fixtures); `PM_AGENT`/`CLAUDECODE` dropped from the
  child. The request assistant is `tests/fake_assistant.py` behind a
  `claude` name with a `pm` shim on `PATH`. Servers are `pm serve --port
  0`, never 8765. Board JS (feed.js / feed-rows.js / sprint.js) runs in
  Node on real API data, through the product test's own runner
  (`tests/test_board_leftovers_4.run_feed`). Product test modules
  (test_board_settings, test_plugin_builtin, test_merge_lock,
  test_logo_from_tokens) run in child processes with temp `PM_DB`,
  `PM_HOME`, `HOME`, `TMPDIR`; the logo check runs on a temp copy of
  scripts/logo.py, contrast_check.py, app.css, css/ and the four SVGs.
- Inbox badge (PM decision on `qa-bug-inbox-badge-counts-waiting-only`,
  comment #24: the badge counts only what waits on the user): every
  CLI/API inbox test in `test_cli_sprint10.py` now asserts it.
  `test_sections_rollups_and_summary` (API and `pm inbox --json`:
  `waiting` = `needs_you` = 3 while `unread` = 8; text header "3 waiting
  on you, 8 unread"), `test_comments_do_not_count_as_unread` (read-all and
  new comments leave the badge at 3), `test_a_new_merge_makes_a_read_rollup_unread`
  (an unread roll-up: badge 0), `test_empty_sections_are_left_out` (badge
  0 with an unread roll-up), `test_badge_counts_what_waits_on_you`
  (reading a Waiting item keeps it at 3, unread 8 -> 7; moving the task to
  done lowers it to 2, API and CLI). Each assertion has a comment naming
  the decision.

## Results: Sprint 11 tasks

Class names are in `tests/qa/test_cli_sprint11.py`.

| Task | Result | Command / steps | Notes |
| --- | --- | --- | --- |
| the-pm-can-miss-board-requests-the-assistant-alr | pass | `RequestsWaitingOnPm`: **filed tasks**: `pm request add "Rename the Done lane"` with the fake assistant -> status planned, still in `pm request list --open` (and `--waiting`, same rows) with "1 task filed, not acknowledged", text "waiting on the PM since"; `pm status --json` `requests_waiting_on_pm` = `requests_waiting` = {count 1, ids [N]}, `from_user_unstarted` = the filed task, text "Requests waiting on the PM: #N", `pm orient --json` too; `pm request reply` -> list empty ("no requests waiting on the PM"), count 0, `pm_heard` replied; a `run start` drops it from `from_user_unstarted`. Same with `pm request close --status planned` and no reply ("Closed as planned" written). **Question answered**: `--no-assistant` + `pm request result --data '{"answer": ...}'` -> answered, open with "answered by the assistant, not acknowledged", `pm request ack` clears it. **Failed**: fake assistant `[crash]` -> open with "assistant failed (...)", `close --status declined` clears it ("Closed as declined."). SKILL.md Autonomy rules: re-read "including `requests_waiting`", `pm request list --waiting`, `from_user_unstarted`, `from-user`, `pm request reply`; no `request list --open` left. `pm task lint`: a sub-task without its own definition under a parent with one passes (exit 0, "1 task OK"), under a parent without one fails ("no done definition") | |
| merge-shows-flaky | pass | `MergeShowsFlaky`, project test_cmd prints `FLAKY: tests.test_x.T.test_y :: AssertionError: boom` (twice) and passes: `pm merge a --json` `flaky` = [{test, error}] (one per test id), `flaky_triage` created; one triage item "Flaky test: ..." labels flaky + test, "Seen 1 time"; next `pm merge b` (text) prints "warning: flaky test ... (failed, then passed on a retry): AssertionError: boom" and "already in triage as #N (seen 2 times)", still one item, "Seen 2 times"; a batch merge (c, e) reports it and bumps to 3; `--no-triage` shows it and bumps nothing; `--into squad/web` and `pm squad integrate web` report it, still one item; after `pm triage accept`, the next merge comments on the task (action commented, no new item); a test_cmd with no FLAKY lines: no `flaky` key, no item | |
| plugins-doc-freeze | pass (caveat) | `PluginsDocFreeze`: every repo path named in docs/plugins/design.md (about 65 names; list them with `python3 scripts/qa/s11_cli_docpaths.py docs/plugins/design.md`) exists except 7 that the doc names on purpose as gone: section 9.1's "was" column (6 files moved by plugins-builtin) and section 9.2 "The plan, as first written" (`tests/test_plugin_builtin_<name>.py`, planned, not written); the test pins that list and their sections. Section 11's two code blocks equal `examples/plugins/freeze/pm-plugin.json` and `plugin.py` byte for byte, it points to `examples/plugins/hello/`, names `PM_PLUGIN_TRUST=1`, no "test-only kernel flag" left; `tests/test_plugin_example_freeze.py` exists. The section 11 session run for real: `pm plugin add examples/plugins/freeze --enable`, `pm freeze on --reason "release candidate"` -> "demo is frozen: release candidate", `pm merge` refused ("merge refused by plugin freeze: demo is frozen (release candidate); run `pm freeze off` to thaw", exit 2 both ways, task stays in progress), `pm freeze off`, merge passes | Caveat: read literally ("every path named exists") the 7 historical names fail; they describe moved files, so counted as pass. |
| stale-burnup-code-paths | pass (caveat) | `StaleBurnupCodePaths`: a walk of the repo for `/api/burnup` and `/api/code` (word-bounded): outside CHANGELOG.md and changes/ (and QA's own
docs/qa, tests/qa, which quote the done definition) only docs/plugins/design.md 9.1 / 9.2 (the "was" table, "No legacy aliases", the first plan) and tests/test_plugin_builtin.py (checks the old routes are 404); none in pmtool/burnup.py, gitlinks.py, server.py or README.md; README names `/api/x/burnup` and its docs/plugins/ line lists authoring.md (no "later, authoring.md") | Same caveat: the remaining hits are history or tests of the removal. |
| logo-from-tokens | pass | `LogoFromTokens`: `scripts/logo.py --check` on the repo: "ok: 4 logo files match the tokens"; check.sh has `run_step logo step_logo` (`python3 scripts/logo.py --check`). On a **temp copy**: the product test tests/test_logo_from_tokens.py passes as copied; a hand edit of the copied logo-light.svg makes it fail (`test_committed_files_are_the_generated_ones`: "logo-light.svg differs from scripts/logo.py's output") and `--check` exit 1 ("shapes or markup differ"); changing the copy's `--accent` to `light-dark(#336699, #994433)`: `--check` exit 1 ("tokens give ..."), the product test fails, `--write` rewrites all four (favicon/logo/logo-light carry #369, logo/logo-dark #943, logo-light not #943), then `--check` and the product test's file/repo checks pass | |
| plugin-test-depends-on-test-order-touch-header-w (part 1) | pass | `PluginTestOrder`: `python3 -m unittest -v test_board_settings test_plugin_builtin.TestCliCost` in one process (cwd tests/, temp DB/HOME): every test_plugin_builtin test ok, including `test_a_builtin_with_a_command_still_does`; the same with the whole test_plugin_builtin module after test_board_settings | Only the plugin tests' results count: in one run test_board_settings' own Chrome test `TestKeyStaysSecretInBrowser.test_key_reaches_only_its_put` timed out (CDP recv) with a temp HOME while other suites ran; not this item. Part 2 (touch header) is the board QA's. |
| docs-squads-spike-md-says-background-agents-keep | pass | `DocsSquadsSpike`: docs/squads-spike.md ends with "## What real runs showed (2026-11-26 to 27)" (session ended with the turn, nothing re-invoked the lead, workers died with it, leads now use **foreground** Agent calls, never `run_in_background`, `ended_early`); a "**Corrected 2026-11-27:**" note with the anchor link follows both claims (section 1 "more than one `result`", section 3 "do keep the `-p` process alive"); README, docs/squad-live-dogfood.md and SKILL.md never say a background worker wakes or keeps the lead | |
| more-activity-feed-noise-and-the-inbox-wording-d (feed/API) | **fail** (P2 bug filed) | `FeedNoiseAndInboxWording`, real events from `/api/events` through feed.js `inFeed()` / `describeEvent()` in Node: `pm triage accept` logs task_add with `via: triage_accept` and gets one row (triage_accept), no "Added" row; `pm triage duplicate` gets one row, its comment_add (`via: triage_duplicate`) none; a plain task_add and a plain comment keep their rows. With a bare `origin` and `pm project set --auto-push`: a pushed merge logs `push` (no row), a push to a gone remote logs `push_failed` (one row), `pm gc --apply` logs `gc` (no row), both merges keep their rows, `pm log` keeps push and gc. Inbox wording: every event listed under an `/api/inbox` item (review, sent to you, failed run, QA bug, merge roll-up, requests filed / replied / answered / closed) has the same sentence as describeEvent(); `inbox_feed.request_update_text()` equals the feed's text for every real request_update | **qa-bug-inbox-sprint-change-wording** (P2): a sprint change reads "sprint Sprint 1 → Sprint 2" in the Inbox but "Sprint 1 → Sprint 2" in the feed (inbox_feed.change_list has no copy of feed.js's sprint case); `test_a_sprint_change_reads_the_same_in_the_inbox` (expectedFailure). The request wording the item named agrees. |
| leftovers-from-the-first-qa-fix-batch (items 2, 4) | pass | `LeftoversFirstQaFixBatch`: (2) `pm sprint add "Sprint 9"` -> "added Sprint 9 (planned)", `pm sprint add S2` -> "added sprint S2 (planned)", "sprint 10" never "sprint sprint"; (4) sprint S1 with a, b, c, d: a done, b a done duplicate of a, c a duplicate of a moved back to backlog (still `duplicate_of` a): sprint.js `countTasks()` in Node on `/api/tasks` = 3 total, 1 done, `GET /api/x/burnup?project=demo&sprint=S1` totals scope 3, completed 1; c done again: both 2 | Triage #43 (observation): sprint.js `carriedOver()` still leaves out every duplicate, reopened or not. |
| inbox-follow-ups (API, item 1) | pass | `InboxFollowUps`: a parent labelled qa + bug with a qa+bug sub-task, and a lone qa+bug task: `/api/inbox` and `pm inbox --json` list "QA bug filed" for the two leaves only, the text never "QA bug filed: QA fixes"; a sub-task added later under the lone bug moves the item to the new leaf | Items 2 and 3 are board-side / for the user. |
| repo-leftovers-4 (every item) | pass | Its four sub-tasks: plugins-doc-freeze, stale-burnup-code-paths, docs-squads-spike-md-says-background-agents-keep (rows above) and qa-bug-serial-tests-run-qa-suite (re-test below) | |
| flaky-merge-lock-wait | pass | `FlakyMergeLockWait`: `test_merge_lock.SameTargetTest.test_wait_gives_up_then_waits_for_release` 10 times in one process while the other QA suites and `pm test` ran: 10 OK; the holder now waits on `waiting.wait(...)`, signalled from a patched `merge_train._say`, with no `time.sleep` in the test | |

## Results: bugs re-tested

| Bug | Result | Command / steps | Notes |
| --- | --- | --- | --- |
| qa-bug-inbox-limit-not-validated | pass (fixed) | `InboxLimitRetest`: `pm inbox --limit 0` / `-1`: exit 2 both ways with "--limit must be at least 1"; `--limit 1` gives 1 item; `GET /api/inbox?limit=0` / `-1`: 400 "limit must be >= 1" (it clamped to 1 when the bug was filed); `pm inbox --unread` after reading the only Waiting item says "1 waiting on you" and no longer "Nothing is waiting on you." | test_cli_sprint10 `test_limit_must_be_positive` also passes (marker removed by qa-s10-report). |
| qa-bug-serial-tests-run-qa-suite | pass (fixed) | `SerialPlanRetest`: scripts/run_tests.py's `main()` with `run_unit` stubbed (no test runs): `--serial` is one unit whose modules are the parallel plan's (`-j 4`), less 2 test*.py helpers with no tests (testcase_shadow, test_plugin_support), no `tests.qa`; its loaded suite has >500 tests and no `qa.` / `tests.qa.` id; `--serial --qa` and `-j 4 --qa` both add every tests/qa module; check.sh maps `CHECK_SERIAL=1` and `CHECK_QA=1` to the flags | The slow serial suite was not run. test_cli_sprint10 `SerialRunQaSuite` (child_main with no names) passes too. |

Tally: 11 tasks pass (2 with a caveat), 1 fails (P2 bug filed); 2 bugs
re-tested, both fixed.

## Bugs filed

| Slug | Priority | Task | What |
| --- | --- | --- | --- |
| qa-bug-inbox-sprint-change-wording | P2 | more-activity-feed-noise-and-the-inbox-wording-d | The Inbox words a sprint change "sprint Sprint 1 → Sprint 2", the Activity feed "Sprint 1 → Sprint 2"; the product test's samples have no sprint change |

## Triage items filed

| # | Item |
| --- | --- |
| 43 | sprint.js `carriedOver()` leaves reopened duplicates out while `countTasks()` and the burn-up now count them |

## Test-side changes to earlier modules

- `test_cli_sprint9.py`: none (61 OK on 41ed064).
- `test_cli_sprint10.py`: badge assertions added to five InboxImportantOnly
  tests (above), each commented with the PM decision. No expectedFailure
  was left to remove; nothing broke from intended changes.

## Not covered / caveats

- Read literally, plugins-doc-freeze and stale-burnup-code-paths fail on
  the design doc's history (the "was" column of 9.1 and the 9.2 plan); the
  report counts them as pass because those lines describe removed paths as
  removed.
- The fake assistant has no "answer" mode; the question-answered case is
  recorded with `pm request result` (the assistant's own command), the
  filed-tasks and failed cases run the fake assistant end to end.
- Board rendering of the feed and the Inbox, and the touch header part of
  plugin-test-depends-on-test-order, are the board QA's.
