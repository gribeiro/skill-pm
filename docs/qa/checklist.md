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

Never touch the real DB (`~/.servicepm/pm.db`, or the old `~/.claude/pm/pm.db`
not yet migrated) or the user's live board on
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
