## board-server.commands

10 | `pm serve [--port N] [--host HOST] [--open]` | serve the local board and its JSON API in the foreground |

20 | `pm serve --ensure` | start the board detached (or reuse the running one) and print its URL; that server restarts itself when its code changes |

30 | `pm serve --status` | say whether the `--ensure` server is running, whether it is `stale`, and whether it answers (one short check: a hung server is reported as not answering, in about a second) |

40 | `pm serve --stop` | stop the server started by `--ensure` |

## board-server.notes

10 - `--port` defaults to 8765; `0` picks a free one. `--host` accepts only loopback addresses: `127.0.0.1` (default), `localhost` or `::1`. `--open` opens the board in a browser.

20 - `--ensure` reuses the recorded server, else starts one, trying the next 20 ports if `--port` is taken. It restarts a server that runs older code than the checkout (one it can identify as a `pm serve` for the same DB); its output then has `restarted` and `reason`. The server is recorded in `serve.json` in the state directory (`$PM_HOME`, else the database's directory).

30 - The server `--ensure` starts restarts itself (`pmtool/serve_handover.py`): every 5 seconds it compares the code on disk with its own, and when they differ and the checkout is settled it starts a successor on the same listening socket with the same write token, waits until the successor has imported the new code and says it is ready, then stops accepting, finishes its requests and exits. Settled means: no `pm merge` working in the checkout (`pm merge` holds `<git dir>/pm-checkout-busy.lock`, `pmtool/checkout_lock.py`, until the merge is final, tests in the checkout and a rollback included), no git merge, rebase, cherry-pick or revert half done, the index not locked, the same new code on two checks at least 3 seconds apart, and no board write in flight. A successor that fails is killed and the old server keeps serving; it tries again when the code changes. A `pm serve` in a terminal never restarts itself. `serve.json` and the `serve-running/` records follow the successor; at every instant one of them holds a record.
