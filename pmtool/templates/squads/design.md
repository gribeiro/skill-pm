---
description: Designs how something looks and works: a note, mocks and screenshots, looked at before delivery, with the choices left for the user.
delivers: document
review: checklist, user
scope: docs/design/**
---
## Lead

Each task is one design question, answered with a note, mocks and
screenshots. Before you review a design, open its screenshots and look at
them yourself: at each width and theme the task names, or at a phone, a
tablet and a desktop width, in light and dark, when it names none. Send
back work whose screenshots are missing or show something the note does
not say.

Answer each item of the checklist below in the run's verdict. The note
lists the choices left for the user, each with its options: ask the user
with `pm task ask` instead of choosing for them. When the design is ready,
move the task to review with owner you, so the user sees it before it is
merged.

## Worker

Write the design note in Markdown, in your squad's scope: the problem, who
it is for, what you propose and why, and the options you rejected and why.
Make the mocks (HTML, SVG or images), then take screenshots of them, or of
the real product when the task changes it, at each width and theme the
task names. Put the screenshots next to the note and link each one from
it.

Look at every screenshot before you finish. Say in the note what you
checked (text fits, nothing overlaps or is cut off, contrast is readable,
targets are large enough) and what is still wrong. End the note with the
choices left for the user, each with its options.

## Done when

- The note states the problem, the proposal, why, and the options
  rejected.
- Every mock has a screenshot at each width and theme the task names,
  linked from the note.
- The lead opened each screenshot, and the note says what was checked in
  them.
- Contrast, text size and target size meet the project's accessibility
  rules, or each gap is listed in the note.
- The choices left for the user are listed, each with its options.
- The user accepted the design.
