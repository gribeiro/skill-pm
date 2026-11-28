# QA Sprint 14: tidy the QA suites (qa-s14-tidy)

Branch `pm/qa-s14-tidy`, from `squad/qa` (`ebb54cd`) fast-forwarded to
**main `8606b5e`** (squad/qa was 38 commits behind main and fully in it), so
the modules ran against the fixed product and the split README. Only
`tests/qa/**`, `scripts/qa/**` and `docs/qa/**` changed; no product file.

Why: three things on main made Sprint 13's QA modules fail or report
"unexpected success":

1. **readme-split-humans-agents** moved the reference content (CLI and API
   tables, runner flags, docs list) from `README.md` to `README_AGENTS.md`.
2. **mask-gaps-s13** (merge `09c7b8d`) and **board-fixes-s13** (merge
   `7f4ccb3`) fixed all 11 Sprint 13 bugs, so their expected failures pass.
3. board-fixes-s13 changed three behaviours that tests pinned.

PM decisions applied: the phone-header bug was counted against its task and
is fixed (marker removed, no extra check); the masker's documented
exemptions (a value starting with `/`, `.` or `~`; one `.` between letters)
stay as limits: their `LIMITS` skips in `test_security_s13.py` are kept.

## Changes

| File | Test | What | Why |
| --- | --- | --- | --- |
| `tests/qa/test_cli_sprint9.py` | `TestsFaster.test_parallel_runner_and_docs` | reads `README_AGENTS.md` for `--serial` / `--jobs` | README split |
| `tests/qa/test_cli_sprint11.py` | `StaleBurnupCodePaths.test_no_old_route_outside_the_changelog` | `/api/x/burnup` and the `docs/plugins/ ... authoring.md` line read from `README_AGENTS.md`; the old-route check now covers both READMEs | README split |
| `tests/qa/test_cli_sprint12.py` | `ReadmeMilestones.test_cli_table_names_move`, `test_readme_says_milestones_can_be_reordered` (its neighbour) | read `README_AGENTS.md` | README split. The neighbour had no marker left (removed in Sprint 13, qa-s13-cli), so none to remove; it passes |
| `tests/qa/test_cli_sprint13.py` | `RetestFixedBugs.test_readme_milestones_reorder` | reads `README_AGENTS.md` | README split (not in the brief's list; same cause, failed the same way) |
| `tests/qa/test_cli_sprint13.py` | `DuplicateCounts.test_pm_status_lane_counts` | pins the head line `demo: 0 blocked, 1 review, 1 in progress, 2 backlog, 4 done (3 closed as duplicates)` and `--json` `duplicates: 3` | `pm status` now notes done duplicates (`cli._fmt_counts`, 106a182) |
| `tests/qa/test_cli_sprint13.py` | `DuplicateCounts.test_pm_status_head_agrees_with_its_milestone_line` | `expectedFailure` removed | `qa-bug-status-counts-done-duplicates` fixed (106a182) |
| `tests/qa/test_cli_sprint13.py` | `DuplicateCounts.test_open_done_reopened_moved` | closed S1's burn-up after g is reopened: `(6, 2)` -> `(6, 1)` | the burn-up no longer counts a duplicate reopened after the close as completed (triage #58, `burnup-duplicate-reopened-after-close`, board-fixes-s13); it now agrees with the retro |
| `tests/qa/test_board_s13.py` | `PhoneAfterEveryPage.test_by_link_then_board_back_and_forward` | `/hello` reached by `filters:a.plugin-nav-row` (was `a.plugin-nav`) | on a phone the plugin link is a row of the Filters panel, never in the header (`css/640-plugin-nav-phone.css`); the old selector raised "element a.plugin-nav is not visible" |
| `tests/qa/test_board_s13.py` | `PhoneHeaderFits.test_header_fits_at_390` | `expectedFailure` removed | `qa-bug-phone-header-overflows-with-plugin-link` fixed |
| `tests/qa/test_board_s13.py` | `GroupedPickers.test_list_scrolls_to_the_highlighted_row_and_by_wheel` | `expectedFailure` removed | `qa-bug-sprint-picker-list-wont-scroll` fixed (`combo-scroll.js`) |
| `tests/qa/test_board_s13.py` | `GroupedPickers.test_no_milestone_group_name` | `expectedFailure` removed | `qa-bug-no-milestone-group-name-uppercase` fixed |
| `tests/qa/test_security_s13.py` | 101 tests: `TextMasking` / `TranscriptMasking` cases of the 7 bugs, `IdentifierChecks.test_aws_id_joined_to_other_words`, `IdentifierVariantsCli` x3 (joined AWS id), `NewBugsCli` x12 | the `xfail()` helper and every use removed; `TEXT_BUGS`, `TX_BUGS` and the `BUG_*` names kept as the record of which case was which bug | all 7 security bugs fixed in mask-gaps-s13 (`09c7b8d`) |
| `scripts/qa/s13_security_strict.py` | - | docstring: no marker left, a strict run equals a plain one | follows the above |
| `tests/qa/README.md` | - | `test_security_s13.py` row: no expected failure left | follows the above |

Markers removed: `test_security_s13.py` 101, `test_board_s13.py` 3,
`test_cli_sprint13.py` 1, `test_cli_sprint12.py` 0 (none was left). No
marker, `known_bug` or `xfail` is left in any Sprint 13 module.

## Pass counts

Each module alone, `python3 scripts/qa/run_modules.py OUTDIR MODULE`, on
main `8606b5e` with squad/qa's files. "Before" is the module as on squad/qa
(`ebb54cd`), "after" is this branch.

| Module | Before | After |
| --- | --- | --- |
| `test_cli_sprint9.py` | 61 ran, 60 pass, **1 failure** (README), 94 s | 61 ran, 61 pass, OK, 117 s |
| `test_cli_sprint11.py` | 35 ran, 34 pass, **1 failure** (README), 87 s | 35 ran, 35 pass, OK, 136 s |
| `test_cli_sprint12.py` | 41 ran, 39 pass, **1 failure + 1 error** (README), 154 s | 41 ran, 41 pass, OK, 157 s |
| `test_cli_sprint13.py` | 15 ran, 11 pass, **3 failures** (README, status line, burn-up), **1 unexpected success**, 93 s | 15 ran, 15 pass, OK, 115 s |
| `test_security_s13.py` | 404 ran, 249 pass, 54 skipped, **101 unexpected successes**, 36 s | 404 ran, 350 pass, 54 skipped (limits), OK, 48 s |
| `test_board_s13.py` | 19 ran, 15 pass, **1 error** (plugin link), **3 unexpected successes**, 297 s | 19 ran, 19 pass, OK, 306 s |

The Sprint 12 modules (`test_security_s12.py`, `test_board_s12.py`,
`test_board_pages_s12.py`) had no marker left (Sprint 13 removed them) and
were not touched or re-run.

## Bugs filed

None: every failure was a moved README section, a fixed bug or an intended
change.

## Notes

- The brief's line numbers (cli9:290, cli11:400, cli12:1428) were checked
  against the files; cli11's README reads are at 407-414 (the test that
  starts near 400).
- `pm test /Users/gribeiro/projects/.pm-worktrees/servicepm/qa-s14-tidy`
  (main `8606b5e` + the test changes): **PASS** (compile, changelog, logo,
  tests, smoke), 129.8 s. It does not run `tests/qa` (see
  tests/qa/README.md); the per-module runs above do.
- Merging this branch into `squad/qa` also brings main `8606b5e` into it
  (a fast-forward of squad/qa's base).
