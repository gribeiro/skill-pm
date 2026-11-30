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

- [ ] Run the QA suites the brief lists, in parallel up to the squad's
      worker limit, and no others: a sprint's QA is targeted (the suites
      that cover what the sprint changed, from the squad's suite table),
      and a full regression of every suite is its own task, once per
      release (`pm qa plan --full`).
- [ ] Keep the suite table (`suites.md` in the squad's scope, columns
      Suite, Run with, Covers) up to date with the suites you add.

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
- [ ] Add a "Not run, and why" section: each suite the brief lists as
      not run, and anything else you did not run (the cost cap was near,
      a tool was missing), with the reason.
- [ ] Add regression tests or scripts for what you verified, inside the
      QA squad's scope, so the next sprint's QA re-runs them.
- [ ] Commit the report and scripts on your own branch; the supervisor
      integrates it.
