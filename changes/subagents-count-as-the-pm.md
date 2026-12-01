section: Security
- A Claude Code `Agent` sub-agent no longer counts as the PM. It shares the
  PM's session id, so pm tells it apart by `AI_AGENT=claude-code_<version>_agent`,
  which Claude Code sets only for sub-agents (`hosts.SUBAGENT_MARKERS`, a
  table per host). Such a session is a sub-agent of the PM: PM-only commands
  (with or without `--force-pm`), `pm pm release` and `--author pm|lead|qa`
  are refused, it never claims the role, and its commands keep the PM's
  session fresh. The PM's own commands from its main session are unchanged
  (docs/hosts.md, "Sub-agents that share their parent's id").
- `pm kb import --author pm|lead|qa` is checked like every other kb write;
  a spike page saved by an agent that may not write as the PM defaults to
  author `agent`, not `pm`; `pm hooks remove` is the user's, like
  `pm plugin disable`.
