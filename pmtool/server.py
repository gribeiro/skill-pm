"""``pm serve``: a local board served straight from the SQLite store.

Standard library only. A ``ThreadingHTTPServer`` bound to a loopback
address serves a small JSON API over :mod:`pmtool.db` plus the static files
in ``pmtool/static/`` (the board page). Each request opens its own SQLite
connection, since connections must not be shared across threads.

API (all JSON; errors are ``{"error": "..."}``)::

    GET  /api/projects
    GET  /api/projects/<name>
    GET  /api/tasks?project=&status=
    GET  /api/tasks/<project>/<slug>          task + recent events
    GET  /api/events?project=&since=&limit=   events with id > since
    GET  /api/sprints?project=                sprints ([] before the sprints
                                              schema exists)
    POST /api/tasks/<project>/<slug>          {status, priority, owner, notes}

Security, since any web page the user visits can talk to localhost:

* only loopback bind addresses are accepted;
* the ``Host`` header must name this server (loopback name + bound port),
  which defeats DNS rebinding;
* POST needs ``Content-Type: application/json`` (not sendable cross-origin
  without a CORS preflight, which this server never approves) and, when an
  ``Origin`` header is present, it must be this server's own origin;
* request bodies are capped at 64 KiB; no CORS headers are ever sent.
"""

import http.server
import json
import mimetypes
import os
import socket
import sys
import urllib.parse
import webbrowser

from pmtool import cli, db

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "static")
MAX_BODY = 64 * 1024
EDITABLE_FIELDS = ("status", "priority", "owner", "notes")
TASK_EVENTS_LIMIT = 20
EVENTS_DEFAULT_LIMIT = 100
EVENTS_MAX_LIMIT = 500

# Names accepted for --host, mapped to the address actually bound.
LOOPBACK_HOSTS = {"127.0.0.1": "127.0.0.1", "localhost": "127.0.0.1",
                  "::1": "::1"}
# Host-header names that refer to each bound address.
_HOST_ALIASES = {"127.0.0.1": ("127.0.0.1", "localhost"),
                 "::1": ("[::1]", "localhost")}


class HTTPError(Exception):
    def __init__(self, status, message, headers=None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.headers = headers or {}


def _url_host(addr):
    return "[%s]" % addr if ":" in addr else addr


class BoardServer(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, host="127.0.0.1", port=8765, db_path=None):
        if host not in LOOPBACK_HOSTS:
            raise ValueError(
                "refusing to serve on %r: the board has no authentication, "
                "so --host must be one of %s"
                % (host, ", ".join(sorted(LOOPBACK_HOSTS))))
        if not 0 <= int(port) <= 65535:
            raise ValueError("invalid port %r (expected 0-65535)" % port)
        addr = LOOPBACK_HOSTS[host]
        self.address_family = (socket.AF_INET6 if ":" in addr
                               else socket.AF_INET)
        self.db_path = str(db_path if db_path is not None else db.db_path())
        super().__init__((addr, port), BoardHandler)
        self.addr = addr
        self.port = self.server_address[1]
        names = _HOST_ALIASES[addr]
        self.allowed_hosts = {"%s:%d" % (n, self.port) for n in names}
        self.allowed_origins = {"http://" + h for h in self.allowed_hosts}
        self.url = "http://%s:%d/" % (_url_host(addr), self.port)

    def connect(self):
        return db.connect(self.db_path)


class BoardHandler(http.server.BaseHTTPRequestHandler):
    server_version = "pm-board"
    protocol_version = "HTTP/1.1"

    # ------------------------------------------------------------ plumbing

    def log_message(self, fmt, *args):
        if not getattr(self.server, "quiet", False):
            super().log_message(fmt, *args)

    def __getattr__(self, name):
        # Any method other than GET/HEAD/POST gets a JSON 405, not a 501.
        if name.startswith("do_"):
            return self._method_not_allowed
        raise AttributeError(name)

    def _method_not_allowed(self):
        self._dispatch(lambda: self._raise(
            HTTPError(405, "method %s not allowed" % self.command,
                      {"Allow": "GET, HEAD, POST"})))

    @staticmethod
    def _raise(err):
        raise err

    def send_error(self, code, message=None, explain=None):
        # Used by BaseHTTPRequestHandler for malformed requests.
        self.close_connection = True
        self._send_json(code, {"error": message or
                               self.responses.get(code, ("error",))[0]})

    def _send(self, status, body, content_type, headers=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; frame-ancestors 'none'")
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _send_json(self, status, obj, headers=None):
        body = json.dumps(obj, sort_keys=True, ensure_ascii=False,
                          default=str).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8", headers)

    def _dispatch(self, func):
        try:
            self._check_host()
            func()
        except HTTPError as e:
            if self.command not in ("GET", "HEAD"):
                # The body may be unread; don't reuse the connection.
                self.close_connection = True
            self._send_json(e.status, {"error": e.message}, e.headers)
        except KeyError as e:
            self._send_json(404, {"error": cli._err_text(e)})
        except ValueError as e:
            self._send_json(400, {"error": str(e)})
        except Exception as e:  # never leak a traceback to the client
            self.log_error("internal error: %r", e)
            self._send_json(500, {"error": "internal error: %s"
                                  % type(e).__name__})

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

    def do_POST(self):
        self._dispatch(self._post)

    def _get(self):
        path, query = self._split()
        if path == "/api" or path.startswith("/api/"):
            data = self._api_get(self._api_parts(path), query)
            self._send_json(200, data)
        else:
            self._static(path)

    def _post(self):
        path, _ = self._split()
        parts = (self._api_parts(path)
                 if path == "/api" or path.startswith("/api/") else None)
        if parts is None or not _is_task_route(parts):
            if parts is not None and _route_exists(parts):
                raise HTTPError(405, "method POST not allowed",
                                {"Allow": "GET, HEAD"})
            raise HTTPError(404, "not found: %s" % path)
        self._check_origin()
        body = self._read_json()
        self._send_json(200, self._edit_task(parts[1], parts[2], body))

    # ------------------------------------------------------------ guards

    def _check_origin(self):
        origin = self.headers.get("Origin")
        if origin is not None and origin.strip().lower() not in \
                self.server.allowed_origins:
            self.close_connection = True
            raise HTTPError(403, "cross-origin request refused (Origin %r)"
                            % origin)

    def _read_json(self):
        ctype = (self.headers.get("Content-Type") or "").split(";")[0]
        if ctype.strip().lower() != "application/json":
            self.close_connection = True
            raise HTTPError(415, "Content-Type must be application/json")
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
        if length > MAX_BODY:
            self.close_connection = True
            raise HTTPError(413, "request body too large (max %d bytes)"
                            % MAX_BODY)
        raw = self.rfile.read(length)
        try:
            body = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise HTTPError(400, "request body is not valid JSON") from None
        if not isinstance(body, dict):
            raise HTTPError(400, "request body must be a JSON object")
        return body

    # ------------------------------------------------------------ API

    def _api_get(self, parts, query):
        if not _route_exists(parts):
            raise HTTPError(404, "not found: /api/" + "/".join(parts))
        conn = self.server.connect()
        try:
            if parts[0] == "projects":
                if len(parts) == 1:
                    return {"projects": db.list_projects(conn)}
                p = db.get_project(conn, parts[1])
                if p is None:
                    raise HTTPError(404, "unknown project %r" % parts[1])
                return p
            if parts[0] == "tasks":
                if len(parts) == 1:
                    project = query.get("project") or None
                    status = query.get("status") or None
                    if project and db.get_project(conn, project) is None:
                        raise HTTPError(404, "unknown project %r" % project)
                    return {"project": project, "status": status,
                            "tasks": db.list_tasks(conn, project, status)}
                t = _require_task(conn, parts[1], parts[2])
                events = db.list_events(conn, parts[1], task_id=t["id"],
                                        limit=TASK_EVENTS_LIMIT)
                return {"task": t, "events": events}
            if parts[0] == "sprints":
                project = query.get("project") or None
                if project and db.get_project(conn, project) is None:
                    raise HTTPError(404, "unknown project %r" % project)
                return {"project": project,
                        "sprints": _sprints(conn, project)}
            return _events(conn, query)
        finally:
            conn.close()

    def _edit_task(self, project, slug, body):
        unknown = sorted(set(body) - set(EDITABLE_FIELDS))
        if unknown:
            raise HTTPError(400, "field(s) not editable from the board: %s "
                            "(allowed: %s)" % (", ".join(unknown),
                                               ", ".join(EDITABLE_FIELDS)))
        if not body:
            raise HTTPError(400, "no fields to update (allowed: %s)"
                            % ", ".join(EDITABLE_FIELDS))
        for k, v in body.items():
            if not isinstance(v, str):
                raise HTTPError(400, "field %r must be a string" % k)
        conn = self.server.connect()
        try:
            before = _require_task(conn, project, slug)
            after = db.update_task(conn, project, slug, **body)
            changed = {k: after[k] for k in body if before[k] != after[k]}
            if changed:
                db.log_event(conn, project, "board_edit", after["id"],
                             {"source": "local-board", "fields": changed})
            return after
        finally:
            conn.close()

    # ------------------------------------------------------------ static

    def _static(self, path):
        full = resolve_static(path)
        if full is None:
            raise HTTPError(404, "not found: %s" % path)
        with open(full, "rb") as f:
            body = f.read()
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript",
                                                  "application/json"):
            ctype += "; charset=utf-8"
        self._send(200, body, ctype)


# ---------------------------------------------------------------- helpers

def _is_task_route(parts):
    return len(parts) == 3 and parts[0] == "tasks"


def _route_exists(parts):
    if not parts:
        return False
    return ((parts[0] == "projects" and len(parts) in (1, 2))
            or (parts[0] == "tasks" and len(parts) in (1, 3))
            or (parts[0] in ("events", "sprints") and len(parts) == 1))


def _require_task(conn, project, slug):
    if db.get_project(conn, project) is None:
        raise HTTPError(404, "unknown project %r" % project)
    t = db.get_task(conn, project, slug)
    if t is None:
        raise HTTPError(404, "no task %r in project %r" % (slug, project))
    return t


def _sprints(conn, project):
    """Sprints (all columns), ordered by position; [] if there's no table.

    Read-only and schema-tolerant so the board works against databases
    from before the sprints migration as well as after it.
    """
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table'"
                    " AND name = 'sprints'").fetchone() is None:
        return []
    cols = {r[1] for r in conn.execute("PRAGMA table_info(sprints)")}
    sql, args = "SELECT * FROM sprints", []
    if project and "project" in cols:
        sql += " WHERE project = ?"
        args.append(project)
    order = [c for c in ("project", "position", "id") if c in cols]
    sql += " ORDER BY " + ", ".join(order + ["rowid"])
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


def _int_param(query, name, default, minimum=0):
    raw = query.get(name, "")
    if raw == "":
        return default
    try:
        value = int(raw)
    except ValueError:
        raise HTTPError(400, "%s must be an integer" % name) from None
    if value < minimum:
        raise HTTPError(400, "%s must be >= %d" % (name, minimum))
    return value


def _events(conn, query):
    """Events with id > since, oldest first.

    Without ``since`` it returns the most recent ``limit`` events (still
    oldest first), so a page can render recent history and then poll with
    ``since=latest_id``. ``more`` is true when events past the returned
    batch exist; poll again with ``since`` = the last returned id.
    """
    project = query.get("project") or None
    limit = min(_int_param(query, "limit", EVENTS_DEFAULT_LIMIT, 1),
                EVENTS_MAX_LIMIT)
    since = _int_param(query, "since", None)
    latest_id = db.latest_event_id(conn, project)
    if since is None:
        events = db.list_events(conn, project, limit=limit)[::-1]
        more = False
    else:
        newer = db.list_events(conn, project, limit=limit + 1, since=since)
        events, more = newer[:limit], len(newer) > limit
    return {"project": project, "since": since, "latest_id": latest_id,
            "more": more, "events": events}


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


# ---------------------------------------------------------------- command

def cmd_serve(ctx, args):
    server = BoardServer(args.host, args.port)
    server.quiet = ctx.json
    out = sys.stderr if ctx.json else sys.stdout
    out.write("pm: serving the local board at %s (Ctrl-C to stop)\n"
              % server.url)
    out.flush()
    if args.open:
        webbrowser.open(server.url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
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
