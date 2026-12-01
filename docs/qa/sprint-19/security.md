# QA Sprint 19: security without masking (qa-s19-security)

Task `qa-s19-security`, branch `pm/qa-s19-security` (from `squad/qa` at
`e689300e`), 2026-12-01. New tests: `tests/qa/test_security_s19.py`,
helpers `scripts/qa/s19_security_lib.py` (on top of `s19_cli_lib.py` and
`s19_home_lib.py`).

Masking is frozen by the user (2026-11-30): no masking test, plant or
re-test was done, and no masking finding came up.

Everything ran in temp worlds: a temp `HOME`, `PM_DB`, `PM_HOME`,
`PM_INSIGHTS_AUTO=0` and `PM_SECRETS=file`, with the scripted fake claude
behind `PM_CLAUDE_BIN`. The installs were temp clones whose `origin` is a
local bare repository (release tags `v70.x`). Our own foreground
`pm serve --lan 127.0.0.1 --lan-port N` ran with `PM_LAN_LOOPBACK_TEST=1`,
the product tests' way: the network listener binds loopback and the
loopback rule is off, so the gate is met and nothing is exposed to the
real network. It ran on two random free ports (never 8765), through
`proc_guard.popen` and stopped in cleanup. Agent markers were added to a
child's environment only after `s18_guard_lib.guard` had checked its
paths (`s19_security_lib.agent_pm`). The machine's load average was
about 100, so only this module ran, as one process tree.

## Runs

| Run | Command | Result |
| --- | --- | --- |
| New module | `python3 tests/qa/test_security_s19.py` | 13 tests OK, 1 expected failure (`qa-bug-pm-update-host-agent-outside-project`), 184 s |

## One row per item

| Item | Result | Evidence |
| --- | --- | --- |
| 1a. Gate: API reads and writes without the passcode | pass | `LanGateWithoutPasscode.test_every_api_route_read_and_write`: all 160 routes of the real route table, each sent with and without a forged `X-PM-Token` (320 requests), plus the `/api/events` long poll (3 query forms). Every answer was 401 `log in first` with no project or task data. |
| 1b. Gate: pages, static files, websockets | pass | `test_pages_static_files_and_websocket_upgrade`: 10 page paths (`/`, `/squads`, `/settings`, `/task/x`, `/modules.js`, plugin page and static paths) and all 351 files under `pmtool/static`, by GET and HEAD. Each got the login page (401) and nothing else; HEAD answers had no body. A websocket upgrade on `/api/events` got 401, on `/` the login page. |
| 1c. Gate: methods and path tricks | pass | `test_methods_and_path_tricks`: 17 paths (`/API/`, `//api`, `..`, `%61pi`, `%2F`, absolute-form request line, `;params`, `/login/../api`, `/static/../`) by 6 methods. Every answer was 401; none was 2xx and none carried data. |
| 1d. Gate: Host and forged cookies | pass | `test_host_header_and_forged_cookies`: 5 wrong `Host` values were refused, `/login` included. These cookies got 401: empty, cut, extended, upper-cased, the sha256 hashes stored in `lan-sessions.json`, and the real cookie under the loopback port's name. `X-Forwarded-For`/`Forwarded: 127.0.0.1` also got 401. `lan-sessions.json` and `lan-passcode.json` are mode 0600 and hold neither the passcode nor the cookie. |
| 1e. Login, writes, what stays on this computer | pass | `LanLoginLimitsLogoutRestart`: a wrong passcode got 401 with the error after 1.08 s. A passcode in the query string was not accepted (401). A login POST with a foreign Origin got 403. The right passcode got 303 with `Path=/; Max-Age=2592000; HttpOnly; SameSite=Strict`. A `next` of `//evil`, `http://evil`, `/\evil`, `/login` or `javascript:` sent the client to `/`. Logged in, `PUT /api/prefs` got 403 without the token, 403 with the loopback page's token and 403 with a foreign Origin, and 200 with the network page's token. The 7 loopback-only writes (plugins, auto-update check, model key PUT/DELETE, hosts, qa, a plugin's own write) all got 403. |
| 1f. Wrong-passcode limits | pass | 4 concurrent wrong tries got `[401, 401, 429, 429]`: at most 2 checks run at once. The 5th wrong try since the last success locked the address. The right passcode then got 429 `Too many wrong tries`, `Retry-After: 899`. The live session and the loopback board were unaffected. Not tested: the global limit of 30 tries, which needs more than one client address (127.0.0.2 is not configured on macOS); the product's `test_global_limit...` covers it. |
| 1g. Logout | pass | `GET /logout` got 405. `POST /logout` without the token got 403 and the session stayed live. With the token it got 200 and the cookie then got 401. `pm lan logout-all`, run as an agent (allowed by design), ended every session. A new passcode ended the sessions, and the old passcode then got 401. |
| 1h. A restart keeps sessions | pass | After `pm serve --lan` was stopped and started again on the same ports, the old cookie still got 200 and a request without one got 401. The wrong-try counter starts again at zero after a restart (the right passcode got 303), which docs/lan.md decision 11 documents. |
| 2a. `pm update` as the user, with the backup | pass | `UpdateAsUserAndAgent.test_agents_refused_user_updates_with_backup`: with no markers, `pm update` moved 70.0.0 to 70.1.0 (HEAD = the tag's commit) and wrote one `pm-before-update-70.0.0-to-70.1.0-*.db`. |
| 2b. `pm update` as agents, in a project | pass | The PM role was held by another Claude Code session. In project `demo`, `pm update` was refused with exit 2 (`is for the PM`) for CLAUDECODE, ANTIGRAVITY_AGENT, CODEX_THREAD_ID, CLAUDECODE with a session id, PM_AGENT (lead) and PM_AGENT (worker). The PM_AGENT callers were refused with no `-p` too. The install was unchanged. `pm update --check` stays open to agents (exit 0, state `update`). |
| 2c. `pm update` as a host agent outside any project | **fail** | `test_host_agent_outside_a_project_refused` (expectedFailure): CLAUDECODE=1 running plain `pm update` (no `-p`, from a folder that is no project) got exit 0 and `Updated SkillPM from 70.0.0 to 70.1.0`. `pm_gate._check` returns None when the command has no project, so a non-PM host session moves the install. Filed as `qa-bug-pm-update-host-agent-outside-project` (P1). |
| 2d. `pm update` refusals | pass | `test_refusals_leave_everything`: `pm update` exits 1 with its sentence for a changed tracked file, a missing origin and a local commit the tag lacks. Each refusal left the install unchanged and wrote no backup. The full refusal grid (running work, the lock, an untracked file in the way, an unreachable origin, a half-done merge) is in `test_home_s19.UpdateRefusals` (qa-s19-home). |
| 2e. The daily automatic update switched off | pass | `AutoUpdateSwitch.test_off_means_no_git_on_means_a_check`: with `update.auto=false`, the real scheduler ticked once and again 10 days later, both `off`. `GIT_TRACE` recorded **0** git commands and the install was unchanged. In the control with `update.auto=true`, the first tick scheduled (`not due`) and the due tick checked (`current`), with 47 git trace lines. |
| 3a. `pm plugin add`, `enable` (and `disable`, `remove`) | pass | `AgentRefusals.test_plugin_add_enable_disable_remove`: each of the 4 markers, even with `PM_PLUGIN_TRUST=1`, was refused with exit 2, and nothing was installed or changed. The user (temp DB, `PM_PLUGIN_TRUST=1`) added, enabled and disabled the plugin. The user with no terminal and no override was refused (exit 2). |
| 3b. `pm lan passcode`, `pm lan clear`, `pm serve --lan`, `pm serve --ensure --lan` | pass | `test_lan_passcode_clear_and_serve_lan`: each of the 4 markers was refused with exit 2 (`only you can open the board`) for `passcode --stdin`, `--generate` and `clear`. The passcode file stayed absent, or unchanged once set, and no port was opened. The user set the passcode and cleared it. |
| 3c. `pm update` when not asked | fail (see 2c) | Agents were refused in a project (2b) but not outside one (2c). |
| 3d. Squad type acceptance, and grants | pass | `test_squad_type_accept_and_grant`: each of the 4 markers was refused for `pm squad type accept`, `accept --withdraw`, `pm squad grant api web` and `grant --revoke`. The user accepted, granted and withdrew. |
| 4a. Board squad routes: the token | pass | `SquadRoutes.test_token_double_clicks_and_the_network`: with no token or a wrong token, start, resume and stop all got 403. A network client without a login got 401, even with the loopback page's token. No fake lead started. |
| 4b. Board squad routes: double clicks | pass | 3 concurrent starts got `[202, 409, 409]` and exactly 1 lead started. Another start while it ran got 409. 3 concurrent stops got `[200, 409, 409]` and the lead stopped. 3 concurrent resumes got `[202, 409, 409]`, which made exactly 1 more run. |
| 4c. Board squad routes from a logged-in device | pass | A device without the token got 403. With the network token it got 200 (stop) and logged one `lan_action` event, which holds neither the cookie nor the passcode. |

## Bugs and triage filed

| Slug | Priority | What |
| --- | --- | --- |
| `qa-bug-pm-update-host-agent-outside-project` | P1 | A non-PM host agent (CLAUDECODE, ANTIGRAVITY_AGENT, CODEX_THREAD_ID) moves the install with plain `pm update` run outside any project. It is P1, not P0: `pm update` is PM-only (the PM may run it when asked) rather than user-only, and the agent must work outside a project. |

No masking-frozen triage item was needed.

## Knowledge base

- `pm-update-moves-install-to-release-tag` attempt 1 (auto-update-daily,
  claimed): confirmed worked by qa, with its scope. The switch off means
  no git, on means a daily check, and the user's update keeps a backup.
  An automatic apply on a real install, the Settings line and backup
  pruning were not observed.
- The network login entries (`conv-agent-routes-carry-the-lan-rule`,
  `form-post-origin-null-under-no-referrer`,
  `conv-handover-stops-every-listener`) have no claimed outcome to
  confirm.

## Limits of this pass

- Every test ran over plain HTTP on 127.0.0.1 with the test switch. No
  real LAN address was bound and no browser was used; the product's
  browser test covers the phone-width login.
- An agent that blanks its markers (`CLAUDECODE=`) is not an agent to pm.
  docs/lan.md documents this as not covered.
