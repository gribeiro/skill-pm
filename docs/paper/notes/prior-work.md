# Prior work: notes for "a harness within a harness"

Task `theory-prior-work`. Written 2026-11-30 from web searches and page reads made on 2026-11-29 and 2026-11-30. *Corrected in review: these dates appear to be UTC. The notes were committed in `0debda6` at 2026-11-29 22:15 -0300 (01:15 UTC on the 30th), so in the repo's own time zone everything happened on 2026-11-29; no page read can be later than that commit.*

## How to read these notes

- **What "this design" means here.** A project-manager skill that runs inside an existing coding-agent harness (Claude Code, Codex, Antigravity). The host's own agent session becomes the PM: it plans sprints, starts the host's own sub-agents as workers in git worktrees, reviews their branches and merges them after tests, and can start further headless sessions of the host as squad leads, each with its own workers. Everything is coordinated through a local task store, a local board the user steers from, a knowledge base of attempts and outcomes (with an outcome's status kept as a claim until someone else observes it), a QA squad, and message threads.
- **Every source in the main list was opened by me** with a web fetch tool on the dates above: the paper's abstract page or PDF, the vendor's documentation page, or the project's README. Each entry gives the URL I opened, the title, the authors or organisation, the date the page shows, a short quote, and one line on how it differs from this design.
- **About the quotes.** The fetch tool turns a page into text and a small model extracts what I ask for; I asked for word-for-word quotes each time. The tool cuts quotes at about 125 characters, so several quotes are the first part of a sentence. Three PDFs (the OpenAI guide, the contract net paper, the Brooks chapter) I converted to text myself with `pdftotext` and copied from that text. **Before any quote goes into the paper, someone should open the page and check it character by character.**
- **"Not shown on the page"** means the page I opened did not show that field. I did not fill it from memory.
- **Date range searched.** The searches ran on 2026-11-29 and 2026-11-30. I searched for 2025 and 2026 work explicitly (the extended-mode searches below, and the phrase searches in group 9). The sources found range from 1968 to November 2026. The youngest are from November 2026 (BOBA, 1 Nov 2026; SIM, 13 Nov 2026).
- **Count.** 41 sources in the main list, 15 more in "Also opened" (checked, but not central), and 21 items under "Not verified". *Corrected in review: the main list has 42 numbered entries (1.1 to 9.4; 9.1 covers two Omnigent pages), and "Not verified" has 19 rows, four of which name several projects or papers each (34 items in all).* The brief asked for about 30; I kept more because group 9, which decides the novelty question, turned up many close projects, and dropping them would hide what exists.

---

## 1. Multi-agent LLM frameworks with role-playing teams

**1.1 ChatDev**
- URL: https://arxiv.org/abs/2307.07924
- Title: ChatDev: Communicative Agents for Software Development
- Authors: Chen Qian, Wei Liu, Hongzhang Liu, Nuo Chen, Yufan Dang, Jiahao Li, Cheng Yang, Weize Chen, Yusheng Su, Xin Cong, Juyuan Xu, Dahai Li, Zhiyuan Liu, Maosong Sun
- Date: v1 16 July 2023; v5 5 June 2024
- Quote: "ChatDev, a chat-powered software development framework in which specialized agents driven by large language models (LLMs)"
- How it differs: its own runtime with a fixed chat chain of software-company roles that builds a program from nothing. No existing repository, no worktrees, no merge gate, no human board.

**1.2 MetaGPT**
- URL: https://arxiv.org/abs/2308.00352
- Title: MetaGPT: Meta Programming for A Multi-Agent Collaborative Framework
- Authors: Sirui Hong, Mingchen Zhuge, Jiaqi Chen, Xiawu Zheng, Yuheng Cheng, Ceyao Zhang, Jinlin Wang, Zili Wang, Steven Ka Shing Yau, Zijuan Lin, Liyang Zhou, Chenyu Ran, Lingfeng Xiao, Chenglin Wu, Jürgen Schmidhuber
- Date: v1 1 Aug 2023; v7 1 Nov 2024
- Quotes: "MetaGPT encodes Standardized Operating Procedures (SOPs) into prompt sequences for more streamlined workflows"; "MetaGPT utilizes an assembly line paradigm to assign diverse roles to various agents"
- How it differs: the process is a fixed SOP pipeline written into prompts, inside its own framework. In this design the process (sprints, review, merge) is a skill the host agent follows, and the work lands in a real repository through tested merges.

**1.3 AutoGen**
- URL: https://arxiv.org/abs/2308.08155
- Title: AutoGen: Enabling Next-Gen LLM Applications via Multi-Agent Conversation
- Authors: Qingyun Wu, Gagan Bansal, Jieyu Zhang, Yiran Wu, Beibin Li, Erkang Zhu, Li Jiang, Xiaoyun Zhang, Shaokun Zhang, Jiale Liu, Ahmed Hassan Awadallah, Ryen W White, Doug Burger, Chi Wang
- Date: v1 16 Aug 2023; v2 3 Oct 2023
- Quote: "multiple agents that can converse with each other to accomplish tasks."
- How it differs: a library for building conversations between agents. It is a runtime you program, not a layer over a coding agent you already use, and it has no task store, board or merge review of its own.

**1.4 CrewAI**
- URL: https://docs.crewai.com/en/introduction
- Title: CrewAI documentation, Introduction
- Organisation: not named on the page (the install command names `crewaiinc`)
- Date: not shown on the page
- Quotes: "CrewAI is the leading open-source framework for orchestrating autonomous AI agents and building complex workflows."; "Crews are teams of autonomous agents that collaborate to solve specific tasks delegated to them by the Flow."
- How it differs: crews are defined in code and run by the CrewAI runtime. Nothing here is a coding-agent session, a git branch or a review.

## 2. Coding-agent harnesses: sub-agents, skills, headless mode, worktrees

**2.1 Claude Code subagents**
- URL: https://code.claude.com/docs/en/sub-agents
- Title: Subagents (Claude Code docs)
- Organisation: Anthropic (Claude Code documentation)
- Date: not shown on the page (it names versions such as v2.1.205 and v2.1.319)
- Quotes: "Subagents are specialized AI assistants that handle specific types of tasks."; "By default, a subagent can spawn subagents of its own, up to three layers below the main conversation."; "A subagent with `isolation: worktree` runs its Bash and PowerShell commands inside its worktree."
- How it differs: this is the host feature this design's workers are made of. The host gives delegation, nesting and worktree isolation; it gives no sprint plan, no task store across sessions, no merge review and no board.

**2.2 Claude Code skills**
- URL: https://code.claude.com/docs/en/skills
- Title: Skills (Claude Code docs)
- Organisation: Anthropic
- Date: not shown on the page
- Quotes: "Skills extend what Claude can do. Create a `SKILL.md` file with instructions, and Claude adds it to its toolkit."; "Claude Code skills follow the Agent Skills open standard, which works across multiple AI tools."
- How it differs: this is the extension point this design uses. The vendor describes skills as task instructions; using one skill to turn the whole session into a long-running manager of other sessions is this design's choice, not something the page describes.

**2.3 Agent Skills open standard**
- URL: https://agentskills.io
- Title: Agent Skills Overview
- Organisation: the page says the format "was originally developed by Anthropic" and is open to contributions
- Date: not shown on the page
- Quotes: "Agent Skills are a lightweight, open format for extending AI agent capabilities with specialized knowledge and workflows."; "Cross-product reuse: Build a skill once and use it across any skills-compatible agent."
- How it differs: the standard is the reason one skill can run in several hosts. It defines the folder format, not what a skill does.

**2.4 Claude Code agent teams**
- URL: https://code.claude.com/docs/en/agent-teams
- Title: Orchestrate teams of Claude Code sessions
- Organisation: Anthropic
- Date: not shown on the page
- Quotes: "Agent teams are experimental and disabled by default."; "One session acts as the team lead, coordinating work, assigning tasks, and synthesizing results."; "The shared task list coordinates work across the team."; "No nested teams: teammates cannot spawn their own teammates. Only the lead can manage the team."; "In non-interactive mode with the `-p` flag, including Agent SDK sessions, Claude doesn't spawn teammates"; "Two teammates editing the same file leads to overwrites."; "TaskCompleted: runs when a task is being marked complete. Exit with code 2 to prevent completion and send feedback."
- How it differs: **the closest vendor feature.** A lead session, teammates that are full sessions, a shared task list with dependencies, a mailbox, and hooks that can block a task's completion. But: one team per session, the list is scoped to that session, no nested teams, no headless teams, no merge gate of its own, no board outside the terminal, and no knowledge kept across tasks. This design keeps its state in a store that outlives sessions, nests leads with their own workers, runs leads headless, and lands work only through tested merges.

**2.5 Claude Code headless mode**
- URL: https://code.claude.com/docs/en/headless
- Title: Run Claude Code programmatically
- Organisation: Anthropic
- Date: not shown on the page
- Quote: "To run Claude Code in non-interactive mode, pass `-p` with your prompt and the CLI options you need"; "`dontAsk`: Claude Code denies every call that would otherwise prompt, which is useful for locked-down CI runs"
- How it differs: the mechanism this design uses for squad leads (`claude -p` with `dontAsk`). The page presents it for scripts and CI, not for a manager that starts other managers.

**2.6 Codex subagents and skills**
- URLs: https://learn.chatgpt.com/docs/agent-configuration/subagents.md and https://learn.chatgpt.com/docs/build-skills.md (both reached by redirect from developers.openai.com/codex/...)
- Titles: Subagents; Build skills
- Organisation: OpenAI (no author named)
- Date: not shown on the pages
- Quotes: "A delegated agent that Codex starts to handle a specific task."; "A skill is a directory with a `SKILL.md` file plus optional scripts and references."; "Skills build on the open agent skills standard"
- How it differs: same building blocks as Claude Code. The subagents page names no nesting depth and does not mention worktrees (it says subagents "inherit your current sandbox policy").

**2.7 Antigravity subagents**
- URL: https://antigravity.google/docs/subagents.md
- Title: Custom subagents
- Organisation: not shown on the page (the domain is Google's Antigravity)
- Date: not shown on the page
- Quotes: "Subagents run asynchronously in the background."; "A maximum nesting depth of **10 levels**"; "create an isolated Git worktree (`branch`)"; "Any temporary Git worktrees generated for the subagent are automatically cleaned up."
- How it differs: the deepest built-in nesting found (10 levels) and built-in worktrees, but again a delegation primitive with no plan, store, review or board on top.

## 3. Agentic software-engineering systems and benchmarks

**3.1 SWE-bench**
- URL: https://arxiv.org/abs/2310.06770
- Title: SWE-bench: Can Language Models Resolve Real-World GitHub Issues?
- Authors: Carlos E. Jimenez, John Yang, Alexander Wettig, Shunyu Yao, Kexin Pei, Ofir Press, Karthik Narasimhan
- Date: v1 10 Oct 2023; v3 11 Nov 2024. Venue shown: ICLR 2024
- Quote: "an evaluation framework consisting of $2,294$ software engineering problems drawn from real GitHub issues"
- How it differs: measures one agent on one issue at a time with hidden tests. It does not measure planning across many tasks, parallel work or merge order, which is where this design's claims would have to be tested.

**3.2 SWE-agent**
- URL: https://arxiv.org/abs/2405.15793
- Title: SWE-agent: Agent-Computer Interfaces Enable Automated Software Engineering
- Authors: John Yang, Carlos E. Jimenez, Alexander Wettig, Kilian Lieret, Shunyu Yao, Karthik Narasimhan, Ofir Press
- Date: v1 6 May 2024; v3 11 Nov 2024
- Quote: "SWE-agent's custom agent-computer interface (ACI) significantly enhances an agent's ability to create and edit code files"
- How it differs: improves the single agent's interface to the computer. This design leaves the single agent as the host built it and adds coordination above it.

**3.3 Agentless**
- URL: https://arxiv.org/abs/2407.01489
- Title: Agentless: Demystifying LLM-based Software Engineering Agents
- Authors: Chunqiu Steven Xia, Yinlin Deng, Soren Dunn, Lingming Zhang
- Date: v1 1 July 2024; v2 29 Oct 2024
- Quotes: "Do we really have to employ complex autonomous software agents?"; "the simplistic Agentless is able to achieve both the highest performance (32.00%, 96 correct fixes)"
- How it differs: a counterweight. It shows a fixed, simple pipeline beating complex agents on single issues. A paper about adding a layer of agents on top of agents should answer it.

## 4. Orchestrator-worker and long-running harness guidance

**4.1 Building effective agents**
- URL: https://www.anthropic.com/engineering/building-effective-agents
- Authors: "Written by Erik S. and Barry Zhang." (as shown)
- Date: Dec 19, 2024
- Quotes: "a central LLM dynamically breaks down tasks, delegates them to worker LLMs, and synthesizes their results."; "we recommend finding the simplest solution possible, and only increasing complexity when needed."
- How it differs: names the orchestrator-workers pattern this design is an instance of, at the level of one program. It says nothing about running the orchestrator inside a coding agent or about review before merge.

**4.2 How we built our multi-agent research system**
- URL: https://www.anthropic.com/engineering/multi-agent-research-system
- Authors: Jeremy Hadfield, Barry Zhang, Kenneth Lien, Florian Scholz, Jeremy Fox, Daniel Ford
- Date: Jun 13, 2025
- Quotes: "orchestrator-worker pattern, where a lead agent coordinates the process"; "outperformed single-agent Claude Opus 4 by 90.2% on our internal research eval."; "multi-agent systems use about 15× more tokens than chats"; "most coding tasks involve fewer truly parallelizable tasks than research"
- How it differs: research, not code, and the vendor itself warns that coding parallelises less. This design's answer is to split by file scope (squads own paths) and merge serially with tests; the paper should report whether that pays for its token cost.

**4.3 Effective harnesses for long-running agents**
- URL: https://anthropic.com/engineering/effective-harnesses-for-long-running-agents
- Author: Justin Young
- Date: Nov 26, 2025
- Quotes: "The very first agent session uses a specialized prompt that asks the model to set up the initial environment"; "Claude's tendency to mark a feature as complete without proper testing."
- How it differs: the same problem (work that outlives one context window) solved with a progress file, a feature list and git history inside one agent's loop. This design moves that state into a task store shared by many sessions and checks completion by review and tests, not by the agent's own mark.

**4.4 Harness design for long-running application development**
- URL: https://anthropic.com/engineering/harness-design-long-running-apps
- Author: Prithvi Rajasekaran
- Date: Mar 24, 2026
- Quotes: "a three-agent architecture—planner, generator, and evaluator—"; "agents tend to respond by confidently praising the work"; "Separating the agent doing the work from the agent judging it proves to be a strong lever to address this issue."
- How it differs: supports this design's split between worker and reviewer. It is a purpose-built harness, not a layer inside an existing one, and has no human board or persistent memory across projects.

**4.5 Magentic-One**
- URL: https://arxiv.org/abs/2411.04468
- Title: Magentic-One: A Generalist Multi-Agent System for Solving Complex Tasks
- Authors: Adam Fourney and 18 co-authors (19 in total; the full list is on the page)
- Date: 7 Nov 2024
- Quotes: "the Orchestrator, plans, tracks progress, and re-plans to recover from errors."; "directs other specialized agents to perform tasks as needed."
- How it differs: a lead agent that plans and re-plans over specialists, inside its own runtime, for general tasks (web, files). No repository merges, no board.

**4.6 A practical guide to building agents (OpenAI)**
- URL: https://cdn.openai.com/business-guides-and-resources/a-practical-guide-to-building-agents.pdf (text extracted with pdftotext)
- Organisation: OpenAI (on the CDN; no author named)
- Date: not shown in the extracted text
- Quotes: "The manager pattern empowers a central LLM—the “manager”—to orchestrate a network of specialized agents seamlessly through tool calls."; "High-risk actions: Actions that are sensitive, irreversible, or have high stakes should trigger human oversight until confidence in the agent’s reliability grows."
- How it differs: vendor guidance for the manager pattern and for human checkpoints on irreversible actions, which matches this design's short "still ask first" list (push, discard work, hard conflicts). It is guidance for building agents, not a system.

## 5. Agents in project-management and issue-tracking tools

**5.1 GitHub Copilot coding agent**
- URL: https://docs.github.com/copilot/concepts/coding-agent/about-copilot-coding-agent
- Title: Overview of Copilot coding agent
- Organisation: GitHub
- Date: no publication date; the page mentions "Starting October 28, 2026, the new Copilot in the cloud experience"
- Quotes: "Copilot can research a repository, plan changes, and implement them in the background."; "Copilot can only work on one branch at a time and can open one pull request per task."; "Review and test the output before using it in production."
- How it differs: the tracker assigns one issue to one cloud agent and a human reviews the pull request. No manager agent above it, no cross-task plan, no nested leads.

**5.2 Linear: AI agents**
- URL: https://linear.app/docs/agents-in-linear.md
- Title: AI Agents (Linear docs)
- Organisation: Linear
- Date: not shown on the page
- Quotes: "Workspace admins can install agents by following the setup instructions provided by the agent developer."; "Agents are not counted as billable seats in Linear."
- How it differs: the tracker is the board and the agents are outside services you delegate issues to. In this design the board is the agent's own, local, and the planning agent sits behind it.

**5.3 CCPM**
- URL: https://github.com/automazeio/ccpm
- Title: CCPM (README)
- Organisation: Automaze ("CCPM was developed at Automaze")
- Date: no commit or release date shown
- Quotes: "Project management skill system for Agents that uses GitHub Issues and Git worktrees for parallel agent execution."; "CCPM is now an AGENT SKILL!"; "CCPM uses GitHub Issues as the source of truth"; "Up to 3× faster feature delivery"
- How it differs: **close.** A project-management skill inside the host, with worktrees and parallel agents. Differences on the page: GitHub Issues instead of a local store and board, one worktree per epic shared by several agents ("All running simultaneously in the same worktree"), no review step described beyond "Tests, merge, cleanup", no nested leads, no knowledge base. Its figures ("3×", "75% reduction in bug rates", a 100% vs 27.7% table) come with no method on the page.

**5.4 open-sdlc-skills**
- URL: https://github.com/FootprintAI/open-sdlc-skills
- Title: open-sdlc-skills (README)
- Organisation: FootprintAI
- Date: no commit or release date shown
- Quotes: "A software team as Claude Code agent skills"; "The roles coordinate the way a real team does: through GitHub issues and PRs"; "There is no hidden state, no database, no service to run."; "claims don't pass gates, artifacts do"; "engineers implement each scoped issue in its own git worktree"
- How it differs: **close.** Roles as skills inside Claude Code, worktree per issue, evidence gates that refuse claims. Differences: GitHub is the store and the board, each role is a separate skill the user runs (one `/team-sprint-cycle` chains them), and nested headless leads are not described. The README is inconsistent about how many gates it has (it says five, its table lists eight, a later section says seven).

**5.5 Vibe Kanban**
- URL: https://raw.githubusercontent.com/BloopAI/vibe-kanban/HEAD/README.md
- Title: Vibe Kanban (README)
- Organisation: BloopAI (repository owner)
- Date: not shown
- Quotes: "Get 10X more out of Claude Code, Gemini CLI, Codex, Amp and other coding agents..."; "each workspace gives an agent a branch, a terminal, and a dev server"; "Review diffs and leave inline comments — send feedback directly to the agent without leaving the UI"; "Vibe Kanban is sunsetting."
- How it differs: a board app that starts many hosts' agents, each on its own branch, and the human reviews each diff. The human is the planner and the reviewer; there is no PM agent behind the board. Its own app, not a skill. It is being shut down.

## 6. Memory and knowledge for agents

**6.1 Reflexion**
- URL: https://arxiv.org/abs/2303.11366
- Title: Reflexion: Language Agents with Verbal Reinforcement Learning
- Authors: Noah Shinn, Federico Cassano, Edward Berman, Ashwin Gopinath, Karthik Narasimhan, Shunyu Yao
- Date: v1 20 Mar 2023; v4 10 Oct 2023. Venue: not shown on the page
- Quote: "maintain their own reflective text in an episodic memory buffer"
- How it differs: one agent's memory across its own retries. This design's knowledge base is shared by every agent on a project and keeps who observed an outcome, not only the agent's own reflection.

**6.2 ExpeL**
- URL: https://arxiv.org/abs/2308.10144
- Title: ExpeL: LLM Agents Are Experiential Learners
- Authors: Andrew Zhao, Daniel Huang, Quentin Xu, Matthieu Lin, Yong-Jin Liu, Gao Huang
- Date: v1 20 Aug 2023; v3 20 Dec 2024. Venue shown: AAAI-24
- Quote: "autonomously gathers experiences and extracts knowledge using natural language"
- How it differs: lessons distilled from training tasks for one agent. No team, no provenance of who saw the outcome.

**6.3 Generative Agents**
- URL: https://arxiv.org/abs/2304.03442
- Title: Generative Agents: Interactive Simulacra of Human Behavior
- Authors: Joon Sung Park, Joseph C. O'Brien, Carrie J. Cai, Meredith Ringel Morris, Percy Liang, Michael S. Bernstein
- Date: v1 7 Apr 2023; v2 6 Aug 2023
- Quote: "synthesize those memories over time into higher-level reflections, and retrieve them dynamically to plan behavior."
- How it differs: the classic memory-reflection-planning loop, for simulated people, not software work.

**6.4 PROJECTMEM**
- URL: https://arxiv.org/abs/2606.12329
- Title: PROJECTMEM: A Local-First, Event-Sourced Memory and Judgment Layer for AI Coding Agents
- Authors: Ripon Chandra Malo, Tong Qiu
- Date: v1 10 June 2026; v2 30 Sept 2026
- Quotes: "append-only, plain-text log of typed events (issues, attempts, fixes, decisions, and notes)"; "86 of 427 distinct issues closed by a recorded fix had at least one failed attempt"; "candidates for later warnings, not evidence that warnings prevented failures."
- How it differs: **the closest memory work found.** Local, per project, keeps failed attempts, and is careful about what its data shows. It is a memory layer for coding agents in general; it has no planner, board or merge gate, and the abstract does not separate an attempt's claimed outcome from one a third party observed.

**6.5 SIM: Self-Improvement Memory**
- URL: https://arxiv.org/abs/2611.18856
- Title: Self-Improvement Memory Enables Continual Recursive Self-Improvement
- Authors: Xin Yu, Fei Xia, Jiaqi Pan, Youbao Tang, Chengzhi Liu, Adams Yu, Sicong Jiang, Yanfei Chen, Lingzhou Xue, Ting Yu
- Affiliation: not shown on the abstract page
- Date: 13 Nov 2026 (v1)
- Quotes: "records their rationale, predicted and observed outcomes, and evaluation context"; "New attempts extend this history as optimization continues."
- How it differs: this design's knowledge base already cites this paper (`docs/kb/design.md`). SIM keeps predicted against observed outcomes for a harness optimiser; this design applies the same record to a team of coding agents and adds who did the observing.

## 7. Verification, review and human oversight

**7.1 Judging LLM-as-a-Judge**
- URL: https://arxiv.org/abs/2306.05685
- Title: Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena
- Authors: Lianmin Zheng, Wei-Lin Chiang, Ying Sheng, Siyuan Zhuang, Zhanghao Wu, Yonghao Zhuang, Zi Lin, Zhuohan Li, Dacheng Li, Eric P. Xing, Hao Zhang, Joseph E. Gonzalez, Ion Stoica
- Date: v1 9 June 2023; v4 24 Dec 2023. Venue shown: NeurIPS 2023 Datasets and Benchmarks Track
- Quotes: "including position, verbosity, and self-enhancement biases"; "achieving over 80% agreement"
- How it differs: the basic evidence on what an LLM reviewer can and cannot be trusted with. This design's reviewer is an LLM too, which is why it runs the tests itself instead of trusting a verdict.

**7.2 Large Language Models Cannot Self-Correct Reasoning Yet**
- URL: https://arxiv.org/abs/2310.01798
- Authors: Jie Huang, Xinyun Chen, Swaroop Mishra, Huaixiu Steven Zheng, Adams Wei Yu, Xinying Song, Denny Zhou
- Date: v1 3 Oct 2023; v2 14 Mar 2024. Venue shown: ICLR 2024
- Quote: "LLMs struggle to self-correct their responses without external feedback"
- How it differs: supports giving the reviewer outside feedback (tests, QA, the user) rather than asking the worker to check itself.

**7.3 Why Do Multi-Agent LLM Systems Fail? (MAST)**
- URL: https://arxiv.org/abs/2503.13657
- Authors: Mert Cemri and 12 co-authors (13 in total)
- Date: v1 17 Mar 2025; v3 26 Oct 2025. Venue: not shown on the page
- Quotes: "clustered into 3 categories: (i) system design issues, (ii) inter-agent misalignment, and (iii) task verification."; "their performance gains on popular benchmarks are often minimal."
- How it differs: a failure taxonomy that a paper on this design could use to classify its own recorded failures. Its finding that multi-agent gains are often small is a claim this design has to answer with its own data.

**7.4 BOBA: Built on Broken Assumptions**
- URL: https://arxiv.org/abs/2611.02207
- Title: Built on Broken Assumptions (BOBA): Why Coding Agents Cannot Be Left Alone
- Authors: Alejandro Cuadron, Arpit Gupta
- Date: 1 Nov 2026
- Quotes: "Coding agents declare a request done once their own tests pass, even when those tests miss a mistake."; "On average, they complete 95% of requests taken one at a time, but when requests are chained together, they complete 51%."; "Asked whether an implementation is correct, they are right 53% of the time, barely better than a coin flip."
- How it differs: the strongest recent evidence for this design's rule that an outcome recorded at review is only a claim until someone else observes it. BOBA measures the gap; it does not propose a team process around it.

## 8. Classic ideas this echoes

**8.1 The Contract Net Protocol**
- URL: https://www.cs.ucf.edu/~lboloni/Teaching/EEL6788_2008/papers/The_Contract_Net_Protocol_Dec-1980.pdf (a copy of the journal article on a university course page; text extracted with pdftotext)
- Title: The Contract Net Protocol: High-Level Communication and Control in a Distributed Problem Solver
- Author: Reid G. Smith
- Date and venue as printed: IEEE Transactions on Computers, vol. C-29, no. 12, December 1980, p. 1104
- Quote: "Task distribution is affected by a negotiation process, a discussion carried on between nodes with tasks to be executed and nodes that may be able to execute those tasks."
- How it differs: contract net allocates by bidding; this design's PM assigns by priority and the user's order, with no bidding. The echo is the manager/contractor split and that a contractor can itself become a manager.

**8.2 How Do Committees Invent? (Conway's law)**
- URL: https://www.melconway.com/Home/Committees_Paper.html
- Author: Melvin E. Conway
- Date and venue as shown: Datamation, April 1968
- Quote: "are constrained to produce designs which are copies of the communication structures of these organizations"
- How it differs: this design applies it on purpose: squads are split along component boundaries ("Never split one directory or module across squads"), so the agent organisation is made to match the code's structure.

**8.3 The Mythical Man-Month (chapter 2)**
- URL: https://courses.cs.duke.edu/compsci408/fall16/readings/mythical_man_month.pdf (a course copy of the chapter; text extracted with pdftotext; the edition and year are not shown in this copy)
- Author: not printed on the extracted pages (the chapter is from Brooks's book)
- Quotes: "If each part of the task must be separately coordinated with each other part/ the effort increases as n(n-I)/2." (the slash and the "I" are the scan's; read n(n-1)/2); "Adding manpower to a late software project makes it later."
- How it differs: the cost model behind keeping workers from talking to each other and routing everything through a lead and a store. Whether the cost holds for agents is open; the vendor's agent teams page makes the same point about overhead.

**8.4 The Scrum Guide**
- URL: https://scrumguides.org/scrum-guide.html
- Authors: Ken Schwaber and Jeff Sutherland
- Date: November 2020 version
- Quotes: "They are fixed length events of one month or less to create consistency."; "The purpose of the Sprint Retrospective is to plan ways to increase quality and effectiveness."
- How it differs: this design borrows sprints and retros as a coordination protocol for agents, without fixed lengths in time: a sprint ends when nothing in it can move.

## 9. The same phrase or idea: "harness within a harness", meta-harness, PM as a skill

**9.1 Omnigent (and its "Polly" orchestrator)**
- URLs: https://github.com/omnigent-ai/omnigent (README) and https://www.databricks.com/en/blog/introducing-omnigent-meta-harness-combine-control-and-share-your-agents (launch post)
- Organisation: omnigent-ai (repository); the post is by Matei Zaharia, Kasey Uhlenhuth and Corey Zumar of Databricks
- Date: the post, June 13, 2026; the README shows no date ("Status: alpha")
- Quotes (README): "The open-source meta-harness for all your AI agents."; "gives you a common orchestration layer over Claude Code, Codex, Cursor, OpenCode, Goose"; "Polly is a multi-agent coding orchestrator who writes no code herself."; "then routes each diff to a reviewer from a different vendor than the one that wrote it."; "You merge." Quote (post): "a meta-harness that sits above the agents you already use (Claude Code, Codex, Pi, or custom agents)"
- How it differs: **the closest system found, and it owns the term "meta-harness".** A layer above existing coding agents, with an orchestrator that plans, delegates to coding sub-agents in parallel git worktrees, and sends each diff to a reviewer from another vendor. The difference is where it runs: Omnigent is its own server ("Sessions run under the host daemon"), and the existing harnesses run under it. This design runs inside the host's session as a skill, and the host's own sub-agents and headless sessions are its workers and leads. Omnigent leaves the merge to the human; this design merges after tests unless the user turns that off. The post reports no measurements of Omnigent itself.

**9.2 Harness Engineering: a source-code study of eleven systems**
- URL: https://arxiv.org/abs/2609.00006
- Title: Harness Engineering: Anatomy, Architecture, and Evolution of Coding Agents -- A Source-Code Study of Eleven Systems
- Authors: Paul Barbaste, Tristan Darrigol, Germain Vu, Tom Wiltberger
- Date: 15 July 2026
- Quote: "plus Omnigent, the first meta-harness, analyzed as a contrast point."
- How it differs: a survey that already treats "a harness over harnesses" as a category with one member. The paper on this design should place itself against that category.

**9.3 claude-code-orchestrator (cco)**
- URL: https://github.com/mohsen1/claude-code-orchestrator
- Organisation: the repository owner, mohsen1 (no organisation named)
- Date: no commit or release date shown
- Quotes: "Orchestrate multiple Claude Code instances to work collaboratively on software projects using the Claude Agent SDK."; "Director - Coordinates Engineering Managers and merges to main branch (Opus model)"; "Engineering Managers (EMs) - Lead teams of workers, curate team branches (Sonnet model)"; "Workers - Execute tasks in isolated git worktrees (Sonnet model)"
- How it differs: **the closest match for nested delegation**: a director, managers with their own workers, team branches merged up, worktrees. It is its own Node program driving the Agent SDK, not a skill inside a session; the README describes no review step, board, memory store or human steering surface.

**9.4 coding-pm**
- URL: https://github.com/horacehxw/coding-pm
- Organisation: the repository owner, horacehxw
- Date: no date shown (it requires OpenClaw "2026.2.19+")
- Quotes: "PM/QA skill for OpenClaw that manages Claude Code as a background engineer."; "You (IM)  →  coding-pm (PM/QA)  →  coding-agent (Engineer, background)"; "Git worktree isolation: each task gets its own branch and worktree"; "Merge on your approval → clean up"
- How it differs: **a PM written as a skill inside one host that drives another host's agent.** One engineer at a time, the user approves plan and merge, chat is the steering surface; no store, board, knowledge base or nested leads.

---

## Comparison table: the closest systems

"Not shown" means the page I opened did not say. Evidence is what the authors themselves report on the page I opened.

| System | Inside an existing harness, or own runtime | Who plans | Work isolation | Check before it lands | Shared memory across tasks | Human board or steering surface | Nested delegation (leads with own workers) | Evidence its authors report |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **This design** | Inside the host (a skill plus a local CLI), in Claude Code, Codex, Antigravity | The PM agent; the user approves roadmap goals and can steer any card | One git worktree per task, `pm/<task>` branch | PM review of the diff, tests on the merged tree in a temporary worktree, plugin vetoes, QA squad at sprint end; human only when `auto_merge` is off | Knowledge base of problems and attempts, claim vs observed outcomes | Local web board, Needs you questions, squad threads | Yes: headless leads of the same host, each with its own workers | For the paper to supply |
| Claude Code agent teams (2.4) | Inside the host (a host feature) | The lead session | None by default ("Two teammates editing the same file leads to overwrites") | User-configured hooks can block a task's completion; the lead synthesises | Task list stays on disk; no lessons store | The lead's terminal panel; talk to any teammate | No ("No nested teams"); not in `-p` mode | None (documentation) |
| Omnigent / Polly (9.1) | Own runtime (server and daemon) over existing harnesses | Polly, an orchestrator agent | Parallel git worktrees | A reviewer agent from another vendor, then the human merges | Not described ("Storage and memory" extras only) | Web UI with shared sessions, approval policies | Sub-agents under Polly; deeper nesting not described | None for Omnigent itself |
| cco (9.3) | Own runtime (Node, Agent SDK) | The Director agent | Git worktrees, team branches | Director merges; no review step described | Not described (workers resume their own SDK sessions) | Interactive CLI; no board described | Yes: Director, EMs, workers | None |
| CCPM (5.3) | Inside the host (an agent skill) | Agents, from the user's spec (page details not checked) | One worktree per epic, shared by its agents | "Tests, merge, cleanup" | GitHub Issues as the record | GitHub Issues | Not described | "Up to 3×" faster and other figures, no method shown |
| open-sdlc-skills (5.4) | Inside the host (one skill per role) | PM / Project Manager skills run by the user | One worktree per issue | Evidence gates (tests, reviewer skill, QA verify); "claims don't pass gates" | Committed markdown and GitHub issues | GitHub issues and PRs | Not described | Results stamped with the commit they were checked on; no study |
| coding-pm (9.4) | Inside one host (OpenClaw skill) driving another (Claude Code) | The PM skill; the user approves the plan | Worktree and branch per task | Acceptance testing, then merge on the user's approval | Not described | Chat (IM) | No (one engineer) | None |
| Vibe Kanban (5.5) | Own app over many hosts' agents | The human, on the board | A branch per workspace | The human reviews each diff | Not described | Kanban board | No | None; project sunsetting |
| GitHub Copilot coding agent (5.1) | Vendor cloud (Actions-based environment) | The agent plans one issue a human assigned | One branch per task in its environment | The human reviews and tests the PR | Not described on the page | Issues and PRs | Not shown | None on the page |
| MetaGPT (1.2) | Own runtime | A fixed SOP pipeline of role agents | Not described in the quote checked | Role agents in the pipeline | Not checked | None | No | Benchmarks in the paper (not checked here) |
| Magentic-One (4.5) | Own runtime | The Orchestrator agent, re-planning | Not checked | The Orchestrator tracks progress | Not checked | None | No | Benchmarks in the paper (not checked here) |
| Anthropic long-running harness (4.3) | Own harness | An initializer agent writes the feature list | Git commits in one environment | End-to-end browser tests | Progress file and git history | None | No | Qualitative ("dramatically improved performance") |

## What exists, what exists in part, what I did not find

**Clearly exists already.** A manager agent that writes no code, plans, hands work to coding sub-agents in parallel git worktrees and sends each diff to a reviewer before a merge: Omnigent's Polly (9.1), and in simpler forms cco (9.3) and coding-pm (9.4). A layer that sits above existing coding agents, under the name "meta-harness": Omnigent (9.1), which a July 2026 survey already calls "the first meta-harness" (9.2). A project-management or software-team process shipped as skills inside the host: CCPM (5.3), open-sdlc-skills (5.4), coding-pm (9.4). A lead session with teammates and a shared task list inside the host, with hooks that can refuse a task's completion: Claude Code agent teams (2.4). Nested delegation: cco's director, managers and workers (9.3); sub-agents nesting three levels in Claude Code (2.1) and ten in Antigravity (2.7). Boards over coding agents: Vibe Kanban (5.5), and trackers that assign issues to agents (5.1, 5.2). Memory of failed attempts for coding agents: PROJECTMEM (6.4); predicted against observed outcomes: SIM (6.5). The case for separating the agent that works from the one that judges, and for not trusting an agent's own report of success: Anthropic's harness design post (4.4), BOBA (7.4), Huang et al. (7.2). Sprints, retros and splitting teams along the code's structure are old ideas (8.2, 8.4).

**Found in part.** (a) Nested leads made of headless sessions of the same host, started from a skill inside that host's session: cco nests, but as its own SDK program; agent teams run inside the host but cannot nest and do not run headless (2.4); loktar00/agent-skills (Also opened) is a skill that drives fleets of headless harnesses, but of another tool and without leads. (b) Keeping an outcome as a claim until a third party observes it: open-sdlc-skills refuses claims at its gates, PROJECTMEM labels its records as candidates, SIM keeps predicted and observed outcomes; none of the pages I read stores, per lesson, who observed it and whether the observer was someone other than the author. (c) Card edits on a board as instructions to an agent: Vibe Kanban sends review comments to the agent and task-board (Also opened) blocks a card until a human moves it; neither has a planning agent that re-reads the board before each decision. (d) One task store and one PM role shared by several vendors' hosts on the same machine: Omnigent spans vendors, but as the runtime they run under.

**Did not find, after looking.** I did not find the phrase "harness within a harness" used by anyone (searched as an exact phrase). I did not find "PM as a skill" or "skills as the unit of extension" as phrases (searched as exact phrases; the PM-skill search found the PM skills listed above). I did not find a system that combines, in one place, a skill running inside the host, headless leads of that same host each running their own workers, merges gated on tests in a separate worktree, a persistent knowledge base that separates claimed from observed outcomes, a permanent QA squad, and a local board the agent treats as instructions. That is a statement about these searches (listed below), on these dates, not about the world: closed-source tools, unpublished projects and pages the search engine did not return are not covered, and the many small skill repositories in this space appear and change weekly.

## What I looked for and did not find

| Looked for | Queries (as typed) | Result |
| --- | --- | --- |
| The exact phrase "harness within a harness" | `"harness within a harness" agent` (extended) | No page uses it. Nearest: "meta-harness" (9.1) |
| "Meta-harness" | `"meta-harness" coding agents orchestration` (extended) | Found Omnigent (9.1), Meta-Harness 2603.28052 (Also opened, a different meaning: optimising harness code), meta-engineering harnesses 2605.25665 (Also opened) |
| "PM as a skill" | `"PM as a skill" OR "project manager skill" coding agent orchestrates sub-agents` | The phrase itself: not found. Found PM skills (coding-pm, technical-pm and others; only coding-pm opened) |
| "Skills as the unit of extension" | `"skills as the unit" agent extension` | Not found as a phrase; results were vendor skill pages |
| "Agent on top of an agent" | `"agent on top of" coding agent orchestrator runs Claude Code sessions as workers task board kanban` (extended) | Phrase not found; found kanban orchestrators (task-board opened; agetor and two agent-kanban projects not opened) |
| A skill-based PM with sprints, worktrees and a board | `"project manager" skill Claude Code subagents worktrees sprint board open source` (extended) | CCPM, open-sdlc-skills opened; mini-sprint and others seen only in results |
| Headless sessions as leads with their own sub-agents | `Claude Code plugin orchestrator spawns headless claude -p sessions as team leads with their own subagents hierarchical` (extended); `orchestration layer implemented as a skill inside Claude Code Codex host agent becomes manager starts headless sessions supervisor squads` (extended) | cco (own runtime) and loktar00 (skill, no leads). No skill-launched headless leads with their own workers found |
| Hierarchical multi-agent coding research | `hierarchical multi-agent software development LLM nested teams leads workers arXiv 2025 2026 git worktrees parallel coding agents` (extended) | No paper with nested teams over worktrees; STORM (Also opened) argues against worktree isolation |
| Team memory of failed attempts | `coding agent team shared memory of failed attempts lessons across tasks repository knowledge base arXiv 2026` (extended) | PROJECTMEM opened; MUSE, 2606.21024 and others seen only in results. None separates claimed from third-party-observed outcomes in what I read |
| Claimed vs actual success of coding agents | `coding agents claim success but tests fail self-reported completion versus actual outcome study 2025 2026 arXiv` (extended) | BOBA, 2605.29442 and FeatureArc opened |
| Blackboard systems (classic) | `Nii 1986 "Blackboard Systems" AI Magazine part one blackboard model of problem solving`; `... pdf` | Found the citation; the article page would not open (see Not verified) |
| Team Topologies | `Team Topologies Skelton Pais cognitive load stream-aligned teams official site key concepts` | Only secondary pages; not verified |

Other searches I ran, for the sources above: `ChatDev communicative agents for software development`; `LangGraph multi-agent supervisor documentation`; `Claude Code agent teams team lead teammates shared task list documentation`; `OpenAI Codex CLI subagents skills documentation developers.openai.com`; `Google Antigravity agent manager documentation subagents`; `GitHub Copilot coding agent assign issue documentation pull request`; `Linear agents for Linear assign issues to AI agents developers documentation`; `Cursor background agents cloud agents documentation parallel agents worktrees`; `Anthropic engineering effective harnesses for long-running agents`; `OpenAI "A practical guide to building agents" manager pattern decentralized pdf`; `Omnigent Databricks github orchestration layer over Claude Code Codex`; `vibe-kanban github BloopAI orchestrate coding agents`; `multi-agent LLM systems fail why taxonomy MAST arXiv 2025`; `Atlassian Rovo Dev agent Jira assign work item to agent documentation`; `Smith 1980 "contract net protocol" ...`; `Brooks "The Mythical Man-Month" communication ...`.

## Also opened and checked (not central; usable if needed)

| Source | URL | Date shown | Quote | Note |
| --- | --- | --- | --- | --- |
| LangChain multi-agent docs | https://docs.langchain.com/oss/python/langchain/multi-agent | not shown | "A main agent coordinates subagents as tools." | Supervisor-as-tools pattern in a library |
| Claude Code hooks | https://code.claude.com/docs/en/hooks | not shown | "Hooks are user-defined shell commands, HTTP endpoints, MCP tool calls, LLM prompts, or subagents" | Hook events include SubagentStop, TaskCompleted, TeammateIdle |
| Claude Code worktrees | https://code.claude.com/docs/en/worktrees | not shown | "Running each Claude Code session in its own worktree gives it a separate copy of the files to edit" | Built-in worktree isolation for sessions and subagents |
| Cursor Cloud Agents | https://cursor.com/docs/cloud-agents | not shown | "Cloud Agents were formerly called Background Agents."; "Cloud agents produce merge-ready PRs with artifacts to demo their changes." | Vendor cloud agents in isolated VMs |
| OpenHands | https://arxiv.org/abs/2407.16741 | v1 23 July 2024; v3 18 Apr 2025; ICLR 2025 | "safe interaction with sandboxed environments for code execution, coordination between multiple agents" | Wang, Li, Song, Xu and others (24 authors) |
| Effective context engineering | https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents | Sep 29, 2025 | "specialized sub-agents can handle focused tasks with clean context windows" | Rajasekaran, Dixon, Ryan, Hadfield |
| Jira: agents on work items | https://support.atlassian.com/jira-software-cloud/docs/collaborate-on-work-items-with-ai-agents/ | mentions "December 3, 2026" | "The agent gets to work when anyone moves work into the column it's added to." | Board column as the trigger |
| task-board | https://github.com/NicholasMTElliott/task-board | not shown | "Manual approval gates block progression until a human moves the card." | Containers plus worktrees, review agent, auto-merge with retries, memory bank; own runtime |
| How Coding Agents Fail Their Users | https://arxiv.org/abs/2605.29442 | v1 28 May 2026; v2 31 Aug 2026 | "We present an observational study of 20,574 coding-agent sessions from 1,639 repositories across IDE and CLI workflows." | Tang, Chen, Xu, Shi, Huang, McMillan, Dong, Li; self-reporting grows "in share" (no rate in the abstract) |
| FeatureArc | https://arxiv.org/abs/2610.37434 | 27 Oct 2026 | "their self-tests rarely revisit earlier stages" | Wang, Wu, Gao, Feng, Lu, Hu |
| Meta-Harness (optimising harness code) | https://arxiv.org/abs/2603.28052 | 30 Mar 2026 | "We introduce Meta-Harness, an outer-loop system that searches over harness code for LLM applications." | Lee, Nair, Zhang, Lee, Khattab, Finn. Same word, different meaning |
| Meta-Engineering Harnesses | https://arxiv.org/abs/2605.25665 | 25 May 2026 | "report results from an early production deployment spanning 17 features over several weeks" | Sengupta, Briggs, Myshakivskyi; role agents, adversarial verification, own architecture |
| What makes a harness a harness | https://arxiv.org/abs/2606.10106 | 8 Jun 2026 | "It names the layer that wraps a language model and turns it into a coding agent able to act on a repository." | de Macedo; draws the line against "an orchestrator" (abstract only) |
| loktar00/agent-skills | https://github.com/loktar00/agent-skills | not shown | "one main agent that drives fleets of headless coding-agent harnesses toward a goal." | A skill inside Claude Code driving other harnesses headless |
| STORM (state management) | https://arxiv.org/abs/2605.20563 | 19 May 2026 | "explicit state management is a more effective foundation for multi-agent collaboration than workspace isolation" | Liu, Chen, Xu, Jiang, Dong. A counterpoint to worktree isolation |

## Not verified: may not be cited

| Source or claim | What I tried | What happened |
| --- | --- | --- |
| Nii, "Blackboard Systems, Part One" (AI Magazine 7(2), 1986) | https://ojs.aaai.org/index.php/aimagazine/article/view/537; the issue page https://ojs.aaai.org/index.php/aimagazine/issue/view/60; https://aitopics.org/doc/journals:480378D1 | AAAI pages returned a bot-protection "Access Denied"; aitopics refused the connection. Citation details seen only in search results |
| Team Topologies (Skelton and Pais) | One search | Only secondary pages (Fowler, InfoQ, a publisher excerpt) in results; none opened |
| LangGraph supervisor library "deprecated" | https://docs.langchain.com/oss/python/multi-agent | 404. The deprecation claim was in search results only |
| GitHub Copilot "cannot approve or merge its own PR" | The concepts page (5.1) | Not on the page I opened; seen in a search summary only |
| Cursor 2.0 parallel agents date (Oct 29, 2025) | https://cursor.com/docs/cloud-agent.md (404), then the cloud-agents page | The date came from a third-party guide; not on the vendor page |
| Linear Agent writing code "with Claude Code and Codex" | Search only | Not opened |
| Atlassian Rovo Dev in Jira | Search only | Blog posts not opened |
| agetor, Jasper-Tsai/agent-kanban, yetanotherorchestrator Agent Kanban, agentic-kanban, code-factory | Search only | READMEs not opened |
| claw-orchestrator, 3StanTech/skills-orchestration, the "orchestrate" skill ("54% less coordination overhead"), herdr-orchestration | Search only | Not opened; the 54% figure is from a listing snippet |
| technical-pm, coding-agent-pm, pm-architect, mini-sprint | Search only | Not opened |
| MUSE (2610.38332), Negative Knowledge (2606.21024), Memory transfer (2604.14004), Who Remembers What (2611.10439), failed-attempt memory study (2610.41433), Lessons Outlive Their Failures (2610.32578) | Search only | Not opened |
| FeatureArc "73.8% / 52.7%" figures | The abstract page (Also opened) | Not in the abstract; seen in a search snippet only |
| BOBA "43 of the 300 misses" figure | The abstract page (7.4) | Not in the abstract; seen in a search snippet only |
| MAST v3 "1600+ traces", "NeurIPS 2025" | The abstract page (7.3) | The page shows no venue; the counts came from search snippets |
| "A framework operates above the harness" (2606.10106) | The abstract page | Not in the abstract; seen in a search snippet only |
| Omnigent "Apache 2.0, released June 2026", open-source alpha vs managed beta | Search only (Atlan, heise) | Secondary; the README shows "Status: alpha" only |
| Addy Osmani, "The Code Agent Orchestra" | Search only | Not opened |
| Codex running concurrent agents in worktrees (as reported in arXiv 2608.21156) | Search only | Not opened; the Codex subagents page I opened does not mention worktrees |
| Brooks, publisher page and edition | One search | Not found; the chapter text (8.3) was read from a course copy |

## Warnings for the reader

- **Quotes came through a fetch tool.** See "How to read these notes". Check each quote on the page before it is printed. The PDF quotes (4.6, 8.1, 8.3) were copied from text I extracted myself and are the safest.
- **Vendor documentation is undated and moves.** None of the Claude Code, Codex, Antigravity, Cursor, Linear or Copilot pages shows a date; the Claude Code pages name versions up to v2.1.331. The Codex docs at developers.openai.com now redirect to learn.chatgpt.com. Re-read them when the paper is finalised and cite them with an access date.
- **Vendor and project claims with no evidence.** CCPM's "Up to 3× faster", "75% reduction in bug rates" and a 100% vs 27.7% table have no method on the page. The Omnigent launch post gives no measurements of Omnigent. Anthropic's 90.2% (4.2) is on an internal eval.
- **Sources that pull against this design.** Agentless (3.3) shows a simple pipeline beating complex agents; MAST (7.3) finds multi-agent gains "often minimal"; Anthropic (4.2) says coding parallelises less than research and multi-agent runs use about 15 times the tokens; STORM (Also opened) argues explicit state management beats worktree isolation. The paper should answer these, not leave them out.
- **The vendor's own team feature cannot do what this design does with leads.** Agent teams do not run in `-p` mode and cannot nest (2.4). That supports the claim that headless nested leads are this design's own addition, but it is a statement about one vendor's current, experimental feature.
- **The project's own docs vs the page.** `docs/kb/design.md` describes the SIM paper as "(Google, November 2026)". The arXiv abstract page I opened shows no affiliation; check the PDF before repeating it.
- **Projects that are changing.** Vibe Kanban says it is "sunsetting". Omnigent is "alpha". Agent teams are "experimental". Most of the small skill repositories show no dates at all.
- **Two meanings of "meta-harness".** Omnigent uses it for a layer over agents; Lee et al. (2603.28052) use it for an optimiser that searches over harness code. A paper using the word must say which.
