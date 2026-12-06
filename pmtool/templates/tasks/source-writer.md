---
description: Write a saved-job source protocol, deterministic ingest and proposal for the PM to review.
priority: P1
---
## Input

Source name: [[Lowercase source name used in source-<name>]]

[[The exact folder, service, account or collection to read, and how it is reached]]

## Selection

[[The window, limits and what the user wants to read]]

## Secrets

[[The sign-in method and any needed secret names, or none]]

## Work

1. Write `protocol.md` first. Specify Input, How it is reached, One item,
   Records, Selection, Never, Secrets and Failures. Use made-up items and
   records and describe the ordering, normalization and fields left out.
   See `docs/spikes/skill-sources.md` and `docs/sources/recipes.md` in
   SkillPM.
2. Write `source.json` and `ingest.py` from the protocol. Keep just these
   three proposal files together outside the repository. Fetch reads
   only the declared input in `reaches` using read-only calls. Take secrets
   only from fetch's stdin. Map has no access to the source or secrets.
   Use deterministic code with sorted output, no model, clock or
   randomness, and no `eval`, `exec` or shell.
3. Test with synthetic inputs and fake services. Validate both outputs:
   - `pm source check-output --from FOLDER --mode fetch --file ITEMS.json`
   - `pm source check-output --from FOLDER --mode map --file RECORDS.json`

   Never read a real account or ask the user to paste a secret or real messages.
4. Run `pm source propose NAME --from FOLDER`. Report the proposal digest
   and fixture checks to the PM, who reviews and approves it.

## Done when

- The protocol describes the agreed input and how it becomes records.
- The fixture checks pass and the same input produces byte-identical output.
- The proposal passes pm's checks and the PM has its digest for review.
