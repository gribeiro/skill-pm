## development.list

46 - **Host-neutral wording** is pinned by `tests/test_host_neutral_wording.py`: the skill, command help, error and refusal messages, the board, README.md, README_AGENTS.md (its `reference/` fragments) and `docs/` (not `docs/qa`) say "host", or name Claude Code, Codex and Antigravity, where they mean the host. Every place that still says Claude is in its `ALLOWED` list with a reason; those ending "until host-runner lands" are what still runs only through the `claude` program. A new place fails the test with what to do.
