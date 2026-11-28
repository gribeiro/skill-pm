# QA Sprints 15-17: tidy the QA suites (qa-s15-tidy)

Branch `pm/qa-s15-tidy`, from **main `72e1335`**. Only `tests/qa/**`,
`scripts/qa/**` and `docs/qa/**` changed; no product file, and
`tests/qa/README.md` is left to the report worker (rows to add are below).

Why: main's Sprint 15-17 work made the Sprint 9-14 QA modules fail or
report unexpected successes:

1. **fixes-s14** (merge `d9ba4f0`): a goal plan links only the tasks tied to
   the request with `pm task add --request N` (`5696e5a`) and refuses a
   sprint with none (`8e5e84c`); it also fixed the goal withdraw wording
   (`7a79123`), the command menu's Enter (`615d88c`) and the combobox
   same-point re-click (`eeb0151`).
2. **mask-gaps-s14** (merge `72e8d7a`) fixed all 9 Sprint 14 masking bugs.
3. **standalone-home** (`b068eda`): install.sh makes one install,
   `~/.servicepm/app`, links every host into it, and has `--uninstall`.
4. The built-in Knowledge base plugin (G then K, a "Knowledge" nav link), a
   seventh Settings section, the theme gallery (Mode group, Theme
   radiogroup).

PM decisions applied: "Show Activity" is not offered in Simple view; the
purple needs-you edge stays in Simple view (it is not an owner stripe,
`6e0b061`). The lead's rulings: `test_hosts_s14.py` is drift (updated for
the new layout); `ArgparseValuesMasked.test_ordinary_values_stay` is the
open bug `qa-bug-usage-error-masks-ordinary-values` (filed by
qa-s15-cli-security), marked, not filed again.

## Changes

| File | Test | What | Why |
| --- | --- | --- | --- |
| `scripts/qa/s14_cli_lib.py` | `GoalMixin.file_tasks`, `plan_like_skill` | `file_tasks(..., rid=)` adds `--request N`; `plan_like_skill` passes it | (a) plans need tied tasks (`5696e5a`, `8e5e84c`) |
| `scripts/qa/s14_board_lib.py` | `plan_goal()` | `pm task add ... --request <id>` | (a) same |
| `tests/qa/test_cli_sprint14.py` | 17 goal tests: `PlannerMainCase` x3, `GoalClose` x6, `GoalUndo` x4, `SprintDelete` x3, `Python39.test_cli_work_of_this_sprint` | tasks filed with `--request`; `SprintDelete.planned_empty()` plans into a sprint, then moves the tied task out (it used to close into an empty sprint) | (a) |
| `tests/qa/test_cli_sprint14.py` | `GoalClose.test_sprint_with_no_tasks_is_accepted_today` | renamed `test_sprint_with_no_tasks_is_refused`: the close is refused, names `--request N`, nothing recorded | pinned the bug fixed in `8e5e84c` |
| `tests/qa/test_cli_sprint14.py` | `GoalUndo.test_two_goals_in_one_sprint_today` | b's plan is `["b1"]` (was `["a1", "b1"]`) | pinned the bug fixed in `5696e5a` |
| `tests/qa/test_cli_sprint14.py` | `GoalClose.test_links_only_tasks_filed_since_the_request` | plus: a task filed after the request without `--request` is not linked | (a) |
| `tests/qa/test_cli_sprint14.py` | `GoalUndo.test_withdraw_wording` | `expectedFailure` removed | `qa-bug-goal-withdraw-wording` fixed (`7a79123`) |
| `tests/qa/test_cli_sprint14.py` | `GoalClose.test_sprint_with_no_tasks_for_the_request` | `expectedFailure` removed | `qa-bug-goal-close-sprint-no-tasks` fixed (`8e5e84c`) |
| `tests/qa/test_cli_sprint14.py` | `GoalUndo.test_two_goals_in_one_sprint` | `expectedFailure` removed (it failed only on the refusal; passes with `--request`) | `qa-bug-goal-plan-takes-other-requests-tasks` fixed (`5696e5a`) |
| `tests/qa/test_cli_sprint14.py` | `ArgparseValuesMasked.test_ordinary_values_stay` | `expectedFailure`, comment names `qa-bug-usage-error-masks-ordinary-values` | real bug (open): every value after an unknown flag is masked since `746bbe3` |
| `tests/qa/test_security_s14.py` | 42 tests (usage split-* x10 and the CLI one, S13 variants text/transcript/CLI x19+6, `OverMaskCamelNames` x2, `Adversarial` x3, `AdversarialCli` x1) | every `xfail` use removed; `VARIANT_BUGS`, `TX_BUGS`, `USAGE_BUGS`, `GEN_BUGS` empty; `FIXED` records bug -> fix commit | all fixed in mask-gaps-s14 (`72e8d7a`: `746bbe3`, `bb6a0c3`, `80600d2`, `5c951f2`, `3618fc4`, `152f08a`, `83e9924`, `becb438`) |
| `tests/qa/test_security_s12.py` | `TextMasking.test_keep_camel_word_value` | `OPEN_TEXT_BUGS` emptied (marker gone) | `qa-bug-overmask-word-value-after-meta-name` fixed (`becb438`, merge `72e8d7a`) |
| `tests/qa/test_board_s14.py` | `CommandMenuEnter.test_enter_runs_the_top_match` | `expectedFailure` removed | `qa-bug-cmdk-enter-runs-recent-not-top-match` fixed (`615d88c`) |
| `tests/qa/test_board_s14.py` | `Leftovers.test_combobox_escape_then_click_same_point_selects_text` | `expectedFailure` removed | `qa-bug-combobox-reclick-same-point-no-select` fixed (`eeb0151`) |
| `tests/qa/test_board_s14.py` | `SimpleViewBugs.test_requests_and_activity_commands_show_something` | `expectedFailure` removed; the Requests panel must render; "Show Activity" must **not** be listed in Simple view | (d) PM decision; `qa-bug-simple-view-commands-open-hidden-panels` fixed (`4b57b33`, pinned `7210f2f`) |
| `tests/qa/test_board_s14.py` | `SimpleViewBugs.test_no_owner_stripe` | replaced by `test_needs_you_edge_stays_in_simple_view`: the edge is on exactly the `.card.you` cards, normal and Simple view | (d) PM decision (`6e0b061`) |
| `tests/qa/test_board_pages_s10.py` | `test_ax_settings_controls` (line 745) | groups `{"Mode", "Card density"}`; `Theme` is a radiogroup | (c) the theme gallery |
| `tests/qa/test_board_pages_s12.py` | `PluginPages.test_hello_page_every_width_and_theme` | only `/hello`'s nav link must be `aria-current=page` | the kb plugin adds a second link, "Knowledge" (`kb.js`) |
| `tests/qa/test_cli_sprint12.py` | `PluginReservedKeysAndPages.test_reserved_keys_api_and_doctor_key_clash` | `go_keys` `["i", "k", "n", "s", "t"]` | G then K: the Knowledge base |
| `tests/qa/test_cli_sprint12.py` | `InsightsMilestonesLeftovers.test_readme_settings_sections` | README: "has seven sections ... Project, Milestones, Board, Models, Server, Data and Plugins" | a Settings section added |
| `scripts/qa/s14_hosts_lib.py` | `InstallBox` | `APP`, `APP_REL`, `app()`, `link_text(host)`; the real-home snapshot never reads `~/.servicepm` | standalone-home (`b068eda`) |
| `tests/qa/test_hosts_s14.py` | `InstallFlags` (`test_each_flag_set` x10, `test_home_with_spaces`, `test_no_flag_after_one_flag`, `test_second_flag_adds_without_removing`), `InstallHelpAndErrors.test_unknown_options_write_nothing` x14 | links: `~/.servicepm/app` -> the checkout, each host -> into it; the unknown-option message names `--uninstall`, which left the unknown list (`--UNINSTALL` and `--uninstall --bogus` joined it) | standalone-home |
| `tests/qa/test_hosts_s14.py` | `test_no_uninstall_offered` | replaced by `test_uninstall_removes_only_its_links` (a link pointing elsewhere is left, data kept) and `test_uninstall_one_host` | install.sh has `--uninstall` now |
| `tests/qa/test_cli_sprint9.py` ... `test_cli_sprint14.py` | docstrings | name `~/.servicepm/pm.db` as the real DB (old `~/.claude/pm` frozen; the guards refuse both). `scripts/qa/board_pages_qa.py` already did | leftovers-s17-5 item 4 (lead) |

Markers removed: `test_security_s14.py` 42, `test_cli_sprint14.py` 3,
`test_board_s14.py` 4 (two fixed bugs, two PM decisions),
`test_security_s12.py` 1. Marker added: 1
(`qa-bug-usage-error-masks-ordinary-values`).

## Per-module summary

`python3 scripts/qa/run_modules.py OUTDIR MODULE...` from this worktree on
main `72e1335` plus this branch's test changes, each module alone (browser
modules strictly one at a time; one CLI module ran beside them). The last
run of each module:

```
test_cli_sprint9.py rc=0 OK ran=61 failures=0 errors=0 skipped=0 expected_failures=0 unexpected_successes=0 secs=129
test_cli_sprint10.py rc=0 OK ran=46 failures=0 errors=0 skipped=0 expected_failures=0 unexpected_successes=0 secs=108
test_cli_sprint11.py rc=0 OK ran=35 failures=0 errors=0 skipped=0 expected_failures=0 unexpected_successes=0 secs=126
test_cli_sprint12.py rc=0 OK ran=41 failures=0 errors=0 skipped=0 expected_failures=0 unexpected_successes=0 secs=123
test_cli_sprint13.py rc=0 OK ran=15 failures=0 errors=0 skipped=0 expected_failures=0 unexpected_successes=0 secs=75
test_cli_sprint14.py rc=0 OK ran=53 failures=0 errors=0 skipped=0 expected_failures=1 unexpected_successes=0 secs=151
test_hosts_s14.py rc=0 OK ran=29 failures=0 errors=0 skipped=0 expected_failures=0 unexpected_successes=0 secs=63
test_security_s11.py rc=0 OK ran=150 failures=0 errors=0 skipped=0 expected_failures=0 unexpected_successes=0 secs=355
test_security_s12.py rc=0 OK ran=313 failures=0 errors=0 skipped=39 expected_failures=0 unexpected_successes=0 secs=38
test_security_s13.py rc=0 OK ran=404 failures=0 errors=0 skipped=54 expected_failures=0 unexpected_successes=0 secs=40
test_security_s14.py rc=0 OK ran=182 failures=0 errors=0 skipped=3 expected_failures=0 unexpected_successes=0 secs=57
test_board_core.py rc=0 OK ran=29 failures=0 errors=0 skipped=0 expected_failures=0 unexpected_successes=0 secs=164
test_board_pages.py rc=0 OK ran=57 failures=0 errors=0 skipped=0 expected_failures=0 unexpected_successes=0 secs=215
test_board_s10.py rc=0 OK ran=37 failures=0 errors=0 skipped=0 expected_failures=0 unexpected_successes=0 secs=305
test_board_pages_s10.py rc=0 OK ran=31 failures=0 errors=0 skipped=0 expected_failures=0 unexpected_successes=0 secs=198
test_board_s11.py rc=0 OK ran=27 failures=0 errors=0 skipped=0 expected_failures=0 unexpected_successes=0 secs=526
test_board_pages_s11.py rc=0 OK ran=32 failures=0 errors=0 skipped=0 expected_failures=0 unexpected_successes=0 secs=414
test_board_s12.py rc=0 OK ran=32 failures=0 errors=0 skipped=0 expected_failures=0 unexpected_successes=0 secs=1766
test_board_pages_s12.py rc=0 OK ran=29 failures=0 errors=0 skipped=0 expected_failures=0 unexpected_successes=0 secs=386
test_board_s13.py rc=0 OK ran=19 failures=0 errors=0 skipped=0 expected_failures=0 unexpected_successes=0 secs=303
test_board_s14.py rc=0 OK ran=43 failures=0 errors=0 skipped=0 expected_failures=0 unexpected_successes=0 secs=856
test_board_scroll_bottom.py rc=0 OK ran=5 failures=0 errors=0 skipped=0 expected_failures=0 unexpected_successes=0 secs=34
```

All 22 modules pass. The one expected failure names the open bug
`qa-bug-usage-error-masks-ordinary-values`. Before this branch:
`test_cli_sprint14.py` 18 failures, 2 unexpected successes;
`test_security_s12.py` 1 unexpected success; `test_cli_sprint12.py` 2
failures; `test_hosts_s14.py` 28 failures; `test_board_pages_s12.py` 1
failure; `test_security_s14.py` 42 expected failures (all passing).

## Bugs filed

None new. The only real failure (`test_ordinary_values_stay`) is
`qa-bug-usage-error-masks-ordinary-values`, already filed by
qa-s15-cli-security.

## README rows (for the report worker)

- `test_security_s12.py` row: "No expected failure left since Sprint 15
  (`qa-bug-overmask-word-value-after-meta-name` fixed in mask-gaps-s14,
  `becb438`; qa-s15-tidy emptied `OPEN_TEXT_BUGS`)." in place of "One
  expected failure since Sprint 14: ...".
- `test_security_s14.py` row: add "No expected failure left (mask-gaps-s14,
  `72e8d7a`; `FIXED` records each bug's fix commit)."
- `test_cli_sprint14.py` row: add "Goal tasks are filed with `pm task add
  --request N` (`file_tasks(rid=)`). One expected failure:
  `ArgparseValuesMasked.test_ordinary_values_stay`
  (`qa-bug-usage-error-masks-ordinary-values`)."
- `test_hosts_s14.py` row: "`install.sh` per flag and flag set against a
  temp HOME (the one install `~/.servicepm/app` and the host links into it,
  backups, re-runs, unknown options, `--uninstall`, ...)".
- `s14_hosts_lib.py` row: add "`InstallBox.app()`, `link_text(host)`".
- Times: `test_board_s12.py` ~30 min, `test_board_s14.py` ~14 min,
  `test_security_s14.py` ~1 min on this run.

## Notes

- `pm test /Users/gribeiro/projects/.pm-worktrees/servicepm/qa-s15-tidy`:
  **PASS** (compile, changelog, logo, tests, smoke), 81.7 s. It does not run
  `tests/qa`; the per-module runs above do.

- `test_board_s14.py`'s shot of the needs-you edge is now
  `s14-needs-you-edge-simple-1440-light.png`;
  `scripts/qa/s14_board_copy_shots.py` still lists the old name and reports
  it missing (harmless; the Sprint 14 shot in `docs/qa/sprint-14/shots/`
  stays as the record).
- Knowledge base: outcome recorded on
  `secret-masking-forms-keep-slipping` attempt 6 (worked, confirmed by
  these runs).
