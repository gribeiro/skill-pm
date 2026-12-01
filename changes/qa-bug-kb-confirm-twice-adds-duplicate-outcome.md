section: Fixed
- `pm kb confirm` run twice with the same observation (same author,
  status and observed text) no longer records it twice: the second run
  adds nothing, says "already recorded, nothing added" and exits 0
  (`already_recorded` in `--json`).
