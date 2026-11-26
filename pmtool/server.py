"""``pm serve``: a local board served straight from the SQLite store.

Standard library only. A ``ThreadingHTTPServer`` bound to a loopback
address serves a small JSON API over :mod:`pmtool.db` plus the static files
in ``pmtool/static/`` (the board page). Each request opens its own SQLite
connection, since connections must not be shared across threads.

API (all JSON; errors are ``{"error": "..."}``)::

    GET  /api/projects
    GET  /api/projects/<name>
    GET  /api/tasks?project=&status=&squad=   ``squad`` needs ``project``; a
                                              squad name, or ``(supervisor)``
                                              for tasks in no squad
    GET  /api/tasks/<project>/<slug>?events=  task + its newest ``events``
                                              (default 20, max 200; larger
                                              is clamped), ``events_more``
                                              (true if older ones exist),
                                              ``runs`` (``runs.list_runs``,
                                              oldest first) and
                                              ``run_summary`` (``runs.summary``)
    GET  /api/events?project=&since=&limit=   events with id > since
    GET  /api/sprints?project=                sprints ([] before the sprints
                                              schema exists): active, then
                                              planned by position, then
                                              closed (latest first); ``retro``
                                              is an object (``{}`` if unset)
    GET  /api/stats?project=&sprint=          ``stats.stats`` (as ``pm stats
                                              --json``); ``project`` is
                                              required, ``sprint`` defaults
                                              to the active sprint (else
                                              all), ``all`` = every sprint;
                                              unknown project/sprint -> 404
    GET  /api/squads?project=&sprint=         one row per squad plus the
                                              ``(supervisor)`` bucket: counts,
                                              needs-you, in-progress tasks
                                              (all tasks unless ``sprint``)
    GET  /api/squads/<project>/<name>         one such row
    GET  /api/info                            {pid, db, url, build} of this
                                              server (lets ``pm serve
                                              --ensure`` adopt a server it
                                              didn't start, and spot one that
                                              runs older code: ``build`` is
                                              ``code_fingerprint()`` at start)
    POST /api/tasks/<project>/<slug>          {status, priority, owner, notes,
                                              sprint, labels}; ``sprint`` "" =
                                              no sprint, unknown/closed -> 400;
                                              ``labels`` a list of names (the
                                              whole new set; invalid -> 400)
    GET  /api/burnup?project=&sprint=         ``burnup.burnup`` (as ``pm stats
                                              --burnup --json``): a sprint's
                                              scope/started/completed series;
                                              ``sprint`` defaults to the
                                              active one; ``all`` or no
                                              active sprint -> 400, unknown
                                              project/sprint -> 404
    POST /api/tasks                           {project, title, slug?, detail?,
                                              priority?, owner?, sprint?}:
                                              ``db.add_task`` as ``pm task
                                              add`` (slug from the title if
                                              left out; sprint defaults to
                                              the active one, "" = none);
                                              201 + the task. Bad values ->
                                              400, a taken slug -> 409, both
                                              with ``field``; unknown project
                                              -> 404
    GET  /api/prefs?project=                  ``prefs.prefs_view``: {project,
                                              global, overrides, prefs}
                                              (``prefs`` = global merged
                                              with the project's); unknown
                                              project -> 404
    PUT  /api/prefs                           {scope, project?, key, value}:
                                              ``prefs.set_pref``; ``value``
                                              null deletes; 200 + the GET
                                              payload for that project. Bad
                                              scope/key/value -> 400,
                                              unknown project -> 404
    GET  /api/code/<project>                  per-task card chips: {slug:
                                              {merged, into} or {commits,
                                              branch}} (``gitlinks``)
    GET  /api/code/<project>/<slug>           the task's branch, ahead/behind,
                                              commits, diff stat, merge and a
                                              diff command; read-only git,
                                              ``available``/``reason`` when
                                              the repo can't be found

Security, since any web page the user visits can talk to localhost:

* only loopback bind addresses are accepted;
* the ``Host`` header must name this server (loopback name + bound port),
  which defeats DNS rebinding;
* POST and PUT need ``Content-Type: application/json`` (not sendable cross-origin
  without a CORS preflight, which this server never approves) and, when an
  ``Origin`` header is present, it must be this server's own origin;
* request bodies are capped at 64 KiB; no CORS headers are ever sent.

``pm serve --ensure`` starts a detached server (or reuses a running one)
and records it in ``<state dir>/serve.json``; ``--stop`` and ``--status``
act on that record. ``--ensure`` restarts a server whose ``build`` differs
from the code on disk (or that has none), so a server started before a merge
doesn't keep running old Python against new static files. The state dir is ``$PM_HOME`` if set, else the
directory holding the database (``~/.claude/pm`` by default).

Page routes: ``/``, ``/squads`` (squad overview) and ``/squad/<name>`` (one
squad's lanes) all serve ``index.html``; ``app.js`` picks the view from the
path.
"""

import hashlib
import http.client
import http.server
import json
import mimetypes
import os
import signal
import socket
import subprocess
import sys
import time
import types
import urllib.parse
import webbrowser

from pmtool import burnup, cli, db, prefs, runs, squads, stats
from pmtool import board_assets, gitlinks

PKG_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(PKG_DIR, "static")
MAX_BODY = 64 * 1024
EDITABLE_FIELDS = ("status", "priority", "owner", "notes", "sprint", "labels")
CREATE_FIELDS = ("project", "title", "slug", "detail", "priority", "owner",
                 "sprint")
TASK_EVENTS_LIMIT = 20
TASK_EVENTS_MAX_LIMIT = 200
EVENTS_DEFAULT_LIMIT = 100
EVENTS_MAX_LIMIT = 500

# Names accepted for --host, mapped to the address actually bound.
LOOPBACK_HOSTS = {"127.0.0.1": "127.0.0.1", "localhost": "127.0.0.1",
                  "::1": "::1"}
# Host-header names that refer to each bound address.
_HOST_ALIASES = {"127.0.0.1": ("127.0.0.1", "localhost"),
                 "::1": ("[::1]", "localhost")}


def code_fingerprint(root=PKG_DIR):
    """Short hash of the board's code: ``<root>/*.py`` and ``<root>/static``.

    Covers each file's path relative to ``root`` and its contents, skipping
    ``__pycache__`` and dotfiles, so it changes whenever a merge changes the
    Python or the page, and is stable otherwise.
    """
    files = []
    for name in os.listdir(root):
        if name.endswith(".py") and not name.startswith("."):
            files.append(name)
    static = os.path.join(root, "static")
    for dirpath, dirnames, filenames in os.walk(static):
        dirnames[:] = sorted(d for d in dirnames
                             if d != "__pycache__" and not d.startswith("."))
        for name in filenames:
            if not name.startswith("."):
                files.append(os.path.relpath(os.path.join(dirpath, name),
                                             root))
    h = hashlib.sha256()
    for rel in sorted(f.replace(os.sep, "/") for f in files):
        full = os.path.join(root, *rel.split("/"))
        if not os.path.isfile(full):
            continue
        with open(full, "rb") as f:
            data = f.read()
        h.update(b"%s\0%d\0" % (rel.encode("utf-8"), len(data)))
        h.update(data)
    return h.hexdigest()[:12]


class HTTPError(Exception):
    def __init__(self, status, message, headers=None, field=None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.headers = headers or {}
        self.field = field  # the request field at fault, sent as ``field``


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
        # The code this process runs (static files are read per request, so
        # this is the build the page should match).
        self.build = code_fingerprint()
        # Where /api/code looks for the project's repository first (the
        # CLI's --repo, else the working directory).
        self.repo_hint = os.getcwd()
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
        # Any method other than GET/HEAD/POST/PUT gets a JSON 405, not a 501.
        if name.startswith("do_"):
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
            body = {"error": e.message}
            if e.field:
                body["field"] = e.field
            self._send_json(e.status, body, e.headers)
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

    def do_PUT(self):
        self._dispatch(self._put)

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
        if parts == ["tasks"]:
            self._check_origin()
            task = self._create_task(self._read_json())
            self._send_json(201, task, {"Location": "/api/tasks/%s/%s" % (
                urllib.parse.quote(task["project"], safe=""),
                urllib.parse.quote(task["slug"], safe=""))})
            return
        if parts is None or not _is_task_route(parts):
            if parts is not None and _route_exists(parts):
                raise HTTPError(405, "method POST not allowed",
                                {"Allow": _allow_header(path)})
            raise HTTPError(404, "not found: %s" % path)
        self._check_origin()
        body = self._read_json()
        self._send_json(200, self._edit_task(parts[1], parts[2], body))

    def _put(self):
        path, _ = self._split()
        parts = (self._api_parts(path)
                 if path == "/api" or path.startswith("/api/") else None)
        if parts != ["prefs"]:
            if parts is not None and _route_exists(parts):
                raise HTTPError(405, "method PUT not allowed",
                                {"Allow": _allow_header(path)})
            raise HTTPError(404, "not found: %s" % path)
        self._check_origin()
        self._send_json(200, self._put_prefs(self._read_json()))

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
            if parts[0] == "info":
                return {"pid": os.getpid(), "db": self.server.db_path,
                        "url": self.server.url, "build": self.server.build}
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
                    squad = query.get("squad") or None
                    if project and db.get_project(conn, project) is None:
                        raise HTTPError(404, "unknown project %r" % project)
                    data = {"project": project, "status": status,
                            "tasks": db.list_tasks(conn, project, status)}
                    if squad is not None:
                        data.update(_squad_tasks(conn, project, squad,
                                                 data["tasks"]))
                    return data
                t = _require_task(conn, parts[1], parts[2])
                limit = min(_int_param(query, "events", TASK_EVENTS_LIMIT, 1),
                            TASK_EVENTS_MAX_LIMIT)
                events = db.list_events(conn, parts[1], task_id=t["id"],
                                        limit=limit + 1)
                return {"task": t, "events": events[:limit],
                        "events_more": len(events) > limit,
                        "runs": runs.list_runs(conn, parts[1], t["slug"]),
                        "run_summary": runs.summary(conn, parts[1],
                                                    t["slug"])}
            if parts[0] == "sprints":
                project = query.get("project") or None
                if project and db.get_project(conn, project) is None:
                    raise HTTPError(404, "unknown project %r" % project)
                return {"project": project,
                        "sprints": _sprints(conn, project)}
            if parts[0] == "squads":
                return _squads(conn, parts, query)
            if parts[0] == "stats":
                return _stats(conn, query)
            if parts[0] == "code":
                return gitlinks.api(conn, parts, self.server.repo_hint)
            if parts[0] == "burnup":
                return _burnup(conn, query)
            if parts[0] == "prefs":
                return prefs.prefs_view(conn, query.get("project") or None)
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
            if k == "labels":
                if not isinstance(v, list) or not all(
                        isinstance(x, str) for x in v):
                    raise HTTPError(400, "field 'labels' must be a list of "
                                    "strings")
                try:
                    body[k] = db.clean_labels(v)
                except ValueError as e:
                    raise HTTPError(400, str(e)) from None
            elif not isinstance(v, str):
                raise HTTPError(400, "field %r must be a string" % k)
        conn = self.server.connect()
        try:
            before = _require_task(conn, project, slug)
            try:
                after = db.update_task(conn, project, slug, **body)
            except KeyError as e:
                # The task exists (checked above), so this is a bad value
                # such as an unknown sprint: the request is at fault.
                raise HTTPError(400, cli._err_text(e)) from None
            changed = {k: after[k] for k in body if before[k] != after[k]}
            if changed:
                # "fields" (new values) for older consumers; "changes" in
                # the {field: {old, new}} shape of the CLI's update events.
                db.log_event(conn, project, "board_edit", after["id"],
                             {"source": "local-board", "fields": changed,
                              "changes": {k: {"old": before[k],
                                              "new": after[k]}
                                          for k in changed}})
            return after
        finally:
            conn.close()

    def _create_task(self, body):
        """``POST /api/tasks``: what ``pm task add`` does, from the board."""
        unknown = sorted(set(body) - set(CREATE_FIELDS))
        if unknown:
            raise HTTPError(400, "unknown field(s): %s (allowed: %s)"
                            % (", ".join(unknown), ", ".join(CREATE_FIELDS)))
        for k, v in body.items():
            if not isinstance(v, str):
                raise HTTPError(400, "field %r must be a string" % k, field=k)
        project = body.get("project", "").strip()
        if not project:
            raise HTTPError(400, "Project is required", field="project")
        title = " ".join(body.get("title", "").split())
        if not title:
            raise HTTPError(400, "Title is required", field="title")
        slug = body.get("slug", "").strip()
        if not slug:
            slug = db.slugify(title)
            if not slug:
                raise HTTPError(400, "Add a slug: the title has no letters "
                                "or digits to make one from", field="slug")
        elif db.slugify(slug) != slug:
            raise HTTPError(400, "Slug must be lowercase letters, digits "
                            "and single dashes, at most 48 characters "
                            "(e.g. %r)" % (db.slugify(slug) or "fix-login"),
                            field="slug")
        for k, allowed in (("priority", db.PRIORITIES),
                           ("owner", db.OWNERS)):
            if k in body and body[k] not in allowed:
                raise HTTPError(400, "%s must be one of %s"
                                % (k.capitalize(), ", ".join(allowed)),
                                field=k)
        conn = self.server.connect()
        try:
            if db.get_project(conn, project) is None:
                raise HTTPError(404, "unknown project %r" % project,
                                field="project")
            if db.get_task(conn, project, slug) is not None:
                raise HTTPError(409, "A task with slug %r already exists in "
                                "%s; pick another slug" % (slug, project),
                                field="slug")
            sprint = body.get("sprint")
            if sprint is None:  # as `pm task add`: the active sprint
                active = db.active_sprint(conn, project)
                sprint = active["name"] if active else None
            try:
                db._check_task_sprint(conn, project, sprint)
            except (KeyError, ValueError) as e:
                raise HTTPError(400, cli._err_text(e), field="sprint") \
                    from None
            try:
                return db.add_task(conn, project, slug, title,
                                   detail=body.get("detail", "").strip(),
                                   priority=body.get("priority", "P1"),
                                   owner=body.get("owner", "pm"),
                                   sprint=sprint, source="local-board")
            except ValueError as e:
                # A race with another writer (the slug was just taken).
                if "already exists" in str(e):
                    raise HTTPError(409, str(e), field="slug") from None
                raise
        finally:
            conn.close()

    def _put_prefs(self, body):
        """``PUT /api/prefs``: set (or, with ``value: null``, delete) one
        pref; returns the ``GET /api/prefs`` payload of its project."""
        allowed = ("scope", "project", "key", "value")
        unknown = sorted(set(body) - set(allowed))
        if unknown:
            raise HTTPError(400, "unknown field(s): %s (allowed: %s)"
                            % (", ".join(unknown), ", ".join(allowed)))
        for k in ("scope", "key", "value"):
            if k not in body:
                raise HTTPError(400, "field %r is required" % k, field=k)
        project = body.get("project")
        if project is not None and not isinstance(project, str):
            raise HTTPError(400, "field 'project' must be a string",
                            field="project")
        conn = self.server.connect()
        try:
            prefs.set_pref(conn, body["scope"], body["key"], body["value"],
                           project=project or None)
            return prefs.prefs_view(conn, project or None)
        finally:
            conn.close()

    # ------------------------------------------------------------ static

    def _static(self, path):
        if path == "/" + board_assets.GENERATED:
            self._send(200, board_assets.modules_js().encode("utf-8"),
                       "text/javascript; charset=utf-8")
            return
        full = resolve_static("/" if _is_page_route(path) else path)
        if full is None:
            raise HTTPError(404, "not found: %s" % path)
        if full == os.path.join(os.path.realpath(STATIC_DIR), "index.html"):
            # The feature stylesheets, module preloads and shortcut entries
            # are found in static/ (pmtool/board_assets.py).
            body = board_assets.index_html().encode("utf-8")
        else:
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
            or (parts[0] in ("tasks", "squads") and len(parts) in (1, 3))
            or (parts[0] in ("events", "sprints", "stats", "info")
                and len(parts) == 1)
            or (parts[0] == "code" and len(parts) in (2, 3))
            or (parts[0] == "burnup" and len(parts) == 1)
            or (parts[0] == "prefs" and len(parts) == 1))


def _allow_header(path):
    """The ``Allow`` header for a 405 on ``path``: the methods that route
    accepts (``GET, HEAD`` for other existing routes and pages; every
    method the server handles for a path that matches no route)."""
    if path == "/api" or path.startswith("/api/"):
        parts = BoardHandler._api_parts(path)
        if parts == ["prefs"]:
            return "GET, HEAD, PUT"
        if parts == ["tasks"] or _is_task_route(parts):
            return "GET, HEAD, POST"
        if _route_exists(parts):
            return "GET, HEAD"
        return "GET, HEAD, POST, PUT"
    return "GET, HEAD"


def _is_page_route(path):
    """True for the board's client-side views, which serve index.html."""
    if path in ("/squads", "/squads/"):
        return True
    parts = path.split("/")
    return (len(parts) == 3 and parts[1] == "squad" and parts[2] != ""
            or len(parts) == 4 and parts[1] == "squad" and parts[2] != ""
            and parts[3] == "")


def _require_project(conn, project, what):
    if not project:
        raise HTTPError(400, "%s needs a project (?project=<name>)" % what)
    if db.get_project(conn, project) is None:
        raise HTTPError(404, "unknown project %r" % project)
    return project


def _squad_tasks(conn, project, squad, tasks):
    """{"squad": name, "tasks": ...} for ``/api/tasks?squad=``."""
    _require_project(conn, project, "squad filter")
    keep = {t["id"] for t in squads.tasks_in(conn, project, squad)}
    name = (squad if squad == squads.SUPERVISOR
            else squads.get_squad(conn, project, squad)["name"])
    return {"squad": name, "tasks": [t for t in tasks if t["id"] in keep]}


def _squads(conn, parts, query):
    """``/api/squads?project=`` and ``/api/squads/<project>/<name>``."""
    if len(parts) == 1:
        project = _require_project(conn, query.get("project"), "squads")
        sprint = query.get("sprint") or "*"
        return {"project": project, "sprint": None if sprint == "*"
                else sprint, "squads": squads.board_rows(conn, project,
                                                         sprint)}
    project, name = parts[1], parts[2]
    _require_project(conn, project, "squads")
    if name != squads.SUPERVISOR:
        sq = squads.get_squad(conn, project, name)
        if sq is None:
            raise HTTPError(404, "no squad %r in project %r"
                            % (name, project))
        name = sq["name"]
    row = [r for r in squads.board_rows(conn, project)
           if r["name"] == name][0]
    return {"project": project, "squad": row}


def _require_task(conn, project, slug):
    if db.get_project(conn, project) is None:
        raise HTTPError(404, "unknown project %r" % project)
    t = db.get_task(conn, project, slug)
    if t is None:
        raise HTTPError(404, "no task %r in project %r" % (slug, project))
    return t


def _sprints(conn, project):
    """Sprints (all columns), or [] if there's no table.

    Per project: the active sprint, then planned ones by position, then
    closed ones by ``closed`` descending. ``retro`` is parsed into an
    object (``{}`` when empty, invalid or missing). Read-only and
    schema-tolerant so the board works against databases from before the
    sprints migration as well as after it.
    """
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table'"
                    " AND name = 'sprints'").fetchone() is None:
        return []
    cols = {r[1] for r in conn.execute("PRAGMA table_info(sprints)")}
    sql, args = "SELECT rowid AS _rowid, * FROM sprints", []
    if project and "project" in cols:
        sql += " WHERE project = ?"
        args.append(project)
    rows = [dict(r) for r in conn.execute(sql, args).fetchall()]
    for r in rows:
        r["retro"] = _parse_retro(r.get("retro"))
    # Stable sorts, least significant key first.
    rows.sort(key=lambda r: (r.get("position") or 0, r.get("id") or 0,
                             r["_rowid"]))
    rows.sort(key=lambda r: r.get("closed") or "", reverse=True)
    rows.sort(key=lambda r: _SPRINT_STATUS_ORDER.get(r.get("status"), 3))
    rows.sort(key=lambda r: r.get("project") or "")
    for r in rows:
        del r["_rowid"]
    return rows


_SPRINT_STATUS_ORDER = {"active": 0, "planned": 1, "closed": 2}


def _parse_retro(raw):
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _stats(conn, query):
    """``/api/stats?project=&sprint=``: the ``pm stats --json`` payload."""
    project = _require_project(conn, query.get("project"), "stats")
    raw = query.get("sprint", "")
    # Same selector as ``pm stats --sprint``; blank means the default.
    sel = (cli._sprint_selector(types.SimpleNamespace(sprint=raw))
           if raw.strip() else None)
    return stats.stats(conn, project, sel)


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


def _burnup(conn, query):
    """``/api/burnup?project=&sprint=``: the ``pm stats --burnup --json``
    payload. Same sprint selector as ``/api/stats``, but per sprint only."""
    project = _require_project(conn, query.get("project"), "burnup")
    raw = query.get("sprint", "")
    sel = (cli._sprint_selector(types.SimpleNamespace(sprint=raw))
           if raw.strip() else None)
    # ValueError ("all", no active sprint) -> 400, KeyError -> 404.
    return burnup.burnup(conn, project, sel)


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
START_TIMEOUT = 10.0      # seconds to wait for a new server to answer
STOP_TIMEOUT = 5.0        # seconds to wait after SIGTERM

# Popen objects for servers started by this process, so they can be reaped.
_CHILDREN = {}


def state_dir():
    """Where serve.json / serve.log live: $PM_HOME, else the DB's dir."""
    home = os.environ.get("PM_HOME")
    if home:
        return os.path.abspath(os.path.expanduser(home))
    return os.path.dirname(os.path.abspath(str(db.db_path())))


def _state_path():
    return os.path.join(state_dir(), STATE_FILE)


def read_state():
    try:
        with open(_state_path()) as f:
            state = json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {}  # unreadable: treat as stale
    return state if isinstance(state, dict) else {}


def _write_state(state):
    path = _state_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f, indent=2, sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)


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


def _is_serve_process(pid):
    """True if ``pid``'s command line looks like a ``pm serve``."""
    try:
        out = subprocess.run(["ps", "-o", "command=", "-p", str(pid)],
                             capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return False
    return out.returncode == 0 and "serve" in out.stdout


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


def _healthy(host, port):
    res = _probe(host, port, "/api/projects")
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
            and _healthy(host, port)):
        return state
    _remove_state()
    return None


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
    if not (_same_db(info.get("db"), dbfile) and _pid_alive(pid)
            and _is_serve_process(pid)):
        return None
    return _state_for(pid, addr, port, dbfile)


def _identified(state, info, dbfile):
    """True if ``state``'s pid is verifiably a ``pm serve`` for ``dbfile``.

    The same checks as adoption (``/api/info`` names this pid and DB, and
    the pid's command line is a ``pm serve``). A server too old to have
    ``/api/info`` falls back to what ``--stop`` trusts: the recorded pid.
    """
    pid = state.get("pid")
    if not (_same_db(state.get("db"), dbfile) and _pid_alive(pid)
            and _is_serve_process(pid)):
        return False
    if info is None:
        return True
    return info.get("pid") == pid and _same_db(info.get("db"), dbfile)


def _restart(state, info, dbfile, reason):
    """Stop the stale server ``state`` and start a new one on its port."""
    addr, port, pid = state["host"], state["port"], state["pid"]
    if not _identified(state, info, dbfile):
        raise cli.PMError(
            "the board server at %s runs older code (%s), but pid %s can't "
            "be confirmed as a pm board server for %s, so it was left "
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
    new, why = _spawn(addr, port, dbfile)
    if new is None:
        raise cli.PMError("stopped the stale board server (pid %d) but "
                          "could not start a new one on port %d: %s"
                          % (pid, port, "port still in use"
                             if why == "in-use" else why))
    _write_state(new)
    return new


def _spawn(addr, port, dbfile):
    """Start a detached server; (state, None) or (None, reason)."""
    log = os.path.join(state_dir(), LOG_FILE)
    os.makedirs(os.path.dirname(log), exist_ok=True)
    env = dict(os.environ, PM_DB=dbfile)
    with open(log, "w") as logf:
        proc = subprocess.Popen(
            [sys.executable, BIN_PM, "serve", "--json", "--port", str(port),
             "--host", addr],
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
        if _healthy(addr, port):
            return _state_for(proc.pid, addr, port, dbfile), None
        time.sleep(0.1)
    _terminate(proc.pid)
    return None, ("the server did not answer within %ds; %s: %s"
                  % (START_TIMEOUT, log, _log_tail(log) or "(empty log)"))


def ensure_server(host="127.0.0.1", port=8765):
    """(state, reused, restart_reason) for a board server on the CLI's DB,
    starting one if needed.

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
            return _reuse_or_restart(state, dbfile)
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
                return _reuse_or_restart(adopted, dbfile)
            tried.append(p)
            continue
        state, why = _spawn(addr, p, dbfile)
        if state is not None:
            _write_state(state)
            return state, False, None
        if why != "in-use":
            raise cli.PMError("could not start the board server: " + why)
        tried.append(p)
    raise cli.PMError("could not start the board server: port(s) %s "
                      "already in use" % ", ".join(map(str, tried)))


def _reuse_or_restart(state, dbfile):
    info = _info(state["host"], state["port"])
    reason = stale_reason(info)
    if reason is None:
        return state, True, None
    return _restart(state, info, dbfile, reason), False, reason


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
        if not _is_serve_process(pid):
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

def cmd_serve(ctx, args):
    if args.ensure:
        state, reused, reason = ensure_server(args.host, args.port)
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
        return data, state["url"]
    if args.stop:
        data = stop_server()
        if data["stopped"]:
            text = "pm: stopped the board server (pid %d)" % data["pid"]
        else:
            text = data.get("note") or "pm: no board server running"
        return data, text
    if args.status:
        state = running_server()
        if state is None:
            return ({"running": False, "url": None, "pid": None,
                     "port": None, "build": None, "stale": False},
                    "pm: board server not running")
        info = _info(state["host"], state["port"])
        reason = stale_reason(info)
        data = {"running": True, "url": state["url"], "pid": state["pid"],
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
        return data, text

    server = BoardServer(args.host, args.port)
    server.quiet = ctx.json
    server.repo_hint = os.path.abspath(ctx.repo)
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
