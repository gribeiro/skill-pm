- The skill's squad text is generic now that squads have types. A squad
  lead reads one paragraph about its squad's type: the type's text is in
  its system prompt, every worker gets `pm squad type brief`, it answers
  the checklist `pm review` prints, never reports "nothing was run" as
  tests passing, waits for your "Merge it" when the type is reviewed by
  you, and escalates a type or tool pm refuses instead of working around
  it. The QA lead's rules are no longer in the skill: they are the `qa`
  type's, which the QA lead reads on every launch and resume. The
  supervisor gives a squad a type when its work isn't code checked by
  tests, and asks you to accept a type or grant a tool; the skill's
  command table has the type commands, and README_AGENTS.md a "Squad
  types" section.
