## json-api.routes

86 | `GET /api/projects/<name>/test-timeout` | the test time limit: `{seconds, set, default}` (`set`: false while the default, 900, applies) |

87 | `PUT /api/projects/<name>/test-timeout` | `{seconds: N\|null}`: `pm project set --test-timeout` from the board (Settings); `null` (or `""`) goes back to the default; returns the `GET` payload. 400 with `field: "seconds"` for a value that is not a whole number from 1 to 86400 |
