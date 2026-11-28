- Knowledge base guide (`docs/kb/guide.md`): what it is for, the two kinds
  of entry, how to write a good problem entry, how briefs use it,
  self-reported and checked outcomes, masking, turning it off, and what it
  is not.
- `pm kb import FILE [--dry-run]` adds entries, attempts and outcomes from
  a JSON file. It is idempotent and never overwrites what is stored; the
  file's author, task, commit and date are kept as imported claims, and an
  imported outcome counts as checked only when the file says who checked
  it.
- A first set of entries drawn from this repository's history, ready to
  import: `docs/kb/seed/servicepm.json` (10 recurring problems with every
  attempt and outcome, and 4 convention pages).
