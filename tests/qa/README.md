# QA regression suite

The QA squad's own tests (scope: `tests/qa/**`, `scripts/qa/**`,
`docs/qa/**`). They check delivered done definitions end to end, against
throwaway data only: every test sets its own `PM_DB`, `PM_HOME`, `HOME` and
`PM_SECRETS=file` in a temp dir and serves the board on a free port. They
never open the real DB (`~/.claude/pm/pm.db`), the Keychain or the live
board on port 8765, and never call a model (the request assistant is
`tests/fake_assistant.py` or a missing binary).

## Running

From the repo root:

```sh
python3 -m unittest discover -s tests/qa -t .            # everything, ~10 min
python3 -m unittest discover -s tests/qa -t . -p test_cli_sprint9.py   # one file
python3 -m unittest discover -s tests/qa -t . -k test_logo              # by name
```

- `-t .` matters: the modules are imported as `tests.qa.*`.
- The browser modules (`test_board_core.py`, `test_board_pages.py`) need
  Google Chrome or Chromium (found the way `scripts/board_shots.py` finds
  it) and **skip** without it. `test_cli_sprint9.py` needs only git and
  python3.
- These are **not part of `scripts/check.sh`** / `pm test`: the parallel
  runner (`scripts/run_tests.py`) only collects `tests/test*.py`. (Known
  gap: `CHECK_SERIAL=1` / `run_tests.py --serial` uses unittest discovery
  and does pick them up; bug `qa-bug-serial-tests-run-qa-suite`.)
- `@unittest.expectedFailure` marks an open bug; the comment names its
  slug. A fixed bug shows up as an "unexpected success", which fails the
  run: remove the marker, leave a comment naming the bug and the fix
  commit, and say so in the sprint's QA report.

## Files

| File | Covers |
| --- | --- |
| `test_cli_sprint9.py` | Sprint 9 CLI and API done definitions (one class per task: storage, merge train, plugins kernel/CLI/hooks/trust/example/built-ins, labels, triage, relations, templates, auto-archive, sprint updates, model registry, worker runner, QA on sprint close, merge off main, project rename, feed prefs, squad liveness). Runs the worktree's `bin/pm` in subprocesses in temp git repos; API checks start their own `pm serve --port 0`. Report: `docs/qa/sprint-9/cli.md`. |
| `test_board_core.py` | Sprint 9 board core in headless Chrome: closed sprints, command menu, quick edits and undo, burn-up, new task, Ask the PM, labels, display options, saved views, inbox, bulk edit, relations, the design tasks (header, cards, sheet, strips, phone, touch header, sweep), the logo. Report: `docs/qa/sprint-9/board-core.md`. |
| `test_board_pages.py` | Sprint 9 board pages in headless Chrome: Settings, Models form, Plugins (with a sample plugin), Triage, comments, git links, transcripts, templates, sprint updates, auto-archive, auto-refresh, Squads pages, and accessibility (Tab order, Escape, AX tree names/roles, contrast). Report: `docs/qa/sprint-9/board-pages.md`. |

## Harness and helper scripts (`scripts/qa/`)

| Script | What it does |
| --- | --- |
| `board_qa.py` | Seeds a realistic temp DB, serves it with `pmtool.server.BoardServer`, drives Chrome over CDP (keys, mouse, touch, themes, widths). `python3 scripts/qa/board_qa.py sweep --out DIR` shoots 14 surfaces at 390/1024/1440 in light and dark and checks overflow, header rows, overlaps and contrast. |
| `board_pages_qa.py` | Same idea for the pages: temp DB, git repo, transcripts, a sample plugin. `python3 scripts/qa/board_pages_qa.py --out DIR` shoots every page at the three widths and both themes and writes `results.json`. |
| `s9_probe.py` | Runs the worktree's `bin/pm` against a throwaway DB for ad-hoc probing (`DB CWD pm-args...` or `--script DB CWD FILE`); refuses the real DB. |
| `s9_cli_defs.py` | Prints done definitions (`pm task show SLUG --json`, read-only). |
| `s9_sprint_tasks.py` | Prints a sprint's delivered tasks (`retro.done`) with titles: `python3 scripts/qa/s9_sprint_tasks.py "Sprint 9"` (`--defs` adds done definitions). Use it so the report has one row per delivered task. |
| `s9_bugs.py` | Lists tasks labelled `qa` + `bug` and all triage items (read-only), for the report's bug list. |

The `s9_*` helpers take a sprint or slugs as arguments and work for later
sprints too.
