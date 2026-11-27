- Spike: SQLite or Postgres? Decision: stay on SQLite until boards must be
  shared between machines or the write-contention test crosses its limit
  (`docs/db-spike.md`, throwaway benchmark `scripts/spike/db_bench.py`).
