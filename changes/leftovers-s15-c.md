- Two `pm squad launch`/`resume` or `pm worker launch` of the same squad or
  task at once now start one process: a "starting" claim is written before
  the spawn, and the other launch exits with a message naming the process
  holding it (`pmtool/launch_claim.py`). Before, six at once started up to
  four squad leads, and losing worker launches left orphan processes.
- Opening one new or old database from several processes at once no longer
  fails with "duplicate column name", "table ... already exists" or
  "database is locked": each migration step re-reads the schema version
  under the write lock, and the switch to WAL waits like a write does.
- `pm` builds the argparse parser only for the command it runs (stubs with
  name and help for the others), so every call spends about 35 to 70 ms
  less CPU; help, errors and plugin commands are unchanged
  (`pmtool/lazy_parser.py`).
- `pm kb spike --all` no longer warns that a spike with a linked page has
  none, and a path mentioned in passing in a spike's "Deliverable"
  section is no longer taken as its deliverable.
- Moving a spike to Done on the board (the move menu or a drag to the Done
  lane) now saves its knowledge base page, as `pm task move SLUG done`
  does; the answer carries `kb_spike`.
- Knowledge page: Markdown tables show as real tables (text cells only,
  scrolling sideways on a narrow screen), and `**bold**` can run over a
  line break.
- `pm task lint`'s summary line names what the flagged tasks need: a done
  definition or blanks, a spike's `Deliverable:` line, or both.
- Squads page summary: "1 needs you" (was "1 need you").
- `pm stats` and the sprint retro read every task's runs in one query
  instead of two per task, and `/api/squads?sprint=` looks its sprint up
  once instead of three times.
- Knowledge base briefs that must select give convention pages a share
  of the room first (the safety page before the others, then those that
  fit the reader's role), and name the ones left out with their titles.
