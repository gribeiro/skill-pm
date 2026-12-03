<h1><picture><source media="(prefers-color-scheme: dark)" srcset="pmtool/static/logo-dark.svg"><source media="(prefers-color-scheme: light)" srcset="pmtool/static/logo-light.svg"><img src="pmtool/static/logo-light.svg" alt="SkillPM" width="246" height="64"></picture></h1>

SkillPM (`pm`) is an autonomous project manager for Claude Code, OpenAI Codex and Antigravity. Type `$pm <goal>` in Codex or `/pm <goal>` in the other hosts in any git repo: it plans the goal into sprints and tasks, hands the tasks to worker agents that each work in their own copy of the repo, reviews and merges what they deliver, and keeps going until the goal is done. You watch and steer it from a local web board.

**Agents and contributors:** the full reference (every `pm` command, the board's JSON API, squad operations, storage and development) is in [README_AGENTS.md](README_AGENTS.md).

![A request for a cancellation link is typed into Ask the PM. The PM files two cards, which move from Backlog through In progress and Review to Done.](docs/design/shots/readme/request-to-done.gif)

## Set it up with your agent

Paste this into Claude Code, Codex or Antigravity, and your agent installs SkillPM and tells you how to start.

```text
Install SkillPM, a project manager skill for coding agents, on this machine.
1. Check that git and Python 3.9 or newer are installed (git --version, python3 --version). If either is missing, stop and tell me.
2. If ~/skill-pm exists, run git pull in it. Otherwise run: git clone https://github.com/gribeiro/skill-pm.git ~/skill-pm
3. Tell me in one line what the installer does (it only makes links: the app in ~/.skillpm/app, the pm command in ~/.local/bin, and the pm skill for Claude Code, Codex and Antigravity), then run ./install.sh in ~/skill-pm.
4. Check the install: ~/.local/bin/pm --version must print a version, and ~/.local/bin/pm home status must name ~/.skillpm. If ~/.local/bin is not on my PATH, tell me the line to add to my shell profile.
5. Read ~/skill-pm/README_AGENTS.md (the first 130 lines) and ~/skill-pm/skills/pm/SKILL.md so you know how pm works. Do not start any work yet.
6. Tell me to open a new session in a git repository, so the skill is picked up, and to type /pm followed by a goal (in Codex: $pm followed by a goal). Say that pm serve --ensure prints the address of the board.
If a step fails, show me the exact error and stop. Do not use sudo.
```

## Features

- **The `/pm` skill and sprints:** a goal becomes prioritized tasks, each with a done definition you can check, grouped into sprints; the PM closes each sprint with a short retro and starts the next.
- **The `pm` CLI:** a standard-library Python tool that holds every project, sprint, task and run in one local database and does the git work (review, test, merge, recover, clean up).
- **The board** (`pm serve`): a local kanban page over the same data. Move a card, change a priority or set the owner to `you`, and the PM treats it as an instruction.
  - **Needs you:** what waits on you, at the top of the board, each as a question with its choices ("Merge this?", then Merge it, Send it back or Drop the work); you answer in place and the PM, or the squad lead that asked, is told.

    ![In Needs you, the PM asks how long to hold a waitlist offer. The user selects 30 minutes and sends the answer.](docs/design/shots/readme/needs-you.gif)

  - **Screenshots in Needs you:** paste, drop or choose up to 6 images on your answer, and see the ones the PM or a lead attached to its question; they stay in pm's data folder on this computer and aren't checked for secrets ([docs/needs-you.md](docs/needs-you.md), section 6).
  - **Ask the PM:** write a request in your own words; an assistant files it as tasks or asks you a few multiple-choice questions first.
  - **Planner mode:** a request too big for one task is handed to the PM to plan as a sprint of its own.
  - **Roadmap:** write the vision, plan future sprints in a dialogue with an AI product owner, then edit, reorder and approve its sprint goals; the PM plans only what you approve (`G` then `R`).
  - **Talk to a squad:** on a squad's card or board, write to the squad and read its lead's answers in one thread, see whether the lead has read each message and whether it is running, and answer its questions in place.
  - **Inbox:** only what waits on you, what failed, and a roll-up of what got merged.
  - **Triage:** problems found outside a task's scope wait in a queue for you or the PM to accept, decline or snooze.
  - **Knowledge base:** a wiki of what agents learned on the project (problems with every attempt to fix them, and pages), to read, correct or add to (`G` then `K`).
  - **Insights:** a few conclusions an AI analyst draws from the project's records, every figure linked to its evidence, and the findings: what keeps going wrong, where work gets stuck, what it cost.
  - **Skill board:** create, edit, copy and delete a project’s saved jobs (or describe a new one in your own words and check the assistant's draft), and see the latest outcome on each card.
  - **Milestones:** goals that span several sprints, with progress and a target date.
  - **Saved views:** name a set of filters and display options, and star tasks and views as favourites.
  - **Command menu:** `Ctrl+K` (`⌘K`) finds any task or board action.
  - **Simple view:** `M` strips every card to its title, priority, sprint and labels and hides the extras (an Ask the PM button stays in the header); press it again to get the full board back.
  - **Themes:** 22 looks for the whole board (colours, and some change fonts and corners), each with a light and a dark version. Open Settings > Board: rest the pointer on a card, or arrow to it, to try it on the page; click it or press `Enter` to keep it, `Esc` to go back. The **mode** (System / Light / Dark) is separate: it picks the theme's light or dark version. It is in Settings > Board and the command menu ("Mode: Dark"), and at the right of the header on a wide screen when there is room. The command menu has "Theme: next" and "Theme: <name>". Adding one is a single CSS file: see [Themes](README_AGENTS.md#themes-and-browser-requirements).
  - **From your phone:** `pm lan passcode`, then `pm serve --ensure --lan`, opens the board to your home network behind a passcode login; plain HTTP, so only on a network you trust ([docs/lan.md](docs/lan.md)).
  - **Hide a project:** Settings > Projects on the board takes a project off the board's picker and All projects; its tasks and agents carry on, and you can show it again there.
  - **Terminal app** (`pm tui`): the board in your terminal, drawn as lanes: answer what waits on you in the Needs-you strip (`1`-`9`, Enter sends, `y` confirms a merge or a drop), ask the PM from any screen (`n`; Enter sends, Ctrl+O starts a new line, Esc keeps the draft), and approve, move or remove Roadmap goals. `?` shows every key. It draws in the web board's colours where the terminal can (true colour or 256 colours; the 8 basic colours otherwise); `NO_COLOR=1` turns colour off ([docs/tui.md](docs/tui.md)).
  <!-- Board features: add one line here (and the full description in README_AGENTS.md, "The board"). -->
- **Squads:** a large goal can be split into squads, each with its own lead agent, workers and branch, under one supervisor. A finished squad can be archived from its card on the Squads page (or `pm squad archive`): it leaves the lists with its history kept, Show archived lists it again, and Restore brings it back.
- **Workers on other models:** register OpenAI, Ollama, LM Studio or any command-line agent and run workers on it.
- **Codex models, from Codex:** `pm model discover codex --register` registers the models the installed Codex CLI lists; each says unverified until a run on it succeeds.
- **Model routing:** rules in Settings > Models pick each task's model by label, priority, size or squad, a model set on one task wins, and `pm route` says why.
- **QA at sprint end:** with `pm project set --qa`, a permanent QA squad tests what each sprint delivered and files the bugs it finds.
- **Knowledge base** (`pm kb`): what agents learn about a project, kept per project: pm records attempts from worker reports and outcomes from run and merge events. Read and edit problems and wiki pages on the board.
- **Skill board saved jobs** (`pm skill`) include jobs to sort Triage, post a sprint update, clarify Knowledge summaries and recap the last stand-up from one ready source.
- **Saved job sources** require a certified runner with tools disabled. Source additions cite their records and can be undone together.
- **Plugins:** local Python packages that add commands, react to events or refuse a merge.
- **Secret masking:** API keys, tokens and passwords that agents write are masked before they are stored.
- **Antigravity support:** the same skill and board work in Antigravity as in Claude Code and Codex.
- **One PM when several AI hosts are connected:** you pick which host (Claude Code, Codex, Antigravity) is a project's PM in Settings > Project; another host takes over only while it isn't connected, and the others work as workers or observers.

## Install

```sh
git clone https://github.com/gribeiro/skill-pm.git
cd skill-pm
./install.sh
```

This installs SkillPM once, as `~/.skillpm/app` (a link to your clone, so a `git pull` updates it), and links the `/pm` skill into Claude Code (`~/.claude/skills/pm`), Codex (`~/.agents/skills/pm`) and Antigravity (`~/.gemini/config/plugins/skillpm`), and the `pm` command into `~/.local/bin`. Pass `--claude`, `--codex` or `--antigravity` to link only those hosts, and `--uninstall` to remove the links that point at this clone (your data stays). It is safe to run again. Run it in your clone, not in a git worktree: from a worktree it refuses and changes nothing (`--force` if you do mean to install that worktree). When an agent runs it, it may make a first install or run it again in the clone you installed, but it refuses to move an install that points at another clone, to install from a worktree, or to uninstall: you run those yourself. Start a new session in each host to pick up the skill.

`pm update` brings an install to the newest release. With **Update automatically** on (Settings > Updates; on by default) the board does it for you about once a day when nothing is running; it installs whatever is tagged on the repository's default branch, and turning it off stops every check.

You need Python 3.9 or newer (macOS's own `python3` is fine) and nothing else: no packages, no build step. The skill, the board and workers work in whichever host you use. Four things pm starts by itself still run only through the `claude` program (Claude Code's command-line tool), so they need it on your `PATH` even when you work in Codex or Antigravity: squad leads, the Ask the PM assistant, the Roadmap's product owner and the Insights analyst.

## Quick start

In Codex, enter `$pm add input validation to the signup form` in a git repo. In Claude Code or Antigravity, enter the goal as follows.

```text
/pm add input validation to the signup form
```

The PM shows you its plan and the board's address (by default http://127.0.0.1:8765/), then starts the work without waiting. Open the board to watch the cards move. A few things to try:

```sh
pm status            # where every task stands, from a terminal
pm serve --ensure    # start the board (or find the running one) and print its address
/pm status           # in the chat: a summary, no work started
/pm stop             # in the chat: start no new workers; running ones finish
```

When the goal is done, or nothing is ready, the PM gives a final report. Run `/pm` again later to carry on.

## Plan future sprints

The board's Roadmap (`/roadmap`, or `G` then `R`) is where you plan the next few sprints with an AI product owner. Use **Ask the PM** for one thing you want now ("add a CSV export"); use the Roadmap for where the project should go over the next months ("offline, then phones, then teams"). The product owner only proposes: nothing becomes a sprint until you approve it, and the PM plans only what you approved. To change priority later, move any goal that hasn't started, planned ones too: its sprint moves with it, and the board tells you first when that would put a sprint ahead of work it depends on.

![On the Roadmap, the PM plans the approved first-visit deposits goal into a sprint. The user moves it up so it runs next.](docs/design/shots/readme/roadmap.gif)

1. **Write the vision:** a few sentences on where the project should be in a few months, in your own words.
2. **Click Plan future sprints:** the product owner reads the vision and the project, and proposes a goal for each future sprint, each with why (from your vision, or its own suggestion). It may ask you a few multiple-choice questions first.
3. **Talk it over:** write to it in the dialogue ("phones can wait"); it answers and changes its proposal.
4. **Edit, reorder and remove** the goals until the order is the one you want; add your own with "+ Add a goal".
5. **Approve** the goals you want planned, one by one or with Approve all. They move to "Waiting for the PM to plan"; the rest stay proposed.
6. **The PM plans them:** it says it has seen each one (its note shows on the goal), then makes each one a sprint with its tasks, in your order. Planned sprints appear at the top of the line, each with "Open on the board".

The same works from a terminal: `pm roadmap vision`, `pm roadmap propose`, `pm roadmap approve` ([Roadmap](README_AGENTS.md#roadmap-plan-future-sprints)).

## One install, several hosts

You can use SkillPM from Claude Code, Codex and Antigravity on the same machine, even on the same project at the same time. They share one install and one database, and nothing runs in the background.

- **Where the data lives:** in `~/.skillpm`, for every host, so a task one host planned is the same task the others see. `pm home status` says where it is. Data from an older version is in `~/.servicepm` (or, older still, `~/.claude/pm`) until you move it (see below).
- **Who is the PM:** one session per project plans, merges and closes sprints. You pick the host in Settings > Project > Preferred PM (or run `pm pm set --preferred codex` in a terminal); with no choice, the first host to start `/pm` gets it. A `/pm` in another host is told who the PM is and offers to work on a task you name, or to watch and review. If the PM runs no `pm` command for an hour, the next host to start `/pm` takes over; the preferred host takes the role back when it returns. `pm pm status` says who it is.
- **Which model a task runs on:** a model set on the task itself wins; otherwise the routing rules in Settings > Models (for example "label `ui` → sonnet"), in order; otherwise the project's worker model. `pm route <task>` says which and why, and what each host runs it as. Codex and Antigravity can run a registered model as a sub-agent only when it has a name in that host ([Model routing](README_AGENTS.md#model-routing)); otherwise the PM starts it with `pm worker launch`.

## Where your data lives

- Everything is in one folder, `~/.skillpm`: one SQLite file, `pm.db`, plus logs and state (set `PM_DB` to use another database).
- Data from before is in `~/.servicepm` (or `~/.claude/pm`) until you run `pm home migrate` (try `--dry-run` first, and stop the board and any workers): it copies everything over and checks the copy, and the old folder stays in place, read-only. Then run `./install.sh` again so the host links use `~/.skillpm/app`.
- Each worker gets its own git worktree under `~/projects/.pm-worktrees/<project>/`, on a `pm/<task>` branch, so your own checkout and uncommitted changes are left alone.
- API keys for other models are kept in the macOS Keychain (or a private file next to the database elsewhere), never in the database.

## Keyboard shortcuts

The board can be used entirely from the keyboard. Press `?` on the board for the full list. The ones to start with: `/` search, `C` Ask the PM, `Ctrl+K` (`⌘K`) the command menu, arrow keys to move between cards, `Enter` to open one. The complete list is in [README_AGENTS.md](README_AGENTS.md#keyboard-shortcuts).

## Settings

`/settings` (the gear in the header, or `G` then `S`) has twelve sections, each also at `/settings/<section>`: Project, Projects on the board, Milestones, Board, Models, Server, Network, Updates, Data, Sources, Plugins and Plugins from suggestions. Sources connects folder and program inputs to saved jobs. Source authors can test JSON with `pm source check-output`, using `--status 3` for a declared error or `--secret-file PATH` for a synthetic secret. See [Settings](README_AGENTS.md#settings) for what each one holds.

## Security

- The board server only listens on your own machine (loopback), checks that requests name it and come from its own page, and sends no CORS headers. It has no login there.
- `pm serve --lan` also opens it to your local network, only after you set a passcode (`pm lan passcode`; stored as a salted hash). A device without the passcode gets a login page and nothing else. It is plain HTTP: anyone on the same network can read the traffic, the passcode at login included, and a device that logs in acts as you. Use it on a home network you trust, not a shared or public one. Agents can't turn it on ([docs/lan.md](docs/lan.md)).
- Every change made through the board needs a write token that the server creates at each start and puts only in the board page. This keeps agents and scripts from writing through the board by accident; it does not stop a program on your machine that sets out to read the page, just as it could open the database file.
- Masking is a safety net against accidents, not a barrier: `pm` masks secrets in what agents write, but an agent hiding a key on purpose (encoded, split up, look-alike letters) can get past it. What you type on the board is stored as typed, with a warning first. `pm doctor secrets` finds secrets stored earlier.
- Plugins are local code that runs as you, with no sandbox, so only you can enable them, from a terminal.

The full text is in [README_AGENTS.md](README_AGENTS.md#json-api) (the board server) and under [Project and tasks](README_AGENTS.md#project-and-tasks) (masking).

## Docs

- [README_AGENTS.md](README_AGENTS.md): the full reference for agents and contributors. Start here.
- [`skills/pm/SKILL.md`](skills/pm/SKILL.md): how the PM behaves (the source of truth).
- [`CONTRIBUTING.md`](CONTRIBUTING.md): how to add a feature without touching shared files.
- [`docs/storage.md`](docs/storage.md): the database tables and the functions each board feature uses, and where pm's files live.
- [`docs/hosts.md`](docs/hosts.md): several hosts on one project: how the PM is chosen and who may run what.
- [`docs/hosts-checklist.md`](docs/hosts-checklist.md): the checklist for a real sprint on each host, run after each release, with its results.
- [`docs/routing.md`](docs/routing.md): which model each task runs on, and why.
- [`docs/kb/design.md`](docs/kb/design.md): the knowledge base's design and the paper behind it.
- [`docs/kb/guide.md`](docs/kb/guide.md): how to use the knowledge base: writing good entries, how briefs use them, masking, turning it off.
- [`docs/plugins/`](docs/plugins/): the plugin system: `design.md`, `authoring.md` (how to write one) and `core-wiring.md`.
- [`docs/plugin-suggestions.md`](docs/plugin-suggestions.md): plugin suggestions on the Insights page: what they count, your answers, and how a plugin built from one arrives disabled.
- [`docs/design/direction.md`](docs/design/direction.md): the board's visual direction.
- [Theme credits](README_AGENTS.md#theme-credits): the palettes behind the well-known board themes and their licences.
- [`docs/qa/checklist.md`](docs/qa/checklist.md): what QA checks at the end of a sprint.
- The other files in `docs/` are historical records, listed in [README_AGENTS.md](README_AGENTS.md#docs).

## Background

[A harness within a harness](docs/paper/harness-within-a-harness.md) is a draft design note and a record of this project: what the design is, what already exists elsewhere, what building the tool with itself showed, and what went wrong. It was written, reviewed and source-checked by agents and is not peer reviewed; its working notes are in `docs/paper/notes/`.

## License

Apache License 2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
