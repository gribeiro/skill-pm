section: Fixed
- `pm orient` says when the repository's git folder can't be written (a
  host sandbox such as Codex's workspace-write keeps `.git` read-only), in
  one line with the likely cause and the fix, and as `git_not_writable` in
  `--json`; the check creates and removes one temporary file
  (`pmtool/git_writable.py`).
- The PM skill stops and reports when `.git` isn't writable or worktree
  creation fails, instead of working in clones or copies; docs/hosts.md
  ("Codex: a PM needs .git writable") and the hosts checklist say what
  Codex's sandbox settings allow, what each costs, and a probe for the
  open questions.
