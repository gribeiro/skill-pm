## board-server.notes

45 - **What a logged-in device can do** ([`docs/lan.md`](docs/lan.md), `pmtool/lan_rules.py`): it acts as you, so it can start, resume and stop agents (squad leads, the roadmap's product owner, the PM assistant, the Insights analyst), which spend money and run commands on this computer. One rule, `lan_rules.may_start_agents()`, is used by every route that starts or stops one, and by every read that settles a run that ended and may start its agent again (`@lan_rules.settles`, `pmtool/settle_starts.py`: a request, the roadmap, an Insights question, Needs you; tests/test_lan_rules_reach.py walks the call graph from each route); a network client that has not logged in gets 401. Model keys, plugins, the preferred host, QA on or off, the QA budget and updates stay on this computer (`lan_rules.LOOPBACK_ONLY`, 403 to a device). Each agent a device starts or stops logs a `lan_action` event (`{action, squad?, what, source: network-device, device: {addr, browser, since}}`, never the passcode or the cookie): in the Activity feed, the Inbox ("Done from a device on your network") and `pm lan status`.

## inbox.notes

15 - **Done from a device on your network** (key `network`, Results): one item for the agents a device logged in over the network started or stopped (`lan_action` events), its newest first; never waiting on you.
