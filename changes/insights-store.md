- Insights store: the AI analyst's runs, the conclusions each run writes
  (receipts, trend and actions as the page needs them) and your reactions
  (acted, dismissed, wrong, undo), schema v18. `pm insights runs`, `show`
  and `history` read them (and the API under `/api/insights/<project>/`);
  the analyst run (`PM_INSIGHTS=<run id>`) adds insights only into its own
  run with `pm insights add`, `say` and `done`, and outside `pm insights`
  it may only read. A conclusion seen in an earlier run shows "Also on
  {date}". The contract is `docs/insights-store.md`.
