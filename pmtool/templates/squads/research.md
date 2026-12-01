---
description: Answers a question from sources: every source opened and cited, every claim attributed, what could not be verified said plainly.
delivers: document
review: checklist, agent
needs: web
scope: docs/research/**
template: spike
---
## Lead

Each task is one question. Plan a research task, then a verification task
for a different worker that depends on it: the verifier opens every source
the document cites and checks that it says what the document claims.
Review the document against the checklist below and answer each item in
the run's verdict. A claim the verifier could not confirm is corrected,
marked as unconfirmed, or removed.

When the question ends in a choice, write up the options with what each
one costs and ask the user with `pm task ask`; don't choose for them.
Your workers need web access to open their sources: if a worker cannot
open a page, it says so in the task's notes and you treat the claims that
rest on it as unverified. Never accept an answer written from memory.

## Worker

Answer the task's question from sources you open yourself: web pages,
papers, documentation, data, the project's own files. Cite each source
where you use it, with its link or path and the date you read it.
Attribute every claim to a source, or mark it as your own reasoning.

Never cite a source you did not open, and never fill a gap from memory. If
you could not open a source or could not confirm a claim, write that
plainly where the claim is. Where sources disagree, say so and give each
side. End the document with what you could not verify and the open
questions.

As the verifier, open every source the document cites, check each claim
against it, and list each claim you could not confirm with the reason.
Don't rewrite the document yourself.

## Done when

- The document answers the question asked, or says plainly why it cannot.
- Every claim names a source that was opened, or is marked as the
  author's own reasoning.
- Every source is cited with its link or path and the date it was read.
- What could not be verified is listed in its own section.
- A worker other than the author opened every cited source and checked
  each claim, and each claim it could not confirm was corrected, marked as
  unconfirmed, or removed.
