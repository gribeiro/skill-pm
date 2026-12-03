section: Added
- Board cards say where a task will go when it is not the project's default
  model: a route chip such as `gpt-6.2-sol · Codex`, `opus · Claude` or
  `sonnet` (the PM host's own sub-agent), and `gpt-6.2-sol · can't start` in
  the failed-chip style when no runner can start it. Default-routed cards
  show nothing new. The chip's title and hidden text, and a line under the
  task sheet's Model row ("How it starts: ...", "Can't start: ..."), give
  the reason. It follows a change of the task's model or a routing rule
  without a reload, from one request per project.
- `GET /api/route-map/<project>?host=`: where each open task goes, for the
  cards (`{project, host, host_from, default_model, tasks: {slug: {model,
  by, why, default, launch}}}`).
