section: Security
- `pm kb import --author pm|lead|qa` is checked like every other kb write.
  A spike page saved by an agent that may not write as the PM defaults to
  author `lead` (a squad lead) or `agent`, not `pm`. `pm hooks remove` is
  the user's, like `pm plugin disable`.
- `hosts.SUBAGENT_MARKERS`: a table, per host, of a variable that marks a
  sub-agent sharing its parent's session id, so pm can treat it as a
  sub-agent of that session. It is empty: Claude Code's Agent-tool
  sub-agents have the same environment as the main session, so they still
  count as the PM (docs/hosts.md, "Sub-agents that share their parent's
  id").
