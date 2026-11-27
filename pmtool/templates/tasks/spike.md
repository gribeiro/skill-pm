---
description: A question to answer before building: time-boxed research that ends in a written recommendation, with no product code.
title_prefix: Spike:
priority: P2
labels: spike
---
## Question

[[The one question this answers, e.g. "Can we store attachments without a DB migration?"]]

## Why it matters

[[The decision that waits on the answer]]

## Time box

[[At most how long, e.g. "half a day"]]. At the time box, stop and write up what you have.

## What to look at

[[Code, docs, prior art or experiments to try]]

## Deliverable

A short doc at [[where, e.g. docs/spikes/attachments.md]] with the options considered, their trade-offs (effort, risk, what each rules out), a recommendation, and the follow-up tasks it implies. No product code: experiments stay on the branch and are not merged.

## Done when

- The doc exists, answers the question with a recommendation and lists the follow-up tasks.
- No product code changed: the branch adds only the doc (and throwaway experiments marked as such).
