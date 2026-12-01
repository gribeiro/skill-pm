## board-server.commands

15 | `pm serve --lan [ADDR] [--lan-port N] [--lan-name NAME]` | also serve the board on this computer's network address (default: the one with the default route), behind the passcode login; refused without a passcode and for agents; plain HTTP ([`docs/lan.md`](docs/lan.md)) |

25 | `pm serve --ensure --lan [ADDR] ...` | the detached board with the network listener; a running board without it (or with other settings) is restarted; prints the risk on stderr; `--json` adds `lan` |

50 | `pm lan passcode [--generate \| --stdin]` | set the passcode network devices log in with: a hidden prompt (asked twice) or one line of stdin, never the command line; `--generate` makes one and prints it once. Ends every session. Refused for agents |

60 | `pm lan status` | whether a passcode is set, the devices logged in (address, since, until, browser), where a board on this home is reachable from the network, what a device can do and the last agents devices started or stopped |

70 | `pm lan logout-all` | end every device's session |

80 | `pm lan off` | close the running board's network listener (`SIGUSR2`); the board stays on this computer |

90 | `pm lan clear` | remove the passcode and end every session; a board on the network then refuses every login. Refused for agents |

## board-server.notes

40 - **Network access** (`--lan`, [`docs/lan.md`](docs/lan.md)): a second listener on the network address, next to the loopback one, which keeps working with no login. On the network listener every request meets one gate before routing: without a session the only answers are a self-contained login page (any `GET` outside `/api/`), `POST /login`, and 401 `{"error": "log in first: ..."}` for everything else. A right passcode gets a cookie `pm_lan_<port>` (256 random bits, `HttpOnly`, `SameSite=Strict`, 30 days); writes also need that listener's own page token, and Host/Origin must name its address and port (or a `--lan-name`). Wrong tries: 1 s each, 5 per address and 30 overall in 15 minutes, then 15 minutes locked out. Only a salted scrypt hash of the passcode is stored (`<home>/lan-passcode.json`, 0600) and only hashes of the cookies (`<home>/lan-sessions.json`, 0600). It is plain HTTP: anyone on the network can read the passcode at login and the cookie, and a logged-in device acts as you. The self-restart keeps the listener, its token and the sessions; any other restart comes back loopback only. `pm serve --status` adds `lan` and says "reachable from your network at URL".

## json-api.routes

352 | `GET /api/lan` | `{lan, passcode_set, this_device}`: `lan` is null when the board is not reachable from the network, else `{url, address, port, names, sessions}`; `this_device`: `{network, session_expires}` |

354 | `POST /api/lan/stop` | close the network listener (the board stays on this computer): `{stopped, lan: null}` |

356 | `POST /api/lan/logout-all` | end every network session: `{ended}` |

## settings.list

65 - **Network:** whether the board is reachable from your network (`GET /api/lan`): the address, the devices logged in and what plain HTTP means, with **Log out this device** (on a device that logged in), **Log out every device** and **Stop network access**. Opening it is only from a terminal: `pm lan passcode`, then `pm serve --ensure --lan`.

## docs.list

245 - `docs/lan.md`: reaching the board from another device (`pm serve --lan`): the decisions, what a device can reach before it logs in, the loopback rule, plain HTTP and the threats covered and not covered.
