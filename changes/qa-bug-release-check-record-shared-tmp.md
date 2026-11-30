section: Fixed
- `scripts/release.py`: two release checks recording a pass at once (two
  `--dry-run`s, or a dry run and the real run) no longer crash with
  FileNotFoundError after the check passed. Each write of
  `release-checks.json` goes through a temp file of its own in the same
  folder and a rename (`pmtool.state_file`), and the read-modify-write
  holds a lock (`release-checks.json.lock`), so neither drops the other
  project's pass.
