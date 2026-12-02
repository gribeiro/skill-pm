"""QA Sprint 14 (qa-s14-hosts-security): helpers for the host integrations
(Antigravity, PR #1, merge 1826ef5; Codex, PR #2, merge 8a2fb98) and the
masking re-test.

Used by tests/qa/test_hosts_s14.py and tests/qa/test_security_s14.py;
``python3 scripts/qa/s14_hosts_lib.py markers|install|usage`` prints the
agent-marker matrix, the install.sh flag matrix or the usage-error matrix.

* :class:`World14`: an ``s11_secrets_lib.World`` (temp ``PM_DB``,
  ``PM_HOME``, ``HOME``, a git repo) whose environment has **every** host
  marker removed (``CLAUDECODE``, ``CLAUDE_CODE_*``, ``ANTIGRAVITY_*``,
  ``CODEX_*``, ``PM_AGENT``) and no ``PM_PLUGIN_TRUST``: each run says which
  markers it sets. ``run14(..., tty=True)`` gives pm a terminal on stdin,
  ``pty=True`` on stdin and stdout (the plugin trust check needs both).
* :class:`InstallBox`: runs ``install.sh`` with a temp ``HOME`` and a
  ``PATH`` of system folders only; ``tree()`` lists what landed under it;
  :func:`real_home_snapshot` reads (never writes) the real home's install
  folders so a test can say nothing changed there.
* planted secrets are built at run time from fragments
  (``s11_secrets_lib.make``/``rand``), never written whole in a file.

Standard library only. Never touches the real DB, the real HOME's install
or the live board.
"""

import json
import os
import pwd
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))))
for _p in (ROOT, os.path.join(ROOT, "scripts", "qa")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import s11_secrets_lib as s11  # noqa: E402
from s15_standalone_lib import FORCE  # noqa: E402  (install.sh --force in a worktree)

PM = os.path.join(ROOT, "bin", "pm")
INSTALL = os.path.join(ROOT, "install.sh")
rand, make = s11.rand, s11.make

# ------------------------------------------------------------ host markers

# What pmtool reads (text_mask.agent_env, plugin_trust.HOST_AGENT_ENVS and
# AGENT_ENV): grep CLAUDECODE|ANTIGRAVITY|CODEX_|PM_AGENT pmtool/.
MARKERS = ("PM_AGENT", "CLAUDECODE", "ANTIGRAVITY_AGENT", "CODEX_THREAD_ID")
# A value each host really sets (Claude Code: CLAUDECODE=1; Codex: a thread
# UUID; pm itself: PM_AGENT=1 or a name).
REAL_VALUE = {"PM_AGENT": "1", "CLAUDECODE": "1", "ANTIGRAVITY_AGENT": "1",
              "CODEX_THREAD_ID": "0199a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b"}
# form -> value (None: unset). The code tests the value's truth
# (os.environ.get(name)), so any non-empty string counts, "0" too.
FORMS = {"real": None, "one": "1", "zero": "0", "space": " ",
         "false": "false", "empty": "", "unset": None}
AGENT_FORMS = ("real", "one", "zero", "space", "false")
USER_FORMS = ("empty", "unset")

# Session variables the hosts set that are *not* markers (squad_runtime
# drops them from child processes, nothing reads them as "an agent").
LOOKALIKES = {"CLAUDE_CODE_ENTRYPOINT": "cli",
              "CLAUDE_CODE_SESSION_ID": "3f2a9c1e-7b4d-4e8a-9f10-2c3d4e5f6a7b",
              "ANTIGRAVITY_CONVERSATION_ID": "conv-1",
              "ANTIGRAVITY_APP_DATA_DIR": "/tmp/agy-data",
              "CODEX_SESSION_ID": "0199a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b",
              "CODEX_TOOL_CALL_ID": "call_1",
              "CODEX_SANDBOX": "seatbelt"}

HOST_PREFIXES = ("CLAUDE_CODE_", "ANTIGRAVITY_", "CODEX_")
_DROP = {"CLAUDECODE", "PM_AGENT", "PM_PLUGIN_TRUST", "PM_NO_PLUGINS",
         "PM_DB", "PM_HOME", "PM_TRANSCRIPT_ROOTS", "PM_CLAUDE_BIN",
         "CLAUDE_PID"}


def host_free(env):
    """``env`` without any host marker or host session variable."""
    return {k: v for k, v in env.items()
            if k not in _DROP and not k.startswith(HOST_PREFIXES)}


def marker_env(marker, form):
    """``{marker: value}`` for ``form`` (None value: unset)."""
    if form == "real":
        return {marker: REAL_VALUE[marker]}
    return {marker: FORMS[form]}


def is_agent_form(form):
    return form in AGENT_FORMS


# ------------------------------------------------------------ pty runner

def run_pty(argv, env, cwd, stdin_tty=True, timeout=120):
    """Run ``bin/pm argv`` with stdout (and stdin if ``stdin_tty``) on a
    pseudo-terminal: ``(code, terminal_output, stderr)``."""
    master, slave = os.openpty()
    errf = tempfile.TemporaryFile()
    try:
        p = subprocess.Popen(
            [sys.executable, PM] + [str(a) for a in argv], cwd=cwd, env=env,
            stdin=slave if stdin_tty else subprocess.DEVNULL, stdout=slave,
            stderr=errf)
        os.close(slave)
        slave = None
        chunks, deadline = [], time.monotonic() + timeout
        while True:
            r, _, _ = select.select([master], [], [], 0.2)
            if r:
                try:
                    data = os.read(master, 65536)
                except OSError:
                    data = b""
                if not data:
                    break
                chunks.append(data)
                continue
            if p.poll() is not None:
                break
            if time.monotonic() > deadline:
                p.kill()
                break
        code = p.wait(timeout=30)
        errf.seek(0)
        err = errf.read().decode("utf-8", "replace")
        out = b"".join(chunks).decode("utf-8", "replace").replace("\r\n",
                                                                  "\n")
        return code, out, err
    finally:
        os.close(master)
        if slave is not None:
            os.close(slave)
        errf.close()


# ------------------------------------------------------------ world

class World14(s11.World):
    """``s11.World`` with every host marker removed from its environment
    (and no ``PM_PLUGIN_TRUST``); each run sets its own markers."""

    def __init__(self, prefix="qa-s14-"):
        super().__init__(prefix=prefix)
        keep = {k: self.env[k] for k in ("PM_DB", "PM_HOME", "PM_CLAUDE_BIN")}
        self.env = host_free(self.env)
        self.env.update(keep)
        self.env["PATH"] = os.environ.get("PATH", "/usr/bin:/bin")

    def run14(self, argv, markers=None, tty=False, pty=False, trust=False,
              stdin=None, record=True, cwd=None):
        """``(code, stdout, stderr)``. ``markers``: ``{name: value or
        None}``; ``tty``: stdin a terminal; ``pty``: stdin and stdout
        terminals (stdout and the terminal's echo come back together);
        ``trust``: ``PM_PLUGIN_TRUST=1``."""
        over = dict(markers or {})
        if trust:
            over["PM_PLUGIN_TRUST"] = "1"
        if pty:
            e = dict(self.env)
            for k, v in over.items():
                if v is None:
                    e.pop(k, None)
                else:
                    e[k] = v
            code, out, err = run_pty(argv, e, cwd or self.repo)
            if record:
                self.outputs.append(("pty: pm " + " ".join(map(str, argv))[:80],
                                     out + "\n" + err))
            return code, out, err
        return self.run(argv, agent=False, env=over, tty=tty, stdin=stdin,
                        record=record, cwd=cwd)

    def where(self, probes):
        """Where a probe is in the DB (rows by table.column, the raw files
        pm.db/-wal/-shm)."""
        out = [lbl for lbl, t in self.sql_dump()
               if any(p in t for p in probes)]
        raw = self.db_bytes().decode("latin-1")
        if any(p in raw for p in probes):
            out.append("db-file")
        return out

    def files_with(self, probes, skip=()):
        """Files under the pm home and temp HOME holding a probe."""
        out = []
        for path in self.stored_files(skip=skip):
            try:
                with open(path, "rb") as f:
                    data = f.read().decode("utf-8", "replace")
            except OSError:
                continue
            if any(p in data for p in probes):
                out.append(os.path.relpath(path, self.tmp))
        return out

    def make_plugin(self, name, base=None):
        """A minimal plugin directory (manifest only, no code)."""
        base = base or os.path.join(self.tmp, "plugin-src")
        root = os.path.join(base, name)
        os.makedirs(root, exist_ok=True)
        with open(os.path.join(root, "pm-plugin.json"), "w") as f:
            json.dump({"manifest": 1, "name": name, "version": "1.0.0",
                       "description": "QA S14 plugin " + name,
                       "pm": ">=0.1", "api": 1}, f)
        return root

    def plugin_state(self, name):
        """``(installed in the user dir, enabled)`` from pm plugin list."""
        code, out, _ = self.run14(["--json", "plugin", "list"], record=False)
        data = json.loads(out)
        udir = data.get("user_dir") or ""
        installed = os.path.isdir(os.path.join(udir, name))
        enabled = any(p.get("name") == name and p.get("enabled")
                      for p in data.get("plugins") or [])
        return installed, enabled


# ------------------------------------------------------------ install.sh

TARGETS = {"codex": (".agents", "skills", "pm"),
           "claude": (".claude", "skills", "pm"),
           "antigravity": (".gemini", "config", "plugins", "skillpm"),
           "cli": (".local", "bin", "pm")}
SOURCES = {"codex": os.path.join(ROOT, "skills", "pm"),
           "claude": os.path.join(ROOT, "skills", "pm"),
           "antigravity": ROOT,
           "cli": os.path.join(ROOT, "bin", "pm")}
# Since standalone-home (b068eda) install.sh makes one install,
# ~/.skillpm/app -> this checkout (~/.servicepm/app before skillpm-home),
# and each target links into it (so a target's link text is under the temp
# HOME; its realpath is still SOURCES).
APP = (".skillpm", "app")
APP_REL = {"codex": ("skills", "pm"), "claude": ("skills", "pm"),
           "antigravity": (), "cli": ("bin", "pm")}
SYSTEM_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"


def real_home():
    """The real home, from the password database (not ``$HOME``)."""
    return pwd.getpwuid(os.getuid()).pw_dir


def real_home_snapshot():
    """``{path: (exists, is_link, link target, mtime_ns, ino)}`` of the
    real home's install folders and targets (lstat only, read-only). The
    hosts' targets only: ~/.skillpm (APP's folder, the user's data home),
    the older ~/.servicepm and ~/.claude/pm are never read by QA, not even with lstat."""
    home = real_home()
    paths = set()
    for parts in TARGETS.values():
        for i in range(1, len(parts) + 1):
            paths.add(os.path.join(home, *parts[:i]))
    out = {}
    for p in sorted(paths):
        try:
            st = os.lstat(p)
        except OSError:
            out[p] = (False, False, None, None, None)
            continue
        link = os.path.islink(p)
        out[p] = (True, link, os.readlink(p) if link else None,
                  st.st_mtime_ns, st.st_ino)
    return out


class InstallBox:
    """A temp root holding a fake ``HOME``; :meth:`run` runs install.sh
    there. Nothing else is given to the script: ``env`` is HOME and PATH
    only (plus ``extra``)."""

    def __init__(self, prefix="qa-s14-install-", home_name="home"):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix=prefix))
        self.home = os.path.join(self.tmp, home_name)
        self.cwd = os.path.join(self.tmp, "cwd")
        os.makedirs(self.home)
        os.makedirs(self.cwd)
        if os.path.realpath(self.home) == os.path.realpath(real_home()):
            raise RuntimeError("refusing to install into the real HOME")

    def cleanup(self):
        shutil.rmtree(self.tmp, True)

    def run(self, *flags, path=None, home=True, extra=None, script=None):
        env = {"PATH": path or SYSTEM_PATH}
        if home:
            env["HOME"] = self.home
        env.update(extra or {})
        if env.get("HOME") and os.path.realpath(env["HOME"]) == \
                os.path.realpath(real_home()):
            raise RuntimeError("refusing to install into the real HOME")
        force = list(FORCE) if script in (None, INSTALL) else []
        p = subprocess.run(["/bin/bash", script or INSTALL] + list(flags) +
                           force, cwd=self.cwd, env=env, text=True,
                           capture_output=True, timeout=60)
        return p.returncode, p.stdout, p.stderr

    def target(self, host):
        return os.path.join(self.home, *TARGETS[host])

    def app(self):
        """The one install's link, ``$HOME/.skillpm/app``."""
        return os.path.join(self.home, *APP)

    def link_text(self, host):
        """What install.sh writes as ``host``'s link (``app`` for the one
        install itself: this checkout, resolved like ``pwd -P``)."""
        if host == "app":
            return os.path.realpath(ROOT)
        return os.path.join(self.app(), *APP_REL[host])

    def tree(self, base=None):
        """``{relpath: ("dir",) | ("file",) | ("link", target)}`` of
        everything under the temp root (not followed into links)."""
        base = base or self.tmp
        out = {}
        for d, dirs, files in os.walk(base):
            for n in list(dirs) + files:
                p = os.path.join(d, n)
                rel = os.path.relpath(p, base)
                if os.path.islink(p):
                    out[rel] = ("link", os.readlink(p))
                    if n in dirs:
                        dirs.remove(n)
                elif os.path.isdir(p):
                    out[rel] = ("dir",)
                else:
                    out[rel] = ("file",)
        return out

    def hosts_linked(self):
        """``{host: True/False}``: is the host's target a link to its
        source?"""
        out = {}
        for h in TARGETS:
            t = self.target(h)
            out[h] = os.path.islink(t) and \
                os.path.realpath(t) == os.path.realpath(SOURCES[h])
        return out


def expected_hosts(flags):
    """Which targets install.sh should link for ``flags`` (README: no flag
    installs every host; a host flag installs that host; pm always; the one
    install ~/.skillpm/app always too, not listed here)."""
    hosts = {"--claude": "claude", "--codex": "codex",
             "--antigravity": "antigravity"}
    picked = {hosts[f] for f in flags if f in hosts}
    if not flags:
        picked = set(hosts.values())
    return {h: (h in picked or h == "cli") for h in TARGETS}


FLAG_SETS = [(), ("--claude",), ("--codex",), ("--antigravity",),
             ("--claude", "--codex"), ("--claude", "--antigravity"),
             ("--codex", "--antigravity"),
             ("--claude", "--codex", "--antigravity"),
             ("--antigravity", "--claude"), ("--codex", "--codex")]


# ------------------------------------------------------------ usage errors

def subcommand_paths(parser):
    """``[(path tuple, parser)]`` for every (nested) subcommand of
    ``parser`` (the pm parser from ``cli.build_parser``)."""
    import argparse
    out = []

    def walk(p, path):
        out.append((path, p))
        for a in p._actions:
            if isinstance(a, argparse._SubParsersAction):
                for name, sp in a.choices.items():
                    walk(sp, path + (name,))
    walk(parser, ())
    return out


def usage_values():
    """``{name: (value, probes, expect)}`` planted in usage errors;
    ``expect`` "masked" (no probe may be echoed) or "limit" (documented:
    kept)."""
    k, kp = make("sk-ant", "s14/usage-key")
    out = {"provider-key": (k, kp, "masked"),
           "generated-24": (rand("s14/usage-gen24", 24), None, "masked"),
           "symbols-20": (gen_password("usage-sym", 20, "!@#$%^&*"), None,
                          "masked")}
    for name, sep in (("comma", ","), ("paren", "("), ("quote", "'"),
                      ("dquote", '"'), ("space", " ")):
        v, pieces = split_password("usage-" + name, sep)
        out["split-" + name] = (v, pieces, "masked")
    v = "-" + rand("s14/usage-dash", 23)
    out["dash-first"] = (v, [v[1:]], "masked")
    for name, (v, p, e) in list(out.items()):
        if p is None:
            out[name] = (v, [v], e)
    return out


def usage_argvs(parser, value):
    """``[(case id, argv)]`` usage errors carrying ``value`` for every
    (nested) subcommand: an unknown ``--flag=value`` and ``--flag value``,
    a secret-named unknown flag, an extra positional, every option with
    choices or a type, and an unknown subcommand."""
    import argparse
    out = []
    for path, p in subcommand_paths(parser):
        base = list(path)
        pos = [a for a in p._positionals._group_actions
               if not isinstance(a, argparse._SubParsersAction)]
        subs = [a for a in p._actions
                if isinstance(a, argparse._SubParsersAction)]
        fill = []
        for a in pos:
            if a.choices:
                fill.append(sorted(a.choices)[0])
            elif a.nargs in ("?", "*"):
                continue
            else:
                fill.append("x")
        name = " ".join(path) or "pm"
        out.append((name + ": unknown --flag=v",
                    base + ["--lead-sesion=" + value]))
        out.append((name + ": unknown --flag v",
                    base + fill + ["--lead-sesion", value]))
        out.append((name + ": unknown secret flag",
                    base + fill + ["--db-pasword-x", value]))
        if not subs:
            out.append((name + ": extra positional",
                        base + fill + ["x", "x", "x", "x", value]))
        else:
            out.append((name + ": unknown subcommand", base + [value]))
        for a in p._actions:
            if not a.option_strings or a.nargs == 0:
                continue
            opt = sorted(a.option_strings, key=len)[-1]
            if a.choices:
                out.append((name + ": bad choice " + opt,
                            base + [opt, value]))
                out.append((name + ": bad choice " + opt + "=",
                            base + [opt + "=" + value]))
            elif a.type in (int, float):
                out.append((name + ": bad type " + opt, base + [opt, value]))
        for i, a in enumerate(pos):
            if a.choices:
                argv = base + ["x"] * i + [value]
                out.append((name + ": bad positional choice " + a.dest,
                            argv))
    return out


def usage_error(argv, parser=None):
    """``(code, stdout + stderr)`` of parsing ``pm argv`` in process, the
    way ``cli._main`` reports a usage error (``cli._fail``). A command
    that parses is never run: ``(None, "")``."""
    import contextlib
    import io
    from pmtool import cli
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            p = parser or cli.build_parser(list(argv))
            p.parse_args(list(argv))
            code = None
        except cli._UsageError as e:
            code = cli._fail(e.args[0], "--json" in argv, usage=e.args[1])
        except SystemExit as e:
            code = e.code
    return code, out.getvalue() + err.getvalue()


def gen_password(tag, n=24, punct="!@#$%^&*-_=+"):
    """A password as generators make them: letters, digits and symbols
    (deterministic per tag)."""
    return rand("s14/gen/" + tag, n, s11.ALNUM + punct)


def split_password(tag, sep, parts=3, n=8):
    """A generated password with ``sep`` between ``parts`` pieces of ``n``
    characters each: ``(value, pieces)``."""
    pieces = [rand("s14/split/%s/%d" % (tag, i), n) for i in range(parts)]
    return sep.join(pieces), pieces


# ------------------------------------------------------------ adversarial

# Character sets of common password generators (1Password/Bitwarden
# "symbols", pwgen -y, openssl rand -base64, Python secrets.token_urlsafe).
GEN_ALPHABETS = {
    "alnum": s11.ALNUM,
    "symbols": s11.ALNUM + "!@#$%^&*",
    "full-ascii": s11.ALNUM + "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~",
    "base64": s11.B64 + "=",
    "urlsafe": s11.URLSAFE,
}
_PW = "pass" + "word"

# form -> template ({v}: the value); the forms a password is pasted in.
GEN_FORMS = {
    "env": "DB_" + _PW.upper() + "={v}",
    "env-dq": "DB_" + _PW.upper() + "=\"{v}\"",
    "env-sq": "DB_" + _PW.upper() + "='{v}'",
    "yaml": "  " + _PW + ": {v}",
    "yaml-dq": "  " + _PW + ": \"{v}\"",
    "json": "{{\"" + _PW + "\": \"{v}\"}}",
    "flag-eq": "mysql --" + _PW + "={v} -h db",
    "flag-sp": "mysql --" + _PW + " {v} -h db",
    "url": "postgres://app:{v}@db.example.com:5432/app",
}


def json_escape(v):
    return json.dumps(v)[1:-1]


_QUOTE_OF = {"env-dq": '"', "yaml-dq": '"', "env-sq": "'"}


def gen_cases(n=40, length=20):
    """``[(id, text, value, alphabet, form)]``: ``n`` generated passwords
    per alphabet, each in every form (JSON forms escape the value as JSON
    does; a quoted form skips a value holding its own quote, which would
    be escaped there)."""
    out = []
    for aname, alpha in GEN_ALPHABETS.items():
        for i in range(n):
            v = rand("s14/adv/%s/%d" % (aname, i), length, alpha)
            for fname, tmpl in GEN_FORMS.items():
                q = _QUOTE_OF.get(fname)
                if q and (q in v or "\\" in v):
                    continue
                if fname == "json":
                    text = tmpl.replace("{v}", json_escape(v)).replace(
                        "{{", "{").replace("}}", "}")
                else:
                    text = tmpl.replace("{{", "{").replace("}}", "}") \
                        .replace("{v}", v)
                out.append(("%s/%s/%d" % (fname, aname, i), text, v, aname,
                            fname))
    return out


def exempt(v):
    """Why ``v`` is left alone by design, or '': the masker's documented
    exemptions (PM decision, Sprint 13: limits, not bugs): a value
    starting with / . or ~ (a path), a dotted name (one '.' between
    letters); and the template starts Sprint 13 QA judged limits
    ($ % { <: mask_rules.placeholder)."""
    from pmtool import mask_rules
    if not v:
        return ""
    if v[0] in "/.~":
        return "starts with %r (a path: PM decision, a limit)" % v[0]
    if mask_rules._DOTTED.fullmatch(v):
        return "a dotted name (PM decision, a limit)"
    if v[0] in "$%{<":
        return "starts with %r (a template: Sprint 13 limit)" % v[0]
    return ""


STOP_CHARS = ",;&|<>(){}[]\"'`"


def cause(v, form):
    """A guess at why ``v`` in ``form`` was kept (for the report)."""
    if form == "url" and "@" in v:
        return "url-at-then-symbol"
    if form == "url" and any(c in v for c in "<>\"'"):
        return "url-quote-or-angle"
    if form in ("env", "yaml", "flag-eq", "flag-sp") and \
            any(c in v for c in STOP_CHARS):
        return "unquoted-stop-char"
    return "other"


def full_leak(v, got):
    """The whole value is still in ``got`` (as written, or JSON-escaped)."""
    return v in got or json_escape(v) in got


def longest_kept(v, got, floor=8):
    """The longest piece of ``v`` (``floor``+ characters) still in
    ``got``, else ''."""
    best = ""
    for i in range(len(v)):
        for j in range(len(v), i + max(floor, len(best) + 1) - 1, -1):
            if v[i:j] in got:
                if j - i > len(best):
                    best = v[i:j]
                break
    return best


# ------------------------------------------------------------ S13 variants
#
# New variants of the 7 Sprint 13 masking bugs (all fixed in mask-gaps-s13,
# 09c7b8d). Each: {id, bug, text, probes, note}; every probe must be gone
# from the masked text (also as a reader sees it).

BUG_ESCAPED_JSON = "qa-bug-escaped-json-password-kept"
BUG_URL = "qa-bug-url-password-hash-empty-user-ipv6"
BUG_QUOTED = "qa-bug-quoted-password-cut-at-punctuation"
BUG_NAMES = "qa-bug-password-name-suffix-and-flag-forms"
BUG_CONTROL = "qa-bug-control-chars-split-key"
BUG_WHSEC = "qa-bug-whsec-base64-secret-partly-kept"
BUG_AKIA = "qa-bug-aws-id-joined-in-identifier"


def pw(tag, n=24, alpha=None):
    return rand("s14/" + tag, n, alpha or s11.ALNUM)


def variant_cases():
    out = []

    def add(cid, bug, text, probes, note=""):
        out.append({"id": cid, "bug": bug, "text": text, "probes": probes,
                    "note": note})

    P, PU = _PW, _PW.upper()
    S = "sec" + "ret"
    # --- escaped JSON
    v = pw("ej-cap")
    add("ej-capital-name", BUG_ESCAPED_JSON, '{\\"' + P.capitalize() +
        '\\":\\"' + v + '\\"}', [v])
    v = pw("ej-secret")
    add("ej-client-secret", BUG_ESCAPED_JSON, '{\\"client_' + S + '\\": \\"' +
        v + '\\"}', [v])
    v = pw("ej-apikey")
    add("ej-api-key", BUG_ESCAPED_JSON, '"body": "{\\"api_key\\":\\"' + v +
        '\\"}"', [v])
    v = pw("ej-3level")
    add("ej-three-levels", BUG_ESCAPED_JSON, '{\\\\\\\\\\\\\\"' + P +
        '\\\\\\\\\\\\\\":\\\\\\\\\\\\\\"' + v + '\\\\\\\\\\\\\\"}', [v],
        "seven backslashes before each quote")
    a, b = pw("ej-inner-a", 10), pw("ej-inner-b", 12)
    add("ej-escaped-quote-in-value", BUG_ESCAPED_JSON, '{\\"' + P +
        '\\":\\"' + a + '\\\\\\"' + b + '\\"}', [a, b],
        "an escaped quote inside the value")
    v = pw("ej-unicode")
    add("ej-u0022-quotes", BUG_ESCAPED_JSON, "{\\u0022" + P +
        "\\u0022:\\u0022" + v + "\\u0022}", [v], "quotes as \\u0022")
    v = pw("ej-k8s")
    add("ej-k8s-last-applied", BUG_ESCAPED_JSON,
        'kubectl.kubernetes.io/last-applied-configuration: \'{"apiVersion":'
        '"v1","kind":"Secret","stringData":{"' + P + '":"' + v + '"}}\'', [v])
    v = pw("ej-log")
    add("ej-log-line", BUG_ESCAPED_JSON, 'level=info msg="config loaded" '
        'cfg="{\\"db\\":{\\"' + P + '\\":\\"' + v + '\\"}}"', [v])
    # --- URL passwords
    u = pw("url-at-bang", 20)
    add("url-at-then-bang", BUG_URL, "postgres://app:" + u[:6] + "@" + u[6:] +
        "!x@db.example.com/app", [u[:6], u[6:]],
        "'@' in the password followed by a symbol")
    u = pw("url-at-pct", 20)
    add("url-at-then-percent", BUG_URL, "redis://:" + u[:8] + "@" + u[8:] +
        "%@cache.example.com:6379", [u[:8], u[8:]])
    u = pw("url-at-star", 20)
    add("url-at-then-star", BUG_URL, "mongodb://app:" + u[:8] + "@" + u[8:] +
        "*z@mongo.example.com/db", [u[:8], u[8:]])
    u = pw("url-zone", 20)
    add("url-ipv6-zone", BUG_URL, "postgres://app:" + u +
        "@[fe80::1%25en0]:5432/app", [u], "an IPv6 zone id")
    u = pw("url-empty-hash", 20)
    add("url-empty-user-hash", BUG_URL, "redis://:" + u[:10] + "#" + u[10:] +
        "@cache.example.com:6379", [u[:10], u[10:]])
    u = pw("url-sentinel", 20)
    add("url-redis-sentinel", BUG_URL, "redis+sentinel://:" + u +
        "@sentinel.example.com:26379/mymaster", [u])
    u = pw("url-q-hash", 20)
    add("url-q-and-hash", BUG_URL, "amqp://app:" + u[:7] + "?" + u[7:14] +
        "#" + u[14:] + "@mq.example.com/vh", [u[:7], u[7:14], u[14:]])
    u = pw("url-ipv4", 20)
    add("url-ipv4-host", BUG_URL, "mysql://root:" + u + "@10.0.0.12:3306/db",
        [u])
    # --- quoted values with punctuation
    a, b, c = pw("qp-a", 8), pw("qp-b", 8), pw("qp-c", 8)
    add("qp-many-stops", BUG_QUOTED, P + ' = "' + a + "&;," + b + "|(<[{ " +
        c + '"', [a, b, c])
    a, b = pw("qp-sqesc-a", 10), pw("qp-sqesc-b", 12)
    add("qp-escaped-sq", BUG_QUOTED, P + " = '" + a + "\\'" + b + "'", [a, b])
    a, b = pw("qp-dqesc-a", 10), pw("qp-dqesc-b", 12)
    add("qp-escaped-dq", BUG_QUOTED, P + ' = "' + a + '\\"' + b + '"', [a, b])
    a, b = pw("qp-tq-a", 10), pw("qp-tq-b", 12)
    add("qp-triple-holds-quote", BUG_QUOTED, P + ' = """' + a + '"' + b +
        '"""', [a, b])
    v = pw("qp-fstr")
    add("qp-rb-prefix", BUG_QUOTED, P + " = rb'" + v + "'", [v])
    a, b = pw("qp-ansic-a", 10), pw("qp-ansic-b", 12)
    add("qp-ansi-c-escape", BUG_QUOTED, "export DB_" + PU + "=$'" + a +
        "\\'" + b + "'", [a, b])
    a, b = pw("qp-toml-a", 10), pw("qp-toml-b", 12)
    add("qp-toml-literal", BUG_QUOTED, P + " = '" + a + '"' + b + "'", [a, b])
    v = pw("qp-long", 300, s11.B64)
    add("qp-quoted-300", BUG_QUOTED, P + ' = "' + v + '"', [v[-24:]],
        "a quoted value past QUOTED_MAX (256)")
    v = pw("qp-bare-long", 300, s11.B64)
    add("qp-unquoted-300", BUG_QUOTED, "SIGNING_" + S.upper() + "=" + v,
        [v[-24:]], "an unquoted 300-character base64 value")
    # --- name suffixes and flag forms
    names = {"PASSWORD_2": PU + "_2=", "Password2": P.capitalize() + "2=",
             "dbPassword2Prod": "db" + P.capitalize() + "2Prod=",
             "apiKey2": "apiKey2=", "API_KEY_PROD": "API_KEY_PROD=",
             "my-api-key": "my.api.key=", "ADMIN_PASS_2": "ADMIN_PASS_2=",
             "srcstorepass": "keytool -srcstorepass ",
             "deststorepass": "keytool -deststorepass ",
             "curl-user-long": "curl --user admin:",
             "curl-u-joined": "curl -uadmin:",
             "curl-proxy-user": "curl --proxy-user px:"}
    for name, prefix in names.items():
        v = pw("nm-" + name)
        add("nm-" + name, BUG_NAMES, prefix + v, [v])
    v = pw("nm-netrc-ml")
    add("nm-netrc-multiline", BUG_NAMES, "machine api.example.com\n  login "
        "deploy\n  " + P + " " + v + "\n", [v])
    v = pw("nm-netrc-acct")
    add("nm-netrc-account", BUG_NAMES, "machine h.example.com login u "
        "account a " + P + " " + v, [v])
    # --- control characters
    for code in (0x01, 0x02, 0x08, 0x0e, 0x10, 0x1f, 0x81, 0x8d, 0x9f):
        own, _ = make("sk-ant", "s14/cc-%02x" % code)
        add("cc-%02x" % code, BUG_CONTROL, "key " + own[:20] + chr(code) +
            own[20:], [own[21:37], own[-16:]])
    own, _ = make("sk-ant", "s14/cc-many")
    add("cc-every-4th", BUG_CONTROL, "key " + "".join(
        ch + ("\x7f" if i % 4 == 3 else "") for i, ch in enumerate(own)),
        [own[24:40]])
    v = pw("cc-assign")
    add("cc-in-assigned-value", BUG_CONTROL, "DB_" + PU + "=" + v[:10] +
        "\x1b" + v[10:], [v[11:]])
    u = pw("cc-url", 20)
    add("cc-in-url-password", BUG_CONTROL, "postgres://app:" + u[:10] +
        "\x07" + u[10:] + "@db.example.com/app", [u[11:]])
    g, _ = make("ghp", "s14/cc-ghp")
    add("cc-in-ghp", BUG_CONTROL, g[:12] + "\x00" + g[12:], [g[13:]])
    # --- whsec_ in base64
    W = "wh" + "sec_"
    s = "/" + rand("s14/whsec-slash", 31, s11.B64)
    add("whsec-starts-with-slash", BUG_WHSEC, W + s, [s[1:21]],
        "the base64 secret's first character is '/'")
    s = "+" + rand("s14/whsec-plus", 31, s11.B64)
    add("whsec-starts-with-plus", BUG_WHSEC, W + s, [s[1:21]])
    s = rand("s14/whsec-pad", 42, s11.B64) + "=="
    add("whsec-padded", BUG_WHSEC, W + s, [s[:20], s[-14:-2]])
    s = rand("s14/whsec-env", 32, s11.B64)
    add("whsec-in-json", BUG_WHSEC, '{"signing_' + S + '": "' + W + s + '"}',
        [s[:16]])
    s = rand("s14/whsec-short", 20, s11.B64)
    add("whsec-24-bytes", BUG_WHSEC, W + s + "AAAA", [s],
        "24 characters (the shortest the rule takes)")
    # --- AWS key ids joined to words, in task text (the identifier side is
    # in identifier_cases)
    k = make("akia", "s14/ak-text-us")[0]
    add("akia-text-underscore", BUG_AKIA, "old key: rotate_" + k, [k[4:]],
        "task text: an id joined by '_'")
    k = make("akia", "s14/ak-text-suffix")[0]
    add("akia-text-suffix", BUG_AKIA, "id " + k + "_old", [k[4:]])
    k = make("akia", "s14/ak-text-lower")[0]
    add("akia-text-lower", BUG_AKIA, "id " + k.lower(), [k[4:].lower()],
        "a lowercased id in prose")
    return out


def agy_transcript(path, texts):
    """Write an Antigravity ``transcript.jsonl`` at ``path`` carrying each
    of ``texts`` in turn in every step shape pmtool parses (USER_INPUT,
    PLANNER_RESPONSE thinking / content / tool call args, a JSON-quoted
    arg as Antigravity writes them, GENERIC output and errors, an unknown
    step type). Returns ``path``."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    steps, i = [], 0

    def step(t, **kw):
        nonlocal i
        d = {"step_index": i, "source": "MODEL", "type": t, "status": "DONE",
             "created_at": "2026-11-27T19:%02d:%02dZ" % (i // 60 % 60,
                                                        i % 60)}
        d.update(kw)
        steps.append(d)
        i += 1

    shapes = ("user", "thinking", "content", "arg", "arg-json", "args-dict",
              "generic", "error", "unknown")
    for n, text in enumerate(texts):
        shape = shapes[n % len(shapes)]
        if shape == "user":
            step("USER_INPUT", source="USER_EXPLICIT", content=text)
        elif shape == "thinking":
            step("PLANNER_RESPONSE", thinking=text)
        elif shape == "content":
            step("PLANNER_RESPONSE", content=text)
        elif shape == "arg":
            step("PLANNER_RESPONSE", tool_calls=[{
                "name": "run_command", "id": "tc%d" % n,
                "args": {"CommandLine": json.dumps(text),
                         "toolSummary": json.dumps("Run it")}}])
        elif shape == "arg-json":
            step("PLANNER_RESPONSE", tool_calls=[{
                "name": "write_to_file", "id": "tc%d" % n,
                "args": {"TargetFile": json.dumps("/work/.env"),
                         "CodeContent": json.dumps(text)}}])
        elif shape == "args-dict":
            step("PLANNER_RESPONSE", tool_calls=[{
                "name": "mcp_call", "id": "tc%d" % n,
                "args": {"payload": {"note": text}, "toolSummary": text}}])
        elif shape == "generic":
            step("GENERIC", content="Command output:\n" + text)
        elif shape == "error":
            step("GENERIC", status="ERROR", content=text)
        else:
            step("CODE_ACTION", content=[{"type": "text", "text": text}])
    with open(path, "w", encoding="utf-8") as f:
        for s in steps:
            f.write(json.dumps(s) + "\n")
    return path


def identifier_cases():
    """``[(id, value, expect)]`` for check_identifier/check_session_id."""
    out = []
    for tag, f in (("dash-suffix", lambda k: k + "-prod"),
                   ("colon-prefix", lambda k: "aws:" + k),
                   ("dot-join", lambda k: "team." + k + ".x"),
                   ("upper-joined", lambda k: "team_" + k.upper()),
                   ("double", lambda k: k + k[:4]),
                   ("camel", lambda k: "rotate" + k[:1].upper() + k[1:]),
                   ("asia", lambda k: "asia" + k[4:]),
                   ("digit-prefix", lambda k: "2" + k)):
        k = make("akia", "s14/ident-" + tag)[0].lower()
        out.append(("akia-" + tag, f(k), "refused"))
    out.append(("plain-slug", "qa-s14-hosts-security", "accepted"))
    out.append(("word-asia", "asia-pacific-rollout-2026", "accepted"))
    return out


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "markers"
    if which == "markers":
        w = World14()
        try:
            w.make_repo()
            rows = []
            for m in MARKERS + tuple(LOOKALIKES):
                forms = FORMS if m in MARKERS else ("lookalike",)
                for form in forms:
                    env = marker_env(m, form) if m in MARKERS else \
                        {m: LOOKALIKES[m]}
                    key, probes = make("sk-ant", "s14/main/%s/%s" % (m, form))
                    code, out, err = w.run14(
                        ["task", "add", "m-%s-%s" % (
                            m.lower().replace("_", "-"), form), "M",
                         "--detail", "k " + key], markers=env, tty=True)
                    masked = not w.where(probes[:1])
                    rows.append((m, form, code, "masked" if masked else
                                 "kept", "warning" in err))
            for r in rows:
                print("%-18s %-6s rc=%s %-6s warn=%s" % r)
        finally:
            w.cleanup()
    elif which == "install":
        for flags in FLAG_SETS:
            b = InstallBox()
            try:
                code, out, err = b.run(*flags)
                print(flags, code, b.hosts_linked(), err.strip()[:80])
            finally:
                b.cleanup()
    elif which == "usage":
        import s13_security_lib as s13
        from collections import Counter
        tmp = tempfile.mkdtemp(prefix="qa-s14-usage-")
        os.environ.update({"PM_DB": os.path.join(tmp, "pm.db"),
                           "PM_HOME": os.path.join(tmp, "home")})
        from pmtool import cli as _cli
        parser = _cli.build_parser([])
        print(len(subcommand_paths(parser)), "parsers")
        bad, n, parsed = Counter(), 0, []
        ex = {}
        for vname, (v, probes, _) in usage_values().items():
            for cid, argv in usage_argvs(parser, v):
                n += 1
                code, text = usage_error(argv, parser)
                if code is None:
                    parsed.append((vname, cid))
                    continue
                if s13.leaks(probes, text):
                    kind = cid.split(": ", 1)[1].split(" -")[0]
                    bad[(vname, kind)] += 1
                    ex.setdefault((vname, kind), (argv[-2:], text[:200]))
        print(n, "cases;", len(parsed), "parsed (not errors)")
        for k in sorted(bad):
            print("LEAK %-16s %-28s %d" % (k[0], k[1], bad[k]))
        for k, (a, t) in sorted(ex.items()):
            print("EX", k, a, repr(t))
        for p in parsed[:20]:
            print("PARSED", p)
        shutil.rmtree(tmp, True)
    elif which in ("adversarial", "adversarial-tx"):
        from pmtool import text_mask, transcript_mask
        from collections import Counter
        fails, total, causes = Counter(), Counter(), Counter()
        examples = {}
        for cid, text, v, aname, fname in gen_cases():
            if exempt(v):
                continue
            got = text_mask.mask_text(text) if which == "adversarial" \
                else str(transcript_mask.mask(text))
            total[(fname, aname)] += 1
            if full_leak(v, got) or longest_kept(v, got, 10):
                fails[(fname, aname)] += 1
                causes[cause(v, fname)] += 1
                examples.setdefault((fname, aname, cause(v, fname)),
                                    (text, got))
        for k in sorted(total):
            print("%-8s %-11s %2d/%2d kept (10+ chars or whole)" % (
                k[0], k[1], fails[k], total[k]))
        print(dict(causes))
        for k, (t, g) in sorted(examples.items()):
            print("EX", k, repr(t)[:90], "->", repr(g)[:90])
    elif which == "overmask":
        from pmtool import text_mask
        for t in sys.argv[2:]:
            print(repr(t), "->", repr(text_mask.mask_text(t)))
    elif which == "variants":
        import s13_security_lib as s13
        from pmtool import text_mask, transcript_mask
        for c in variant_cases():
            got = text_mask.mask_text(c["text"])
            tx = str(transcript_mask.mask(c["text"]))
            print("%-5s %-5s %-30s %s" % (
                "ok" if not s13.leaks(c["probes"], got) else "FAIL",
                "ok" if not s13.leaks(c["probes"], tx) else "FAIL",
                c["id"], repr(got)[:110]))
        for cid, v, exp in identifier_cases():
            try:
                text_mask.check_identifier("x", v)
                got = "accepted"
            except ValueError:
                got = "refused"
            print("%-5s ident %-30s %s" % ("ok" if got == exp else "FAIL",
                                           cid, got))
    else:
        sys.exit("usage: s14_hosts_lib.py markers|install|usage|adversarial"
                 "|variants")
