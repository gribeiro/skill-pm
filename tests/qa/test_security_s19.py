"""QA Sprint 19, qa-s19-security: security WITHOUT masking.

Masking is frozen by the user (2026-11-30): nothing here tests, plants or
re-tests masking. What shipped on 2026-11-30 and had only its own tests:

A. The network login gate (``pm lan passcode``, ``pm serve --lan``;
   docs/lan.md), against a real foreground ``pm serve --lan 127.0.0.1``
   process with ``PM_LAN_LOOPBACK_TEST=1`` (the product tests' way: the
   network listener binds loopback, the loopback rule is off, the gate is
   met), on random free ports: every route kind without the passcode,
   Host, forged cookies, login, redirects, wrong-passcode limits, logout,
   a restart, what stays on this computer.
B. Every command that refuses agent callers, as each agent marker and as
   the user.
C. ``pm update`` (now PM-only) and the daily automatic update on temp
   installs whose origin is a local bare repository
   (``s19_home_lib.UpdateWorld``): as the user, as agents, refusals, the
   backup, the switch off meaning no git at all.
D. The board's squad start, stop and resume routes: the token, double
   clicks, the network listener; the lead is the scripted fake behind
   ``PM_CLAUDE_BIN``.

Evidence lines are printed as ``EVIDENCE|item|text``; docs/qa/sprint-19/
security.md holds the table. Helpers: scripts/qa/s19_security_lib.py.
"""

import glob
import json
import os
import sys
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
QA = os.path.join(ROOT, "scripts", "qa")
for _p in (ROOT, QA):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import s19_home_lib as home_lib  # noqa: E402
import s19_security_lib as lib  # noqa: E402

SECRET = "QA-S19-SECRET-TITLE-zebra"


def note(item, text):
    sys.stdout.write("EVIDENCE|%s|%s\n" % (item, text))
    sys.stdout.flush()


def concrete(r):
    from pmtool import routes
    for fill in ("x", "zz-none"):
        parts = [fill if s.startswith("<") else s for s in r.segments]
        found = routes.match(r.method, parts)
        if found and found[0] is r:
            return "/api/" + "/".join(parts)
    return "/api/" + "/".join("x" if s.startswith("<") else s
                              for s in r.segments)


def static_files():
    from pmtool import server
    out = []
    for d, dirs, files in os.walk(server.STATIC_DIR):
        dirs[:] = [x for x in dirs if not x.startswith(".")]
        for n in files:
            if not n.startswith("."):
                rel = os.path.relpath(os.path.join(d, n), server.STATIC_DIR)
                out.append("/" + rel.replace(os.sep, "/"))
    return sorted(out)


def leaks(resp):
    t = resp.text
    return SECRET in t or "QA goal api" in t or "pm-write-token" in t


# ============================================================ A. the gate

class LanCase(unittest.TestCase):
    def setUp(self):
        self.w = lib.LanWorld()
        self.addCleanup(self.w.cleanup)
        self.w.setup()
        self.w.user("-p", "demo", "task", "add", "sec1", SECRET)
        self.w.set_passcode()
        self.w.start_board()


class LanGateWithoutPasscode(LanCase):
    """A client without the passcode reaches the login page or a 401,
    for every route kind, and never any data."""

    def assert_shut(self, r, what, page_ok=True):
        self.assertFalse(leaks(r), "%s leaked: %r" % (what, r))
        if r.status == 401 and r.is_login_page() and page_ok:
            return "page"
        self.assertEqual(r.status, 401, "%s: %r" % (what, r))
        self.assertIn("log in first", r.text, what)
        return "401"

    def test_every_api_route_read_and_write(self):
        from pmtool import routes
        w = self.w
        n = 0
        for r in routes.table():
            path = concrete(r)
            body = None if r.method in ("GET", "HEAD") else "{}"
            for headers in ({}, {"X-PM-Token": "x", "Content-Type":
                                 "application/json"}):
                resp = w.lan(r.method, path, body, headers=headers,
                             origin=True)
                self.assertEqual(self.assert_shut(resp, "%s %s" % (
                    r.method, path), page_ok=False), "401")
                n += 1
        # the events poll (long poll), query forms
        for q in ("", "?since=0", "?project=demo&wait=1"):
            resp = w.lan("GET", "/api/events" + q)
            self.assert_shut(resp, "events" + q, page_ok=False)
        note("A1", "%d API requests (%d routes x with/without a forged "
             "token) + /api/events polls: all 401 'log in first', no data"
             % (n, len(routes.table())))

    def test_pages_static_files_and_websocket_upgrade(self):
        w = self.w
        pages = ["/", "/index.html", "/?project=demo", "/squads",
                 "/settings", "/task/sec1", "/modules.js", "/x/kb/page",
                 "/plugins/kb/static/x.js", "/favicon.ico"]
        files = static_files()
        kinds = {}
        for p in pages + files:
            for m in ("GET", "HEAD"):
                r = w.lan(m, p)
                if m == "GET":
                    kinds[self.assert_shut(r, p)] = kinds.get(
                        self.assert_shut(r, p), 0) + 1
                else:
                    self.assertEqual(r.status, 401, p)
                    self.assertEqual(r.body, b"", "HEAD %s had a body" % p)
        ws = w.lan("GET", "/api/events", headers={
            "Upgrade": "websocket", "Connection": "Upgrade",
            "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ==",
            "Sec-WebSocket-Version": "13"})
        self.assert_shut(ws, "websocket upgrade", page_ok=False)
        ws2 = w.lan("GET", "/", headers={"Upgrade": "websocket",
                                         "Connection": "Upgrade"})
        self.assert_shut(ws2, "websocket upgrade on /")
        note("A1", "%d page paths + %d static files, GET and HEAD: login "
             "page (401) only, HEAD empty; websocket upgrade headers on "
             "/api/events -> 401, on / -> login page; kinds %s"
             % (len(pages), len(files), kinds))

    def test_methods_and_path_tricks(self):
        w = self.w
        tricks = ["/API/projects", "//api/projects", "/api/../api/projects",
                  "/%61pi/projects", "/api%2Fprojects", "/api/projects;x",
                  "/api/projects?", "/api/projects#x", "/login/../api/projects",
                  "/login/x", "/logout/../api/projects", "/./api/projects",
                  "http://127.0.0.1:%d/api/projects" % w.lport,
                  "/api/projects/../../static/app.js", "/static/../pmtool.db",
                  "/api/tasks?project=demo", "/api/task/demo/sec1"]
        seen = []
        for p in tricks:
            for m in ("GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"):
                r = w.lan(m, p, None if m in ("GET", "OPTIONS") else "{}",
                          headers={"Content-Type": "application/json"})
                self.assertFalse(leaks(r), "%s %s leaked %r" % (m, p, r))
                self.assertIn(r.status, (400, 401, 404, 405, 501),
                              "%s %s: %r" % (m, p, r))
                self.assertNotEqual(r.status // 100, 2, (m, p, r))
                seen.append(r.status)
        note("A1", "%d path tricks x 6 methods (case, //, .., %%61, %%2F, "
             "absolute-form, ;params): statuses %s, none 2xx, no data"
             % (len(tricks), sorted(set(seen))))

    def test_host_header_and_forged_cookies(self):
        w = self.w
        for host in ("evil.example", "127.0.0.1", "localhost:%d" % w.lport,
                     "127.0.0.1:%d" % w.port, "127.0.0.1:%d.evil" % w.lport):
            r = w.lan("GET", "/login", host=host)
            self.assertNotIn(r.status, (200,), (host, r))
            self.assertFalse(r.is_login_page() and r.status == 200, host)
        _, cookie = w.login()
        self.assertTrue(cookie)
        # the stored hash, the loopback port's name, padded, two cookies
        with open(os.path.join(w.home, "lan-sessions.json")) as f:
            stored = json.load(f)
        hashes = [k for k in json.dumps(stored).split('"')
                  if len(k) == 64 and all(c in "0123456789abcdef" for c in k)]
        forged = ["x", "", cookie[:-1], cookie + "A", cookie.upper()] + \
            hashes[:2]
        for c in forged:
            r = w.lan("GET", "/api/projects", cookie=c)
            self.assertEqual(r.status, 401, (c[:10], r))
        r = w.lan("GET", "/api/projects", headers={
            "Cookie": "pm_lan_%d=%s" % (w.port, cookie)})
        self.assertEqual(r.status, 401, "cookie under the loopback name")
        r = w.lan("GET", "/api/projects", headers={
            "X-Forwarded-For": "127.0.0.1", "X-Real-IP": "127.0.0.1",
            "Forwarded": "for=127.0.0.1"})
        self.assertEqual(r.status, 401)
        ok = w.lan("GET", "/api/projects", cookie=cookie)
        self.assertEqual(ok.status, 200, ok)
        mode = oct(os.stat(os.path.join(w.home, "lan-sessions.json"))
                   .st_mode & 0o777)
        pmode = oct(os.stat(os.path.join(w.home, "lan-passcode.json"))
                    .st_mode & 0o777)
        with open(os.path.join(w.home, "lan-passcode.json")) as f:
            self.assertNotIn(lib.PASSCODE, f.read())
        self.assertNotIn(cookie, json.dumps(stored))
        note("A1", "5 wrong Host headers refused; forged cookies (empty, "
             "cut, extended, upper, the stored sha256 hashes) and the real "
             "cookie under the loopback port's name -> 401; X-Forwarded-For "
             "127.0.0.1 -> 401; files %s/%s, hold no passcode or cookie"
             % (mode, pmode))


class LanLoginLimitsLogoutRestart(LanCase):
    def test_login_flow_limits_logout_and_restart(self):
        w = self.w
        # wrong passcode: slow, 401 login page with the error
        t = time.monotonic()
        r, c = w.login("wrong-passcode-1")
        slow = time.monotonic() - t
        self.assertEqual(r.status, 401)
        self.assertIsNone(c)
        self.assertIn("That passcode is not right", r.text)
        self.assertGreaterEqual(slow, 0.9)
        # passcode in the query string only: refused
        r = w.lan("POST", "/login?passcode=" + lib.PASSCODE, "",
                  headers={"Content-Type":
                           "application/x-www-form-urlencoded"}, origin=True)
        self.assertNotEqual(r.status, 303, r)
        query_status = r.status
        # login from another site
        r = w.lan("POST", "/login", "passcode=" + lib.PASSCODE, headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Origin": "http://evil.example"})
        self.assertEqual(r.status, 403, r)
        # the right one
        r, cookie = w.login(nxt="//evil.example/x")
        self.assertEqual(r.status, 303, r)
        self.assertEqual(r.header("Location"), "/")
        sc = r.header("Set-Cookie")
        for attr in ("HttpOnly", "SameSite=Strict", "Path=/",
                     "Max-Age=2592000"):
            self.assertIn(attr, sc)
        for nxt in ("http://evil.example/", "/\\evil.example", "/login",
                    "javascript:alert(1)"):
            r2, c2 = w.login(nxt=nxt)
            self.assertEqual(r2.header("Location"), "/", nxt)
        note("A2", "wrong passcode answered after %.2f s with 401 + error; "
             "passcode in the query string not accepted (%d); login POST "
             "with a foreign Origin 403; right passcode 303 with %s; next "
             "//evil, http://evil, /\\evil, /login, javascript: -> '/'"
             % (slow, query_status, sc.split(";", 1)[1]))
        self.assertEqual(w.lan("GET", "/api/projects", cookie=cookie).status,
                         200)
        token = w.lan_token(cookie)
        self.assertTrue(token)
        self.assertNotEqual(token, w.page_token())
        # writes need the token and the Origin
        body = {"scope": "global", "key": "board.qa", "value": 1}
        self.assertEqual(w.lan_write("PUT", "/api/prefs", body, cookie,
                                     None).status, 403)
        self.assertEqual(w.lan_write("PUT", "/api/prefs", body, cookie,
                                     w.page_token()).status, 403)
        r = w.lan("PUT", "/api/prefs", body, cookie=cookie,
                  headers={"X-PM-Token": token, "Origin":
                           "http://evil.example"})
        self.assertEqual(r.status, 403)
        self.assertEqual(w.lan_write("PUT", "/api/prefs", body, cookie,
                                     token).status, 200)
        # what stays on this computer, even logged in with the token
        stays = [("PUT", "/api/plugins/kb", {"enabled": False}),
                 ("POST", "/api/auto-update/check", {}),
                 ("PUT", "/api/models/anthropic/key", {"key": "x" * 20}),
                 ("DELETE", "/api/models/anthropic/key", None),
                 ("PUT", "/api/projects/demo/hosts", {"preferred": None}),
                 ("PUT", "/api/projects/demo/qa", {"enabled": True}),
                 ("POST", "/api/x/kb/anything", {})]
        got = []
        for m, p, b in stays:
            r = w.lan_write(m, p, b, cookie, token)
            got.append(r.status)
            self.assertEqual(r.status, 403, (m, p, r))
        note("A2", "logged in: reads 200; PUT /api/prefs without token "
             "403, with the loopback page's token 403, foreign Origin 403, "
             "with the network token 200; %d loopback-only writes -> %s"
             % (len(stays), got))
        # logout
        self.assertEqual(w.lan("GET", "/logout", cookie=cookie).status, 405)
        self.assertEqual(w.lan_write("POST", "/logout", {}, cookie,
                                     None).status, 403)
        self.assertEqual(w.lan("GET", "/api/projects", cookie=cookie).status,
                         200, "a logout without the token ended the session")
        self.assertEqual(w.lan_write("POST", "/logout", {}, cookie,
                                     token).status, 200)
        self.assertEqual(w.lan("GET", "/api/projects", cookie=cookie).status,
                         401)
        r, cookie_b = w.login()
        self.assertTrue(cookie_b)
        note("A3", "GET /logout 405; POST /logout without token 403 and the "
             "session lives; with token 200 and the cookie is dead (401)")
        # two passcode checks at once at most
        res = []

        def wrong():
            res.append(w.login("wrong-concurrent")[0].status)
        ts = [threading.Thread(target=wrong) for _ in range(4)]
        for th in ts:
            th.start()
        for th in ts:
            th.join(60)
        self.assertIn(429, res, res)
        # per-address lockout: wrong tries until 429, then the right one
        tries = 0
        while tries < 8:
            r, _ = w.login("wrong-again")
            tries += 1
            if r.status == 429:
                break
        self.assertEqual(r.status, 429, "never locked out")
        locked, c = w.login()
        self.assertEqual(locked.status, 429, locked)
        self.assertIsNone(c)
        self.assertTrue(locked.header("Retry-After"))
        self.assertIn("Too many wrong tries", locked.text)
        self.assertEqual(w.lan("GET", "/api/projects",
                               cookie=cookie_b).status, 200,
                         "a lockout ended a live session")
        self.assertEqual(w.loop("GET", "/api/projects").status, 200)
        note("A3", "4 concurrent wrong tries -> statuses %s (429 = a third "
             "check at once); locked at try %d of the loop (5 wrong since "
             "the last success): the right "
             "passcode gets 429 Retry-After %s; live session and the "
             "loopback board unaffected" % (sorted(res), tries,
                                            locked.header("Retry-After")))
        # restart: sessions survive, counters start again (documented)
        port, lport = w.port, w.lport
        w.stop_board()
        w.start_board(port=port, lport=lport)
        self.assertEqual(w.lan("GET", "/api/projects",
                               cookie=cookie_b).status, 200)
        self.assertEqual(w.lan("GET", "/api/projects").status, 401)
        r, cookie_c = w.login()
        self.assertEqual(r.status, 303,
                         "lockout after a restart (docs: counters reset)")
        # pm lan logout-all is anyone's, an agent's too
        code, out, err = w.call(["lan", "logout-all"],
                                lib.MARKERS["CLAUDECODE"])
        self.assertEqual(code, 0, err)
        for c in (cookie_b, cookie_c):
            self.assertEqual(w.lan("GET", "/api/projects", cookie=c).status,
                             401)
        # a new passcode ends sessions too
        r, cookie_d = w.login()
        w.set_passcode("qa-s19-another-passcode-1")
        self.assertEqual(w.lan("GET", "/api/projects",
                               cookie=cookie_d).status, 401)
        self.assertEqual(w.login()[0].status, 401)
        self.assertEqual(w.login("qa-s19-another-passcode-1")[0].status, 303)
        note("A3", "restart (stop + start on the same ports): the old "
             "cookie still 200, wrong-try counter reset (right passcode "
             "303, as documented); `pm lan logout-all` as an agent (allowed "
             "by design) ends both sessions; a new passcode ends sessions "
             "and the old passcode stops working")


# ============================================================ B. agents

class AgentRefusals(unittest.TestCase):
    """Each user-only command as each agent marker (with
    PM_PLUGIN_TRUST=1 too: it must not help) and as the user."""

    def setUp(self):
        self.w = lib.LanWorld()
        self.addCleanup(self.w.cleanup)
        self.w.setup()
        self.user_m = {"PM_PLUGIN_TRUST": "1"}

    def agent_tries(self, argv, want=("agent", "only you", "user's"),
                    stdin=None, rc=2):
        out = {}
        for name, m in lib.MARKERS.items():
            mm = dict(m, PM_PLUGIN_TRUST="1")
            code, o, e = self.w.call(argv, mm, rc=None, stdin=stdin)
            self.assertNotEqual(code, 0, "%s as %s ran: %s" % (
                argv, name, o + e))
            self.assertTrue(any(x in e for x in want),
                            "%s as %s: %s" % (argv, name, e))
            out[name] = code
        return out

    def test_plugin_add_enable_disable_remove(self):
        w = self.w
        src = w.make_plugin("qasec")
        codes = self.agent_tries(["plugin", "add", src, "--enable"])
        self.assertEqual(w.plugin_state("qasec"), (False, False))
        w.call(["plugin", "add", src], self.user_m)
        self.assertEqual(w.plugin_state("qasec"), (True, False))
        self.agent_tries(["plugin", "enable", "qasec"])
        self.assertEqual(w.plugin_state("qasec"), (True, False))
        w.call(["plugin", "enable", "qasec"], self.user_m)
        self.assertEqual(w.plugin_state("qasec"), (True, True))
        self.agent_tries(["plugin", "disable", "qasec"])
        self.agent_tries(["plugin", "remove", "qasec"])
        self.assertEqual(w.plugin_state("qasec"), (True, True))
        # the user without a terminal and without the test override
        code, o, e = w.call(["plugin", "enable", "kb"], {}, rc=None)
        note("B", "pm plugin add/enable/disable/remove as CLAUDECODE, "
             "ANTIGRAVITY_AGENT, CODEX_THREAD_ID, PM_AGENT (+PM_PLUGIN_TRUST"
             "=1): refused (exit %s), nothing installed or changed; the "
             "user (temp DB, PM_PLUGIN_TRUST=1) adds and enables; user with "
             "no terminal and no override: exit %d" % (
                 sorted(set(codes.values())), code))
        w.call(["plugin", "disable", "qasec"], {})
        self.assertEqual(w.plugin_state("qasec"), (True, False))

    def test_lan_passcode_clear_and_serve_lan(self):
        w = self.w
        pfile = os.path.join(w.home, "lan-passcode.json")
        self.agent_tries(["lan", "passcode", "--stdin"], stdin="agent-pass"
                         "code-123\n")
        self.agent_tries(["lan", "passcode", "--generate"])
        self.assertFalse(os.path.exists(pfile))
        w.set_passcode()
        with open(pfile) as f:
            before = f.read()
        self.agent_tries(["lan", "clear"])
        self.agent_tries(["lan", "passcode", "--stdin"],
                         stdin="agent-passcode-123\n")
        with open(pfile) as f:
            self.assertEqual(f.read(), before)
        port = lib.free_port()
        env = {"PM_LAN_LOOPBACK_TEST": "1"}
        for args in (["serve", "--port", str(port), "--lan", "127.0.0.1"],
                     ["serve", "--ensure", "--port", str(port), "--lan",
                      "127.0.0.1"]):
            for name, m in lib.MARKERS.items():
                code, o, e = w.call(args, dict(m, **env), rc=None)
                self.assertEqual(code, 2, (args, name, o, e))
                self.assertIn("only you can open the board", e)
                self.assertFalse(lib.wait_port(port, timeout=0.3),
                                 "a board started for %s" % name)
        # an empty marker is not an agent (documented limit)
        code, o, e = w.call(["lan", "status"], {"CLAUDECODE": ""})
        w.call(["lan", "clear"], {})
        self.assertFalse(os.path.exists(pfile))
        note("B", "pm lan passcode (--stdin, --generate), pm lan clear, pm "
             "serve --lan and pm serve --ensure --lan as each of the 4 "
             "markers: refused (exit 2), passcode file unchanged, no port "
             "opened; the user sets and clears it")

    def test_squad_type_accept_and_grant(self):
        w = self.w
        w.call(["-p", "demo", "squad", "type", "new", "qasec", "--from",
                "build"], {})
        self.agent_tries(["-p", "demo", "squad", "type", "accept", "qasec"])
        self.agent_tries(["-p", "demo", "squad", "grant", "api", "web"])
        d = json.loads(w.call(["--json", "-p", "demo", "squad", "type",
                               "accept", "qasec"], self.user_m)[1])
        self.assertTrue(d.get("accepted"), d)
        self.agent_tries(["-p", "demo", "squad", "type", "accept", "qasec",
                          "--withdraw"])
        w.call(["-p", "demo", "squad", "grant", "api", "web"], self.user_m)
        self.agent_tries(["-p", "demo", "squad", "grant", "api", "web",
                          "--revoke"])
        code, o, e = w.call(["-p", "demo", "squad", "type", "accept",
                             "qasec", "--withdraw"], {})
        self.assertEqual(code, 0, e)
        note("B", "pm squad type accept / --withdraw and pm squad grant / "
             "--revoke as each of the 4 markers: refused; the user accepts "
             "(PM_PLUGIN_TRUST=1 on the temp DB), grants and withdraws")


# ============================================================ C. pm update

class UpdateAsUserAndAgent(unittest.TestCase):
    def setUp(self):
        self.w = home_lib.UpdateWorld()
        self.addCleanup(self.w.cleanup)

    def test_agents_refused_user_updates_with_backup(self):
        w = self.w
        commit = w.release("70.1.0")
        before = w.state()
        snap = w.home_snap()
        actors = dict(lib.MARKERS)
        actors["PM_AGENT worker"] = {"PM_AGENT": "1",
                                     "PM_WORKER_TASK": "t1"}
        actors["CLAUDECODE with a session"] = {
            "CLAUDECODE": "1",
            "CLAUDE_CODE_SESSION_ID": "3f2a9c1e-7b4d-4e8a-9f10-2c3d4e5f6a18"}
        # The PM role is held by another session in the project.
        rc, o, e = lib.agent_pm(w, {
            "CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID":
            "aaaaaaaa-0000-4000-8000-000000000001"}, "-p", "demo", "pm",
            "claim")
        self.assertEqual(rc, 0, o + e)
        ran = {}
        for name, m in actors.items():
            where = ["-p", "demo"] if not name.startswith("PM_AGENT") \
                else []
            rc, o, e = lib.agent_pm(w, m, *(where + ["update"]))
            ran[name] = (rc, (o + e).strip()[:160])
            self.assertIn("is for the PM", e, name)
        moved = {k: v for k, v in ran.items() if v[0] != 2}
        note("C", "pm update as agents in project demo (PM role held by "
             "another session; PM_AGENT ones with no -p): %s"
             % {k: v[0] for k, v in ran.items()})
        self.assertEqual(w.state(), before, "an agent moved the install: %s"
                         % moved)
        self.assertEqual(moved, {}, moved)
        rc, o, e = lib.agent_pm(w, lib.MARKERS["PM_AGENT"], "--json",
                                "update", "--check")
        self.assertEqual(rc, 0, e)
        self.assertEqual(json.loads(o).get("state"), "update")
        rc, out, err = w.update()
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(w.head(), commit)
        backups = glob.glob(os.path.join(
            w.home, "backups", "pm-before-update-70.0.0-to-70.1.0-*.db"))
        self.assertEqual(len(backups), 1)
        note("C", "user (no markers): updated 70.0.0 -> 70.1.0, one backup "
             "%s; --check open to agents (state update)"
             % os.path.basename(backups[0]))
        del snap

    @unittest.expectedFailure  # qa-bug-pm-update-host-agent-outside-project
    def test_host_agent_outside_a_project_refused(self):
        """A host agent (not the PM; the PM role is held by another
        session) runs ``pm update`` with no project (no -p, a folder that
        is no project): the gate has no project to check and lets it move
        the install."""
        w = self.w
        w.release("70.1.0")
        rc, o, e = lib.agent_pm(w, {
            "CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID":
            "aaaaaaaa-0000-4000-8000-000000000001"}, "-p", "demo", "pm",
            "claim")
        self.assertEqual(rc, 0, o + e)
        before = w.state()
        ran = {}
        for name in ("CLAUDECODE", "ANTIGRAVITY_AGENT", "CODEX_THREAD_ID"):
            rc, o, e = lib.agent_pm(w, lib.MARKERS[name], "update")
            ran[name] = (rc, lib.home_first(o + e))
            moved = w.state() != before
            if moved:
                break
        note("C", "pm update with no project as a host agent (PM held by "
             "another session): %s; install moved: %s" % (ran, moved))
        self.assertFalse(moved, ran)
        self.assertTrue(all(v[0] == 2 for v in ran.values()), ran)

    def test_refusals_leave_everything(self):
        w = self.w
        w.release("70.1.0")
        res = {}
        p = os.path.join(w.install, "CHANGELOG.md")
        with open(p, "a") as f:
            f.write("local edit\n")
        before, snap = w.state(), w.home_snap()
        rc, o, e = w.update()
        res["local change"] = (rc, "has local changes" in o + e)
        self.assertEqual(w.state(), before)
        w.git(w.install, "checkout", "--", "CHANGELOG.md")
        w.git(w.install, "remote", "remove", "origin")
        before = w.state()
        rc, o, e = w.update()
        res["no origin"] = (rc, "has no origin remote" in o + e)
        self.assertEqual(w.state(), before)
        w.git(w.install, "remote", "add", "origin", w.bare)
        with open(os.path.join(w.install, "local.txt"), "w") as f:
            f.write("work\n")
        w.git(w.install, "add", "local.txt")
        w.git(w.install, "commit", "-qm", "local work")
        before = w.state()
        rc, o, e = w.update()
        res["local commit"] = (rc, "does not contain" in o + e)
        self.assertEqual(w.state(), before)
        self.assertEqual(glob.glob(os.path.join(w.home, "backups",
                                                "pm-before-update-*")), [])
        for k, v in res.items():
            self.assertEqual(v, (1, True), k)
        note("C", "refusals re-tested: %s; no backup written by a refusal"
             % res)
        del snap


class AutoUpdateSwitch(unittest.TestCase):
    def setUp(self):
        self.w = home_lib.UpdateWorld()
        self.addCleanup(self.w.cleanup)

    def test_off_means_no_git_on_means_a_check(self):
        w = self.w
        w.release("70.1.0")
        rc, o, e = w.pm("prefs", "set", "--global", "update.auto", "false")
        self.assertEqual(rc, 0, o + e)
        trace = os.path.join(w.tmp, "git-trace-off.log")
        before = w.state()
        off = lib.auto_tick(w, trace)
        n_off = len(lib.git_lines(trace))
        self.assertFalse(off["enabled"])
        self.assertIsNone(off["why_not"], off)
        self.assertEqual((off["tick1"], off["tick2"]), ("off", "off"), off)
        self.assertEqual(n_off, 0, lib.git_lines(trace)[:5])
        self.assertEqual(w.state(), before)
        # control: switched on, nothing newer than the install -> a check
        w.git(w.bare, "tag", "-d", "v70.1.0")
        rc, o, e = w.pm("prefs", "set", "--global", "update.auto", "true")
        self.assertEqual(rc, 0, o + e)
        trace2 = os.path.join(w.tmp, "git-trace-on.log")
        on = lib.auto_tick(w, trace2)
        n_on = len(lib.git_lines(trace2))
        self.assertTrue(on["enabled"])
        self.assertGreater(n_on, 0, on)
        note("C", "update.auto=false: two ticks (first and 10 days later) "
             "-> %s/%s, git commands traced: %d, install unchanged; "
             "control update.auto=true -> %s/%s with %d git trace lines"
             % (off["tick1"], off["tick2"], n_off, on["tick1"], on["tick2"],
                n_on))


# ============================================================ D. squad routes

class SquadRoutes(unittest.TestCase):
    def setUp(self):
        self.w = lib.LanWorld()
        self.addCleanup(self.w.cleanup)
        self.w.setup()
        self.w.plan([[{"sleep": 90}], [{"sleep": 90}], [{"sleep": 90}]])
        self.w.set_passcode()
        self.w.start_board()
        self.base = "/api/squads/demo/api/"

    def post_all(self, path, n, token=True):
        res = [None] * n

        def go(i):
            res[i] = self.w.loop("POST", path, {}, token=token)
        ts = [threading.Thread(target=go, args=(i,)) for i in range(n)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(120)
        return res

    def test_token_double_clicks_and_the_network(self):
        w = self.w
        tok = w.page_token()
        for verb in ("start", "resume", "stop"):
            for t in (False, "not-the-token"):
                r = w.loop("POST", self.base + verb, {}, token=t)
                self.assertEqual(r.status, 403, (verb, t, r))
            r = w.lan("POST", self.base + verb, {})
            self.assertEqual(r.status, 401, (verb, r))
            r = w.lan("POST", self.base + verb, {}, headers={
                "X-PM-Token": tok}, origin=True)
            self.assertEqual(r.status, 401, (verb, r))
        time.sleep(1)
        self.assertEqual(w.starts(), [], "a lead started without the token")
        # a double click on start: one lead
        res = self.post_all(self.base + "start", 3)
        statuses = sorted(r.status for r in res)
        self.assertTrue(any(s in (200, 202) for s in statuses), res)
        w.wait_for(w.starts, what="the fake lead")
        time.sleep(2)
        self.assertEqual(len(w.starts()), 1, "double click started %d leads"
                         % len(w.starts()))
        again = w.loop("POST", self.base + "start", {})
        # a double click on stop
        res2 = self.post_all(self.base + "stop", 3)
        st2 = sorted(r.status for r in res2)
        self.assertTrue(all(s in (200, 202, 409) for s in st2), res2)
        w.wait_for(lambda: w.leads_done(), timeout=60, what="lead stopped")
        # a double click on resume: one more run
        res3 = self.post_all(self.base + "resume", 3)
        st3 = sorted(r.status for r in res3)
        w.wait_for(lambda: len(w.starts()) >= 2, what="the resumed lead")
        time.sleep(2)
        self.assertEqual(len(w.starts()), 2, "resume double click: %d runs"
                         % len(w.starts()))
        # a logged-in network device may (documented), and it is logged
        _, cookie = w.login()
        ltok = w.lan_token(cookie)
        r = w.lan_write("POST", self.base + "stop", {}, cookie, None)
        self.assertEqual(r.status, 403, r)
        r = w.lan_write("POST", self.base + "stop", {}, cookie, ltok)
        self.assertIn(r.status, (200, 202), r)
        w.wait_for(lambda: w.leads_done(), timeout=60, what="lead stopped")
        ev = w.events("lan_action")
        self.assertEqual(len(ev), 1, ev)
        self.assertNotIn(cookie, json.dumps(ev))
        self.assertNotIn(lib.PASSCODE, json.dumps(ev))
        note("D", "no token / wrong token -> 403 for start, resume, stop; "
             "network without login (even with the loopback token) -> 401; "
             "no lead started. 3 concurrent starts -> %s, 1 lead; start "
             "again while running -> %d; 3 concurrent stops -> %s; 3 "
             "concurrent resumes -> %s, 1 more run; network device: no "
             "token 403, with its token %d and one lan_action event (no "
             "cookie, no passcode)" % (statuses, again.status, st2, st3,
                                       r.status))


if __name__ == "__main__":
    unittest.main()
