# QA report: Sprint 14

**Sprint 14: "QA of Sprint 13, then the next increment"**: 30 tasks done
(`pm sprint show "Sprint 14" --json`, `retro.done`; closed 2026-11-27,
"Sprint closed: 30 done."). The QA brief (`qa-sprint-14`) lists **23
delivered** (the 30 less the five Sprint 13 QA tasks and the two bug
parents `mask-gaps-s13` and `board-fixes-s13`, which the brief leaves
out; they are judged by their children below). Also tested: the two
host integrations merged from pull requests (PR #1 Antigravity, PR #2
Codex) and two items of leftovers-s14 named on their own (`pm sprint
delete`, argparse-errors-echo-values).

QA parent `qa-sprint-14`, in five parts; the part reports are kept as
written:

| Part | Task | Report | Main tested | Module |
| --- | --- | --- | --- | --- |
| Tidy the QA suites | `qa-s14-tidy` | [sprint-14/tidy.md](sprint-14/tidy.md) | `8606b5e` | 6 Sprint 9-13 modules updated, 105 markers removed |
| CLI: planner mode, sprint delete, README split, leftovers | `qa-s14-cli` | [sprint-14/cli.md](sprint-14/cli.md) | `8606b5e` | `test_cli_sprint14.py` (53, new) |
| Board in Chrome: Simple view, planner card, pickers, phone header | `qa-s14-board` | [sprint-14/board.md](sprint-14/board.md) | `8606b5e` | `test_board_s14.py` (43, new) |
| Hosts: install.sh, agent markers, plugin trust | `qa-s14-hosts-security` | [sprint-14/hosts.md](sprint-14/hosts.md) | `8606b5e` | `test_hosts_s14.py` (28, new) |
| Security: usage errors, masking re-test, adversarial | `qa-s14-hosts-security` | [sprint-14/security.md](sprint-14/security.md) | `8606b5e` | `test_security_s14.py` (182, new) |
| This report | `qa-s14-report` | this file | **`fc0f425`** (current main) | every tests/qa module re-run |

**Main tested by the parts: `8606b5e`** (Merge squad/qa into main, after
every Sprint 14 merge). **Current main: `fc0f425`** (Merge pm/kb-briefs).
Main moved on by Sprint 15 work (leftovers-s15, simple-view-ask-button,
themes, kb, db spike: 90 files); this branch is `squad/qa` (`54b6f2f`) with
main `fc0f425` merged in, and every QA module was re-run on it (see
"Modules re-run").

## Result

**20 pass, 5 fail** of 25 rows (23 delivered plus PR #1 and PR #2), on
`8606b5e`; the re-run on `fc0f425` changes none of them. Every fail names
a `qa` + `bug` task. 18 bugs filed this sprint: **0 P0, 2 P1, 16 P2**.
No Sprint 13 bug is open: all 11 were fixed in Sprint 14 and re-tested
pass.

## Delivered tasks

Source: T = tidy.md, C = cli.md, B = board.md, H = hosts.md, S =
security.md (all on `8606b5e`); R = this report's re-run on `fc0f425`.

| # | Task | Source | Result | Evidence / bugs |
| --- | --- | --- | --- | --- |
| 1 | request-planner-mode (24d7bd5) | C, B | **fail** | Done definition holds: `test_cli_sprint14.py::PlannerMainCase` (goal result, no tasks, `requests_waiting_on_pm`, SKILL.md steps, `pm sprint list`, `pm request show --json` plan, small request files one task); request card `test_board_s14.py::RequestPlannerCard`, shots `s14-planner-requests-1440-light.png`, `-1024-dark`, `s14-planner-ask-list-390-light.png`, `s14-planner-ask-box-1440-light.png`, `s14-planner-inbox-1440-light.png`. Bugs: `qa-bug-goal-plan-takes-other-requests-tasks` (P1), `qa-bug-goal-close-sprint-no-tasks` (P2), `qa-bug-goal-withdraw-wording` (P2), `qa-bug-request-state-tmp-file-race` (P2, older code seen here). Fail by C's verdict (P1 in its edge cases). |
| 2 | qa-bug-escaped-json-password-kept | S, T | pass (fixed, 09c7b8d) | `test_security_s13.py` cases (markers removed, T); `test_security_s14.py::S13Variants*` 7 of 8 new variants. Next to it: `qa-bug-escaped-json-u0022-quotes-kept` (P2). |
| 3 | qa-bug-url-password-hash-empty-user-ipv6 | S, T | pass (fixed, 09c7b8d) | s13 cases; 5 of 8 new variants. Next to it: `qa-bug-url-password-at-then-symbol-kept` (P2). |
| 4 | qa-bug-sprint-picker-list-wont-scroll | B, T | pass (fixed, combo-scroll.js) | `test_board_s14.py::PickerScroll` (ArrowDown, wheel, touch drag; header, sheet, New task at 390/1024/1440), `test_board_s13.py::GroupedPickers` marker removed; shots `s14-picker-scrolled-header-1440.png`, `s14-picker-scrolled-sheet-390.png`. |
| 5 | qa-bug-phone-header-overflows-with-plugin-link | B, T | pass (fixed) | `test_board_s14.py::PhoneHeader` (demo, fleet, dups at 390, both themes; Hello a Filters row), `test_board_s13.py::PhoneHeaderFits` marker removed; shot `s14-phone-filters-hello-row-390-light.png`. |
| 6 | simple-view-mode (e7bcaf0) | B | pass | Done definition holds at 390/768/1024/1440/1920 x both themes: `SimpleViewWidths`, `SimpleViewEntryPoints`, `SimpleViewA11y`, `SimpleViewDisplay`, `SimpleViewPlugins`; shots `s14-simple-*.png` (17). Bugs next to it: `qa-bug-simple-view-commands-open-hidden-panels` (P1), `qa-bug-simple-view-popovers-lose-focus` (P2; passes on `fc0f425`, R), `qa-bug-simple-view-keeps-owner-stripe` (P2) (`SimpleViewBugs`, shots `s14-bug-*-simple-1440-light.png`); `qa-bug-cmdk-enter-runs-recent-not-top-match` (P2, older cmdk.js). |
| 7 | readme-split-humans-agents (5a08ea7) | C, T | pass | README.md 95 lines, links README_AGENTS.md; every anchor, all 77 SKILL.md commands in README_AGENTS.md (`test_cli_sprint14.py`); 5 earlier tests follow the moved content (T). |
| 8 | qa-xs-s13-integrate-and-decide | T | pass | squad/qa integrated (`8606b5e`); both decisions recorded and applied (see "PM decisions"). |
| 9 | leftovers-s13 (92ddf3f) | C, B | **fail** | Parent of rows 10-12; fails while row 12 fails. |
| 10 | leftovers-cli-fixes-s12 | C | pass | (1) `pm qa plan` and duplicates, (2) `--no-assistant` wording, (3) settings-milestones.js comment (`test_cli_sprint14.py`). |
| 11 | python-39-planted-keys-test | C | pass | `Python39`: the planted-keys test, `test_leftovers_s13`, `test_usage_mask` under `/usr/bin/python3` (3.9); README says 3.9 or newer. |
| 12 | leftovers-board-fixes-s12 | B | **fail** | (1) search row (shot `s14-search-row-904-every-filter-light.png`), (3) offline wording, (4) bulk Sprint menu grouped (shot `s14-bulk-sprint-menu-1440-light.png`), (5) notes: pass. (2) combobox after Escape: a re-click on the same point gives a caret, not a selection: `qa-bug-combobox-reclick-same-point-no-select` (P2, `Leftovers::test_combobox_escape_then_click_same_point_selects_text`). |
| 13 | qa-bug-quoted-password-cut-at-punctuation | S, T | pass (fixed) | 7 of 9 new variants; generated passwords in quoted forms: 0 kept. Next to it: `qa-bug-assigned-secret-over-256-chars-tail-kept`, `qa-bug-unquoted-password-with-stop-char-kept` (P2). |
| 14 | qa-bug-password-name-suffix-and-flag-forms | S, T | pass (fixed) | 13 of 14 new variants. Next to it: `qa-bug-curl-u-joined-password-kept` (P2); the over-masking regression `qa-bug-overmask-word-value-after-meta-name` (P2, see "Our own suite"). |
| 15 | qa-bug-control-chars-split-key | S, T | pass (fixed) | All 13 new variants (C0, C1, DEL, ESC, BEL, NUL). |
| 16 | qa-bug-status-counts-done-duplicates | C, T | pass (fixed, 106a182) | Head line "(1 closed as duplicate)", `--json` `duplicates`; `test_cli_sprint13.py` marker removed. |
| 17 | qa-bug-whsec-base64-secret-partly-kept | S, T | pass (fixed) | 4 of 5 new variants. Next to it: `qa-bug-whsec-base64-starting-with-slash-kept` (P2). |
| 18 | qa-bug-aws-id-joined-in-identifier | S, T | pass (fixed) | All 8 identifier variants, in process and through pm. Task-text side: `qa-bug-aws-id-joined-by-underscore-in-task-text` (P2). |
| 19 | qa-bug-no-milestone-group-name-uppercase | B, T | pass (fixed) | `PickerGroupNames` (AX tree "No milestone"); marker removed in `test_board_s13.py`. |
| 20 | burnup-duplicate-reopened-after-close (triage #58) | C, T | pass (fixed) | Closed sprint's burn-up completed 1 = the retro; `test_cli_sprint13.py` updated `(6, 2)` -> `(6, 1)`. |
| 21 | leftovers-s14 (ebb17f8) | C, B, S | **fail** | Parent of rows 22-23; fails while row 23 fails. |
| 22 | leftovers-planner-mode, with **pm sprint delete** | C, B | pass | (1) `pm sprint delete`: empty, in a milestone, refused cases, `--force`, event, API 404/400/409/403/200 (`test_cli_sprint14.py`); the strip's Delete sprint line (shot `s14-sprint-delete-line-1440-light.png`); Undo deletes the sprint made for a plan. (2) Inbox Open sprint link. (3) server refuses a goal after a filed task. |
| 23 | argparse-errors-echo-values | S, C | **fail** | Keys and generated values never echoed (139 parsers, ~5,700 errors, `UsageErrorsInProcess`, `UsageErrorsCli`). Values split into short pieces or starting with `-` are echoed: `qa-bug-usage-error-echoes-split-or-dash-value` (P2). On `fc0f425` the dash-first half passes (leftovers-s15, 7937841; marker removed by R); the split half is still open. |
| 24 | PR #1 Antigravity support (1826ef5) | H, S | pass | `test_hosts_s14.py`: install.sh `--antigravity` and every combination against a temp HOME, `ANTIGRAVITY_AGENT` in masking/plugin trust/hooks, `ANTIGRAVITY_*` dropped from children; `test_security_s14.py::AntigravityTranscript` (no probe anywhere). |
| 25 | PR #2 Codex host (8a2fb98) | H | pass | `test_hosts_s14.py`: install.sh `--codex` (`~/.agents/skills/pm`), `CODEX_THREAD_ID` in masking/plugin trust/hooks, `CODEX_*` session variables dropped. |

Parents left out of the brief: `mask-gaps-s13` (rows 2, 3, 13-15, 17,
18: all pass) and `board-fixes-s13` (rows 4, 5, 16, 19, 20: all pass):
both pass.

Tally: **20 pass, 5 fail** of 25 rows (the 23 delivered: 18 pass, 5
fail; PR #1 and PR #2 pass). The fails are three leaf tasks (rows 1, 12,
23) and the two parents they sit under (rows 9, 21). Each fail names an
open `qa` + `bug` task; none is P0, since each done definition's own
steps hold (the parts' reading). Row 1 fails by qa-s14-cli's verdict (a
P1 in its listed edge cases), while row 6 passes with a P1 next to it by
qa-s14-board's (Simple view's done definition holds; the command menu
case is behaviour text): both kept as the parts wrote them.

## Bugs filed

All supervisor-level, labels `qa` + `bug` (`security` too where shown),
status `backlog`, no sprint yet (from `pm task list --label bug --json`,
"Found by QA of Sprint 14").

| Slug | P | Labels | Filed by | Counts against | Test |
| --- | --- | --- | --- | --- | --- |
| `qa-bug-goal-plan-takes-other-requests-tasks` | P1 | qa, bug | qa-s14-cli | request-planner-mode | `test_cli_sprint14.py` (expected failure) |
| `qa-bug-simple-view-commands-open-hidden-panels` | P1 | qa, bug | qa-s14-board | simple-view-mode | `SimpleViewBugs::test_requests_and_activity_commands_show_something` |
| `qa-bug-goal-close-sprint-no-tasks` | P2 | qa, bug | qa-s14-cli | request-planner-mode | `test_cli_sprint14.py` |
| `qa-bug-goal-withdraw-wording` | P2 | qa, bug | qa-s14-cli | request-planner-mode | `test_cli_sprint14.py` |
| `qa-bug-request-state-tmp-file-race` | P2 | qa, bug | qa-s14-board | request-planner-mode (assistant.py write_state, older) | none (seen once in ~10 runs) |
| `qa-bug-simple-view-popovers-lose-focus` | P2 | qa, bug | qa-s14-board | simple-view-mode | `SimpleViewBugs::test_display_and_views_popovers_keep_focus` |
| `qa-bug-simple-view-keeps-owner-stripe` | P2 | qa, bug | qa-s14-board | simple-view-mode | `SimpleViewBugs::test_no_owner_stripe` |
| `qa-bug-cmdk-enter-runs-recent-not-top-match` | P2 | qa, bug | qa-s14-board | older (cmdk.js), seen via simple-view-mode | `CommandMenuEnter::test_enter_runs_the_top_match` |
| `qa-bug-combobox-reclick-same-point-no-select` | P2 | qa, bug | qa-s14-board | leftovers-board-fixes-s12 (2) | `Leftovers::test_combobox_escape_then_click_same_point_selects_text` |
| `qa-bug-usage-error-echoes-split-or-dash-value` | P2 | qa, bug, security | qa-s14-hosts-security | argparse-errors-echo-values | `UsageErrorsInProcess.test_usage_split_*`, `UsageErrorsCli.test_split_value_through_cli` |
| `qa-bug-url-password-at-then-symbol-kept` | P2 | qa, bug, security | qa-s14-hosts-security | qa-bug-url-password-hash-empty-user-ipv6 | `S13Variants*.test_url_at_then_*`, `Adversarial.test_url_at_then_symbol` |
| `qa-bug-unquoted-password-with-stop-char-kept` | P2 | qa, bug, security | qa-s14-hosts-security | qa-bug-quoted-password-cut-at-punctuation | `Adversarial.test_unquoted_stop_char_*` |
| `qa-bug-escaped-json-u0022-quotes-kept` | P2 | qa, bug, security | qa-s14-hosts-security | qa-bug-escaped-json-password-kept | `S13Variants*.test_ej_u0022_quotes` |
| `qa-bug-assigned-secret-over-256-chars-tail-kept` | P2 | qa, bug, security | qa-s14-hosts-security | qa-bug-quoted-password-cut-at-punctuation | `S13Variants*.test_qp_*_300` |
| `qa-bug-curl-u-joined-password-kept` | P2 | qa, bug, security | qa-s14-hosts-security | qa-bug-password-name-suffix-and-flag-forms | `S13Variants*.test_nm_curl_u_joined` |
| `qa-bug-whsec-base64-starting-with-slash-kept` | P2 | qa, bug, security | qa-s14-hosts-security | qa-bug-whsec-base64-secret-partly-kept | `S13Variants*.test_whsec_starts_with_slash` |
| `qa-bug-aws-id-joined-by-underscore-in-task-text` | P2 | qa, bug, security | qa-s14-hosts-security | qa-bug-aws-id-joined-in-identifier | `S13Variants*.test_akia_text_*` |
| `qa-bug-overmask-word-value-after-meta-name` | P2 | qa, bug, security | qa-s14-hosts-security | qa-bug-password-name-suffix-and-flag-forms (mask-gaps-s13) | `OverMaskCamelNames.*`, `test_security_s12.TextMasking.test_keep_camel_word_value` |

18 bugs: 0 P0, 2 P1, 16 P2; 9 from security, 3 from CLI, 6 from board, 0
from the tidy and this report. The masking variants (rows 2, 3, 13, 14,
17, 18) pass: each fix's own cases hold and the bugs are new shapes next
to them, so they don't count against those rows.

## Tidy changes (qa-s14-tidy)

On main `8606b5e`; details in [sprint-14/tidy.md](sprint-14/tidy.md):

- README split: `test_cli_sprint9/11/12/13.py` read `README_AGENTS.md`
  for the moved reference content (5 tests).
- Fixed bugs, markers removed: `test_security_s13.py` 101 (the 7 Sprint 13
  security bugs), `test_board_s13.py` 3 (picker scroll, phone header,
  "No milestone"), `test_cli_sprint13.py` 1 (`pm status` duplicates).
- Intended changes followed: `pm status`'s head line with "(N closed as
  duplicates)"; the closed burn-up `(6, 2)` -> `(6, 1)` (triage #58); on a
  phone the plugin link is a Filters row (`filters:a.plugin-nav-row`).
- Result: all 6 touched modules OK, no marker left in any Sprint 13 module.

## PM decisions recorded

- **Phone header** (`qa-bug-phone-header-overflows-with-plugin-link`):
  counted against its task (leftovers-from-board-leftovers-5 /
  board-leftovers-6 stay fail in docs/qa/sprint-13.md) and fixed in
  board-fixes-s13; re-tested pass (row 5); its marker was removed with no
  extra check.
- **Masker exemptions** (a value starting with `/`, `.` or `~`; one `.`
  between letters): stay as documented limits, not bugs. Their `LIMITS`
  skips in `test_security_s13.py` stay; the adversarial pass in
  `test_security_s14.py` skips and counts them (`Adversarial.test_exempt_counted`).

## Our own suite: one known regression marked

`tests/qa/test_security_s12.py::TextMasking.test_keep_camel_word_value`
(Sprint 12's over-masking guard, a `passwordPolicy: MinLength12Chars`
style text) fails on main since mask-gaps-s13 (09c7b8d), which reads
camelCase names such as `passwordPolicy` as secret names. Filed as
`qa-bug-overmask-word-value-after-meta-name` (P2). This report marked that
one test `expectedFailure` (`OPEN_TEXT_BUGS` in the module, comment naming
the slug); the module now runs **313, OK, 1 expected failure, 39 skipped**.

## Triage items filed by QA

| # | From | Item | Now |
| --- | --- | --- | --- |
| 63 | qa-s14-cli | SKILL.md step 6 still says the sprint of a declined goal "stays, so close or reuse it"; its CLI table has no `pm sprint delete` or `pm request` rows | accepted as `leftovers-s15-b-1` (backlog) |
| 64 | qa-s14-hosts-security | Plugin-trust and masking docs (docs/plugins/authoring.md, design.md, plugin_cli.py and text_mask.cli_writer docstrings) name only `CLAUDECODE` and `PM_AGENT`; changes/antigravity-support.md says `ANTIGRAVITY_*` | accepted as `leftovers-s15-b-2` (backlog) |
| 65 | qa-s14-hosts-security | install.sh does not check `HOME`: an empty HOME would link into `/.agents`, `/.claude`... (not run) | accepted as `leftovers-s15-b-3` (backlog) |
| 67 | pm merge (qa-s14-board) | Flaky `test_task_auto_archive.ArchiveAPITest.test_include_and_only` (`duplicate column name: auto_merge`, passed on retry) | new |

## Modules re-run

Every module under `tests/qa` on this branch (`squad/qa` `54b6f2f` + main
**`fc0f425`** + this report's test changes), each alone with
`python3 scripts/qa/run_modules.py OUTDIR MODULE`, in three chains side by
side (CLI, security, browser; the browser modules one at a time). Chrome
present: no module skipped.

| Module | Ran | Result | Expected failures | Skipped | Secs | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| `test_cli_sprint9.py` | 61 | OK | 0 | 0 | 916 | |
| `test_cli_sprint10.py` | 46 | OK | 0 | 0 | 553 | first run 2 failures: a race in the test, fixed (below) |
| `test_cli_sprint11.py` | 35 | OK | 0 | 0 | 241 | |
| `test_cli_sprint12.py` | 41 | OK | 0 | 0 | 699 | |
| `test_cli_sprint13.py` | 15 | OK | 0 | 0 | 464 | |
| `test_cli_sprint14.py` | 53 | OK | 3 | 0 | 901 | the 3 CLI bugs |
| `test_hosts_s14.py` | 28 | OK | 0 | 0 | 254 | |
| `test_security_s11.py` | 150 | OK | 0 | 0 | 970 | with `BoardInChrome` |
| `test_security_s12.py` | 313 | OK | 1 | 39 | 251 | the marked over-mask |
| `test_security_s13.py` | 404 | OK | 0 | 54 | 350 | |
| `test_security_s14.py` | 182 | OK | 42 | 3 | 535 | first run 2 unexpected successes: dash-first fixed on main (below) |
| `test_board_core.py` | 29 | OK | 0 | 0 | 244 | |
| `test_board_s10.py` | 37 | OK | 0 | 0 | 369 | |
| `test_board_s11.py` | 27 | OK | 0 | 0 | 647 | |
| `test_board_pages.py` | 57 | OK | 0 | 0 | 274 | |
| `test_board_pages_s10.py` | 31 | OK | 0 | 0 | 250 | |
| `test_board_pages_s11.py` | 32 | OK | 0 | 0 | 502 | |
| `test_board_scroll_bottom.py` | 5 | OK | 0 | 0 | 45 | |
| `test_board_s12.py` | 32 | OK | 0 | 0 | 2071 | |
| `test_board_pages_s12.py` | 29 | OK | 0 | 0 | 476 | |
| `test_board_s13.py` | 19 | OK | 0 | 0 | 361 | |
| `test_board_s14.py` | 43 | OK | 4 | 0 | 972 | first runs: Chrome start timeout under load, then 12 failures + 1 unexpected success from Sprint 15 changes (below); run alone after the fix |

22 modules, 1,669 tests, all OK; 50 expected failures (each an open bug
named in its test), 96 skipped (documented limits), 0 unexpected
successes after the changes below.

Unexpected results, investigated:

- **`test_cli_sprint10.py` `MergeLockPerTarget.test_wait_blocks_then_merges`,
  `test_integrate_wait`** (2 failures, stderr `''`): a race in the test,
  not the product (`merge_train.py` unchanged since `3040580`). The tests
  slept 1.5 s and then let the first merge finish; with three chains
  running, the waiting `pm` reached the lock only after it was free, so it
  never printed "waiting for the merge into main". Fixed: they now read
  the waiting process's first stderr line before releasing (class 7 of 7
  OK alone, module 46 OK).
- **`test_security_s14.py` `test_usage_dash_first`, `test_usage_dash_first_json`**
  (2 unexpected successes): fixed on main by leftovers-s15 (`usage_mask.elide`
  in `cli._fail`, 7937841, Sprint 15). Marker removed with a comment
  (`USAGE_FIXED`); the split-value half of
  `qa-bug-usage-error-echoes-split-or-dash-value` stays an expected
  failure (42 left).
- **`test_board_s14.py`**: 12 Simple view tests failed with one extra
  header item, `button#ask-head`: Simple view now keeps an "Ask the PM"
  button in the header from 641 px (simple-view-ask-button, Sprint 15, an
  intended change, `changes/simple-view-ask-button.md`). The test's keep
  list (`BAR_KEEP`) now includes it. `SimpleViewBugs::test_display_and_views_popovers_keep_focus`
  was an unexpected success: `qa-bug-simple-view-popovers-lose-focus` is
  fixed on main by leftovers-s15 (4b57b33); marker removed. Its task is
  still `backlog`. The first attempt (alongside the CLI chain) never
  started: a Chrome CDP timeout in `setUpModule`, gone when run alone.

Bugs fixed on main since the parts ran (by Sprint 15 work; their tasks
are still `backlog`, for the PM to close or re-test):
`qa-bug-simple-view-popovers-lose-focus` (whole) and the dash-first half
of `qa-bug-usage-error-echoes-split-or-dash-value`. Every other bug's
expected failure still fails on `fc0f425` (`qa-bug-request-state-tmp-file-race`
has no test), so they are still open.

No new bug was filed by this report.

## Not covered / caveats

- The parts tested `8606b5e`; this report re-ran the modules on `fc0f425`,
  which holds Sprint 15 work (leftovers-s15 touches Simple view's
  popovers and command menu, `request_goal.py`, `usage_mask.py`,
  `sprint_delete.py`). Sprint 15 features are for Sprint 15's QA.
- Not run (unsafe): install.sh with `HOME` empty (triage #65). Not
  verified (no host installed): that Codex and Antigravity read the linked
  folders.
- Headless stand-ins: CDP touch and wheel events; drag and drop in Simple
  view not driven (the Move menu was).

## pm test on this branch

`pm test /Users/gribeiro/projects/.pm-worktrees/servicepm/qa-s14-report`
(main `fc0f425` + squad/qa + this report): **PASS** (compile, changelog,
logo, tests, smoke), 322.7 s. The parts: PASS in qa-s14-tidy (129.8 s),
qa-s14-cli (382 s) and qa-s14-hosts-security; qa-s14-board merged into
squad/qa through `pm merge`'s test run (flaky #67 seen there).
