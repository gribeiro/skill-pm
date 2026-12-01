# QA Sprint 19: tidy the QA suites for the current main

Task `qa-s19-tidy`, branch `pm/qa-s19-tidy`. Run 1 (stopped for machine
load; its work committed as `2c3b77b`) and run 2 (this file), 2026-11-30.
Main merged into the branch in run 2 (main at `73c66b0`: masking promise
P6 `2342847`, the P7 UUID fix `0117957`, `pm serve --lan`, the knowledge
base's starter entry; no conflicts).

Every module ran alone with `python3 scripts/qa/run_modules.py --browser`
(one at a time, one headless Chrome at a time), each `pm` and board server
on a temp `HOME`, `PM_DB`, `PM_HOME`, `PM_INSIGHTS_AUTO=0`,
`PM_SECRETS=file`, free ports. The machine's load average was 100 to 160
throughout run 2 (another QA worker's Chrome and other suites).

## One row per failure

| Test | Cause | Commit | What changed |
| --- | --- | --- | --- |
| `test_kb_s16.TestAppendOnly.test_correct_adds_and_keeps_the_first`, `.test_kind_change_keeps_attempts` (the `**Outcome:** failed.` and `### 1. failed:` pins) | Product, intended: every outcome now says claimed or observed | `cddef65` | Pins read `failed (claimed)` |
| `test_kb_s16.TestBriefs.test_every_body_field_stays_inside_the_fence_byte_for_byte` (`pm kb show` text inside the brief) | Product, intended: `pm kb show` explains claimed / observed in a paragraph under Attempts; a brief says it once in its own instructions | `cddef65` | The test drops that paragraph before comparing |
| `test_kb_s16.TestImport.test_claims_are_marked_imported_never_checked_here` | Product, intended: "checked at review" became "the file says it was claimed / observed by qa" | `cddef65` | Pins the new words |
| `test_kb_s16.TestEndToEnd.test_worker_cycle` (`self-reported` in the next brief) | Product, intended: "self-reported" became "claimed" | `cddef65` | Pins `**Outcome:** worked (claimed)` and no "observed by" above the instructions |
| `test_kb_s16.TestDocs.test_design_guide_readme` | Product, intended: README's first section is now "Set it up with your agent", Features comes after it | `f3d70fa` | Looks for `pm kb` in the Features section by name |
| `test_kb_s16.TestImport.test_imported_observation_heading_says_the_file_says` (new, expectedFailure) | Product regression: an imported outcome's heading reads plain "(observed by qa)" while its line says "the file says" | `cddef65` | Filed `qa-bug-kb-import-heading-says-observed` |
| `test_board_kb_s16.TestKnowledgePage.test_6_board_and_cli_agree_on_who_checked` | Product, intended: board and CLI both say claimed / observed (the board capitalised) | `cddef65` | Board labels must equal the CLI's, capitalised |
| `test_board_core.BoardCore.test_logo_on_phone` | Product, intended: the phone Filters disclosure fits about one screen; the mark and the page links share its first, wrapping row | `14a2aaa` | Nothing the disclosure brings sits above the mark (was: the mark's row alone above every control) |
| `test_board_pages_s10.TestSettingsBoardOptions`, `TestPrefsTwoBrowsers` (mode switch on Settings > Board) | Product, intended: every view takes the Board's give-way steps, so the header's mode switch (first in the page) has given way at 1440 on `/settings` too | `6e7227d` | The tests use Settings > Board's own switch (`.tg-mode [data-theme-choice=...]`) |
| `test_cli_s15` (lazy parser equals the full one; `scripts/qa/s15_cli_lib.py`) | Test: the full-parser reference wrapped `cli.build_parser` without its new `defer` argument | `2d1c0b4` | The wrapper passes `defer` on |
| `test_hosts_s14.InstalledContent` (`pm --version` in an env built from nothing) | Test: the env lacked `PM_INSIGHTS_AUTO=0` and `PM_SECRETS=file` | (since `e670be5`) | Both set |
| `test_security_s12.TextMasking.test_keep_path`, `.test_keep_module_path` (expectedFailure) | Product regression: a path or dotted name holding a secret word after a describing name is masked | `edcc3c9` | Filed `qa-bug-overmask-path-dotted-code-after-name`; `OPEN_TEXT_BUGS` names it |
| `test_security_s13.TextMasking.test_keep_code_hash_call` (expectedFailure), `OverMaskCli.test_keep_cases` | Same regression (`password_hash = bcrypt.hashpw(...)`) | `edcc3c9` | Same bug; `test_keep_cases` leaves the open case to its own expected failure |
| `test_cli_sprint12.SprintMilestonesCli.test_sprints_progress_status_and_duplicates` (expectedFailure) | Product rule, wrong: `pm sprint start` refuses a sprint that is not next in the run order without `--out-of-order`, also when no roadmap goal is involved. The fix (`--out-of-order` only when a roadmap goal's sprint is involved) is task `roadmap-shows-pm-saw-order`, not yet on main at `73c66b0` | `108b2c7` | Left as expectedFailure naming `roadmap-shows-pm-saw-order` (run 2 corrected the comment: the rule is wrong, not the test). Remove the marker when that task merges: the test then passes unchanged and an unexpected success fails the module |

| `test_board_s13.GroupedPickers.test_header_picker_groups_as_pm_sprint_list` (`#closed-toggle` not visible at 1440) | Product, intended: on the Board's full row Show closed gives way to the view links | `01f258e` | Clicks it where it shows, else checks the header says it gave way (`data-room` holds "closed") and switches it by script |
| `test_kb_s16.TestImport.test_imported_observation_heading_says_the_file_says` | Bug fixed on main (`1b57302`) | - | expectedFailure removed (run 2) |
| `test_cli_sprint12` README Settings sections, `pm serve --status` | Product, intended: nine sections (Settings > Network); a loopback server prints "not reachable from your network (loopback only)" | `43032a9` | Pins the new words |

The run was stopped by the user on 2026-11-30 before its results were
written; the rows above and the results below were finished by
`qa-s19-land-what-is-done` on 2026-12-01.

## Main's masking changes (P6, P7)

`2342847` (P6: a URL password right before Markdown `**` or `~~`) and
`0117957` (P7: a UUID after a secret's name whatever its first group
holds) change no QA result: `test_security_s12` and `test_security_s13`
give the same results as run 1 (only the open over-mask bug's three
expected failures), and `test_security_s18` was not re-run (masking is
frozen: conv-masking-is-frozen). The promises
themselves are the security worker's to re-test.

## Results

Run 2 (stopped), logs in `/tmp/qa-s19-tidy-run2f`:

| Module | Result |
| --- | --- |
| `test_board_s11` | 27 run, 1 error: `TouchHeaderCounts.test_two_then_three_digit_counts` (3 digits, 1440 dark, /inbox): CDP socket timed out under load (not a product failure) |
| `test_board_s13` | 18 run, 2 errors: `DuplicateCounts.test_closed_sprints_strip_and_burnup` (CDP timeout) and `GroupedPickers` (`#closed-toggle` not visible; fixed above) |
| `test_board_scroll_bottom` | 5 OK |
| `test_board_s18` | stopped mid-module: the DocsVsBoard tests it reached passed |

2026-12-01, `pm/qa-s19-tidy` with squad/qa (main of that day) merged, the
modules the last commits changed:

| Module | Result |
| --- | --- |
| `test_cli_sprint12` | 41 OK |
| `test_kb_s16` | 52 OK (the kb `setup` page main writes changes nothing here; TestMasking passes) |
| `test_board_s13` GroupedPickers, DuplicateCounts (`--browser`) | 11 OK |

Not re-run on 2026-12-01: the modules changed by run 1 and the first
commit of run 2 (`test_cli_s15`, `test_cli_sprint11`, `test_cli_sprint14`,
`test_board_core`, `test_board_kb_s16`, `test_board_pages_s10`,
`test_hosts_s14` here (run on `pm/qa-s19-home`: 29 OK),
`test_security_s12`, `test_security_s13`).

## Bugs filed

| Slug | Priority | One line | Test |
| --- | --- | --- | --- |
| `qa-bug-kb-import-heading-says-observed` | P1 | `pm kb import`: an attempt's heading reads "observed by qa" when only the import file says so | `test_kb_s16.TestImport.test_imported_observation_heading_says_the_file_says` |
| `qa-bug-overmask-path-dotted-code-after-name` | P1 | Masking over-masks a path, a dotted module name and a hash call after a secret's name (since `edcc3c9`) | `test_security_s12.TextMasking.test_keep_path`, `.test_keep_module_path`; `test_security_s13.TextMasking.test_keep_code_hash_call` |
