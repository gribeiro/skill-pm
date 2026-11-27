# QA Sprint 10: CLI and backend done definitions (qa-s10-cli)

- Main tested: `87ef55d` (branch `pm/qa-s10-cli` = main plus the QA files
  only; no product file changed).
- `pm test` (scripts/check.sh) on that tree: PASS (compile, changelog,
  tests, smoke; 248.6 s, with the QA suites running alongside).
- `tests/qa/test_cli_sprint9.py`, full file on main: 61 tests, OK, 512 s.
  It was `FAILED (unexpected successes=1)` before this pass:
  `TaskRelations.test_reverse_duplicate_message` was an expectedFailure for
  qa-bug-relate-reverse-duplicate-message, fixed in 63d91ba; it is a normal
  test now (comment names the bug and the fix commit).
- `tests/qa/test_cli_sprint10.py` (new): 46 tests, OK (expected
  failures=3: the two bugs filed below and the still-open
  qa-bug-serial-tests-run-qa-suite), 566 s.
- Commands: `python3 -m unittest discover -s tests/qa -t . -p
  'test_cli_sprint9.py'` and `-p 'test_cli_sprint10.py'` from the worktree
  root; `pm test <worktree>`.
- How: every check runs the worktree's `bin/pm` in a subprocess with a
  throwaway `PM_DB`, `PM_HOME` and `HOME` and throwaway git repos (the
  `S9Case` fixture); `PM_AGENT`/`CLAUDECODE` dropped from the child.
  Squad leads are a fake `claude` (`PM_CLAUDE_BIN`), workers a `command`
  model, the request assistant tests/fake_assistant.py with a `pm` shim on
  `PATH`. Merges use `--no-push --no-serve`; servers are `pm serve --port
  0` or `--ensure --port 0` (stopped afterwards), never 8765. Error paths
  are checked both ways (`fails()`: exit 2 with one `{"error": ...}` under
  `--json`, `pm: error:` on stderr without). Board-side rendering (feed rows
  in a browser, Settings page, Inbox page) is in the board QA reports
  (board-core.md, board-pages.md); this report covers the CLI/API and runs
  the board's own JS logic (feed-rows.js, sprint.js) in Node on real API
  data where the done definition depends on it.

## Results: Sprint 10 tasks

| Task | Result | Command / steps (class in tests/qa/test_cli_sprint10.py) | Notes |
| --- | --- | --- | --- |
| lead-foreground-workers | pass | `LeadForegroundWorkers`: `pm squad launch api --dry-run --json` and the real launch (fake claude records its argv): `--append-system-prompt` says "Start your workers with the Agent tool in the foreground", "ONE message", "never with run_in_background" and the reason ("nothing re-invokes you when a background agent finishes"); `pm squad resume --dry-run` has it in the default message and in the rules, also with `--message`; `pm squad ps --json` `resume_cmd` with a task in progress carries the cut-off message, which says it too. SKILL.md Squad-lead mode states the rule and reason; *Delegate* keeps background workers for the interactive PM only. A lead exiting 0 with a squad task in progress: `squad ps` `stop_reason: "ended_early"`, `needs_resume`, `resume_reason` starts "ended early", text "lead: ended early ...", same in `pm status --squads`, `squad_exit` event; not when nothing is in progress, not for exit status 1, and back to normal once the task is done | |
| flaky-tests-2 | pass | `python3 scripts/run_tests.py` with test_board_prefs.TestPrefsModule, test_board_prefs.TestGlobalPrefEvents, test_board_auto_refresh.TestIsolation, test_serve_ensure.TestEnsure.test_foreign_listener_next_port, test_cli_leftovers_3.EnsureRepoTest.test_repo_reaches_the_spawned_server_and_survives_a_restart, test_gitlinks.TaskCodeTest.test_batch_for_cards, each listed 5 times: 70 tests OK (138 s) while `pm test` and both QA suites ran alongside; check.sh passes; changes/flaky-tests-2.md names the causes (serve's process matching took a test runner for the server, a server that lost its port taken for the holder, prefs.js scenarios racing the server answer, port picks) and `--retry-failed`/FLAKY reporting exists | 5 runs each under load here, not the worker's 30. |
| squad-no-budget | pass | `SquadNoBudget` (folded into liveness-ps-failure): launch `--budget 2.5` then `squad ps` budget 2.5 / "budget: $2.5"; `resume --dry-run` inherits 2.5 (`--max-budget-usd 2.5`); `--budget 4` overrides; `--budget 0` = none with "same as --no-budget"; a real `resume --no-budget` stores it: `ps` "budget: none" and the next `resume --dry-run` stays uncapped; resume of a never-launched lead, `--budget -2`/`-1`/`x`, `--budget 1 --no-budget`, unknown squad: exit 2 | |
| merge-lock-per-target | pass | `MergeLockPerTarget`: test_cmd blocks on a gate file. `pm merge a` and `pm merge b --into squad/web` are both inside their test runs at once, with `merge-demo-main.lock` and `merge-demo-squad%2Fweb.lock`; a second merge into main (and into squad/web) fails at once, exit 2, "another `pm merge` into main is running ... (pid N since ...: pm merge a ...); pass --wait"; `pm squad integrate web` is refused while a merge into squad/web runs, and while an integrate runs both a merge into squad/web and a merge into main are refused; `--wait 90` blocks (says "waiting for the merge into main to finish") then merges; `--wait 1` gives up ("gave up after 1s"); `--wait -1` exit 2; a bare `--wait b` keeps b as the slug; `squad integrate --wait 90` waits for a merge into main then integrates | |
| cli-leftovers-3 | pass | `CliLeftovers3`, one test per item: (1) `pm next` leaves out a parent whose sub-tasks are done and lists `ready_to_close` (text "ready to close (all sub-tasks done): feat"); (2) `pm status --all` and `--squads` list ready-to-close parents (json and text); (3) `status --all` leaves archived done tasks out of its counts, says "Archived: 1 done task left out", `--all --archived` counts them; (4) board sprint strip: sprint.js `countTasks` run in Node on `/api/tasks` data counts 2 in scope, 1 done when one done task is a duplicate; (5) `pm --repo R serve --ensure --port 0` from another cwd: `/api/x/gitlinks/demo/feat` finds the repo, and still after `server._restart` with no repo (new pid, `repo` kept); without `--repo` the cwd is used; port 70000, a non-loopback host and `--ensure --stop` are exit 2; (6) every `merge` event (single and batch) records `repo` = the main checkout; (7) SIGKILL of a worker's wrapper (`worker ps` pid) stops the runner and its child | |
| board-prefs-server (API) | pass | `BoardPrefsServer`: comment-stripped scan of every pmtool/static and plugin static JS/HTML: only prefs.js and theme.js touch localStorage, no `"localStorage"` string tricks; the product test `test_board_prefs.TestStorageRule` passes, and fails naming the file when a `rogue.js` using localStorage is added to what it scans; every key the board saves (show-closed, activity-rail, burnup-open, last-project, cmdk-recent, hint.manual-order, theme, display; collapsed per project) round-trips through `PUT/GET /api/prefs` for a second client and `pm prefs get --global`; a project's `/api/events` carries global `pref_set`; `null` deletes; bad scope/key 400, `plugins.x` 403, unknown project 404 | Two-browser sync and migration are the board QA's (browser). |
| settings-gaps (QA route) | pass | `SettingsGaps`: `PUT /api/projects/web/qa {"enabled": true}` and `pm project set --qa` on a twin project give the same `project show` qa block and the same squad (name, goal, scope), the same events (`squad`, `pref_set`; the CLI also logs its own `project` save), `created_squad: true`; with an existing squad both adopt it and keep its goal (`created_squad: false`); off = `--no-qa` (squad kept); GET equals `qa.settings`; non-bool, empty and unknown-field bodies 400, unknown project 404 | Settings page controls are the board QA's. |
| inbox-important-only (API/CLI) | **fail** (P0 bug filed) | `InboxImportantOnly` on a temp DB: sections in order Waiting on you (review, blocked by a worker, owner you), Failures and QA bugs (failed run, task added with labels qa+bug), Results; one roll-up per sprint (`sprint:Sprint_1:merged` "Sprint 1: 2 tasks merged" with members, `sprint:Sprint_2:merged`, `nosprint:merged` "No sprint: 1 task merged"), no `task:<slug>` item for a merged task; newest first per section; a section with no items is left out; comments only in `summary.counts`, never items, and three new comments leave `unread`/`new` unchanged; reading a roll-up then a new merge into that sprint makes it unread with `new_count` 1 (API and `pm inbox read [--unread]`); snooze until change hides it until the next merge; `read --all`, `unread=1`, `limit`/`before` paging work; `pm inbox --json` has the same sections, keys and summary, `--tasks` lists members; error paths exit 2 / 400 / 404 | **qa-bug-inbox-badge-counts-waiting-only** (P0): the badge (`waiting`) is 3 (all Waiting items, read or not) where the done definition wants the unread count of the three sections (8) (`test_badge_is_the_unread_count_of_the_three_sections`, expectedFailure; the PM's verdict suggests it may be deliberate). **qa-bug-inbox-limit-not-validated** (P2): `pm inbox --limit 0/-1` accepted, -1 drops the last item, output says "1 waiting on you" then "Nothing is waiting on you." (`test_limit_must_be_positive`, expectedFailure). |
| feed-noise-2 (API/feed) | pass | `FeedNoise2`: real events from `/api/events` run through the board's own feed.js `inFeed()` in Node: a duplicate link, a related link and an unlink log 4 + 2 events (both tasks) and give 2 + 1 feed rows; saving, renaming, starring (task and view), reordering, unstarring and deleting a view through the API log one event per save, all quiet kinds, no feed rows, and the board's `skip=` leaves them out of `/api/events`; `GET /api/tasks/demo/x?skip=<quiet kinds>` drops the `inbox_read`/`inbox_snooze` events the plain call returns; a real (fake) assistant run on a request: no "run updated" rows, no repeated row, "You asked the PM" and "filed 1 task" rows, fewer rows than request events | Browser check is the board QA's. |

## Results: Sprint 9 bugs re-tested (fixed in qa-fixes-s9-b, 53ef29c)

| Bug | Result | Command / steps | Notes |
| --- | --- | --- | --- |
| qa-bug-relate-reverse-duplicate-message | pass (fixed) | `S9RelationBugs.test_reverse_duplicate_message` and test_cli_sprint9 `TaskRelations.test_reverse_duplicate_message`: `pm task relate d1 duplicate d2`, then `pm task relate d2 duplicate d1` exit 2: "d1 is already a duplicate of d2, so d2 can't be a duplicate of d1 (that would be a cycle)"; `relate d3 duplicate d1` still suggests "mark d3 a duplicate of d2 instead" | expectedFailure removed in test_cli_sprint9.py (fix 63d91ba). |
| marking-a-parent-with-open-sub-tasks-a-duplicate | pass (fixed) | `S9RelationBugs.test_parent_with_open_subtasks_needs_force`: `pm task relate p duplicate o` with open child c1 is refused (exit 2, names c1, suggests `--force`), nothing changes; with `--force` p is done/duplicate of o, c1 becomes top level (in `pm next`, `parent_set` reason "parent marked duplicate"), done child c2 stays under p | Fix c042044. |
| board-server-prints-full-tracebacks-when-a-brows | pass (fixed) | `BoardServerDroppedConnections`: `pm serve --port 0` (with and without `--json`) on a temp DB; for /, /app.css, /app.js, /api/tasks, /api/events, /api/inbox: a half request then RST, a full request then RST, and RST after reading one byte; the log has no Traceback/BrokenPipe/ConnectionReset and the server still answers. Control: the same drops against a plain stdlib ThreadingHTTPServer do print BrokenPipe/ConnectionReset, so the drops really hit a write | Fix 0bce89f. |
| qa-bug-serial-tests-run-qa-suite | still open (as expected; backlog) | `SerialRunQaSuite`: scripts/run_tests.py's `child_main()` with no names (the `--serial` path) is run with `TextTestRunner.run` patched to collect the suite without running it: it holds `qa.*` tests from tests/qa (test_cli_sprint9, test_cli_sprint10, board suites); the normal tests are there too | `test_serial_plan_leaves_the_qa_suites_out` is an expectedFailure until the fix. The slow serial suite was not run. |

Tally: 8 tasks pass, 1 fails (inbox-important-only: P0 badge bug, plus a
P2); 3 Sprint 9 bugs verified fixed, 1 confirmed still open.

## Bugs filed

| Slug | Priority | Task | What |
| --- | --- | --- | --- |
| qa-bug-inbox-badge-counts-waiting-only | P0 | inbox-important-only | Header badge (`waiting`) counts every Waiting-on-you item, not the unread items of the three sections as the done definition says |
| qa-bug-inbox-limit-not-validated | P2 | inbox-important-only | `pm inbox --limit 0/-1` accepted; -1 drops the last item; "Nothing is waiting on you." printed under "1 waiting on you" |

## Observations

- A task blocked with owner `pm` is not in Waiting on you (db.needs_you
  treats it as an escalation for the PM); only blocked tasks owned by
  someone else are. By design, but the done definition just says "blocked".
- `pm project set --qa` logs a `project` save event that the QA route
  doesn't; the QA writes themselves are identical.
