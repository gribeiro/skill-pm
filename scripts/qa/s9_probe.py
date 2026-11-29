"""Run the worktree's bin/pm against a throwaway DB (never the real one).

Usage: python3 scripts/qa/s9_probe.py DB_PATH CWD [pm args...]
       python3 scripts/qa/s9_probe.py --script DB_PATH CWD FILE
FILE has one pm command per line (shlex-split); lines starting with '#'
are skipped; a line '!git ARGS' runs git in CWD. Prints rc, stdout, stderr.
PM_DB, PM_HOME (next to DB) and PM_SECRETS=file are set for the child;
PM_AGENT and CLAUDECODE are dropped and PM_PLUGIN_TRUST=1 is set.
"""
import os
import shlex
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PM = os.path.join(ROOT, "bin", "pm")
REAL = tuple(os.path.realpath(os.path.expanduser(p)) for p in (
    "~/.skillpm/pm.db", "~/.servicepm/pm.db",
    "~/.claude/pm/pm.db"))  # the real DB: the home since skillpm-home, older homes


def env_for(db):
    if os.path.realpath(db) in REAL:
        sys.exit("refusing to touch the real DB")
    env = {k: v for k, v in os.environ.items()
           if k not in ("CLAUDECODE", "PM_AGENT", "PM_NO_PLUGINS")}
    env.update({"PM_DB": db, "PM_HOME": os.path.dirname(os.path.abspath(db)),
                "PM_SECRETS": "file", "PM_PLUGIN_TRUST": "1",
                "PM_INSIGHTS_AUTO": "0",  # no analyst at sprint close
                # worktrees go under $HOME/projects/.pm-worktrees: keep
                # them in the throwaway dir too
                "HOME": os.path.join(os.path.dirname(os.path.abspath(db)),
                                     "home"),
                "GIT_AUTHOR_NAME": "qa", "GIT_AUTHOR_EMAIL": "qa@example.com",
                "GIT_COMMITTER_NAME": "qa",
                "GIT_COMMITTER_EMAIL": "qa@example.com"})
    return env


def run(db, cwd, argv):
    os.makedirs(cwd, exist_ok=True)
    if argv and argv[0] == "!git":
        cmd = ["git"] + argv[1:]
    else:
        cmd = [sys.executable, PM] + argv
    p = subprocess.run(cmd, cwd=cwd, env=env_for(db), text=True,
                       stdin=subprocess.DEVNULL, capture_output=True,
                       timeout=300)
    print("$ %s\nrc=%d\n%s%s" % (" ".join(argv), p.returncode, p.stdout,
                                  ("STDERR: " + p.stderr) if p.stderr else ""))


def main(argv):
    if argv[0] == "--script":
        db, cwd, path = argv[1:4]
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    run(db, cwd, shlex.split(line))
    else:
        run(argv[0], argv[1], argv[2:])


if __name__ == "__main__":
    main(sys.argv[1:])
