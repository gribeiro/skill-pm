section: Fixed
- One rule for what needs you: a task in review needs you only when it is
  owned by you, as the Needs you list already asked "Merge this?" only
  then. `db.needs_you` (and the board's `needsYou()`) now say so, so
  `pm status`'s `needs_you` (also `--all` and `--squads`), the card's
  Review badge, the Needs me view, `/api/squads` and the Squads page's
  counts no longer count a task in review owned by the PM, a worker or a
  lead (theirs to merge). The list's own second check (`asks_you`) is gone.
  A squad lead that wants the user to accept a merge moves the task to
  review with `--owner you`, as the skill says. QA: tests/qa tests that
  move a task to review without `--owner you` and expect it under
  `needs_you` or with a Review badge need the owner.
