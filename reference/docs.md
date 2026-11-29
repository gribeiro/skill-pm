## docs.list

10 - `docs/squads-spike.md`: spike on running squad leads as headless `claude -p` sessions; the design behind `pm squad launch`, `stop` and `resume`.

20 - `docs/spike/summarize_stream.py`: the spike's throwaway helper that summarizes a `claude -p --output-format stream-json` log.

30 - `docs/squad-skill-dry-run.md`: a dry run of the supervisor and squad-lead modes on a two-squad toy repo, with the leads played by hand.

40 - `docs/squad-live-dogfood.md`: a dogfood report of real headless squad leads on a toy repo.

50 - `docs/board-ui-spike.md`: an audit of the local board and a prioritized task list for it; its screenshots are in `docs/board-ui-spike/`.

60 - `docs/db-spike.md`: spike on whether SQLite is good enough or the store should move to Postgres (decision: stay on SQLite), with the measurements and follow-up tasks.

70 - `docs/request-wait-spike.md`: spike on why board requests wait for the PM (measured on the request history; decision: wake the PM when a request arrives and show the wait on the board).

80 - `scripts/spike/db_bench.py`: that spike's throwaway benchmark (store sizes, board and `pm status` query costs, write contention, claim races); it refuses the real database.

90 - `docs/spikes/tech-stack.md`: spike on whether the stack needs architecture changes, a library or parts in Rust (decision: keep the stack, no dependency and no Rust; four targeted architecture tasks), with the measurements.

100 - `scripts/spike/bench_serve.py` and `scripts/spike/bench_cpu.py`: that spike's benchmarks. `bench_serve.py build DIR` makes a synthetic board of 5,000 tasks and 50,000 events (and the demo story), `time DB PROJECT` times the board's reads on it (wall, CPU, size, statements, with the load average), `compare DB PROJECT` checks `pm stats` against the reads it replaced; `bench_cpu.py N DB PROJECT` times `pm` commands. Both refuse to run without a temp `HOME`, `PM_HOME` and `PM_DB` (`scripts/spike/bench_guard.py`, through `pmtool/install_guard.py`).

110 - `docs/storage.md`: the tables and the module and functions each board feature uses, where pm's files live (the SkillPM home and its migration), and how to make a claim atomic (current, unlike the records above).

120 - `docs/hosts.md`: connected host sessions and the PM role: what a session is, who may run what, the claim rules and windows, the heartbeat's cost, the upgrade of a running system (current).

130 - `docs/hosts-checklist.md`: the checklist to run after each release on a real Claude Code, Codex and Antigravity session (install, the PM role, sub-agents, `pm worker launch`, transcripts, cost, `pm request wait`, review, merge, close), with a result column per host; `scripts/host_trial.sh` makes its trial project and `scripts/host_trial_report.py` fills a host's column from the trial's data (current).

140 - `docs/roadmap.md`: the roadmap ("Plan future sprints"): the decisions, the data model, the roadmap's JSON, the state machine, who may do what, every command and API route, and the events: the contract the Roadmap view, the product owner run and the PM's hand-off build on (current).

150 - `docs/insights-check.md`: the Insights check: what each receipt type must resolve to, what counts as a figure, a share, a quotation or a trend in the analyst's prose, the rounding, the `derive` language, chart data, the mock's five insights as fixtures and what the check cannot catch (current).

160 - `docs/insights-store.md`: the Insights store: the decisions, the data model, every JSON shape (a run, an insight with its receipts, trend, actions, reactions and history), the run states, who may do what, every command and API route, the events, and the seams the check, the reactions, the analyst run and the page fill (current).

170 - `docs/squad-messages.md`: a squad's message thread: the decisions, the data model, the thread's JSON, read marks and unread for whom, who may do what, every command and API route, the events, masking, and the fenced text a lead's prompt gets: the contract the lead's side and the squad page build on (current).

180 - `docs/routing.md`: model routing: the decision order, what a model is in each host (`options.host_alias`), task size, the `route_rules` table and where routing takes effect (current).

190 - `docs/kb/design.md`: the knowledge base (`pm kb`): what the Self-Improvement Memory paper found, the data model, provenance and masking, what is not done and how to evaluate it (current).

200 - `docs/plugins/`: the plugin system: `design.md` (kernel, manifest, trust model, extension points), `authoring.md` (how to write one) and `core-wiring.md` (the plugin board's core wiring).

210 - `docs/design/`: the board's visual direction: `direction.md` (what the design is and why, the token system, component rules) and `shots/` (before and after screenshots; README.md's two images are `shots/readme/board-desk-light.png` and `shots/roadmap/roadmap-desk-light.png`).

220 - `docs/design/insights.md`: the design note for the rebuilt Insights page (findings under three questions, the trace, the states, every string, the decisions for the user); its static mock is `docs/design/mocks/insights/` (open `index.html` from a checkout; it links the board's own stylesheets).

230 - `docs/design/insights-2.md`: the second Insights design: an AI analyst's three to five conclusions above the first design's findings, every figure linked to a receipt that `pm` checks, trends only beside a claim, dismiss and "this is wrong" remembered in the knowledge base, the analyst run and its build tasks; its static mock is `docs/design/mocks/insights-2/` (open `index.html` from a checkout).
