- Knowledge base, an empty one: `pm kb brief` (worker, lead, pm, qa) and the
  briefs pm injects now say how to record even with no entries ("This
  project has no knowledge base entries yet (nothing to brief): ..." and a
  few lines: what is worth an entry, `pm kb add`, `pm kb attempt` with a
  prediction, `pm kb outcome`, an outcome is a claim), so a new project gets
  its first entries; empty only when the knowledge base is off. When no
  entry matches the task the brief says so instead of an empty fence
  (`pmtool/kb_brief.py`; kb-empty-brief-tells-how-to-record).
- `pm run finish` and `pm merge` ask in one line when a run recorded nothing
  in the knowledge base ("Did it find a cause that will come back? If so: pm
  kb add ..."; `kb_reminder.nothing_recorded` and `question` in `--json`).
  Never blocks; not for spikes; asked once per run.
- `pm kb spike SLUG` saves a spike's page while the spike is in review, read
  from its branch and marked "In review, not merged yet"; with auto-merge
  off, moving a spike to review does it. The merge replaces the page and
  drops the mark; a dropped spike's page stays, marked "From a spike that
  was not merged". A task's brief carries the spike pages of the tasks it
  depends on (`pmtool/kb_spike.py`; kb-spike-page-while-in-review).
- PM skill: the review checklist asks "Did this run find a cause that will
  come back?", the knowledge base step is a numbered procedure, and a task
  that ends in findings and no branch records them with `pm kb add`
  (`skills/pm/SKILL.md`; kb-skill-review-step-records-knowledge).
