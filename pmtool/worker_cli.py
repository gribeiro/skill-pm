"""``pm worker launch|ps|logs|stop|wait``: the CLI side of
:mod:`pmtool.worker_runtime` (registered through ``cli.PLUGINS``;
``wait`` is :mod:`pmtool.worker_wait`)."""

from pmtool import cli
from pmtool import worker_runtime as wr


def register(sub):
    p = cli.add_command(sub, "worker", None,
                        "run task workers on models the host's sub-agent "
                        "tool can't run")
    wsub = p.add_subparsers(dest="worker_cmd", metavar="COMMAND",
                            required=True)

    l = cli.add_command(wsub, "launch", wr.cmd_launch,
                        "start a headless worker on a task in its worktree")
    l.add_argument("slug")
    l.add_argument("--model", help="registered model (default: the "
                                   "task's routed model, see pm route SLUG)")
    l.add_argument("--runner", choices=[k for k in wr.KINDS if k != "agent"],
                   help="override the model's runner kind")
    l.add_argument("--brief", metavar="FILE",
                   help="the worker's brief (default: read stdin)")
    l.add_argument("--max-turns", dest="max_turns", type=int, metavar="N",
                   help="turn cap where the runner has one (default %d)"
                        % wr.DEFAULT_MAX_TURNS)
    l.add_argument("--max-minutes", dest="max_minutes", type=int,
                   metavar="N",
                   help="time limit in minutes, 1 to 1440, any runner "
                        "(default: the model's options.max_minutes, else "
                        "90): then the worker and everything it started "
                        "are stopped and the run fails (time_limit)")
    l.add_argument("--note", help="run note (default: pm worker launch "
                                  "(RUNNER))")
    l.add_argument("--force", action="store_true",
                   help="abandon the task's unfinished run first")
    l.add_argument("--dry-run", dest="dry_run", action="store_true",
                   help="print argv, cwd and env var names, and exit")

    cli.add_command(wsub, "ps", wr.cmd_ps,
                    "workers: status, pid, exit code, stop reason")

    s = cli.add_command(wsub, "stop", wr.cmd_stop,
                        "stop a worker (SIGINT, SIGTERM, then SIGKILL to "
                        "its process group)")
    s.add_argument("slug")

    g = cli.add_command(wsub, "logs", wr.cmd_logs,
                        "a worker's transcript (summary for claude and "
                        "codex, raw tail otherwise)")
    g.add_argument("slug")
    g.add_argument("--lines", type=int, default=40, metavar="N")
    g.add_argument("--raw", action="store_true", help="raw lines")

    from pmtool import worker_wait
    worker_wait.add_parser(wsub)
