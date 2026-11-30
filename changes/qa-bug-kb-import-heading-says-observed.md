- Knowledge base, imports: an import file is text anyone can write, so
  an imported outcome is now always a claim, and what its file says
  about who saw it is shown as the file's statement everywhere. An
  attempt whose file says `checked_by: qa` read "### 1. worked (observed
  by qa)" in `pm kb show` and every brief, counted as observed, and was
  missing from `pm kb list --claimed` and `knowledge.claimed`. Now it
  reads "worked (imported, the file says observed by qa)" (or "worked
  (imported claim, not yet observed)" when the file says claimed), the
  counts say "1 worked (claimed)", it waits in `pm kb list --claimed`
  ("imported claim, the file says by qa"), `pm status` and QA's sprint
  task, and the Knowledge page shows the same words with Confirm and
  Refute. QA's `pm kb confirm` or your Confirm observes it. Outcomes
  imported earlier read the same way. `pm kb import` says "the file says
  recorded by qa" and that imported outcomes are claims here; a file's
  `basis: observed` is noted as coming in as a claim, so an export
  imported into another project never turns a claim into an observation.
  The seed's outcomes from QA reports (`docs/kb/seed/servicepm.json`) now
  wait to be confirmed.
