section: Fixed
- An answered question is no longer asked again. Answering a question the
  PM or a lead asked with `pm task ask` puts the task back where it was
  when asked (its status and owner; blocked comes back as backlog, and a
  task that was yours goes to the PM), so a finished branch in progress or
  in review merges with no move; before, it always landed in backlog and
  `pm merge` refused it. "Merge this?" is asked only for a task in review
  owned by you (in review owned by the PM, a worker or a lead it is theirs
  to merge), and not again for a branch head you already said to merge
  within the last day (new commits and it is asked again). `pm merge`'s
  refusal now says the real reason: held by you only when you own it, and
  otherwise blocked (on whom, with its note), in backlog, or already done
  (docs/needs-you.md, sections 3.1 to 3.3).
