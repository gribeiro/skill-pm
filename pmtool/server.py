"""``pm serve``: a local board served straight from the SQLite store.

Standard library only. A ``ThreadingHTTPServer`` bound to a loopback
address serves a small JSON API over :mod:`pmtool.db` plus the static files
in ``pmtool/static/`` (the board page). Each request opens its own SQLite
connection, since connections must not be shared across threads.

API (all JSON; errors are ``{"error": "..."}``). Each route is registered
by a module in ``pmtool/routes/`` (one per feature; see that package), and
this table is built from those registrations::

<API>

Security, since any web page the user visits can talk to localhost:

* only loopback bind addresses are accepted;
* the ``Host`` header must name this server (loopback name + bound port),
  which defeats DNS rebinding;
* POST and PUT need ``Content-Type: application/json`` (not sendable cross-origin
  without a CORS preflight, which this server never approves) and, when an
  ``Origin`` header is present, it must be this server's own origin;
* every write (any method but GET under ``/api/``) needs the page token in
  ``X-PM-Token``: random per server process, only ever in the served
  ``index.html`` (``<meta name="pm-write-token">``), never logged or stored.
  It keeps agents and scripts on the same machine from writing through the
  API by accident (their text would be stored as the user's, unmasked); it
  does not stop one that reads the page to get it (see README, Security);
* request bodies are capped at 64 KiB, except a route that takes a file
  (``raw_body``: ``application/octet-stream``, its own cap, e.g. an
  image's 8 MB); no CORS headers are ever sent.

``pm serve --ensure`` starts a detached server (or reuses a running one)
and records it in ``<state dir>/serve.json``; ``--stop`` and ``--status``
act on that record. ``--ensure`` restarts a server whose ``build`` differs
from the code on disk (or that has none), so a server started before a merge
doesn't keep running old Python against new static files. The server
``--ensure`` starts (``--detached``) also restarts itself when its code on
disk changes, handing its socket and write token to a successor
(:mod:`pmtool.serve_handover`). The state dir is ``$PM_HOME`` if set, else the
directory holding the database (``pmtool.home``: ``~/.skillpm`` by default).

Page routes: ``/``, ``/squads`` (squad overview), ``/squad/<name>`` (one
squad's lanes) and ``/settings[/<section>]`` all serve ``index.html``;
``app.js`` picks the view from the path.
"""

import argparse
import hashlib
import http.client
import http.server
import json
import logging
import mimetypes
import os
import re
import secrets
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser

from pmtool import (board_assets, cli, db, paths, routes, serve_handover,
                    serve_presence, state_file, static_cache)
from pmtool.routes import HTTPError
# Re-exported for older callers and tests.
from pmtool.routes.core import EVENTS_DEFAULT_LIMIT, EVENTS_MAX_LIMIT  # noqa: F401
from pmtool.routes.tasks import (CREATE_FIELDS, EDITABLE_FIELDS,  # noqa: F401
                                 TASK_EVENTS_LIMIT, TASK_EVENTS_MAX_LIMIT)

PKG_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(PKG_DIR, "static")
MAX_BODY = 64 * 1024
# The header a board write carries the page token in, the <meta> the page
# gets it from, and the header a refusal for a missing/wrong token carries
# (api.js then refetches the token and retries once).
TOKEN_HEADER = "X-PM-Token"
TOKEN_META = "pm-write-token"
TOKEN_REFUSED_HEADER = "X-PM-Token-Refused"
TOKEN_REFUSED = ("this write needs the board page's token; use the board, "
                 "or the pm CLI (agents: write to the task store only "
                 "through pm, never through the board's HTTP API)")

# Names accepted for --host, mapped to the address actually bound.
LOOPBACK_HOSTS = {"127.0.0.1": "127.0.0.1", "localhost": "127.0.0.1",
                  "::1": "::1"}
# Host-header names that refer to each bound address.
_HOST_ALIASES = {"127.0.0.1": ("127.0.0.1", "localhost"),
                 "::1": ("[::1]", "localhost")}


def _code_files(root):
    """The files :func:`code_fingerprint` covers, relative to ``root``
    with ``/`` separators, sorted."""
    files = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames
                             if d not in ("__pycache__", "static")
                             and not d.startswith("."))
        for name in filenames:
            if name.endswith(".py") and not name.startswith("."):
                files.append(os.path.relpath(os.path.join(dirpath, name),
                                             root))
    static = os.path.join(root, "static")
    for dirpath, dirnames, filenames in os.walk(static):
        dirnames[:] = sorted(d for d in dirnames
                             if d != "__pycache__" and not d.startswith("."))
        for name in filenames:
            if not name.startswith("."):
                files.append(os.path.relpath(os.path.join(dirpath, name),
                                             root))
    return sorted(f.replace(os.sep, "/") for f in files)


def code_signature(root=PKG_DIR):
    """``(path, size, mtime)`` of every file :func:`code_fingerprint`
    covers: cheap to compute, and it changes whenever the files do
    (:mod:`pmtool.serve_handover` hashes again only then)."""
    out = []
    for rel in _code_files(root):
        try:
            st = os.stat(os.path.join(root, *rel.split("/")))
        except OSError:
            continue
        out.append((rel, st.st_size, st.st_mtime_ns))
    return tuple(out)


def code_fingerprint(root=PKG_DIR):
    """Short hash of the board's code: every ``*.py`` under ``root`` (its
    subpackages too, such as ``routes/``) and everything in ``<root>/static``.

    Covers each file's path relative to ``root`` and its contents, skipping
    ``__pycache__`` and dotfiles, so it changes whenever a merge changes the
    Python or the page, and is stable otherwise.
    """
    h = hashlib.sha256()
    for rel in _code_files(root):
        full = os.path.join(root, *rel.split("/"))
        if not os.path.isfile(full):
            continue
        with open(full, "rb") as f:
            data = f.read()
        h.update(b"%s\0%d\0" % (rel.encode("utf-8"), len(data)))
        h.update(data)
    return h.hexdigest()[:12]


def _url_host(addr):
    return "[%s]" % addr if ":" in addr else addr


# The browser went away mid-request (a navigation while a poll was in
# flight): a normal disconnect, not an error.
CLIENT_GONE = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)
_log = logging.getLogger("pmtool.server")


class BoardServer(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        # A dropped connection gets one debug line, not socketserver's
        # traceback; anything else is still printed in full.
        err = sys.exc_info()[1]
        if isinstance(err, CLIENT_GONE):
            _log.debug("client %s went away: %r", client_address, err)
            return
        super().handle_error(request, client_address)

    def __init__(self, host="127.0.0.1", port=8765, db_path=None,
                 sock_fd=None, lan=None, token=None):
        # ``lan`` (a pmtool.lan_serve.Lan): this is the network listener of
        # `pm serve --lan`, behind the passcode gate (docs/lan.md).
        self.lan = lan
        from pmtool import event_host
        event_host.board_process()  # its events are the board user's
        if lan is None and host not in LOOPBACK_HOSTS:
            raise ValueError(
                "refusing to serve on %r: the board has no authentication, "
                "so --host must be one of %s"
                % (host, ", ".join(sorted(LOOPBACK_HOSTS))))
        if not 0 <= int(port) <= 65535:
            raise ValueError("invalid port %r (expected 0-65535)" % port)
        addr = LOOPBACK_HOSTS[host] if lan is None else lan.address
        self.address_family = (socket.AF_INET6 if ":" in addr
                               else socket.AF_INET)
        self.db_path = str(db_path if db_path is not None else db.db_path())
        # The code this process runs (static files are read per request, so
        # this is the build the page should match).
        self.build = code_fingerprint()
        # Where /api/x/gitlinks looks for the project's repository first (the
        # CLI's --repo, else the working directory).
        self.repo_hint = os.getcwd()
        # Requests being answered (writes among them), for a hand-over
        # (pmtool.serve_handover): it waits for writes, then drains.
        self._busy_lock = threading.Lock()
        self._busy = [0, 0]
        self.handing_over = False
        self.watcher = None  # serve_handover.Watcher of a detached server
        if sock_fd is None:
            super().__init__((addr, port), BoardHandler)
        else:
            # A hand-over: serve on the old server's listening socket.
            super().__init__((addr, port), BoardHandler,
                             bind_and_activate=False)
            self.socket.close()
            self.socket = socket.socket(fileno=sock_fd)
            self.server_address = self.socket.getsockname()
        # Non-blocking accept: two processes share the socket during a
        # hand-over, and the one that loses a connection must not block.
        self.socket.setblocking(False)
        self.addr = addr
        self.port = self.server_address[1]
        names = _HOST_ALIASES[addr] if lan is None else lan.host_names()
        self.allowed_hosts = {"%s:%d" % (n, self.port) for n in names}
        self.allowed_origins = {"http://" + h for h in self.allowed_hosts}
        self.url = "http://%s:%d/" % (_url_host(addr), self.port)
        # The page token board writes must carry (TOKEN_HEADER): new for
        # each server process, handed out only inside index.html.
        # (``token``: the one a hand-over passes on, for its network
        # listener; the loopback one is set by cmd_serve.)
        self.write_token = token or secrets.token_urlsafe(32)

    def connect(self):
        return db.connect(self.db_path)

    def get_request(self):
        conn, addr = self.socket.accept()
        conn.setblocking(True)
        return conn, addr

    def track(self, n, write):
        with self._busy_lock:
            self._busy[0] += n
            if write:
                self._busy[1] += n

    def requests_in_flight(self):
        return self._busy[0]

    def writes_in_flight(self):
        return self._busy[1]

    def restart_status(self, disk=None):
        """What ``/api/build`` says about restarting by itself; ``disk`` is
        the build on disk the caller just read (see ``Watcher.status``)."""
        if self.watcher is None:
            return {"self_restart": False, "restarting": False,
                    "waiting": None, "restart_error": None,
                    "failed_build": None, "attempts": 0}
        return self.watcher.status(disk)


class BoardHandler(http.server.BaseHTTPRequestHandler):
    server_version = "pm-board"
    protocol_version = "HTTP/1.1"

    # ------------------------------------------------------------ plumbing

    def log_message(self, fmt, *args):
        if not getattr(self.server, "quiet", False):
            super().log_message(fmt, *args)

    def __getattr__(self, name):
        # A method some API route uses (POST, PUT, ...) goes to the route
        # table; any other gets a JSON 405, not a 501.
        if name.startswith("do_"):
            method = name[3:]
            if method != "GET" and method in routes.methods():
                return lambda: self._dispatch(lambda: self._write(method))
            return self._method_not_allowed
        raise AttributeError(name)

    def _method_not_allowed(self):
        self._dispatch(lambda: self._raise(
            HTTPError(405, "method %s not allowed" % self.command,
                      {"Allow": _allow_header(self._split()[0])})))

    @staticmethod
    def _raise(err):
        raise err

    def send_error(self, code, message=None, explain=None):
        # Used by BaseHTTPRequestHandler for malformed requests.
        self.close_connection = True
        self._send_json(code, {"error": message or
                               self.responses.get(code, ("error",))[0]})

    def _send(self, status, body, content_type, headers=None,
              cache="no-store"):
        """Send ``body``; a 304 (``static_cache``) sends its headers, with
        the length the 200 would have had, and no body. ``headers``
        replace the defaults of the same name and add the others."""
        self.send_response(status)
        out = {"Content-Type": content_type,
               "Content-Length": str(len(body)),
               "X-Content-Type-Options": "nosniff",
               "Referrer-Policy": "no-referrer",
               "Content-Security-Policy":
                   "default-src 'self'; frame-ancestors 'none'",
               "Cache-Control": cache}
        names = {k.lower(): k for k in out}
        for k, v in (headers or {}).items():
            out[names.pop(k.lower(), k)] = v
        for k, v in out.items():
            self.send_header(k, v)
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD" and status != 304:
            self.wfile.write(body)

    def _send_json(self, status, obj, headers=None):
        body = json.dumps(obj, sort_keys=True, ensure_ascii=False,
                          default=str).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8", headers)

    def _dispatch(self, func):
        srv = self.server
        track = getattr(srv, "track", None)
        write = self.command not in ("GET", "HEAD")
        self._body_read = False  # per request: a kept-alive handler serves many
        if track:
            track(1, write)
        if getattr(srv, "handing_over", False):
            self.close_connection = True  # the next request goes to the new one
        try:
            self._dispatch_one(func)
        finally:
            if track:
                track(-1, write)

    def _dispatch_one(self, func):
        try:
            self._check_host()
            # The network listener's login gate, in front of routing.
            lan = getattr(self.server, "lan", None)
            if lan is not None and lan.gate(self):
                return
            func()
        except CLIENT_GONE as e:
            # No one is left to read a reply, so don't try a 500.
            self.close_connection = True
            _log.debug("%s %s: client went away: %r", self.command,
                       self.path, e)
        except HTTPError as e:
            if self.command not in ("GET", "HEAD"):
                # The body may be unread; don't reuse the connection.
                self.close_connection = True
            body = {"error": e.message}
            if e.field:
                body["field"] = e.field
            self._send_json(e.status, body, e.headers)
            if self.command not in ("GET", "HEAD") and \
                    not getattr(self, "_body_read", False):
                self._linger()
        except KeyError as e:
            self._send_json(404, {"error": cli._err_text(e)})
        except ValueError as e:
            self._send_json(400, {"error": str(e)})
        except Exception as e:  # never leak a traceback to the client
            self.log_error("internal error: %r", e)
            self._send_json(500, {"error": "internal error: %s"
                                  % type(e).__name__})

    LINGER_S = 2.0
    LINGER_BYTES = 8 << 20

    def _linger(self):
        """After refusing a write without reading its body (413, 415, a bad
        token): half-close, then discard what the client still sends until
        it closes (at most LINGER_S seconds, LINGER_BYTES bytes). Closing a
        socket with unread data sends a reset, and a client still sending
        its body got ConnectionResetError or BrokenPipeError instead of the
        answer (1865 of 2000 1 MB POSTs; test_guards' 70 KB one under
        load)."""
        sock = self.connection
        try:
            self.wfile.flush()
            sock.shutdown(socket.SHUT_WR)
            deadline = time.monotonic() + self.LINGER_S
            got = 0
            while got < self.LINGER_BYTES:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                sock.settimeout(left)
                chunk = sock.recv(65536)
                if not chunk:
                    break
                got += len(chunk)
        except OSError:
            pass
        self.close_connection = True

    def _check_host(self):
        host = (self.headers.get("Host") or "").strip().lower()
        if host not in self.server.allowed_hosts:
            self.close_connection = True
            raise HTTPError(400, "invalid Host header %r" % host)

    def _split(self):
        parsed = urllib.parse.urlsplit(self.path)
        query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
        return parsed.path, {k: v[-1] for k, v in query.items()}

    @staticmethod
    def _api_parts(path):
        parts = [urllib.parse.unquote(p) for p in path.split("/")[2:]]
        if parts and parts[-1] == "":
            parts.pop()
        return parts

    # ------------------------------------------------------------ methods

    def do_GET(self):
        self._dispatch(self._get)

    def do_HEAD(self):
        self._dispatch(self._get)

    def _get(self):
        path, query = self._split()
        if path == "/api" or path.startswith("/api/"):
            self._api("GET", path, query)
        else:
            self._static(path)

    def _write(self, method):
        path, query = self._split()
        if path == "/api" or path.startswith("/api/"):
            self._api(method, path, query)
        elif method in ("POST", "PUT"):
            raise HTTPError(404, "not found: %s" % path)
        else:
            # Pages and static files are GET/HEAD only.
            raise HTTPError(405, "method %s not allowed" % self.command,
                            {"Allow": "GET, HEAD"})

    def _api(self, method, path, query):
        """Run the route registered for ``method`` on ``path``
        (``pmtool/routes/``): 404 for a path no route has, 405 for one
        that exists for other methods. Writes pass the Origin check and
        must carry a JSON object before the handler runs."""
        try:
            self._api_route(method, path, query)
        finally:
            _plugins_after_request(self.server)

    def _api_route(self, method, path, query):
        parts = self._api_parts(path)
        found = routes.match(method, parts)
        if found is None:
            if routes.methods_for(parts):
                raise HTTPError(405, "method %s not allowed" % self.command,
                                {"Allow": _allow_header(path)})
            raise HTTPError(404, "not found: %s" % (
                "/api/" + "/".join(parts) if method == "GET" else path))
        r, params = found
        req = routes.Request(self.server, parts, params, query,
                             client_address=self.client_address,
                             headers=self.headers)
        try:
            if method != "GET":
                self._check_origin()
                self._check_token()
            if r.guard:
                r.guard(req)
            if r.raw_body:
                req.raw = self._read_raw(r)
            elif r.body:
                req.body = self._read_json()
            result = r.handler(req)
        finally:
            req.close()
        if isinstance(result, routes.Raw):
            self._send(result.status, result.body, result.content_type,
                       result.headers)
            return
        status, headers = 200, None
        if isinstance(result, tuple):
            status, result, headers = result
        self._send_json(status, result, headers)

    # ------------------------------------------------------------ guards

    def _check_origin(self):
        origin = self.headers.get("Origin")
        if origin is not None and origin.strip().lower() not in \
                self.server.allowed_origins:
            self.close_connection = True
            raise HTTPError(403, "cross-origin request refused (Origin %r)"
                            % origin)

    def _check_token(self):
        """Every write carries the page token (TOKEN_HEADER). The refusal
        never echoes what was sent."""
        sent = self.headers.get(TOKEN_HEADER) or ""
        if not secrets.compare_digest(sent.encode("utf-8", "replace"),
                                      self.server.write_token.encode()):
            self.close_connection = True
            raise HTTPError(403, TOKEN_REFUSED,
                            {TOKEN_REFUSED_HEADER: "missing" if not sent
                             else "wrong"})

    def _read_body(self, ctype_want, max_body, too_large=None):
        """The request's body (bytes): Content-Type ``ctype_want``, a
        ``Content-Length`` of at most ``max_body`` (checked before a byte
        is read; ``too_large(length)`` gives the 413's words), no chunked
        bodies."""
        ctype = (self.headers.get("Content-Type") or "").split(";")[0]
        if ctype.strip().lower() != ctype_want:
            self.close_connection = True
            raise HTTPError(415, "Content-Type must be %s" % ctype_want)
        if self.headers.get("Transfer-Encoding"):
            self.close_connection = True
            raise HTTPError(400, "chunked request bodies are not supported")
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            self.close_connection = True
            raise HTTPError(411, "Content-Length required") from None
        if length < 0:
            self.close_connection = True
            raise HTTPError(400, "invalid Content-Length")
        if length > max_body:
            self.close_connection = True
            raise HTTPError(413, too_large(length) if too_large else
                            "request body too large (max %d bytes)"
                            % max_body)
        raw = self.rfile.read(length)
        self._body_read = True
        return raw

    def _read_raw(self, r):
        """A ``raw_body`` route's body: ``application/octet-stream``, at
        most ``r.max_body`` bytes, all of it."""
        raw = self._read_body("application/octet-stream", r.max_body,
                              r.too_large)
        if len(raw) != int(self.headers.get("Content-Length")):
            self.close_connection = True
            raise HTTPError(400, "the request body ended early")
        return raw

    def _read_json(self):
        raw = self._read_body("application/json", MAX_BODY)
        try:
            body = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise HTTPError(400, "request body is not valid JSON") from None
        if not isinstance(body, dict):
            raise HTTPError(400, "request body must be a JSON object")
        return body

    # ------------------------------------------------------------ static

    def _static(self, path):
        from pmtool.plugins import board as plugin_board
        if plugin_board.serve_static(self, path):
            return
        # Files go out with validators (pmtool/static_cache.py: a reload
        # moves no bodies, changed code is fetched at once); the page is
        # no-store, as it carries the write token.
        if path == "/" + board_assets.GENERATED:
            static_cache.send(self, board_assets.modules_js().encode("utf-8"),
                              "text/javascript; charset=utf-8")
            return
        full = resolve_static("/" if _is_page_route(path) else path,
                              root=STATIC_DIR)
        if full is None:
            raise HTTPError(404, "not found: %s" % path)
        page = full == os.path.join(os.path.realpath(STATIC_DIR), "index.html")
        if page:
            # The feature stylesheets, module preloads and shortcut entries
            # are found in static/ (pmtool/board_assets.py).
            body = board_assets.with_write_token(
                static_cache.with_mark(board_assets.index_html(), STATIC_DIR),
                TOKEN_META, self.server.write_token).encode("utf-8")
        else:
            with open(full, "rb") as f:
                body = f.read()
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript",
                                                  "application/json"):
            ctype += "; charset=utf-8"
        if page:
            self._send(200, body, ctype)
        else:
            static_cache.send(self, body, ctype)


# ---------------------------------------------------------------- helpers

_plugins_checked = [0.0]


def _plugins_after_request(server):
    """After an API request (every route goes through ``_api``; static
    files never write events): hand the request's committed events to the
    plugins' event hooks and pick up enable/disable changes (at most every
    ``boot.SYNC_INTERVAL`` seconds). Until some plugin is enabled no kernel
    exists and this is a rate-limited pref read. Never raises."""
    if getattr(server, "no_plugins", False):
        return
    try:
        from pmtool.plugins import boot
        if boot.kernel() is None:
            now = time.monotonic()
            if now - _plugins_checked[0] < boot.SYNC_INTERVAL:
                return
            _plugins_checked[0] = now
            if boot.wanted():
                boot.mount_server(server)
            return
        boot.flush_events("server")
        boot.sync()
    except Exception:
        pass


def _allow_header(path):
    """The ``Allow`` header for a 405 on ``path``: the methods its routes
    accept (``GET, HEAD`` for pages and static files; every method the
    server handles for an API path that matches no route)."""
    if path == "/api" or path.startswith("/api/"):
        found = routes.methods_for(BoardHandler._api_parts(path))
        return routes.allow(found or routes.methods())
    return "GET, HEAD"


def _is_page_route(path):
    """True for the board's client-side views, which serve index.html."""
    if path in ("/squads", "/squads/", "/settings", "/settings/",
                "/triage", "/triage/"):
        return True
    if path.startswith("/") and "." not in path and path.count("/") <= 2 and \
            (path[:-1] if path.endswith("/") else path) in \
            board_assets.page_routes():
        return True  # a feature's page (pageRoute() in its module)
    if "." not in path and path.count("/") <= 2:
        from pmtool.plugins import pages as plugin_pages
        if plugin_pages.is_plugin_page(path):
            return True  # a mounted plugin's page (provides.pages)
    parts = path.split("/")
    if len(parts) in (3, 4) and parts[1] == "settings" and \
            re.match(r"^[a-z]{1,32}$", parts[2]) and parts[3:] in ([], [""]):
        return True  # /settings/<section> (settings.js)
    return (len(parts) == 3 and parts[1] == "squad" and parts[2] != ""
            or len(parts) == 4 and parts[1] == "squad" and parts[2] != ""
            and parts[3] == "")


def resolve_static(url_path, root=STATIC_DIR):
    """Absolute path of the static file for ``url_path``, or None.

    Rejects traversal (``..``), encoded separators, NUL bytes, dotfiles and
    anything that resolves (symlinks included) outside ``root``.
    """
    path = urllib.parse.unquote(url_path)
    if "\x00" in path or "\\" in path:
        return None
    if path in ("", "/"):
        path = "/index.html"
    segments = path.split("/")[1:]
    if any(s in ("", ".", "..") or s.startswith(".") for s in segments):
        return None
    root_real = os.path.realpath(root)
    full = os.path.realpath(os.path.join(root_real, *segments))
    if os.path.commonpath([root_real, full]) != root_real:
        return None
    return full if os.path.isfile(full) else None


# ---------------------------------------------------------------- daemon

BIN_PM = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "bin", "pm")
STATE_FILE = "serve.json"
LOG_FILE = "serve.log"
PORT_TRIES = 21           # the requested port plus the next 20
PROBE_TIMEOUT = 1.0       # seconds per health check
# A second, longer check before a recorded server that is still a live
# `pm serve` is taken for dead: on a loaded machine it can miss the first.
BUSY_PROBE_TIMEOUT = 10.0
START_TIMEOUT = 10.0      # seconds to wait for a new server to answer
STOP_TIMEOUT = 5.0        # seconds to wait after SIGTERM

# Popen objects for servers started by this process, so they can be reaped.
_CHILDREN = {}


def state_dir():
    """Where serve.json / serve.log live: $PM_HOME, else the DB's dir."""
    return paths.state_dir()


def _state_path():
    return os.path.join(state_dir(), STATE_FILE)


def read_state():
    """serve.json's object, None when there is none, ``{}`` when it can't
    be read (treated as stale). Only the final file is read
    (:mod:`pmtool.state_file`)."""
    try:
        state = state_file.load_json(_state_path())
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {}  # unreadable: treat as stale
    return state if isinstance(state, dict) else {}


def _write_state(state):
    """Write serve.json through a temp file of this write's own: two
    ``pm serve`` processes starting at once never rename each other's."""
    state_file.write_json(_state_path(), state, newline=True)


def _remove_state():
    try:
        os.unlink(_state_path())
    except FileNotFoundError:
        pass


def _pid_alive(pid):
    if not isinstance(pid, int) or pid <= 0:
        return False
    proc = _CHILDREN.get(pid)
    if proc is not None:
        if proc.poll() is not None:
            _CHILDREN.pop(pid, None)
            return False
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _serve_check(pid):
    """Whether ``pid``'s command line is a ``pm serve`` (see
    :func:`_is_serve_cmd`): True, False, or None when ``ps`` gave no
    answer (it failed, timed out, or printed only ``(Python)`` on a busy
    machine: :func:`squad_runtime.ps_command`). None is "check again",
    never "not a server": read as not one, ``--stop`` forgot a live
    board's record and ``pm lan off`` skipped a board still open to the
    network."""
    from pmtool import squad_runtime
    state, cmd = squad_runtime.ps_command(pid)
    if state == "unknown":
        return None
    return state == "ok" and _is_serve_cmd(cmd)


def _is_serve_process(pid, unknown=False):
    """:func:`_serve_check` as a bool; ``unknown`` when ``ps`` gave no
    answer (default False: not confirmed, so not trusted)."""
    check = _serve_check(pid)
    return unknown if check is None else check


BUSY_PS_TEXT = ("couldn't check that pid %s is a pm serve process: ps failed "
                "or timed out (the machine may be busy); nothing was %s, try "
                "again")


def _is_serve_cmd(command):
    """True if the command line ``command`` runs pm (``.../pm`` or
    ``-m pmtool``) with a ``serve`` argument after it.

    Not just "serve" anywhere: the test runner's command line names test
    classes such as ``test_serve_ensure``, and a checkout's path can be
    ``.../board-prefs-server/``; a test that records its own pid as the
    server's would then SIGTERM itself on ``--stop``."""
    words = command.split()
    for i, w in enumerate(words):
        if (os.path.basename(w) == "pm"
                or (w == "pmtool" and i and words[i - 1] == "-m")):
            return "serve" in words[i + 1:]
    return False


def _probe(host, port, path, timeout=None):
    """(status, parsed JSON or None) for GET path, or None if unreachable."""
    addr = LOOPBACK_HOSTS.get(host, host)
    conn = http.client.HTTPConnection(
        addr, port, timeout=PROBE_TIMEOUT if timeout is None else timeout)
    try:
        conn.putrequest("GET", path, skip_host=True,
                        skip_accept_encoding=True)
        conn.putheader("Host", "%s:%d" % (_url_host(addr), port))
        conn.endheaders()
        resp = conn.getresponse()
        body = resp.read()
    except (OSError, http.client.HTTPException):
        return None
    finally:
        conn.close()
    try:
        data = json.loads(body)
    except ValueError:
        data = None
    return resp.status, data


def _info(host, port):
    """The server's ``/api/info`` dict, or None if it doesn't answer one."""
    res = _probe(host, port, "/api/info")
    if res is None or res[0] != 200 or not isinstance(res[1], dict):
        return None
    return res[1]


def stale_reason(info, current=None):
    """Why a server whose ``/api/info`` is ``info`` runs other code than
    the checkout (``code_fingerprint()``), or None if it's current."""
    if info is None:
        return "the running server has no /api/info (older code)"
    build = info.get("build")
    if not build:
        return "the running server reports no build (older code)"
    current = code_fingerprint() if current is None else current
    if build != current:
        return ("the running server's code (build %s) differs from the "
                "code on disk (build %s)" % (build, current))
    return None


def _healthy(host, port, timeout=None):
    res = _probe(host, port, "/api/projects", timeout)
    return res is not None and res[0] == 200


def _port_in_use(addr, port):
    if not 0 < port <= 65535:
        return True  # not a usable port; bind() would raise OverflowError
    family = socket.AF_INET6 if ":" in addr else socket.AF_INET
    s = socket.socket(family, socket.SOCK_STREAM)
    try:
        s.settimeout(0.5)
        if s.connect_ex((addr, port)) == 0:
            return True
    finally:
        s.close()
    s = socket.socket(family, socket.SOCK_STREAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((addr, port))
    except OSError:
        return True
    finally:
        s.close()
    return False


def _free_port(addr):
    family = socket.AF_INET6 if ":" in addr else socket.AF_INET
    s = socket.socket(family, socket.SOCK_STREAM)
    try:
        s.bind((addr, 0))
        return s.getsockname()[1]
    finally:
        s.close()


def _same_db(a, b):
    try:
        return os.path.realpath(str(a)) == os.path.realpath(str(b))
    except (TypeError, ValueError):
        return False


def _state_for(pid, addr, port, dbfile, started=None):
    return {"pid": pid, "port": port, "host": addr,
            "url": "http://%s:%d/" % (_url_host(addr), port),
            "started": started or db.now(), "db": dbfile}


def running_server():
    """The recorded server's state if it's alive and answering, else None.

    Removes a stale state file (dead pid, or a pid that doesn't answer).
    """
    state = read_state()
    if state is None:
        return None
    pid, host, port = state.get("pid"), state.get("host"), state.get("port")
    if (isinstance(port, int) and isinstance(host, str) and _pid_alive(pid)
            and (_healthy(host, port) or (
                # Busy, not gone: forgetting it would start a second server
                # on another port (pm serve --ensure fell back to 8765+).
                _is_serve_process(pid, unknown=True)
                and _healthy(host, port, BUSY_PROBE_TIMEOUT)))):
        return state
    _remove_state()
    return None


def recorded_server():
    """``(state, answering)`` for ``pm serve --status``: the recorded
    server's state and whether it answered the short health check, or
    ``(None, False)``. Only the short check: a recorded process that is
    still a ``pm serve`` but misses it is reported as not answering and
    its record kept (``--ensure`` gives it the longer second check before
    restarting it), so a hung server costs ``--status`` about one second,
    not ``BUSY_PROBE_TIMEOUT`` more. A dead pid's record is removed."""
    state = read_state()
    if state is None:
        return None, False
    pid, host, port = state.get("pid"), state.get("host"), state.get("port")
    if isinstance(port, int) and isinstance(host, str) and _pid_alive(pid):
        if _healthy(host, port):
            return state, True
        if _is_serve_process(pid, unknown=True):
            return state, False
    _remove_state()
    return None, False


def _log_tail(path, lines=20):
    try:
        with open(path, errors="replace") as f:
            return "".join(f.readlines()[-lines:]).strip()
    except OSError:
        return ""


def _adopt(addr, port, dbfile):
    """State for an untracked ``pm serve`` already on this port, or None."""
    info = _info(addr, port)
    if info is None:
        return None
    pid = info.get("pid")
    # /api/info on this port named the pid itself: a ps with no answer
    # does not undo that.
    if not (_same_db(info.get("db"), dbfile) and _pid_alive(pid)
            and _is_serve_process(pid, unknown=True)):
        return None
    return _state_for(pid, addr, port, dbfile)


def _identified(state, info, dbfile):
    """True if ``state``'s pid is verifiably a ``pm serve`` for ``dbfile``.

    The same checks as adoption (``/api/info`` names this pid and DB, and
    the pid's command line is a ``pm serve``). A server too old to have
    ``/api/info`` falls back to what ``--stop`` trusts: the recorded pid.
    """
    pid = state.get("pid")
    if not (_same_db(state.get("db"), dbfile) and _pid_alive(pid)):
        return False
    check = _serve_check(pid)
    if check is False or (check is None and info is None):
        return False        # no ps answer and no /api/info: not confirmed
    if info is None:
        return True
    return info.get("pid") == pid and _same_db(info.get("db"), dbfile)


def _restart(state, info, dbfile, reason, repo=None, extra=()):
    """Stop the stale server ``state`` and start a new one on its port."""
    addr, port, pid = state["host"], state["port"], state["pid"]
    if not _identified(state, info, dbfile):
        raise cli.PMError(
            "the board server at %s runs older code (%s), but pid %s can't "
            "be confirmed as a SkillPM board server for %s, so it was left "
            "alone; stop it yourself and rerun `pm serve --ensure`"
            % (state.get("url"), reason, pid, dbfile))
    if not _terminate(pid):
        raise cli.PMError("board server (pid %d) runs older code but did "
                          "not exit within %ds of SIGTERM"
                          % (pid, STOP_TIMEOUT))
    _remove_state()
    deadline = time.monotonic() + STOP_TIMEOUT
    while _port_in_use(addr, port) and time.monotonic() < deadline:
        time.sleep(0.05)
    # A restart after a merge (board_refresh) passes no repo: keep the one
    # the old server was started with.
    new, why = _spawn(addr, port, dbfile, repo or state.get("repo"), extra)
    if new is None:
        raise cli.PMError("stopped the stale board server (pid %d) but "
                          "could not start a new one on port %d: %s"
                          % (pid, port, "port still in use"
                             if why == "in-use" else why))
    _write_state(new)
    return new


def _spawn(addr, port, dbfile, repo=None, extra=()):
    """Start a detached server; (state, None) or (None, reason).

    ``repo`` (the CLI's ``--repo``, else its cwd) is passed on as the new
    server's ``--repo``: a detached server can't see the caller's options,
    and /api/x/gitlinks looks there first for the project's repository.
    ``extra``: more ``pm serve`` options (``pm serve --ensure --lan``'s)."""
    log = os.path.join(state_dir(), LOG_FILE)
    os.makedirs(os.path.dirname(log), exist_ok=True)
    # PM_DB makes the server use the database resolved here; the launch
    # record says what the user set, for /api/home's reason (home.py).
    from pmtool import home
    env = dict(os.environ, PM_DB=dbfile)
    env[home.LAUNCH_ENV] = home.launch_record(os.environ, dbfile)
    with open(log, "w") as logf:
        proc = subprocess.Popen(
            [sys.executable, BIN_PM]
            + (["--repo", os.path.abspath(repo)] if repo else [])
            + ["serve", "--json", "--detached", "--port", str(port),
               "--host", addr] + list(extra),
            stdin=subprocess.DEVNULL, stdout=logf, stderr=subprocess.STDOUT,
            env=env, start_new_session=True, close_fds=True)
    _CHILDREN[proc.pid] = proc
    deadline = time.monotonic() + START_TIMEOUT
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            _CHILDREN.pop(proc.pid, None)
            tail = _log_tail(log)
            if "in use" in tail.lower():
                return None, "in-use"
            return None, ("the server exited with status %d; %s: %s"
                          % (proc.returncode, log, tail or "(empty log)"))
        # Our server, not whatever took the port after the free-port check
        # (a server that lost the bind exits soon after): it names its pid.
        info = _info(addr, port)
        if info is not None and info.get("pid") == proc.pid:
            st = _state_for(proc.pid, addr, port, dbfile)
            if repo:
                st["repo"] = os.path.abspath(repo)
            return st, None
        time.sleep(0.1)
    _terminate(proc.pid)
    return None, ("the server did not answer within %ds; %s: %s"
                  % (START_TIMEOUT, log, _log_tail(log) or "(empty log)"))


def ensure_server(host="127.0.0.1", port=8765, repo=None, extra=()):
    """(state, reused, restart_reason) for a board server on the CLI's DB,
    starting one if needed (with ``repo`` as its ``--repo``, see
    :func:`_spawn`; a reused server keeps the one it was started with).

    A running server whose build differs from the code on disk is stopped
    and replaced on the same port; ``restart_reason`` says why (else None).
    """
    if host not in LOOPBACK_HOSTS:
        raise ValueError(
            "refusing to serve on %r: the board has no authentication, "
            "so --host must be one of %s"
            % (host, ", ".join(sorted(LOOPBACK_HOSTS))))
    if not 0 <= int(port) <= 65535:
        raise ValueError("invalid port %r (expected 0-65535)" % port)
    addr = LOOPBACK_HOSTS[host]
    dbfile = os.path.abspath(str(db.db_path()))
    state = running_server()
    if state is not None:
        if _same_db(state.get("db"), dbfile):
            return _reuse_or_restart(state, dbfile, repo, extra)
        raise cli.PMError(
            "a board server for another database (%s) is recorded in %s; "
            "stop it with `pm serve --stop` first"
            % (state.get("db"), _state_path()))
    ports = ([_free_port(addr)] if port == 0 else
             [p for p in range(port, port + PORT_TRIES) if p <= 65535])
    tried = []
    for p in ports:
        if _port_in_use(addr, p):
            adopted = _adopt(addr, p, dbfile)
            if adopted is not None:
                _write_state(adopted)
                return _reuse_or_restart(adopted, dbfile, repo, extra)
            tried.append(p)
            continue
        state, why = _spawn(addr, p, dbfile, repo, extra)
        if state is not None:
            _write_state(state)
            return state, False, None
        if why != "in-use":
            raise cli.PMError("could not start the board server: " + why)
        tried.append(p)
    raise cli.PMError("could not start the board server: port(s) %s "
                      "already in use" % ", ".join(map(str, tried)))


def _reuse_or_restart(state, dbfile, repo=None, extra=()):
    info = _info(state["host"], state["port"])
    current = code_fingerprint()
    reason = stale_reason(info, current)
    if reason is None:
        return state, True, None
    other = _other_checkout(info)
    if other:
        # Another checkout's board (a worktree's --ensure on a shared
        # database must not put its unmerged code behind it): reused as it
        # is; it follows its own checkout.
        return dict(state, other_checkout=other), True, None
    if info and info.get("self_restart") and _own_code_is(state, current):
        # It hands over to the new code itself, on the same socket and
        # token, and keeps serving if the new code can't start.
        return serve_handover.ask(state, info, dbfile), False, reason
    return _restart(state, info, dbfile, reason, repo, extra), False, reason


def handover_data(srv, fd, ready_fd, build):
    """What a self-restarting server writes on its successor's stdin
    (:mod:`pmtool.serve_handover`): the listening socket, the ready pipe,
    the build it checked and the write token (only the server holds it)."""
    data = {"fd": fd, "ready_fd": ready_fd, "build": build,
            "token": srv.write_token}
    if getattr(srv, "lan_listener", None) is not None:
        from pmtool import lan_serve  # its socket and settings
        data["lan"] = dict(lan_serve.handover_fields(srv),
                           token=srv.lan_listener.write_token)
    return json.dumps(data).encode()


def _other_checkout(info):
    """The checkout the server answering ``info`` runs from, when it names
    one (``/api/info``'s ``code``) and it is not the one this CLI runs
    from; else None (a server too old to say is treated as before)."""
    code = (info or {}).get("code")
    if not isinstance(code, str) or not code:
        return None
    from pmtool import install_guard
    mine = install_guard.running_checkout()
    try:
        if os.path.exists(code) and os.path.samefile(code, mine):
            return None
    except OSError:
        pass
    return None if os.path.realpath(code) == mine else code


def _own_code_is(state, build):
    """True if the server ``state`` sees ``build`` on disk in its own
    checkout (``/api/build``'s ``disk``): it can move there by itself. Not
    so when this CLI runs from another checkout; then it is stopped and
    started again from this one, as before self-restarts."""
    res = _probe(state["host"], state["port"], "/api/build")
    return bool(res and res[0] == 200 and isinstance(res[1], dict)
                and res[1].get("disk") == build)


def _terminate(pid):
    """SIGTERM ``pid`` and wait up to STOP_TIMEOUT; True if it's gone."""
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        _CHILDREN.pop(pid, None)
        return True
    deadline = time.monotonic() + STOP_TIMEOUT
    while time.monotonic() < deadline:
        if not _pid_alive(pid):
            return True
        time.sleep(0.05)
    return not _pid_alive(pid)


def stop_server():
    """{"stopped": bool, "pid"} for the recorded server."""
    state = read_state()
    if state is None:
        return {"stopped": False, "pid": None}
    pid = state.get("pid")
    stopped = False
    if _pid_alive(pid):
        check = _serve_check(pid)
        if check is None:
            # Keep the record: forgetting a live board would let
            # --ensure start a second one.
            raise cli.PMError(BUSY_PS_TEXT % (pid, "stopped"))
        if not check:
            _remove_state()
            return {"stopped": False, "pid": pid,
                    "note": "pid %s is not a pm serve process; "
                    "removed the stale state file" % pid}
        if not _terminate(pid):
            raise cli.PMError("board server (pid %d) did not exit within "
                              "%ds of SIGTERM" % (pid, STOP_TIMEOUT))
        stopped = True
    _remove_state()
    return {"stopped": stopped, "pid": pid}


# ---------------------------------------------------------------- command

def sweep_images(server):
    """Remove images no row needs (``images.sweep``) as the board starts;
    a failure is logged, never fatal."""
    conn = None
    try:
        from pmtool import images
        conn = server.connect()
        images.sweep(conn)
    except Exception as e:  # noqa: BLE001 - the board still starts
        _log.warning("image sweep at start failed: %r", e)
    finally:
        if conn is not None:
            conn.close()


def cmd_serve(ctx, args):
    if getattr(args, "refresh", False) is True:
        # pm merge's board restart, in a fresh process on the new code
        # (pmtool.board_refresh).
        from pmtool import board_refresh
        board = board_refresh.refresh()
        return {"board": board}, json.dumps(board)
    if args.ensure and isinstance(getattr(args, "lan", None), str):
        from pmtool import lan_serve
        return lan_serve.ensure(ctx, args)
    if args.ensure:
        state, reused, reason = ensure_server(args.host, args.port, ctx.repo)
        if args.open:
            webbrowser.open(state["url"])
        data = {"url": state["url"], "pid": state["pid"],
                "port": state["port"], "reused": reused,
                "restarted": reason is not None}
        if reason is not None:
            data["reason"] = reason
            if not ctx.json:  # stdout stays just the URL
                sys.stderr.write("pm: restarted the board server: %s\n"
                                 % reason)
        if state.get("other_checkout"):
            data["other_checkout"] = state["other_checkout"]
            sys.stderr.write(
                "pm: the board server runs from another checkout (%s), so it "
                "was left as it is; to run this checkout's code instead: pm "
                "serve --stop, then pm serve --ensure from here\n"
                % state["other_checkout"])
        return data, state["url"]
    if args.stop:
        data = stop_server()
        if data["stopped"]:
            text = "pm: stopped the board server (pid %d)" % data["pid"]
        else:
            text = data.get("note") or "pm: no board server running"
        return data, text
    if args.status:
        state, answering = recorded_server()
        if state is None:
            return ({"running": False, "url": None, "pid": None,
                     "port": None, "build": None, "stale": False,
                     "answering": False},
                    "pm: board server not running")
        if not answering:
            return ({"running": True, "answering": False, "url": state["url"],
                     "pid": state["pid"], "port": state["port"],
                     "db": state.get("db"), "started": state.get("started"),
                     "build": None, "stale": False},
                    "pm: board server at %s (pid %d) is not answering (busy "
                    "or hung); `pm serve --ensure` waits up to %d s for it, "
                    "then restarts it" % (state["url"], state["pid"],
                                          BUSY_PROBE_TIMEOUT))
        info = _info(state["host"], state["port"])
        reason = stale_reason(info)
        data = {"running": True, "answering": True, "url": state["url"],
                "pid": state["pid"],
                "port": state["port"], "db": state.get("db"),
                "started": state.get("started"),
                "build": (info or {}).get("build"),
                "stale": reason is not None}
        text = ("pm: board server running at %s (pid %d)"
                % (state["url"], state["pid"]))
        if reason is not None:
            data["reason"] = reason
            text += ("\npm: it runs older code (%s); `pm serve --ensure` "
                     "restarts it" % reason)
        from pmtool import lan_serve
        data["lan"], lan_text = lan_serve.status_line(state)
        return data, text + "\n" + lan_text

    # The home first: code that is not the installed app is refused there
    # (pmtool.install_guard) before a port is bound or a file written.
    home_dir = state_dir()
    # A hand-over from the server this one replaces (pmtool.serve_handover):
    # its listening socket and write token.
    handover = (serve_handover.read_handover()
                if getattr(args, "handover", False) is True else None)
    lan = None  # `pm serve --lan`: checked before anything is bound
    if isinstance(getattr(args, "lan", None), str) or \
            (handover or {}).get("lan"):
        from pmtool import lan_serve
        lan = (lan_serve.from_handover(handover["lan"]) if handover and
               handover.get("lan") else lan_serve.from_args(args))
    server = BoardServer(args.host, args.port,
                         sock_fd=handover["fd"] if handover else None)
    if handover:
        server.write_token = handover["token"]
    server.quiet = ctx.json
    server.repo_hint = os.path.abspath(ctx.repo)
    server.no_plugins = bool(getattr(args, "no_plugins", False))
    if not server.no_plugins:
        from pmtool.plugins import boot
        if boot.wanted():
            boot.mount_server(server)
    sweep_images(server)
    # Seen by `pm home migrate`, which must not move the database from under
    # a running board (pmtool.serve_presence).
    presence = serve_presence.hold(home_dir, {
        "url": server.url, "port": server.port,
        "db": os.path.abspath(server.db_path), "started": db.now()})
    if lan is not None:
        try:
            lan_serve.attach(server, lan, handover)
        except BaseException:
            server.server_close()
            if presence:
                serve_presence.release(presence)
            raise
    if getattr(args, "detached", False) is True:
        # Restarts itself when its code on disk changes; a server in a
        # terminal never does (its page shows the banner instead).
        server.watcher = serve_handover.Watcher(server)
        server.watcher.start()
        from pmtool import auto_update  # the daily update check
        auto_update.start(server)
    else:  # one a test started: ends by itself too (only with a deadline)
        from pmtool import serve_lifeline
        serve_lifeline.watch_foreground(server, home_dir,
                                        serve_handover.RECHECK_S)
    if handover:
        serve_handover.say_ready(handover, server)
    out = sys.stderr if ctx.json else sys.stdout
    out.write("pm: serving the local board at %s (Ctrl-C to stop)\n"
              % server.url)
    if lan is not None:
        out.write(lan_serve.WARNING % lan.url())
    out.flush()
    if args.open:
        webbrowser.open(server.url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if lan is not None:
            lan_serve.stop(server)
        if server.handing_over:
            serve_handover.drain(server)
        server.server_close()
        if presence:
            serve_presence.release(presence)
    if server.handing_over:
        return ({"url": server.url, "stopped": True, "handed_over": True},
                "pm: handed the board over to the new code")
    return {"url": server.url, "stopped": True}, "pm: board server stopped"


def register(sub):
    p = cli.add_command(sub, "serve", cmd_serve,
                        "serve the local board and its JSON API")
    p.add_argument("--port", type=int, default=8765,
                   help="port to listen on; 0 picks a free one "
                   "(default: 8765)")
    p.add_argument("--host", default="127.0.0.1",
                   help="loopback address to bind: 127.0.0.1, localhost "
                   "or ::1 (default: 127.0.0.1)")
    p.add_argument("--open", action="store_true",
                   help="open the board in a web browser")
    # docs/lan.md; pmtool/lan_serve.py
    p.add_argument("--lan", nargs="?", const="auto", metavar="ADDR",
                   help="also serve the board on this computer's network "
                   "address (default: the one with the default route), "
                   "behind the passcode set with `pm lan passcode`; plain "
                   "HTTP")
    p.add_argument("--lan-port", type=int, metavar="N",
                   help="the network listener's port (default: --port's)")
    p.add_argument("--lan-name", action="append", metavar="NAME",
                   help="a host name devices may use for it, such as "
                   "mymac.local (repeatable)")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--ensure", action="store_true",
                      help="make sure a detached server is running (reuse "
                      "the recorded one, else start one, trying the next 20 "
                      "ports if --port is taken; restart one that runs older "
                      "code than the checkout) and print its URL")
    mode.add_argument("--stop", action="store_true",
                      help="stop the server started by --ensure")
    mode.add_argument("--status", action="store_true",
                      help="say whether the --ensure server is running")
    # Internal (pmtool.serve_handover, pmtool.board_refresh): the server
    # --ensure starts, the successor it hands over to, and pm merge's
    # restart check in a fresh process.
    mode.add_argument("--refresh", action="store_true",
                      help=argparse.SUPPRESS)
    p.add_argument("--detached", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--handover", action="store_true", help=argparse.SUPPRESS)


__doc__ = __doc__.replace("<API>", routes.api_doc())
