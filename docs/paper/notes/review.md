# Adversarial review of "A harness within a harness"

Task `theory-paper-review`, 2026-11-29. Reviewer: a worker that did not write the draft (`17a3ad2`), the survey (`0debda6`) or the evidence notes (`eb73abf`). The reviewer is an agent of the same model family as all three authors, so this review is independent of their sessions, not of the method.

## 1. Method and limits

- **No web tools. I could not re-open a single URL.** Every reference verdict below is a verdict *against `docs/paper/notes/prior-work.md`*: does the paper's use of the source match the quote, the "what it is" line and the "how it differs" line recorded there, and is the source outside the notes' "Not verified" table? The notes' quotes were cut by the fetch tool at about 125 characters, so a quote may be the first part of a sentence; I checked that the paper does not present one as a full sentence or change its meaning by trimming it. **Nothing in this review confirms that any page says what the notes say.** Section 8 lists what the PM must have checked on the page.
- **Pinned sha.** All git figures re-derived at `f91e6dd07883982b3b7da09392afce1a50e1fa89`, in worktree `/Users/gribeiro/projects/.pm-worktrees/servicepm/theory-paper-review`, with `git -C <worktree> rev-list ...` / `git log ...` and `python3 -I -c` one-liners that call git (the shell allowed one command per call and no pipes). Files were read with Read/Grep at the cited file:line.
- **What I re-ran.** 34 figure groups re-derived (section 4), including every headline figure in the abstract and sections 3 and 4. The rest are marked "traced to the notes, not re-run".
- **Reading time.** Counted with `python3` over the revised paper: 4,646 words of prose before the reference list, code block excluded (4,799 with the diagram; 5,548 with references). At 238 words a minute that is 19.5 minutes for the body, so under 20, but only just. The draft's body was 4,513 words (with diagram) and grew with the review's additions; I cut repetition to bring it back under. The reference list (about 750 words) is for lookup and is not counted.
- **Placeholders.** I ran `git -C <worktree> merge --no-edit main` first (it merged `d72a53c` and earlier). `docs/paper/notes/incidents.md` is not on main, so both placeholders stay open (section 9).

## 2. References

"Verified list" means the notes' main list (1.1 to 9.4) or "Also opened and checked". "Holds" means the paper's use matches the notes. No citation in the draft came from the "Not verified" table, so none was cut. Four verified sources were added by the review ([37]-[40]) because a hostile reader would raise them.

| # | Source | What the paper uses it for | In notes' verified list? | Verdict | Note |
| --- | --- | --- | --- | --- | --- |
| 1 | Claude Code subagents | Hosts offer sub-agents; nest three layers | Yes, 2.1 | holds | Quote: "up to three layers below the main conversation". |
| 2 | Claude Code skills | Skills as task instructions | Yes, 2.2 | holds | |
| 3 | Agent Skills overview | Open format; "originally developed by Anthropic" | Yes, 2.3 | holds | |
| 4 | Claude Code agent teams | Closest vendor feature; lead, teammates, task list, blocking hooks; no nesting, no `-p`, overwrites; experimental | Yes, 2.4 | holds | "teammates that are full sessions" is from the notes' description, not a quote (section 8). |
| 5 | Claude Code headless | `claude -p`, `dontAsk` denies what would prompt | Yes, 2.5 | holds | |
| 6 | Codex subagents, skills | Codex offers both | Yes, 2.6 | holds | |
| 7 | Antigravity subagents | Ten levels, worktrees | Yes, 2.7 | holds | |
| 8 | Building effective agents | Orchestrator-workers; "simplest solution possible" | Yes, 4.1 | holds | Quoted fragment, used as a fragment. |
| 9 | Multi-agent research system | 15x tokens; coding parallelises less | Yes, 4.2 | weakened | The draft gave only the costs and said "the system uses" 15x; the quote is "multi-agent systems use about 15x more tokens than chats". It left out the same post's 90.2% gain on an internal eval, which a fair reading must include. Restated with both. |
| 10 | Effective harnesses (Young) | Marking work complete without proper testing | Yes, 4.3 | holds | Paraphrase of the quote, not presented as a quote. |
| 11 | Harness design (Rajasekaran) | Separate worker from judge; "confidently praising the work" | Yes, 4.4 | holds | |
| 12 | OpenAI practical guide | Manager pattern; human oversight for irreversible actions | Yes, 4.6 | holds | PDF quote extracted by the survey itself, the safest kind. |
| 13 | Omnigent README and post | Polly writes no code, plans, delegates in parallel worktrees, cross-vendor review, human merges; own server; "meta-harness" | Yes, 9.1 | holds | "plans, delegates ... in parallel git worktrees" and "its own server" go beyond the quoted fragments (section 8). |
| 14 | Harness Engineering study | Calls Omnigent "the first meta-harness" | Yes, 9.2 | holds | |
| 15 | Meta-Harness (Lee et al.) | The other meaning of the word | Yes, Also opened | holds | |
| 16 | cco | Director, managers, workers, worktrees, team branches | Yes, 9.3 | holds | |
| 17 | coding-pm | PM skill in OpenClaw driving Claude Code, worktree per task, merge on approval | Yes, 9.4 | holds | |
| 18 | CCPM | PM skill, GitHub Issues, worktrees | Yes, 5.3 | holds | |
| 19 | open-sdlc-skills | Team as skills, worktree per issue, "claims don't pass" | Yes, 5.4 | holds | The quote is "claims don't pass gates, artifacts do"; the paper's fragment does not change its meaning. |
| 20 | Vibe Kanban | Board over many hosts' agents; human plans and reviews; sunsetting | Yes, 5.5 | holds | "The human plans" is the notes' reading. |
| 21 | Copilot coding agent | One issue, human reviews the PR | Yes, 5.1 | holds | |
| 22 | Agentless | Simple pipeline beats complex agents on single issues | Yes, 3.3 | holds | "on single issues" is the notes' reading, not the quote (section 8). |
| 23 | MAST | Three failure categories; gains "often minimal" | Yes, 7.3 | weakened | The draft's quote "often minimal" dropped "on popular benchmarks", widening the claim. Restored. The notes' "Not verified" says the venue and trace counts are unverified; the paper uses neither. |
| 24 | STORM | State management beats isolation (abstract) | Yes, Also opened | holds | The paper's "consistent with" was close to treating its own history as support; restated as "not evidence for it". |
| 25 | BOBA | Agents declare done once own tests pass; 53% "coin flip"; 95% vs 51% chained | Yes, 7.4 | holds | The "43 of 300" figure (Not verified) is not used. |
| 26 | Huang et al. | Self-correction without outside feedback | Yes, 7.2 | holds | |
| 27 | Zheng et al. (LLM-as-a-judge) | Self-enhancement bias | Yes, 7.1 | holds | |
| 28 | PROJECTMEM | Local record of failed attempts; candidates, not evidence | Yes, 6.4 | holds | |
| 29 | SIM | Predicted vs observed outcomes for a harness optimiser | Yes, 6.5 | holds | No affiliation given in the paper, as required (the notes warn the repo's "Google" is unchecked). |
| 30 | SWE-bench | Single-issue benchmarks do not measure cross-task planning | Yes, 3.1 | holds | That reading is the notes', not the source's (section 8). |
| 31 | Conway | Squads along the code's structure | Yes, 8.2 | holds | |
| 32 | Brooks, ch. 2 | n(n-1)/2 coordination cost | Yes, 8.3 | weakened | The draft said routing through a lead "follows" Brooks's cost; the notes say whether it holds for agents is open, and the copy read prints no author or edition. Restated as an echo of an old idea. |
| 33 | Scrum Guide | Sprints and retros | Yes, 8.4 | holds | |
| 34 | Contract net | Contractor becomes manager; allocation by bidding | Yes, 8.1 | holds | |
| 35 | Magentic-One | Orchestrator pattern | Yes, 4.5 | holds | |
| 36 | What makes a harness a harness | Definition of a harness | Yes, Also opened | holds | Abstract only. The "operates above the harness" claim (Not verified) is not used. |
| 37 | ChatDev (added) | Role-playing software teams in their own runtime | Yes, 1.1 | holds | Added: a hostile reader would point out that "a software team of agents" dates from 2023. |
| 38 | MetaGPT (added) | Same | Yes, 1.2 | holds | Added for the same reason. |
| 39 | loktar00/agent-skills (added) | A skill inside Claude Code driving headless harnesses, no leads | Yes, Also opened | holds | Added: the closest prior work to the "setting" claim, which the notes list under "Found in part" and the draft left out. |
| 40 | Meta-Engineering Harnesses (added) | Role agents, adversarial verification, production deployment over weeks | Yes, Also opened | holds | Added: it undercuts "the record" as a contribution (a longer production record already exists). Abstract only. |

**Counts.** Of the draft's 36 references: 33 hold, 3 weakened ([9], [23], [32]), 0 wrong, 0 cut (none came from outside the verified lists). Four verified references added. No reference is unverified *against the notes*; every one is unverified against its page.

## 3. Claims

Numbered over the draft's substantive sentences, in order. "Traced" means found in the notes or the cited repo file at the stated line.

| # | Claim (draft) | Support | Verdict | Change made |
| --- | --- | --- | --- | --- |
| C1 | SkillPM is a skill plus a local CLI, not a runtime the agents run under | skills/pm/SKILL.md, README_AGENTS.md | holds | none |
| C2 | Most of the parts already exist elsewhere | prior-work.md "Clearly exists already" | holds | added "the closest systems differ mainly in where they run" |
| C3 | "We did not find the combination, or this setting" | prior-work.md "Found in part" (a) lists loktar00; coding-pm, CCPM are skills in a host | weakened | "this setting" dropped from the abstract; restated as the whole combination, with the survey's weakness stated |
| C4 | 1,518 commits in about 95 hours, built by the tool itself | re-derived (section 4) | weakened | Number holds; as a scale signal it is inflated by merges (680, 342 of them main into a branch). Abstract now says 680 merges, "no baseline", "a design and a record, not a result" |
| C5 | Harness definition [36] | notes, Also opened | holds | none |
| C6 | Hosts offer sub-agents, skills, headless mode [1-7] | notes 2.1-2.7 | holds | none |
| C7 | CLI is standard-library Python over one SQLite database | docs/spikes/tech-stack.md:3 | holds | none |
| C8 | The PM plans, delegates, merges without go-aheads; writes no feature code beyond small fixes | SKILL.md:9 | holds | none |
| C9 | Leads are `claude -p` with `dontAsk`, unlisted commands denied | README_AGENTS.md:1017; [5] | holds | none |
| C10 | Leads start workers in the foreground because a headless session ends with its turn | evidence §4.5 | holds | none |
| C11 | QA never edits product code | docs/qa/sprint-15.md:172 (a rule QA reports checking) | holds | none; it is a rule QA reports keeping, not something the review verified across passes |
| C12 | `pm merge` tests in a temporary worktree; `auto_merge` on by default | README_AGENTS.md:119, :129 | holds | none |
| C13 | Outcome is a claim until someone other than its author observes it | docs/kb/design.md:357-390 | holds | none |
| C14 | "Still ask first" list in line with vendor advice [12] | SKILL.md:34; notes 4.6 | holds | none |
| C15 | Survey opened 41 main sources, 15 more; 21 items unverified | prior-work.md: 42 numbered entries; 19 "Not verified" rows (34 items) | wrong | Paper says 42; notes corrected |
| C16 | Omnigent/Polly description [13] | notes 9.1 | holds | none; parts beyond the quote listed in section 8 |
| C17 | cco description [16] | notes 9.3 | holds | none |
| C18 | coding-pm description [17] | notes 9.4 | holds | none |
| C19 | "Meta-harness" has two meanings [13-15] | notes 9.1, 9.2, Also opened | holds | shortened |
| C20 | SkillPM is in Omnigent's category; the difference is where it runs | notes 9.1 | holds | none |
| C21 | CCPM, open-sdlc-skills, coding-pm ship PM processes as skills | notes 5.3, 5.4, 9.4 | holds | none |
| C22 | Agent teams are the closest vendor feature, with stated limits | notes 2.4 | holds | none |
| C23 | Nesting depths three and ten | notes 2.1, 2.7 | holds | added loktar00 [39] beside it |
| C24 | Vibe Kanban, Copilot agent | notes 5.5, 5.1 | holds | none |
| C25 | PROJECTMEM, SIM | notes 6.4, 6.5 | holds | none |
| C26 | Separating worker and judge argued by [11, 25, 26, 27] | notes 4.4, 7.4, 7.2, 7.1 | holds | none |
| C27 | Squads "apply Conway's law on purpose"; routing through a lead "follows Brooks's" cost | notes 8.2, 8.3 ("whether the cost holds for agents is open") | weakened | restated as old process ideas the design echoes |
| C28 | No use of "harness within a harness" found | notes "Did not find" (one exact-phrase search) | holds | added "(one exact-phrase search)" |
| C29 | No system combines the six parts; parts appear in cco, agent teams, open-sdlc, PROJECTMEM, SIM | notes "Found in part" | weakened | The draft left out loktar00, the notes' closest match for (a); added |
| C30 | None of the pages read stores who observed an outcome | notes "Found in part" (b) | holds | none; bounded by "pages read" (mostly abstracts) |
| C31 | Contribution 1: the combination | as C29 | holds | added "as far as the survey could see" |
| C32 | Contribution 2: the setting (skill inside host; leads headless sessions of the same host) | coding-pm, CCPM, open-sdlc, loktar00 already put a manager skill in a host | weakened | restated: only the nested headless leads with their own workers were not found |
| C33 | Contribution 3: a record from which figures can be re-derived | evidence §7 lists figures that cannot be; [40] reports a longer production deployment | weakened | restated "many of its figures ... Some cannot" |
| C34 | Agentless and "simplest solution possible" pull against the design; answer is partial | notes 3.3, 4.1 | holds | cut the speculative "could be a simple pipeline" |
| C35 | MAST finds gains "often minimal" | notes 7.3 quote ends "on popular benchmarks are often minimal" | weakened | quote restored in full |
| C36 | Section 4's failures fall into MAST's three categories, by our classification | the paper's own reading | holds | none |
| C37 | Anthropic's system uses 15x the tokens; coding less parallel | notes 4.2 | weakened | added the 90.2% internal-eval gain; attributed 15x to "multi-agent systems", as quoted |
| C38 | The history shows the cost in conflicts: 286 of 680 hand-resolved | re-derived | weakened | Holds as a count, but 262 of the 286 were main merged into a branch, so the conflicts were resolved in branches, mostly not at the merge gate; added |
| C39 | Our history is consistent with STORM | the paper's reading | weakened | added "it is not evidence for it" |
| C40 | 1,518 commits, 680 merges, 22:46 to 21:32, about 95 hours | re-derived | holds | none |
| C41 | 271 of 290 first-parent commits are merges, "so main was written almost only by `pm merge`" | re-derived; git does not record the command; 3 are a GitHub PR merge or `origin/main` | weakened | restated by branch kind, with "git does not record which command made a merge" |
| C42 | 256 different task branches merged into main | re-derived | holds | none |
| C43 | 272 test modules, 3,761 tests; 33 QA modules, 1,131 | re-derived | holds | none |
| C44 | One human author; 835 of 838 with trailers, 731 Opus, 104 Fable | re-derived | holds | none |
| C45 | Sprints reach at least 24; delivered counts came from the live store | evidence §1, §7 | holds | none (the notes' total was wrong, but the paper did not use it) |
| C46 | Three squads, 42, 8, 6 | re-derived | holds | none |
| C47 | Dogfood: two leads, 7 tasks, $2.78, 92 turns | docs/squad-live-dogfood.md:17 | holds | none |
| C48 | QA ran from Sprint 9, 8 passes, 143 bugs | each report's "Bugs filed" line re-read | holds | none |
| C49 | Passes 10-14 report previous bugs fixed; 15-17 first with one failing again | evidence §3 | holds | none |
| C50 | "Most bugs did not break a done definition" | evidence §3 shows this only for Sprints 13, 14 and three Sprint 18 rows; Sprint 18 had 13 P0s | weakened | restated for Sprints 13 and 14 only; added that bug counts are not comparable across passes |
| C51 | Sprint 18: 13 P0s, three from real-home writes | sprint-18.md:50, :449-473 | holds | none |
| C52 | Seed: 10 problems, 37 attempts, 13/9/12/3, 22 QA-checked | re-derived | holds | none |
| C53 | Masking bugs went 18, 7, 7, 9, 6, 8, 1, 0 | report lines (section 4) | weakened | Holds as bugs filed, but each pass used a different generator and size, so it is not a like-for-like series; caveat added |
| C54 | Counts fell "when the approach changed"; follow-up kept 0 of 42,349 | sprint-18.md:289, :317-323 | weakened | "when" to "after"; added that `d72a53c` (after the pinned sha) rewrote the masker's specification again |
| C55 | QA caveat "consistent with that rate, not proof of zero" | sprint-18.md:197-198 | holds | none |
| C56 | Conflict periods; "after it those files stopped conflicting" | re-derived: the UI lists went to 0, CHANGELOG.md went 40 to 2 | weakened | "the changelog nearly did (40 to 2)"; periods shortened |
| C57 | Fragments since `9374739` too recent to judge | re-derived: 8 of 9, 5 in README_AGENTS.md | holds | none |
| C58 | "QA re-ran six named tests 5 times each (70 OK), against a worker's claim of 30 runs" | docs/qa/sprint-10/cli.md:37: six targets, three of them classes, each listed 5 times in one run, 70 test cases OK; the worker's 30 was repetitions | wrong | Restated: a smaller check than the worker's, not a contradiction; notes corrected |
| C59 | Two flaky tests were real board-server bugs | changes/s20-flaky-tests.md:1-2 via evidence §4.4 | holds | none |
| C60 | Flakiness moved from ports to load and timing | evidence §4.4 (the notes' reading) | holds | none |
| C61 | First Insights run found "worked" for broken fixes | docs/kb/design.md:359-362 | holds | none |
| C62 | The PM's round-7 claim did not survive | docs/design/insights-2.md:61-68 | holds | none |
| C63 | "On 29 November the live knowledge base held 13 ... against 24" | data.js:59-65 is a design mock's data, for the five problems in one finding (data.js:62), said to match the engine (insights-check.md:219-226) | weakened | Scoped to the five problems and the mock; notes corrected |
| C64 | The squads spike's claim about background sub-agents fell | evidence §4.5 | holds | none |
| C65 | "This is the project's own case of what BOBA measures" | notes 7.4 | weakened | "an instance of the behaviour BOBA measures" |
| C66 | Merge-gate tests do not stop a session believing its own fix; the only broad outside check was same-model QA | argument from C61-C64 | holds | trimmed |
| C67 | Requests waited a median 17 min, 14 of 18 over 10 | docs/request-wait-spike.md:13-16 (from the live store) | holds | none |
| C68 | Sprint 18 nudge bugs; 38 of 38; wake in 0.06 to 0.52 s | sprint-18.md:271 | holds | none |
| C69 | Conflicting files: README.md 128, README_AGENTS.md 110, skill 57, cli.py 52, changelog 42 | re-derived | holds | none |
| C70 | Four `@media` blocks lost their closing brace | seed line 500 (`6fef895`) | holds | none |
| C71 | A rejected merge was rolled back after a worker merged it | `git log --ancestry-path 7d21991..ccff3d0` gives `ccff3d0` | holds | none |
| C72 | Each fix was "in line with Anthropic's warning about coding parallelism and STORM's point" | [9] warns about parallelisable tasks, not shared-state layout | weakened | restated "fits ... it does not test either" |
| C73 | Recorded costs: $2.78, $0.0008-$0.142, 13-18k tokens, $1.77, 1,325 s, 66.8 min | each file:line read | holds | browser sweep dropped for length |
| C74 | Total cost is "an easy one to close: every run is already a row in the store" | not in the notes; the review did not establish that runs carry cost | wrong (unsupported) | cut; replaced by "needs the cost of every run recorded and committed" |
| C75 | Sprint 18 real-home P0s; `install.sh` declined, then stubbed | evidence §3, §6 | holds | none |
| C76 | "`git`, `python3` and `pm` are allowed by default" | not in the notes; README_AGENTS.md:1019-1020: `git`, `pm`, the test command always, `python3` under default `broad` | weakened | restated and traced; line added to evidence §2 |
| C77 | The guards that mattered were in the tool and test method, not the permission mode | the paper's reading of C75 | holds | none |
| C78 | `c2c8134` checkpoint, "worker cut off by usage limit" | `git show -s c2c8134`: 2026-11-29 02:37 -0300, same subject | holds | none |
| C79 | A spike write-up overwrote another's page twice; fixed in `e5ea2e4` | `git show -s e5ea2e4` | holds | shortened |
| C80 | Limits list | evidence §7, §8 | holds | merged bullets; added "written and reviewed by the same system" |
| C81 | Eight tests that would test the claims | the paper's proposal | holds | trimmed |
| C82 | "This paper reports a design and one dense record, not a result" | | holds | moved into the abstract too |

**Counts.** 82 claims: 60 hold, 19 weakened, 3 wrong (C15, C58, C74). Every claim that did not hold was restated or cut.

## 4. Figures re-derived

Commands are as run, with `G = git -C /Users/gribeiro/projects/.pm-worktrees/servicepm/theory-paper-review` and `R = f91e6dd`. Python one-liners called the same git commands in a loop.

| # | Figure | Derivation run | Result | Verdict |
| --- | --- | --- | --- | --- |
| 1 | 1,518 commits | `G rev-list --count R` | 1518 | holds |
| 2 | 680 merges | `G rev-list --count --merges R` | 680 | holds |
| 3 | 838 non-merge | `G rev-list --count --no-merges R` | 838 | holds |
| 4 | 290 first-parent commits | `G rev-list --count --first-parent R` | 290 | holds |
| 5 | 271 first-parent merges | same with `--merges` | 271 | holds |
| 6 | 256 task branches into main | `G rev-list --count --first-parent --merges "--grep=^Merge pm/" R` | 256 | holds |
| 7 | 245 / 11 / 12 / 3 first-parent merges by kind | python over `G log --first-parent --merges --format=%s R` | pm 245, qa 11, squad 12, other 3 (PR #1, PR #2, `origin/main`) | holds |
| 8 | 313 `Merge pm/` merges in all | `G rev-list --count --merges "--grep=^Merge pm/" R` | 313 | holds |
| 9 | 342 merges of main into a branch | `G rev-list --count --merges -E "--grep=^Merge (branch .?main.? into\|main into)" R` | 342 | holds |
| 10 | 2026-11-25 22:46 to 2026-11-29 21:32, about 95 h | `G log --max-parents=0 --format=%h_%ad --date=iso R`; `G log -1 --format=%ad --date=iso R` | `36bc623` 22:46:42; 21:32:06; 94.8 h | holds |
| 11 | 835 trailers, 731 Opus 5.5, 104 Fable 5.2 | `G rev-list --count --no-merges "--grep=Co-Authored-By: Claude Opus 5.5" R`, the same for Fable 5.2 and `-i "--grep=Co-Authored-By: Claude"` | 731, 104, 835 | holds (counts commits with a trailer, not trailer lines) |
| 12 | Squads 42 / 8 / 6 | `G rev-list --count --merges --all-match "--grep=^Merge pm/" "--grep=into squad/qa" R`; `G log --merges --format=%s` for design and plugins | 42; 8 and 6 `pm/` merges (10 and 11 including `main` merges) | holds |
| 13 | 53 `pm/qa*` merges | `G rev-list --count --merges "--grep=^Merge pm/qa" R` | 53 | holds |
| 14 | 286 hand-resolved merges | python: every `rev-list --merges R`, hit if `G show --cc --format= --name-only` lists a file | 680 merges, 286 hits | holds |
| 15 | Files in them | same loop, counting files | README.md 128, README_AGENTS.md 110, SKILL.md 57, cli.py 52, CHANGELOG.md 42, cli_index.json 24 | holds |
| 16 | Up to `128c240^`: 54 of 127 | same loop over the range | 54 of 127; CHANGELOG 40, README 27, app.css 16 | holds |
| 17 | `128c240..5a08ea7`: 105 of 247, README 87 | same | 105 of 247; README.md 87, SKILL.md 25, cli.py 21 | holds |
| 18 | `5a08ea7..e3a28f7`: 15 of 35, 14 README_AGENTS | same | 15 of 35; README_AGENTS.md 14, README.md 4 (seed says 3, as the notes say) | holds |
| 19 | `e3a28f7..47bbb35`: 91 of 234, 82 | same | 91 of 234; README_AGENTS.md 82 | holds |
| 20 | `9374739..R`: 8 of 9, 5 | same | 8 of 9; README_AGENTS.md 5 | holds |
| 21 | Where the 286 were resolved (new) | same loop, classified by first-parent membership and subject | 19 on main's first-parent line, 262 main into a branch, 5 other | new figure, added to notes and paper |
| 22 | Spike's last 300 merges at `47bbb35` (new check) | same loop, `-n 300 47bbb35` | 117 hits; 3 first-parent, 111 main into a branch, 3 other | The 117 holds; the spike's "56 into main, 61 of main into a worker branch" (tech-stack.md:108) does not: it counts `Merge main into pm/...` as into main. Not used by the paper; noted in evidence §4.3 and filed to triage |
| 23 | Tests 272 / 3,761; QA 33 / 1,131 | python over `G ls-tree -r --name-only R tests/` and `G show R:<file>`, counting `^\s*def test_` | 272, 3761, 33, 1131 | holds |
| 24 | Seed: 14 entries, 10 problems, 37 attempts (13 failed, 9 mixed, 12 worked, 3 unknown), 22 QA (4/7/11) | python over `G show R:docs/kb/seed/servicepm.json` | exactly those | holds |
| 25 | 143 QA bugs | Grep "Bugs filed" in each docs/qa/sprint-*.md | 10, 6, 22, 19, 11, 18, 27, 30 = 143 | holds |
| 26 | Sprint 18: 13 P0; 3 guard, 7 masking, 2 nudges, 1 tidy | read sprint-18.md:50, :449-473 | 13; 3, 7, 2, 1 | holds |
| 27 | Delivered tasks per sprint | read each report's head (sprint-9.md:4 ... sprint-18.md:6) | 62, 35, 34, 43, 36, 30 (23 in the brief), 53, 10, 12, 19 | each holds; **the notes' total 354 is wrong: 327 (334 with 30)** |
| 28 | QA's flaky re-run: 5x, 70 OK, worker's 30 | read sprint-10.md:75, sprint-10/cli.md:37 | six targets (three classes), each listed 5 times, 70 cases OK in 138 s; "not the worker's 30" | settled, see section 7 |
| 29 | `c2c8134`, `e5ea2e4`, `fefb249`, `6fef895`, `7d21991`, `ccff3d0`, `9374739`, `b6481ed` | `G show -s --format=%h_%ad_%s --date=iso ...` | dates and subjects as the notes give | holds |
| 30 | Rejected merge picked up | `G log --oneline --ancestry-path 7d21991..ccff3d0` | `ccff3d0` | holds |
| 31 | Request waits 17 min, 14 of 18 | read docs/request-wait-spike.md:13-16 | as stated | holds (file; not re-derivable, live store) |
| 32 | 13 vs 24 outcomes | read data.js:59-65 | as stated, scoped to five problems' 37 attempts | holds at file; scope corrected |
| 33 | Masking: 0 of 42,349; 12 of 14,103; 0.085 %; 142 of 3,924 | read sprint-18.md:276, :289 | as stated | holds |
| 34 | $2.78 / 92 turns; $0.0008-$0.142, 13-18k; $1.77; 1,325 s; 66.8 min; nudges 38/38, 0.06-0.52 s | read squad-live-dogfood.md:17; squads-spike.md:282-295; insights-store.md:813; tech-stack.md:79, :83; sprint-18.md:271 | as stated | holds |

Traced to the notes, not re-run: the 3 "GitHub" committer commits; the masking per-pass counts 6 (sprint-15.md:234) and 1 (sprint-18.md:53) (the other six were read at their lines); "QA ran from Sprint 9 on" (sprint-9.md:194 read, holds); the seed's four `flaky-serve` attempts; CPU per `pm` call; QA module times. **No re-derived figure failed**; the three errors found were in the notes' arithmetic, scope and framing (section 7), plus one in a spike doc outside this squad's paths.

## 5. Novelty claims and the closest prior work against each

| Novelty claim (as drafted) | Closest prior work that undercuts it | After review |
| --- | --- | --- |
| A project manager made of the host's own sessions, not a runtime | coding-pm [17] is a PM skill in one host driving another's agent; CCPM [18] and open-sdlc-skills [19] are PM processes as skills in Claude Code; loktar00 [39] is a skill that drives headless harnesses | Not new on its own. Stated as such |
| A layer over existing harnesses | Omnigent [13], already called "the first meta-harness" [14] | Not new. The paper says SkillPM is in Omnigent's category |
| Nested delegation, leads with their own workers | cco [16] (director, managers, workers, worktrees, team branches), as its own SDK program; sub-agent nesting in hosts [1, 7] | Nesting is not new; nesting through *headless sessions of the same host started from a skill* was not found. This is the narrowest surviving claim, and it rests partly on one experimental vendor feature [4] not doing it |
| Merges gated on tests in a temporary worktree | Not surveyed as a research question; CI merge queues are standard practice | The paper already calls it engineering, not research |
| Claimed versus observed outcomes in a knowledge base | SIM [29] (predicted vs observed), PROJECTMEM [28] (failed attempts, careful labels), open-sdlc-skills [19] ("claims don't pass gates"), BOBA [25] (the gap itself), Anthropic's evaluator split [11] | Small: what was not found is storing *who* observed and whether it was the author, on pages that were mostly abstracts. Kept as bounded |
| A permanent QA squad | open-sdlc-skills' QA verify gate [19]; Anthropic's evaluator agent [11]; ChatDev and MetaGPT's tester roles [37, 38] | Not new as a role; the paper does not claim it is |
| A local board the agent re-reads as instructions | Vibe Kanban (review comments to the agent) [20]; Jira and Linear agents triggered by board moves (Also opened, not cited) | Small; the paper lists it only as part of the combination |
| The combination | No single system found with all six parts | Holds only as a statement about the survey's searches; the paper now says so in the abstract |
| The record | Meta-Engineering Harnesses reports a production deployment of 17 features over several weeks [40]; every dogfooded tool has a history | Weakened: the record's value is that it is committed and partly re-derivable, not that it exists |
| The phrase "harness within a harness" | Nothing found (one exact-phrase search) | A name, not a contribution |

The PM's reading stands: the parts exist already (Omnigent, cco, coding-pm, CCPM, open-sdlc-skills, Claude Code agent teams, loktar00), and what is left is the combination, the setting narrowed to nested headless leads of the same host, and the record.

## 6. Overclaiming and hype

A search for hype words ("novel", "first", "powerful", "seamless", "robust", "unique", "crucial", "significant", "dramatic", "easy") found only "first" in its ordinary sense or inside a quote (Omnigent's "the first meta-harness" [14]) and one "easy" (C74, cut). The draft was not hype-heavy; its overclaims were quieter:

| Where | Problem | Fix |
| --- | --- | --- |
| Abstract | "or this setting" not found; the setting is mostly found (C3) | dropped; survey's weakness stated in the abstract |
| Abstract | 1,518 commits presented as scale with no caution (C4) | 680 merges and "no baseline" in the same sentence; §3 says the count measures activity, not output |
| §2 heading | "what is new" | "what may be new"; "the contribution is ... modest" |
| §2.2 | contribution 2 ignored manager skills in hosts (C32) | restated to the nested headless leads only |
| §2.2 | contribution 3 implied everything re-derives (C33) | "many ... Some cannot" |
| §2.3 | Anthropic source given only where it hurts the design; MAST quote trimmed (C35, C37) | both restored in full; 90.2% added |
| §2.3, §4.3 | "consistent with STORM", "in line with Anthropic's warning" read as support (C39, C72) | "not evidence for it", "does not test either" |
| §3 | "main was written almost only by `pm merge`" (C41) | git cannot show the command |
| §3 | "Most bugs did not break a done definition" (C50) | scoped to Sprints 13 and 14 |
| §3 | Masking counts read as a trend (C53, C54) | not like for like; masking changed again after the sha |
| §3 | Flaky re-run framed as a refuted worker claim (C58) | a smaller check, not a contradiction |
| §4.1 | 13 vs 24 presented as the whole live knowledge base (C63) | five problems, from a design mock |
| §4.1 | "the project's own case of what BOBA measures" (C65) | "an instance of the behaviour" |
| §4.4 | "an easy one to close" (C74) | cut |

**What a hostile reader would attack, and where the paper now answers:**

- *Self-built tool.* The tool was built with itself, its QA tested itself, and the project chose what to commit. Answered in §5 ("One project, built with the tool itself"; "Nothing here was measured by anyone outside the project"). Not fixable in this paper.
- *One user.* §5. Not fixable here.
- *No baseline.* Abstract, §2.3, §5, §6 item 1. The paper makes no causal claim.
- *QA by the same system and models.* §3, §4.1, §5. "Observed" is defined as independent of the author's session only.
- *The survey, paper and review are all by the same model family, with unchecked quotes.* Added to §5; section 8 here.
- *Commits as output.* §3 now says the count measures activity.
- *Conflicts "at the merge gate".* §3 now says 262 of 286 were resolved in branches.

## 7. Errors found in the notes, and their fixes

| # | File | Error | How settled | Fix |
| --- | --- | --- | --- | --- |
| 1 | evidence.md §1 | "Total: 354 tasks over Sprints 9 to 18" | Re-read every per-sprint figure at its file:line; all ten hold. 62+35+34+43+36+23+53+10+12+19 = 327; with Sprint 14's 30, 334. 354 matches neither | Total corrected to 327 (334), marked "corrected in review". The paper never used the total, so no paper change |
| 2 | evidence.md §4.4 | "QA re-ran the six named tests 5 times each under load (70 OK), against the worker's claim of 30 times" | docs/qa/sprint-10/cli.md:37: QA passed three test classes and three single tests to `run_tests.py`, "each listed 5 times: 70 tests OK (138 s)", with the note "5 runs each under load here, not the worker's 30". The 70 is test cases (the classes hold several tests) over 5 repetitions; the worker's 30 is repetitions per test. Both figures are right; they measure different things, and QA did fewer runs than the worker, so it neither confirmed nor refuted the 30 | Bullet rewritten, marked; paper restated (C58) |
| 3 | prior-work.md, header | "Written 2026-11-30 from ... 2026-11-29 and 2026-11-30", a day after the repo's date | The notes were committed in `0debda6` at 2026-11-29 22:15:19 -0300, which is 01:15 UTC on 30 November. The dates look like UTC; in the repo's time zone (-0300) everything is 29 November, and no page can have been read after the commit | Marked in the header; the paper's reference note says the dates appear to be UTC |
| 4 | prior-work.md, "Count" | "41 sources in the main list ... 21 items under Not verified" | Grep for numbered entries gives 42 (1.1 to 9.4); the Not verified table has 19 rows naming 34 items | Marked; paper says 42 |
| 5 | evidence.md §6 | 13 vs 24 outcomes described as the live knowledge base | data.js:62's caption: "Outcomes of the five problems' 37 attempts"; data.js is a design mock, said to match the engine (insights-check.md:219-226) | Scope marked "corrected in review"; paper restated (C63) |
| 6 | evidence.md §4.3 (addition) | No split of the 286 by where they were resolved | Re-derived: 19 first-parent, 262 main into a branch, 5 other | Added, marked "added in review" |
| 7 | evidence.md §4.1 (addition) | Masking series read as comparable; story ends at the sha | sprint-18.md:289 shows different sample sizes per round; `d72a53c` after `f91e6dd` | Two bullets added, marked |
| 8 | evidence.md §2 (addition) | The paper's allow-list sentence had no source in the notes | README_AGENTS.md:1017-1020 | Bullet added, marked |
| 9 | docs/spikes/tech-stack.md:108 (outside scope) | "56 into `main`, 61 of `main` into a worker branch" | Re-derived: 3 first-parent, 111 main into a branch, 3 other; the 56 counts `Merge main into pm/...` (50) as into main | Not edited (outside `docs/paper/**`); noted in evidence §4.3 and filed to triage |

## 8. Quotes and claims the PM must re-check on the page

Every quoted phrase in the revised paper, with its URL. The notes' quotes were cut at about 125 characters; check each character by character and check that the sentence around it does not change its sense.

| Quote in the paper | Ref | URL |
| --- | --- | --- |
| "simplest solution possible" | [8] | https://www.anthropic.com/engineering/building-effective-agents |
| "confidently praising the work" | [11] | https://anthropic.com/engineering/harness-design-long-running-apps |
| "the first meta-harness" | [14] | https://arxiv.org/abs/2609.00006 |
| "claims don't pass" (from "claims don't pass gates, artifacts do") | [19] | https://github.com/FootprintAI/open-sdlc-skills |
| "on popular benchmarks are often minimal" | [23] | https://arxiv.org/abs/2503.13657 |
| "barely better than a coin flip" | [25] | https://arxiv.org/abs/2611.02207 |
| "one main agent that drives fleets of headless coding-agent harnesses toward a goal" | [39] | https://github.com/loktar00/agent-skills |

References whose use in the paper goes beyond the notes' quote, so the page must support the paraphrase:

| Ref | What the paper says beyond the quote | URL |
| --- | --- | --- |
| [4] | teammates are "full sessions"; hooks can block completion (quote covers `TaskCompleted` exit code 2) | https://code.claude.com/docs/en/agent-teams |
| [9] | 90.2% gain is on an internal research eval; 15x tokens; coding less parallel | https://www.anthropic.com/engineering/multi-agent-research-system |
| [10] | "marking work complete without proper testing" as a general warning | https://anthropic.com/engineering/effective-harnesses-for-long-running-agents |
| [13] | Polly "plans, delegates to coding sub-agents in parallel git worktrees"; Omnigent is "its own server with the harnesses under it" | https://github.com/omnigent-ai/omnigent and https://www.databricks.com/en/blog/introducing-omnigent-meta-harness-combine-control-and-share-your-agents |
| [16] | team branches "merged up" | https://github.com/mohsen1/claude-code-orchestrator |
| [20] | "the human plans and reviews" | https://raw.githubusercontent.com/BloopAI/vibe-kanban/HEAD/README.md |
| [22] | "beating complex agents on single issues" (the quote gives 32.00% and "the highest performance") | https://arxiv.org/abs/2407.01489 |
| [24] | STORM's claim is in its abstract, as quoted | https://arxiv.org/abs/2605.20563 |
| [30] | single-issue benchmarks do not measure planning across tasks (the notes' reading) | https://arxiv.org/abs/2310.06770 |
| [37], [38] | role-playing software teams in their own runtimes | https://arxiv.org/abs/2307.07924, https://arxiv.org/abs/2308.00352 |
| [39] | it is a skill inside Claude Code; the harnesses are other tools'; no leads with workers | https://github.com/loktar00/agent-skills |
| [40] | role agents, adversarial verification, own architecture; 17 features over several weeks | https://arxiv.org/abs/2605.25665 |
| [1]-[7] | all vendor pages: undated and changing; re-read and add an access date | as listed in the paper |

## 9. Verdict for the PM

Not yet good enough to link from the README as a paper, though it is close to good enough to link as a clearly labelled draft experience report. What holds up: every git figure I re-derived at `f91e6dd` (34 groups, including all the headline ones) matched, no citation came from outside the survey's verified lists, and after revision the paper makes no causal claim and states its limits plainly (self-built tool, one user, one model family, no baseline, QA made of the same models). What is still missing: (1) none of the seven quotes and none of the dozen paraphrases in section 8 has been checked on its page, and I had no web access, so "verified" here only means "matches the survey's notes", which were made through a fetch tool that cut quotes short; (2) both placeholders (§4.5, the unsafe delete command; §4.6, the usage-limit stop) are still open because `docs/paper/notes/incidents.md` does not exist; (3) the notes had five errors in arithmetic, scope and framing (354 for 327, the 70/30 flaky re-run, the survey's dates, its source count, the 13-versus-24 scope), so the figures I only traced may hold more; (4) the novelty that survives is narrow (nested headless leads of the same host, started from a skill, plus a committed record) and rests on a survey of abstracts and READMEs and on one vendor's experimental feature not doing it; and (5) the survey, the notes, the paper and this review were all written by the same model family inside the tool they describe, and no human has read the paper end to end against its sources. Link it once the section 8 checks are done, the placeholders are filled from a first-hand account or cut, and a human has read it, and title the link as a design note and project record rather than research.
