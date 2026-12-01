"""Helpers for tests/qa/test_cli_s19.py (qa-s19-cli: Needs you questions,
pm request wait following a merge, insights act numbering, the roadmap's
fence for agents, pm kb confirm, the kb brief on an "empty" knowledge
base, squad archive and restore, roadmap move and run order).

* :class:`World`: ``s18_nudges_lib.World18`` (temp ``PM_DB``, ``PM_HOME``,
  ``HOME``, ``PM_SECRETS=file``, ``PM_INSIGHTS_AUTO=0``, a git repo
  ``demo``, the scripted fake lead behind ``PM_CLAUDE_BIN``; never a real
  ``claude``) plus the callers of ``s18_roadmap_lib.ROLES`` (:meth:`as_`),
  our own ``pm serve`` on port 0 (never 8765) and its API (:meth:`api`).
* :func:`seed`: run a short Python snippet against the world's temp DB in a
  child process (for data no CLI writes: an Insights run's results). It
  refuses a real DB like everything else here.
* :func:`clone_pm`: a temp git clone of this checkout (``pmtool/`` and
  ``bin/`` with history), so a test can merge a branch into it while a
  ``pm request wait`` started from it runs.

Every helper process goes through ``proc_guard`` (its own session, a
watchdog), so nothing outlives a killed test. Standard library only.
"""

import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
for _p in (ROOT, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import proc_guard  # noqa: E402
import s18_nudges_lib as s18n  # noqa: E402
import s18_roadmap_lib as s18r  # noqa: E402

PM = s18n.PM
ROLES = s18r.ROLES
refuse_real = s18n.refuse_real
LAYOUT = {"questions": [{"header": "Layout", "question": "Cards or a list?",
                         "options": [{"label": "Cards",
                                      "description": "one card per item"},
                                     {"label": "List",
                                      "description": "one line per item"}]}]}


class World(s18n.World18):
    """A temp pm world: squads, roles, the fake lead and our own server."""

    def __init__(self, prefix="qa-s19-cli-"):
        super().__init__(prefix=prefix)
        self.server = None
        self.port = None

    def cleanup(self):
        try:
            self.kill_leads()
        finally:
            super().cleanup()

    # ---- callers
    def as_(self, role, *argv, rc=0, env=None, stdin=None):
        """``(code, out, err)`` of ``pm ARGV`` run as ``role`` (a key of
        ``s18_roadmap_lib.ROLES`` or a dict of markers)."""
        m = dict(ROLES[role] if isinstance(role, str) else role)
        m.update(env or {})
        return self.call(argv, m, rc=rc, stdin=stdin)

    def asj(self, role, *argv, **kw):
        return json.loads(self.as_(role, "--json", *argv, **kw)[1])

    def task(self, slug):
        return self.uj("task", "show", slug)

    def tstate(self, slug):
        t = self.task(slug)
        return t["status"], t["owner"]

    def roadmap_items(self):
        return self.uj("roadmap", "show")["items"]

    def needs_pm_plan(self):
        """``needs_pm.roadmap_to_plan`` ids as the PM reads them."""
        d = self.asj("pm", "status")
        return [g["id"] for g in (d.get("needs_pm") or {}).get(
            "roadmap_to_plan", [])]

    def count(self, kind):
        return self.sql("SELECT COUNT(*) FROM events WHERE kind = ?",
                        (kind,))[0][0]

    # ---- our own board (the user's pm serve), never port 8765
    api = s18r.World.api

    def stop_server(self):
        p, self.server = self.server, None
        if p is not None:
            proc_guard.stop(p)
            for f in (p.stdout, p.stderr):
                try:
                    f.close()
                except (OSError, AttributeError):
                    pass

    # ---- the fake lead kept running until told
    def launch_sleeping_lead(self, squad=s18n.SQUAD, seconds=120):
        self.plan([[{"sleep": seconds}]])
        self.user("squad", "launch", squad)
        self.wait_for(self.starts, what="the fake lead to start")
        return self.starts()[-1]["pid"]


def seed(world, code):
    """Run ``code`` (Python, ``conn`` is a pmtool db connection to the
    world's temp DB) in a child process; returns its stdout."""
    refuse_real(world.db)
    prog = ("import json, sys\nsys.path.insert(0, %r)\n"
            "from pmtool import db\nconn = db.connect()\n" % ROOT) + code
    p = subprocess.run([sys.executable, "-c", prog], env=dict(world.env),
                       cwd=world.tmp, capture_output=True, text=True,
                       timeout=120)
    if p.returncode != 0:
        raise AssertionError("seed failed:\n" + p.stdout + p.stderr)
    return p.stdout


def git(cwd, *args):
    p = subprocess.run(["git", "-C", cwd] + list(args), capture_output=True,
                       text=True, timeout=120, env=dict(os.environ, **{
                           "GIT_AUTHOR_NAME": "qa", "GIT_AUTHOR_EMAIL":
                           "qa@example.invalid", "GIT_COMMITTER_NAME": "qa",
                           "GIT_COMMITTER_EMAIL": "qa@example.invalid"}))
    if p.returncode != 0:
        raise AssertionError("git %s: %s%s" % (" ".join(args), p.stdout,
                                               p.stderr))
    return p.stdout


def clone_pm(dest):
    """A clone of this checkout at HEAD (a git repo of its own, branch
    ``main``) holding pm's code; uncommitted QA files are not needed."""
    git(ROOT, "clone", "-q", "--no-hardlinks", "--branch",
        git(ROOT, "rev-parse", "--abbrev-ref", "HEAD").strip(), ROOT, dest)
    git(dest, "checkout", "-q", "-B", "main")
    git(dest, "config", "commit.gpgsign", "false")
    return dest


def wait_until(cond, timeout=60, what="condition", step=0.05):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        v = cond()
        if v:
            return v
        time.sleep(step)
    raise AssertionError("timed out waiting for " + what)


def mine_running(token_paths):
    """Processes whose command line names one of ``token_paths`` (our temp
    dirs): the end-of-run check that nothing of ours is left."""
    return [(pid, cmd) for pid, _pp, cmd in proc_guard.process_list()
            if any(t in cmd for t in token_paths) and pid != os.getpid()]


if __name__ == "__main__":
    # python3 scripts/qa/s19_cli_lib.py ROLE ARGS... [--- ROLE ARGS...]:
    # run pm commands in one fresh temp world (a probe); prints each.
    w = World()
    try:
        w.setup(more=("qa",))
        groups, cur = [], []
        for a in sys.argv[1:]:
            if a == "---":
                groups.append(cur)
                cur = []
            else:
                cur.append(a)
        groups.append(cur)
        for g in groups:
            if not g:
                continue
            code, out, err = w.as_(g[0], *g[1:], rc=None)
            print("=== %s: pm %s -> rc %d" % (g[0], " ".join(g[1:]), code))
            print(out[-2500:])
            if err.strip():
                print("[stderr]", err[-2500:])
    finally:
        w.cleanup()
