# QA pins that break on intended product changes (qa-unpin-brittle-tests)

Source: KB `qa-tests-pin-what-main-changes`. Inventory by Grep over
`tests/qa` (no runs), budget-capped: the seed list (pins that broke in
Sprints 19-20) is complete; the rest is what cheap greps found, not every
pin there is. Line numbers are on branch `pm/qa-unpin-brittle-tests`.

Rule for new QA tests: assert the promise, not the incidental. Facts
(running, the URL, the option names, the section titles the product
registers) instead of the sentence around them; counts from the product's
own source or tests instead of a number in the test; filter rows by slug
instead of taking the first row; allow event kinds you don't test.

## Fixed here (CLI side)

| Test | Kind | Was | Now |
|---|---|---|---|
| `test_cli_sprint12` `InsightsMilestonesLeftovers.test_readme_settings_sections` | count of sections, exact sentence | README holds "has nine sections, ... Project, Milestones, Board, Models, Server, Network, Updates, Data and Plugins"; no "four/six/seven/eight sections" | Every `settingsSection({id, title})` in `pmtool/static/*.js` has its title on README's one `/settings/<section>` line; if the line says "has N sections", N is the number registered |
| `test_cli_sprint12` `ServeEnsureAndToken.test_ensure_status_stop_and_the_token` (3 asserts) | exact sentences | `pm serve --status` equals "pm: board server not running"; equals the two lines "running at URL (pid N)" + "not reachable from your network (loopback only)"; `pm serve --stop` equals "pm: no board server running" | Says "not running"; says "running" (not "not running"), holds the URL and the pid, says "not reachable"; `--stop` says "no board server" |
| `test_hosts_s14` `InstallHelpAndErrors.test_unknown_options_write_nothing` | exact sentence | "Unknown option: X (use --claude, --codex, --antigravity, --uninstall or --force)" | "Unknown option: X", and the "(use ..." part names each of --claude, --codex, --antigravity, --uninstall, --force |
| `test_kb_s16` `TestAppendOnly.test_correct_adds_and_keeps_the_first` | exact sentence | "**Outcome:** failed (claimed). 0/20" | The Outcome line says failed, claimed and 0/20 |
| `test_kb_s16` `TestAppendOnly.test_kind_change_keeps_attempts` | exact sentence | "### 1. failed (claimed): retry" | The attempt-1 heading says failed, claimed and retry |
| `test_kb_s16` `TestImport.test_claims_are_marked_imported_never_checked_here` | exact sentences | "the file says it was claimed" / "...observed by qa" | A line with "file says" ... "claimed" / "observed by qa" |
| `test_kb_s16` `TestEndToEnd.test_worker_cycle` | exact sentence | "**Outcome:** worked (claimed)" | The Outcome line says worked and claimed |

Already unpinned before this task, kept: `test_kb_s16`
`TestDocs.test_design_guide_readme` finds "pm kb" in README's `## Features`
section by heading, at any position or length (qa-s18-tidy, qa-s19-tidy);
`test_cli_sprint14` (line ~916) takes README's line budget from the
product's `MAX_README_LINES`.

## Left: needs a Chrome run (not changed)

| Test | Kind | Pin | Suggested behavioural assertion |
|---|---|---|---|
| `test_board_s19` `BoardVsSquads.sequence` (line ~831) | element/wording | Was the "Open board" button; now `.squad-card[data-squad="web"] .sq-name a` | Follow whatever link on web's row has `href` to web's board route (`a[href*="/squad/web"]` or the routeUrl the page uses), not a class path |
| `test_board_core` `test_logo_on_phone` (lines 748-780) | row order, pixel height | The mark is on the open Filters disclosure's first row (`h1.top <= min(others.top)+1`); the link is >= 43.5 px tall at 390 | Mark and name are painted and visible in the open disclosure and the link's hit target is >= 44 px; drop the "first row" order, which 14a2aaa already changed once |
| `test_board_pages_s10` `SET_MODE` (line 34-37, used at ~429) | widths/position | Settings > Board's own mode switch `.tg-mode [data-theme-choice]`, after 6e7227d gave the header's switch way at 1440 | Find the mode choice by role/label inside the Settings > Board section (`#settings` section `board`), whichever switch is shown; assert choosing it changes `prefs` theme mode |
| `test_board_s11` line ~370 | pixel width | "Filters rows past 390 px" | Keep (it is the promise: nothing wider than the viewport); take the width from the window, not 390 |
| `test_board_s10` line ~570 | pixel width | `h >= (44 if w == 390 else 24)` | Take the touch rule from the page's own (pointer: coarse) media query rather than the 390 width |
| `test_board_kb_s16` line ~221 | breakpoint | side panel shown iff `width >= 1024` | Read the breakpoint from the stylesheet's media query, or assert only at widths well inside each side |
| `test_board_s18` line ~638, `test_board_s19` line ~1652 | README sentence | 'appear at the top of the line, with "Open sprint"' | The README names the "Open sprint" control; not the sentence |

## Listed, not changed (CLI, passing on main; relax when next touched)

Exact sentences compared with `assertEqual(self.pm(...).strip(), "...")`:

- `test_cli_sprint9.py:699` `pm hello Ada`
- `test_cli_sprint11.py:359` `pm freeze off`; `:769` `pm sprint add S2`
- `test_cli_sprint12.py:289` `pm milestone reopen`; `:302`, `:304` `pm milestone move --top`; `:646` `pm sprint updates S3`
- `test_cli_sprint13.py:212` `pm request list --waiting`
- `test_cli_sprint14.py:787` `pm sprint delete E`; `:881` `pm sprint delete G --force`

Suggested: assert the JSON (`--json`) result and that the text names the
object (sprint/milestone name), not the sentence.

Event lists: the greps found only per-kind counts
(`kinds.count("merge_batch") == 1` and the like in `test_cli_sprint9/10/11/12`),
which already allow other kinds; and `test_cli_sprint13.py:134`, `:430`
compare the list of pm-authored message kinds exactly (`["close"]`,
`["text"]`), which would break if pm starts posting another kind there.
