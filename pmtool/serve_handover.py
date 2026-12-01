"""The detached board server restarts itself when its code on disk changes.

``pm serve --ensure`` starts its server with ``--detached``. Such a server
runs a :class:`Watcher` thread: every :data:`RECHECK_S` seconds it compares
the code on disk (``server.code_fingerprint()``, recomputed only when a
file's size or mtime changed) with the build it started with. When they
differ it hands over to a successor on the same port, but only once the
checkout is settled:

* no ``pm merge`` is working in it (:mod:`pmtool.checkout_lock`: the merge,
  its tests in the checkout and a rollback after failed tests all hold that
  lock), no git merge, rebase, cherry-pick or revert is half done, and the
  index is not locked;
* its database is not being moved, or moved, by ``pm home migrate``
  (:func:`home_unsettled`): a successor would refuse to open it, and a
  server must never restart itself into a half-moved home;
* the new build is the same on two checks at least :data:`SETTLE_S` seconds
  apart (files still being written are not code to start);
* no board write is in flight (an assistant or squad launch the board
  started is handed off inside its write request).

The hand-over: the server starts ``pm serve --detached --handover`` with
its listening socket (``pass_fds``) and its write token (on the child's
stdin, never on the command line), so the URL and the token open pages
hold stay valid and the port never stops accepting: connections queue in
the shared socket. The successor imports the new code, builds the app,
records itself in ``serve-running/`` (:mod:`pmtool.serve_presence`) and
only then says "ready" on a pipe. The old server then stops accepting on
all its listeners at once (the network listener of `pm serve --lan` too),
records the successor in ``serve.json``, finishes the requests it has
(each response closes its connection) and exits. If the successor fails or
says nothing within :data:`READY_S` seconds it is killed, the old server
keeps serving, and ``/api/build`` reports ``restart_error`` (the banner
shows it) until the code on disk changes again.

``SIGUSR1`` asks for a check now, skipping the :data:`SETTLE_S` wait (not
the checkout checks): ``pm merge`` sends it after a merge is final
(:func:`ask`, used by ``pm serve --ensure`` and :mod:`pmtool.board_refresh`).
A foreground ``pm serve`` has no watcher and never restarts itself.

The same tick ends a detached server whose home folder is gone or whose
test deadline has passed (:mod:`pmtool.serve_lifeline`).

Timings can be set with ``PM_SERVE_RECHECK_S`` and ``PM_SERVE_SETTLE_S``
(tests).
"""

import json
import os
import re
import select
import signal
import subprocess
import sys
import threading
import time

from pmtool import checkout_lock, serve_lifeline


def _env_s(name, default):
    try:
        v = float(os.environ.get(name, ""))
    except ValueError:
        return default
    return v if v > 0 else default


RECHECK_S = _env_s("PM_SERVE_RECHECK_S", 5.0)
SETTLE_S = _env_s("PM_SERVE_SETTLE_S", 3.0)
READY_S = 30.0    # the successor has this long to say it is ready
DRAIN_S = 30.0    # the old server finishes its requests within this
ASK_S = READY_S + 20.0

_KEEP = []  # successor Popen objects (never collected while running)


def _say(msg):
    sys.stderr.write("pm serve: %s\n" % msg)
    sys.stderr.flush()


def home_unsettled(db_path):
    """Why the server's database can't be handed to a successor now: a
    ``pm home migrate`` is moving it or has moved it (its folder's
    ``moved.json`` names it), else None."""
    from pmtool import home
    try:
        home.check_db_file(db_path)
    except ValueError:
        return ("pm home migrate is moving or has moved this database; "
                "stop this server (pm serve --stop) and start it again")
    return None


class DiskBuild:
    """``code_fingerprint(root)``, hashed again only when the files' sizes
    or mtimes changed."""

    def __init__(self, root):
        self.root, self.sig, self.fp = root, None, None
        self.lock = threading.Lock()

    def get(self):
        from pmtool import server
        with self.lock:
            sig = server.code_signature(self.root)
            if sig != self.sig:
                self.fp = server.code_fingerprint(self.root)
                self.sig = sig
            return self.fp


class Watcher:
    def __init__(self, srv):
        from pmtool import server
        self.srv = srv
        self.root = os.path.dirname(server.PKG_DIR)
        self.gitdir = checkout_lock.git_dir(self.root)
        self.disk = DiskBuild(server.PKG_DIR)
        self.wake = threading.Event()
        self.urgent = False
        self.lock = threading.Lock()
        self.candidate = None   # (build, monotonic time first seen)
        self.waiting = None     # why the checkout isn't settled
        self.restarting = False
        self.error = None
        self.failed_build = None
        self.attempts = 0       # hand-overs tried
        self.lifeline = serve_lifeline.Lifeline(server.state_dir())

    def status(self, disk=None):
        """The watcher's state for ``/api/build``. ``disk`` is the build the
        caller just read: when it is the running build, nothing is pending
        any more, so the state is cleared now rather than at the next tick
        (a response never says "not stale" next to an old restart error)."""
        if disk is not None and disk == self.srv.build:
            self._set(candidate=None, waiting=None, restarting=False,
                      error=None, failed_build=None)
        with self.lock:
            return {"self_restart": True, "restarting": self.restarting,
                    "waiting": self.waiting, "restart_error": self.error,
                    "failed_build": self.failed_build,
                    "attempts": self.attempts}

    def start(self):
        if threading.current_thread() is threading.main_thread():
            signal.signal(signal.SIGUSR1, lambda *_: self.poke())
        threading.Thread(target=self._run, name="pm-serve-watcher",
                         daemon=True).start()

    def poke(self):
        self.urgent = True
        self.wake.set()

    def _run(self):
        while not self.srv.handing_over:
            self.wake.wait(RECHECK_S)
            self.wake.clear()
            urgent, self.urgent = self.urgent, False
            why = self.lifeline.why_end()
            if why:
                self.end(why)
                return
            try:
                if self.tick(urgent):
                    return
            except Exception as e:  # never take the server down
                _say("self-restart check failed: %r" % (e,))

    def end(self, why):
        """Stop serving for good (:mod:`pmtool.serve_lifeline`)."""
        from pmtool import server
        _say("stopping: %s" % why)
        state = server.read_state()
        if state and state.get("pid") == os.getpid():
            try:
                server._remove_state()
            except OSError:
                pass
        self.srv.shutdown()

    def _set(self, **kw):
        with self.lock:
            for k, v in kw.items():
                setattr(self, k, v)

    def tick(self, urgent=False):
        """One check; True when the server handed over (it is stopping)."""
        disk = self.disk.get()
        if disk == self.srv.build:
            self._set(candidate=None, waiting=None, restarting=False,
                      error=None, failed_build=None)
            return False
        if disk == self.failed_build and not urgent:
            return False  # tried; again when the code changes or on SIGUSR1
        why = checkout_lock.unsettled(self.gitdir) \
            or home_unsettled(self.srv.db_path)
        if why:
            self._set(candidate=None, waiting=why, restarting=False)
            return False
        if self.srv.writes_in_flight():
            if urgent:  # look again in a moment, still urgent
                self.urgent = True
                time.sleep(0.05)
                self.wake.set()
            return False
        now = time.monotonic()
        if not urgent:
            if self.candidate is None or self.candidate[0] != disk:
                self._set(candidate=(disk, now), waiting=None,
                          restarting=True)
                return False
            if now - self.candidate[1] < SETTLE_S:
                return False
        return self.handover(disk)

    # ------------------------------------------------------------ hand-over

    def handover(self, disk):
        from pmtool import server
        srv = self.srv
        self._set(restarting=True, waiting=None, attempts=self.attempts + 1,
                  error=None, failed_build=None)
        log = os.path.join(server.state_dir(), server.LOG_FILE)
        try:
            log_at = os.path.getsize(log)
        except OSError:
            log_at = 0
        fd = srv.socket.fileno()
        r, w = os.pipe()
        argv = ([sys.executable, server.BIN_PM]
                + (["--repo", srv.repo_hint] if srv.repo_hint else [])
                + ["serve", "--json", "--detached", "--handover",
                   "--port", str(srv.port), "--host", srv.addr])
        env = self.lifeline.env_for_successor(
            dict(os.environ, PM_DB=os.path.abspath(srv.db_path)))
        try:
            proc = subprocess.Popen(argv, stdin=subprocess.PIPE,
                                    pass_fds=(fd, w) + _lan_fds(srv),
                                    env=env,
                                    start_new_session=True, close_fds=True)
        except OSError as e:
            os.close(r)
            os.close(w)
            return self._failed(disk, "could not be started: %s" % e)
        os.close(w)
        _KEEP.append(proc)
        try:
            proc.stdin.write(server.handover_data(srv, fd, w, disk))
            proc.stdin.close()
        except OSError:
            pass
        ready = _read_ready(r, READY_S)
        os.close(r)
        if not ready or proc.poll() is not None:
            if proc.poll() is None:
                _kill(proc)
                why = "did not say it was ready within %ds" % READY_S
            else:
                why = "exited with status %d" % proc.returncode
            tail = _log_since(log, log_at)
            return self._failed(disk, why + (": " + tail if tail else ""))
        # The successor serves now: stop accepting on every listener at
        # once, first. The network listener used to stop only after the
        # loopback loop had ended (a poll later, much more under load), so
        # for that long both processes took connections from its shared
        # socket and the old code answered some, old build id included,
        # after the new build was already serving.
        srv.handing_over = True
        _stop_accepting(srv)
        state = server.read_state()
        if state is None or state.get("pid") == os.getpid():
            new = server._state_for(ready["pid"], srv.addr, srv.port,
                                    os.path.abspath(srv.db_path))
            if srv.repo_hint:
                new["repo"] = srv.repo_hint
            try:
                server._write_state(new)
            except OSError as e:
                _say("could not record the new server in serve.json: %s" % e)
        _say("handed over to pid %d (build %s, was %s)"
             % (ready["pid"], ready.get("build"), srv.build))
        return True

    def _failed(self, disk, why):
        msg = "the new code " + why
        _say("self-restart: " + msg + "; still serving build %s"
             % self.srv.build)
        self._set(error=msg, failed_build=disk, restarting=False,
                  candidate=None)
        return False


def _stop_accepting(srv):
    """Ask the loopback server and its network listener (if any) to stop
    accepting, both now. ``shutdown()`` waits for its loop, so each runs
    in its own thread. The sockets stay open (the successor shares them)
    until ``cmd_serve`` drains and closes them."""
    for s in (srv, getattr(srv, "lan_listener", None)):
        if s is not None:
            threading.Thread(target=s.shutdown, daemon=True).start()


def _lan_fds(srv):
    """The network listener's socket of `pm serve --lan` (docs/lan.md), for
    the successor too."""
    if getattr(srv, "lan_listener", None) is None:
        return ()
    from pmtool import lan_serve
    return lan_serve.handover_fds(srv)


def _read_ready(fd, timeout):
    """The successor's ready message ({pid, build}), or None (it closed the
    pipe or said nothing within ``timeout``)."""
    buf = b""
    deadline = time.monotonic() + timeout
    while b"\n" not in buf:
        left = deadline - time.monotonic()
        if left <= 0:
            return None
        rl, _, _ = select.select([fd], [], [], left)
        if not rl:
            return None
        chunk = os.read(fd, 4096)
        if not chunk:
            return None
        buf += chunk
    try:
        msg = json.loads(buf.split(b"\n", 1)[0].decode())
    except ValueError:
        return None
    return msg if isinstance(msg, dict) and msg.get("pid") else None


def _kill(proc):
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except OSError:
        try:
            proc.kill()
        except OSError:
            pass
    try:
        proc.wait(5)
    except subprocess.TimeoutExpired:
        pass


def _log_since(path, offset):
    try:
        with open(path, "rb") as f:
            f.seek(offset)
            text = f.read().decode("utf-8", "replace")
    except OSError:
        return ""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return ""
    # A traceback: its last line, and where the last frame was.
    where = None
    for ln in lines:
        m = re.match(r'File "([^"]+)", line (\d+)', ln)
        if m:
            where = "%s, line %s" % (_short(m.group(1)), m.group(2))
    last = lines[-1]
    if last.startswith("pm: error: "):
        last = last[len("pm: error: "):]
    return (last + (" (%s)" % where if where else ""))[:600]


def _short(path):
    """``path`` relative to the checkout when it is in it."""
    from pmtool import server
    root = os.path.dirname(server.PKG_DIR)
    try:
        rel = os.path.relpath(path, root)
    except ValueError:
        return path
    return path if rel.startswith("..") else rel


# ---------------------------------------------------------------- successor

def read_handover(stream=None):
    """The hand-over data on stdin: ``{fd, ready_fd, token}``."""
    data = json.loads((stream or sys.stdin).read())
    if not (isinstance(data, dict) and isinstance(data.get("fd"), int)
            and isinstance(data.get("ready_fd"), int)
            and isinstance(data.get("token"), str)):
        raise ValueError("bad hand-over data")
    return data


def say_ready(handover, srv):
    """Tell the old server this one is ready to serve. Raises
    ``cli.PMError`` (the old server keeps serving) when the code on disk
    is not the build the old server checked: it changed while this process
    imported it, so which code runs here is unknown (the old server tries
    again once the files are settled)."""
    fd = handover["ready_fd"]
    want = handover.get("build")
    if want and srv.build != want:
        os.close(fd)
        from pmtool import cli
        raise cli.PMError("the code changed while the new server started "
                          "(build %s, expected %s)" % (srv.build, want))
    try:
        os.write(fd, (json.dumps({"pid": os.getpid(), "build": srv.build})
                      + "\n").encode())
    finally:
        os.close(fd)


def drain(srv, timeout=DRAIN_S):
    """After a hand-over: wait until no request has been in flight for a
    moment (or ``timeout``)."""
    deadline = time.monotonic() + timeout
    quiet = None
    while time.monotonic() < deadline:
        if srv.requests_in_flight():
            quiet = None
        elif quiet is None:
            quiet = time.monotonic()
        elif time.monotonic() - quiet >= 0.3:
            return
        time.sleep(0.02)


# ---------------------------------------------------------------- callers

def ask(state, info, dbfile, timeout=ASK_S):
    """Ask the self-restarting server ``state`` to hand over to the code on
    disk now (SIGUSR1) and wait for it; the new state. Raises
    ``cli.PMError`` saying why when it can't, leaving the old server
    running."""
    from pmtool import cli, server
    pid, host, port = state["pid"], state["host"], state["port"]
    if not server._identified(state, info, dbfile):
        raise cli.PMError(
            "the board server at %s runs older code, but pid %s can't be "
            "confirmed as a SkillPM board server for %s, so it was left "
            "alone; stop it yourself and rerun `pm serve --ensure`"
            % (state.get("url"), pid, dbfile))
    current = server.code_fingerprint()
    res = server._probe(host, port, "/api/build")
    before = (res[1] or {}).get("attempts", 0) if res and res[0] == 200 \
        and isinstance(res[1], dict) else 0
    os.kill(pid, signal.SIGUSR1)
    deadline = time.monotonic() + timeout
    waiting_since = None
    while time.monotonic() < deadline:
        st = server.read_state() or {}
        if st.get("pid") not in (None, pid):
            i = server._info(host, port)
            if i and i.get("pid") == st["pid"] and i.get("build") == current:
                return st
        res = server._probe(host, port, "/api/build")
        b = res[1] if res and res[0] == 200 and isinstance(res[1], dict) \
            else {}
        if b.get("restart_error") and b.get("failed_build") == current \
                and b.get("attempts", 0) > before:
            raise cli.PMError("the board server could not restart on the new "
                              "code, so it keeps running the old code: %s"
                              % b["restart_error"])
        if b.get("waiting"):
            waiting_since = waiting_since or time.monotonic()
            if time.monotonic() - waiting_since > 3:
                raise cli.PMError("the board server restarts by itself once "
                                  "the checkout is settled (now: %s)"
                                  % b["waiting"])
        else:
            waiting_since = None
        if st.get("pid") == pid and not server._pid_alive(pid):
            raise cli.PMError("the board server (pid %d) exited while it "
                              "restarted" % pid)
        time.sleep(0.1)
    raise cli.PMError("the board server (pid %d) did not move to the new "
                      "code within %ds" % (pid, timeout))
