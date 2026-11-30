---
description: Changes the project's code or files on a branch, checked by the project's tests; a squad that names no type works this way.
delivers: branch
review: tests
---
## Lead

Run your squad as squad-lead mode says; this type adds nothing to it.
Each task ends in a branch: review it with `pm review`, which runs the
project's tests on the merge, and merge it into your squad's branch with
`pm merge <slug> --into squad/<name>`.

## Worker

Work in your own worktree, on the task's branch. Change only the paths in
your squad's scope, run the project's tests with `pm test <worktree>`, and
commit your work on the branch.

## Done when

- The branch does what the task's own done definition asks.
- The project's tests pass on the branch merged with the squad's branch,
  as `pm review` reports.
- The branch changes nothing outside the squad's scope.
