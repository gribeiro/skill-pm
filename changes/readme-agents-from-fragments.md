- README_AGENTS.md's shared tables and lists (every command table and the
  notes under it, the JSON API table, the board's What it shows, Keyboard
  shortcuts and Settings lists, Development and Docs) are generated from
  per-feature fragments, `reference/<task-slug>.md`, sorted by each entry's
  key, then file name (`scripts/reference.py`, `reference/README.md`). The
  rendered page is unchanged: the only new lines are one HTML comment per
  region. `scripts/check.sh` runs `--check`, which catches a broken fragment,
  a line twice and a hand edit in a region, and passes a file that is only
  behind its fragments, so feature branches never touch the same lines.
- `pm merge` (single, batch) and `pm squad integrate` run the project pref
  `merge.regenerate` (a shell command) in the merged tree right after the
  merge commit and fold the files it changes into that commit; this repo
  uses `python3 scripts/reference.py --write`.
- The CLI index is a cache in `pmtool/__pycache__/` that `pm` rebuilds when a
  `*_cli.py` module changes; `pmtool/cli_index.json` is gone, and with it
  the rewrite after every merge.
