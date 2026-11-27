# QA checklist

The standing checklist the QA squad runs at the end of every sprint. It
starts as the generic template that ships with `pm` (`pm qa checklist`
prints it); edit this copy to fit the project.

QA tests and reports. It never edits product code (only its own scope:
test scripts, reports, QA tooling), never touches the user's real data or
running services, and files every problem as a task instead of fixing it.

## 1. Delivered tasks

For each task the sprint delivered (the QA task's brief lists them, with
their merge shas and done definitions):

- [ ] Check out the base branch at or after the task's merge sha.
- [ ] Verify each point of its done definition, one by one, on the base
      branch (not on the task's own branch).
- [ ] Note pass or fail, with the command or steps you used.

## 2. Tests

- [ ] Run the project's `test_cmd` on the base branch (`pm test <worktree>`)
      and record the result.

## 3. Use the product as a user would

- [ ] Web UI: open it in a real (headless) browser at phone, tablet and
      desktop widths (for example 390, 1024 and 1440 px), in every theme
      it supports; click through every surface the sprint touched.
- [ ] CLI or library: run its public commands or API against throwaway
      data (a temporary directory or database), including the error paths.
- [ ] Accessibility: keyboard only, focus order, labels, contrast.

## 4. Regression

- [ ] Re-run the QA scripts earlier sprints added (under `tests/qa/` or
      wherever this project keeps them).
- [ ] Here: `scripts/run_tests.py --qa` (or `CHECK_QA=1 scripts/check.sh`) adds `tests/qa/` to the unit tests; without it neither mode runs them.

## 5. Bugs

File every problem as its own task, never as a fix:

- supervisor-level (no squad), labels `qa` and `bug`;
- title: what is wrong, in one line;
- detail: steps to reproduce, expected, actual, environment, and a
  screenshot or log path when there is one;
- priority `P0` if it breaks a delivered task's done definition, `P1` if
  it hurts a user, `P2` otherwise.

```sh
pm task add <slug> "<what is wrong>" --priority P0 --label qa --label bug \
  --detail "Steps: ... Expected: ... Actual: ... Screenshot: ..."
```

## 6. Report

- [ ] Write `docs/qa/<sprint-slug>.md`: the sprint, the base sha you
      tested, a pass/fail table (one row per delivered task and per
      checklist section) and the list of bugs filed.
- [ ] Add regression tests or scripts for what you verified, inside the
      QA squad's scope, so the next sprint's QA re-runs them.
- [ ] Commit the report and scripts on your own branch; the supervisor
      integrates it.

## 7. This repo (claude-pm): board and CLI

Never touch the real DB (`~/.claude/pm/pm.db`) or the user's live board on
port 8765: always set `PM_DB` to a temporary file and serve the board on a
free port.

- [ ] **Done definitions against `main`:** for each delivered task, check
      out `main` at or after its merge sha in a worktree of your own and
      verify the done definition there.
- [ ] **Tests:** `pm test <worktree>` (runs `scripts/check.sh`).
- [ ] **Board, every surface:** with `scripts/board_shots.py` (its CDP
      client drives headless Chrome; `--db` copies a DB, never opens the
      given one) shoot the board (`/`, `/squads`, `/squad/<name>` and any
      page the sprint added) at 390, 1024 and 1440 px wide, in both light
      and dark themes (the script shoots 390 and 1440; for 1024, drive its
      CDP client from a wrapper under `scripts/qa/`). Look at every shot; click through what the sprint
      changed (create, drag, filters, detail sheet, keyboard shortcuts).
- [ ] **CLI:** run the commands the sprint touched against a temp
      `PM_DB`, with `--json` and without, including the error paths (exit
      code 2 and `{"error": ...}`).
- [ ] **Accessibility:** keyboard only (Tab order, Escape, the shortcut
      keys), the accessibility tree (names and roles over CDP), and
      contrast (`scripts/contrast_check.py`) in both themes.
- [ ] **Regression:** run every earlier sprint's QA scripts under
      `tests/qa/` from the repo root:
      `python3 -m unittest discover -s tests/qa -t .` (see
      `tests/qa/README.md`; not part of `scripts/check.sh`). Since Sprint 9:
      - `tests/qa/test_cli_sprint9.py`: CLI and API of every Sprint 9
        backend task (temp `PM_DB`, `PM_HOME`, `HOME`, own `pm serve`);
      - `tests/qa/test_board_core.py`: board core surfaces in headless
        Chrome (harness `scripts/qa/board_qa.py`; layout sweep:
        `python3 scripts/qa/board_qa.py sweep --out DIR`);
      - `tests/qa/test_board_pages.py`: Settings, Models, Plugins, Triage,
        Squads pages, transcripts, git links, accessibility (harness
        `scripts/qa/board_pages_qa.py`; screenshots:
        `python3 scripts/qa/board_pages_qa.py --out DIR`);
      - helpers: `scripts/qa/s9_sprint_tasks.py "Sprint N"` (delivered
        tasks of a sprint, one per line, so no task is missed),
        `scripts/qa/s9_cli_defs.py SLUG...` (done definitions),
        `scripts/qa/s9_bugs.py` (QA bug tasks and triage items),
        `scripts/qa/s9_probe.py` (ad-hoc CLI probes in a temp world).
      The browser modules skip without Chrome. An `expectedFailure` names
      an open bug: when it turns into an "unexpected success" the bug is
      fixed; remove the marker and say so in the report.
- [ ] **Bugs:** each one its own supervisor-level task, labels `qa` and
      `bug`: steps to reproduce, expected and actual, and a screenshot path
      (keep screenshots under `docs/qa/shots/<sprint-slug>/`); `P0` if it
      breaks a done definition.
- [ ] **Report:** `docs/qa/<sprint-slug>.md` with a pass/fail table (one
      row per delivered task, one per board surface and width, one for the
      CLI, one for accessibility) and the bug list.
- [ ] **Regression tests:** add tests under `tests/qa/` for what you
      verified, so the next sprint re-runs them.
- [ ] QA never fixes product code: anything outside `tests/qa/`,
      `docs/qa/` and `scripts/qa/` is a bug task, not a commit.
