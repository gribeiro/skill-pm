"""``pm serve --lan``: the board on this computer's network address too,
behind a passcode login (docs/lan.md).

The loopback listener stays exactly as it is. :func:`attach` adds a second
:class:`Listener` (a ``BoardServer`` with a :class:`Lan`) on the network
address, in a thread of the same process: its own Host/Origin allow-list,
its own page token, and :mod:`pmtool.lan_gate` in front of every request.
It shares the database, the request counters (a hand-over drains both) and
the self-restart watcher with the loopback server. A self-restart hands its
socket, settings and page token to the successor (:func:`handover_fields`,
``serve_handover``); ``SIGUSR2`` (``pm lan off``) closes it. Standard
library only."""

import ipaddress
import os
import re
import signal
import socket
import sys
import threading

from pmtool import cli, lan_gate, lan_passcode, lan_sessions

TEST_ENV = "PM_LAN_LOOPBACK_TEST"
NAME_RE = re.compile(r"^(?=.{1,253}$)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?"
                     r"(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$")
WARNING = (
    "pm: the board is reachable from your network at %s, behind the "
    "passcode login.\n"
    "pm: it is plain HTTP: anyone on this network can read the traffic, the "
    "passcode at login and the session cookie too. Fine on a home network "
    "you trust, not on a shared or public one.\n"
    "pm: a device that logs in acts as you: it can start, resume and stop "
    "agents, which spend money and run commands on this computer; it can't "
    "change model keys, plugins or hosts. Stop it with `pm lan off` (or `pm "
    "serve --stop`, or Ctrl-C).\n")


def _test_mode():
    return os.environ.get(TEST_ENV, "").strip() == "1"


def _url_host(addr):
    return "[%s]" % addr if ":" in addr else addr


def default_address():
    """The address of the interface with the default route (a UDP
    "connect" picks it; no packet is sent), or None."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def check_address(addr):
    """The address to bind for ``--lan ADDR``; ValueError saying why not."""
    raw = (addr or "").strip().strip("[]")
    try:
        ip = ipaddress.ip_address(raw)
    except ValueError:
        raise ValueError("--lan takes this computer's network address, such "
                         "as 192.168.1.20 (got %r)" % addr) from None
    if ip.is_loopback:
        if _test_mode():
            return str(ip)
        raise ValueError("%s is the loopback address, where the board "
                         "already listens without a login; give this "
                         "computer's network address" % ip)
    if ip.is_unspecified:
        raise ValueError("%s means every network interface; give one "
                         "address (no wildcard)" % ip)
    if ip.is_multicast or ip.is_reserved:
        raise ValueError("%s is not an address of this computer" % ip)
    if ip.version == 6 and ip.is_link_local:
        raise ValueError("%s is an IPv6 link-local address; use an IPv4 or "
                         "a unique local IPv6 address" % ip)
    if ip.is_global:
        raise ValueError("%s is a public internet address; the board is "
                         "only opened to a local network (a private "
                         "address such as 192.168.x.x)" % ip)
    return str(ip)


def check_name(name):
    n = (name or "").strip().lower().rstrip(".")
    if not NAME_RE.match(n):
        raise ValueError("--lan-name takes a host name such as mymac.local "
                         "(got %r; no wildcards)" % name)
    return n


class Lan:
    """The network listener's settings and its login state."""

    def __init__(self, address, port=None, names=(), home=None):
        self.address = address
        self.port = port            # None: the loopback listener's port
        self.names = list(names)
        # Tests bind 127.0.0.1 and must still meet the gate.
        self.trust_loopback = not _test_mode()
        self.passcode_path = lan_passcode.path(home)
        self.store = lan_sessions.Store(lan_sessions.path(home))
        self.limiter = lan_sessions.Limiter()
        self.session_s = lan_sessions.SESSION_S
        self._pc = (None, None)
        self._pc_lock = threading.Lock()

    def host_names(self):
        return [_url_host(self.address)] + self.names

    def url(self):
        return "http://%s:%d/" % (_url_host(self.address), self.port)

    def passcode_id(self):
        """The stored passcode's id (re-read when the file changes), or
        None when there is none."""
        try:
            st = os.stat(self.passcode_path)
            stamp = (st.st_ino, st.st_size, st.st_mtime_ns)
        except OSError:
            return None
        with self._pc_lock:
            if self._pc[0] != stamp:
                self._pc = (stamp, lan_passcode.record_id(
                    lan_passcode.load(p=self.passcode_path)))
            return self._pc[1]

    def gate(self, handler):
        return lan_gate.gate(handler, self)

    def describe(self):
        return {"url": self.url(), "address": self.address,
                "port": self.port, "names": list(self.names),
                "sessions": len(self.store.live(self.passcode_id()))}


def _server():
    from pmtool import server
    return server


def _listener_class():
    server = _server()

    class Listener(server.BoardServer):
        """The network listener: a BoardServer with a Lan, sharing the
        loopback server's database, counters and watcher."""

        def __init__(self, primary, lan, sock_fd=None, token=None):
            self.primary = primary
            super().__init__(port=lan.port, db_path=primary.db_path,
                             sock_fd=sock_fd, lan=lan, token=token)
            lan.port = self.port
            self.build = primary.build  # the code this process runs
            self.repo_hint = primary.repo_hint
            self.no_plugins = getattr(primary, "no_plugins", False)

        handing_over = property(lambda s: s.primary.handing_over,
                                lambda s, v: None)
        watcher = property(lambda s: getattr(s.primary, "watcher", None),
                           lambda s, v: None)
        quiet = property(lambda s: getattr(s.primary, "quiet", False),
                         lambda s, v: None)

        def track(self, n, write):
            self.primary.track(n, write)

        def requests_in_flight(self):
            return self.primary.requests_in_flight()

    return Listener


# ---------------------------------------------------------------- serve

def refusal():
    """Why this process may not open the board to the network, or None."""
    from pmtool import plugin_trust
    agent = plugin_trust.agent_problem()
    if agent:
        return ("only you can open the board to your network: %s. Run it "
                "yourself in a terminal" % agent)
    return None


def _need_passcode(home=None):
    if lan_passcode.load(home) is None:
        raise cli.PMError("set a passcode first: `pm lan passcode` (or `pm "
                          "lan passcode --generate`); the board is not "
                          "opened to the network without one")


def from_args(args):
    """The :class:`Lan` for ``pm serve --lan`` (checked: no agent, a
    passcode, a usable address and names); PMError saying why not."""
    why = refusal()
    if why:
        raise cli.PMError(why)
    _need_passcode()
    addr = args.lan
    if addr in (None, "", "auto"):
        addr = default_address()
        if addr is None:
            raise cli.PMError("no network address found; give one: pm serve "
                              "--lan 192.168.1.20")
    addr = check_address(addr)
    names = [check_name(n) for n in (getattr(args, "lan_name", None) or [])]
    port = getattr(args, "lan_port", None)
    if port is not None and not 0 <= port <= 65535:
        raise ValueError("invalid --lan-port %r (expected 0-65535)" % port)
    return Lan(addr, port, names)


def from_handover(data):
    """The :class:`Lan` a hand-over carries (the user opened it when the
    first server started), or None when the passcode is gone since."""
    lan = Lan(data["address"], data["port"], data.get("names") or [])
    if lan.passcode_id() is None:
        try:
            os.close(data["fd"])
        except (OSError, KeyError, TypeError):
            pass
        sys.stderr.write("pm: no passcode is set any more, so the new "
                         "server does not listen on the network\n")
        return None
    return lan


def attach(srv, lan, handover=None, out=None, signals=True):
    """Start the network listener next to the loopback server ``srv``
    (``signals``: ``SIGUSR2`` closes it; in-process tests pass False)."""
    data = (handover or {}).get("lan") or {}
    if lan.port is None:
        lan.port = srv.port
    try:
        lst = _listener_class()(srv, lan, sock_fd=data.get("fd"),
                                token=data.get("token"))
    except OSError as e:
        raise cli.PMError("could not listen on %s port %d: %s"
                          % (lan.address, lan.port, e.strerror or e)) from None
    t = threading.Thread(target=lst.serve_forever, args=(0.25,),
                         name="pm-lan-listener", daemon=True)
    lst.thread = t
    srv.lan_listener = lst
    t.start()
    if signals and threading.current_thread() is threading.main_thread():
        try:
            signal.signal(signal.SIGUSR2, lambda *_: threading.Thread(
                target=stop, args=(srv,), daemon=True).start())
        except (ValueError, OSError, AttributeError):
            pass
    if out is not None:
        out.write(WARNING % lan.url())
        out.flush()
    return lst


def stop(srv):
    """Close ``srv``'s network listener; True if one was open."""
    lst = getattr(srv, "lan_listener", None)
    if lst is None:
        return False
    srv.lan_listener = None
    lst.shutdown()
    lst.server_close()
    return True


def handover_fields(srv):
    """What the successor needs to keep the network listener: its socket
    (passed with ``pass_fds``) and settings (``server.handover_data`` adds
    its page token)."""
    lst = getattr(srv, "lan_listener", None)
    if lst is None:
        return None
    lan = lst.lan
    return {"fd": lst.socket.fileno(), "address": lan.address,
            "port": lan.port, "names": lan.names}


def handover_fds(srv):
    lst = getattr(srv, "lan_listener", None)
    return (lst.socket.fileno(),) if lst is not None else ()


def describe(srv):
    primary = getattr(srv, "primary", srv)
    lst = getattr(primary, "lan_listener", None)
    return lst.lan.describe() if lst is not None else None


# ---------------------------------------------------------------- CLI

def spawn_args(lan):
    out = ["--lan", lan.address]
    if lan.port is not None:
        out += ["--lan-port", str(lan.port)]
    for n in lan.names:
        out += ["--lan-name", n]
    return out


def probe(host, port):
    """The running server's ``lan`` (``GET /api/lan``), or None."""
    res = _server()._probe(host, port, "/api/lan")
    if res and res[0] == 200 and isinstance(res[1], dict):
        return res[1].get("lan")
    return None


def ensure(ctx, args):
    """``pm serve --ensure --lan``: the detached board with the network
    listener; a running board without it (or with other settings) is
    stopped and started again."""
    server = _server()
    lan = from_args(args)
    state = server.running_server()
    restarted = False
    port = args.port
    if state is not None:
        have = probe(state["host"], state["port"])
        want_port = lan.port if lan.port is not None else state["port"]
        if not (have and have.get("address") == lan.address
                and have.get("port") == want_port
                and sorted(have.get("names") or []) == sorted(lan.names)):
            server.stop_server()
            restarted = True
        port = state["port"]
    state, reused, reason = server.ensure_server(
        args.host, port, ctx.repo, extra=spawn_args(lan))
    have = probe(state["host"], state["port"])
    if not have:
        raise cli.PMError("the board started but does not listen on the "
                          "network; see %s" % os.path.join(
                              server.state_dir(), server.LOG_FILE))
    data = {"url": state["url"], "pid": state["pid"], "port": state["port"],
            "reused": reused, "restarted": restarted or reason is not None,
            "lan": have}
    if not ctx.json:
        sys.stderr.write(WARNING % have["url"])
    return data, state["url"]


def status_line(state):
    """``(lan, text)`` for ``pm serve --status``."""
    have = probe(state["host"], state["port"])
    if not have:
        return None, "pm: not reachable from your network (loopback only)"
    return have, ("pm: reachable from your network at %s (passcode login, "
                  "plain HTTP; %d device%s logged in)"
                  % (have["url"], have.get("sessions", 0),
                     "" if have.get("sessions", 0) == 1 else "s"))
