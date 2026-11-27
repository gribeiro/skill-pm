- Squad leads start their workers in the foreground: the lead's system
  prompt, the default resume message, the cut-off resume message and the
  skill's Squad-lead mode say to start all parallel workers as separate
  Agent calls in one message, never `run_in_background`, because a headless
  `claude -p` session ends with its turn and nothing re-invokes it when a
  background agent finishes. The interactive PM keeps background workers.
- `pm squad ps`, `pm status --squads`, the `squad_exit` event and the Inbox
  report a lead that exited with status 0 while its squad still had tasks
  in progress as `stop_reason: "ended_early"`; `resume_reason` starts with
  it.
