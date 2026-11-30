# A harness within a harness: a project manager made of coding-agent sessions

Draft, 2026-11-29, from `docs/paper/notes/prior-work.md` (the survey) and `docs/paper/notes/evidence.md`, revised after the review in `docs/paper/notes/review.md`. Project figures are counted at main `f91e6dd07883982b3b7da09392afce1a50e1fa89`; (evidence §1) points to the derivation. Quotes from sources are not yet checked against the pages (review §8).

## Abstract

SkillPM is a project manager for coding agents that is not a separate program the agents run under: it is a skill loaded into an existing coding-agent harness (Claude Code, Codex or Antigravity) plus a local command-line tool. The host's own session becomes the manager, its sub-agents are the workers, each in a git worktree, and further headless sessions of the same host act as squad leads with workers of their own. A local task store, board, knowledge base, merge review and QA squad carry the coordination. Most of these parts already exist elsewhere, and the closest systems differ mainly in where they run. We did not find the whole combination in the sources our survey read, which is a weak claim: the survey was web searches by an agent over at most two days, reading mostly abstracts and READMEs. We report what one project's history shows: 1,518 commits, 680 of them merges, in about 95 hours (evidence §1), on the tool itself, with one user and one model family and no baseline. We report what went wrong, what that says about the design, and what a test of its claims would need. This is a design and a record, not a result.

## 1. The design

### 1.1 The parts

A harness, in one recent definition, is the layer around a language model that makes it a coding agent able to act on a repository [36]. Claude Code, Codex and Antigravity each already offer sub-agents [1, 6, 7] and skills, folders of task instructions in an open format [2, 3, 6]; Claude Code also has a non-interactive mode for scripts [5]. SkillPM adds nothing to the harness. It has two pieces: a **skill** (`skills/pm/SKILL.md`) that tells the host's session how to act as a project manager (PM), and a **CLI** (`pm`), standard-library Python over one local SQLite database, that holds projects, sprints, tasks, runs and knowledge-base entries and does the git work (review, test, merge, recover, clean up).

Every role is a session of the host:

- **The PM** is the user's own interactive session with the skill loaded. It plans a goal into sprints and tasks, each with a done definition that can be checked, starts workers, reviews, merges and reports, without asking for go-aheads. It writes no feature code beyond small fixes that make a branch mergeable.
- **Workers** are the host's sub-agents. Each makes its own git worktree on a `pm/<task>` branch, so the user's checkout is left alone. Its brief carries the task, its done definition, what other workers are changing, the test command and chosen knowledge-base entries.
- **Squad leads.** When a goal splits along component boundaries, the PM becomes a supervisor. Each squad owns a set of paths; its lead is a headless `claude -p` session of the same host run with `--permission-mode dontAsk`, so any command not on its allow-list is denied, not prompted [5]. A lead runs the same loop for its squad, merges into `squad/<name>`, and starts its workers in the foreground, because a headless session ends when its turn ends. The supervisor integrates squad branches.
- **The QA squad** is permanent. At each sprint's end it tests what was delivered against each done definition and files bugs as tasks. It never edits product code.

### 1.2 The coordination surface

No agent talks to another directly. They coordinate through state that outlives any session:

- **The task store** holds tasks, dependencies, owners, runs and verdicts. The PM re-reads it before each decision.
- **The board** (`pm serve`) is a local web page over the same data, and its edits are instructions: owner `you` means hands off, `blocked` means do not start or merge, a comment is an instruction about its task. Questions to the user wait in a "Needs you" list.
- **The merge gate.** The PM reads the diff itself rather than trusting the worker's summary. `pm merge` tests the merge in a temporary worktree and moves the base branch only to a tested result; local plugins can refuse it. With `auto_merge` on (the default) a reviewed branch merges at once; off, the user decides.
- **The knowledge base** keeps recurring problems with every attempt to fix them, failures included. An outcome recorded at review is a *claim*; it becomes *observed* only when someone other than its author sees it hold: QA, the user, or a later task that depended on it.
- **Triage and squad threads.** Out-of-scope problems wait in triage; a message to a lead heads its next `pm` command's output.

### 1.3 How the user steers

The user gives a goal (`/pm <goal>`) and then steers in three ways. **Requests** ("Ask the PM") are filed as tasks by an assistant, or handed to the PM as a sprint to plan. The **roadmap** holds future sprint goals that an AI product owner proposes; the PM plans only those the user approves. **Board edits** act on single cards. A short list still needs the user: pushing to a remote, discarding unmerged work, a non-trivial conflict, and a goal too ambiguous to plan, in line with vendor advice to put irreversible actions under human oversight [12].

### 1.4 Diagram

```mermaid
flowchart TB
  U["User"] -- "goal, requests, roadmap approvals, board edits" --> S[("Task store, board, knowledge base, triage, threads")]
  subgraph host["Host harness session: Claude Code, Codex or Antigravity"]
    PM["PM / supervisor: the user's session with the pm skill"]
    W1["Worker sub-agent<br/>worktree pm/task-a"]
    W2["Worker sub-agent<br/>worktree pm/task-b"]
  end
  subgraph headless["Headless sessions of the same host"]
    L1["Squad lead<br/>claude -p, dontAsk"]
    W3["Worker<br/>worktree pm/task-c"]
    QA["QA squad lead and workers"]
  end
  PM <-- pm CLI --> S
  L1 <-- pm CLI --> S
  QA <-- pm CLI --> S
  PM -- starts --> W1
  PM -- starts --> W2
  PM -- pm squad launch --> L1
  PM -- at sprint end --> QA
  L1 -- starts, foreground --> W3
  W1 & W2 -- branch --> M{{"pm merge: review, test in a temporary worktree"}}
  W3 -- branch --> ML{{"pm merge --into squad/name"}}
  ML -- "pm squad integrate" --> M
  M --> B[("base branch")]
  QA -- "bugs as tasks" --> S
```

"Harness within a harness" names the arrangement: the coordination layer is instructions to a host harness's own session, and its workers and leads are more sessions of that harness.

## 2. Related work, and what may be new

The survey's main list has 42 entries, and 15 more sources were opened and checked; what it could not open is not cited here. Its finding is that most of this design already exists.

### 2.1 What already exists

**A manager agent over coding agents in worktrees.** Omnigent's orchestrator, Polly, writes no code, plans, delegates to coding sub-agents in parallel git worktrees and routes each diff to a reviewer from another vendor; the human merges [13]. cco runs a director, engineering managers and workers in git worktrees, with team branches merged up [16]. coding-pm is a PM skill in one host (OpenClaw) that drives Claude Code as a background engineer, a worktree per task, merging on the user's approval [17]. The orchestrator-workers pattern itself is in vendor guidance [8, 12] and in Magentic-One [35], and software teams of role-playing agents go back to ChatDev and MetaGPT [37, 38], in their own runtimes. A recent report on role agents with adversarial verification, in its own architecture, already covers a production deployment of 17 features over several weeks [40].

**A layer over harnesses, called a "meta-harness".** Omnigent uses the word for a layer above the agents a user already runs [13], and a July 2026 source-code study calls Omnigent "the first meta-harness" [14]; Lee et al. use it for a system that searches over harness code [15]. In the first sense SkillPM is in Omnigent's category; the difference is where it runs. Omnigent is its own server with the harnesses under it [13]; SkillPM runs inside the host's session, and the host's own sub-agents and headless sessions are its workers and leads.

**PM processes shipped as skills.** CCPM is a project-management skill with GitHub Issues as its source of truth and worktrees for parallel agents [18]. open-sdlc-skills ships a software team as Claude Code skills, a worktree per issue, with gates where "claims don't pass" [19]. coding-pm is a third [17].

**Agent teams inside the host.** Claude Code's experimental agent teams have a lead session, teammates that are full sessions, a shared task list, and hooks that can block a task's completion [4]. This is the closest vendor feature. Its documentation states its limits: no nested teams, no teammates in `-p` mode, and overwrites when two teammates edit the same file [4].

**Nesting, boards, memory, verification.** Claude Code sub-agents nest three layers deep [1], Antigravity's ten, with worktrees of their own [7]. loktar00/agent-skills is already a skill inside Claude Code with "one main agent that drives fleets of headless coding-agent harnesses toward a goal" [39], though of other tools and without leads that run workers of their own. Vibe Kanban puts a board over many hosts' agents, but the human plans and reviews [20]; GitHub's coding agent takes one issue and a human reviews the pull request [21]. PROJECTMEM keeps a local record of failed attempts for coding agents [28]; SIM records predicted against observed outcomes for a harness optimiser [29]. Separating the agent that works from the one that judges is argued by Anthropic's harness-design post [11], by evidence that models struggle to self-correct without outside feedback [26], and by BOBA, which finds coding agents declare work done once their own tests pass and judge correctness "barely better than a coin flip" [25]; LLM judges also show self-enhancement bias [27]. The process ideas are old: sprints and retros [33], squads along the code's structure (Conway [31]), coordination through a lead rather than pairwise (Brooks [32]), and contractors that become managers (contract net, which allocates by bidding [34]).

### 2.2 What we did not find

The survey found no use of the phrase "harness within a harness" (one exact-phrase search), and no system that combines a skill running inside the host; headless leads of that same host, each running its own workers; merges gated on tests in a separate worktree; a persistent knowledge base separating claimed from observed outcomes; a permanent QA squad; and a local board the agent re-reads as instructions. Parts appear elsewhere: cco nests, but as its own SDK program [16]; agent teams run inside the host but cannot nest or run headless [4]; loktar00's skill drives other tools' headless harnesses from inside a host, without leads [39]; open-sdlc-skills, PROJECTMEM and SIM each refuse or label claims [19, 28, 29], but none of the pages read stores who observed an outcome and whether it was someone other than the author. This is a statement about the survey's searches on those dates, not about the world.

So the contribution is not any part, and is modest. It is:

1. **the combination** above, as far as the survey could see;
2. **the setting:** the manager is a skill inside the host, not a runtime the harnesses run under, and its leads are headless sessions of the same host that run workers of their own. Skills that manage agents from inside a host already exist [17, 18, 19, 39]; what we did not find is the nested headless leads, and that rests partly on one vendor's experimental team feature not doing it [4];
3. **the record:** a tool used to build itself left a git history, QA reports and a knowledge-base seed from which many of its figures, failures included, can be re-derived (sections 3 and 4). Some cannot: they came from the live store (section 5).

The rest, such as testing merges in a temporary worktree, the board, secret masking and plugin vetoes, is engineering, not research.

### 2.3 Sources that pull against the design

**Agentless** shows a simple fixed pipeline beating complex agents on single issues [22], and Anthropic advises the "simplest solution possible" [8]. SkillPM puts agents on top of agents. Our answer is partial: the layer does not change how one issue is solved; it adds planning across tasks, parallel work and merge order, which single-issue benchmarks do not measure [30]. Whether that is worth its complexity our data cannot show: there is no baseline (section 5).

**MAST** sorts multi-agent failures into system design, inter-agent misalignment and task verification, and finds that multi-agent systems' gains "on popular benchmarks are often minimal" [23]. We cannot answer the second point. The first is useful: in our own reading, not MAST's, section 4's failures fall into all three (a lead that ended its turn and missed nudges are system design; shared-file conflicts are misalignment; "worked" outcomes QA later found broken are verification).

**Anthropic's multi-agent research system** outperformed a single agent by 90.2% on the vendor's internal research eval, but its authors report that multi-agent systems use about 15 times the tokens of chats, and that coding has fewer truly parallel tasks than research [9]. The design's answer is to split by file scope and merge serially with tests. The history shows the cost in conflicts: 286 of 680 merges were resolved by hand, 262 of them when a branch brought main in (evidence §4.3). It cannot show the token cost: the project's total cost is not recorded (evidence §7).

**STORM** argues, in its abstract, that explicit state management beats workspace isolation as a basis for multi-agent collaboration [24]. SkillPM has both, worktrees and a task store, and its worst conflicts were in shared files, fixed by changing how shared state is laid out (section 4.3). That is consistent with STORM's point that isolation alone does not coordinate; it is not evidence for it.

## 3. What the history shows

All figures are at `f91e6dd`; their derivations are in the evidence notes.

**Scale.** Main has 1,518 commits, 680 of them merges, spanning 2026-11-25 22:46 to 2026-11-29 21:32 (-0300), about 95 hours (evidence §1). Of the 290 commits on main's first-parent line, 271 are merges: 256 of different task branches, 12 of squad branches and 3 of GitHub pull requests or `origin/main`, so main was changed almost only by merging branches; git does not record which command made a merge (evidence §1, §2). 342 of the 680 merges bring main into a branch, so the commit count measures activity, not output (evidence §1). The repo has 272 top-level test modules with 3,761 `def test_` functions, and 33 QA modules with 1,131 more (evidence §1).

**Who did the work.** Every commit has the same human author. Of the 838 non-merge commits, 835 carry a model co-author trailer: 731 Claude Opus 5.5 and 104 Claude Fable 5.2 (evidence §2). Git does not record which role made a commit (evidence §7).

**Sprints and squads.** Sprint numbers reach at least 24, but the repo holds no exact count of closed sprints, and the QA reports' delivered-task counts (62 in Sprint 9, 19 in Sprint 18, for example) came from the live store (evidence §1, §7). Three squads appear: qa, design and plugins, with 42, 8 and 6 task branches merged into their squad branches (evidence §2). The one record of a lead's cost is a dogfood run on a toy repository: two headless leads, 7 tasks, $2.78 and 92 turns (evidence §5).

**What QA found.** QA ran from Sprint 9 on, in 8 passes, and filed 143 bugs (evidence §3). Each pass from Sprint 10 to 14 reports all of the previous pass's bugs fixed; the Sprints 15-17 pass is the first where one failed again (evidence §3). In the Sprint 13 and 14 passes QA rated no bug P0, because each done definition's own steps held (evidence §3). The Sprint 18 pass filed 13 P0s, three because `pm` commands run from a worktree wrote to the user's real data folder (evidence §3). Bug counts are not comparable across passes: each pass chose its own parts and its own depth.

**What recurred.** The committed knowledge-base seed holds 10 problems with 37 attempts: 13 failed, 9 mixed, 12 worked, 3 unknown; 22 have an outcome checked by QA (evidence §4). Three show how recurring work stopped, or did not:

- **Secret masking.** Masking bugs filed by QA went 18, 7, 7, 9, 6, 8, 1, then 0 over successive passes, with a different test effort each time (evidence §4.1). Fixing each reported form did not end the cycle. The counts fell after the approach changed, to a judge of every long token and then a fix by cause, after which a follow-up kept 0 of 42,349 generated values beyond the documented limit (evidence §4.1). QA's caveat: "consistent with that rate, not proof of zero" (evidence §4.1). The story did not end at the pinned sha: a later merge, `d72a53c`, rewrote the masker's specification as a written list of the forms it promises to catch (evidence §4.1).
- **Merge conflicts.** 286 of 680 merges were hand-resolved, by the proxy that the result differs from both parents (evidence §4.3). 262 of the 286 were merges of main into a branch, 19 were on main's first-parent line: conflicts were mostly resolved in the branch before review, not at the merge gate (evidence §4.3). The conflicts moved from one shared file to the next: once the changelog and UI lists were made conflict-free, those lists nearly stopped conflicting (the changelog went from 40 hand-resolved merges to 2) and README.md took over (87 of the next 105); after the README split, README_AGENTS.md did (14 of the next 15, then 82 of 91) (evidence §4.3). Generating README_AGENTS.md from fragments began at `9374739`, too recently to judge (evidence §4.3).
- **Flaky tests.** The worker said it ran the flaky tests 30 times each; QA listed the six named tests and classes 5 times each in one run under load, and all 70 test cases passed (evidence §4.4). That is a smaller check than the worker's, not a contradiction of it. Two flaky tests were real product bugs in the board server. The problem has not ended; it moved from ports to load and timing (evidence §4.4).

QA uses the same models and tool as the work it checks, and a drop in a count after a change is not shown to be caused by it (section 5).

## 4. What went wrong, and what it says about the design

### 4.1 Claims versus observation

The knowledge base first recorded outcomes at merge, from the change's own tests. The project's first Insights analysis found it saying "worked" for fixes the next QA pass found broken (evidence §6). The PM itself wrote that masking converged when the approach changed in round 7; round 7's "worked" was written in the same minute as the change, and the last QA verdict was "not converged" (evidence §6). For the five problems the Insights engine ranked on 29 November, its output, as copied into a design mock's data file, counted 13 outcomes recorded in the same minute as their change, 10 of them "worked", against 24 observed later: 9 worked, 8 partly, 7 failed. Those figures came from the live knowledge base and cannot be re-derived from the committed seed (evidence §6, §7). A spike's claim fell the same way: it said background sub-agents keep a headless lead alive, and real runs showed the opposite (evidence §4.5).

The response was a rule: every outcome is "claimed" or "observed", observed only when someone other than its author sees it (evidence §6). This is an instance of the behaviour BOBA measures [25] and Anthropic's harness posts warn of: marking work complete without proper testing [10], and "confidently praising the work" when judging one's own [11]. Tests in a temporary worktree stop broken builds from landing; they do not stop a session from believing its own fix. The second check must come from outside the session, and here the only broad one was a QA squad built from the same models.

### 4.2 Nudges that did not reach their reader

Coordinating through a store depends on each agent reading it at the right time. Board requests waited a median 17 minutes for the PM, 14 of 18 over 10 minutes, as read from the live store (evidence §4.2, §7): the PM looked only when a worker landed, and the waiting count was in its status output but not read. Judging each nudge by what its reader receives, the Sprint 18 QA found a message shown 2 to 4 times to parallel lead commands, a message lost when a lead's output pipe closed mid-read, and two wrong failure notices. All four were fixed and re-tested 38 of 38, and the wait now wakes the PM in 0.06 to 0.52 s; no count of real requests after the fix is in the repo (evidence §4.2).

The lesson is about the setting. A headless session reads only what its own commands print, and a store does not push, so each message has to be put in front of its reader exactly once, and tested from the reader's side.

### 4.3 Shared files and parallel work

The hand-resolved merges are the cost of parallel workers on one repository, in shared lists and documents: README.md 128 times, README_AGENTS.md 110, the skill 57, `pmtool/cli.py` 52, the changelog 42 (evidence §4.3). Hand resolution did damage: four `@media` blocks lost their closing brace (evidence §6). A rejected merge was rolled back off main after a worker had already merged it into another branch; the fix builds every merge in a temporary worktree (evidence §4.5). Worktrees isolate work in progress; they do not make shared files safe to change in parallel. Each fix changed the layout of shared state, and the latest is not yet shown to work (evidence §4.3). This fits Anthropic's remark that coding parallelises less than research [9] and STORM's point [24]; it does not test either.

### 4.4 Cost

The repo records cost in a few places: the $2.78 lead dogfood, $0.0008 to $0.142 per headless session in the squads spike, each fresh session writing 13 to 18k tokens of system prompt to the cache, and $1.77 for the first Insights analyst run; one full check run took 1,325 s under load (evidence §5). The project's total cost in money or tokens is not recorded (evidence §7), so we cannot say whether the design pays for the token multiple reported for multi-agent systems [9]. That is the largest gap in the record; closing it needs the cost of every run recorded and committed.

### 4.5 Safety of delegated shell commands

Leads run with `dontAsk`: only pre-approved commands run [5]. In Sprint 18, QA found that `pm plugin doctor` and `pm serve`, run from a worktree, wrote to the user's real data folder, whose subfolders were not guarded: P0 bugs (evidence §3). Earlier, QA declined to run `install.sh` with an empty HOME, which would target the filesystem root, and the next pass ran it with stub `mkdir`, `ln`, `mv` and `rm` that refuse any path outside a temporary root (evidence §6).

> [PLACEHOLDER, still open: a worker's unsafe delete command. Fill from docs/paper/notes/incidents.md, as the PM's first-hand account not verified from the repository, or cut. The repo has no record of it (evidence §6).]

An allow-list limits *which* commands run, not *what* an allowed command does: `git`, `pm` and the project's test command are allowed to every lead, and `python3` too under the default `broad` trust, and each can delete or overwrite (evidence §2). The guards that mattered in the record were in the tool (refusing real-home writes from a worktree) and in the test method (stubs that refuse paths outside a temporary root), not in the permission mode. The skill's "still ask first" list follows the advice to keep irreversible actions under human oversight [12], but it is an instruction to a model, not an enforced control.

### 4.6 Running out

Commit `c2c8134` is a checkpoint of a QA worker's work in progress, "worker cut off by usage limit", and the QA tidy report says run 1 was cut off by a usage limit (evidence §6). The repo does not say what kind of limit, how long work stopped, or what else stopped (evidence §6).

> [PLACEHOLDER, still open: the usage-limit stop. Fill from docs/paper/notes/incidents.md, as the PM's first-hand account not verified from the repository, or cut. The repo has only the checkpoint above (evidence §6).]

### 4.7 Other failures in the record

A spike's write-up overwrote another spike's knowledge page, twice; fixed in `e5ea2e4` (evidence §6). And the headless lead of section 4.1 ended with its turn, so a prompt rule did not save its background workers and starting them in the foreground did (evidence §4.5). That is a failure of the setting: a design built from host sessions inherits every way a host behaves differently headless.

## 5. Limits and threats to validity

- **One project, built with the tool itself.** The work and the tool under test are the same thing, and the project chose what to commit and how QA tested (evidence §8). Nothing here was measured by anyone outside the project.
- **One user, one model family.** One human steered every sprint, and the human's time is not recorded. All co-author trailers are Claude; Codex and Antigravity hosts were added, but no work is attributed to another model (evidence §7, §8).
- **No baseline.** Nothing was built the same way without the PM, squads, QA or knowledge base. A drop after a change coincides with it; no cause is shown (evidence §8).
- **QA is the same system.** "Observed" means independent of the author's session, not of the models or the method (evidence §8).
- **Short and dense.** About 95 hours of commits; nothing says how the design behaves over weeks or with the human away (evidence §8).
- **Survivorship.** Abandoned branches, transcripts and the live store are not in the repo, so failures that left no commit or doc are invisible (evidence §8); the two placeholders in section 4 are such incidents.
- **Some figures cannot be re-derived.** Request waits, the 13-versus-24 split, tasks per sprint, the number of sprints and cost totals came from the live store or transcripts (evidence §7).
- **The novelty finding is bounded** by the survey's searches, mostly of abstracts, READMEs and undated vendor pages, through a fetch tool that cut quotes at about 125 characters. The closest systems are alpha, experimental or being shut down [4, 13, 20].
- **Written and reviewed by the same system.** The survey, the notes, this paper and its review were written by agents of one model family, in the tool described. The reviewer had no web access and checked the paper against the survey's notes, not the pages; the quotes await a check by hand (review §8).

## 6. What would test the claims

The design claims, in effect, that the combination lets one user deliver more working software than the host alone; that separating claimed from observed outcomes makes the knowledge base more trustworthy; and that headless leads of the same host are a workable way to nest. The record supports none of these causally. Tests that would:

1. **A baseline on the same goals.** Run one sequence of goals on copies of a repository with the host alone, with sub-agents but no PM, and with the full design; measure tasks that pass an independent check, human time and tokens. This answers Agentless [22], MAST [23] and the token warning [9] directly. It needs task sequences, not single issues [30]; BOBA's finding that completion falls when requests are chained [25] suggests that is where differences would show.
2. **Other projects, users and models**, on repositories the tool did not build.
3. **An outside observer.** QA by another model family, or by people: how much does "observed" add over "claimed"?
4. **The knowledge base, ablated.** Briefs with and without its entries; count repeated failed attempts. PROJECTMEM's caution applies: failed-attempt records are candidates for warnings, not evidence that warnings help [28].
5. **Cost per delivered task**, recorded per run and reported per task that passes QA.
6. **Conflicts after the fragment change**, against the spike's criterion of under 10 hand-resolved merges in the next 100, from git alone (evidence §4.3).
7. **Nudges in real use**: the planned re-measure over ten real requests (evidence §4.2).
8. **Safety, adversarially.** Tasks that tempt destructive commands, in a sandboxed home; count what the allow-list, the tool's guards and the skill's rules each stop.

Until then, this paper reports a design and one dense record of using it, not a result.

## References

The survey does not say, for each source, which of the two days it was opened; every source below was accessed on 2026-11-29 or 2026-11-30 (the survey's dates, which appear to be UTC: its notes were committed at 22:15 on 2026-11-29, -0300). "n.d." means the page showed no date. Vendor pages are undated and change; they should be re-read before this paper is final.

[1] Anthropic. *Subagents* (Claude Code docs). n.d. https://code.claude.com/docs/en/sub-agents

[2] Anthropic. *Skills* (Claude Code docs). n.d. https://code.claude.com/docs/en/skills

[3] Agent Skills. *Agent Skills Overview*. n.d. (the page says the format was originally developed by Anthropic). https://agentskills.io

[4] Anthropic. *Orchestrate teams of Claude Code sessions* (agent teams). n.d. https://code.claude.com/docs/en/agent-teams

[5] Anthropic. *Run Claude Code programmatically* (headless mode). n.d. https://code.claude.com/docs/en/headless

[6] OpenAI. *Subagents*; *Build skills* (Codex docs). n.d. https://learn.chatgpt.com/docs/agent-configuration/subagents.md and https://learn.chatgpt.com/docs/build-skills.md

[7] Antigravity (Google's Antigravity domain; organisation not shown on the page). *Custom subagents*. n.d. https://antigravity.google/docs/subagents.md

[8] Erik S. and Barry Zhang. *Building effective agents*. Anthropic, 2024 (19 Dec). https://www.anthropic.com/engineering/building-effective-agents

[9] Jeremy Hadfield, Barry Zhang, Kenneth Lien, Florian Scholz, Jeremy Fox, Daniel Ford. *How we built our multi-agent research system*. Anthropic, 2025 (13 Jun). https://www.anthropic.com/engineering/multi-agent-research-system

[10] Justin Young. *Effective harnesses for long-running agents*. Anthropic, 2025 (26 Nov). https://anthropic.com/engineering/effective-harnesses-for-long-running-agents

[11] Prithvi Rajasekaran. *Harness design for long-running application development*. Anthropic, 2026 (24 Mar). https://anthropic.com/engineering/harness-design-long-running-apps

[12] OpenAI. *A practical guide to building agents*. n.d. https://cdn.openai.com/business-guides-and-resources/a-practical-guide-to-building-agents.pdf

[13] omnigent-ai. *Omnigent* (README, "Status: alpha", n.d.), https://github.com/omnigent-ai/omnigent; and Matei Zaharia, Kasey Uhlenhuth, Corey Zumar. *Introducing Omnigent* (launch post). Databricks, 2026 (13 Jun). https://www.databricks.com/en/blog/introducing-omnigent-meta-harness-combine-control-and-share-your-agents

[14] Paul Barbaste, Tristan Darrigol, Germain Vu, Tom Wiltberger. *Harness Engineering: Anatomy, Architecture, and Evolution of Coding Agents -- A Source-Code Study of Eleven Systems*. arXiv, 2026 (15 Jul). https://arxiv.org/abs/2609.00006

[15] Lee, Nair, Zhang, Lee, Khattab, Finn. *Meta-Harness* (an outer-loop system that searches over harness code). arXiv, 2026 (30 Mar). https://arxiv.org/abs/2603.28052

[16] mohsen1. *claude-code-orchestrator (cco)* (README). n.d. https://github.com/mohsen1/claude-code-orchestrator

[17] horacehxw. *coding-pm* (README). n.d. https://github.com/horacehxw/coding-pm

[18] Automaze. *CCPM* (README). n.d. https://github.com/automazeio/ccpm

[19] FootprintAI. *open-sdlc-skills* (README). n.d. https://github.com/FootprintAI/open-sdlc-skills

[20] BloopAI. *Vibe Kanban* (README). n.d. https://raw.githubusercontent.com/BloopAI/vibe-kanban/HEAD/README.md

[21] GitHub. *Overview of Copilot coding agent*. n.d. https://docs.github.com/copilot/concepts/coding-agent/about-copilot-coding-agent

[22] Chunqiu Steven Xia, Yinlin Deng, Soren Dunn, Lingming Zhang. *Agentless: Demystifying LLM-based Software Engineering Agents*. arXiv, 2024. https://arxiv.org/abs/2407.01489

[23] Mert Cemri and 12 co-authors. *Why Do Multi-Agent LLM Systems Fail?* (MAST). arXiv, 2025. https://arxiv.org/abs/2503.13657

[24] Liu, Chen, Xu, Jiang, Dong. *STORM* (state management for multi-agent collaboration). arXiv, 2026 (19 May). https://arxiv.org/abs/2605.20563

[25] Alejandro Cuadron, Arpit Gupta. *Built on Broken Assumptions (BOBA): Why Coding Agents Cannot Be Left Alone*. arXiv, 2026 (1 Nov). https://arxiv.org/abs/2611.02207

[26] Jie Huang, Xinyun Chen, Swaroop Mishra, Huaixiu Steven Zheng, Adams Wei Yu, Xinying Song, Denny Zhou. *Large Language Models Cannot Self-Correct Reasoning Yet*. ICLR 2024. https://arxiv.org/abs/2310.01798

[27] Lianmin Zheng, Wei-Lin Chiang, Ying Sheng, Siyuan Zhuang, Zhanghao Wu, Yonghao Zhuang, Zi Lin, Zhuohan Li, Dacheng Li, Eric P. Xing, Hao Zhang, Joseph E. Gonzalez, Ion Stoica. *Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena*. NeurIPS 2023 Datasets and Benchmarks Track. https://arxiv.org/abs/2306.05685

[28] Ripon Chandra Malo, Tong Qiu. *PROJECTMEM: A Local-First, Event-Sourced Memory and Judgment Layer for AI Coding Agents*. arXiv, 2026. https://arxiv.org/abs/2606.12329

[29] Xin Yu, Fei Xia, Jiaqi Pan, Youbao Tang, Chengzhi Liu, Adams Yu, Sicong Jiang, Yanfei Chen, Lingzhou Xue, Ting Yu. *Self-Improvement Memory Enables Continual Recursive Self-Improvement*. arXiv, 2026 (13 Nov). https://arxiv.org/abs/2611.18856

[30] Carlos E. Jimenez, John Yang, Alexander Wettig, Shunyu Yao, Kexin Pei, Ofir Press, Karthik Narasimhan. *SWE-bench: Can Language Models Resolve Real-World GitHub Issues?* ICLR 2024. https://arxiv.org/abs/2310.06770

[31] Melvin E. Conway. *How Do Committees Invent?* Datamation, April 1968. https://www.melconway.com/Home/Committees_Paper.html

[32] Brooks. *The Mythical Man-Month*, chapter 2 (course copy; edition and year not shown in the copy read). https://courses.cs.duke.edu/compsci408/fall16/readings/mythical_man_month.pdf

[33] Ken Schwaber, Jeff Sutherland. *The Scrum Guide*. November 2020. https://scrumguides.org/scrum-guide.html

[34] Reid G. Smith. *The Contract Net Protocol: High-Level Communication and Control in a Distributed Problem Solver*. IEEE Transactions on Computers, C-29(12), December 1980. https://www.cs.ucf.edu/~lboloni/Teaching/EEL6788_2008/papers/The_Contract_Net_Protocol_Dec-1980.pdf

[35] Adam Fourney and 18 co-authors. *Magentic-One: A Generalist Multi-Agent System for Solving Complex Tasks*. arXiv, 2024. https://arxiv.org/abs/2411.04468

[36] de Macedo. *What makes a harness a harness* (as the survey lists it; abstract only). arXiv, 2026 (8 Jun). https://arxiv.org/abs/2606.10106

[37] Chen Qian, Wei Liu, Hongzhang Liu, Nuo Chen, Yufan Dang, Jiahao Li, Cheng Yang, Weize Chen, Yusheng Su, Xin Cong, Juyuan Xu, Dahai Li, Zhiyuan Liu, Maosong Sun. *ChatDev: Communicative Agents for Software Development*. arXiv, 2023. https://arxiv.org/abs/2307.07924

[38] Sirui Hong and 14 co-authors. *MetaGPT: Meta Programming for A Multi-Agent Collaborative Framework*. arXiv, 2023. https://arxiv.org/abs/2308.00352

[39] loktar00. *agent-skills* (README). n.d. https://github.com/loktar00/agent-skills

[40] Sengupta, Briggs, Myshakivskyi. *Meta-Engineering Harnesses* (as the survey lists it; abstract only). arXiv, 2026 (25 May). https://arxiv.org/abs/2605.25665
