"""The network listener's gate (docs/lan.md, decision 4): one check in front
of routing for every request the network listener gets.

``BoardHandler._dispatch_one`` calls :func:`gate` right after the Host
check, before it looks at the path, when the server has a ``lan``
(:class:`pmtool.lan_serve.Lan`); the loopback listener has none. Without a
live session the only answers are the login page (``GET``/``HEAD`` of a
path outside ``/api/``), the form's ``POST /login`` and a 401 for the rest,
so a route, static file or page added later is behind the gate by default.
A client whose socket peer is loopback passes (the loopback rule), decided
by the socket address, never a header. Standard library only."""

import base64
import hashlib
import html
import http.cookies
import ipaddress
import threading
import time
import urllib.parse

from pmtool import lan_passcode
from pmtool.routes import HTTPError

LOGIN = "/login"
LOGOUT = "/logout"
MAX_FORM = 4096
NEED_LOGIN = "log in first: open the board's address in a browser"

_current = threading.local()


def current():
    """The session record of the network request this thread is answering
    (None on the loopback listener, or before login)."""
    return getattr(_current, "session", None)


def is_loopback(client_address):
    host = client_address[0] if client_address else ""
    try:
        ip = ipaddress.ip_address(str(host).split("%")[0])
    except ValueError:
        return False
    return (getattr(ip, "ipv4_mapped", None) or ip).is_loopback


def cookie_name(lan):
    return "pm_lan_%d" % lan.port


def _cookie(handler, lan):
    raw = handler.headers.get("Cookie")
    if not raw:
        return None
    jar = http.cookies.SimpleCookie()
    try:
        jar.load(raw)
    except http.cookies.CookieError:
        return None
    m = jar.get(cookie_name(lan))
    return m.value if m is not None else None


def session_of(handler, lan):
    """``(token, record)`` of the request's live session, or (None, None)."""
    token = _cookie(handler, lan)
    if not token:
        return None, None
    rec = lan.store.check(token, lan.passcode_id())
    return (token, rec) if rec else (None, None)


def gate(handler, lan):
    """True when the gate answered the request itself; False to let the
    server route it (a loopback peer, or a live session)."""
    _current.session = None
    if lan.trust_loopback and is_loopback(handler.client_address):
        return False
    path = urllib.parse.urlsplit(handler.path).path
    method = handler.command
    if path == LOGIN:
        if method in ("GET", "HEAD"):
            token, rec = session_of(handler, lan)
            if rec:
                _redirect(handler, _next(handler))
            else:
                _page(handler, 200, lan, next_path=_next(handler))
        elif method == "POST":
            _login(handler, lan)
        else:
            raise HTTPError(405, "method %s not allowed" % method,
                            {"Allow": "GET, HEAD, POST"})
        return True
    token, rec = session_of(handler, lan)
    if path == LOGOUT:
        if method != "POST":
            raise HTTPError(405, "method %s not allowed" % method,
                            {"Allow": "POST"})
        if rec is None:
            raise HTTPError(401, NEED_LOGIN)
        handler._check_origin()
        handler._check_token()
        lan.store.end(token)
        handler._send_json(200, {"logged_out": True},
                           {"Set-Cookie": _set_cookie(lan, "", 0)})
        return True
    if rec is not None:
        _current.session = rec
        return False
    if method in ("GET", "HEAD") and not (path == "/api"
                                          or path.startswith("/api/")):
        _page(handler, 401, lan, next_path=_safe_next(handler.path))
        return True
    raise HTTPError(401, NEED_LOGIN)


# ---------------------------------------------------------------- login

def _next(handler):
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(handler.path).query)
    return _safe_next((q.get("next") or ["/"])[-1])


def _safe_next(p):
    """A same-site path to go back to after login, else ``/``."""
    if not isinstance(p, str) or len(p) > 512 or not p.startswith("/") \
            or p.startswith("//") or "\\" in p or any(
                c in p for c in "\r\n\t\x00") or p.startswith(LOGIN):
        return "/"
    return p


def _read_form(handler):
    ctype = (handler.headers.get("Content-Type") or "").split(";")[0]
    if ctype.strip().lower() != "application/x-www-form-urlencoded":
        handler.close_connection = True
        raise HTTPError(415, "the login form is sent as "
                        "application/x-www-form-urlencoded")
    try:
        length = int(handler.headers.get("Content-Length", ""))
    except ValueError:
        handler.close_connection = True
        raise HTTPError(411, "Content-Length required") from None
    if length < 0 or length > MAX_FORM:
        handler.close_connection = True
        raise HTTPError(413, "the login form is too large")
    raw = handler.rfile.read(length)
    handler._body_read = True
    try:
        form = urllib.parse.parse_qs(raw.decode("utf-8"),
                                     keep_blank_values=True)
    except (UnicodeDecodeError, ValueError):
        form = {}
    return {k: v[-1] for k, v in form.items()}


def _login(handler, lan):
    handler._check_origin()
    form = _read_form(handler)
    nxt = _safe_next(form.get("next") or "/")
    addr = str(handler.client_address[0]) if handler.client_address else "?"
    wait = lan.limiter.blocked(addr)
    if wait > 0:
        mins = max(1, int(wait // 60) + (1 if wait % 60 else 0))
        _page(handler, 429, lan, next_path=nxt,
              error="Too many wrong tries. Try again in %d minute%s."
              % (mins, "" if mins == 1 else "s"),
              headers={"Retry-After": str(int(wait) + 1)})
        return
    if not lan.limiter.checks.acquire(blocking=False):
        _page(handler, 429, lan, next_path=nxt,
              error="The board is checking other passcodes. Try again in a "
              "moment.", headers={"Retry-After": "2"})
        return
    try:
        rec = lan_passcode.load(p=lan.passcode_path)
        if rec is None:
            _page(handler, 503, lan, next_path=nxt,
                  error="No passcode is set on the computer that runs the "
                  "board. Set one there with pm lan passcode.")
            return
        ok = lan_passcode.verify(form.get("passcode") or "", rec)
        if not ok:
            lan.limiter.failed(addr)
            time.sleep(lan.limiter.DELAY_S)
    finally:
        lan.limiter.checks.release()
    if not ok:
        _page(handler, 401, lan, next_path=nxt,
              error="That passcode is not right.")
        return
    lan.limiter.succeeded(addr)
    token = lan.store.create(lan_passcode.record_id(rec), addr,
                             handler.headers.get("User-Agent"))
    _redirect(handler, nxt, {"Set-Cookie": _set_cookie(
        lan, token, lan.session_s)})


def _set_cookie(lan, value, max_age):
    return ("%s=%s; Path=/; Max-Age=%d; HttpOnly; SameSite=Strict"
            % (cookie_name(lan), value, max_age))


# ---------------------------------------------------------------- page

STYLE = """
:root { color-scheme: light dark;
  --bg: light-dark(#f3f4f1, #151a17); --card: light-dark(#ffffff, #222924);
  --fg: light-dark(#1d2420, #e4e9e4); --muted: light-dark(#5f6a63, #9aa59d);
  --border: light-dark(#7c857e, #6f7a72); --accent: light-dark(#2f6b4f, #7cc39d);
  --accent-fg: light-dark(#ffffff, #10251a); --focus: light-dark(#1f5fbf, #8ab4ff);
  --error: light-dark(#b4352a, #ef7b6f); }
* { box-sizing: border-box; }
html, body { margin: 0; }
body { background: var(--bg); color: var(--fg); min-height: 100vh;
  font: 16px/1.5 ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
main { max-width: 26rem; margin: 0 auto; padding: 48px 16px; }
.box { background: var(--card); border: 1px solid var(--border); border-radius: 8px; padding: 20px 16px; }
h1 { font-size: 1.25rem; margin: 0 0 8px; }
p { margin: 0 0 12px; }
label { display: block; font-weight: 600; margin: 4px 0 6px; }
input { width: 100%; font: inherit; color: var(--fg); background: var(--card);
  border: 1px solid var(--border); border-radius: 6px; padding: 10px 12px; min-height: 44px; }
button { width: 100%; font: inherit; font-weight: 600; min-height: 44px; margin-top: 12px;
  color: var(--accent-fg); background: var(--accent); border: 1px solid var(--accent); border-radius: 6px; cursor: pointer; }
input:focus-visible, button:focus-visible { outline: 2px solid var(--focus); outline-offset: 2px; }
.error { color: var(--error); font-weight: 600; margin: 10px 0 0; }
.note { color: var(--muted); font-size: 0.875rem; margin-top: 16px; }
code { font-size: 0.875em; }
""".strip()
STYLE_HASH = base64.b64encode(hashlib.sha256(STYLE.encode()).digest()).decode()
CSP = ("default-src 'none'; style-src 'sha256-%s'; form-action 'self'; "
       "frame-ancestors 'none'; base-uri 'none'" % STYLE_HASH)

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<meta name="robots" content="noindex">
<title>Log in to the board</title>
<style>%(style)s</style>
</head>
<body>
<main>
<div class="box">
<h1>Log in to the board</h1>
<p>This board runs on another computer. Enter its passcode to use it from this device.</p>
<form method="post" action="/login">
<input type="hidden" name="next" value="%(next)s">
<label for="passcode">Passcode</label>
<input id="passcode" name="passcode" type="password" autocomplete="current-password" autocapitalize="none" autocorrect="off" spellcheck="false" maxlength="256" required autofocus%(invalid)s>
%(error)s<button type="submit">Log in</button>
</form>
</div>
<p class="note">Whoever logs in can start agents that spend money and run commands on that computer. The connection is not encrypted: anyone on this network can read what is sent, the passcode too. Use it only on a network you trust. The passcode is set on the computer that runs the board, with <code>pm lan passcode</code>.</p>
</main>
</body>
</html>
"""


def login_html(next_path="/", error=None):
    err = ""
    if error:
        err = ('<p class="error" id="passcode-error" role="alert">%s</p>\n'
               % html.escape(error))
    return PAGE % {
        "style": STYLE, "next": html.escape(next_path, quote=True),
        "error": err,
        "invalid": (' aria-invalid="true" aria-describedby="passcode-error"'
                    if error else "")}


def _headers(handler, extra=None):
    handler.send_header("X-Content-Type-Options", "nosniff")
    # Not no-referrer: under it a browser sends "Origin: null" with the
    # form's POST, which the Origin check refuses (found in Chrome).
    handler.send_header("Referrer-Policy", "same-origin")
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("X-Frame-Options", "DENY")
    for k, v in (extra or {}).items():
        handler.send_header(k, v)
    if handler.close_connection:
        handler.send_header("Connection", "close")


def _page(handler, status, lan, next_path="/", error=None, headers=None):
    body = login_html(next_path, error).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "text/html; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Content-Security-Policy", CSP)
    _headers(handler, headers)
    handler.end_headers()
    if handler.command != "HEAD":
        handler.wfile.write(body)


def _redirect(handler, where, headers=None):
    handler.send_response(303)
    handler.send_header("Location", where)
    handler.send_header("Content-Length", "0")
    _headers(handler, headers)
    handler.end_headers()
