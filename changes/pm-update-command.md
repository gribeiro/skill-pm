- `pm update` brings an install to the newest release: it moves the checkout
  `~/.skillpm/app` links to onto the newest annotated `vX.Y.Z` tag on
  `origin` (fast-forward on `main`, else detached), after a database backup,
  then re-runs `./install.sh` when it changed and moves the board to the new
  code. It refuses, changing nothing, on local changes, local commits,
  running work or a failed fetch, and a development checkout ahead of the
  release is left alone. `--check`, `--dry-run`, `--json` and `--to vX.Y.Z`
  (docs/releasing.md, "Updating an install"). `pm home status` shows the
  last update.
