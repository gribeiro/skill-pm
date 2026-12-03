section: Fixed
- With worker slots per model, the board's idle-slots line shows a line for each pool with free slots and ready work, the shared pool first ("1 of 3 shared worker slots free, ...", "2 of 4 gpt-6.2-sol worker slots free, 3 tasks ready for it (...)"), then each full pool tasks wait for. `GET /api/projects/<name>/slots` gains `pools` (every pool's entry) when the project has per-model slots.
- `pm pm hold` shows every pool, one line each (and `pools` in `--json`), not only the first.
- The text the PM reads (`pm status`, `pm next`, `pm request wait`) says "Start a worker on each free slot now ..." once, however many pools are idle.
- A project with no per-model slots reads and shows exactly as before.
