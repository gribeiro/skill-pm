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


if __name__ == "__main__":
    globals()[sys.argv[1]]()
