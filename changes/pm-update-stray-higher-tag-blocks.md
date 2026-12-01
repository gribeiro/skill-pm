section: Fixed
- `pm update` no longer refuses every update because one higher `vX.Y.Z`
  tag was pushed from a side branch: it takes the highest release tag on
  the history of origin's default branch and ignores the others. `pm
  update --check` says which tag it ignored and why (`ignored` in
  `--json`), and the automatic update's line on Settings names it, so the
  daily update keeps working. `--to` naming a tag off the default branch
  is still refused. Deciding this fetches nothing more than before, and
  costs the same with hundreds of tags.
