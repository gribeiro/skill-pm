- Squad message threads: one thread per squad between you, the PM and the
  squad's lead (`pm squad thread|say|ask|answer|read|threads`, the API
  under `/api/squads/<project>/<name>/messages`, schema v17). Who may write
  comes from who the caller is (a lead only in its own squad's thread),
  each reader has its own read mark, the lead's questions to you use the
  request form, and what reaches a lead's prompt is fenced as reference
  data. The contract is `docs/squad-messages.md`.
