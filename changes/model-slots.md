section: Added
- Worker slots per model: `pm project slots gpt-6.2-sol 4` gives a model 4
  worker slots of its own beside the project's `max_workers` (so Opus keeps
  its 3 and sol runs 4 more); `pm project slots MODEL -` shares
  `max_workers` again, and `pm project slots` lists the pools. A ready task
  waits for its routed model's pool; `pm run start` and `pm worker launch`
  refuse a run on a model whose own slots are full, before anything starts.
  The idle-slots line and `pm request wait` speak per pool ("2 of 4
  gpt-6.2-sol slots free, 3 tasks ready for it"), `pm next --json` adds
  `slots` and each task's `pool`, and Settings > Project has "Slots per
  model" (`pmtool/model_slots.py`, `GET`/`POST /api/model-slots/<project>`).
  A project with no per-model slots works as before.
