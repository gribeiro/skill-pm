- Roadmap store ("Plan future sprints"): one roadmap per project with your
  vision, a dialogue with the product owner run (text, questions, answers)
  and proposed sprint goals in order (proposed, approved, planned with the
  sprint's name, removed), in schema v16. `pm roadmap show|vision|say|ask|
  answer|approve|unapprove|planned` and `pm roadmap item
  add|update|move|remove|restore`, all with `--json`, and the board API
  under `/api/roadmap/<project>`. Only you approve; the product owner run
  (`PM_ROADMAP`) may only say, ask and propose, and never creates sprints
  or tasks; the PM may only mark approved goals planned. The contract is
  `docs/roadmap.md`.
