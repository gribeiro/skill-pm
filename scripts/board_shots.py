#!/usr/bin/env python3
"""Screenshot the local board at desktop and phone widths in both themes.

Usage:
    scripts/board_shots.py --out DIR [--tasks N | --db PATH]
                           [--path /squads ...] [--project NAME]
                           [--roadmap]
    scripts/board_shots.py --out DIR --themes all|ID,ID [--pages P,P]
                           [--no-sheets] [--sheet-format png|jpeg]
    scripts/board_shots.py --out DIR --sheets-only [--sheet-format ...]
    scripts/board_shots.py --out DIR --story [--path /squads ...]
    scripts/board_shots.py --readme

``--story`` serves the believable demo project of scripts/demo_story.py
(a clinic booking service mid-sprint, with every page filled) instead of
the quick ``seed()``. ``--readme`` retakes README.md's two images from it
in place (desktop, light): docs/design/shots/readme/board-desk-light.png
and docs/design/shots/roadmap/roadmap-desk-light.png (``--out`` elsewhere
writes the same paths under that folder).

By default it seeds a throwaway DB with demo data (``--tasks``, default 40);
``--db PATH`` instead copies that DB to a temp file and serves the copy, so
the given DB is never opened or written. The board is served by
``pmtool.server.BoardServer`` on a free port, and headless Chrome is driven
over the DevTools protocol with a small stdlib websocket client.

For each path (``/`` plus any ``--path``) it writes four PNGs to ``--out``:

    desk-light.png  desk-dark.png    1440x900 CSS px, device scale factor 1
    phone-light.png phone-dark.png   390x844 CSS px, mobile, scale factor 2

so desktop shots are 1440x900 pixels and phone shots 780x1688 pixels. Shots
for another path get a prefix from it (``/squads`` -> ``squads-desk-light.png``).
``--roadmap`` gives the demo project a roadmap (:func:`seed_roadmap`), for
``--path /roadmap``.

Chrome is looked up at ``$CHROME`` (if set, only there), then the standard
macOS location, then ``google-chrome``/``chromium`` on PATH; when it is not
found the script exits with code 2. Chrome, the server and all temp files are
cleaned up on exit, including on errors and Ctrl-C.

With ``--themes`` it shoots every listed theme (``all``: the default and
every file in pmtool/static/themes/) in both modes at both sizes, one
folder per theme, for the page kinds in ``--pages`` (default: board, the
task sheet, Settings > Board, Inbox, Insights):

    DIR/<theme>/<page>-desk-light.png ... <page>-phone-dark.png

and then composes one contact sheet per page kind and size, every theme
in light and dark side by side with its name, with the same headless
Chrome (an HTML grid of the PNGs, screenshotted):

    DIR/contact-<page>-desk.png  DIR/contact-<page>-phone.png

``--sheets-only`` composes the sheets again from shots already in DIR.

Standard library only. Not part of scripts/check.sh.
"""

import argparse
import base64
import contextlib
import hashlib
import http.client
import json
import os
import pathlib
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pmtool import db, runs, squads  # noqa: E402

MAC_CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
PATH_CHROMES = ("google-chrome", "google-chrome-stable", "chromium",
                "chromium-browser")

# (name, width, height, device scale factor, mobile)
VIEWPORTS = (("desk", 1440, 900, 1, False),
             ("phone", 390, 844, 2, True))
THEMES = ("light", "dark")
LAST_PROJECT = "board.last-project"  # the pref the board opens on (static/prefs.js)
DEMO_PROJECT = "demo"

EXIT_NO_CHROME = 2

# scripts/browser_sweep.py sets PM_SWEEP_COUNTS to a file of its own per
# class run: one "launch" line per Chrome started and one "load" line per
# page load (Page.navigate or Page.reload) sent, so the sweep can report
# where its time goes. Unset (the default), nothing is written.
COUNTS_ENV = "PM_SWEEP_COUNTS"


def count(kind):
    path = os.environ.get(COUNTS_ENV)
    if not path:
        return
    with contextlib.suppress(OSError):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        try:
            os.write(fd, (kind + "\n").encode())
        finally:
            os.close(fd)


class ShotError(Exception):
    pass


# ---------------------------------------------------------------- chrome

def find_chrome(env=None):
    """Path to a Chrome binary, or None. ``$CHROME``, when set, is the only
    place looked at, so a wrong value fails instead of silently falling back."""
    env = os.environ if env is None else env
    if env.get("CHROME"):
        p = env["CHROME"]
        return p if os.path.isfile(p) and os.access(p, os.X_OK) else None
    if os.path.isfile(MAC_CHROME) and os.access(MAC_CHROME, os.X_OK):
        return MAC_CHROME
    for name in PATH_CHROMES:
        found = shutil.which(name, path=env.get("PATH", ""))
        if found:
            return found
    return None


def chrome_missing_message(env=None):
    env = os.environ if env is None else env
    if env.get("CHROME"):
        return ("board_shots: Chrome not found: $CHROME=%r is not an "
                "executable file" % env["CHROME"])
    return ("board_shots: Chrome not found (looked at %r and for %s on PATH); "
            "install Google Chrome or set CHROME=/path/to/chrome"
            % (MAC_CHROME, "/".join(PATH_CHROMES)))


def chrome_procs():
    """scripts/chrome_procs.py, loaded once per process under one name:
    board_shots itself is loaded as several module copies (each test file
    loads its own), and they must share one registry of live Chromes."""
    mod = sys.modules.get("pm_chrome_procs")
    if mod is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "pm_chrome_procs", pathlib.Path(__file__).with_name("chrome_procs.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod = sys.modules.setdefault("pm_chrome_procs", mod)
    return mod


def proc_watch():
    """scripts/proc_watch.py, loaded once per process (as chrome_procs)."""
    mod = sys.modules.get("pm_proc_watch")
    if mod is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "pm_proc_watch", pathlib.Path(__file__).with_name("proc_watch.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod = sys.modules.setdefault("pm_proc_watch", mod)
    return mod


class Chrome:
    """Headless Chrome in its own process group with a temp profile.

    The profile is a fresh directory under chrome_procs.root_dir() (not
    ``profile_dir``, which is accepted for older callers and ignored), so
    that a sweep can find it if this process dies without cleaning up.
    ``close()`` stops Chrome's whole process tree and removes the profile;
    a Chrome not closed is closed at exit and on SIGTERM/SIGHUP (see
    scripts/chrome_procs.py), and when this process dies without any of
    that (SIGKILL), a watchdog stops it (scripts/proc_watch.py). Usable as
    a context manager."""

    # --use-mock-keychain and --password-store=basic: with a temp HOME a
    # macOS Chrome otherwise waits on a login keychain in that HOME and
    # hangs on its first navigation; with them it never asks the Keychain.
    # --disable-renderer-backgrounding: Chrome keeps its spare renderers at
    # macOS background priority (ps pri 4, against 47 for the page's), and
    # a navigation can land in one; on a loaded shared machine that process
    # got no CPU for over 30 s (runnable, its CPU time frozen) and the CDP
    # call waiting on it timed out (TestGalleryFontSwapInChrome,
    # TestGalleryWordsInChrome). With it every renderer runs at 47.
    FLAGS = ("--headless=new", "--window-size=1280,800",
             "--disable-renderer-backgrounding",
             "--disable-gpu", "--hide-scrollbars",
             "--no-first-run", "--no-default-browser-check",
             "--disable-extensions", "--disable-background-networking",
             "--disable-sync", "--mute-audio",
             "--use-mock-keychain", "--password-store=basic",
             "--remote-debugging-address=127.0.0.1",
             "--remote-debugging-port=0")

    def __init__(self, binary, profile_dir=None):
        cp = chrome_procs()
        with contextlib.suppress(Exception):
            cp.sweep()   # what owners that were killed left behind
        self.owner_pid = os.getpid()
        self.closed = False
        self.profile_dir = pathlib.Path(cp.new_profile())
        # Port 0: Chrome picks a free port and writes it to DevToolsActivePort,
        # which avoids racing another process for a port we picked.
        # An explicit window: headless Chrome's own default (about 756 px
        # wide) is inside the board's 641-1023 px fold, where the header
        # pickers move into the Filters disclosure, so a check that never
        # sized the page clicked pickers that weren't there. Checks still
        # set the size they test (Emulation).
        try:
            self.proc = subprocess.Popen(
                [binary, *self.FLAGS,
                 "--user-data-dir=" + str(self.profile_dir), "about:blank"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, start_new_session=True)
        except BaseException:
            cp.remove_profile(str(self.profile_dir))
            raise
        cp.set_chrome_pid(str(self.profile_dir), self.proc.pid)
        cp.register(self)
        # Cleanup never runs when this process is SIGKILLed: a watchdog
        # stops the group and the profile's processes the moment it is
        # gone (scripts/proc_watch.py), not at the next sweep.
        self.watchdog = None
        with contextlib.suppress(Exception):
            self.watchdog = proc_watch().watch(
                self.proc.pid, label="headless Chrome",
                chrome_profile=str(self.profile_dir))
        count("launch")
        self.port = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def wait_port(self, timeout=20.0):
        f = pathlib.Path(self.profile_dir) / "DevToolsActivePort"
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.proc.poll() is not None:
                raise ShotError("Chrome exited early (code %s)"
                                % self.proc.returncode)
            try:
                first = f.read_text().splitlines()[0].strip()
                if first:
                    self.port = int(first)
                    return self.port
            except (OSError, IndexError, ValueError):
                pass
            time.sleep(0.05)
        raise ShotError("Chrome did not open its DevTools port in %ds"
                        % timeout)

    def page_ws_url(self, timeout=10.0):
        end = time.monotonic() + timeout
        last = None
        while time.monotonic() < end:
            try:
                targets = http_json("127.0.0.1", self.port, "/json/list")
                pages = [t for t in targets if t.get("type") == "page"
                         and t.get("webSocketDebuggerUrl")]
                if pages:
                    return pages[0]["webSocketDebuggerUrl"]
            except (OSError, ValueError, http.client.HTTPException) as e:
                last = e
            time.sleep(0.1)
        raise ShotError("no Chrome page target found (%s)" % last)

    def close(self):
        """Stop Chrome and everything using its profile, remove the
        profile. Safe to call twice; does nothing in a forked child (the
        Chrome is its parent's)."""
        if getattr(self, "closed", False) or getattr(
                self, "owner_pid", os.getpid()) != os.getpid():
            return
        self.closed = True
        cp = chrome_procs()
        cp.unregister(self)
        if self.proc.poll() is None:
            for sig, wait in ((signal.SIGTERM, 5), (signal.SIGKILL, 5)):
                try:
                    os.killpg(self.proc.pid, sig)
                except (ProcessLookupError, PermissionError):
                    break
                try:
                    self.proc.wait(wait)
                    break
                except subprocess.TimeoutExpired:
                    continue
        # Helpers can outlive the browser process; sweep the group (while
        # the browser is unreaped its pid, the group id, can't be reused).
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(self.proc.pid, signal.SIGKILL)
        with contextlib.suppress(Exception):
            self.proc.wait(5)
        # Stopped here: its watchdog must not report killed helpers that
        # are not reaped yet as left behind.
        with contextlib.suppress(Exception):
            proc_watch().release(getattr(self, "watchdog", None))
        # Anything else still naming this profile (it is unique to us); the
        # profile is removed once ps shows nothing uses it, else kept for
        # the sweep after this process (its owner) is gone.
        with contextlib.suppress(Exception):
            cp.stop_and_remove(str(self.profile_dir), wait=2.0)


def http_json(host, port, path, timeout=5):
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request("GET", path)
        resp = conn.getresponse()
        body = resp.read()
        if resp.status != 200:
            raise ValueError("GET %s: HTTP %d" % (path, resp.status))
        return json.loads(body)
    finally:
        conn.close()


# ---------------------------------------------------------------- websocket

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
OP_CONT, OP_TEXT, OP_BINARY, OP_CLOSE, OP_PING, OP_PONG = 0, 1, 2, 8, 9, 10


def ws_accept_key(key):
    return base64.b64encode(
        hashlib.sha1((key + WS_GUID).encode()).digest()).decode()


def encode_frame(payload, opcode=OP_TEXT, mask=None, fin=True):
    """One masked client frame (RFC 6455 section 5.2)."""
    if isinstance(payload, str):
        payload = payload.encode()
    mask = os.urandom(4) if mask is None else mask
    n = len(payload)
    head = bytearray([(0x80 if fin else 0) | opcode])
    if n < 126:
        head.append(0x80 | n)
    elif n < 1 << 16:
        head.append(0x80 | 126)
        head += struct.pack(">H", n)
    else:
        head.append(0x80 | 127)
        head += struct.pack(">Q", n)
    head += mask
    return bytes(head) + _xor(payload, mask)


def _xor(data, mask):
    if not data:
        return b""
    # Mask in one big-int XOR rather than byte by byte (screenshots are MBs).
    reps = (len(data) + 3) // 4
    key = (mask * reps)[:len(data)]
    return (int.from_bytes(data, "big") ^ int.from_bytes(key, "big")).to_bytes(
        len(data), "big")


def decode_frame(buf):
    """Parse one frame from ``buf``. Returns ``(fin, opcode, payload, used)``
    or None if ``buf`` doesn't hold a whole frame yet. Masked frames (which
    servers shouldn't send) are unmasked."""
    if len(buf) < 2:
        return None
    b1, b2 = buf[0], buf[1]
    n = b2 & 0x7F
    pos = 2
    if n == 126:
        if len(buf) < 4:
            return None
        n = struct.unpack(">H", buf[2:4])[0]
        pos = 4
    elif n == 127:
        if len(buf) < 10:
            return None
        n = struct.unpack(">Q", buf[2:10])[0]
        pos = 10
    mask = None
    if b2 & 0x80:
        if len(buf) < pos + 4:
            return None
        mask = bytes(buf[pos:pos + 4])
        pos += 4
    if len(buf) < pos + n:
        return None
    payload = bytes(buf[pos:pos + n])
    if mask:
        payload = _xor(payload, mask)
    return bool(b1 & 0x80), b1 & 0x0F, payload, pos + n


class WebSocket:
    def __init__(self, url, timeout=30.0):
        u = urllib.parse.urlsplit(url)
        if u.scheme != "ws":
            raise ValueError("only ws:// URLs are supported: %r" % url)
        self.sock = socket.create_connection((u.hostname, u.port or 80),
                                             timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        path = u.path + ("?" + u.query if u.query else "")
        self.sock.sendall((
            "GET %s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\n"
            "Connection: Upgrade\r\nSec-WebSocket-Key: %s\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n" % (path, u.netloc, key)
        ).encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ShotError("websocket handshake: connection closed")
            buf += chunk
        head, self.buf = buf.split(b"\r\n\r\n", 1)
        self.buf = bytearray(self.buf)
        lines = head.decode("latin-1").split("\r\n")
        if " 101 " not in lines[0] + " ":
            raise ShotError("websocket handshake failed: %s" % lines[0])
        headers = {k.strip().lower(): v.strip() for k, v in
                   (ln.split(":", 1) for ln in lines[1:] if ":" in ln)}
        if headers.get("sec-websocket-accept") != ws_accept_key(key):
            raise ShotError("websocket handshake: bad Sec-WebSocket-Accept")

    def send_text(self, text):
        if ('"Page.navigate"' in text or '"Page.reload"' in text) and \
                os.environ.get(COUNTS_ENV):
            count("load")
        self.sock.sendall(encode_frame(text))

    def _frame(self):
        while True:
            got = decode_frame(self.buf)
            if got is not None:
                del self.buf[:got[3]]
                return got[:3]
            chunk = self.sock.recv(1 << 20)
            if not chunk:
                raise ShotError("websocket closed by Chrome")
            self.buf += chunk

    def recv_text(self):
        """Next whole message, reassembling fragments and answering pings."""
        parts = []
        while True:
            fin, op, payload = self._frame()
            if op == OP_PING:
                self.sock.sendall(encode_frame(payload, OP_PONG))
                continue
            if op == OP_PONG:
                continue
            if op == OP_CLOSE:
                raise ShotError("websocket closed by Chrome")
            parts.append(payload)
            if fin:
                return b"".join(parts).decode()

    def close(self):
        with contextlib.suppress(OSError):
            self.sock.sendall(encode_frame(b"", OP_CLOSE))
        with contextlib.suppress(OSError):
            self.sock.close()


class CDP:
    def __init__(self, ws):
        self.ws = ws
        self.next_id = 0
        self.page_on = False

    def call(self, method, reply_within=None, **params):
        """Send ``method``; its result. ``reply_within`` (seconds) bounds
        the wait for the reply (a ShotError then), else the socket's own
        timeout does."""
        self.next_id += 1
        mid = self.next_id
        if method == "Page.enable":
            self.page_on = True
        self.ws.send_text(json.dumps({"id": mid, "method": method,
                                      "params": params}))
        end = None if reply_within is None else \
            time.monotonic() + reply_within
        was = self.ws.sock.gettimeout()
        try:
            while True:
                try:
                    if end is not None:
                        left = end - time.monotonic()
                        if left <= 0:
                            raise socket.timeout()
                        self.ws.sock.settimeout(left)
                    msg = json.loads(self.ws.recv_text())
                except socket.timeout:
                    if end is None:
                        raise
                    raise ShotError("%s: no reply within %.0f s"
                                    % (method, reply_within)) from None
                if msg.get("id") != mid:
                    continue  # an event, or a stale reply
                if "error" in msg:
                    raise ShotError("%s: %s" % (method, msg["error"]))
                return msg.get("result", {})
        finally:
            if end is not None:
                self.ws.sock.settimeout(was)

    def evaluate(self, expr, reply_within=None):
        bound = {} if reply_within is None else \
            {"reply_within": reply_within}  # (a subclass's call may not take it)
        r = self.call("Runtime.evaluate", expression=expr,
                      returnByValue=True, awaitPromise=True, **bound)
        if "exceptionDetails" in r:
            # "text" is only "Uncaught": the error and its stack are in
            # the exception's description.
            d = r["exceptionDetails"]
            exc = (d.get("exception") or {}).get("description")
            raise ShotError("page script failed: %s%s"
                            % (d.get("text"), " " + exc if exc else ""))
        return r.get("result", {}).get("value")

    def navigate(self, url, timeout=90.0):
        """Page.navigate to ``url`` and wait for the new document's
        Page.loadEventFired (Page.enable is turned on first if it is not):
        a Runtime.evaluate sent while Chrome swaps the documents can go
        unanswered (the socket's 30 s TimeoutError) or read the old page.
        Events come in order, so the first load event after the reply is
        this navigation's. No loaderId in the reply: a same-document
        navigation (only the #hash differs), done once Chrome replies.
        The load gets its own deadline: under heavy load a page load took
        longer than the socket's 30 s."""
        if not self.page_on:
            self.call("Page.enable")
        self.next_id += 1
        mid = self.next_id
        self.ws.send_text(json.dumps({"id": mid, "method": "Page.navigate",
                                      "params": {"url": url}}))
        replied = False
        end = time.monotonic() + timeout
        was = self.ws.sock.gettimeout()
        try:
            while True:
                left = end - time.monotonic()
                if left <= 0:
                    raise socket.timeout()
                self.ws.sock.settimeout(left)
                msg = json.loads(self.ws.recv_text())
                if msg.get("id") == mid:
                    err = msg.get("error") or \
                        msg.get("result", {}).get("errorText")
                    if err:
                        raise ShotError("navigating to %s: %s" % (url, err))
                    replied = True
                    if "loaderId" not in msg.get("result", {}):
                        return
                elif replied and msg.get("method") == "Page.loadEventFired":
                    return
        except socket.timeout:
            raise ShotError("%s did not load within %d s"
                            % (url, timeout)) from None
        finally:
            self.ws.sock.settimeout(was)


# ---------------------------------------------------------------- data

DEMO_TITLES = (
    "Sprint picker on the board", "Card drag between lanes",
    "Squad rollup on the status page", "Keyboard shortcuts for lanes",
    "Run history in the task detail",
    "Retro summary when a sprint closes, with carried and rework counts",
    "Phone layout for lanes", "Dark theme tokens", "Empty-state copy",
    "Event log pagination", "Faster ready-task query",
    "Validate squad scopes", "Migrate legacy sprint notes",
    "Auto-push pause banner", "Merge conflict hint",
    "Worker model per squad", "Board favicon", "Owner filter",
    "Search tasks by title", "Long titles wrap cleanly on narrow screens "
    "without overflowing the card", "Notes editor autosave",
    "Blocked reason on the card", "Priority badge contrast",
    "gc dry-run output", "Status --all summary",
)


# Labels per task, cycled: none, one, a few, and more than a card shows.
DEMO_LABELS = ([], ["bug"], ["found-by-worker", "ux"], [], ["docs"],
               ["bug", "found-by-worker", "needs design", "perf", "ux"],
               ["perf"], [])


def seed(conn, n_tasks=40, project=DEMO_PROJECT):
    """Fill ``conn`` with a demo project: three sprints (closed, active,
    planned), two squads, ``n_tasks`` tasks across every status, priority and
    owner, a few dependencies, labels and a few runs. Returns the project
    name."""
    db.upsert_project(conn, project, goal="Demo data for board screenshots",
                      base="main", max_workers=3)
    sprints = ("Foundations", "Board polish", "Later")
    for i, name in enumerate(sprints):
        db.add_sprint(conn, project, name, goal="%s work" % name)
    db.start_sprint(conn, project, sprints[0])
    squads.add_squad(conn, project, "web", goal="Board front end",
                     scope=["pmtool/static/", "pmtool/server.py"])
    squads.add_squad(conn, project, "core", goal="CLI and store",
                     scope=["pmtool/db.py", "pmtool/cli.py"], max_workers=2)
    n_found = min(4, n_tasks)
    slugs = []
    for i in range(n_tasks):
        title = DEMO_TITLES[i % len(DEMO_TITLES)]
        if i >= len(DEMO_TITLES):
            title += " (%d)" % (i // len(DEMO_TITLES) + 1)
        slug = "t%02d-%s" % (i + 1, db.slugify(title)[:24].strip("-"))
        if i < n_found:
            sprint = sprints[0]
        elif i % 7 == 6:
            sprint = sprints[2]
        elif i % 11 == 10:
            sprint = None
        else:
            sprint = sprints[1]
        squad = (None, "web", "core")[i % 3]
        deps = [slugs[i - 3]] if i >= 3 and i % 5 == 0 else []
        db.add_task(conn, project, slug, title,
                    detail="Demo task %d." % (i + 1),
                    priority=db.PRIORITIES[i % len(db.PRIORITIES)],
                    owner=db.OWNERS[(i // 2) % len(db.OWNERS)],
                    depends_on=deps, sprint=sprint, squad=squad,
                    labels=DEMO_LABELS[i % len(DEMO_LABELS)])
        slugs.append(slug)
        if i < n_found:
            db.update_task(conn, project, slug, status="done")
    db.close_sprint(conn, project, sprints[0])
    db.start_sprint(conn, project, sprints[1])
    for i, slug in enumerate(slugs[n_found:], n_found):
        status = db.STATUSES[i % len(db.STATUSES)]
        fields = {"status": status}
        if status == "blocked":
            owner = db.OWNERS[(i // 2) % len(db.OWNERS)]
            fields["notes"] = ("Escalated: waiting on the PM."
                               if owner == "pm"
                               else "Waiting on a decision from you.")
        if status in ("in_progress", "review"):
            fields["branch"] = "pm/" + slug
        db.update_task(conn, project, slug, **fields)
        if status in ("in_progress", "review", "done") and i % 2 == 0:
            runs.start_run(conn, project, slug, model="opus")
            if status != "in_progress":
                runs.finish_run(conn, project, slug,
                                "failed" if i % 4 == 0 else "ok")
    return project


def seed_roadmap(conn, project=DEMO_PROJECT):
    """A roadmap mid-way for the demo project (``--roadmap``; the README's
    Roadmap screenshot): a vision, a dialogue with one answered round of
    questions, and goals in every state: one planned as a sprint of its
    own with three tasks, one approved and acknowledged by the PM, two proposed
    (one of them a suggestion) and one removed."""
    from pmtool import roadmap as rm
    rm.set_vision(conn, project, "In the next three months: the board works "
                  "offline, it is comfortable on a phone, and a small team "
                  "can share it.", by=rm.YOU)
    rm.say(conn, project, "Phones matter most: I check the board on the "
           "train.", by=rm.YOU)
    rm.ask(conn, project, {"questions": [{
        "header": "Offline", "question": "Offline for reading only, or for "
        "edits too?", "options": [{"label": "Reading first"},
                                  {"label": "Edits too"}]}]})
    rm.answer(conn, project, {"answers": [{"selected": ["Reading first"]}]})
    phone = rm.add_item(conn, project, "Phone layout polish",
                        goal="Every view is comfortable at 390 px.",
                        rationale="From your vision: you check the board on "
                        "the train.", by=rm.OWNER)
    read = rm.add_item(conn, project, "Offline reading",
                       goal="The board opens and reads without the server.",
                       rationale="From your vision: reading first, as you "
                       "answered.", by=rm.OWNER)
    rm.add_item(conn, project, "Edits made offline",
                goal="Edits wait and merge when the server is back.",
                rationale="Suggestion: the next step after reading offline.",
                by=rm.OWNER)
    rm.add_item(conn, project, "Shared boards for small teams",
                goal="Two or three people work on one board.",
                rationale="From your vision: a small team can share it.",
                by=rm.OWNER)
    native = rm.add_item(conn, project, "A native phone app",
                         rationale="Suggestion: an app store presence.",
                         by=rm.OWNER)
    rm.say(conn, project, "I proposed four goals in order, phones first, and "
           "one suggestion of mine. I left out a server rewrite: nothing in "
           "your vision needs it.", by=rm.OWNER)
    rm.remove_item(conn, project, native["id"])
    rm.approve(conn, project, [phone["id"], read["id"]])
    db.add_sprint(conn, project, "Phones", goal="Phone layout polish")
    for slug, title in (("phone-grid", "Board grid at 390 px"),
                        ("phone-sheet", "Task sheet as a full-screen page"),
                        ("phone-header", "Header menu for small screens")):
        db.add_task(conn, project, slug, title, sprint="Phones",
                    source=rm.SOURCE + str(phone["id"]))
    rm.mark_planned(conn, project, phone["id"], "Phones", by=rm.PM)
    rm.ack(conn, project, [read["id"]], note="Planning this as a sprint "
           "after Phones.", by=rm.PM)
    return project


def copy_db(src, dest_dir):
    """Copy the DB at ``src`` (and its WAL, if any) into ``dest_dir`` without
    opening it, and return the copy's path."""
    src = pathlib.Path(src).expanduser()
    if not src.is_file():
        raise ShotError("--db %s: no such file" % src)
    dest = pathlib.Path(dest_dir) / "board.db"
    shutil.copyfile(src, dest)
    wal = src.with_name(src.name + "-wal")
    if wal.is_file():
        shutil.copyfile(wal, dest.with_name(dest.name + "-wal"))
    return dest


def seed_history(conn, project=DEMO_PROJECT, sprints=5, per_sprint=6):
    """Closed sprints with dated moves and runs, so the Insights charts have
    lines, boxes, bars and an outlier arrow to draw (``seed()`` has one
    closed sprint and no timed work). Times are fixed, in early 2026."""
    import random
    rnd = random.Random(7)
    models = ("opus", "sonnet", "haiku")

    def ts(minute):
        d, rest = divmod(minute, 1440)
        h, m = divmod(rest, 60)
        return "2026-01-%02dT%02d:%02d:00Z" % (1 + d, h, m)

    def ev(tid, kind, data, minute):
        conn.execute("INSERT INTO events (ts, project, task_id, kind, data) VALUES (?, ?, ?, ?, ?)",
                     (ts(minute), project, tid, kind, json.dumps(data)))
    for n in range(sprints):
        name = "History %d" % (n + 1)
        start = n * 4 * 1440
        db.add_sprint(conn, project, name)
        with conn:
            conn.execute("UPDATE sprints SET status = 'closed', started = ?, closed = ? WHERE project = ? AND name = ?",
                         (ts(start), ts(start + 4 * 1440 - 1), project, name))
        for i in range(per_sprint):
            slug = "h%d-%d-past-work" % (n + 1, i + 1)
            db.add_task(conn, project, slug, "Past work %d.%d" % (n + 1, i + 1),
                        priority=db.PRIORITIES[i % len(db.PRIORITIES)],
                        labels=[("bug", "feature", "docs")[i % 3]])
            tid = db.get_task(conn, project, slug)["id"]
            begin = start + 60 * rnd.randint(1, 20)
            # One task per sprint far slower than the rest: an outlier arrow.
            took = 60 * (rnd.randint(2, 30) if i else 60 + 10 * n)
            with conn:
                conn.execute("DELETE FROM events WHERE task_id = ?", (tid,))
                conn.execute("UPDATE tasks SET sprint = ?, status = 'done', created = ? WHERE id = ?",
                             (name, ts(start), tid))
                ev(tid, "status", {"from": "backlog", "to": "in_progress"}, begin)
                rework = i % 4 == 1
                if rework:
                    ev(tid, "run_start", {"run": 1, "model": models[i % 3]}, begin)
                    ev(tid, "run_finish", {"run": 1, "outcome": "failed"}, begin + took // 3)
                ev(tid, "run_start", {"run": 2 if rework else 1, "model": models[(i + n) % 3]}, begin + took // 3)
                ev(tid, "run_finish", {"run": 2 if rework else 1, "outcome": "ok"}, begin + took - 5)
                ev(tid, "status", {"from": "in_progress", "to": "review"}, begin + took - 4)
                ev(tid, "status", {"from": "review", "to": "done"}, begin + took)


def demo_story():
    """scripts/demo_story.py as a module (this script is also loaded by
    path from tests, with scripts/ not on sys.path)."""
    import importlib.util
    name = "demo_story"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(
            name, ROOT / "scripts" / "demo_story.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
    return sys.modules[name]


def prepare_db(tmp, src=None, n_tasks=40, story=False):
    """The DB to serve: a copy of ``src``, the demo story (``story``) or a
    freshly seeded ``seed()`` one in ``tmp``."""
    if story:
        path = pathlib.Path(tmp) / "board.db"
        conn = db.connect(path)
        try:
            demo_story().seed_story(conn)
        finally:
            conn.close()
        return path
    if src is not None:
        path = copy_db(src, tmp)
        conn = db.connect(path)
        conn.close()
        return path
    path = pathlib.Path(tmp) / "board.db"
    conn = db.connect(path)
    try:
        seed(conn, n_tasks)
    finally:
        conn.close()
    return path


# ---------------------------------------------------------------- shots

def shot_prefix(path):
    """``/`` -> ``""``, ``/squads`` -> ``"squads-"``, ``/squad/web`` ->
    ``"squad-web-"``."""
    parts = [p for p in urllib.parse.urlsplit(path).path.split("/") if p]
    name = "-".join(parts)
    name = "".join(c if c.isalnum() or c in "-_." else "-" for c in name)
    return name + "-" if name else ""


def page_url(base, path, project=None):
    url = base.rstrip("/") + "/" + path.lstrip("/")
    if project:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(
            {"project": project})
    return url


# Ready when the page has loaded, fonts are in, the board (if this page has
# one) has its lanes and cards, and the DOM has stopped changing. The wait
# for the fonts is bounded (%d: milliseconds, what is left of
# wait_rendered's deadline): document.fonts.ready that never settles used
# to hold the evaluate, and the run, past it.
READY_JS = """(async () => {
  if (document.readyState !== 'complete') return null;
  const fonts = await Promise.race([document.fonts.ready.then(() => true),
    new Promise(done => setTimeout(() => done(false), %d))]);
  if (!fonts) return null;
  const board = document.getElementById('board');
  if (board && !board.hidden) {
    if (!board.querySelector('.lane')) return null;
  }
  if (!document.body || !document.body.innerText.trim()) return null;
  return [document.body.innerHTML.length, document.body.getElementsByTagName('*').length];
})()"""

# Errors of an evaluate that reached a document being replaced: not ready.
NAVIGATING = ("Execution context was destroyed", "Cannot find context",
              "Inspected target navigated or closed")


def wait_rendered(cdp, timeout=20.0, settle=3, settle_elements=8):
    """Until the markup has read the same ``settle`` times in a row, or,
    failing that, the element count ``settle_elements`` times: a ticking
    clock ("3m 38s so far", "running 1m") changes text every second, and on
    a loaded machine (slow evaluates) the markup never read the same twice.
    Every wait in it, the fonts' and each evaluate's reply, ends by the
    same deadline. A caller that navigates first should use
    :meth:`CDP.navigate`, which waits for the new document."""
    end = time.monotonic() + timeout
    last, same, same_n = None, 0, 0
    while True:
        left = end - time.monotonic()
        if left <= 0:
            break
        try:
            got = cdp.evaluate(READY_JS % (max(1, int(left * 1000 - 200)),),
                               reply_within=left)
        except ShotError as e:
            if "no reply within" in str(e):
                break
            if not any(n in str(e) for n in NAVIGATING):
                raise
            got = None
        if got is not None and last is not None:
            same = same + 1 if got[0] == last[0] else 0
            same_n = same_n + 1 if got[1] == last[1] else 0
            if same >= settle or same_n >= settle_elements:
                return
        else:
            same = same_n = 0
        last = got
        time.sleep(0.15)
    raise ShotError("page did not finish rendering in %ds" % timeout)


def check_page(srv, path):
    """Fail early, before starting Chrome, when ``path`` isn't an HTML page
    on this board (e.g. ``/squads`` on a board without that page)."""
    conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=10)
    try:
        conn.request("GET", path)
        resp = conn.getresponse()
        resp.read()
        ctype = resp.getheader("Content-Type", "")
    finally:
        conn.close()
    if resp.status != 200 or "html" not in ctype:
        raise ShotError("GET %s: HTTP %d %s; does this board have that page?"
                        % (path, resp.status, ctype))


def png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    if head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        raise ShotError("%s is not a PNG" % path)
    return struct.unpack(">II", head[16:24])


def take_shots(cdp, base, paths, out, project=None, log=print):
    cdp.call("Page.enable")
    cdp.call("Runtime.enable")
    if project:
        cdp.navigate(base)
        wait_rendered(cdp)
        cdp.evaluate("fetch('/api/prefs', {method: 'PUT', headers: "
                     "{'Content-Type': 'application/json', 'X-PM-Token': "
                     "document.querySelector('meta[name=pm-write-token]')"
                     ".content}, body: "
                     "JSON.stringify({scope: 'global', key: %s, value: %s})})"
                     ".then(r => r.ok)"
                     % (json.dumps(LAST_PROJECT), json.dumps(project)))
    written = []
    for path in paths:
        url = page_url(base, path, project)
        for name, w, h, scale, mobile in VIEWPORTS:
            cdp.call("Emulation.setDeviceMetricsOverride", width=w, height=h,
                     deviceScaleFactor=scale, mobile=mobile)
            cdp.call("Emulation.setTouchEmulationEnabled", enabled=mobile)
            for theme in THEMES:
                cdp.call("Emulation.setEmulatedMedia", features=[
                    {"name": "prefers-color-scheme", "value": theme}])
                cdp.navigate(url)
                wait_rendered(cdp)
                data = cdp.call("Page.captureScreenshot", format="png",
                                fromSurface=True)["data"]
                dest = pathlib.Path(out) / ("%s%s-%s.png"
                                            % (shot_prefix(path), name, theme))
                dest.write_bytes(base64.b64decode(data))
                pw, ph = png_size(dest)
                log("%s  %dx%d  (%s)" % (dest, pw, ph, url))
                written.append(dest)
    return written


# README.md's images: (page, file under the repo root, the most CSS px of
# height to grow to so the whole page shows; None: the 900 px viewport),
# desktop light. The Roadmap grows so no goal is cut at the bottom edge.
README_SHOTS = (("/", "docs/design/shots/readme/board-desk-light.png", None),
                ("/roadmap", "docs/design/shots/roadmap/roadmap-desk-light.png",
                 1400))


def take_readme_shots(cdp, base, root, log=print):
    """README.md's images from the demo story, written under ``root``."""
    cdp.call("Page.enable")
    cdp.call("Runtime.enable")
    name, w, h, scale, mobile = VIEWPORTS[0]
    cdp.call("Emulation.setDeviceMetricsOverride", width=w, height=h,
             deviceScaleFactor=scale, mobile=mobile)
    cdp.call("Emulation.setEmulatedMedia", features=[
        {"name": "prefers-color-scheme", "value": "light"}])
    written = []
    for path, rel, grow in README_SHOTS:
        cdp.call("Emulation.setDeviceMetricsOverride", width=w, height=h,
                 deviceScaleFactor=scale, mobile=mobile)
        cdp.navigate(page_url(base, path))
        wait_rendered(cdp)
        if grow:
            need = cdp.evaluate("document.documentElement.scrollHeight")
            cdp.call("Emulation.setDeviceMetricsOverride", width=w,
                     height=max(h, min(int(need), grow)),
                     deviceScaleFactor=scale, mobile=mobile)
            wait_rendered(cdp)
        data = cdp.call("Page.captureScreenshot", format="png",
                        fromSurface=True)["data"]
        dest = pathlib.Path(root) / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(base64.b64decode(data))
        pw, ph = png_size(dest)
        log("%s  %dx%d" % (dest, pw, ph))
        written.append(dest)
    return written


# ---------------------------------------------------------------- themes

# Page kinds for --themes: name -> (path, what to do once it is rendered).
def _open_sheet(cdp):
    """Open the first card's task sheet, as a click on its title does."""
    cdp.evaluate("document.querySelector('#board .card .card-title').click(), 1")
    end = time.monotonic() + 10
    while not cdp.evaluate("document.getElementById('detail').open"):
        if time.monotonic() > end:
            raise ShotError("the task sheet did not open")
        time.sleep(0.05)
    wait_rendered(cdp)


THEME_PAGES = {
    "board": ("/", None),
    "sheet": ("/", _open_sheet),
    "settings": ("/settings/board", None),
    "inbox": ("/inbox", None),
    "insights": ("/insights", None),
}
# This device's pick, set before each document's first paint (theme.js
# reads it), like tests/theme_env.py; the theme comes from sessionStorage
# so one injected script serves every theme.
PICK_THEME_JS = ("try { var t = sessionStorage.getItem('shots-theme');"
                 " if (t) localStorage.setItem('pm-theme-name', t); } catch (e) {}")


def theme_list(spec):
    """``all`` or ``id,id``: the theme ids to shoot, checked."""
    from pmtool import themes
    known = [themes.DEFAULT_ID] + themes.theme_ids()
    if spec == "all":
        return known
    ids = [t.strip() for t in spec.split(",") if t.strip()]
    bad = [t for t in ids if t not in known]
    if bad or not ids:
        raise ShotError("--themes: no theme %s (themes: %s)"
                        % (", ".join(bad) or "given", ", ".join(known)))
    return ids


def take_theme_shots(cdp, base, out, theme_ids, pages, project=DEMO_PROJECT,
                     log=print):
    """Every theme x page x viewport x mode, into ``out/<theme>/``."""
    cdp.call("Page.enable")
    cdp.call("Runtime.enable")
    cdp.call("Page.addScriptToEvaluateOnNewDocument", source=PICK_THEME_JS)
    cdp.navigate(base)
    wait_rendered(cdp)
    written = []
    for tid in theme_ids:
        folder = pathlib.Path(out) / tid
        folder.mkdir(parents=True, exist_ok=True)
        cdp.evaluate("sessionStorage.setItem('shots-theme', %s), 1" % json.dumps(tid))
        for page in pages:
            path, then = THEME_PAGES[page]
            url = page_url(base, path, project)
            for name, w, h, scale, mobile in VIEWPORTS:
                cdp.call("Emulation.setDeviceMetricsOverride", width=w, height=h,
                         deviceScaleFactor=scale, mobile=mobile)
                cdp.call("Emulation.setTouchEmulationEnabled", enabled=mobile)
                for mode in THEMES:
                    cdp.call("Emulation.setEmulatedMedia", features=[
                        {"name": "prefers-color-scheme", "value": mode}])
                    cdp.navigate(url)
                    wait_rendered(cdp)
                    got = cdp.evaluate("document.documentElement.getAttribute('data-theme-name') || 'default'")
                    if got != tid:
                        raise ShotError("%s: the page shows theme %s" % (tid, got))
                    if then:
                        then(cdp)
                    data = cdp.call("Page.captureScreenshot", format="png",
                                    fromSurface=True)["data"]
                    dest = folder / ("%s-%s-%s.png" % (page, name, mode))
                    dest.write_bytes(base64.b64decode(data))
                    written.append(dest)
        log("%s: %d shots in %s" % (tid, len(pages) * len(VIEWPORTS) * len(THEMES), folder))
    return written


def theme_names():
    from pmtool import themes
    out = {themes.DEFAULT_ID: themes.DEFAULT_MANIFEST["name"]}
    for tid in themes.theme_ids():
        out[tid] = themes.manifest(themes.read(tid)).get("name", tid)
    return out


def sheet_html(out, theme_ids, page, view, names):
    """The contact sheet's page: a grid of ``out/<theme>/<page>-<view>-<mode>.png``
    with each theme's name and mode. Returns (html, columns, width)."""
    import html as h
    cols, width = (4, 2400) if view == "desk" else (8, 2400)
    cells = []
    for tid in theme_ids:
        for mode in THEMES:
            img = pathlib.Path(out).resolve() / tid / ("%s-%s-%s.png" % (page, view, mode))
            if not img.is_file():
                continue
            cells.append('<figure><img src="%s" alt=""><figcaption><b>%s</b> <span>%s</span>'
                         '<i>%s</i></figcaption></figure>' % (
                             img.as_uri(), h.escape(names.get(tid, tid)), h.escape(tid), mode))
    title = "%s, %s: every theme in light and dark" % (page, "1440 x 900" if view == "desk" else "390 x 844")
    page_html = ("<!doctype html><meta charset=utf-8><title>%s</title><style>"
                 "body{margin:0;padding:24px;background:#1b1d21;color:#eef0f3;"
                 "font:15px/1.4 system-ui,sans-serif}h1{font-size:24px;margin:0 0 16px;font-weight:600}"
                 ".grid{display:grid;grid-template-columns:repeat(%d,1fr);gap:20px 14px}"
                 "figure{margin:0}img{width:100%%;display:block;border-radius:4px;box-shadow:0 0 0 1px #3a3d44}"
                 "figcaption{margin-top:6px}span{color:#9aa1ad;font:13px ui-monospace,monospace;margin-left:4px}"
                 "i{float:right;font-style:normal;color:#9aa1ad;font-size:12px;text-transform:uppercase;"
                 "letter-spacing:.08em}</style><h1>%s</h1><div class=grid>%s</div>"
                 % (h.escape(title), cols, h.escape(title), "".join(cells)))
    return page_html, cols, width, len(cells)


def compose_sheets(cdp, out, theme_ids, pages, fmt="png", log=print):
    """One contact sheet per page kind and size, from the shots in ``out``."""
    names = theme_names()
    written = []
    cdp.call("Page.enable")
    cdp.call("Emulation.setEmulatedMedia", features=[])
    cdp.call("Emulation.setTouchEmulationEnabled", enabled=False)
    for page in pages:
        for view in [v[0] for v in VIEWPORTS]:
            page_html, cols, width, n = sheet_html(out, theme_ids, page, view, names)
            if not n:
                continue
            src = pathlib.Path(out) / (".contact-%s-%s.html" % (page, view))
            src.write_text(page_html, encoding="utf-8")
            cdp.call("Emulation.setDeviceMetricsOverride", width=width, height=200,
                     deviceScaleFactor=1, mobile=False)
            cdp.navigate(src.resolve().as_uri())
            end = time.monotonic() + 30
            while not cdp.evaluate("document.readyState === 'complete' && [...document.images].every(i => i.complete)"):
                if time.monotonic() > end:
                    raise ShotError("contact sheet %s: images did not load" % src)
                time.sleep(0.1)
            height = int(cdp.evaluate("document.documentElement.scrollHeight"))
            cdp.call("Emulation.setDeviceMetricsOverride", width=width, height=height,
                     deviceScaleFactor=1, mobile=False)
            time.sleep(0.3)
            opts = {"format": fmt, "fromSurface": True}
            if fmt == "jpeg":
                opts["quality"] = 70
            data = cdp.call("Page.captureScreenshot", **opts)["data"]
            dest = pathlib.Path(out) / ("contact-%s-%s.%s" % (page, view, "jpg" if fmt == "jpeg" else "png"))
            dest.write_bytes(base64.b64decode(data))
            src.unlink()
            log("%s  %dx%d  (%d shots)" % (dest, width, height, n))
            written.append(dest)
    return written


# ---------------------------------------------------------------- main

def parse_args(argv=None):
    ap = argparse.ArgumentParser(
        description="Screenshot the board at desktop and phone widths in "
                    "light and dark themes.")
    ap.add_argument("--out", help="directory for the PNGs (required, except "
                    "with --readme: the repo by default)")
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--tasks", type=int, default=40,
                     help="tasks in the seeded demo DB (default 40)")
    src.add_argument("--db", metavar="PATH",
                     help="serve a temp copy of this DB instead of demo data")
    src.add_argument("--story", action="store_true",
                     help="serve the believable demo project "
                          "(scripts/demo_story.py) instead of seed()")
    src.add_argument("--readme", action="store_true",
                     help="retake README.md's two images from the demo "
                          "story, in the repo (or under --out)")
    ap.add_argument("--path", action="append", default=[], metavar="PATH",
                    help="also shoot this page, e.g. /squads (repeatable)")
    ap.add_argument("--project", help="project to show")
    ap.add_argument("--roadmap", action="store_true",
                    help="give the demo project a roadmap (for --path "
                         "/roadmap; not with --db)")
    ap.add_argument("--themes", metavar="all|ID,ID",
                    help="shoot these themes (one folder each) and compose contact sheets")
    ap.add_argument("--pages", default=",".join(THEME_PAGES), metavar="P,P",
                    help="with --themes: page kinds (%s)" % ", ".join(THEME_PAGES))
    ap.add_argument("--no-sheets", action="store_true", help="with --themes: no contact sheets")
    ap.add_argument("--sheets-only", action="store_true",
                    help="compose the contact sheets from the theme shots already in --out")
    ap.add_argument("--sheet-format", choices=("png", "jpeg"), default="png",
                    help="contact sheet format (default png; jpeg is about a tenth the size)")
    args = ap.parse_args(argv)
    if args.out is None and not args.readme:
        ap.error("--out is required (except with --readme)")
    if args.readme and (args.path or args.themes or args.sheets_only):
        ap.error("--readme takes its own pages: not with --path or --themes")
    if (args.story or args.readme) and args.roadmap:
        ap.error("the demo story has its own roadmap: not with --roadmap")
    args.pages = [p.strip() for p in args.pages.split(",") if p.strip()]
    bad = [p for p in args.pages if p not in THEME_PAGES]
    if bad:
        ap.error("--pages: no page kind %s (kinds: %s)" % (", ".join(bad), ", ".join(THEME_PAGES)))
    if (args.themes or args.sheets_only) and args.path:
        ap.error("--path is for the plain shots, not --themes")
    if args.tasks < 1:
        ap.error("--tasks must be at least 1")
    if args.roadmap and args.db:
        ap.error("--roadmap seeds the demo DB: not with --db")
    for p in args.path:
        if not p.startswith("/"):
            ap.error("--path must start with '/': %r" % p)
    return args


def _on_sigterm(signum, frame):
    raise KeyboardInterrupt


def run(args):
    chrome_bin = find_chrome()
    if chrome_bin is None:
        print(chrome_missing_message(), file=sys.stderr)
        return EXIT_NO_CHROME
    out = pathlib.Path(args.out or ROOT).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    story = args.story or args.readme
    paths = ["/"] + [p for p in args.path if p != "/"]
    theme_ids = None
    if args.themes or args.sheets_only:
        theme_ids = theme_list(args.themes or "all")

    from pmtool import server  # after sys.path is set up

    with contextlib.ExitStack() as stack:
        tmp = stack.enter_context(
            tempfile.TemporaryDirectory(prefix="pm-board-shots-"))
        # Belt and braces: nothing in this process may fall back to the real
        # DB through db.db_path().
        os.environ["PM_DB"] = str(pathlib.Path(tmp) / "unused.db")
        db_file = prepare_db(tmp, args.db, args.tasks, story=story)
        if args.roadmap:
            conn = db.connect(db_file)
            try:
                seed_roadmap(conn)
            finally:
                conn.close()
        if args.project:
            conn = db.connect(db_file)
            try:
                if db.get_project(conn, args.project) is None:
                    raise ShotError("no project %r in the DB" % args.project)
            finally:
                conn.close()

        if args.sheets_only:
            chrome = Chrome(chrome_bin)
            stack.callback(chrome.close)
            chrome.wait_port()
            ws = WebSocket(chrome.page_ws_url())
            stack.callback(ws.close)
            compose_sheets(CDP(ws), out, theme_ids, args.pages, args.sheet_format)
            return 0

        srv = server.BoardServer("127.0.0.1", 0, db_path=db_file)
        srv.quiet = True
        stack.callback(srv.server_close)
        t = threading.Thread(target=srv.serve_forever, args=(0.05,),
                             daemon=True)
        t.start()
        stack.callback(t.join, 5)
        stack.callback(srv.shutdown)
        for p in paths:
            check_page(srv, p)

        chrome = Chrome(chrome_bin)
        stack.callback(chrome.close)
        chrome.wait_port()
        ws = WebSocket(chrome.page_ws_url())
        stack.callback(ws.close)
        if args.readme:
            take_readme_shots(CDP(ws), srv.url, out)
            return 0
        if theme_ids:
            if not args.db and not story:  # Insights history to draw
                conn = db.connect(db_file)
                try:
                    seed_history(conn)
                finally:
                    conn.close()
            cdp = CDP(ws)
            take_theme_shots(cdp, srv.url, out, theme_ids, args.pages,
                             args.project or (demo_story().PROJECT if story
                                              else DEMO_PROJECT))
            if not args.no_sheets:
                compose_sheets(cdp, out, theme_ids, args.pages, args.sheet_format)
            return 0
        take_shots(CDP(ws), srv.url, paths, out, args.project)
    return 0


def main(argv=None):
    args = parse_args(argv)
    # Ctrl-C and SIGTERM both unwind through run()'s cleanup. SIGINT is set
    # explicitly because a shell may start background jobs with it ignored.
    old_term = signal.signal(signal.SIGTERM, _on_sigterm)
    old_int = signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        return run(args)
    except ShotError as e:
        print("board_shots: %s" % e, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("board_shots: interrupted", file=sys.stderr)
        return 130
    finally:
        signal.signal(signal.SIGTERM, old_term)
        signal.signal(signal.SIGINT, old_int)


if __name__ == "__main__":
    sys.exit(main())
