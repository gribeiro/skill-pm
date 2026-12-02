## json-api.routes

80.5 | `GET /api/projects/<name>/qa-budget` | the QA cap: `{usd}` (`null`: no cap) |

80.6 | `PUT /api/projects/<name>/qa-budget` | `{usd: N\|null}`: `pm project set --qa-budget` from the board (Settings > Project > QA budget; loopback clients only, the user's write); `null` (or `""`) clears it; returns the `GET` payload. 400 with `field: "usd"` for anything but an amount above 0 |
