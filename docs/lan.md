# Reaching the board from another device: `pm serve --lan`

Task `serve-lan-with-passcode`. The board was loopback-only with no login.
This note is the design of the one way to open it to the local network
(a phone, another computer at home), what it protects and what it does not.

## What a logged-in device can do

A device that knows the passcode acts as you. It can start, resume and
stop agents: a squad's lead, the roadmap's product owner, the PM assistant
and the Insights analyst. Agents spend money and run commands on this
computer, and the connection is plain HTTP on the network (below). It can
also answer the PM's questions, approve goals, and edit, move and delete
tasks.

It cannot set or remove model keys, turn plugins on or off (or use a
plugin's own writes), change the preferred PM host, turn QA on or off,
change the QA budget, or check for and install updates: those stay on
this computer. Nor can it add or change a model that runs the codex
program or a command (an OpenAI or OpenAI-compatible model with no runner
set runs the codex program), test a Codex model, or find and register
Codex's models (`LOOPBACK_ONLY_WHEN` and `LOOPBACK_ONLY`): such a worker
has your full file and network access.

One rule decides it, in one place: `pmtool/lan_rules.py`.
`may_start_agents()` is used by every route that starts or stops an agent
(squad start, resume, stop and archive, a message or an answer that wakes
a stopped lead, the roadmap's product owner run, the PM assistant, the
Insights analyst); a network client that has not logged in gets nothing.
So is every read that settles a run that ended, which can start its agent
again: a request (the assistant is reminded to record its outcome), the
roadmap (the product owner goes on with your queued message), an Insights
question (asked again in a new session) and Needs you
(`pmtool/settle_starts.py`). `LOOPBACK_ONLY` lists what stays on this
computer. Each agent a device
starts or stops logs a `lan_action` event naming the device (its address,
browser and login time; never the passcode or the cookie). You see them
in the Activity feed, in the Inbox ("Done from a device on your network")
and in `pm lan status`.

## What you run

```sh
pm lan passcode                 # set one (hidden prompt, asked twice)
pm lan passcode --generate      # or let pm make one; printed once
pm serve --ensure --lan         # the board, now also on this Mac's network address
pm serve --status               # says "reachable from your network at http://192.168.1.20:8765/"
pm lan off                      # close the network listener, keep the board on this Mac
```

`pm serve --lan` (foreground) does the same in a terminal. `--lan ADDR`
picks the address (default: the address of the interface that has the
default route); `--lan-port N` its port (default: the board's port);
`--lan-name NAME` (repeatable) adds a name the devices may use, such as
`mymac.local`.

## Decisions

1. **The default does not change.** Without `--lan`, `pm serve` binds a
   loopback address only and has no login, exactly as before; the network
   code is not even imported.
2. **Two listeners, one process.** `--lan` keeps the loopback listener as it
   is and adds a second listener on the network address. Each has its own
   Host/Origin allow-list and its own page token. Browsers on this Mac keep
   using `http://127.0.0.1:PORT/` with no login (the loopback rule below).
3. **No passcode, no network.** `--lan` refuses to start until `pm lan
   passcode` has stored one. The passcode is read from a hidden prompt
   (twice) or one line of stdin (`--stdin`), never from the command line;
   `--generate` makes 16 random characters (about 79 bits) and prints them
   once. Only a salted scrypt hash is stored (`hashlib.scrypt`, n=2^14, r=8,
   p=1, 16-byte salt; PBKDF2-SHA256 with 600 000 rounds where the Python
   build has no scrypt), in `<pm home>/lan-passcode.json`, mode 0600. The
   passcode is never logged, never in an event, never in the database: it
   does not depend on the secret masker.
4. **Deny by default, in front of routing.** On the network listener every
   request goes through one gate (`pmtool/lan_gate.py`) before the server
   looks at the path: before the Host check passes nothing at all, and
   without a session the only answers are the login page (`GET` of any
   path that is not under `/api/`), the login form's `POST /login`, and a
   401 JSON `{"error": "log in first"}` for everything else (API reads and
   writes, the events poll, static files, `/modules.js`, plugin files and
   pages, any method). The login page is one self-contained HTML page: no
   static file, no project name, no task text. A route added later is
   behind the gate without anyone touching it; the tests enumerate the
   real route table and every static file to prove it.
5. **Sessions.** A right passcode gets a cookie `pm_lan_<port>`: 256 random
   bits, `HttpOnly`, `SameSite=Strict`, `Path=/`, 30 days. The server keeps
   only the SHA-256 of each cookie, with its expiry, in
   `<pm home>/lan-sessions.json` (0600), so a copy of the file opens
   nothing. Sessions end at their expiry, with **Log out this device**
   (Settings > Network), `pm lan logout-all`, a new passcode (every session
   names the passcode it was made with) or `pm lan clear`.
6. **Writes still need the page token.** A logged-in device gets the
   network listener's page token inside the page, like the loopback page;
   every write needs both the cookie and the token, and the Origin check.
7. **Wrong passcodes are slow and limited.** Each wrong try is answered
   after 1 second. Per address: 5 wrong tries in 15 minutes lock that
   address out for 15 minutes. Over all addresses: 30 wrong tries in 15
   minutes stop every network login for 15 minutes (the board on this Mac
   is not affected). At most 2 passcode checks run at once (a third gets
   429). The comparison is `hmac.compare_digest` of the derived keys.
8. **The loopback rule.** A client whose socket peer address is loopback
   needs no login, decided by the socket's address, never a header. In
   practice that is the loopback listener: a client on this Mac that uses
   the network address arrives from that address, not from loopback, and
   logs in like any other device. (Tests bind the network listener on
   127.0.0.1 and set `PM_LAN_LOOPBACK_TEST=1`, which allows that address and
   turns the loopback rule off, so they exercise the gate.)
9. **Host and Origin stay strict.** The network listener accepts `Host`
   `ADDR:PORT` and each `--lan-name NAME:PORT`, nothing else (no wildcard),
   so DNS rebinding and other sites' requests are still refused. The
   address must be a non-global one (private, CGNAT such as Tailscale's
   100.64/10, IPv6 ULA); loopback, `0.0.0.0`, `::`, multicast, IPv6
   link-local and public addresses are refused.
10. **Agents cannot open it.** `pm serve --lan` (also `--ensure --lan`),
    `pm lan passcode` and `pm lan clear` refuse when an agent marker is set
    (`plugin_trust.agent_problem()`, the check `pm plugin add` uses:
    `CLAUDECODE`, `ANTIGRAVITY_AGENT`, `CODEX_THREAD_ID`, `PM_AGENT`).
    Closing it (`pm lan off`, `pm lan logout-all`) is allowed to anyone.
    Opening it from the board is not offered; Settings > Network shows the
    state and the **Stop network access** button.
11. **Restarts.** The detached server's own restart on new code
    (`pmtool/serve_handover.py`) hands the network listener's socket, its
    settings and its page token to the successor with the loopback ones, so
    network access and open pages keep working; sessions are in the file,
    so they survive any restart. The wrong-try counters are in memory and
    start again at zero after a restart. Any other restart (`pm serve
    --stop` then `--ensure`, or `--ensure` replacing a server that cannot
    restart itself) comes back loopback only: run `pm serve --ensure --lan`
    again. That is the safe direction: nothing opens by itself.
12. **Status.** `pm serve --status` adds `lan: {url, address, port, names,
    sessions}` and the line "reachable from your network at URL (passcode
    login, plain HTTP)"; `pm lan status` shows the passcode's date, the
    sessions and the running listener.

## Plain HTTP: what that means

There is no TLS. Anyone on the same network can read the traffic between a
device and the board: the passcode when it is typed at login, the session
cookie, and everything the board shows. With the cookie they act as you
until it ends. This is acceptable on a home network you trust; it is not on
a shared or public one (an office, a café, a hotel). `pm serve --lan` says
so when it starts. A logged-in device acts as you (see "What a logged-in
device can do" above): it can start, resume and stop agents, which spend
money and run commands on this computer. Give the passcode only to people
you would let use your computer.

## Threats

| Threat | Covered by |
| --- | --- |
| A device on the network reads data without the passcode | the gate: login page or 401 for every route kind (tested over the real route table and every static file) |
| Guessing the passcode | scrypt, 1 s per wrong try, per-address and global lockouts, 2 checks at once |
| Timing the comparison | `hmac.compare_digest` of derived keys |
| A copy of pm's home | only a salted slow hash and cookie hashes are stored, mode 0600 |
| DNS rebinding, other websites (CSRF) | strict Host and Origin per listener, `SameSite=Strict`, the page token on writes |
| An agent opening the board to the network | agent markers refuse `--lan`, `pm lan passcode`, `pm lan clear` |
| A stolen cookie | ends at 30 days, `pm lan logout-all`, a new passcode |
| **Not covered:** someone on the network sniffing the login or the cookie | plain HTTP (above) |
| **Not covered:** an agent that removes its markers or edits pm's files | the same limit as plugin trust: these checks stop accidents, not a process set on it |
| **Not covered:** a device you let in doing something | it acts as you, agents included; each agent it starts or stops is a `lan_action` event (Activity feed, Inbox, `pm lan status`) |
