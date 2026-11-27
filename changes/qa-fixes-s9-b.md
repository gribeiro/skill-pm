- `pm task relate B duplicate A` when A is already a duplicate of B now
  says "A is already a duplicate of B, so B can't be a duplicate of A
  (that would be a cycle)" instead of suggesting B be a duplicate of itself.
- Marking a parent with open sub-tasks a duplicate is refused, naming the
  open sub-tasks, unless forced (`pm task relate --force`, or "Mark anyway"
  on the board's 409); forced, those sub-tasks become top-level tasks with
  a `parent_set` event (reason `parent marked duplicate`) instead of
  staying under a done duplicate. Done sub-tasks stay as history.
