- Triage page: a render while its list is loading no longer starts
  another load (with slow replies none landed), and after a project
  switch the other project's items are gone at once ("Loading triage…"
  until the new ones arrive) (`static/triage.js`).
- Insights: dismissing an insight takes an optional reason, as the design
  said (`pm insights dismiss INSIGHT [REASON]`, the board's "Why dismiss
  it? (optional)"; marking one wrong still needs what is wrong). The
  check behind `pm insights add` reads files from the repository `pm
  --repo` names (`insights_store.verify`).
