"""Helpers for tests/qa/test_security_s19.py (qa-s19-security: security
WITHOUT masking; masking is frozen by the user, 2026-11-30).

* :class:`LanWorld`: ``s19_cli_lib.World`` (temp ``PM_DB``, ``PM_HOME``,
  ``HOME``, ``PM_SECRETS=file``, ``PM_INSIGHTS_AUTO=0``, a git repo
  ``demo`` with squad ``api``, the scripted fake lead behind
  ``PM_CLAUDE_BIN``; never a real ``claude``) plus our own foreground
  ``pm serve --lan 127.0.0.1`` with ``PM_LAN_LOOPBACK_TEST=1`` (as the
  product's tests do: the network listener binds loopback and the loopback
  rule is off, so the gate is met), on two random free ports (never 8765),
  started through ``proc_guard.popen`` so it cannot outlive the test.
* :data:`MARKERS`: one environment per agent marker pm knows
  (``plugin_trust.AGENT_ENVS``).
* :data:`AUTO_PROBE`: a child program that runs one automatic-update
  scheduler tick on an :class:`s19_home_lib.UpdateWorld` install with
  ``GIT_TRACE`` on, to prove "switched off" means no git at all.

Standard library only.
"""

import http.client
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
for _p in (ROOT, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import proc_guard  # noqa: E402
import s18_guard_lib as g  # noqa: E402
import s19_cli_lib as cli_lib  # noqa: E402

PM = cli_lib.PM
PASSCODE = "qa-s19-correct-horse-77"
LIVE_PORT = 8765

# One environment per agent marker (plugin_trust.AGENT_ENVS).
MARKERS = {
    "CLAUDECODE": {"CLAUDECODE": "1"},
    "ANTIGRAVITY_AGENT": {"ANTIGRAVITY_AGENT": "1"},
    "CODEX_THREAD_ID": {"CODEX_THREAD_ID": "qa-s19-thread"},
    "PM_AGENT": {"PM_AGENT": "1", "PM_SQUAD": "api"},
}


def free_port():
    p = g.free_port()
    if p == LIVE_PORT:
        raise AssertionError("never the live board's port")
    return p


def wait_port(port, timeout=60):
    import socket
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        s = socket.socket()
        s.settimeout(1)
        try:
            s.connect(("127.0.0.1", port))
            return True
        except OSError:
            time.sleep(0.1)
        finally:
            s.close()
    return False


class Resp:
    def __init__(self, status, headers, body):
        self.status = status
        self.headers = headers
        self.body = body

    @property
    def text(self):
        return self.body.decode("utf-8", "replace")

    def json(self):
        try:
            return json.loads(self.text)
        except ValueError:
            return None

    def header(self, name):
        for k, v in self.headers:
            if k.lower() == name.lower():
                return v
        return None

    def is_login_page(self):
        return "<title>Log in to the board</title>" in self.text

    def __repr__(self):
        return "<%d %s>" % (self.status, self.text[:120].replace("\n", " "))


def raw_request(port, method, path, body=None, headers=None, timeout=60):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        h = dict(headers or {})
        if body is not None and "Content-Length" not in h:
            h["Content-Length"] = str(len(body))
        for k, v in h.items():
            c.putheader(k, v)
        c.endheaders(body)
        r = c.getresponse()
        return Resp(r.status, r.getheaders(), r.read())
    finally:
        c.close()


class LanWorld(cli_lib.World):
    """A temp pm world with our own board open to the "network"."""

    def __init__(self, prefix="qa-s19-sec-"):
        super().__init__(prefix=prefix)
        self.board = None
        self.lport = None
        self.board_log = os.path.join(self.tmp, "board.log")

    def cleanup(self):
        try:
            self.stop_board()
        finally:
            super().cleanup()

    # ---- the passcode
    def set_passcode(self, code=PASSCODE, markers=None, rc=0):
        return self.call(["lan", "passcode", "--stdin"], markers, rc=rc,
                         stdin=code + "\n")

    # ---- the board
    def board_env(self, extra=None):
        e = dict(self.env)
        e["PM_LAN_LOOPBACK_TEST"] = "1"
        for k in MARKERS:
            e.pop(k, None)
        e.pop("PM_SQUAD", None)
        e.update(extra or {})
        return e

    def start_board(self, lan=True, port=None, lport=None):
        self.port = port or free_port()
        argv = [sys.executable, PM, "serve", "--port", str(self.port)]
        if lan:
            self.lport = lport or free_port()
            argv += ["--lan", "127.0.0.1", "--lan-port", str(self.lport)]
        log = open(self.board_log, "ab")
        self.board = proc_guard.popen(argv, cwd=self.repo,
                                      env=self.board_env(),
                                      stdin=subprocess.DEVNULL, stdout=log,
                                      stderr=log)
        log.close()
        self.base = "http://127.0.0.1:%d" % self.port
        for p in (self.port, self.lport) if lan else (self.port,):
            if not wait_port(p):
                self.stop_board()
                raise AssertionError("pm serve did not listen on %d:\n%s"
                                     % (p, self.read_board_log()))
        return self.board

    def read_board_log(self):
        try:
            with open(self.board_log, encoding="utf-8",
                      errors="replace") as f:
                return f.read()
        except OSError:
            return ""

    def stop_board(self):
        p, self.board = self.board, None
        if p is not None:
            proc_guard.stop(p)

    # ---- the network listener
    def lan(self, method, path, body=None, cookie=None, headers=None,
            host=None, origin=False):
        h = {"Host": host or "127.0.0.1:%d" % self.lport}
        if cookie:
            h["Cookie"] = "pm_lan_%d=%s" % (self.lport, cookie)
        if origin:
            h["Origin"] = "http://127.0.0.1:%d" % self.lport
        if isinstance(body, (dict, list)):
            body = json.dumps(body)
            h["Content-Type"] = "application/json"
        if isinstance(body, str):
            body = body.encode("utf-8")
        h.update(headers or {})
        return raw_request(self.lport, method, path, body, h)

    def login(self, code=PASSCODE, nxt=None):
        """``(Resp, cookie or None)``."""
        form = {"passcode": code}
        if nxt:
            form["next"] = nxt
        r = self.lan("POST", "/login", urllib.parse.urlencode(form),
                     headers={"Content-Type":
                              "application/x-www-form-urlencoded"},
                     origin=True)
        m = re.match(r"pm_lan_\d+=([^;]*);", r.header("Set-Cookie") or "")
        return r, (m.group(1) if m and m.group(1) else None)

    def lan_token(self, cookie):
        r = self.lan("GET", "/", cookie=cookie)
        m = re.search(r'name="pm-write-token" content="([^"]+)"', r.text)
        return m.group(1) if m else None

    def lan_write(self, method, path, body, cookie, token):
        h = {}
        if token:
            h["X-PM-Token"] = token
        return self.lan(method, path, body if body is not None else {},
                        cookie=cookie, headers=h, origin=True)

    # ---- the loopback listener
    def loop(self, method, path, body=None, token=True):
        h = {"Host": "127.0.0.1:%d" % self.port,
             "Origin": "http://127.0.0.1:%d" % self.port}
        if method != "GET" and token:
            h["X-PM-Token"] = token if isinstance(token, str) else \
                self.page_token()
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        return raw_request(self.port, method, path, data, h)


# ------------------------------------------------------------ auto update

AUTO_PROBE = r"""
import json, os, sys
sys.path.insert(0, sys.argv[1])
from pmtool import auto_update, db, paths
conn = db.connect()
seen = {"enabled": auto_update.enabled(conn),
        "why_not": auto_update.not_here()}
s = auto_update.Scheduler(paths.state_dir(),
                          lambda: auto_update.enabled(db.connect()))
t0 = 2000000000.0
seen["tick1"] = s.tick(now=t0)
seen["tick2"] = s.tick(now=t0 + 10 * 86400)
print(json.dumps(seen))
"""


def auto_tick(world, trace):
    """One scheduler tick pair on ``world`` (an ``UpdateWorld``) with every
    git command traced to ``trace``: the probe's JSON."""
    env = world.env({"GIT_TRACE": trace, "PM_AUTO_UPDATE_IN_TEMP": "1",
                     "PM_AUTO_UPDATE": None})
    world.check_safe()
    p = subprocess.run([sys.executable, "-c", AUTO_PROBE, world.install],
                       cwd=world.tmp, env=env, capture_output=True,
                       text=True, timeout=300, stdin=subprocess.DEVNULL)
    if p.returncode:
        raise AssertionError("auto probe: %s%s" % (p.stdout, p.stderr))
    return json.loads(p.stdout.strip().splitlines()[-1])


def agent_pm(world, markers, *argv, cwd=None, timeout=300):
    """``pm ARGV`` from ``world``'s install (an ``UpdateWorld``) with agent
    ``markers`` added AFTER the guard (``s18_guard_lib.guard`` keeps
    markers out of every child; the paths it checks are unchanged, and
    the install and its origin are asserted inside the temp root first).
    ``(rc, out, err)``."""
    world.check_safe()
    env = world.env()
    for k, v in markers.items():
        if not (k in MARKER_NAMES or k.startswith(("CLAUDE_CODE_", "PM_"))):
            raise AssertionError("not a marker: %s" % k)
        env[k] = v
    p = subprocess.run([sys.executable, os.path.join(world.install, "bin",
                                                     "pm")]
                       + [str(a) for a in argv], cwd=cwd or world.tmp,
                       env=env, capture_output=True, text=True,
                       stdin=subprocess.DEVNULL, timeout=timeout)
    world.check_safe()
    return p.returncode, p.stdout, p.stderr


MARKER_NAMES = ("CLAUDECODE", "ANTIGRAVITY_AGENT", "CODEX_THREAD_ID",
                "PM_AGENT")


def home_first(text):
    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    return lines[0][:120] if lines else ""


def git_lines(trace):
    try:
        with open(trace, encoding="utf-8", errors="replace") as f:
            return [x for x in f if "git" in x]
    except OSError:
        return []


def mine_running(paths_):
    return cli_lib.mine_running(paths_)
