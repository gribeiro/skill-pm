---
description: A change to the board or another page: behaviour, entry points, keyboard, accessibility, widths and themes to check.
priority: P1
labels: board, feature
---
## Behaviour

[[What the user sees and does, step by step]]

## Entry points

[[How the user gets to it: a button (and where it is), a command-menu entry, a keyboard shortcut, a URL]]

## Keyboard

- [[The keys and what they do]]
- Everything works without a mouse, with a visible focus ring; Esc closes and puts focus back where it came from.

## Accessibility

- Every control has an accessible name; a change that happens without focus moving is announced.
- Targets are at least 24 px (44 px on touch); motion respects reduced motion; colours meet contrast (4.5:1 for text, 3:1 for controls).

## While the page refreshes

[[What must survive a poll or re-render while it is open: typed text, focus, scroll position, an open menu]]

## Where

[[The new files (module, stylesheet, route) and any shared file that needs a one-line hook]]

## Check at

- Widths 390, 1024 and 1440 px, with no horizontal scrolling.
- Light and dark themes.

## Done when

- Tests pin the wiring (markup, hooks, API calls) and the project's test command passes.
- It was checked in a real browser at 390, 1024 and 1440 px in light and dark, with the screenshots listed in the report.
- [[The behaviour anyone can see, e.g. "choosing a template fills Detail and selects its first blank"]]
