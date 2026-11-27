# QA Sprint 12: QA helpers send the write token (qa-s12-token-helpers)

Branch `pm/qa-s12-token-helpers`. Main tested: **2f4b40a** (Merge
pm/board-leftovers-6), merged into the branch as 31ca37d. The first run
was on the main of when the task started, **b5df9d6**; main moved to
2f4b40a during the task, so every module was run again in full on it.

## What changed on main

Since mask-gaps-s11-b (7235539, merged 2e6bb7b) every board API write (any
method but GET under `/api/`, plugin routes included) needs the page token
in `X-PM-Token`, else the server answers 403 with `X-PM-Token-Refused`
(`pmtool/server.py` `_check_token`). The token is new each time a server
starts and is handed out only in the board page
(`<meta name="pm-write-token" content="...">`, `board_assets.with_write_token`);
in-process servers expose it as `srv.write_token`. The page's `api.js`
sends it on every write and, on a 403 with `X-PM-Token-Refused`, fetches
the page again for the new token and retries once (product tests:
`tests/test_board_write_token.py`).

## Changes (tests/qa, scripts/qa only)

| Where | Change |
| --- | --- |
| `scripts/qa/board_qa.py` `Board.api()` | Writes under `/api/` send `X-PM-Token: srv.write_token` (in-process `BoardServer`); `token=False` sends one without it. |
| `scripts/qa/board_pages_qa.py` `Harness.api()` | Same, `srv.write_token`; explicit `headers=` still override; `token=False`. Fixes the harness's own `PUT /api/prefs` (last project, prefs resets). |
| `tests/qa/test_cli_sprint9.py` `ServerMixin.http()` | New `page_token()`: GETs `/` of our own `pm serve --port 0` and reads the meta tag (afresh each write, so a restarted server's new token is used); writes under `/api/` send it; `token=False`. `ServerMixin` is shared by `test_cli_sprint10.py` and `test_cli_sprint11.py`. |
| `scripts/qa/s11_secrets_lib.py` `World.api()` | Same as `ServerMixin`: `page_token()` from the meta tag of the world's own `pm serve`, sent on writes. |
| `tests/qa/test_board_pages_s11.py` `test_model_remove_confirm_keep_then_remove` | `expectedFailure` removed: qa-bug-models-remove-confirm-order was fixed in 7235539 (mask-gaps-s11-b, merged 2e6bb7b; the task is done). |
| `tests/qa/test_board_pages_s11.py` `test_reload_note_inside_every_modal` | The browser's log of a 403 on an `/api/` write after the test restarts the server is no longer counted as a page error: the restarted server has a new token, so the page's first write with the old one (the secret check of typed text) is refused by design and `api.js` retries it. To keep it honest, each step now also makes a write from the page through `api.js` after the restart and asserts it succeeds. |
| `scripts/qa/run_modules.py` (new) | Runs tests/qa modules one after another with cwd = its own checkout, one log each and a summary line per module. |
| `tests/qa/README.md` | `run_modules.py` row; a note on the write token and the helpers' `token=False`. |

Searched for other writes: `fetch(`, `method:`, `urlopen`, `Request(`,
`HTTPConnection`, `.request(`, `"POST"`/`"PUT"`/`"PATCH"`/`"DELETE"` in
tests/qa and scripts/qa. The only raw in-page `fetch()` calls are GETs
(`test_board_core.py` icon and `/modules.js`, `test_board_s11.py`
`/api/tasks`); `board_pages_qa.CopyServer` and `bs.http_json` only GET;
the sample plugin's `board.api("GET", ...)` is a GET. Every other write
goes through the four helpers above.

## First run (main b5df9d6, test code as on main)

Run from a `git clone` of the branch in `/tmp/qa-s12-helpers/main-copy`
(main plus only `run_modules.py`), so the edits made meanwhile in the
worktree couldn't leak into it.

| Module | Ran | Result | Fail | Error | Unexpected success |
| --- | ---: | --- | ---: | ---: | ---: |
| `test_cli_sprint9.py` | 61 | FAILED | 3 | 0 | 0 |
| `test_cli_sprint10.py` | 46 | FAILED | 8 | 0 | 0 |
| `test_cli_sprint11.py` | 35 | OK | 0 | 0 | 0 |
| `test_board_core.py` | 29 | OK | 0 | 0 | 0 |
| `test_board_pages.py` | 57 | FAILED | 1 | 0 | 0 |
| `test_board_s10.py` | 37 | FAILED | 3 | 0 | 0 |
| `test_board_pages_s10.py` | 31 | FAILED | 4 | 1 | 0 |
| `test_board_s11.py` | 27 | FAILED | 2 | 0 | 0 |
| `test_board_pages_s11.py` | 32 | FAILED | 5 | 0 | 1 |
| `test_board_scroll_bottom.py` | 5 | OK | 0 | 0 | 0 |
| `test_security_s11.py` | 150 | FAILED | 3 | 0 | 0 |

29 failures, 1 error, 1 unexpected success.

### Each failure, its cause and the change

| Test | Cause | Change |
| --- | --- | --- |
| cli9 `StorageFoundations.test_prefs_api_guarded`, `TaskLabels.test_api`, `ModelRegistry.test_api_key_route_write_only` | 403 on `PUT /api/prefs`, `POST /api/tasks/demo/a`, `PUT /api/models/stub/key`: no token | `ServerMixin.http()` sends the token |
| cli10 `BoardPrefsServer.test_prefs_api_is_shared_by_every_browser`, `FeedNoise2.test_view_and_favourite_saves_add_no_rows`, `InboxImportantOnly` (`test_a_new_merge_makes_a_read_rollup_unread`, `test_comments_do_not_count_as_unread`, `test_errors`, `test_snooze_read_all_and_load_more`), `SettingsGaps` (`test_qa_route_errors`, `test_qa_route_matches_pm_project_set_qa`) | 403 instead of 200/201/400: no token (the error tests got 403 before the server looked at the body) | `ServerMixin.http()` (shared) |
| pages `TestAgentTranscripts.test_path_safety` | Not a product or token problem: the "outside" transcript is the checkout's own `README.md`, and the first run's checkout was under `/tmp`, a system temp folder, which is an allowed transcript root. Passes when run from the worktree. | None (an artefact of running from a clone in `/tmp`) |
| s10 `FeedOneRow.test_one_row_per_relation`, `test_sheet_skips_inbox_kinds`, `test_views_favourites_quiet` | 403 from `Board.api()` writes | `Board.api()` sends `srv.write_token` |
| pages_s10 `TestPrefsTwoBrowsers.test_4_old_local_values_migrated_once`, `TestSettingsBoardOptions` (`test_burnup_fold_takes_effect`, `test_controls_present`, `test_show_closed_takes_effect`), error in `TestRetestedBugs.test_no_404_opening_task_without_runs` | The harness's own `PUT /api/prefs` (resetting prefs, setting the last project) was refused, so the tests started from the wrong state | `Harness.api()` sends `srv.write_token`; all pass |
| s11 `ClosedLeftovers.test_a_closed_sprint_picked_by_a_view_stays_picked`, `ResizeObserverNotice.test_no_notice_after_picking_a_saved_view` | 403 on `POST /api/views/...` | `Board.api()` |
| pages_s11 `FeedNoise.test_triage_accept_and_duplicate_one_row_each`, `RequestsPanel` (`test_failed_waits_and_counts`, `test_filed_tasks_waits_until_the_pm_replies`, `test_instruction_waits_until_closed`) | 403 on triage and request writes | `Harness.api()` |
| pages_s11 `AutoRefreshRetest.test_reload_note_inside_every_modal` | Two console lines "status of 403 (Forbidden) .../api/secret-check": the test restarts the server (new token) with the page open; the page's next write is refused once and retried, as designed | The 403 log on `/api/` is filtered like `ERR_CONNECTION_REFUSED`; a write after each restart must now succeed (`write_after_restart`) |
| pages_s11 `SettingsDialogs.test_model_remove_confirm_keep_then_remove` (unexpected success) | qa-bug-models-remove-confirm-order fixed in 7235539 | `expectedFailure` removed, comment names the bug and commit |
| security `UserText.test_secret_check_warns_without_echo`, `UserText.test_user_text_stored_as_typed`, `DoctorSecrets.test_on_the_planted_world` | `World.api()` writes (the user's board comment, task, notes and the secret check) were refused, so the user's plants were never stored and `pm doctor secrets` found no `tasks.title` | `World.api()` sends the token from the page |

### Not reproduced

The brief expected 19 failures and 2 unexpected successes, including two
`test_security_s11.py` tests expecting secret-looking names to be
accepted. On b5df9d6 and on 2f4b40a there was one unexpected success
(above), and no test in `test_security_s11.py` failed for a refused name:
once the token is sent, all 150 pass, `Inventory.test_planting_commands_succeeded`
included (it already treats "looks like it contains a secret ... not
saved" as a pass by refusal, since mask-gaps-s11). So nothing was changed
for that item; the brief's counts may come from another main.

## Final results (branch on main 2f4b40a)

Each module in full, `scripts/qa/run_modules.py` (that is,
`python3 -m unittest discover -s <worktree>/tests/qa -t <worktree> -p MODULE -v`
with cwd = the worktree); the CLI modules ran alongside the browser ones,
the browser ones one at a time.

| Module | Ran | Pass | Fail | Error | Skipped | Expected failure | Unexpected success | Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `test_cli_sprint9.py` | 61 | 61 | 0 | 0 | 0 | 0 | 0 | 65 s |
| `test_cli_sprint10.py` | 46 | 46 | 0 | 0 | 0 | 0 | 0 | 97 s |
| `test_cli_sprint11.py` | 35 | 35 | 0 | 0 | 0 | 0 | 0 | 113 s |
| `test_board_core.py` | 29 | 29 | 0 | 0 | 0 | 0 | 0 | 140 s |
| `test_board_pages.py` | 57 | 57 | 0 | 0 | 0 | 0 | 0 | 190 s |
| `test_board_s10.py` | 37 | 37 | 0 | 0 | 0 | 0 | 0 | 249 s |
| `test_board_pages_s10.py` | 31 | 31 | 0 | 0 | 0 | 0 | 0 | 156 s |
| `test_board_s11.py` | 27 | 27 | 0 | 0 | 0 | 0 | 0 | 444 s |
| `test_board_pages_s11.py` | 32 | 32 | 0 | 0 | 0 | 0 | 0 | 362 s |
| `test_board_scroll_bottom.py` | 5 | 5 | 0 | 0 | 0 | 0 | 0 | 32 s |
| `test_security_s11.py` | 150 | 150 | 0 | 0 | 0 | 0 | 0 | 280 s |
| **Total** | **510** | **510** | 0 | 0 | 0 | 0 | 0 | |

No `expectedFailure` is left in tests/qa (the security module's `KNOWN`
and `OVERMASK_KNOWN` are empty). No product bug was found, so none was
filed. The same results were seen on b5df9d6 with the changes.
