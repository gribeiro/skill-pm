"""QA Sprint 15 (qa-s15-standalone): one-off probes behind the report's
findings (``python3 scripts/qa/s15_standalone_probe.py NAME``). Every run
uses a fresh s15_standalone_lib.Box (temp HOME, PM_SECRETS=file)."""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import s15_standalone_lib as lib  # noqa: E402

P = lib.PROJECT


def show(label, r):
    code, out, err = r
    print("== %s -> %s\n%s%s" % (label, code, out[-1500:], err[-1500:]))


def role_world(b, mode="temp", hosts_on=True):
    x = {"PM_HOSTS": "1"} if hosts_on else {}
    b.pm("-p", P, "project", "set", "--goal", "g", mode=mode, extra=x)
    b.pm("-p", P, "task", "add", "t1", "T1", mode=mode, extra=x)
    return x


def roles():
    b = lib.Box()
    try:
        x = role_world(b)
        pm_id = lib.sid("pm")
        e = dict(x, **lib.codex(pm_id))
        show("codex claim", b.run(["-p", P, "pm", "claim"], "temp", e))
        show("status json (as other)", b.run(
            ["-p", P, "--json", "pm", "status"], "temp",
            dict(x, **lib.claude(lib.sid("other")))))
        sub = dict(x, **lib.codex(lib.sid("sub"), parent="codex:" + pm_id))
        show("sub release --force", b.run(["-p", P, "pm", "release",
                                            "--force"], "temp", sub))
        show("status after", b.run(["-p", P, "pm", "status"], "temp", x))
        show("codex claim again", b.run(["-p", P, "pm", "claim"], "temp", e))
        w = dict(x, PM_AGENT="1", PM_WORKER_TASK="t1")
        show("worker release --force", b.run(["-p", P, "pm", "release",
                                               "--force"], "temp", w))
        show("codex claim again", b.run(["-p", P, "pm", "claim"], "temp", e))
        show("sub sprint start", b.run(["-p", P, "sprint", "start", "S1"],
                                       "temp", sub))
        show("sub PM_AGENT=1 run start", b.run(
            ["-p", P, "run", "start", "t1"], "temp", dict(sub, PM_AGENT="1")))
        show("sub PM_HOSTS=0 sprint start", b.run(
            ["-p", P, "sprint", "start", "S1"], "temp",
            dict(sub, PM_HOSTS="0")))
    finally:
        b.cleanup()


def default_home_hosts():
    b = lib.Box()
    try:
        role_world(b, mode="home", hosts_on=False)
        pm_id = lib.sid("pm")
        e = lib.codex(pm_id)
        show("codex claim (default home, no PM_HOSTS)",
             b.run(["-p", P, "pm", "claim"], "home", e))
        o = lib.claude(lib.sid("other"))
        show("other sprint start", b.run(["-p", P, "sprint", "start", "S"],
                                         "home", o))
        show("other PM_HOSTS=0 sprint start", b.run(
            ["-p", P, "sprint", "start", "S"], "home", dict(o, PM_HOSTS="0")))
    finally:
        b.cleanup()


def rollback_loses():
    b = lib.Box()
    try:
        b.seed_old()
        b.pm("home", "migrate")
        before = lib.counts(os.path.join(b.new, "pm.db"))
        show("status as codex", b.run(["-p", P, "status"], "home",
                                      lib.codex(lib.sid("c"))))
        after = lib.counts(os.path.join(b.new, "pm.db"))
        print({k: (before.get(k), after[k]) for k in after
               if before.get(k) != after[k]})
        show("rollback", b.run(["home", "migrate", "--rollback"]))
    finally:
        b.cleanup()


def journal_tmp():
    b = lib.Box()
    try:
        b.seed_old()
        show("kill in first journal write",
             b.kill_run(["home", "migrate"], "atomic:migration.json:1"))
        print(sorted(os.listdir(b.new)))
        show("status", b.run(["home", "status"]))
        show("migrate again", b.run(["home", "migrate"]))
        show("task list", b.run(["-p", P, "task", "list"]))
    finally:
        b.cleanup()


def serve_then_migrate():
    b = lib.Box()
    try:
        b.seed_old()
        s = b.popen(["serve", "--port", "0"])
        print("serve said:", s.stdout.readline().strip())
        for d in (b.old, b.new):
            if os.path.isdir(d):
                print(d[len(b.tmp):], sorted(os.listdir(d)))
        print("serve.json:", b.jfile(b.old, "serve.json"),
              "pid", s.pid)
        show("migrate while serving", b.run(["home", "migrate"]))
        print("serve alive after:", s.poll() is None)
        lib.sigkill(s)
        print(s.stderr.read()[-1500:])
    finally:
        b.cleanup()


def install_relative_home():
    b = lib.InstallBox()
    try:
        show("install.sh with HOME=home (relative, cwd = the temp root)",
             b.run(home="home", cwd=b.tmp))
        for h in lib.TARGETS:
            t = b.target(h)
            print("%-12s link %-40s resolves: %s" % (
                h, os.readlink(t) if os.path.islink(t) else "-",
                os.path.exists(t)))
        print("stubs refused:", b.refused())
    finally:
        b.cleanup()


def count_commands():
    b = lib.Box()
    try:
        argvs = lib.command_argvs(b)
        print(len(argvs), "leaf commands, e.g.", argvs[:5])
    finally:
        b.cleanup()


def two_migrations():
    """HomeRaces.test_two_migrations_at_once, five times, with what each
    of the two ``pm home migrate`` said (qa-s18-tidy)."""
    for i in range(5):
        b = lib.clone_seeded()
        try:
            ps = [b.popen(["home", "migrate"]) for _ in range(2)]
            for n, p in enumerate(ps):
                out, err = p.communicate(timeout=120)
                print("== round %d, migrate %d -> %s\n%s%s" % (
                    i, n, p.returncode, out[-700:], err[-700:]))
            show("status", b.run(["home", "status"]))
        finally:
            b.cleanup()


def redo_after_preflight():
    """A migrate held between its checks and its lock while another one
    runs to the end; a task written after the move; then the held one goes
    on (qa-s18-tidy, qa-bug-migrate-after-preflight-redoes-migration)."""
    b = lib.clone_seeded()
    try:
        new_db = os.path.join(b.new, "pm.db")
        ready, go = os.path.join(b.tmp, "ready"), os.path.join(b.tmp, "go")
        p = b.popen(["home", "migrate"], script=lib.KILLER,
                    extra={"QA_S15_KILL": "gate:60", "QA_S15_READY": ready,
                           "QA_S15_GO": go})
        print("held at the gate:", lib.wait_for(
            lambda: os.path.exists(ready), 30))
        show("first migrate", b.run(["home", "migrate"]))
        show("task add after the move", b.run(
            ["-p", P, "task", "add", "after-move", "Written after the move"]))
        print("new db before the held one goes on:", lib.counts(new_db))
        with open(go, "w"):
            pass
        out, err = p.communicate(timeout=120)
        print("== held migrate -> %s\n%s%s" % (p.returncode, out[-1500:],
                                              err[-1500:]))
        print("new db after:", lib.counts(new_db))
        print("after-move still there:",
              "after-move" in lib.slugs(new_db))
        show("task show after-move", b.run(["-p", P, "task", "show",
                                            "after-move"]))
        show("status", b.run(["home", "status"]))
    finally:
        b.cleanup()


class _Tee:
    def __init__(self, *fs):
        self.fs = fs

    def write(self, s):
        for f in self.fs:
            f.write(s)

    def flush(self):
        for f in self.fs:
            f.flush()


if __name__ == "__main__":
    name = sys.argv[1]
    logs = os.path.join(lib.ROOT, "docs", "qa", "sprint-15",
                        "standalone-logs")
    os.makedirs(logs, exist_ok=True)
    with open(os.path.join(logs, name + ".txt"), "w") as f:
        sys.stdout = _Tee(sys.__stdout__, f)
        print("# s15_standalone_probe.py %s (temp HOME; main %s)\n" % (
            name, os.popen("git -C %s rev-parse --short main" % lib.ROOT)
            .read().strip()))
        try:
            globals()[name]()
        finally:
            sys.stdout.flush()
            sys.stdout = sys.__stdout__
