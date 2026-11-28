- PM role: `PM_HOSTS=0` no longer turns the PM-only gate off on pm's real
  database (hosts are always on there; pm says the variable is ignored); it
  still means off for a test or temp database (`pmtool/hosts.py`).
- PM role: a sub-agent (`PM_PARENT_SESSION`), a squad lead, a `pm worker`
  run and the request assistant can't release the PM's role with
  `pm pm release --force`; another host session still can, on the user's
  word.
- PM role: `pm pm claim` no longer prints a demotion notice before the claim
  it wins; after a release the notice says the role was released and nobody
  holds it, instead of "nobody took the role ... act as a worker".
- PM role: a session that isn't the PM (and isn't the user) gets other
  sessions' ids cut to 8 characters and no pid from `pm pm status`,
  `pm status`, `pm orient`, `pm host list` and a refused `pm pm claim`
  (`ids: "short"`); docs/hosts.md keeps the env-only identity as an open
  limit.
- `pm worker launch --help`: `--model` defaults to the task's routed model,
  not the project's worker_model.
