section: Added
- Draft a saved job from your words: `pm skill draft start "TEXT"` (and `POST /api/skills/<project>/drafts`) starts an assistant that asks up to two rounds of questions about what the job reads, writes and spends, then drafts every field of the saved job with its assumptions.
- `pm skill draft answer`, `show`, `list`, `save`, `cancel`, `retry` and `discard` (and the matching board routes, loopback only for writes): only you save a draft, through the same checks as `pm skill add`; the assistant only writes the draft.
