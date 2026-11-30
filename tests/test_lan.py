"""`pm serve --lan`: the board on the network behind a passcode login
(docs/lan.md, task serve-lan-with-passcode).

Every test binds 127.0.0.1 on free ports. A "network client" is simulated
by the network listener itself, bound on 127.0.0.1 with
PM_LAN_LOOPBACK_TEST=1 (which turns the loopback rule off, so the gate
applies to these test clients), and by the Host and Origin headers a
device on the network would send. No real network address is bound. The
gate is checked over the server's real route table and every static file,
so a route or file added later is covered without editing this file.
"""
import contextlib
import http.client
import io
import json
import os
import re
import stat
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
from unittest import mock

from pmtool import (board_assets, cli, db, lan_gate, lan_passcode, lan_serve,
                    lan_sessions, plugin_trust, routes, server)
from tests.test_server import _track_handlers

PASSCODE = "correct-horse-battery"
SECRET_PROJECT = "zebraproject"
SECRET_TEXT = "Ship the aardvark migration"
NAMES = ["board.test"]
NO_AGENT = {k: "" for k in plugin_trust.AGENT_ENVS}


def concrete(r):
    """A path that reaches route ``r``: each <name> segment filled in."""
    for fill in ("x", "zz-none"):
        parts = [fill if s.startswith("<") else s for s in r.segments]
        found = routes.match(r.method, parts)
        if found and found[0] is r:
            return "/api/" + "/".join(parts)
    return "/api/" + "/".join("x" if s.startswith("<") else s
                              for s in r.segments)


def static_files():
    out = []
    root = server.STATIC_DIR
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for n in filenames:
            if not n.startswith("."):
                rel = os.path.relpath(os.path.join(dirpath, n), root)
                out.append("/" + rel.replace(os.sep, "/"))
    return sorted(out)


class LanCase(unittest.TestCase):
    """A loopback board plus its network listener, in this process."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = os.path.realpath(self._tmp.name)
        self.dbfile = os.path.join(self.tmp, "pm.db")
        env = dict(NO_AGENT, PM_DB=self.dbfile, PM_HOME=self.tmp,
                   PM_LAN_LOOPBACK_TEST="1")
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        conn = db.connect()
        db.upsert_project(conn, SECRET_PROJECT, goal="the goal")
        db.add_task(conn, SECRET_PROJECT, "aardvark", SECRET_TEXT)
        conn.close()
        lan_passcode.store(PASSCODE, db.now())

        self.srv = server.BoardServer("127.0.0.1", 0)
        self.srv.quiet = True
        self.srv.no_plugins = True
        self._serve(self.srv)
        self.lan = lan_serve.Lan("127.0.0.1", 0, NAMES)
        self.lan.limiter.DELAY_S = 0
        self.lst = lan_serve.attach(self.srv, self.lan, signals=False)
        h = _track_handlers(self.lst)
        self.addCleanup(lambda: h.wait_idle(10))
        self.addCleanup(lan_serve.stop, self.srv)
        self.port = self.lan.port
        self.host = "127.0.0.1:%d" % self.port

    def _serve(self, srv):
        h = _track_handlers(srv)
        t = threading.Thread(target=srv.serve_forever, args=(0.05,),
                             daemon=True)
        t.start()

        def stop():
            srv.shutdown()
            srv.server_close()
            t.join(5)
            h.wait_idle(10)
        self.addCleanup(stop)

    # ------------------------------------------------------------ helpers

    def request(self, method, path, body=None, headers=None, port=None,
                host=None, cookie=None):
        conn = http.client.HTTPConnection("127.0.0.1", port or self.port,
                                          timeout=30)
        self.addCleanup(conn.close)
        conn.putrequest(method, path, skip_host=True,
                        skip_accept_encoding=True)
        hdrs = {"Host": host if host is not None else
                ("127.0.0.1:%d" % (port or self.port))}
        if cookie:
            hdrs["Cookie"] = "%s=%s" % (lan_gate.cookie_name(self.lan),
                                        cookie)
        if body is not None and not isinstance(body, bytes):
            body = json.dumps(body).encode()
            hdrs["Content-Type"] = "application/json"
        if body is not None:
            hdrs["Content-Length"] = str(len(body))
        hdrs.update(headers or {})
        for k, v in hdrs.items():
            if v is not None:
                conn.putheader(k, v)
        conn.endheaders()
        if body is not None:
            conn.send(body)
        resp = conn.getresponse()
        return resp, resp.read()

    def login(self, passcode=PASSCODE, nxt="/", origin=True, **kw):
        form = urllib.parse.urlencode({"passcode": passcode,
                                       "next": nxt}).encode()
        headers = {"Content-Type": "application/x-www-form-urlencoded"}
        if origin:
            headers["Origin"] = "http://" + self.host
        headers.update(kw.pop("headers", {}))
        return self.request("POST", "/login", form, headers=headers, **kw)

    def cookie(self):
        resp, _ = self.login()
        self.assertEqual(resp.status, 303)
        m = re.match(r"%s=([^;]+);" % lan_gate.cookie_name(self.lan),
                     resp.getheader("Set-Cookie"))
        return m.group(1)

    def page_token(self, cookie, port=None):
        _, html = self.request("GET", "/", cookie=cookie, port=port)
        return re.search(rb'name="pm-write-token" content="([^"]+)"',
                         html).group(1).decode()

    def assert_nothing_leaks(self, data):
        for s in (SECRET_PROJECT.encode(), SECRET_TEXT.encode(),
                  self.lst.write_token.encode(),
                  self.srv.write_token.encode(), b"pm-write-token"):
            self.assertNotIn(s, data)

    def assert_login_page(self, resp, data, status=401):
        self.assertEqual(resp.status, status, data[:200])
        self.assertTrue(resp.getheader("Content-Type").startswith(
            "text/html"))
        self.assertIn(b'<form method="post" action="/login">', data)
        self.assert_nothing_leaks(data)


# ---------------------------------------------------------------- gate

class TestNothingBeforeLogin(LanCase):
    """Deny by default: every route kind, from the real tables."""

    def assert_refused(self, method, path):
        resp, data = self.request(method, path,
                                  body={} if method not in ("GET", "HEAD")
                                  else None)
        self.assertEqual(resp.status, 401, (method, path, data[:200]))
        self.assert_nothing_leaks(data)
        if method != "HEAD" and path.startswith("/api"):
            self.assertEqual(json.loads(data), {"error": lan_gate.NEED_LOGIN})

    def test_every_api_route_read_and_write(self):
        table = routes.table()
        self.assertGreater(len(table), 100)
        for r in table:
            path = concrete(r)
            with self.subTest(route=repr(r)):
                self.assert_refused(r.method, path)
                if r.method == "GET":
                    self.assert_refused("HEAD", path)

    def test_the_events_stream(self):
        for q in ("", "?project=%s" % SECRET_PROJECT,
                  "?project=%s&since=0&limit=500" % SECRET_PROJECT):
            self.assert_refused("GET", "/api/events" + q)

    def test_every_page_route_gets_the_login_page_only(self):
        pages = ["/", "/squads", "/settings", "/settings/server",
                 "/settings/network", "/squad/x", "/triage", "/index.html"]
        pages += sorted(board_assets.page_routes())
        self.assertGreater(len(pages), 8)
        for p in pages:
            with self.subTest(page=p):
                resp, data = self.request("GET", p)
                self.assert_login_page(resp, data)

    def test_every_static_file(self):
        files = static_files() + ["/" + board_assets.GENERATED]
        self.assertGreater(len(files), 100)
        for f in files:
            with self.subTest(file=f):
                resp, data = self.request("GET", f)
                self.assert_login_page(resp, data)

    def test_other_methods_and_unknown_paths(self):
        for method, path in (("PUT", "/"), ("POST", "/"), ("DELETE", "/"),
                             ("PATCH", "/api/tasks/x/y"),
                             ("OPTIONS", "/api/projects"),
                             ("GET", "/api"), ("GET", "/api/nope"),
                             ("GET", "/nope.js"), ("POST", "/logout"),
                             ("GET", "/x/../api/projects")):
            with self.subTest(method=method, path=path):
                resp, data = self.request(method, path, body=b"{}"
                                          if method not in ("GET",)
                                          else None)
                self.assertEqual(resp.status, 401 if method != "OPTIONS"
                                 else 401, data[:200])
                self.assert_nothing_leaks(data)

    def test_a_forged_or_stale_cookie(self):
        for c in ("x", "A" * 43, lan_sessions.token_hash("x")):
            resp, data = self.request("GET", "/api/projects", cookie=c)
            self.assertEqual(resp.status, 401)

    def test_login_page_is_self_contained(self):
        resp, data = self.request("GET", "/login")
        self.assert_login_page(resp, data, status=200)
        csp = resp.getheader("Content-Security-Policy")
        self.assertIn("default-src 'none'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertNotIn(b"<script", data)
        self.assertNotIn(b"<link", data)
        self.assertNotIn(b"src=", data)
        self.assertIn(b'type="password"', data)
        self.assertIn(b"not encrypted", data)
        # Under no-referrer a browser sends "Origin: null" with the form's
        # POST, which the Origin check refuses: the login never worked.
        self.assertEqual(resp.getheader("Referrer-Policy"), "same-origin")


class TestLoopbackStaysOpen(LanCase):
    def test_loopback_listener_needs_no_login(self):
        resp, data = self.request("GET", "/api/projects", port=self.srv.port)
        self.assertEqual(resp.status, 200)
        self.assertIn(SECRET_PROJECT.encode(), data)
        resp, data = self.request("GET", "/", port=self.srv.port)
        self.assertIn(b"pm-write-token", data)

    def test_the_peer_address_decides_not_a_header(self):
        # The loopback rule on (as for a real network address): this
        # client's socket peer is loopback, so it passes; headers that
        # claim otherwise change nothing, and with the rule off they don't
        # get anyone in either.
        self.lan.trust_loopback = True
        resp, _ = self.request("GET", "/api/projects")
        self.assertEqual(resp.status, 200)
        self.lan.trust_loopback = False
        for h in ({"X-Forwarded-For": "127.0.0.1"},
                  {"X-Real-IP": "127.0.0.1"}, {"Forwarded": "for=127.0.0.1"}):
            resp, _ = self.request("GET", "/api/projects", headers=h)
            self.assertEqual(resp.status, 401, h)

    def test_tokens_differ_per_listener(self):
        self.assertNotEqual(self.lst.write_token, self.srv.write_token)


class TestHostAndOrigin(LanCase):
    def test_hosts(self):
        for host, want in ((self.host, 401), ("board.test:%d" % self.port, 401),
                           ("BOARD.test:%d" % self.port, 401),
                           ("localhost:%d" % self.port, 400),
                           ("127.0.0.1:%d" % self.srv.port, 400),
                           ("evil.example:%d" % self.port, 400),
                           ("board.test.evil.example:%d" % self.port, 400),
                           ("board.test", 400), ("", 400)):
            with self.subTest(host=host):
                resp, _ = self.request("GET", "/api/projects", host=host)
                self.assertEqual(resp.status, want)
        # The loopback listener's list did not grow.
        resp, _ = self.request("GET", "/api/projects", port=self.srv.port,
                               host="board.test:%d" % self.srv.port)
        self.assertEqual(resp.status, 400)

    def test_login_from_another_site_is_refused(self):
        for origin in ("http://evil.example", "null",
                       "http://127.0.0.1:%d" % self.srv.port):
            with self.subTest(origin=origin):
                resp, data = self.login(origin=False,
                                        headers={"Origin": origin})
                self.assertEqual(resp.status, 403, data)
                self.assertIsNone(resp.getheader("Set-Cookie"))

    def test_logged_in_write_from_another_site_is_refused(self):
        c = self.cookie()
        tok = self.page_token(c)
        resp, data = self.request(
            "PUT", "/api/prefs", {"scope": "global", "key": "board.x",
                                  "value": 1}, cookie=c,
            headers={"Origin": "http://evil.example",
                     server.TOKEN_HEADER: tok})
        self.assertEqual(resp.status, 403, data)


# ---------------------------------------------------------------- login

class TestLogin(LanCase):
    def test_right_passcode_gets_a_strict_cookie(self):
        resp, _ = self.login(nxt="/settings/network")
        self.assertEqual(resp.status, 303)
        self.assertEqual(resp.getheader("Location"), "/settings/network")
        sc = resp.getheader("Set-Cookie")
        name = lan_gate.cookie_name(self.lan)
        m = re.match(r"%s=([A-Za-z0-9_-]+); Path=/; Max-Age=(\d+); HttpOnly; "
                     r"SameSite=Strict$" % name, sc)
        self.assertIsNotNone(m, sc)
        self.assertGreaterEqual(len(m.group(1)), 43)  # 256 bits
        self.assertEqual(int(m.group(2)), lan_sessions.SESSION_S)
        self.assertNotIn("Secure", sc)  # plain HTTP: it would never be sent

    def test_after_login_the_board_works_and_writes_need_the_token(self):
        c = self.cookie()
        resp, data = self.request("GET", "/api/projects", cookie=c)
        self.assertEqual(resp.status, 200)
        self.assertIn(SECRET_PROJECT.encode(), data)
        tok = self.page_token(c)
        self.assertEqual(tok, self.lst.write_token)
        body = {"scope": "global", "key": "board.x", "value": 1}
        resp, data = self.request("PUT", "/api/prefs", body, cookie=c)
        self.assertEqual(resp.status, 403)
        self.assertEqual(json.loads(data)["error"], server.TOKEN_REFUSED)
        resp, data = self.request("PUT", "/api/prefs", body, cookie=c,
                                  headers={server.TOKEN_HEADER:
                                           self.srv.write_token})
        self.assertEqual(resp.status, 403)  # the loopback page's token
        resp, data = self.request("PUT", "/api/prefs", body, cookie=c,
                                  headers={server.TOKEN_HEADER: tok,
                                           "Origin": "http://" + self.host})
        self.assertEqual(resp.status, 200, data)

    def test_large_pages_arrive_whole(self):
        # The forwarder's first version cut pages short; read every big file
        # on one kept-alive connection, twice, and compare.
        c = self.cookie()
        big = sorted((f for f in static_files() if f != "/index.html"),
                     key=lambda f: -os.path.getsize(
            os.path.join(server.STATIC_DIR, *f.split("/")[1:])))[:5]
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        self.addCleanup(conn.close)
        cookie = "%s=%s" % (lan_gate.cookie_name(self.lan), c)
        for _ in range(2):
            for f in ["/", "/" + board_assets.GENERATED] + big:
                conn.request("GET", f, headers={"Host": self.host,
                                                "Cookie": cookie})
                resp = conn.getresponse()
                data = resp.read()
                self.assertEqual(resp.status, 200, f)
                self.assertEqual(len(data), int(resp.getheader(
                    "Content-Length")), f)
                if f in big:
                    with open(os.path.join(server.STATIC_DIR,
                                           *f.split("/")[1:]), "rb") as fh:
                        self.assertEqual(data, fh.read(), f)
        self.assertGreater(os.path.getsize(os.path.join(
            server.STATIC_DIR, *big[0].split("/")[1:])), 20000)

    def test_wrong_passcode(self):
        resp, data = self.login("not-the-passcode")
        self.assert_login_page(resp, data, status=401)
        self.assertIn(b"That passcode is not right.", data)
        self.assertIsNone(resp.getheader("Set-Cookie"))
        self.assertNotIn(b"not-the-passcode", data)

    def test_a_wrong_try_is_answered_slowly(self):
        self.lan.limiter.DELAY_S = 0.6
        t0 = time.monotonic()
        resp, _ = self.login("not-the-passcode")
        self.assertEqual(resp.status, 401)
        self.assertGreaterEqual(time.monotonic() - t0, 0.6)

    def test_redirect_stays_on_this_site(self):
        for nxt, want in (("//evil.example/", "/"), ("http://evil.example", "/"),
                          ("/\\evil.example", "/"), ("/login", "/"),
                          ("/squads?x=1", "/squads?x=1"), ("", "/")):
            with self.subTest(nxt=nxt):
                resp, _ = self.login(nxt=nxt)
                self.assertEqual(resp.getheader("Location"), want)

    def test_passcode_only_in_a_post_body(self):
        resp, data = self.request("GET", "/login?passcode=" + PASSCODE)
        self.assertEqual(resp.status, 200)
        self.assertIsNone(resp.getheader("Set-Cookie"))
        resp, data = self.request(
            "POST", "/login", json.dumps({"passcode": PASSCODE}).encode(),
            headers={"Content-Type": "application/json"})
        self.assertEqual(resp.status, 415)

    def test_no_passcode_stored_refuses_every_login(self):
        c = self.cookie()
        lan_passcode.clear()
        resp, data = self.login()
        self.assertEqual(resp.status, 503)
        self.assertIn(b"pm lan passcode", data)
        resp, _ = self.request("GET", "/api/projects", cookie=c)
        self.assertEqual(resp.status, 401)

    def test_never_logged(self):
        err = io.StringIO()
        self.srv.quiet = False
        with contextlib.redirect_stderr(err), mock.patch.object(
                sys, "stderr", err):
            c = self.cookie()
            self.login("wrong-" + PASSCODE)
            self.request("GET", "/api/projects", cookie=c)
        log = err.getvalue()
        self.assertIn("POST /login", log)
        self.assertNotIn(PASSCODE, log)
        self.assertNotIn(c, log)


class TestLimits(LanCase):
    def test_an_address_is_locked_out_after_five_wrong_tries(self):
        for _ in range(lan_sessions.Limiter.PER_ADDR):
            self.assertEqual(self.login("nope-nope-nope")[0].status, 401)
        resp, data = self.login()
        self.assertEqual(resp.status, 429)
        self.assertIn(b"Too many wrong tries", data)
        self.assertIsNone(resp.getheader("Set-Cookie"))
        self.assertGreater(int(resp.getheader("Retry-After")), 60)
        # The board on this computer is not affected.
        resp, _ = self.request("GET", "/api/projects", port=self.srv.port)
        self.assertEqual(resp.status, 200)

    def test_global_limit_and_success_clears_an_address(self):
        lim = lan_sessions.Limiter()
        for i in range(lim.PER_ADDR - 1):
            lim.failed("10.0.0.1", now=100.0)
        lim.succeeded("10.0.0.1")
        lim.failed("10.0.0.1", now=100.0)
        self.assertEqual(lim.blocked("10.0.0.1", now=100.0), 0)
        for i in range(lim.GLOBAL):
            lim.failed("10.0.1.%d" % i, now=200.0)
        self.assertGreater(lim.blocked("10.9.9.9", now=200.0), 0)
        self.assertEqual(lim.blocked("10.9.9.9", now=200.0 + lim.LOCK_S), 0)

    def test_at_most_two_checks_at_once(self):
        for _ in range(lan_sessions.Limiter.CHECKS):
            self.lan.limiter.checks.acquire()
        try:
            resp, data = self.login()
            self.assertEqual(resp.status, 429)
        finally:
            for _ in range(lan_sessions.Limiter.CHECKS):
                self.lan.limiter.checks.release()
        self.assertEqual(self.login()[0].status, 303)


# ---------------------------------------------------------------- sessions

class TestSessions(LanCase):
    def test_logout_this_device(self):
        c = self.cookie()
        tok = self.page_token(c)
        resp, _ = self.request("POST", "/logout", cookie=c)
        self.assertEqual(resp.status, 403)  # no page token
        resp, data = self.request("POST", "/logout", cookie=c,
                                  headers={server.TOKEN_HEADER: tok})
        self.assertEqual(resp.status, 200, data)
        self.assertIn("Max-Age=0", resp.getheader("Set-Cookie"))
        self.assertEqual(self.request("GET", "/api/projects",
                                      cookie=c)[0].status, 401)

    def test_logout_all_and_a_new_passcode_end_sessions(self):
        a, b = self.cookie(), self.cookie()
        tok = self.page_token(a)
        resp, data = self.request("POST", "/api/lan/logout-all", {},
                                  cookie=a, headers={server.TOKEN_HEADER: tok})
        self.assertEqual(json.loads(data), {"ended": 2})
        for c in (a, b):
            self.assertEqual(self.request("GET", "/api/lan",
                                          cookie=c)[0].status, 401)
        c = self.cookie()
        lan_passcode.store("another-passcode", db.now())
        self.assertEqual(self.request("GET", "/api/lan", cookie=c)[0].status,
                         401)

    def test_expired_session(self):
        c = self.cookie()
        p = lan_sessions.path()
        with open(p) as f:
            data = json.load(f)
        for v in data.values():
            v["expires"] = int(time.time()) - 1
        with open(p, "w") as f:
            json.dump(data, f)
        self.assertEqual(self.request("GET", "/api/lan", cookie=c)[0].status,
                         401)

    def test_files_hold_hashes_only_and_are_private(self):
        c = self.cookie()
        for p in (lan_passcode.path(), lan_sessions.path()):
            with self.subTest(file=p):
                self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)
                with open(p) as f:
                    text = f.read()
                self.assertNotIn(PASSCODE, text)
                self.assertNotIn(c, text)
        with open(lan_sessions.path()) as f:
            self.assertIn(lan_sessions.token_hash(c), json.load(f))
        with open(self.dbfile, "rb") as f:
            self.assertNotIn(PASSCODE.encode(), f.read())

    def test_state_route(self):
        c = self.cookie()
        resp, data = self.request("GET", "/api/lan", cookie=c)
        s = json.loads(data)
        self.assertEqual(s["lan"]["url"], "http://%s/" % self.host)
        self.assertEqual(s["lan"]["names"], NAMES)
        self.assertEqual(s["lan"]["sessions"], 1)
        self.assertTrue(s["this_device"]["network"])
        self.assertIsInstance(s["this_device"]["session_expires"], int)
        resp, data = self.request("GET", "/api/lan", port=self.srv.port)
        s = json.loads(data)
        self.assertFalse(s["this_device"]["network"])
        self.assertTrue(s["passcode_set"])

    def test_stop_closes_the_network_listener_only(self):
        resp, data = self.request("POST", "/api/lan/stop", {},
                                  port=self.srv.port,
                                  headers={server.TOKEN_HEADER:
                                           self.srv.write_token})
        self.assertEqual(json.loads(data)["stopped"], True)
        deadline = time.monotonic() + 10
        while getattr(self.srv, "lan_listener", None) is not None:
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.05)
        with self.assertRaises(OSError):
            self.request("GET", "/login")
        resp, data = self.request("GET", "/api/lan", port=self.srv.port)
        self.assertIsNone(json.loads(data)["lan"])


# ---------------------------------------------------------------- passcode

class TestPasscode(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = self._tmp.name

    def test_hash_and_verify(self):
        rec = lan_passcode.store(PASSCODE, "now", self.home)
        self.assertEqual(rec["kdf"], "scrypt")
        self.assertEqual(len(bytes.fromhex(rec["salt"])), 16)
        loaded = lan_passcode.load(self.home)
        self.assertTrue(lan_passcode.verify(PASSCODE, loaded))
        for wrong in ("", PASSCODE + " ", PASSCODE[:-1], "x" * 5000):
            self.assertFalse(lan_passcode.verify(wrong, loaded), wrong[:20])
        again = lan_passcode.make_record(PASSCODE, "now")
        self.assertNotEqual(again["hash"], rec["hash"])  # salted

    def test_rules_and_generate(self):
        self.assertIsNotNone(lan_passcode.check_text("short"))
        self.assertIsNotNone(lan_passcode.check_text(" padded-passcode"))
        g = lan_passcode.generate()
        self.assertRegex(g, r"^([a-z2-9]{4}-){3}[a-z2-9]{4}$")
        self.assertNotEqual(g, lan_passcode.generate())
        self.assertIsNone(lan_passcode.check_text(g))

    def test_unreadable_file_is_no_passcode(self):
        with open(lan_passcode.path(self.home), "w") as f:
            f.write("{not json")
        self.assertIsNone(lan_passcode.load(self.home))
        self.assertFalse(lan_passcode.verify(PASSCODE, None))


class TestAddresses(unittest.TestCase):
    def test_check_address(self):
        with mock.patch.dict(os.environ, {lan_serve.TEST_ENV: ""}):
            for ok in ("192.168.1.20", "10.0.0.5", "172.16.3.4",
                       "100.101.102.103", "fd12:3456::1"):
                self.assertEqual(lan_serve.check_address(ok), ok)
            for bad in ("0.0.0.0", "::", "127.0.0.1", "::1", "8.8.8.8",
                        "224.0.0.1", "fe80::1", "*", "mymac.local", ""):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    lan_serve.check_address(bad)

    def test_check_name(self):
        self.assertEqual(lan_serve.check_name("MyMac.Local."), "mymac.local")
        for bad in ("*.local", "*", "a b", "evil.com:80", "", "-x.local"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                lan_serve.check_name(bad)


# ---------------------------------------------------------------- CLI

class CLICase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = os.path.realpath(self._tmp.name)
        p = mock.patch.dict(os.environ, dict(
            NO_AGENT, PM_DB=os.path.join(self.tmp, "pm.db"),
            PM_HOME=self.tmp))
        p.start()
        self.addCleanup(p.stop)

    def pm(self, *argv, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(sys, "stdin", io.StringIO(stdin)):
            rc = cli.main(list(argv))
        return rc, out.getvalue(), err.getvalue()


class TestLanCLI(CLICase):
    def test_passcode_from_stdin(self):
        rc, out, err = self.pm("lan", "passcode", "--stdin",
                               stdin=PASSCODE + "\n")
        self.assertEqual(rc, 0, err)
        self.assertNotIn(PASSCODE, out + err)
        self.assertTrue(lan_passcode.verify(PASSCODE, lan_passcode.load()))
        rc, out, _ = self.pm("--json", "lan", "status")
        s = json.loads(out)
        self.assertTrue(s["passcode_set"])
        self.assertEqual(s["sessions"], [])

    def test_never_on_the_command_line(self):
        rc, out, err = self.pm("lan", "passcode", PASSCODE)
        self.assertEqual(rc, 2)
        self.assertIsNone(lan_passcode.load())

    def test_no_terminal_and_no_stdin_flag(self):
        rc, out, err = self.pm("lan", "passcode", stdin=PASSCODE + "\n")
        self.assertEqual(rc, 2)
        self.assertIn("--stdin", err)

    def test_too_short(self):
        rc, out, err = self.pm("lan", "passcode", "--stdin", stdin="short\n")
        self.assertEqual(rc, 2)
        self.assertIsNone(lan_passcode.load())

    def test_generate_prints_it_once(self):
        rc, out, err = self.pm("lan", "passcode", "--generate")
        self.assertEqual(rc, 0, err)
        code = re.search(r"Passcode: (\S+)", out).group(1)
        self.assertTrue(lan_passcode.verify(code, lan_passcode.load()))
        with open(lan_passcode.path()) as f:
            self.assertNotIn(code, f.read())
        rc, out, err = self.pm("lan", "status")
        self.assertNotIn(code, out)

    def test_agents_cannot_set_or_clear_it(self):
        for marker in plugin_trust.AGENT_ENVS:
            with self.subTest(marker=marker), \
                    mock.patch.dict(os.environ, {marker: "1"}):
                rc, out, err = self.pm("lan", "passcode", "--stdin",
                                       stdin=PASSCODE + "\n")
                self.assertEqual(rc, 2)
                self.assertIn("only you can", err)
                self.assertIsNone(lan_passcode.load())
                rc, out, err = self.pm("lan", "passcode", "--generate")
                self.assertEqual(rc, 2)
        lan_passcode.store(PASSCODE, db.now())
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1"}):
            self.assertEqual(self.pm("lan", "clear")[0], 2)
            self.assertIsNotNone(lan_passcode.load())
            # Closing is anyone's.
            self.assertEqual(self.pm("lan", "logout-all")[0], 0)
            self.assertEqual(self.pm("lan", "off")[0], 0)

    def test_clear(self):
        lan_passcode.store(PASSCODE, db.now())
        rc, out, err = self.pm("lan", "clear")
        self.assertEqual(rc, 0, err)
        self.assertIsNone(lan_passcode.load())


class TestServeRefusals(CLICase):
    def test_no_passcode_no_network(self):
        rc, out, err = self.pm("serve", "--lan", "192.168.1.20", "--port", "0")
        self.assertEqual(rc, 2)
        self.assertIn("set a passcode first", err)
        rc, out, err = self.pm("serve", "--ensure", "--lan", "--port", "0")
        self.assertEqual(rc, 2)
        self.assertIn("set a passcode first", err)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "serve.json")))

    def test_agents_cannot_open_it(self):
        lan_passcode.store(PASSCODE, db.now())
        for marker in plugin_trust.AGENT_ENVS:
            for argv in (("serve", "--lan", "192.168.1.20", "--port", "0"),
                         ("serve", "--ensure", "--lan", "--port", "0")):
                with self.subTest(marker=marker, argv=argv), \
                        mock.patch.dict(os.environ, {marker: "1"}):
                    rc, out, err = self.pm(*argv)
                    self.assertEqual(rc, 2)
                    self.assertIn("only you can open the board", err)

    def test_bad_addresses(self):
        lan_passcode.store(PASSCODE, db.now())
        for addr in ("0.0.0.0", "::", "8.8.8.8", "127.0.0.1"):
            with self.subTest(addr=addr):
                rc, out, err = self.pm("serve", "--lan", addr, "--port", "0")
                self.assertEqual(rc, 2)
        rc, out, err = self.pm("serve", "--lan", "192.168.1.20",
                               "--lan-name", "*.local", "--port", "0")
        self.assertEqual(rc, 2)
        self.assertIn("no wildcards", err)

    def test_default_is_loopback_only(self):
        args = cli.build_parser(["serve"]).parse_args(["serve"])
        self.assertIsNone(args.lan)
        srv = server.BoardServer("127.0.0.1", 0)
        self.addCleanup(srv.server_close)
        self.assertIsNone(srv.lan)
        self.assertEqual(srv.server_address[0], "127.0.0.1")
        with self.assertRaises(ValueError):
            server.BoardServer("192.168.1.20", 0)
        with self.assertRaises(ValueError):
            server.BoardServer("0.0.0.0", 0)


# ---------------------------------------------------------------- Chrome

@unittest.skipUnless(os.environ.get("PM_BROWSER_TESTS") == "1",
                     "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestPhoneInChrome(LanCase):
    """At 390 px, light and dark: the login page, a wrong passcode, real
    key events to log in, the board, Settings > Network and Log out this
    device; no horizontal overflow anywhere."""

    def setUp(self):
        super().setUp()
        from tests.test_board_leftovers_3 import load_shots
        shots = load_shots()
        if not shots.find_chrome():
            self.skipTest("Chrome not found")
        self.chrome = shots.Chrome(shots.find_chrome())
        self.addCleanup(self.chrome.close)
        self.chrome.wait_port()
        self.cdp = shots.CDP(shots.WebSocket(self.chrome.page_ws_url()))
        for m in ("Page.enable", "Runtime.enable", "Network.enable"):
            self.cdp.call(m)
        self.cdp.call("Emulation.setDeviceMetricsOverride", width=390,
                      height=844, deviceScaleFactor=1, mobile=True)
        self.cdp.call("Emulation.setTouchEmulationEnabled", enabled=True)

    def wait(self, expr, timeout=30):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                if self.cdp.evaluate(expr):
                    return
            except Exception:
                pass
            time.sleep(0.15)
        self.fail("timed out waiting for " + expr)

    def enter(self, text):
        self.cdp.evaluate("document.querySelector('#passcode').focus()")
        self.cdp.call("Input.insertText", text=text)
        for t in ("keyDown", "keyUp"):
            self.cdp.call("Input.dispatchKeyEvent", type=t, key="Enter",
                          code="Enter", windowsVirtualKeyCode=13,
                          **({"text": "\r"} if t == "keyDown" else {}))

    def no_overflow(self, what):
        self.assertLessEqual(self.cdp.evaluate(
            "document.documentElement.scrollWidth - "
            "document.documentElement.clientWidth"), 0, what)

    def test_login_board_and_logout_at_phone_width(self):
        base = "http://" + self.host
        for theme in ("light", "dark"):
            with self.subTest(theme=theme):
                self.cdp.call("Network.clearBrowserCookies")
                self.cdp.call("Emulation.setEmulatedMedia", features=[
                    {"name": "prefers-color-scheme", "value": theme}])
                self.cdp.call("Page.navigate", url=base + "/settings")
                self.wait("!!document.querySelector('#passcode')")
                self.no_overflow("login page")
                self.assertEqual(self.cdp.evaluate(
                    "document.activeElement.id"), "passcode")
                self.enter("not-the-passcode")
                self.wait("!!document.querySelector('.error')")
                self.no_overflow("wrong passcode")
                self.enter(PASSCODE)
                self.wait("location.pathname === '/settings' && "
                          "!!document.querySelector('meta[name=pm-write-token]')")
                self.cdp.call("Page.navigate", url=base + "/")
                self.wait("document.body.innerText.indexOf(%s) >= 0"
                          % json.dumps(SECRET_TEXT))
                self.no_overflow("board")
                self.cdp.call("Page.navigate", url=base + "/settings/network")
                self.wait("document.body.innerText.indexOf("
                          "'Log out this device') >= 0")
                self.no_overflow("settings")
                self.cdp.evaluate(
                    "[...document.querySelectorAll('button')].find(b => "
                    "b.textContent === 'Log out this device').focus()")
                for t in ("keyDown", "keyUp"):
                    self.cdp.call("Input.dispatchKeyEvent", type=t,
                                  key="Enter", code="Enter",
                                  windowsVirtualKeyCode=13,
                                  **({"text": "\r"} if t == "keyDown"
                                     else {}))
                self.wait("location.pathname === '/login' && "
                          "!!document.querySelector('#passcode')")


if __name__ == "__main__":
    unittest.main()
