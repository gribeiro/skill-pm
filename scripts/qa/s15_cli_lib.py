"""Helpers for tests/qa/test_cli_s15.py and tests/qa/test_security_s15.py
(qa-s15-cli-security, QA of Sprints 15 and 17 on main).

* :class:`World15`: a throwaway pm world (``s11.World``: temp ``PM_DB``,
  ``PM_HOME``, ``HOME``, ``PM_SECRETS=file``, a git repo ``demo``) with
  no host marker, plus racing ``bin/pm`` processes (:meth:`World15.race`)
  and a fake runner for squad leads and workers (never a real model).
* :class:`CpuLoad`: bounded busy processes (killed on exit, and each one
  stops by itself after its deadline).
* :func:`tree_at`: a commit's ``pmtool``/``bin`` extracted with ``git
  archive`` into a temp dir (no worktree, nothing written to the repo),
  for comparing an unbatched build with main (scripts/qa/s15_batch_capture.py).
* :func:`parse_like_main`: what ``cli._main`` does with a command line up to
  running the command, with the lazy parser or a full build, never running
  it; :func:`full_pm_argv`: ``bin/pm`` forced to build every parser.
* Value generators for the masking pass (:func:`gen_cases15`,
  :func:`form_cases`), built at run time from fragments
  (``s11_secrets_lib.rand``/``make``): no full key literal in any file.

Safety: every path is a temp dir; the real DBs (~/.skillpm/pm.db, ~/.servicepm/pm.db
and the frozen ~/.claude/pm/pm.db) and their folders are refused; servers run on
port 0 only; the Keychain is never used (``PM_SECRETS=file``). Standard
library only.
"""

import base64
import io
import json
import os
import re
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import s11_secrets_lib as s11  # noqa: E402
import s14_hosts_lib as s14  # noqa: E402

PM = os.path.join(ROOT, "bin", "pm")
CAPTURE = os.path.join(HERE, "s15_batch_capture.py")
REAL_HOMES = tuple(os.path.realpath(os.path.expanduser(p)) for p in (
    "~/.skillpm", "~/.servicepm", "~/.claude/pm"))
REAL_DB = s11.REAL_DB

# The merge of db-batch-task-reads and the main commit before it.
BATCH_MERGE = "3f97b4b"
BEFORE_BATCH = "3f97b4b^1"


def refuse_real(path):
    """Raise if ``path`` is (inside) a real pm home or DB."""
    p = os.path.realpath(path)
    if p in REAL_DB or any(p == h or p.startswith(h + os.sep)
                           for h in REAL_HOMES):
        raise RuntimeError("refusing a real pm path: %s" % p)
    return p


# ------------------------------------------------------------ fake runner

FAKE_RUNNER = r'''#!%(python)s
"""QA S15 fake runner (claude for squad leads, a command model for
workers): records its pid and argv, prints a little stream-json, then
waits until killed or QA_FAKE_SECONDS pass (never more)."""
import json, os, sys, time
rec = os.environ.get("QA_FAKE_RECORD")
if rec:
    with open(rec, "a") as f:
        f.write(json.dumps({"pid": os.getpid(), "argv": sys.argv[1:],
                            "cwd": os.getcwd()}) + "\n")
sid = "qa15-%%d" %% os.getpid()
print(json.dumps({"type": "system", "subtype": "init",
                  "session_id": sid}), flush=True)
end = time.time() + float(os.environ.get("QA_FAKE_SECONDS", "40"))
while time.time() < end:
    time.sleep(0.2)
print(json.dumps({"type": "result", "subtype": "success",
                  "session_id": sid, "is_error": False, "result": "ok"}),
      flush=True)
'''

LOSER_TEXTS = ("is already running", "is being launched by another pm "
               "process", "was launched by another pm process meanwhile",
               "nothing was started, try again", "has an unfinished run")


class World15(s14.World14):
    """``World14`` (no host marker) with a fake runner and races."""

    def __init__(self, prefix="qa-s15-cli-"):
        super().__init__(prefix=prefix)
        refuse_real(self.db)
        refuse_real(self.home)
        self.fake = os.path.join(self.tmp, "bin", "qa15-fake-runner")
        with open(self.fake, "w") as f:
            f.write(FAKE_RUNNER % {"python": sys.executable})
        os.chmod(self.fake, 0o755)
        self.record = os.path.join(self.tmp, "fake-record.jsonl")
        self.env.update({"PM_CLAUDE_BIN": self.fake, "PM_CODEX_BIN": self.fake,
                         "QA_FAKE_RECORD": self.record,
                         "QA_FAKE_SECONDS": "40", "COLUMNS": "100"})
        self.pids = set()

    def cleanup(self):
        self.kill_runners()
        super().cleanup()

    # ---- the fake runner's processes
    def records(self):
        try:
            with open(self.record) as f:
                return [json.loads(x) for x in f if x.strip()]
        except FileNotFoundError:
            return []

    def kill_runners(self):
        """SIGKILL every fake runner this world started (by the pids they
        recorded, and each one's process group)."""
        for r in self.records():
            self.pids.add(r["pid"])
        for pid in list(self.pids):
            for kill in (lambda: os.killpg(pid, signal.SIGKILL),
                         lambda: os.kill(pid, signal.SIGKILL)):
                try:
                    kill()
                except (ProcessLookupError, PermissionError, OSError):
                    pass
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and any(
                pid_alive(p) for p in self.pids):
            time.sleep(0.05)

    def wait_records(self, n, timeout=20):
        end = time.monotonic() + timeout
        while time.monotonic() < end and len(self.records()) < n:
            time.sleep(0.05)
        return self.records()

    # ---- racing bin/pm
    def race(self, argvs, env=None, envs=None, timeout=180):
        """Start one ``bin/pm`` per argv at once (all spawned before any is
        waited on); ``[(rc, stdout, stderr)]``. ``envs``: one dict of extra
        variables per argv."""
        procs = []
        for i, av in enumerate(argvs):
            e = dict(self.env)
            e.update(env or {})
            e.update((envs or [{}] * len(argvs))[i])
            procs.append(subprocess.Popen(
                [sys.executable, PM] + [str(a) for a in av], cwd=self.repo,
                env=e, text=True, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE))
        out = []
        for p in procs:
            try:
                o, er = p.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                p.kill()
                o, er = p.communicate()
            out.append((p.returncode, o, er))
        return out

    # ---- the DB, read only through sqlite (never the real one)
    def sql(self, query, args=()):
        conn = sqlite3.connect(refuse_real(self.db), timeout=30)
        try:
            return conn.execute(query, args).fetchall()
        finally:
            conn.close()

    def sql_write(self, query, args=()):
        conn = sqlite3.connect(refuse_real(self.db), timeout=30)
        try:
            with conn:
                conn.execute(query, args)
        finally:
            conn.close()

    def events(self, kinds=None):
        rows = self.sql("SELECT id, kind, task_id, data FROM events "
                        "ORDER BY id")
        return [r for r in rows if kinds is None or r[1] in kinds]

    def claims(self):
        return self.sql("SELECT key, value FROM prefs WHERE key LIKE "
                        "'launch.%'")


def pid_alive(pid):
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except (PermissionError, OSError, ValueError):
        return True
    return True


def dead_pid():
    """A pid that no longer exists (a child that has exited and been
    reaped)."""
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


class CpuLoad:
    """``with CpuLoad(n, seconds):`` ``n`` busy Python processes; each
    stops by itself after ``seconds`` and all are killed when the block
    ends. Never more than ``n`` and never longer than ``seconds``."""

    def __init__(self, n=None, seconds=60):
        self.n = n or max(2, (os.cpu_count() or 4))
        self.seconds = seconds
        self.procs = []

    def __enter__(self):
        code = ("import time\nend=time.time()+%f\nx=0\n"
                "while time.time()<end:\n x+=1\n" % self.seconds)
        self.procs = [subprocess.Popen([sys.executable, "-c", code],
                                       stdin=subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL)
                      for _ in range(self.n)]
        return self

    def __exit__(self, *exc):
        for p in self.procs:
            try:
                p.kill()
            except OSError:
                pass
        for p in self.procs:
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass
        self.procs = []
        return False


# ------------------------------------------------------------ old builds

def git(*argv, cwd=ROOT, binary=False):
    p = subprocess.run(["git", "-C", cwd] + list(argv), capture_output=True,
                       timeout=120)
    if p.returncode:
        raise RuntimeError("git %s: %s" % (" ".join(argv),
                                           p.stderr.decode("utf-8",
                                                           "replace")))
    return p.stdout if binary else p.stdout.decode("utf-8")


def tree_at(rev, dest):
    """``pmtool`` and ``bin`` of commit ``rev`` extracted into ``dest``
    (``git archive``: no worktree, the repository is only read)."""
    refuse_real(dest)
    data = git("archive", "--format=tar", rev, "pmtool", "bin", binary=True)
    with tarfile.open(fileobj=io.BytesIO(data)) as tf:
        tf.extractall(dest, filter="data")
    return dest


def fixture_source(rev=BATCH_MERGE):
    """tests/batch_reads_fixture.py as db-batch-task-reads merged it."""
    return git("show", "%s:tests/batch_reads_fixture.py" % rev)


def capture_run(tree, *argv, timeout=600):
    """Run scripts/qa/s15_batch_capture.py with ``tree``'s pmtool."""
    env = {k: v for k, v in os.environ.items()
           if k not in ("PM_DB", "PM_HOME", "PM_AGENT", "CLAUDECODE",
                        "PYTHONPATH")}
    p = subprocess.run([sys.executable, CAPTURE, tree] + list(argv),
                       capture_output=True, text=True, timeout=timeout,
                       env=env, cwd=tree)
    if p.returncode:
        raise RuntimeError("capture %s %s failed:\n%s%s" % (
            tree, argv[:1], p.stdout[-3000:], p.stderr[-3000:]))
    return json.loads(p.stdout.strip().splitlines()[-1])


def json_projection(old, new):
    """``new`` restricted to the keys ``old`` has (dicts, recursively;
    lists element by element): what main added since is left out, what it
    changed or dropped is kept."""
    if isinstance(old, dict) and isinstance(new, dict):
        return {k: json_projection(old[k], new[k]) if k in new else
                "<missing>" for k in old}
    if isinstance(old, list) and isinstance(new, list) and \
            len(old) == len(new):
        return [json_projection(a, b) for a, b in zip(old, new)]
    return new


def body_json(text):
    """The JSON of a captured output (``"200\\n{...}"`` or
    ``"rc=0\\n{...}"``)."""
    head, _, rest = text.partition("\n")
    try:
        return head, json.loads(rest)
    except ValueError:
        return head, None


# ------------------------------------------------------------ the parser

def parse_like_main(argv, full=False):
    """``(code, stdout, stderr)`` of ``cli._main`` for ``argv`` up to the
    point it would run the command (``code`` None: it parsed), with the
    lazy parser (and its fallback) or, ``full``, every parser built."""
    import contextlib
    from pmtool import cli, lazy_parser
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            if full:
                p = cli.build_parser(argv)
                p.parse_args(argv)
            else:
                p = cli.build_parser(argv, lazy=True)
                a = p.parse_args(argv)
                if getattr(a, lazy_parser.STUB, False):
                    p = cli.build_parser(argv)
                    p.parse_args(argv)
            code = None
        except cli._UsageError as e:
            code = cli._fail(e.args[0], "--json" in argv, usage=e.args[1])
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 0
    return code, out.getvalue(), err.getvalue()


# bin/pm with every parser built (cli.build_parser's lazy flag ignored):
# the reference the lazy parser must equal. ``defer`` (the plugins whose
# mounting waits, 2d1c0b4) is passed on as main gives it.
_FULL_PM = (
    "import sys; sys.path.insert(0, %r)\n"
    "from pmtool import cli\n"
    "_b = cli.build_parser\n"
    "def _full(argv=None, plugins=True, lazy=False, defer=None):\n"
    "    return _b(argv, plugins=plugins, defer=defer)\n"
    "cli.build_parser = _full\n"
    "sys.exit(cli.main(sys.argv[1:]))\n" % ROOT)


def full_pm_argv():
    return [sys.executable, "-c", _FULL_PM]


def lazy_pm_argv():
    return [sys.executable, PM]


QA_PLUGIN = '''
def setup(api):
    def cmd(ctx, args):
        return {"n": args.n}, "qa15 %s" % args.n

    def configure(parser):
        parser.epilog = "QA S15 epilog: set on the parser object"
        g = parser.add_argument_group("qa options")
        g.add_argument("--n", type=int, default=1, help="a number")
        m = parser.add_mutually_exclusive_group()
        m.add_argument("--fast", action="store_true")
        m.add_argument("--slow", action="store_true")
        parser.add_argument("mode", choices=["a", "b"], nargs="?")
    api.command("qa15", cmd, "QA S15 plugin command", configure=configure)
'''


def make_qa_plugin(base):
    """A user plugin ``qa15`` whose configure hook sets ``epilog`` on the
    parser (the lazy recorder can't model it: a full build)."""
    root = os.path.join(base, "qa15")
    os.makedirs(root, exist_ok=True)
    with open(os.path.join(root, "pm-plugin.json"), "w") as f:
        json.dump({"manifest": 1, "name": "qa15", "version": "1.0.0",
                   "description": "QA S15 parser plugin", "pm": ">=0.1",
                   "api": 1, "entry": "plugin.py",
                   "provides": {"commands": ["qa15"]}}, f)
    with open(os.path.join(root, "plugin.py"), "w") as f:
        f.write(QA_PLUGIN)
    return root


# ------------------------------------------------------------ usage errors

def usage_line(text):
    """The ``pm: error:`` line of a usage error's output."""
    for line in text.splitlines():
        if line.startswith("pm: error:"):
            return line
    return ""


# Ordinary values a person types under a mistyped or unknown flag: none
# looks generated (mask_rules.random_value is False for each).
ORDINARY = ("Sprint 15", "worker", "frontend", "qa-s15-cli-security",
            "Fix the login page", "2026-11-28", "main", "P1", "in progress",
            "pm/qa-s15-cli-security", "Sprint 15, Sprint 16", "done")


def generated_values():
    """Values that look generated: must be masked in a usage error."""
    k, kp = s11.make("sk-ant", "s15/usage-key")
    return {"provider-key": (k, kp),
            "generated-24": (s11.rand("s15/usage-gen24", 24),) * 2,
            "symbols-20": (s14.gen_password("s15-usage-sym", 20, "!@#$%^&*"),)
            * 2}


# ------------------------------------------------------------ masking pass

PW = "pass" + "word"


def gen_cases15(n=200, lengths=(12, 16, 24, 32)):
    """``[(id, text, value, alphabet, form, length)]``: Sprint 14's forms
    (s14.GEN_FORMS) and alphabets, ``n`` values per alphabet and length
    (Sprint 14: 40 at 20 characters). Values come from :func:`s11.rand`
    with s14's alphabets; unlike s14's sample, nothing forces a digit into
    them (s11.rand does that only for its own three alphabets)."""
    out = []
    for length in lengths:
        for aname, alpha in s14.GEN_ALPHABETS.items():
            for i in range(n):
                v = s11.rand("s15/adv/%d/%s/%d" % (length, aname, i), length,
                             alpha)
                for fname, tmpl in s14.GEN_FORMS.items():
                    q = s14._QUOTE_OF.get(fname)
                    if q and (q in v or "\\" in v):
                        continue
                    t = tmpl.replace("{{", "{").replace("}}", "}")
                    if fname == "json":
                        t = t.replace("{v}", s14.json_escape(v))
                    else:
                        t = t.replace("{v}", v)
                    out.append(("%s/%s/%d/%d" % (fname, aname, length, i), t,
                                v, aname, fname, length))
    return out


_NEXT_ASSIGN = re.compile(r"[&;,|][A-Za-z_][A-Za-z0-9_.\-]{0,64}=")
_PORTLIKE = re.compile(r"[0-9]{1,5}[/?#]")
_AT_WORD_END = re.compile(r"@[A-Za-z0-9._\-]{1,253}(?::[0-9]{1,5})?[/?#]")


def cause15(v, form):
    """Why ``v`` in ``form`` was kept (a guess, for grouping): the classes
    the report counts."""
    from pmtool import mask_rules
    if form == "url":
        if _PORTLIKE.match(v):
            return "url-digits-then-slash"
        if "@" in v and _AT_WORD_END.search(v + "/"):
            return "url-at-word-then-slash"
        if any(c in v for c in "<>\"'`"):
            return "url-quote-or-angle"       # s14 limit
        return "url-other"
    if _NEXT_ASSIGN.search(v):
        return "next-assign-shape"
    if not mask_rules.random_value(v):
        if v.isalpha():
            return "letters-only"
        return "not-random-by-rule"
    if form in ("env", "yaml", "flag-eq", "flag-sp"):
        if mask_rules._CALL.match(v):
            return "read-as-code"          # o(0PNQ..., tDtQ[...
        if mask_rules._REGEX.search(v):
            return "read-as-regex"         # ...\w..., {2,3}
        if v[0] in "\"'`([{<":
            return "quote-or-bracket-start"
        return "unquoted-trimmed"          # judged under 12 once cut
    return "other"


def kept15(v, got, floor=8):
    return s14.full_leak(v, got) or bool(s14.longest_kept(v, got, floor))


def b64(s):
    return base64.b64encode(s.encode()).decode()


def form_cases():
    """New forms (not in Sprint 14's pass): ``{id: (text, probes, bug)}``;
    ``bug`` is the slug key in test_security_s15 (None: must pass)."""
    v = s11.rand("s15/forms/a", 20)
    sym = s11.rand("s15/forms/sym", 24, s11.ALNUM + "!@#$%^&*") + "9"
    auth = b64("admin:" + v)
    acct = s11.rand("s15/forms/az", 86, s11.B64) + "=="
    wp = s11.rand("s15/forms/wp", 64, s11.ALNUM + "!@#$%^&*()-_[]{}<>~+=,.;:"
                  "/?|").replace("'", "x")
    P, U = PW, PW.upper()
    K = "KEY"
    c = {}

    def add(cid, text, probes, bug):
        c[cid] = (text, probes, bug)
    # names the text masker doesn't know
    add("name-db-pw", "DB_PW=" + v, [v], "names")
    add("name-flag-pw", "tool --pw " + v + " -h db", [v], "names")
    add("name-sshpass", "SSH" + "PASS=" + v + " sshpass -e ssh host", [v],
        "names")
    add("name-docker-auth", '{"auths": {"https://index.docker.io/v1/": '
        '{"auth": "%s"}}}' % auth, [auth], "names")
    add("name-npmrc-auth", "_auth=" + auth, [auth], "names")
    add("name-azure-accountkey", "DefaultEndpointsProtocol=https;"
        "AccountName=qa;Account" + K.title() + "=" + acct +
        ";EndpointSuffix=core.windows.net", [acct[4:30]], "names")
    add("name-wp-auth-key", "define('AUTH_" + K + "', '" + wp + "');",
        [wp[:20], wp[-20:]], "names")
    add("name-wp-salt", "define('NONCE_SALT', '" + wp + "');",
        [wp[:20], wp[-20:]], "names")
    add("name-hmac-key", "HMAC_" + K + "=" + v, [v], "names")
    add("name-redis-cli-a", "redis-cli -h cache -a " + v + " ping", [v],
        "names")
    # value forms after a known name
    add("form-dockerfile-env-space", "ENV DB_" + U + " " + v, [v], "forms")
    add("form-yaml-block", "  " + P + ": |\n    " + v + "\n", [v], "forms")
    add("form-yaml-folded", "  " + P + ": >-\n    " + v + "\n", [v], "forms")
    add("form-yaml-tag", "  " + P + ": !!str " + v, [v], "forms")
    add("form-yaml-anchor", "  " + P + ": &pw " + v, [v], "forms")
    add("form-arrow", P + " -> " + v, [v], "forms")
    add("form-sql-identified-by", "CREATE USER app IDENTIFIED BY '" + v +
        "';", [v], "forms")
    add("form-gh-secret-body", "gh secret set DB_" + U + " --body " + v,
        [v], "forms")
    add("form-prose-is", "The database " + P + " is " + v + " for now",
        [v], "forms")
    add("form-odbc-braces", "Driver={ODBC Driver 18};Server=db;UID=sa;"
        "PWD={" + sym + "};", [sym], "forms")
    # URL ends
    add("url-escaped-json-no-port", '{\\"url\\":\\"redis://:' + v +
        '@cache.internal\\"}', [v], "url-end")
    add("url-markdown-table-cell", "|postgres://app:" + v +
        "@db.internal|ok|", [v], "url-end")
    # passing: forms the reader handles (regression guards)
    add("ok-basic-header", "Authori" + "zation: Basic " + auth, [auth], None)
    add("ok-openssl-passin", "openssl rsa -in k.pem -passin pass:" + v, [v],
        None)
    add("ok-powershell-env", "$env:DB_" + U + ' = "' + v + '"', [v], None)
    add("ok-jdbc-semicolon", "jdbc:sqlserver://db:1433;user=sa;" + P + "=" +
        v + ";", [v], None)
    add("ok-escaped-json-url-port", '\\"postgres://app:' + v +
        '@db.internal:5432/app\\"', [v], None)
    add("ok-fullwidth-equals", U + "\uff1d" + v, [v], None)
    add("ok-dsn-kv", "host=db user=app " + P + "=" + v + " dbname=app", [v],
        None)
    add("ok-git-credential", "protocol=https\nhost=github.com\nusername=app"
        "\n" + P + "=" + v, [v], None)
    add("ok-x-auth-token", "X-Auth-" + "Token: " + v, [v], None)
    add("ok-sql-with-password", "ALTER USER app WITH " + U + " '" + v + "';",
        [v], None)
    add("ok-mongo-shell", 'db.createUser({user: "app", pwd: "' + v +
        '", roles: []})', [v], None)
    add("ok-netrc-default", "default login app " + P + " " + v, [v], None)
    # one value per case, so a case planted through pm can't be found by
    # another case's probes
    out = {}
    for cid, (text, probes, bug) in c.items():
        nv = s11.rand("s15/forms/" + cid, 20)
        nwp = s11.rand("s15/forms/wp/" + cid, 64, s11.ALNUM +
                       "!@#$%^&*()-_[]{}<>~+=,.;:/?|").replace("'", "x")
        swap = ((auth, b64("admin:" + nv)), (v, nv), (wp, nwp))

        def sub(s):
            for a, b in swap:
                s = s.replace(a, b)
            return s
        def subp(p):
            if p == wp[:20]:
                return nwp[:20]
            if p == wp[-20:]:
                return nwp[-20:]
            return sub(p)
        out[cid] = (sub(text), [subp(p) for p in probes], bug)
    return out


# Positional values with no name at all: limits (QA judgement), counted.
def nameless_cases():
    v = s11.rand("s15/forms/nameless", 20)
    return {"pgpass": "db.internal:5432:app:admin:" + v,
            "htpasswd-b": "htpasswd -b -c .htpasswd admin " + v,
            "keyring-set": "keyring set system app " + v,
            "smbclient-percent": "smbclient //srv/share -U admin%" + v,
            "securestring": 'ConvertTo-SecureString "' + v +
                            '" -AsPlainText -Force'}, v
