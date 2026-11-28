---
description: A question to answer before building: time-boxed research that ends in a written recommendation, with no product code; its write-up becomes a knowledge base page.
title_prefix: Spike:
priority: P2
labels: spike
---
## Question

[[The one question this answers, e.g. "Can we store attachments without a DB migration?"]]

## Why it matters

[[The decision that waits on the answer]]

## Options

[[The options to compare, e.g. "keep it as is", "a new table", "files on disk"; the worker adds any others it finds]]

## How to decide

[[What makes one option win: a measurement and its threshold, a limit to respect, what the user said]]

## Time box

[[At most how long, e.g. "half a day"]]. At the time box, stop and write up what you have.

## What to look at

[[Code, docs, prior art or experiments to try]]

## Deliverable

Deliverable: [[docs/spikes/NAME.md]]

A short doc at that path. Its first lines are the title and a `Decision:` line: the answer in one paragraph (what to do, and what would change the answer). Then why, the options considered with their trade-offs (effort, risk, what each rules out), and the follow-up tasks it implies. No product code: experiments stay on the branch and are not merged.

The doc is the spike's result in the knowledge base: when this task is merged (or moved to done), pm saves it as the knowledge base page for this task (kind page, tag spike, linked to the task, summary = the `Decision:` paragraph), where the user reads it (the board's Knowledge page, `pm kb show`). A worker doesn't add the page itself.

## Done when

- The doc exists at the Deliverable path, starts with a `Decision:` line, answers the question with a recommendation and lists the follow-up tasks.
- No product code changed: the branch adds only the doc (and throwaway experiments marked as such).
- After the merge, `pm kb list --tag spike` lists the spike's page (`pm merge` says so, or warns with the command to add it by hand: `pm kb spike SLUG --from FILE`).
