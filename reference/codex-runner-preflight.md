## models-and-api-keys.notes

16 - `pm model test NAME` for a model with runner `codex` (as the `codex` preset sets) starts no session: `codex: <path> (<first line of codex --version>)` and `login: logged in | not logged in` (`codex login status`; `not checked` with a stored key), exit 1 when the program is missing or not logged in.

17 - `options.max_minutes` (1 to 1440, default 90): the time limit of each `pm worker launch` run on the model, any runner; `--max-minutes N` overrides it for one run. At the limit the worker and what it started are stopped and the run fails (`time_limit`).
