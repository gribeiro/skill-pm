- `pm task relate B duplicate A` when A is already a duplicate of B now
  says "A is already a duplicate of B, so B can't be a duplicate of A
  (that would be a cycle)" instead of suggesting B be a duplicate of itself.
