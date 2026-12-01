# QA checklist

The standing checklist the QA squad runs at the end of every sprint. It
starts as the generic template that ships with `pm` (`pm qa checklist`
prints it); edit this copy to fit the project.

QA tests and reports. It never edits product code (only its own scope:
test scripts, reports, QA tooling), never touches the user's real data or
running services, and files every problem as a task instead of fixing it.

## 1. Delivered tasks

For each task the sprint delivered (the QA task's brief lists them, with
their merge shas and done definitions):

- [ ] Check out the base branch at or after the task's merge sha.
- [ ] Verify each point of its done definition, one by one, on the base
      branch (not on the task's own branch).
- [ ] Note pass or fail, with the command or steps you used.

## 2. Tests

- [ ] Run the project's `test_cmd` on the base branch (`pm test <worktree>`)
      and record the result.

## 3. Use the product as a user would

- [ ] Web UI: open it in a real (headless) browser at phone, tablet and
      desktop widths (for example 390, 1024 and 1440 px), in every theme
      it supports; click through every surface the sprint touched.
- [ ] CLI or library: run its public commands or API against throwaway
      data (a temporary directory or database), including the error paths.
- [ ] Accessibility: keyboard only, focus order, labels, contrast.

## 4. Regression

- [ ] Re-run the QA scripts earlier sprints added (under `tests/qa/` or
      wherever this project keeps them).
- [ ] Here: `scripts/run_tests.py --qa` (or `CHECK_QA=1 scripts/check.sh`) adds `tests/qa/` to the unit tests; without it neither mode runs them.

## 5. Bugs

File every problem as its own task, never as a fix:

- supervisor-level (no squad), labels `qa` and `bug`;
- title: what is wrong, in one line;
- detail: steps to reproduce, expected, actual, environment, and a
  screenshot or log path when there is one;
- priority `P0` if it breaks a delivered task's done definition, `P1` if
  it hurts a user, `P2` otherwise.

```sh
pm task add <slug> "<what is wrong>" --priority P0 --label qa --label bug \
  --detail "Steps: ... Expected: ... Actual: ... Screenshot: ..."
```

## 6. Report

- [ ] Write `docs/qa/<sprint-slug>.md`: the sprint, the base sha you
      tested, a pass/fail table (one row per delivered task and per
      checklist section) and the list of bugs filed.
- [ ] Add regression tests or scripts for what you verified, inside the
      QA squad's scope, so the next sprint's QA re-runs them.
- [ ] Commit the report and scripts on your own branch; the supervisor
      integrates it.

## 7. This repo (claude-pm): board and CLI

Never touch the real DB (`~/.skillpm/pm.db`, or the older `~/.servicepm/pm.db`
and `~/.claude/pm/pm.db` not yet migrated) or the user's live board on
port 8765: always set `PM_DB` to a temporary file and serve the board on a
free port.

- [ ] **Done definitions against `main`:** for each delivered task, check
      out `main` at or after its merge sha in a worktree of your own and
      verify the done definition there.
- [ ] **Tests:** `pm test <worktree>` (runs `scripts/check.sh`).
- [ ] **Board, every surface:** with `scripts/board_shots.py` (its CDP
      client drives headless Chrome; `--db` copies a DB, never opens the
      given one) shoot the board (`/`, `/squads`, `/squad/<name>` and any
      page the sprint added) at 390, 1024 and 1440 px wide, in both light
      and dark themes (the script shoots 390 and 1440; for 1024, drive its
      CDP client from a wrapper under `scripts/qa/`). Look at every shot; click through what the sprint
      changed (create, drag, filters, detail sheet, keyboard shortcuts).
- [ ] **Drag and drop:** drive it for real with `Input.setInterceptDrags`
      + `Input.dispatchDragEvent` (`Board.drag` in `scripts/qa/board_qa.py`:
      press and move the mouse on the card's grip, Chrome starts the HTML5
      drag and hands it back as `Input.dragIntercepted`, the rest of the
      gesture is replayed with Chrome's own drag data), never with scripted
      `DragEvent`s. Check every move in the DOM, in the temp DB and after a
      reload. Touch drag can't be driven headless (it becomes a scroll).
- [ ] **CLI:** run the commands the sprint touched against a temp
      `PM_DB`, with `--json` and without, including the error paths (exit
      code 2 and `{"error": ...}`).
- [ ] **Accessibility:** keyboard only (Tab order, Escape, the shortcut
      keys), the accessibility tree (names and roles over CDP), and
      contrast (`scripts/contrast_check.py`) in both themes.
- [ ] **Regression:** run every `tests/qa` module **in full on the current
      main** (each module on its own, one at a time), not only the tests
      tied to bugs: `python3 -m unittest discover -s tests/qa -t . -p
      MODULE.py` from the repo root (see `tests/qa/README.md`; not part of
      the default `scripts/check.sh`, `CHECK_QA=1` adds them). Since
      Sprint 9:
      - `tests/qa/test_cli_sprint9.py`: CLI and API of every Sprint 9
        backend task (temp `PM_DB`, `PM_HOME`, `HOME`, own `pm serve`);
      - `tests/qa/test_board_core.py`: board core surfaces in headless
        Chrome (harness `scripts/qa/board_qa.py`; layout sweep:
        `python3 scripts/qa/board_qa.py sweep --out DIR`);
      - `tests/qa/test_board_pages.py`: Settings, Models, Plugins, Triage,
        Squads pages, transcripts, git links, accessibility (harness
        `scripts/qa/board_pages_qa.py`; screenshots:
        `python3 scripts/qa/board_pages_qa.py --out DIR`);
      - since Sprint 10, `tests/qa/test_cli_sprint10.py` (CLI and API of
        the Sprint 10 backend tasks, the serial test plan, dropped
        connections), `tests/qa/test_board_s10.py` (real drag and drop,
        Sprint combobox, Inbox, scroll to the bottom, header icons;
        screenshots `python3 scripts/qa/s10_core_shots.py DIR`) and
        `tests/qa/test_board_pages_s10.py` (Settings > Board, QA switch,
        prefs in two browser profiles, plain-log transcripts, idle
        auto-refresh); probes `scripts/qa/s10_probe_drag.py`,
        `s10_probe_misc.py`, `s10_refresh_debug.py`;
      - since Sprint 11, `tests/qa/test_cli_sprint11.py` (requests waiting
        on the PM, flaky tests in `pm merge`, docs/paths checks, logo from
        tokens, feed noise and Inbox wording in Node, the merge-lock test
        10x), `tests/qa/test_board_s11.py` (card peek with a held key,
        closed-sprint leftovers, long names, touch header counts, phone
        re-test; `python3 scripts/qa/board_qa.py sweep --s11 --out DIR`;
        probe `scripts/qa/s11_core_probe.py`),
        `tests/qa/test_board_pages_s11.py` (Settings button order, header
        words, Requests panel, auto-refresh in every modal, 11 pages x 6;
        probe `scripts/qa/s11_pages_probe.py`) and
        `tests/qa/test_security_s11.py` (secret masking, see **Secrets**
        below);
      - since Sprint 12, `tests/qa/test_cli_sprint12.py` (milestones CLI
        and API, Insights API vs `pm stats`, sprint updates, plugin
        reserved keys and pages, requests past 50, `pm serve --ensure/
        --status/--stop` and the token from the CLI side),
        `tests/qa/test_board_s12.py` (Insights, tablet header 641-1023 px,
        tablet leftovers, pinned peek, core sweep with console and 403
        checks; `scripts/qa/s12_core_sweep.py`, the product's peek Chrome
        suite via `scripts/qa/s12_core_peek_suite.py`),
        `tests/qa/test_board_pages_s12.py` (Settings > Milestones, the
        strip's milestone line and pickers, sprint updates popover, plugin
        pages, Settings writes with the token and a restart, 13 pages x 6;
        `known_bug(slug)` markers) and `tests/qa/test_security_s12.py` (write
        token attacks, the new masking rules, identifier refusal;
        `scripts/qa/s12_security_strict.py` runs its expected failures as
        plain tests);
      - since Sprint 13, `tests/qa/test_cli_sprint13.py` (re-tests of
        cli-fixes-s12, `pm request list` at 0-120 requests and `--limit`,
        `pm request close` in every state, duplicate counts in every
        counter), `tests/qa/test_board_s13.py` (re-tests of board-fixes-s12,
        the phone board after every page, the grouped Sprint pickers with 6
        milestones and 40 sprints, duplicate counts on the page; helpers
        `scripts/qa/s13_board_lib.py`) and `tests/qa/test_security_s13.py`
        (the wider assignment and URL rules, invisible and control
        characters, provider formats, identifiers, over-masking on repo
        text; `scripts/qa/s13_security_lib.py`,
        `scripts/qa/s13_security_strict.py`);
      - since Sprint 14, the four modules of the Sprint 14 section below
        (`test_cli_sprint14.py`, `test_board_s14.py`, `test_hosts_s14.py`,
        `test_security_s14.py`) and `test_board_scroll_bottom.py`;
      - since Sprint 15, the six modules of the Sprint 15 section below
        (`test_board_themes_s15.py`, `test_kb_s16.py`,
        `test_board_kb_s16.py`, `test_standalone_s15.py`, `test_cli_s15.py`,
        `test_security_s15.py`); `scripts/qa/s15_strict.py` checks every
        expected failure of the last two still fails on its assertion;
      - **write token** (since mask-gaps-s11-b, merged 2e6bb7b): every board
        API write (any method but GET under `/api/`, plugin routes too) needs
        the page's token in `X-PM-Token`, else 403 with
        `X-PM-Token-Refused`. QA helpers must send it: `board_qa.Board.api()`
        and `board_pages_qa.Harness.api()` use the in-process server's
        `srv.write_token`; `test_cli_sprint9.ServerMixin.http()` and
        `s11_secrets_lib.World.api()` read `<meta name="pm-write-token">`
        from their own `pm serve` (afresh per write, so a restart's new token
        is used); `token=False` sends a write without it. Any new helper that
        writes must do the same. A restart with a page open makes the page's
        next write 403 once, then `api.js` retries with the new token: a
        browser log of that 403 is by design;
      - run modules one after another with
        `python3 scripts/qa/run_modules.py OUTDIR MODULE...` (one log per
        module and a summary line each; since Sprint 13 its `failures=` no
        longer counts expected failures);
      - helpers: `scripts/qa/s9_sprint_tasks.py "Sprint N"` (delivered
        tasks of a sprint, one per line, so no task is missed),
        `scripts/qa/s9_cli_defs.py SLUG...` (done definitions),
        `scripts/qa/s9_bugs.py` (QA bug tasks and triage items),
        `scripts/qa/s9_probe.py` (ad-hoc CLI probes in a temp world).
      The browser modules skip without Chrome. An `expectedFailure` names
      an open bug: when it turns into an "unexpected success" the bug is
      fixed; remove the marker and say so in the report.
- [ ] **Secrets:** run `tests/qa/test_security_s11.py` (`python3 -m
      unittest discover -s tests/qa -t . -p test_security_s11.py`) or the
      probe `python3 scripts/qa/s11_secrets_lib.py --md` (the leak table)
      and `python3 scripts/qa/s11_secrets_browser.py DIR` (Chrome), and
      `tests/qa/test_security_s12.py` (the write token on every write route,
      the masking matrix `python3 scripts/qa/s12_security_lib.py
      text|transcript`, identifier refusal) and `tests/qa/test_security_s13.py`
      (`python3 scripts/qa/s13_security_lib.py text|transcript|ident|samples`).
      For any
      new agent-writable path the sprint added (a field, a route, a log),
      plant fake keys (built at run time from fragments with
      `s11_secrets_lib.make`; never write a full key literal in any file or
      task) through it as an agent (`PM_AGENT` set) and search every
      location: the board DOM in Chrome (text, attribute values, tooltips,
      inputs, AX tree), every API response, CLI output with and without
      `--json`, `pm log` / events, the server log, transcript archives and
      the raw DB bytes (`pm.db`, `-wal`, `-shm`). Check the user's own text
      is stored as typed with a warning, ordinary text is not over-masked,
      and `pm doctor secrets` (and `--fix`) finds old rows without printing
      them. Each leak is a `qa` + `bug` + `security` task.
- [ ] **Bugs:** each one its own supervisor-level task, labels `qa` and
      `bug`: steps to reproduce, expected and actual, and a screenshot path
      (keep screenshots under `docs/qa/shots/<sprint-slug>/`); `P0` if it
      breaks a done definition.
- [ ] **Report:** `docs/qa/<sprint-slug>.md` with a pass/fail table (one
      row per delivered task, one per board surface and width, one for the
      CLI, one for accessibility) and the bug list.
- [ ] **Regression tests:** add tests under `tests/qa/` for what you
      verified, so the next sprint re-runs them.
- [ ] QA never fixes product code: anything outside `tests/qa/`,
      `docs/qa/` and `scripts/qa/` is a bug task, not a commit.

## 8. Since Sprint 14

- [ ] **Simple view matrix** (`tests/qa/test_board_s14.py`, helpers
      `scripts/qa/s14_board_lib.py`): Simple view on and off at 390, 768,
      1024, 1440 and 1920 px in both themes; every entry point (button,
      M, command menu, Settings > Board); every Display option set before
      and changed during; saved views and filters; the example plugin
      `hello` and the QA plugin `qa-panels` on and off; reload (no flash);
      turning it off gives the board back "exactly as it was"
      (`full_sig()`); Tab never reaches a hidden control. The server runs
      on port 8937: never run the module twice at once.
- [ ] **Planner mode with the fake assistant** (`tests/qa/test_cli_sprint14.py`,
      `scripts/qa/s14_cli_lib.py`, `scripts/qa/s14_fake_goal.py`):
      `tests/fake_assistant.py` as `claude` on a temp DB, `pm request add`
      with a `[goal]`, the PM's SKILL.md steps (ack, `pm sprint add`, tasks,
      reply, `pm request close --status planned --sprint`), then `pm status
      --json` (`requests_waiting_on_pm`, `goals_to_plan`), `pm request show
      --json` (`plan`), the board's request card and Inbox; malformed goal
      results from the QA fake; Undo before and after a plan; `pm sprint
      delete` (CLI and API).
- [ ] **install.sh per flag against a temp HOME** (`tests/qa/test_hosts_s14.py`,
      `scripts/qa/s14_hosts_lib.py` `InstallBox`): no flag, each of
      `--claude`, `--codex`, `--antigravity`, every combination, re-runs,
      `--help`, unknown options, existing folders (backups), dangling
      links; only with `HOME` a temp folder and a system `PATH`, the real
      home's install folders compared before and after. Never run it with
      the real HOME, or with `HOME` empty (triage #65).
- [ ] **Host markers in masking and plugin trust** (`test_hosts_s14.py`):
      `PM_AGENT`, `CLAUDECODE`, `ANTIGRAVITY_AGENT`, `CODEX_THREAD_ID`, each
      as a real value, `1`, `0`, blank, `false`, empty and unset, alone and
      combined: masking of `pm task add --detail` at a terminal, `pm plugin
      add/enable` and `pm hooks add` refused, host variables dropped from
      child processes. A new host marker needs a row here.
- [ ] **Security** (`tests/qa/test_security_s14.py`): usage errors of
      every parser never echo a value; new variants of the last sprint's
      masking bugs; generated passwords in 9 forms; any new transcript
      format (Antigravity `transcript.jsonl`) planted and searched
      everywhere. The masker's documented exemptions (a value starting
      with `/`, `.` or `~`; a dotted name) are limits by PM decision: skip
      and count them, don't file them.

## 9. Since Sprint 15

- [ ] **Themes** (`tests/qa/test_board_themes_s15.py`, helpers
      `scripts/qa/s15_board_lib.py`; `python3 scripts/qa/s15_board_lib.py
      tests`): every theme in the **pinned** modes (Light on an OS in dark,
      Dark on an OS in light) and System on both, not only System (the
      product's `scripts/theme_audit.py` emulates the OS only), at 390,
      1024 and 1440 on the board and Settings > Board; what a theme should
      look like comes from its file, never from the page; measure after
      the colour transitions end (`document.getAnimations()`), or a switch
      reads a mix of two themes; first paint on reload per theme and mode;
      `python3 scripts/qa/s15_board_lib.py contrast`; check **sprint
      health** colours with the other status groups (lanes, P0/P1/P2,
      danger); the gallery's Esc with focus outside the gallery; the Mode
      vs Theme wording in the UI, READMEs and docs. A new theme file needs
      no new test, but re-run the module.
- [ ] **Chrome with a temp HOME:** on macOS start QA's Chrome with
      `--use-mock-keychain --password-store=basic` (else it hangs on its
      first navigation). The product's `board_shots.Chrome` has no such
      flag yet (triage #82): running `scripts/theme_audit.py` then needs
      the real HOME, a recorded deviation; keep PM_HOME, PM_DB temp and
      `PM_SECRETS=file`. Screenshots go to a temp dir unless
      `QA_SHOTS_DIR` is set (both Sprint 15 browser modules).
- [ ] **Knowledge base** (`tests/qa/test_kb_s16.py`,
      `tests/qa/test_board_kb_s16.py`, helpers `scripts/qa/s16_kb_lib.py`):
      every `pm kb` command with and without `--json` and its error paths;
      an agent marker of every host (`plugin_trust.AGENT_ENVS`, never a
      private list) can't remove, restore, purge, write as "you" or turn
      the knowledge base off; a brief that pm injects (worker launch, the
      QA task at sprint close, a squad lead, the request assistant) keeps
      every piece of agent text, **titles included**, inside its fence,
      and its tail is pm's own lines; planted keys masked in every field;
      the Knowledge page at three widths and both themes, injection
      rendered as text, keyboard (G then K), the CLI and the board
      labelling outcomes the same way; spike pages at merge.
- [ ] **Home migration** (`tests/qa/test_standalone_s15.py`, helpers
      `scripts/qa/s15_standalone_lib.py`, `s15_migrate_kill.py`): `pm home
      status`, `migrate --dry-run`, refusals, a real migration, SIGKILL
      after every step and inside every atomic write, writers racing it,
      two migrations at once, `--rollback` (also after writes that log no
      event), every other command refusing mid-migration, a foreground and
      a detached `pm serve`. Only in the box's temp root (`guard`); never
      `~/.servicepm` or `~/.claude/pm`, and `PM_SECRETS=file` even when
      `pm home` needs PM_DB unset.
- [ ] **install.sh with stubs** (`test_standalone_s15.py`
      `InstallFlags`): stub `mkdir`/`ln`/`mv`/`rm` first in PATH that refuse
      any path outside the temp root; every flag set, bad, relative and
      symlinked HOMEs, `--uninstall`; the real home's install folders only
      `lstat`-ed, before and after.
- [ ] **PM role** (`test_standalone_s15.py`): `pm pm claim/release/set`
      by the user, the PM, another session of each host, a sub-agent
      (`PM_PARENT_SESSION`), a lead and a worker; claim races; preferred
      host and the idle window (back-date `last_seen` in the temp DB);
      every PM-only command (`pm_gate.PM_ONLY`) refused for others;
      `PM_HOSTS` and other gate switches on the default home; `hosts.*` and
      `launch.*` prefs as an agent.
- [ ] **Model routing** (`test_standalone_s15.py`): task model and size,
      rules (order, first match, every condition kind, update, remove,
      bad rules), skipped models warned, `pm route` per host, rule writes
      gated, `pm run start` and `pm worker launch --dry-run` use the routed
      model. Board parts (host alias form, bulk model buttons) still need
      a browser check.
- [ ] **Races** (`tests/qa/test_cli_s15.py`, `scripts/qa/s15_cli_lib.py`):
      for any read-then-write path a sprint adds, race 6+ `bin/pm`
      processes under `s15_cli_lib.CpuLoad` (bounded, killed) with the QA
      fake runner; exactly one winner, losers exit 2, the event log grows
      only by the winner's events, no claim left.
- [ ] **CLI index and lazy parser** (`test_cli_s15.py`): `-h` of every
      command and subcommand, usage errors for every option kind, edge
      command lines and a plugin's own parser hooks identical with the lazy
      parser and a full build; `cli_index.build()` equals
      the index pm uses (`cli_index.load()`, a cache in
      `pmtool/__pycache__/` rebuilt when a module changes). A new command or plugin needs no new test,
      but re-run the module. Usage errors keep ordinary values and mask
      generated ones (`UsageMaskByPosition`).
- [ ] **Masking convergence pass** (`tests/qa/test_security_s15.py`;
      `python3 scripts/qa/s15_strict.py`): re-run the adversarial generator
      larger each time, with values that don't force a digit and several
      lengths (12-32), and new forms (secret names, block and next-line
      values, URL ends); count kept values **by cause**, not only
      pass/fail, and give a converged / not converged verdict with the
      kept rate next to the last sprint's.

## 10. Since Sprint 18

- [ ] **Safe envs, the current homes:** the real data home is `~/.skillpm`
      since skillpm-home (`2ed3399`); every QA guard refuses `~/.skillpm`,
      `~/.servicepm` and `~/.claude/pm` (and their `pm.db`), and never lists
      or reads them. Every QA env that can close a sprint sets
      `PM_INSIGHTS_AUTO=0` (`pm sprint close` starts the Insights analyst, a
      `claude` run, since `insights-analyst-run`); `tests/__init__.py` does
      it for product tests, a QA helper that builds its own env must too.
- [ ] **Browser modules headless:** `python3 scripts/qa/run_modules.py
      --browser OUTDIR MODULE...` sets `PM_BROWSER_TESTS=1` (no env prefix
      needed); `python3 scripts/qa/s18_board_lib.py tests -k CLASS` runs one
      class of `test_board_s18.py`. Run Chrome modules one at a time.
- [ ] **Roadmap end to end** (`tests/qa/test_roadmap_s18.py`,
      `scripts/qa/s18_roadmap_lib.py`): vision, the product owner run with
      the repo's `tests/fake_owner.py` as `claude` (never a real one; put
      this checkout's `bin/pm` first in `PATH` for it), follow-up messages
      resuming the same session, review (add, edit, move, remove and Undo,
      approve, Approve all on the board API with the page token), double
      start, a failed run and its retry.
- [ ] **Owner run and rights:** every caller (you, the PM, another host
      session, a sub-agent, `--force-pm`, a lead, a worker, the request
      assistant, the owner run) against every roadmap write; the owner only
      says, asks, adds and updates proposed goals; `PM_ROADMAP` (and
      `PM_INSIGHTS`) only narrow, never widen, on any caller; refusals exit
      2 and change nothing.
- [ ] **Hand-off to the PM:** only approved goals in `roadmap_to_plan` and
      `needs_pm`; `pm roadmap planned` and `task add --roadmap` refused for
      proposed, removed, unplanned and wrong-sprint goals; `pm roadmap ack`
      all or none; the re-wake rules (re-approve, the user editing a goal,
      the 2-hour rule by back-dating the ack event in the temp DB, a sprint
      delete sends the goal back to approved).
- [ ] **Request wait** (`tests/qa/test_nudges_s18.py`): `pm request wait`
      woken by a board request, a CLI request, an approved or edited goal,
      a lead's message and question, each with its latency, stopped once
      acknowledged and never looping; `needs_pm` at the head of the PM's
      commands; the board's wait lines read as sentences
      (`test_board_s18.SurfaceDetails.test_wait_lines_read_as_sentences`).
- [ ] **Squad messages** (`test_nudges_s18.py`, `scripts/qa/s18_nudges_lib.py`):
      judge from the reader's side (the lead's prompt and command output,
      the PM's wait, the thread): a running lead gets each new message
      fenced at the head of its next command, once, also with parallel
      commands and a reader gone mid-read; a stopped lead is woken with the
      message in its resume prompt; every failed wake is said once in the
      thread (missing or crashing `claude`, caps, a lost session, the
      folder gone, startup death); who may say, ask, answer, read and wake;
      injection stays inside fences. The scripted fake lead only, never a
      real `claude`.
- [ ] **Real-db guard** (`tests/qa/test_guard_server_s18.py`,
      `scripts/qa/s18_guard_lib.py`): against a **fake** real home only
      (`~/.skillpm` with its `app` link, and a pre-rename `~/.servicepm`):
      every non-installed tree x every way of running pm refuses, every leaf
      command from a copy, `PM_DB`/`PM_HOME`/`HOME` spelled other ways and
      subfolders of the home, parse time opens nothing, a newer schema is
      left byte for byte, the installed path still works; also the files
      that are not the database (`serve.json`, `serve-running/`,
      `plugins/status.json`). Snapshot the fake home before and after.
- [ ] **Self-restarting board** (same module, `ServeBox`): a temp clone
      with its own `pm serve --ensure` on a free port: the hand-over keeps
      port and token, no restart mid-merge, a broken new build keeps the
      old server, rolled-back merges, merges in a row, requests and writes
      in flight drained, one serve record at the end.
- [ ] **Design pass rules** (`tests/qa/test_board_s18.py`,
      `scripts/qa/s18_board_lib.py`): every surface at 390, 1024 and 1440,
      light and dark, in at least six themes (Gruvbox and Gloaming among
      them): no horizontal overflow, no ellipsis that cuts a word (CSS
      `text-overflow`, `line-clamp`, and script ellipses against their full
      text), no " · " in page text, no CSS capitals, one page head rule,
      the sprint band pinned while the lanes scroll; keyboard reach and a
      visible ring by real Tab presses; Chrome's AX names, none lost
      against the board before the change; the header sweep (every view x
      24 widths with each boundary x mouse and touch x a worst-case and a
      `solo` project): one row from 641 px, the last view link gives way
      first and the current page's link never; the docs against the board
      (`DocsVsBoard.DOC_STRINGS`, one row per quoted string the board no
      longer shows).
- [ ] **Insights findings and the rebuilt Insights page:** `pm insights`
      findings (one sentence each with tasks and an action, windows sprint
      / N / all, the API agrees with the CLI, follow-ups by `pm task add
      --insight`, an empty project, no secrets: `test_roadmap_s18`
      `TestInsights`, the Insights plants of `test_security_s18`); the page
      itself (`.ins-findings`, the window control, pref `board.insights`;
      its capability probe of the reaction route answers 405, not a page
      error) in the board suites; the product's own
      `tests/test_insights_page.py` Chrome states with `PM_BROWSER_TESTS=1`.
- [ ] **Masking, every round** (`tests/qa/test_security_s18.py`,
      `scripts/qa/s18_security_lib.py`): re-run the module and the
      generator with **fresh seed prefixes** (`python3
      scripts/qa/s18_report_probe.py round8 SEED...`): a fix tuned on one
      seed passes that seed's tests, only new seeds say whether the cause
      is closed. Report kept values by cause and alphabet next to the last
      round's rate. Plant on every new writer with the role that writes it
      (`PM_MARK`, `lead_mark`, `owner_mark`).
- [ ] **New modules since Sprint 18:** `test_nudges_s18.py`,
      `test_guard_server_s18.py`, `test_roadmap_s18.py`,
      `test_security_s18.py`, `test_board_s18.py` (their helpers and
      probes are listed in tests/qa/README.md).

## 11. Since Sprint 19

- [ ] **Every helper process through `proc_guard`**
      (`scripts/qa/proc_guard.py`, since `qa-test-under-load-leaves-cpu-burners`):
      a server, Chrome, a fake lead or any child a QA test starts goes
      through `proc_guard.popen` or `proc_guard.watch`, so a test killed
      before its cleanup leaves nothing running; CPU load only with
      `proc_guard.Burners` (2 to 4, a deadline, a parent check), never one
      burner per CPU and never `cpu_count(`. `tests/qa/test_no_orphans_s20.py`
      checks both. At the end of a run, list processes
      (`proc_guard.process_list()`) and confirm none of yours is left.
- [ ] **Masking is frozen** (the user, 2026-11-30;
      conv-masking-is-frozen): no masking re-test, plant, generator round
      or new masking bug. The contract test runs in every merge; QA runs
      only that. Masking rows in a report say "not tested (frozen)".
- [ ] **Targeted runs under load:** when the machine's load average is
      high or a cost cap is set, run only the new module and the classes a
      change touches, one at a time, one headless Chrome
      (`python3 scripts/qa/run_modules.py --browser -k CLASS OUTDIR
      MODULE`); never a full suite. The report says which suites were not
      run and why, and checklist sections not run read "not run this pass
      (targeted run)".
- [ ] **`PM_INSIGHTS_AUTO=0` in every env QA builds** (also those that
      never close a sprint), with temp `HOME`, `PM_DB`, `PM_HOME` and
      `PM_SECRETS=file`; never `~/.skillpm`, `~/.servicepm`,
      `~/.claude/pm`, the live board on 8765, the Keychain or a real
      `claude`.
- [ ] **The kb `setup` page in new projects:** a new project's knowledge
      base is not empty; it holds pm's own `setup` page (0 attempts). A
      test that wants "an empty base" means that page only
      (`test_cli_s19.KbBriefOnAnEmptyBase`), and a count of entries or a
      brief's text must allow for it.
- [ ] **Network login gate** (`tests/qa/test_security_s19.py`): only
      `pm serve --lan 127.0.0.1` with `PM_LAN_LOOPBACK_TEST=1` on free
      ports; never bind a real LAN address.
- [ ] **`pm update` and `scripts/release.py`** (`tests/qa/test_home_s19.py`,
      `test_security_s19.py`): only against temp clones whose origin is a
      temp bare repository, `v70.x` tags; release only with `--dry-run` or
      `--suggest`.
- [ ] **New modules since Sprint 19:** `test_cli_s19.py`,
      `test_home_s19.py`, `test_security_s19.py`, `test_board_s19.py`,
      `test_no_orphans_s20.py` (helpers `s19_cli_lib.py`,
      `s19_home_lib.py`, `s19_rollback_hold.py`, `s19_security_lib.py`,
      `s19_board_lib.py`, `proc_guard.py`; see tests/qa/README.md).
