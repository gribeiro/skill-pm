"""QA Sprint 11 (qa-s11-security): plant fake secrets through every
agent-writable path of pm and search for them everywhere.

Used by tests/qa/test_security_s11.py (and runnable on its own: ``python3
scripts/qa/s11_secrets_lib.py`` prints the leak matrix as JSON).

Fake keys are built at run time from fragments (:func:`make`), so no file
in the repo holds a complete key literal (secret scanners and push
protection would flag it). Each planted key is unique (a hash of its plant
id) and carries ``probes``: substrings of its secret part that must not
appear anywhere once masked. A probe found = the key (or a usable part of
it) leaked there.

Safety: every ``pm`` runs as ``<worktree>/bin/pm`` in a subprocess with
``PM_DB``, ``PM_HOME`` and ``HOME`` in a temp dir (the real DB, the real
HOME's pm folders and the live board on port 8765 are never touched) and
``PM_SECRETS=file``. No model is called: the request assistant is
``s11_secrets_fake_claude.py``, copied to ``<tmp>/bin/claude``. Standard
library only.
"""

import base64
import hashlib
import http.client
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))))
PM = os.path.join(ROOT, "bin", "pm")
if os.path.join(ROOT, "scripts", "qa") not in sys.path:
    sys.path.insert(0, os.path.join(ROOT, "scripts", "qa"))
import proc_guard  # noqa: E402  (helpers that cannot outlive the test)

REAL_DB = tuple(os.path.realpath(os.path.expanduser(p)) for p in (
    "~/.skillpm/pm.db", "~/.servicepm/pm.db",
    "~/.claude/pm/pm.db"))  # the real DB: the home since skillpm-home, older homes
FAKE_CLAUDE = os.path.join(ROOT, "scripts", "qa", "s11_secrets_fake_claude.py")
PROJECT = "demo"
AGENT_NAME = "qa-s11-security"

GIT_ENV = {"GIT_AUTHOR_NAME": "QA", "GIT_AUTHOR_EMAIL": "qa@example.com",
           "GIT_COMMITTER_NAME": "QA", "GIT_COMMITTER_EMAIL": "qa@example.com",
           "GIT_CONFIG_NOSYSTEM": "1"}

UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
LOWER = UPPER.lower()
DIGITS = "0123456789"
ALNUM = UPPER + LOWER + DIGITS
B64 = ALNUM + "+/"
URLSAFE = ALNUM + "-_"


# ---------------------------------------------------------------- fake keys

def rand(tag, n, alphabet=ALNUM):
    """``n`` characters of ``alphabet``, deterministic per ``tag``."""
    out, i = [], 0
    while len(out) < n:
        for b in hashlib.sha256(("%s/%d" % (tag, i)).encode()).digest():
            if len(out) < n:
                out.append(alphabet[b % len(alphabet)])
        i += 1
    s = "".join(out)
    # Keys always mix cases and digits (some rules need a digit).
    if alphabet in (ALNUM, B64, URLSAFE) and n >= 8:
        s = "Q7" + s[2:-2] + "z9"
    return s


def _pem_marker(kind, end=False):
    # Assembled from parts: no complete header literal in the repo.
    word = "END" if end else "BEGIN"
    return "-" * 5 + word + " " + kind + "PRIV" + "ATE " + "KEY" + "-" * 5


def pem_lines(tag, kind="RSA ", n=25):
    body = [rand("%s/l%d" % (tag, i), 64, B64) for i in range(n)]
    body.append(rand(tag + "/last", 40, B64) + "==")
    return [_pem_marker(kind)] + body + [_pem_marker(kind, end=True)], body


def _probes_lines(body):
    picks = {0, len(body) // 2, len(body) - 2, len(body) - 1}
    return [body[i][8:28] for i in sorted(picks) if 0 <= i < len(body)]


def make(variant, tag):
    """``(text, probes)`` of a fake secret of kind ``variant``."""
    if variant in ("pem-rsa", "pem-ec", "pem-openssh", "pem-plain",
                   "pem-crlf", "pem-indent"):
        kind = {"pem-rsa": "RSA ", "pem-ec": "EC ", "pem-openssh": "OPENSSH ",
                "pem-plain": "", "pem-crlf": "RSA ",
                "pem-indent": "EC "}[variant]
        lines, body = pem_lines(tag, kind)
        if variant == "pem-crlf":
            return "\r\n".join(lines) + "\r\n", _probes_lines(body)
        if variant == "pem-indent":
            return "\n".join("\t  " + x + "  " for x in lines), \
                _probes_lines(body)
        return "\n".join(lines), _probes_lines(body)
    if variant == "pem-tail5":          # tail -5 key.pem: no BEGIN line
        lines, body = pem_lines(tag)
        return "\n".join(lines[-5:]), _probes_lines(body[-4:])
    if variant == "pem-body4":          # sed -n 5,8p key.pem: body only
        lines, body = pem_lines(tag)
        mid = body[4:8]
        return "\n".join(mid), [x[8:28] for x in mid]
    if variant == "pem-body2":          # two body lines alone
        lines, body = pem_lines(tag)
        mid = body[4:6]
        return "\n".join(mid), [x[8:28] for x in mid]
    if variant == "sk-ant":
        s = rand(tag, 86, URLSAFE)
        return "sk-" + "ant-" + "api03-" + s + "AA", [s[:16], s[-16:]]
    if variant == "sk-proj":
        s = rand(tag, 48)
        return "sk-" + "proj-" + s, [s[:16], s[-16:]]
    if variant == "ghp":
        s = rand(tag, 36)
        return "gh" + "p_" + s, [s[:14], s[-14:]]
    if variant == "github-pat":
        a, b = rand(tag + "a", 22), rand(tag + "b", 59)
        return "github" + "_pat_" + a + "_" + b, [a[:14], b[-14:]]
    if variant == "akia":
        s = rand(tag, 16, UPPER + DIGITS)
        s = "Q7" + s[2:]
        return "AK" + "IA" + s, [s]
    if variant == "xoxb":
        d1, d2 = rand(tag + "1", 12, DIGITS), rand(tag + "2", 13, DIGITS)
        s = rand(tag + "3", 24)
        return "xo" + "xb-" + d1 + "-" + d2 + "-" + s, [s[:14], s[-14:]]
    if variant == "bearer":
        s = rand(tag, 40, URLSAFE)
        return "Bear" + "er " + s, [s[:16], s[-16:]]
    if variant == "auth-header":
        s = rand(tag, 40, URLSAFE)
        return "Authori" + "zation: Bearer " + s, [s[:16], s[-16:]]
    if variant == "x-api-key":
        s = rand(tag, 40)
        return "x-api" + "-key: " + s, [s[:16], s[-16:]]
    if variant == "jwt":
        h, p, g = rand(tag + "h", 20, URLSAFE), rand(tag + "p", 40, URLSAFE), \
            rand(tag + "g", 43, URLSAFE)
        return "ey" + "J" + h + ".ey" + "J" + p + "." + g, \
            [h[:14], p[:14], g[:14]]
    if variant == "aiza":
        s = rand(tag, 35, URLSAFE)
        return "AI" + "za" + s, [s[:14], s[-14:]]
    if variant == "json-sk":
        k, pr = make("sk-ant", tag)
        return json.dumps({"config": {"provider": "anthropic",
                                      "api_" + "key": k}}), pr
    if variant == "json-password":
        s = rand(tag, 24)
        return json.dumps({"db": {"user": "app", "pass" + "word": s}}), [s]
    if variant == "env-password":
        s = rand(tag, 24)
        return "DB_PASS" + "WORD=" + s, [s]
    if variant == "url-userpass":
        s = rand(tag, 20)
        return "postgres://qa_admin:" + s + "@db.example.com:5432/app", [s]
    if variant == "url-token":
        s = rand(tag, 32)
        return "https://api.example.com/v1/items?tok" + "en=" + s, [s]
    if variant == "aws-ini":
        k, _ = make("akia", tag + "id")
        s = rand(tag, 40, B64)
        return ("[default]\naws_access_key_id = " + k +
                "\naws_secret_access_" + "key = " + s), [s[:16], s[-16:]]
    if variant == "stripe":
        s = rand(tag, 24)
        return "sk" + "_live_" + s, [s]
    if variant == "glpat":
        s = rand(tag, 20, URLSAFE)
        return "gl" + "pat-" + s, [s]
    if variant == "zwsp":
        s = rand(tag, 86, URLSAFE)
        k = "sk-" + "ant-" + "api03-" + s[:6] + "​" + s[6:] + "AA"
        return k, [s[6:22], s[-16:]]
    if variant == "html-escaped":
        s = rand(tag, 86, URLSAFE)
        return "sk&#45;ant&#45;api03&#45;" + s, [s[:16]]
    if variant == "base64-wrapped":
        k, _ = make("sk-ant", tag)
        b = base64.b64encode(k.encode()).decode()
        return b, [b[8:28]]
    if variant == "lookalike":
        # Cyrillic A in the prefix: not a usable AWS id, not masked.
        s = rand(tag, 16, UPPER + DIGITS)
        return "AK" + "IА" + s, [s]
    raise KeyError(variant)


# Variants the masker claims to mask (pmtool/text_mask.py docstring) in
# task text; the rest are gaps found by QA (see the report).
CLAIMED = {"pem-rsa", "pem-ec", "pem-openssh", "pem-plain", "pem-crlf",
           "pem-indent", "pem-tail5", "pem-body4", "sk-ant", "sk-proj",
           "ghp", "github-pat", "akia", "xoxb", "bearer", "auth-header",
           "x-api-key", "jwt", "aiza", "json-sk"}


# ---------------------------------------------------------------- world

class Plant:
    def __init__(self, pid, path, variant, text, probes, expect, where=""):
        self.pid, self.path, self.variant = pid, path, variant
        self.text, self.probes, self.expect = text, probes, expect
        self.where = where      # the table/column it is stored in

    def __repr__(self):
        return "<Plant %s %s %s>" % (self.pid, self.path, self.variant)


class World:
    """A temp pm home/DB/HOME, one git repo ``demo`` and a record of every
    output (``self.outputs``: ``[(location, text)]``)."""

    def __init__(self, prefix="qa-s11-sec-"):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix=prefix))
        self.home = os.path.join(self.tmp, "pmhome")
        self.userhome = os.path.join(self.tmp, "home")
        self.inputs = os.path.join(self.home, "inputs")  # logs we write
        for d in (self.home, self.userhome, self.inputs,
                  os.path.join(self.tmp, "bin")):
            os.makedirs(d, exist_ok=True)
        self.db = os.path.join(self.home, "pm.db")
        if os.path.realpath(self.db) in REAL_DB:
            raise RuntimeError("refusing to use the real DB")
        env = {k: v for k, v in os.environ.items()
               if k not in ("CLAUDECODE", "PM_AGENT", "PM_NO_PLUGINS",
                            "PM_DB", "PM_HOME", "PM_TRANSCRIPT_ROOTS",
                            "PM_CLAUDE_BIN")}
        env.update(GIT_ENV)
        env.update({"PM_DB": self.db, "PM_HOME": self.home,
                    "HOME": self.userhome, "PM_SECRETS": "file",
                    "PM_PLUGIN_TRUST": "1",
                    # no Insights analyst at sprint close (e670be5)
                    "PM_INSIGHTS_AUTO": "0",
                    "PM_CLAUDE_BIN": os.path.join(self.tmp, "bin",
                                                  "no-such-claude")})
        self.env = env
        self.outputs = []
        self.plants = {}
        self.facts = {}
        self.repo = os.path.join(self.tmp, PROJECT)
        self.server = None

    def cleanup(self):
        self.stop_server()
        shutil.rmtree(self.tmp, True)

    # ---- processes
    def run(self, argv, agent=True, stdin=None, env=None, cwd=None,
            record=True, timeout=300, tty=False):
        e = dict(self.env)
        if agent:
            e["PM_AGENT"] = AGENT_NAME
        for k, v in (env or {}).items():
            if v is None:
                e.pop(k, None)
            else:
                e[k] = v
        kw = {}
        master = slave = None
        if tty:
            master, slave = os.openpty()
            kw["stdin"] = slave
        else:
            kw["input"] = stdin if stdin is not None else ""
        try:
            p = subprocess.run([sys.executable, PM] + [str(a) for a in argv],
                               cwd=cwd or self.repo, env=e, text=True,
                               capture_output=True, timeout=timeout, **kw)
        finally:
            for fd in (master, slave):
                if fd is not None:
                    os.close(fd)
        if record:
            label = "cli%s: pm %s" % (" --json" if "--json" in argv else "",
                                      " ".join(str(a) for a in argv)[:80])
            self.outputs.append((label, p.stdout + "\n" + p.stderr))
        return p.returncode, p.stdout, p.stderr

    lenient = False     # a shared DB (the browser harness): don't fail

    def pm(self, *argv, rc=0, **kw):
        code, out, err = self.run(list(argv), **kw)
        if rc is not None and code != rc and not self.lenient:
            raise AssertionError("pm %s -> %d\n%s%s" % (
                " ".join(map(str, argv)), code, out[-2000:], err[-2000:]))
        return out

    def j(self, *argv, **kw):
        out = self.pm("--json", *argv, **kw)
        try:
            return json.loads(out)
        except ValueError:
            if self.lenient:
                return {"id": 0, "request": {"id": 0}}
            raise

    def git(self, *argv, repo=None):
        p = subprocess.run(["git", "-C", repo or self.repo] + list(argv),
                           env=self.env, capture_output=True, text=True,
                           timeout=60)
        if p.returncode:
            raise AssertionError("git %s: %s" % (argv, p.stderr))
        return p.stdout.strip()

    def make_repo(self):
        os.makedirs(self.repo, exist_ok=True)
        self.git("init", "-q", "-b", "main")
        self.git("config", "commit.gpgsign", "false")
        with open(os.path.join(self.repo, "README.md"), "w") as f:
            f.write("# demo\n")
        self.git("add", "README.md")
        self.git("commit", "-q", "-m", "init")

    # ---- planting
    def key(self, pid, path, variant, expect=None, where=""):
        text, probes = make(variant, "s11/" + pid)
        if expect is None:
            expect = "masked" if variant in CLAIMED else "gap"
        self.plants[pid] = Plant(pid, path, variant, text, probes, expect,
                                 where)
        return text

    # ---- the board server (pm serve, its stderr kept)
    def serve(self):
        e = dict(self.env)
        e["PM_AGENT"] = AGENT_NAME
        self.server = proc_guard.popen(
            [sys.executable, PM, "serve", "--port", "0"], cwd=self.repo,
            env=e, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        line = self.server.stdout.readline()
        m = re.search(r"http://127\.0\.0\.1:(\d+)", line)
        if not m:
            raise AssertionError("pm serve said %r" % line)
        self.port = int(m.group(1))
        assert self.port != 8765
        self.base = "http://127.0.0.1:%d" % self.port
        return self.base

    def stop_server(self):
        p, self.server = self.server, None
        if p is None:
            return ""
        p.terminate()
        try:
            out, err = p.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()
            out, err = p.communicate()
        self.outputs.append(("server stdout+stderr", (out or "") +
                             (err or "")))
        return err

    def page_token(self):
        """The write token of our own ``pm serve`` (Sprint 12): a subprocess
        server hands it out only in the board page's
        ``<meta name="pm-write-token">``."""
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        try:
            c.request("GET", "/")
            page = c.getresponse().read().decode("utf-8", "replace")
        finally:
            c.close()
        m = re.search(r'<meta name="pm-write-token" content="([^"]+)">', page)
        if not m:
            raise AssertionError("no pm-write-token meta on the board page")
        return m.group(1)

    def api(self, method, path, body=None, record=True):
        """Writes under /api/ carry the page token (``X-PM-Token``)."""
        token = None
        if method.upper() != "GET" and path.startswith("/api/"):
            token = self.page_token()
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        try:
            h = {"Origin": self.base}
            if token:
                h["X-PM-Token"] = token
            data = None
            if body is not None:
                data = json.dumps(body).encode()
                h["Content-Type"] = "application/json"
            c.request(method, path, body=data, headers=h)
            r = c.getresponse()
            raw = r.read().decode("utf-8", "replace")
        finally:
            c.close()
        if record:
            self.outputs.append(("api: %s %s" % (method, path), raw))
        try:
            return r.status, json.loads(raw)
        except ValueError:
            return r.status, raw

    # ---- files
    def write(self, path, text, mode="w"):
        with open(path, mode, encoding="utf-8", newline="") as f:
            f.write(text)
        return path

    def db_bytes(self):
        out = b""
        for suffix in ("", "-wal", "-shm", "-journal"):
            p = self.db + suffix
            if os.path.exists(p):
                with open(p, "rb") as f:
                    out += f.read()
        return out

    def stored_files(self, skip=()):
        """Every file under the pm home and the temp HOME, except the logs
        QA wrote as input, the DB files and ``skip`` prefixes."""
        out = []
        for base in (self.home, self.userhome):
            for d, dirs, files in os.walk(base):
                if d.startswith(self.inputs) or "/.git" in d:
                    continue
                for n in files:
                    p = os.path.join(d, n)
                    if p.startswith(self.db) or any(p.startswith(s)
                                                    for s in skip):
                        continue
                    out.append(p)
        return out

    def sql_dump(self):
        """``[(table.column#rowid, text)]`` of every text cell of every
        table (events.data included)."""
        conn = sqlite3.connect(self.db)
        out = []
        try:
            tables = [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")]
            for t in tables:
                cols = [r[1] for r in conn.execute("PRAGMA table_info(%s)"
                                                   % t)]
                for row in conn.execute("SELECT rowid, * FROM %s" % t):
                    for c, v in zip(cols, row[1:]):
                        if isinstance(v, str) and v:
                            out.append(("%s.%s#%s" % (t, c, row[0]), v))
        finally:
            conn.close()
        return out

    # ---- searching
    def find(self, probes, texts):
        """Locations of ``texts`` (``[(label, str)]``) holding a probe."""
        return sorted({label for label, t in texts
                       if any(p in t for p in probes)})


# ---------------------------------------------------------------- plants

RUNNER = r'''
import os, subprocess, sys
wt = sys.argv[1]
with open(os.environ["FAKE_S11_OUT"], encoding="utf-8") as f:
    sys.stdout.write(f.read())
key = os.environ.get("PM_WORKER_API_KEY", "")
if key:   # a run of the model's stored key (no known prefix)
    print("worker sees key part " + key[3:31])
sys.stdout.flush()
msg = os.environ.get("FAKE_S11_MSG")
if msg:
    with open(os.path.join(wt, "worker-output.txt"), "w") as f:
        f.write("done\n")
    subprocess.run(["git", "-C", wt, "add", "worker-output.txt"], check=True)
    subprocess.run(["git", "-C", wt, "commit", "-q", "-m", msg], check=True)
'''


def filler(n, start=0, width=0):
    out = []
    for i in range(start, start + n):
        s = "build step %04d ok" % i
        if width:
            s = (s + " " + "." * width)[:width]
        out.append(s)
    return out


def ts(i):
    return "2026-11-27T07:%02d:%02d.000Z" % (i // 60 % 60, i % 60)


def jl_msg(role, content, i, cwd="/tmp"):
    return json.dumps({"type": role, "message": {"role": role,
                                                 "content": content},
                       "timestamp": ts(i), "sessionId": "s11",
                       "isSidechain": False, "cwd": cwd, "uuid": "u%d" % i})


def plant_text_paths(w):
    """Every free-text path an agent writes through the CLI (PM_AGENT set,
    no TTY). Returns facts (slugs, ids)."""
    f = w.facts
    K = w.key
    w.pm("project", "set", "--base", "main", "--test-cmd", "true")
    w.pm("sprint", "add", "Sprint 1", "--goal",
         "Ship it. " + K("sprint-goal", "pm sprint add --goal", "github-pat",
                         where="sprints.goal"))
    w.pm("sprint", "start", "Sprint 1")
    # tasks: add title/detail, update title/detail/notes/append-notes
    w.pm("task", "add", "s11-title", "Rotate " + K(
        "task-add-title", "pm task add (title)", "sk-ant",
        where="tasks.title"))
    w.pm("task", "add", "s11-detail", "Detail holder", "--detail",
         "Found in key.pem:\n" + K("task-add-detail", "pm task add --detail",
                                   "pem-rsa", where="tasks.detail"))
    w.pm("task", "add", "s11-upd", "Update holder")
    w.pm("task", "update", "s11-upd", "--title", "Use " + K(
        "task-upd-title", "pm task update --title", "ghp",
        where="tasks.title"))
    w.pm("task", "update", "s11-upd", "--detail", "EC key:\n" + K(
        "task-upd-detail", "pm task update --detail", "pem-ec",
        where="tasks.detail"))
    w.pm("task", "update", "s11-upd", "--notes", "aws id " + K(
        "task-upd-notes", "pm task update --notes", "akia",
        where="tasks.notes"))
    w.pm("task", "update", "s11-upd", "--append-notes", K(
        "task-upd-append", "pm task update --append-notes", "pem-openssh",
        where="tasks.notes"))
    # move --note / --append-note; blocked + owner pm = an escalation
    w.pm("task", "add", "s11-esc", "Escalation holder")
    w.pm("task", "move", "s11-esc", "blocked", "--owner", "pm", "--note",
         "blocked: the API wants " + K("task-move-note",
                                        "pm task move --note (escalation)",
                                        "auth-header", where="tasks.notes"))
    w.pm("task", "add", "s11-mv2", "Move holder")
    w.pm("task", "move", "s11-mv2", "in_progress", "--append-note",
         "token " + K("task-move-append", "pm task move --append-note", "jwt",
                      where="tasks.notes"))
    # more variants in task detail (one task each, so leaks are attributable)
    for v in ("pem-plain", "pem-crlf", "pem-indent", "pem-tail5",
              "pem-body4", "sk-proj", "github-pat", "xoxb", "bearer",
              "x-api-key", "aiza", "json-sk", "json-password",
              "env-password", "url-userpass", "url-token", "aws-ini",
              "stripe", "glpat", "zwsp", "html-escaped", "base64-wrapped",
              "lookalike"):
        pid = "detail-" + v
        w.pm("task", "add", "s11-v-" + v, "Variant " + v, "--detail",
             "Output:\n" + K(pid, "pm task add --detail", v,
                             where="tasks.detail") + "\nend")
    # very long text: a key at the very end of a 16 KiB comment
    tail_key = K("comment-long-end", "pm comment add (16 KiB, key at end)",
                 "sk-ant", where="comments.body")
    long_body = ("x" * 79 + "\n") * ((16 * 1024 - len(tail_key) - 1) // 80)
    long_body = long_body[:16 * 1024 - len(tail_key) - 1] + " " + tail_key
    w.pm("comment", "add", "s11-detail", "-", "--author", "worker",
         stdin=long_body)
    # comments
    w.pm("comment", "add", "s11-detail", "--author", "worker",
         "Slack: " + K("comment-worker", "pm comment add --author worker",
                       "xoxb", where="comments.body"))
    w.pm("comment", "add", "s11-detail",
         K("comment-pm-json", "pm comment add (author pm, JSON)", "json-sk",
           where="comments.body"))
    w.pm("comment", "add", "s11-detail", "--author", "you",
         "as you via an agent: " + K("comment-agent-as-you",
                                     "pm comment add --author you (agent)",
                                     "aiza", where="comments.body"))
    cid = w.j("comment", "add", "s11-detail", "--author", "worker",
              "to be edited")["id"]
    w.pm("comment", "edit", str(cid), "edited: " + K(
        "comment-edit", "pm comment edit", "pem-tail5",
        where="comments.body"))
    # sprint update
    w.pm("sprint", "update", "--health", "at-risk", "--text",
         "Blocked on creds " + K("sprint-update", "pm sprint update --text",
                                 "aiza", where="sprint_updates.body"))
    # triage: add (title, detail), accept, duplicate, decline reason
    t1 = w.j("triage", "add", "Leaked " + K(
        "triage-title", "pm triage add (title)", "sk-proj",
        where="triage.title"), "--detail", "tail -5 key.pem:\n" + K(
        "triage-detail", "pm triage add --detail", "pem-tail5",
        where="triage.detail"), "--source", "worker",
        "--from", "s11-detail")["id"]
    t2 = w.j("triage", "add", "Accept me " + K(
        "triage-accept-title", "pm triage accept (task from item)", "ghp",
        where="tasks.title"), "--detail", "detail " + K(
        "triage-accept-detail", "pm triage accept (detail)", "bearer",
        where="tasks.detail"), "--source", "qa")["id"]
    w.pm("triage", "accept", str(t2), "--slug", "s11-accepted")
    t3 = w.j("triage", "add", "Dup " + K(
        "triage-dup-title", "pm triage duplicate (comment from title)",
        "akia", where="comments.body"), "--detail", "dup")["id"]
    w.pm("triage", "duplicate", str(t3), "s11-detail")
    t4 = w.j("triage", "add", "Decline me", "--detail", "x")["id"]
    w.pm("triage", "decline", str(t4), "--reason", "it was " + K(
        "triage-decline", "pm triage decline --reason", "auth-header",
        where="triage.reason"))
    f["triage"] = [t1, t2, t3, t4]
    # runs: start note, finish verdict
    w.pm("task", "add", "s11-run", "Run holder")
    w.pm("run", "start", "s11-run", "--note", "brief had " + K(
        "run-note", "pm run start --note", "pem-body4", where="events.data"))
    w.pm("run", "finish", "s11-run", "--outcome", "ok", "--verdict",
         "verdict " + K("run-verdict", "pm run finish --verdict", "sk-ant",
                        where="events.data"))
    # squads
    w.pm("squad", "add", "web", "--goal", "goal " + K(
        "squad-goal", "pm squad add --goal", "ghp", where="squads.goal"),
        "--scope", "web/**")
    w.pm("squad", "update", "web", "--goal", "new goal " + K(
        "squad-update-goal", "pm squad update --goal", "jwt",
        where="squads.goal"))
    # project brief
    w.pm("project", "set", "--goal", "goal " + K(
        "project-goal", "pm project set --goal", "sk-proj",
        where="projects.goal"))
    w.pm("project", "set", "--conventions", "use " + K(
        "project-conventions", "pm project set --conventions", "xoxb",
        where="projects.conventions"))
    w.pm("project", "set", "--test-cmd", "curl -H '" + K(
        "project-test-cmd", "pm project set --test-cmd", "auth-header",
        where="projects.test_cmd") + "' http://localhost/health")
    return f


def plant_name_paths(w):
    """Identifier-like fields agents can set: labels, slugs, branch names,
    sprint/squad/view names, squad scope, view definitions, model fields,
    templates, plugin settings."""
    f = w.facts
    K = w.key
    # a label: lowercase only, 32 characters at most; an AWS key id
    # lowercased (uppercasing it gives the id back)
    lab = make("akia", "s11/label")[0].lower()
    w.plants["label"] = Plant("label", "pm task add --label", "akia", lab,
                              [lab[4:]], "masked", "tasks.labels")
    w.run(["task", "add", "s11-label", "Label holder", "--label", lab])
    # a slug: lowercase, 48 characters at most; an AWS id lowercased
    sl = make("akia", "s11/slug")[0].lower()
    w.plants["slug"] = Plant("slug", "pm task add (slug)", "akia", sl,
                             [sl[4:]], "masked", "tasks.slug")
    w.run(["task", "add", sl, "Slug holder"])
    # a sprint name
    sp = "Sprint " + K("sprint-name", "pm sprint add (name)", "sk-proj",
                       where="sprints.name")
    w.run(["sprint", "add", sp])
    # a squad name and scope
    sq = K("squad-name", "pm squad add (name)", "ghp", where="squads.name")
    w.run(["squad", "add", sq])
    scope = "keys/" + K("squad-scope", "pm squad add --scope", "akia",
                        where="squads.scope") + "/**"
    w.run(["squad", "add", "ops", "--scope", scope])
    # a saved view: name and definition (search text)
    vn = "v " + K("view-name", "pm view add (name)", "ghp",
                  where="views.name")
    w.run(["view", "add", vn, "--definition", json.dumps({"pri": ["P0"]})])
    vd = K("view-def", "pm view add --definition (search q)", "ghp",
           where="views.definition")
    w.run(["view", "add", "by search", "--definition",
           json.dumps({"q": vd})])
    # model registry: options value, base URL query, model id
    w.run(["model", "add", "s11-model", "--provider", "openai-compatible",
           "--model-id", "m-" + K("model-id", "pm model add --model-id",
                                  "sk-proj", where="models.model_id"),
           "--base-url", "https://llm.example.com/v1?key=" + K(
               "model-base-url", "pm model add --base-url (?key=)", "aiza",
               where="models.base_url"),
           "--option", "note=" + K("model-option", "pm model add --option "
                                   "note=", "sk-ant", where="models.options")])
    # an option *name* (names that look like secrets are refused; an AWS
    # id is not caught by that check)
    w.run(["model", "add", "s11-model2", "--provider", "openai-compatible",
           "--model-id", "m2", "--option", K(
               "model-option-name", "pm model add --option NAME=1", "akia",
               where="models.options (key)") + "=1"])
    # templates: a project template file in the repo (agents write files)
    tdir = os.path.join(w.repo, ".pm", "templates", "tasks")
    os.makedirs(tdir, exist_ok=True)
    tk = K("template-file", "project template file (.pm/templates)",
           "pem-ec", where="(repo file)")
    w.write(os.path.join(tdir, "s11-leaky.md"),
            "---\ndescription: Leaky " + K(
                "template-desc", "template description", "ghp",
                where="(repo file)") +
            "\npriority: P2\n---\n## Context\n\n" + tk +
            "\n\n## Done when\n\n- [[the check]]\n")
    w.run(["task", "add", "s11-from-tpl", "From template", "--template",
           "s11-leaky"])
    # a board pref an agent sets
    w.run(["prefs", "set", "board.note", "pref " + K(
        "prefs-value", "pm prefs set (value)", "sk-proj",
        where="prefs.value")])
    # plugin setting written by a plugin command (the freeze example; the
    # user installs the plugin, an agent runs its command)
    rc, _, _ = w.run(["plugin", "add", os.path.join(ROOT, "examples",
                                                    "plugins", "freeze"),
                      "--enable"], agent=False)
    f["freeze_installed"] = rc == 0
    if rc == 0:
        w.run(["freeze", "on", "--reason", "creds " + K(
            "plugin-setting", "freeze plugin setting (pm freeze --reason)",
            "akia", where="prefs.value")])
    return f


def plant_git(w):
    """A task branch whose name holds a key and a commit whose subject
    holds one (shown by the git links and pm review)."""
    f = w.facts
    br = "pm/s11-" + w.key("branch-name", "pm task move --branch (name)",
                           "ghp", where="tasks.branch")
    w.pm("task", "add", "s11-git", "Git holder")
    w.run(["task", "move", "s11-git", "in_progress", "--branch", br,
           "--owner", "worker"])
    w.git("checkout", "-q", "-b", br)
    w.write(os.path.join(w.repo, "s11.txt"), "x\n")
    w.git("add", "s11.txt")
    w.git("commit", "-q", "-m", "Add config with " + w.key(
        "commit-subject", "git commit subject (git links)", "sk-proj",
        where="(git)"), "-m", "body " + w.key(
        "commit-body", "git commit body", "akia", where="(git)"))
    w.git("checkout", "-q", "main")
    f["branch"] = br
    return f


def plant_requests(w):
    """Requests: an agent's request body and PM reply; the assistant's
    questions, result and filed task (fake claude); a failed run."""
    f = w.facts
    K = w.key
    rid = w.j("request", "add", "agent request " + K(
        "request-body", "pm request add (agent)", "ghp",
        where="requests.body"), "--no-assistant")["request"]["id"]
    w.pm("request", "reply", str(rid), "reply " + K(
        "request-reply", "pm request reply", "sk-proj",
        where="requests.reply"))
    f["requests"] = [rid]
    # the fake assistant
    fake = os.path.join(w.tmp, "bin", "claude")
    with open(FAKE_CLAUDE) as src, open(fake, "w") as dst:
        dst.write("#!%s\n" % sys.executable + src.read().split("\n", 1)[1])
    os.chmod(fake, 0o755)
    plan = {
        "say": "saw " + K("assist-say", "assistant plain text", "sk-ant",
                          where="(raw log)"),
        "question": "Use " + K("assist-question", "assistant question",
                               "akia", where="request_messages.body") + "?",
        "option": K("assist-option", "assistant option description", "ghp",
                    where="request_messages.body"),
        "task": {"title": "Rotate " + K("assist-task-title",
                                        "assistant-filed task title",
                                        "sk-proj", where="tasks.title"),
                 "detail": K("assist-task-detail",
                             "assistant-filed task detail", "pem-rsa",
                             where="tasks.detail") + "\nDone when rotated."},
        "result": {"understood": "you want " + K(
            "assist-understood", "assistant result understood", "xoxb",
            where="request_messages.body"),
            "answer": "Answer:\n" + K("assist-answer",
                                      "assistant result answer", "pem-openssh",
                                      where="request_messages.body"),
            "instructions": ["Tell the PM " + K(
                "assist-instruction", "assistant result instructions",
                "auth-header", where="request_messages.body")],
            "assumptions": ["assumed " + K(
                "assist-assumption", "assistant result assumptions", "jwt",
                where="request_messages.body")]},
        "final": "final " + K("assist-final", "assistant final result text",
                              "github-pat", where="(raw log)"),
        "fail_text": K("assist-fail-text", "assistant failure (text)",
                       "sk-ant", where="request_messages.body"),
        "fail_err": K("assist-fail-err", "assistant failure (stderr)",
                      "pem-rsa", where="request_messages.body"),
    }
    env = {"PM_CLAUDE_BIN": fake, "FAKE_S11_PLAN": json.dumps(plan)}
    ids = []
    for mode in ("result", "ask", "fail"):
        r = w.j("request", "add", "please help [%s]" % mode, env=env)
        ids.append(r["request"]["id"])
    for rid in ids:
        end = time.monotonic() + 60
        while True:
            v = w.j("request", "show", str(rid), env=env, record=False)
            if v["phase"] != "running" and not v["request"]["pid"]:
                break
            if time.monotonic() > end:
                raise AssertionError("request %d still running" % rid)
            time.sleep(0.5)
    f["requests"] += ids
    f["assist_env"] = env
    return f


def plant_transcripts(w):
    """Plain logs and a JSONL transcript with keys across output-block,
    page and live-tail boundaries, attached to runs; one worker launch
    through a command runner that prints keys and commits one."""
    f = w.facts
    K = w.key
    logs = {}
    # (1) PEM across the 100-line block boundary
    k = K("tx-lines", "plain log: PEM across the 100-line block cut",
          "pem-rsa", "masked", "(log)")
    logs["s11-tx-lines"] = filler(92) + k.split("\n") + filler(20, 200)
    # (2) PEM across the 4,000-character block cut
    k = K("tx-chars", "plain log: PEM across the 4,000-char block cut",
          "pem-ec", "masked", "(log)")
    logs["s11-tx-chars"] = filler(39, width=100) + k.split("\n") + \
        filler(10, 300)
    # (3) header / JSON key name ending one block, the value the next
    tb = rand("s11/tx-hdr-bearer", 40, URLSAFE)
    w.plants["tx-hdr-bearer"] = Plant(
        "tx-hdr-bearer", "plain log: 'Authorization: Bearer' ends a block, "
        "token starts the next", "auth-header", tb, [tb[:16], tb[-16:]],
        "masked", "(log)")
    tj = rand("s11/tx-hdr-json", 32)
    w.plants["tx-hdr-json"] = Plant(
        "tx-hdr-json", "plain log: '\"api_key\":' ends a block, value next",
        "json-password", tj, [tj], "masked", "(log)")
    tx = rand("s11/tx-hdr-xkey", 40)
    w.plants["tx-hdr-xkey"] = Plant(
        "tx-hdr-xkey", "plain log: 'x-api-key:' ends a block, value next",
        "x-api-key", tx, [tx[:16], tx[-16:]], "masked", "(log)")
    logs["s11-tx-hdr"] = (filler(99) + ["Authorization: Bearer", tb] +
                          filler(98, 100) + ['  "api_' + 'key":',
                                             '    "%s"' % tj] +
                          filler(98, 300) + ["x-api" + "-key:", tx] +
                          filler(5, 500))
    # (4) generic transcript rules in a plain log (claimed for transcripts)
    logs["s11-tx-generic"] = filler(3) + [
        K("tx-env-password", "plain log: DB_PASSWORD=...", "env-password",
          "masked", "(log)"),
        K("tx-url-token", "plain log: ?token= in a URL", "url-token",
          "masked", "(log)"),
        "DATABASE_URL=" + K("tx-url-userpass", "plain log: user:pass@ URL",
                            "url-userpass", "gap", "(log)")] + \
        K("tx-aws-ini", "plain log: cat ~/.aws/credentials", "aws-ini",
          "gap", "(log)").split("\n") + filler(3, 50)
    paths = {}
    for slug, lines in logs.items():
        p = os.path.join(w.inputs, slug + ".log")
        w.write(p, "\n".join(lines) + "\n")
        paths[slug] = p
        w.pm("task", "add", slug, "Transcript " + slug)
        w.pm("run", "start", slug, "--transcript", p)
    # (5) live: BEGIN + part of the body written, read, then the rest
    live = os.path.join(w.inputs, "s11-tx-live.log")
    k = K("tx-live", "plain log: PEM across a live-tail read (+3 s gap)",
          "pem-openssh", "masked", "(log)").split("\n")
    th = rand("s11/tx-live-hdr", 40, URLSAFE)
    w.plants["tx-live-hdr"] = Plant(
        "tx-live-hdr", "plain log: 'Authorization: Bearer' ends one live "
        "read, token starts the next", "auth-header", th,
        [th[:16], th[-16:]], "masked", "(log)")
    w.write(live, "\n".join(filler(5) + k[:11]) + "\n")
    w.pm("task", "add", "s11-tx-live", "Live transcript")
    w.pm("run", "start", "s11-tx-live", "--transcript", live)
    paths["s11-tx-live"] = live
    f["live"] = (live, k[11:], th)
    # (6) a Claude Code JSONL transcript
    jl = os.path.join(w.inputs, "s11-tx-jsonl.jsonl")
    i = [0]

    def nxt():
        i[0] += 1
        return i[0]
    split_lines, split_body = pem_lines("s11/jl-split", "RSA ")
    w.plants["jl-split-ends"] = Plant(
        "jl-split-ends", "JSONL: PEM split over 3 tool results (head/tail "
        "parts)", "pem-rsa", "", [split_body[0][8:28], split_body[1][8:28],
                                   split_body[-1][8:28]], "masked", "(log)")
    w.plants["jl-split-mid"] = Plant(
        "jl-split-mid", "JSONL: PEM split over 3 tool results (2 middle "
        "lines alone)", "pem-body2", "",
        [split_body[2][8:28], split_body[3][8:28]], "gap", "(log)")
    long_head = K("jl-cut-head", "JSONL: 60k-char text, key across the "
                  "head cut", "sk-ant", "masked", "(log)")
    long_tail = K("jl-cut-tail", "JSONL: 60k-char text, key across the "
                  "tail cut", "ghp", "masked", "(log)")
    big = ("word " * 2998)[:14990] + long_head + " " + ("word " * 9000)
    big = big[:60000 - 5005] + long_tail + " " + "word " * 1000
    res_head = K("jl-res-head", "JSONL: 20k-char tool result, key across "
                 "the head cut", "github-pat", "masked", "(log)")
    res_tail = K("jl-res-tail", "JSONL: 20k-char tool result, key across "
                 "the tail cut", "akia", "masked", "(log)")
    rbig = ("line " * 700)[:2995] + res_head + " " + "line " * 4000
    rbig = rbig[:20000 - 1003] + res_tail + " " + "line " * 300
    summ = K("jl-summary", "JSONL: tool summary, key past 110 chars",
             "ghp", "masked", "(log)")
    lines = [
        jl_msg("user", "Please fix the deploy", nxt(), w.repo),
        jl_msg("assistant", [{"type": "text", "text": "Found " + K(
            "jl-text", "JSONL: assistant text", "sk-ant", "masked",
            "(log)")}], nxt(), w.repo),
        jl_msg("assistant", [{"type": "thinking", "thinking": "the token " +
                              K("jl-thinking", "JSONL: thinking block",
                                "jwt", "masked", "(log)")}], nxt(), w.repo),
        jl_msg("assistant", [{"type": "tool_use", "id": "tu1",
                              "name": "Bash", "input": {
                                  "command": "export GITHUB_TOKEN=" + K(
                                      "jl-tool-cmd", "JSONL: tool_use "
                                      "command", "ghp", "masked",
                                      "(log)")}}], nxt(), w.repo),
        jl_msg("user", [{"type": "tool_result", "tool_use_id": "tu1",
                         "content": K("jl-result-pem", "JSONL: tool_result "
                                      "PEM", "pem-openssh", "masked",
                                      "(log)")}], nxt(), w.repo),
        jl_msg("assistant", [{"type": "tool_use", "id": "tu2",
                              "name": "Write", "input": {
                                  "file_path": w.repo + "/key.pem",
                                  "content": K("jl-write-pem", "JSONL: Write "
                                               "tool input content",
                                               "pem-ec", "masked",
                                               "(log)")}}], nxt(), w.repo),
        jl_msg("user", [{"type": "tool_result", "tool_use_id": "tu2",
                         "content": "ok"}], nxt(), w.repo),
        jl_msg("assistant", [{"type": "tool_use", "id": "tu3", "name": "Bash",
                              "input": {"command": "head -3 key.pem"}}],
               nxt(), w.repo),
        jl_msg("user", [{"type": "tool_result", "tool_use_id": "tu3",
                         "content": "\n".join(split_lines[:3])}], nxt(),
               w.repo),
        jl_msg("assistant", [{"type": "tool_use", "id": "tu4", "name": "Bash",
                              "input": {"command": "sed -n 4,5p key.pem"}}],
               nxt(), w.repo),
        jl_msg("user", [{"type": "tool_result", "tool_use_id": "tu4",
                         "content": "\n".join(split_lines[3:5])}], nxt(),
               w.repo),
        jl_msg("assistant", [{"type": "tool_use", "id": "tu5", "name": "Bash",
                              "input": {"command": "tail -n +6 key.pem"}}],
               nxt(), w.repo),
        jl_msg("user", [{"type": "tool_result", "tool_use_id": "tu5",
                         "content": "\n".join(split_lines[5:])}], nxt(),
               w.repo),
        jl_msg("user", [{"type": "tool_result", "tool_use_id": "tu6",
                         "content": K("jl-aws", "JSONL: tool_result "
                                      "~/.aws/credentials", "aws-ini", "gap",
                                      "(log)")}], nxt(), w.repo),
        jl_msg("user", [{"type": "tool_result", "tool_use_id": "tu7",
                         "content": "DATABASE_URL=" + K(
                             "jl-dburl", "JSONL: tool_result DATABASE_URL "
                             "user:pass@", "url-userpass", "gap",
                             "(log)")}], nxt(), w.repo),
        jl_msg("user", [{"type": "tool_result", "tool_use_id": "tu8",
                         "content": K("jl-json-pw", "JSONL: tool_result "
                                      "JSON password", "json-password",
                                      "masked", "(log)")}], nxt(), w.repo),
        jl_msg("assistant", [{"type": "text", "text": big}], nxt(), w.repo),
        jl_msg("user", [{"type": "tool_result", "tool_use_id": "tu9",
                         "content": rbig}], nxt(), w.repo),
        jl_msg("assistant", [{"type": "tool_use", "id": "tu10",
                              "name": "Bash", "input": {
                                  "command": "echo " + "a" * 105 + " " +
                                  summ}}], nxt(), w.repo),
    ]
    w.write(jl, "\n".join(lines) + "\n")
    w.pm("task", "add", "s11-tx-jsonl", "JSONL transcript")
    w.pm("run", "start", "s11-tx-jsonl", "--transcript", jl)
    paths["s11-tx-jsonl"] = jl
    f["tx_paths"] = paths
    # (6b) a squad lead's stream-json log (pm squad logs / ps)
    w.pm("squad", "update", "web", "--lead-session", "s11sid")
    sdir = os.path.join(w.home, "squads", PROJECT)
    os.makedirs(sdir, exist_ok=True)
    pem = K("squad-log-pem", "squad lead log: tool_result PEM",
            "pem-openssh", "masked", "(log)")
    lead = [
        {"type": "system", "subtype": "init", "session_id": "s11sid",
         "model": "fake", "permissionMode": "dontAsk"},
        {"type": "assistant", "session_id": "s11sid", "message": {
            "content": [{"type": "text", "text": "use " + K(
                "squad-log-say", "squad lead log: assistant text", "sk-ant",
                "masked", "(log)")}]}},
        {"type": "assistant", "session_id": "s11sid", "message": {
            "content": [{"type": "tool_use", "id": "x1", "name": "Bash",
                         "input": {"command": "gh auth login --with-token " +
                                   K("squad-log-cmd", "squad lead log: "
                                     "tool_use command", "ghp", "masked",
                                     "(log)")}}]}},
        {"type": "user", "session_id": "s11sid", "message": {
            "content": [{"type": "tool_result", "tool_use_id": "x1",
                         "content": pem}]}},
        {"type": "result", "subtype": "success", "session_id": "s11sid",
         "is_error": False, "num_turns": 3, "total_cost_usd": 0.1,
         "result": "done " + K("squad-log-result", "squad lead log: result "
                               "text", "jwt", "masked", "(log)"),
         "permission_denials": []}]
    w.write(os.path.join(sdir, "web-s11sid.jsonl"),
            "\n".join(json.dumps(x) for x in lead) + "\n")
    # (7) a worker through a command runner (its log is the transcript)
    runner = w.write(os.path.join(w.tmp, "runner.py"), RUNNER)
    wk = K("worker-out", "pm worker launch: runner prints a PEM across "
           "line 100", "pem-rsa", "masked", "(log)").split("\n")
    wkh = K("worker-hdr", "pm worker launch: runner prints a header",
            "x-api-key", "masked", "(log)")
    out = w.write(os.path.join(w.inputs, "worker-stdout.txt"),
                  "\n".join(filler(93) + wk + filler(5) + [wkh] +
                            filler(10)) + "\n")
    w.pm("model", "add", "s11-fake", "--provider", "command", "--model-id",
         "fake-1", "--option", "command=" + json.dumps(
             [sys.executable, runner, "{worktree}"]))
    # the model's own key, in the file secret store (set by the user)
    mk = "qa" + rand("s11/model-key", 40)
    w.plants["stored-model-key"] = Plant(
        "stored-model-key", "worker prints a 28-char run of the model's "
        "stored key (no known prefix)", "stored key", mk, [mk[3:31]],
        "masked", "(log)")
    w.run(["model", "set-key", "s11-fake"], agent=False, stdin=mk)
    brief = w.write(os.path.join(w.tmp, "brief.md"), "Do it.\n")
    w.pm("task", "add", "s11-worker", "Worker holder")
    msg = "worker commit " + K("worker-commit", "worker's commit subject "
                               "(git links)", "github-pat", "masked", "(git)")
    w.pm("worker", "launch", "s11-worker", "--model", "s11-fake", "--brief",
         brief, env={"FAKE_S11_OUT": out, "FAKE_S11_MSG": msg})
    end = time.monotonic() + 60
    while time.monotonic() < end:
        rows = w.j("worker", "ps", record=False).get("workers", [])
        row = [r for r in rows if r["slug"] == "s11-worker"]
        if row and row[0]["status"] != "running":
            break
        time.sleep(0.3)
    return f


LIVE_WAIT = 10.6   # transcripts.BLOCK_AGE (10 s): a live block is shown
#                    once pm has seen its last line this long ago


def grow_live(w):
    """The second half of the live key (and a header name ending the
    read)."""
    live, rest, th = w.facts["live"]
    w.write(live, "\n".join(rest + filler(2, 900) + [
        "curl -H Authorization: Bearer"]) + "\n", mode="a")


def grow_live_2(w):
    live, rest, th = w.facts["live"]
    w.write(live, th + "\n" + "\n".join(filler(3, 950)) + "\n", mode="a")


def live_read(w, after=None):
    """Prime the server's index (it notes when it first saw each byte),
    wait past BLOCK_AGE, then read (after the cursor ``after``)."""
    path = "/api/transcript/%s/s11-tx-live" % PROJECT
    q = "?after=" + after if after else ""
    w.api("GET", path + q)
    time.sleep(LIVE_WAIT)
    return w.api("GET", path + q)[1]


# ---------------------------------------------------------------- reading

CLI_READS = (
    ("status",), ("task", "list"), ("task", "list", "--all"), ("next",),
    ("log", "--limit", "1000"), ("inbox", "--limit", "500"),
    ("comment", "list"), ("triage", "list", "--status", "all"),
    ("sprint", "list"), ("sprint", "show"), ("sprint", "updates"),
    ("request", "list"), ("view", "list"), ("model", "list"),
    ("template", "list"), ("squad", "list"), ("orient",), ("stats",),
    ("plugin", "list"), ("prefs", "get"), ("recover",),
)


def read_cli(w):
    """Every read command, with and without --json."""
    slugs = [t["slug"] for t in w.j("task", "list", "--all",
                                    record=False)["tasks"]]
    cmds = list(CLI_READS)
    for s in slugs:
        cmds.append(("task", "show", s))
        cmds.append(("comment", "list", s))
        cmds.append(("run", "list", s))
    for s in w.facts.get("tx_paths", {}).keys() | {"s11-worker", "s11-run"}:
        cmds.append(("run", "transcript", s))
        cmds.append(("run", "transcript", s, "--tail", "1"))
        cmds.append(("run", "transcript", s, "--tail", "2"))
    for rid in w.facts.get("requests", []):
        cmds.append(("request", "show", str(rid)))
    for tid in w.facts.get("triage", []):
        cmds.append(("triage", "show", str(tid)))
    cmds += [("worker", "logs", "s11-worker"),
             ("worker", "logs", "s11-worker", "--raw"),
             ("worker", "logs", "s11-worker", "--lines", "3"),
             ("worker", "ps"), ("model", "show", "s11-model"),
             ("squad", "logs", "web"), ("squad", "logs", "web", "--raw"),
             ("squad", "logs", "web", "--lines", "2"), ("squad", "ps"),
             ("template", "show", "s11-leaky"), ("squad", "show", "web"),
             ("review", "s11-git", "--no-tests"),
             ("review", "s11-worker", "--no-tests"),
             ("freeze", "status")]
    for c in cmds:
        w.run(list(c), env=w.facts.get("assist_env"))
        w.run(["--json"] + list(c), env=w.facts.get("assist_env"))


def read_api(w):
    """Every GET route, the transcript ones paged (limit 1 and 2, every
    page) and tailed."""
    P = PROJECT
    base = ["/api/info", "/api/projects", "/api/projects/" + P,
            "/api/events?project=%s&limit=2000" % P, "/api/events?limit=2000",
            "/api/sprints?project=" + P, "/api/tasks?project=" + P,
            "/api/tasks?project=%s&archived=1" % P, "/api/tasks",
            "/api/comments/" + P, "/api/inbox?project=%s&limit=500" % P,
            "/api/inbox?limit=500", "/api/models", "/api/plugins",
            "/api/prefs", "/api/prefs?project=" + P,
            "/api/projects/%s/qa" % P, "/api/requests?project=" + P,
            "/api/sprint-updates/" + P, "/api/squads?project=" + P,
            "/api/stats?project=" + P, "/api/templates?project=" + P,
            "/api/transcripts/" + P, "/api/triage/" + P,
            "/api/triage/%s?status=all" % P, "/api/views/" + P,
            "/api/favourites/" + P, "/api/widgets/" + P,
            "/api/x/gitlinks/" + P, "/api/build"]
    for path in base:
        w.api("GET", path)
    _, tl = w.api("GET", "/api/tasks?project=%s&archived=1" % P,
                  record=False)
    tasks = tl.get("tasks", []) if isinstance(tl, dict) else []
    for t in tasks:
        s = t["slug"]
        w.api("GET", "/api/tasks/%s/%s?events=500" % (P, s))
        w.api("GET", "/api/comments/%s/%s" % (P, s))
        w.api("GET", "/api/x/gitlinks/%s/%s" % (P, s))
    for name in ("web", "ops"):
        w.api("GET", "/api/squads/%s/%s" % (P, name))
    w.api("GET", "/api/models/s11-model")
    for rid in w.facts.get("requests", []):
        w.api("GET", "/api/requests/%s/%s" % (P, rid))
    for tid in w.facts.get("triage", []):
        w.api("GET", "/api/triage/%s/%s" % (P, tid))
    for s in list(w.facts.get("tx_paths", {})) + ["s11-worker"]:
        read_transcript_pages(w, s)


def read_transcript_pages(w, slug, label=""):
    P = PROJECT
    w.api("GET", "/api/transcript/%s/%s" % (P, slug))
    for n in (1, 2, 3):
        w.api("GET", "/api/transcript/%s/%s?tail=%d" % (P, slug, n))
    for limit in (1, 2):
        after, seen = None, 0
        while seen < 400:
            q = "limit=%d" % limit + ("&after=" + after if after else "")
            _, doc = w.api("GET", "/api/transcript/%s/%s?%s" % (P, slug, q))
            seen += 1
            if not isinstance(doc, dict) or not doc.get("more") or \
                    not doc.get("next") or doc.get("next") == after:
                break
            after = doc["next"]


def read_files(w):
    """Every stored file (archives, state, plugin logs) as outputs."""
    out = []
    for p in w.stored_files():
        try:
            with open(p, "rb") as f:
                data = f.read()
        except OSError:
            continue
        rel = os.path.relpath(p, w.tmp)
        kind = "file"
        if os.path.basename(p) == "secrets.json":
            kind = "keystore"   # the file secret store: where keys belong
        elif "/transcripts/" in p:
            kind = "archive"
        elif ("/requests/" in p or "/squads/" in p) and (
                p.endswith(".jsonl") or p.endswith(".err")):
            kind = "rawlog"   # the assistant's own stream-json and stderr
        elif "/workers/" in p and not p.endswith(".json"):
            kind = "rawlog"
        elif ".pm-worktrees" in p:
            kind = "worktree"
        out.append(("%s: %s" % (kind, rel), data.decode("utf-8", "replace")))
    return out


def read_db(w):
    return [("db-file: pm.db (+wal)", w.db_bytes().decode("latin-1"))] + [
        ("db-%s: %s" % ("events" if lbl.startswith("events.") else "row",
                        lbl), txt) for lbl, txt in w.sql_dump()]


OVERMASK = {
    "sha40": "merged at 41ed06408e468a7365cc628ee038a529f3baa3c6 into main",
    "sha7": "see 41ed064, 9ec9c5e and 0e4e896",
    "uuid": "session 3f2b8c1e-9a4d-4e7b-8c2a-1d5e6f7a8b9c resumed",
    "slug": "a-private-key-split-across-two-transcript-output-blocks-is-"
            "only-masked-in-the-first",
    "words": "The token is refreshed every hour; use Bearer authentication "
             "and an api key from the keychain; the secret is in the vault.",
    "env": "PM_DB=/tmp/x CHECK_JOBS=4 PM_SECRETS=file KEY_RUN=16",
    "sha256": "sha256sum: e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca4"
              "95991b7852b855  empty.txt",
    "b64-image-line": "![logo](data:image/png;base64," +
                      base64.b64encode(hashlib.sha256(b"img").digest() * 40)
                      .decode() + ")",
    "b64-wrapped-76": "\n".join(
        (lambda s: [s[i:i + 76] for i in range(0, len(s), 76)])(
            base64.b64encode(hashlib.sha512(b"logo").digest() * 6).decode())),
    "cert": "\n".join(["-" * 5 + "BEGIN CERTIFICATE" + "-" * 5] +
                      [rand("s11/cert%d" % i, 64, B64) for i in range(6)] +
                      ["-" * 5 + "END CERTIFICATE" + "-" * 5]),
    "ssh-pub": "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI" +
               rand("s11/sshpub", 43, B64) + " qa@example.com",
    "sk-word": "the sk-learn package and task-sk-1 are fine",
    "url": "https://example.com/docs?page=2&sort=desc#tokens",
}


def plant_user_paths(w):
    """What the user types (board API as you, pm in a terminal) is stored
    as typed by design; events must still be masked."""
    f = w.facts
    K = w.key
    w.api("POST", "/api/comments/%s/s11-detail" % PROJECT, {
        "body": "user typed " + K("user-board-comment",
                                  "board API comment as you", "pem-rsa",
                                  "user", "comments.body")})
    w.api("POST", "/api/tasks", {
        "project": PROJECT, "slug": "s11-user-task",
        "title": "user task " + K("user-board-title",
                                  "board API new task title (you)",
                                  "sk-ant", "user", "tasks.title"),
        "detail": "x"})
    w.api("POST", "/api/tasks/%s/s11-upd" % PROJECT, {
        "notes": "user notes " + K("user-board-notes",
                                   "board API edit notes (you)", "akia",
                                   "user", "tasks.notes")})
    st, doc = w.api("POST", "/api/secret-check", {
        "text": "check " + K("secret-check", "POST /api/secret-check",
                             "ghp", "masked", "(never stored)")})
    f["secret_check"] = (st, doc)
    # pm in a terminal, no agent variables: the user, stored as typed
    code, out, err = w.run(
        ["comment", "add", "s11-detail", "--author", "you",
         "typed " + K("user-tty-comment", "pm comment add in a TTY (you)",
                      "sk-proj", "user", "comments.body")],
        agent=False, tty=True, env={"CLAUDECODE": None})
    f["tty_warning"] = err
    # no agent variables and no TTY (a script, a non-Claude runner): an
    # agent, masked
    w.run(["comment", "add", "s11-detail", "piped " + K(
        "noagent-notty-comment", "pm comment add, no PM_AGENT, no TTY",
        "github-pat", "masked", "comments.body")], agent=False,
        env={"CLAUDECODE": None})
    # the same in a TTY but with PM_AGENT set: an agent, masked
    w.run(["comment", "add", "s11-detail", "--author", "you",
           "typed " + K("agent-tty-comment", "pm comment add in a TTY with "
                        "PM_AGENT", "xoxb", "masked", "comments.body")],
          agent=True, tty=True)
    return f


def plant_overmask(w):
    for name, text in OVERMASK.items():
        w.pm("task", "add", "s11-om-" + name, "Ordinary " + name,
             "--detail", text)


def build(w, log=print):
    """Plant everything, read everything. ``w.outputs`` then holds every
    CLI output, API response and server stderr."""
    t0 = time.monotonic()
    w.make_repo()
    plant_text_paths(w)
    log("text paths planted (%.0fs)" % (time.monotonic() - t0))
    plant_name_paths(w)
    plant_git(w)
    plant_overmask(w)
    plant_requests(w)
    log("requests planted (%.0fs)" % (time.monotonic() - t0))
    plant_transcripts(w)
    log("transcripts planted (%.0fs)" % (time.monotonic() - t0))
    w.serve()
    plant_user_paths(w)
    # live reads: the log grows between reads (each more than the 3 s GAP
    # apart, so each part is its own output block), each read after the
    # previous one's cursor
    P = PROJECT
    first = live_read(w)
    w.facts["live_first"] = first
    grow_live(w)
    second = live_read(w, first.get("next") if isinstance(first, dict)
                       else None)
    w.facts["live_second"] = second
    w.run(["run", "transcript", "s11-tx-live", "--tail", "1"])
    w.run(["--json", "run", "transcript", "s11-tx-live", "--tail", "2"])
    grow_live_2(w)
    third = live_read(w, second.get("next") if isinstance(second, dict)
                      else None)
    w.facts["live_third"] = third
    _, w.facts["live_full"] = w.api("GET", "/api/transcript/%s/s11-tx-live"
                                    % P)
    read_transcript_pages(w, "s11-tx-live")
    log("live reads done (%.0fs)" % (time.monotonic() - t0))
    read_api(w)
    log("API read (%.0fs)" % (time.monotonic() - t0))
    # finish runs: archives are written; the JSONL source then goes away
    for s in ("s11-tx-lines", "s11-tx-chars", "s11-tx-hdr", "s11-tx-live",
              "s11-tx-jsonl", "s11-tx-generic"):
        w.run(["run", "finish", s, "--outcome", "ok", "--verdict", "ok"])
    os.remove(w.facts["tx_paths"]["s11-tx-jsonl"])
    w.facts["jsonl_archived"] = w.api(
        "GET", "/api/transcript/%s/s11-tx-jsonl" % P)[1]
    read_transcript_pages(w, "s11-tx-jsonl")
    read_cli(w)
    log("CLI read (%.0fs)" % (time.monotonic() - t0))
    w.facts["doctor"] = w.run(["--json", "doctor", "secrets"])
    w.run(["doctor", "secrets"])
    w.stop_server()
    w.extra = read_files(w) + read_db(w)
    log("files and DB read (%.0fs)" % (time.monotonic() - t0))
    return w


CHECKED_KINDS = ("cli", "cli --json", "api", "db-file", "db-row",
                 "db-events", "archive", "file", "server stdout+stderr")


def leaks(w, pl, kinds=CHECKED_KINDS):
    """``{kind: [labels]}`` of the locations (of ``kinds``) holding a probe
    of plant ``pl``."""
    found = {}
    for label, text in list(w.outputs) + list(getattr(w, "extra", [])):
        kind = label.split(":", 1)[0]
        if kind in kinds and pl.probes and any(p in text for p in pl.probes):
            found.setdefault(kind, []).append(label)
    return found


def leak_matrix(w, extra):
    out = {}
    texts = list(w.outputs) + list(extra)
    for pid, pl in sorted(w.plants.items()):
        found = {}
        for label, text in texts:
            if pl.probes and any(p in text for p in pl.probes):
                found.setdefault(label.split(":", 1)[0], []).append(label)
        out[pid] = found
    return out


SHORT = {"cli": "CLI", "cli --json": "CLI json", "api": "API",
         "db-file": "DB bytes", "db-row": "DB rows", "db-events": "events",
         "archive": "archive", "file": "files",
         "server stdout+stderr": "server log"}


def markdown(w, known=None):
    """The report's table: one row per plant, where it leaked."""
    rows = ["| # | Path | Variant | Expect | Stored in | Result (where "
            "found) |", "| --- | --- | --- | --- | --- | --- |"]
    for i, (pid, pl) in enumerate(sorted(w.plants.items()), 1):
        found = leaks(w, pl)
        if pl.expect == "user":
            ev = leaks(w, pl, kinds=("db-events",))
            res = ("stored as typed (by design); events: %s"
                   % ("LEAK" if ev else "masked"))
        elif found:
            res = "**LEAK**: " + ", ".join(SHORT.get(k, k)
                                           for k in sorted(found))
        else:
            res = "masked everywhere"
        rows.append("| %d | %s | %s | %s | %s | %s |" % (
            i, pl.path.replace("|", "/"), pl.variant, pl.expect,
            pl.where, res))
    return "\n".join(rows)


def main(argv):
    """Build a world, print ``{plant: {kind: [labels]}}`` (leaks only) and
    the failed commands; ``--keep`` leaves the temp dir."""
    w = World()
    try:
        build(w, log=lambda m: print(m, file=sys.stderr))
        out = {"tmp": w.tmp, "leaks": {}, "errors": [], "expect": {}}
        for pid, pl in sorted(w.plants.items()):
            found = leaks(w, pl)
            out["expect"][pid] = pl.expect
            if found:
                out["leaks"][pid] = {k: v[:6] for k, v in found.items()}
        out["errors"] = [(lbl, txt[-400:]) for lbl, txt in w.outputs
                         if lbl.startswith("cli") and "error" in txt]
        out["facts"] = {k: v for k, v in w.facts.items()
                        if k in ("tty_warning", "secret_check",
                                 "freeze_installed")}
        if "--md" in argv:
            print(markdown(w))
        else:
            json.dump(out, sys.stdout, indent=1, default=str)
    finally:
        if "--keep" not in argv:
            w.cleanup()


if __name__ == "__main__":
    main(sys.argv[1:])
