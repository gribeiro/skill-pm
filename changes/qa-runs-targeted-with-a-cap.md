- QA runs targeted each sprint and in full once per release. The QA
  squad keeps a suite table (`suites.md` in its scope: Suite, Run with,
  Covers); each sprint's QA brief maps what the sprint's merges changed to
  the suites that cover it and lists the others as not run, with why (no
  table: new tests for the sprint's deliveries only). `pm qa plan --full`
  adds the release's full regression task; a sprint close never does.
- A cost cap for the QA squad only: `pm project set --qa-budget USD`
  (`-` clears it) caps every launch and resume of the QA lead, the
  board's and a wake's too, unless `--budget` or `--no-budget` is given
  by hand; `pm project show`, `pm qa status` and the dry run show it. The
  QA lead's rules say to run what the brief lists, run suites in
  parallel up to the squad's worker limit, stop and report when the cap
  is near; the report and checklist gain "Not run, and why".
