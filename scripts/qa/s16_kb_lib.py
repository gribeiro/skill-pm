"""Helpers for the knowledge base QA (qa-s15-kb): tests/qa/test_kb_s16.py
(CLI, briefs, import, spike pages, board API) and
tests/qa/test_board_kb_s16.py (the Knowledge page in headless Chrome).

Safety (CONTRIBUTING.md; ``pm kb show conv-safety-real-db-board-keychain``):

* every ``pm`` subprocess, test server and in-process store use a temp
  ``HOME``, ``PM_HOME`` and ``PM_DB`` and ``PM_SECRETS=file``;
  :func:`refuse_real` refuses the real store (``~/.skillpm``, the older
  ``~/.servicepm``, the frozen ``~/.claude/pm``) and the real HOME before anything runs;
* servers are our own ``pm serve --port 0`` / in-process ``BoardServer``
  on a free port (never 8765), stopped in cleanup;
* fake secrets are built at run time (``s11_secrets_lib.make``): no key
  literal is in this file;
* :class:`KBBoard` (one headless Chrome) kills its browser's process group
  on exit, in ``finally`` and from ``atexit``.

Standard library only.
"""

import atexit
import contextlib
import http.client
import json
import os
import pathlib
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
for _p in (ROOT, os.path.join(ROOT, "scripts"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

PM = os.path.join(ROOT, "bin", "pm")
PROJECT = "demo"
LIVE_PORT = "8765"
# Screenshots: a temp dir unless QA_SHOTS_DIR is set (the committed set is
# docs/qa/shots/sprint-15/kb/: run with QA_SHOTS_DIR pointing there).
SHOTS = os.environ.get("QA_SHOTS_DIR") or os.path.join(
    tempfile.gettempdir(), "pm-qa-s16-kb", "shots")

_REAL_HOME = os.path.realpath(os.path.expanduser("~"))
REAL_STORES = tuple(os.path.realpath(os.path.join(_REAL_HOME, p))
                    for p in (".skillpm", ".servicepm",
                              os.path.join(".claude", "pm")))

# The one list of agent markers (pm kb show tests-fail-inside-agent-session:
# don't keep a private copy).
from pmtool.plugin_trust import AGENT_ENVS as AGENT_MARKERS  # noqa: E402
# One agent marker at a time, as each host sets it, and the host pm records
# (TestProvenance checks it names every marker in AGENT_MARKERS).
HOSTS = (("PM_AGENT", "1", "pm-agent"), ("CLAUDECODE", "1", "claude-code"),
         ("CODEX_THREAD_ID", "qa-thread-1", "codex"),
         ("ANTIGRAVITY_AGENT", "1", "antigravity"))
DROP = tuple(AGENT_MARKERS) + ("PM_NO_PLUGINS", "PM_DB", "PM_HOME", "PM_WORKER_TASK",
                        "PM_WORKER_RUN", "PM_WORKER_MODEL", "PM_PARENT_SESSION",
                        "PM_HOSTS", "PM_SESSION")

GIT_ENV = {"GIT_AUTHOR_NAME": "QA", "GIT_AUTHOR_EMAIL": "qa@example.com",
           "GIT_COMMITTER_NAME": "QA", "GIT_COMMITTER_EMAIL": "qa@example.com",
           "GIT_CONFIG_NOSYSTEM": "1"}


class UnsafeEnv(RuntimeError):
    """The environment points at the user's real store or HOME."""


def _under(path, root):
    path = os.path.realpath(path)
    return path == root or path.startswith(root + os.sep)


def refuse_real(env):
    """Raise :class:`UnsafeEnv` unless ``env`` has a temp PM_DB, PM_HOME and
    HOME outside the real store and the real HOME (the existing QA guards,
    REAL_DB in tests/qa/test_cli_sprint9.py, plus the homes)."""
    for k in ("PM_DB", "PM_HOME", "HOME"):
        v = env.get(k)
        if not v:
            raise UnsafeEnv("%s is not set to a temp path" % k)
        for store in REAL_STORES:
            if _under(v, store):
                raise UnsafeEnv("%s=%s is the real pm store" % (k, v))
        if os.path.realpath(v) == _REAL_HOME:
            raise UnsafeEnv("%s=%s is the real HOME" % (k, v))
    if env.get("PM_SECRETS") != "file":
        raise UnsafeEnv("PM_SECRETS must be 'file' (never the Keychain)")
    return env


def secret(variant, tag):
    """A fake secret built at run time: ``(text, probes)``
    (scripts/qa/s11_secrets_lib.make)."""
    import s11_secrets_lib
    return s11_secrets_lib.make(variant, tag)


# ------------------------------------------------------------------ fences

_OPEN = re.compile(r"^(`{3,})text\s*$")


def fence_parts(text):
    """The brief split at its one reference-data fence: ``(head, fence,
    inside, tail)``; ``inside`` is the lines between the opening line
    (``FENCEtext``) and the first line that closes it (CommonMark: up to 3
    spaces, a run of at least as many backticks, nothing else). None when
    there is no fence."""
    lines = text.split("\n")
    for i, line in enumerate(lines):
        m = _OPEN.match(line)
        if not m:
            continue
        fence = m.group(1)
        close = re.compile(r"^ {0,3}`{%d,}\s*$" % len(fence))
        for j in range(i + 1, len(lines)):
            if close.match(lines[j]):
                return ("\n".join(lines[:i]), fence,
                        "\n".join(lines[i + 1:j]), "\n".join(lines[j + 1:]))
        return ("\n".join(lines[:i]), fence, "\n".join(lines[i + 1:]), None)
    return None


def outside(text, markers):
    """The markers of ``markers`` found in ``text`` outside the fence."""
    parts = fence_parts(text)
    if parts is None:
        return [m for m in markers if m in text]
    head, _, _, tail = parts
    rest = head + "\n" + (tail or "")
    return [m for m in markers if m in rest]


# ------------------------------------------------------------------ the case

class KBCase(unittest.TestCase):
    """A temp HOME, PM_HOME and PM_DB and one git repo ``self.repo``
    (branch main) as the cwd of every ``pm`` call. ``pm`` runs as a person
    at a terminal only with ``tty=True`` (stdin a pseudo-terminal, no agent
    marker); otherwise it is an agent's call (no TTY), with ``agent=NAME``
    adding that host's marker."""

    PROJECT = PROJECT

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="qa-s15-kb-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "pmhome")
        self.userhome = os.path.join(self.tmp, "home")
        for d in (self.home, self.userhome):
            os.makedirs(d)
        self.db = os.path.join(self.home, "pm.db")
        env = {k: v for k, v in os.environ.items() if k not in DROP}
        env.update(GIT_ENV)
        env.update({"PM_DB": self.db, "PM_HOME": self.home,
                    "HOME": self.userhome, "PM_SECRETS": "file",
                    "PM_PLUGIN_TRUST": "1",
                    # no Insights analyst at sprint close (e670be5)
                    "PM_INSIGHTS_AUTO": "0"})
        self.env = refuse_real(env)
        self.repo = self.make_repo(self.PROJECT)

    # ---- git
    def git(self, repo, *argv, check=True):
        p = subprocess.run(["git", "-C", repo] + list(argv), env=self.env,
                           capture_output=True, text=True, timeout=60)
        if check:
            self.assertEqual(p.returncode, 0, "git %s: %s" % (argv, p.stderr))
        return p.stdout.strip()

    def make_repo(self, name):
        repo = os.path.join(self.tmp, name)
        os.makedirs(repo)
        self.git(repo, "init", "-q", "-b", "main")
        self.git(repo, "config", "commit.gpgsign", "false")
        self.commit(repo, "README.md", "# %s\n" % name)
        return repo

    def commit(self, repo, name, text, msg=None):
        path = os.path.join(repo, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        self.git(repo, "add", name)
        self.git(repo, "commit", "-q", "-m", msg or "add " + name)
        return self.git(repo, "rev-parse", "HEAD")

    # ---- pm
    def _env(self, env=None, agent=None):
        e = dict(self.env)
        if agent:
            for name, value, _ in HOSTS:
                if name == agent:
                    e[name] = value
        for k, v in (env or {}).items():
            if v is None:
                e.pop(k, None)
            else:
                e[k] = v
        return refuse_real(e)

    def run_pm(self, *argv, stdin=None, env=None, agent=None, tty=False,
               cwd=None):
        e = self._env(env, agent)
        cmd = [sys.executable, PM] + [str(a) for a in argv]
        if tty:
            master, slave = os.openpty()
            try:
                p = subprocess.run(cmd, cwd=cwd or self.repo, env=e,
                                   stdin=slave, capture_output=True,
                                   text=True, timeout=300)
            finally:
                os.close(slave)
                os.close(master)
        else:
            p = subprocess.run(cmd, cwd=cwd or self.repo, env=e, text=True,
                               input=stdin if stdin is not None else "",
                               capture_output=True, timeout=300)
        return p.returncode, p.stdout, p.stderr

    def pm(self, *argv, rc=0, **kw):
        code, out, err = self.run_pm(*argv, **kw)
        self.assertEqual(code, rc, "pm %s -> %d\n%s%s"
                         % (" ".join(map(str, argv)), code, out, err))
        return out

    def j(self, *argv, rc=0, **kw):
        return json.loads(self.pm("--json", *argv, rc=rc, **kw))

    def fails(self, *argv, rc=2, **kw):
        """Fails with ``rc`` with and without --json (one {"error"} document
        on stdout; ``pm: error:`` on stderr). Returns the error text."""
        code, out, err = self.run_pm("--json", *argv, **kw)
        self.assertEqual(code, rc, "pm --json %s: %s%s" % (argv, out, err))
        doc = json.loads(out)
        self.assertIsInstance(doc.get("error"), str, out)
        code2, out2, err2 = self.run_pm(*argv, **kw)
        self.assertEqual(code2, rc, "pm %s: %s%s" % (argv, out2, err2))
        self.assertIn("pm: error:", err2)
        return doc["error"]

    def sql(self, query, *params):
        conn = sqlite3.connect(self.db)
        conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in conn.execute(query, params).fetchall()]
        finally:
            conn.close()

    def events(self, kind):
        return [dict(r, data=json.loads(r["data"]) if r["data"] else None)
                for r in self.sql("SELECT * FROM events WHERE kind = ? ORDER"
                                  " BY id", kind)]

    def counts(self):
        """Row counts of the kb tables (to show a refusal wrote nothing)."""
        return {t: self.sql("SELECT COUNT(*) AS n FROM %s" % t)[0]["n"]
                for t in ("kb_entries", "kb_attempts", "kb_outcomes",
                          "kb_history", "kb_links")}

    def init(self, tasks=("t1",)):
        self.pm("project", "set", "--base", "main", "--test-cmd", "true")
        for t in tasks:
            self.pm("task", "add", t, "Task " + t, "--detail",
                    "Work on " + t + ". Done when it works.")

    def write(self, name, text):
        path = os.path.join(self.tmp, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text if isinstance(text, str) else json.dumps(text))
        return path

    # ---- our own pm serve (never 8765)
    def serve(self):
        e = self._env()
        import proc_guard   # ends with this test process, even on SIGKILL
        proc = proc_guard.popen([sys.executable, PM, "serve", "--port", "0"],
                                cwd=self.repo, env=e, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True)
        self.addCleanup(self._stop, proc)
        line = proc.stdout.readline()
        m = re.search(r"http://127\.0\.0\.1:(\d+)", line)
        self.assertIsNotNone(m, "pm serve said: %r" % line)
        self.assertNotEqual(m.group(1), LIVE_PORT)
        self.port = int(m.group(1))
        return self.port

    @staticmethod
    def _stop(proc):
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(5)
        proc.stdout.close()

    def http(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        try:
            data = None if body is None else (
                body if isinstance(body, bytes) else json.dumps(body).encode())
            h = {"Content-Type": "application/json"} if data else {}
            h.update(headers or {})
            conn.request(method, path, body=data, headers=h)
            r = conn.getresponse()
            raw = r.read()
            try:
                doc = json.loads(raw) if raw else None
            except ValueError:
                doc = raw.decode("utf-8", "replace")
            return r.status, doc
        finally:
            conn.close()

    def page_token(self):
        status, page = self.http("GET", "/?project=" + self.PROJECT)
        self.assertEqual(status, 200)
        m = re.search(r'<meta name="pm-write-token" content="([^"]+)">', page)
        self.assertIsNotNone(m, "no write token meta on our server's page")
        return m.group(1)

    def api(self, method, path, body=None, token=True, origin=True):
        h = {}
        if origin:
            h["Origin"] = "http://127.0.0.1:%d" % self.port
        if token:
            h["X-PM-Token"] = token if isinstance(token, str) else \
                self.page_token()
        return self.http(method, path, body, h)


# ------------------------------------------------------------------ the board

class KBBoard(object):
    """scripts/qa/board_qa.Board (seeded temp DB, in-process BoardServer on
    a free port, one headless Chrome) whose Chrome is also killed from
    ``atexit`` (process group) if the test process dies before ``stop``."""

    def __init__(self, seed_fn, shots=None):
        import board_qa
        self._bq = board_qa
        self.board = board_qa.Board(offline=True, shots=shots, seed_fn=seed_fn)

    def __enter__(self):
        bs = self._bq.bs
        orig = bs.Chrome

        class _Chrome(orig):
            def __init__(inner, *a, **kw):
                orig.__init__(inner, *a, **kw)
                atexit.register(inner.close)

        bs.Chrome = _Chrome
        try:
            self.board.__enter__()
        finally:
            bs.Chrome = orig
        try:
            refuse_real(dict(os.environ, PM_SECRETS="file",
                             HOME=str(self.board.tmp)))
            if str(self.board.srv.port) == LIVE_PORT:
                raise UnsafeEnv("the QA server got port 8765")
        except BaseException:
            self.board.stop()
            raise
        return self.board

    def __exit__(self, *exc):
        self.board.stop()


def kb_seed(conn, project, entries):
    """Write ``entries`` with pmtool.kb (in the temp DB the caller opened):
    each ``{slug, title, kind?, summary?, body?, tags?, tasks?, writer?,
    prov?, attempts?: [{change, ..., outcome?, observed?, writer?, prov?}],
    outcomes?: [(seq, status, observed, writer, prov, correct)]}``."""
    from pmtool import kb
    for e in entries:
        w = e.get("writer", "agent")
        kb.add_entry(conn, project, e["slug"], e["title"],
                     kind=e.get("kind", "problem"), summary=e.get("summary", ""),
                     body=e.get("body", ""), tags=e.get("tags", ()),
                     tasks=e.get("tasks", ()), writer=w,
                     prov=e.get("prov") or {"writer": w,
                                            "author": "worker" if w == "agent"
                                            else "you"})
        for a in e.get("attempts", ()):
            aw = a.get("writer", w)
            kb.add_attempt(conn, project, e["slug"], a["change"],
                           rationale=a.get("rationale", ""),
                           predicted=a.get("predicted", ""),
                           files=a.get("files", ()), outcome=a.get("outcome"),
                           observed=a.get("observed", ""), writer=aw,
                           prov=a.get("prov") or {"writer": aw, "author":
                                                  "worker" if aw == "agent"
                                                  else "you"})
        for seq, status, observed, ow, oprov, correct in e.get("outcomes", ()):
            kb.record_outcome(conn, project, e["slug"], seq, status,
                              observed=observed, correct=correct, writer=ow,
                              prov=oprov)


def shot_path(name):
    os.makedirs(SHOTS, exist_ok=True)
    return pathlib.Path(SHOTS) / ("%s.png" % name)


@contextlib.contextmanager
def chdir(path):
    old = os.getcwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(old)
