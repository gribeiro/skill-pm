"""One rule for what a device on the network may do (task
lan-device-starts-agents-one-rule; pmtool/lan_rules.py, docs/lan.md "What a
logged-in device can do").

The user decided a logged-in device may start, resume and stop agents.
These tests walk the real route table (every route that starts or stops an
agent goes through ``lan_rules.agent_action``; every guarded route is in
``LOOPBACK_ONLY``), drive the real network listener (bound on 127.0.0.1
with PM_LAN_LOOPBACK_TEST=1, as tests/test_lan.py), check that a network
client with no session gets nothing from any of them, that what stays on
this computer is refused to a logged-in device, that each action a device
gets done is a ``lan_action`` event naming the device and never its
cookie, and that ``pm squad resume --message=-x`` reaches the fake lead as
a message. Launches are the scripted fake lead of tests/test_squad_reach.py
or mocked; no real claude session is started.
"""

import inspect
import json
import os
import re
import threading
import time
import unittest
from unittest import mock

from pmtool import (db, inbox_feed, lan_gate, lan_passcode, lan_rules,
                    lan_serve, lan_sessions, routes, server, squad_actions,
                    squads)
from pmtool.routes import HTTPError
from tests.test_lan import PASSCODE, SECRET_PROJECT, LanCase, concrete
from tests.test_squad_actions import BoardActionCase
from tests.test_squad_reach import Base

# What, in a route handler's source, starts or stops an agent (``_act``:
# routes/squad_actions.py's start, stop and resume; ``kick=True``: a
# write in a squad's thread that wakes its lead).
STARTS = re.compile(r"squad_reach\.kick\(|sa\.start\(|roadmap_run\.run\("
                    r"|return _act\(req|kick=True"
                    r"|insights_run\.start\(|qr\.ask\(|assistant\.(submit|"
                    r"answer|retry|start)\(|na\.answer\(|sa\.archive\(")


def agent_routes():
    return [r for r in routes.table()
            if getattr(r.handler, "agent_action", None)]


class FakeReq:
    """A request as a route handler sees it, on either listener."""

    def __init__(self, network=False, addr="192.168.1.30", trust=False,
                 params=None, body=None):
        lan = type("L", (), {"trust_loopback": trust})() if network else None
        self.server = type("S", (), {"lan": lan})()
        self.client_address = (addr, 50000)
        self.params = params or {}
        self.body = body
        self.query = {}


def with_session(rec):
    lan_gate._current.session = rec
    return rec


def session(addr="192.168.1.30", agent="Safari on iPhone"):
    now = time.time()
    return {"created": int(now) - 60, "expires": int(now) + 3600,
            "addr": addr, "agent": agent, "pc": "pc-id"}


class LanRulesRouteTableTest(unittest.TestCase):
    def tearDown(self):
        lan_gate._current.session = None

    def test_every_route_that_starts_an_agent_uses_the_rule(self):
        seen = set()
        for r in routes.table():
            fn = inspect.unwrap(r.handler)
            if STARTS.search(inspect.getsource(fn)):
                with self.subTest(route="%s %s" % (r.method, r.path)):
                    self.assertIn(getattr(r.handler, "agent_action", None),
                                  lan_rules.ACTIONS)
                    seen.add((r.method, r.path))
        # The rest settle a run on their way (tests/test_lan_rules_reach.py
        # walks the call graph for those).
        self.assertLessEqual(seen, {(r.method, r.path)
                                    for r in agent_routes()})
        self.assertEqual({(r.method, r.path) for r in agent_routes()}, {
            ("POST", "squads/<project>/<name>/start"),
            ("POST", "squads/<project>/<name>/resume"),
            ("POST", "squads/<project>/<name>/stop"),
            ("POST", "squads/<project>/<name>/archive"),
            ("POST", "squads/<project>/<name>/messages"),
            ("POST", "squads/<project>/<name>/answers"),
            ("POST", "needs/<project>/answer"),
            ("POST", "needs/<project>/undo"),
            ("POST", "roadmap/<project>/run"),
            ("POST", "insights/<project>/run"),
            ("POST", "insights/<project>/<insight>/ask"),
            ("POST", "requests"),
            ("POST", "requests/<project>/<id>/answers"),
            ("POST", "requests/<project>/<id>/retry"),
            # Reads (and writes) that settle a run that ended, which can
            # start its agent again (tests/test_lan_rules_reach.py).
            ("GET", "requests"),
            ("GET", "requests/<project>/<id>"),
            ("POST", "requests/<project>/<id>/undo"),
            ("GET", "roadmap/<project>"),
            ("GET", "insights/<project>/current"),
            ("GET", "insights/<project>/runs"),
            ("GET", "insights/<project>/runs/<run>"),
            ("GET", "insights/<project>/history/<key>"),
            ("GET", "needs")})

    def test_every_guard_is_in_the_loopback_only_list(self):
        guarded = [r for r in routes.table() if r.guard]
        for r in guarded:
            with self.subTest(route="%s %s" % (r.method, r.path)):
                self.assertIsNotNone(lan_rules.loopback_only_route(
                    r.method, r.path))
                self.assertIsNone(getattr(r.handler, "agent_action", None))
        for m, p, _ in lan_rules.LOOPBACK_ONLY:
            with self.subTest(entry=(m, p)):
                self.assertTrue([r for r in guarded if lan_rules
                                 .loopback_only_route(r.method, r.path)
                                 == (m, p, _)])
        whats = " ".join(w for _, _, w in lan_rules.LOOPBACK_ONLY)
        for word in ("model API keys", "plugins", "host"):
            self.assertIn(word, whats)

    def test_loopback_only_guards_refuse_a_logged_in_device(self):
        with_session(session(addr="127.0.0.1"))
        for r in routes.table():
            if not r.guard:
                continue
            with self.subTest(route="%s %s" % (r.method, r.path)):
                # Even from a loopback address: the network listener.
                with self.assertRaises(HTTPError) as e:
                    r.guard(FakeReq(network=True, addr="127.0.0.1"))
                self.assertEqual(e.exception.status, 403)
                r.guard(FakeReq(addr="127.0.0.1"))  # this computer
                r.guard(FakeReq(network=True, addr="127.0.0.1", trust=True))

    def test_the_rule(self):
        self.assertIsNone(lan_rules.may_start_agents(
            FakeReq(addr="127.0.0.1"), "squad_start"))
        self.assertIsNone(lan_rules.may_start_agents(
            FakeReq(network=True, addr="127.0.0.1", trust=True),
            "squad_start"))
        lan_gate._current.session = None
        with self.assertRaises(HTTPError) as e:
            lan_rules.may_start_agents(FakeReq(network=True), "squad_start")
        self.assertEqual(e.exception.status, 401)
        rec = with_session(dict(session(), expires=int(time.time()) - 1))
        with self.assertRaises(HTTPError):
            lan_rules.may_start_agents(FakeReq(network=True), "roadmap_run")
        rec = with_session(session())
        for action in lan_rules.ACTIONS:
            self.assertIs(lan_rules.may_start_agents(FakeReq(network=True),
                                                     action), rec)
        with self.assertRaises(ValueError):
            lan_rules.may_start_agents(FakeReq(), "set_key")
        self.assertTrue(lan_rules.allowed(FakeReq(network=True),
                                          "squad_start"))
        lan_gate._current.session = None
        self.assertFalse(lan_rules.allowed(FakeReq(network=True),
                                           "squad_start"))

    def test_each_route_refuses_a_network_client_without_a_session(self):
        # Past the gate or not, the rule refuses before the handler runs.
        lan_gate._current.session = None
        for r in agent_routes():
            with self.subTest(route="%s %s" % (r.method, r.path)):
                req = FakeReq(network=True, params={
                    s[1:-1]: "x" for s in r.segments if s.startswith("<")},
                    body={})
                req.conn = None  # the handler must not get this far
                with self.assertRaises(HTTPError) as e:
                    r.handler(req)
                self.assertEqual(e.exception.status, 401)

    def test_the_event_names_the_device_and_nothing_secret(self):
        logged = []
        rec = with_session(session())

        @lan_rules.agent_action("squad_wake", started=lan_rules.lead_woken)
        def handler(req):
            return 201, {"lead": req.body["lead"]}, None

        with mock.patch.object(lan_rules, "log", side_effect=lambda *a:
                               logged.append(a)):
            for lead in ("running", "none", "waking"):
                handler(FakeReq(network=True, params={"name": "api"},
                                body={"lead": lead}))
            handler(FakeReq(params={"name": "api"}, body={"lead": "waking"}))
        self.assertEqual([(a[1], a[2], a[3]) for a in logged],
                         [("squad_wake", rec, "api")])
        pub = lan_rules.public(rec)
        self.assertEqual(set(pub), {"addr", "browser", "since"})
        self.assertNotIn("pc-id", json.dumps(pub))

    def test_needs_answer_says_what_it_started(self):
        f = lan_rules.answer_started
        self.assertEqual(f(None, {"answer": {"reader": "assistant"}}),
                         ("assistant", None))
        self.assertEqual(f(None, {"answer": {"reader": "lead", "squad": "a",
                                             "lead": "waking"}}),
                         ("squad_wake", "a"))
        self.assertIsNone(f(None, {"answer": {"reader": "lead",
                                              "lead": "running"}}))
        self.assertIsNone(f(None, {"answer": {"reader": "pm"}}))


class LanRulesOverTheNetworkTest(LanCase):
    """The real network listener, a logged-in device and one that isn't."""

    def setUp(self):
        super().setUp()
        os.environ["PM_CLAUDE_BIN"] = os.path.join(self.tmp, "no-claude")
        conn = db.connect()
        squads.add_squad(conn, SECRET_PROJECT, "web", goal="Web")
        conn.close()

    def post(self, path, body, cookie, tok, method="POST"):
        resp, data = self.request(method, path, body, cookie=cookie,
                                  headers={server.TOKEN_HEADER: tok,
                                           "Origin": "http://" + self.host,
                                           "User-Agent": "TestPhone/1.0"})
        return resp.status, json.loads(data or b"null")

    def lan_events(self):
        conn = db.connect()
        self.addCleanup(conn.close)
        return [e for e in db.list_events(conn, SECRET_PROJECT, limit=500)
                if e["kind"] == lan_rules.KIND]

    def test_no_session_gets_nothing_from_any_agent_route(self):
        for r in agent_routes():
            with self.subTest(route="%s %s" % (r.method, r.path)):
                resp, data = self.request(r.method, concrete(r), {},
                                          headers={"Origin": "http://"
                                                   + self.host})
                self.assertEqual(resp.status, 401, data)
        self.assertEqual(self.lan_events(), [])

    def test_a_logged_in_device_stops_a_lead_and_it_is_logged(self):
        c = self.cookie()
        tok = self.page_token(c)
        st, out = self.post("/api/squads/%s/web/stop" % SECRET_PROJECT, {},
                            c, tok)
        self.assertIn(st, (200, 202), out)
        squad_actions_done()
        evs = self.lan_events()
        self.assertEqual(len(evs), 1)
        d = evs[0]["data"]
        self.assertEqual((d["action"], d["squad"], d["source"]),
                         ("squad_stop", "web", "network-device"))
        self.assertEqual(d["device"]["addr"], "127.0.0.1")
        self.assertEqual(lan_rules.sentence(d), "A device on your network "
                         "(127.0.0.1) stopped the lead of squad web")
        raw = json.dumps(evs[0])
        self.assertNotIn(c, raw)
        self.assertNotIn(lan_sessions.token_hash(c), raw)
        self.assertNotIn(PASSCODE, raw)
        self.assertNotIn(lan_passcode.record_id(lan_passcode.load()), raw)
        conn = db.connect()
        self.addCleanup(conn.close)
        board = [e["data"] for e in db.list_events(conn, SECRET_PROJECT)
                 if e["kind"] == squad_actions.KIND]
        self.assertEqual(board[0]["device"]["addr"], "127.0.0.1")
        self.assertIn("from a device on your network (127.0.0.1)",
                      inbox_feed.sentence({"kind": squad_actions.KIND,
                                           "data": board[0]}, None))

    def test_a_refused_start_is_not_logged(self):
        c = self.cookie()
        tok = self.page_token(c)
        st, out = self.post("/api/squads/%s/web/start" % SECRET_PROJECT, {},
                            c, tok)
        squad_actions_done()
        # No checkout known to this board: refused before anything starts.
        self.assertEqual(st, 409, out)
        self.assertEqual(self.lan_events(), [])

    def test_the_squads_page_buttons_tell_the_truth(self):
        c = self.cookie()
        resp, data = self.request("GET", "/api/squads?project="
                                  + SECRET_PROJECT, cookie=c)
        self.assertEqual(resp.status, 200, data)
        row = [r for r in json.loads(data)["squads"]
               if r["name"] == "web"][0]
        self.assertTrue(row["lead_controls"]["can_start"])
        # A client the rule refuses would see no button.
        lan_gate._current.session = None
        rows = [dict(row)]
        conn = db.connect()
        self.addCleanup(conn.close)
        squad_actions.decorate(conn, SECRET_PROJECT, rows,
                               client=FakeReq(network=True))
        self.assertFalse(rows[0]["lead_controls"]["can_start"])

    def test_roadmap_run_and_the_analysts_from_a_device(self):
        c = self.cookie()
        tok = self.page_token(c)
        run = {"state": "running", "id": 1}
        with mock.patch("pmtool.roadmap_run.run", return_value=run) as m:
            st, out = self.post("/api/roadmap/%s/run" % SECRET_PROJECT, {},
                                c, tok)
        self.assertEqual(st, 202, out)
        self.assertEqual(m.call_count, 1)
        with mock.patch("pmtool.insights_run.start",
                        return_value={"id": 3, "state": "running"}), \
                mock.patch("pmtool.insights_run.launch_info",
                           return_value={}), \
                mock.patch("pmtool.insights_run._public", return_value={}):
            st, out = self.post("/api/insights/%s/run" % SECRET_PROJECT, {},
                                c, tok)
        self.assertEqual(st, 202, out)
        with mock.patch("pmtool.assistant.submit",
                        return_value={"id": 1}) as m:
            st, out = self.post("/api/requests", {
                "project": SECRET_PROJECT, "body": "Do a thing"}, c, tok)
            self.assertEqual(st, 201, out)
            st, out = self.post("/api/requests", {
                "project": SECRET_PROJECT, "body": "Only file it",
                "assistant": False}, c, tok)
            self.assertEqual(st, 201, out)
        self.assertEqual([e["data"]["action"] for e in self.lan_events()],
                         ["assistant", "insights_run", "roadmap_run"])

    def test_a_message_to_a_lead_that_was_never_started_is_not_logged(self):
        c = self.cookie()
        tok = self.page_token(c)
        st, out = self.post("/api/squads/%s/web/messages" % SECRET_PROJECT,
                            {"body": "hello"}, c, tok)
        self.assertEqual(st, 201, out)
        self.assertEqual(out["lead"], "none")
        self.assertEqual(self.lan_events(), [])

    def test_what_stays_on_this_computer(self):
        c = self.cookie()
        tok = self.page_token(c)
        for method, path, body in (
                ("PUT", "/api/models/opus/key", {"key": "sk-x"}),
                ("DELETE", "/api/models/opus/key", None),
                ("PUT", "/api/plugins/kb", {"enabled": False}),
                ("POST", "/api/x/kb/anything", {}),
                ("PUT", "/api/projects/%s/hosts" % SECRET_PROJECT,
                 {"preferred": "any"}),
                ("PUT", "/api/projects/%s/qa" % SECRET_PROJECT,
                 {"enabled": True}),
                ("POST", "/api/auto-update/check", {})):
            with self.subTest(path=path, method=method):
                st, out = self.post(path, body, c, tok, method=method)
                self.assertEqual(st, 403, out)


def squad_actions_done(timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with squad_actions._LOCK:
            left = [t for t in squad_actions._RUNNING.values()]
        if not left:
            return
        for t in left:
            if isinstance(t, threading.Thread):
                t.join(0.2)
            else:
                time.sleep(0.05)
    raise AssertionError("board actions still running")


class LanRulesStartFromADeviceTest(BoardActionCase):
    """A real start through the network listener, with the fake lead."""

    def setUp(self):
        super().setUp()
        os.environ["PM_LAN_LOOPBACK_TEST"] = "1"
        lan_passcode.store(PASSCODE, db.now())
        self.lan = lan_serve.Lan("127.0.0.1", 0, [])
        self.lan.limiter.DELAY_S = 0
        self.lst = lan_serve.attach(self.srv, self.lan, signals=False)
        self.addCleanup(lan_serve.stop, self.srv)

    def net(self, method, path, body=None, cookie=None, token=None):
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", self.lan.port,
                                       timeout=60)
        self.addCleanup(c.close)
        h = {"Host": "127.0.0.1:%d" % self.lan.port,
             "Origin": "http://127.0.0.1:%d" % self.lan.port}
        if cookie:
            h["Cookie"] = "%s=%s" % (lan_gate.cookie_name(self.lan), cookie)
        if token:
            h[server.TOKEN_HEADER] = token
        if isinstance(body, dict):
            body = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        elif isinstance(body, str):
            body = body.encode()
            h["Content-Type"] = "application/x-www-form-urlencoded"
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        return r, r.read()

    def test_start_and_resume_from_a_device(self):
        r, _ = self.net("POST", "/login", "passcode=%s&next=/" % PASSCODE)
        self.assertEqual(r.status, 303)
        cookie = re.match(r"[^=]+=([^;]+);",
                          r.getheader("Set-Cookie")).group(1)
        _, page = self.net("GET", "/", cookie=cookie)
        tok = re.search(rb'name="pm-write-token" content="([^"]+)"',
                        page).group(1).decode()
        self.plan([[], []])
        r, data = self.net("POST", "/api/squads/demo/api/start", {}, cookie,
                           tok)
        self.assertIn(r.status, (200, 202), data)
        a = self.outcome()
        self.assertEqual(a["state"], "running", a)
        self.wait_settled()
        self.user("squad", "ps")
        r, data = self.net("POST", "/api/squads/demo/api/resume",
                           {"message": "-x"}, cookie, tok)
        self.assertIn(r.status, (200, 202), data)
        a = self.outcome()
        self.assertEqual((a["action"], a["ok"]), ("resume", True), a)
        self.wait_settled()
        self.assertEqual(len(self.records()), 2)
        acts = [e["data"] for e in reversed(self.events(lan_rules.KIND))]
        self.assertEqual([(d["action"], d["squad"]) for d in acts],
                         [("squad_start", "api"), ("squad_resume", "api")])
        self.assertEqual(self.board_events()[0]["device"]["addr"],
                         "127.0.0.1")
        # Without a session the same request gets nothing.
        r, data = self.net("POST", "/api/squads/demo/api/stop", {}, None,
                           tok)
        self.assertEqual(r.status, 401, data)


class LanRulesDashMessageTest(Base):
    """``pm squad resume --message=-x``: a message, not an option."""

    def test_a_message_starting_with_a_dash_reaches_the_lead(self):
        self.plan([[], [], []])
        self.user("squad", "launch", "api")
        self.wait_settled()
        self.user("squad", "ps")
        for msg in ("-x", "--model evil"):
            with self.subTest(msg=msg):
                self.user("squad", "resume", "api", "--message=" + msg)
                self.wait_settled()
                self.user("squad", "ps")
                argv = self.records()[-1]["argv"]
                self.assertEqual(argv[1], "-p")
                self.assertFalse(argv[2].startswith("-"), argv[2])
                self.assertEqual(argv[2].strip(), msg)
                self.assertIn("--resume", argv)
                self.assertNotIn("evil", " ".join(argv[3:]))


class LanRulesWordsTest(unittest.TestCase):
    def test_docs_login_page_and_cli_say_it(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, "docs", "lan.md")) as f:
            doc = f.read()
        self.assertNotIn("start what the board can start", doc)
        head = doc.split("## Decisions")[0]
        self.assertIn("## What a logged-in device can do", head)
        self.assertIn("It can start, resume and\nstop agents", head)
        self.assertIn("spend money and run commands on this\ncomputer", head)
        self.assertIn("plain HTTP", head)
        for word in ("model keys", "plugins", "preferred PM host"):
            self.assertIn(word, head)
        self.assertIn("Whoever logs in can start agents that spend money "
                      "and run commands on that computer.",
                      lan_gate.login_html())
        self.assertIn("start, resume and stop agents", lan_serve.WARNING)
        self.assertIn("spend money and run commands on this computer",
                      lan_serve.WARNING)
        self.assertIn("start, resume and stop agents", lan_rules.DEVICE_CAN)

    def test_pm_lan_status_lists_what_devices_did(self):
        import contextlib
        import io
        import tempfile
        from pmtool import cli
        with tempfile.TemporaryDirectory() as tmp:
            env = {"PM_HOME": tmp, "PM_DB": os.path.join(tmp, "pm.db")}
            with mock.patch.dict(os.environ, env):
                conn = db.connect()
                db.upsert_project(conn, "demo", goal="g")
                db.log_event(conn, "demo", lan_rules.KIND, None, {
                    "action": "squad_start", "squad": "api",
                    "what": "started the lead of squad api",
                    "device": {"addr": "192.168.1.30"}})
                conn.close()
                out = io.StringIO()
                with contextlib.redirect_stdout(out), mock.patch(
                        "pmtool.lan_cli._boards", return_value=[]):
                    rc = cli.main(["lan", "status"])
        self.assertEqual(rc, 0)
        text = out.getvalue()
        self.assertIn(lan_rules.DEVICE_CAN, text)
        self.assertIn("demo: A device on your network (192.168.1.30) "
                      "started the lead of squad api", text)


class LanRulesInboxTest(unittest.TestCase):
    def test_a_device_action_is_an_inbox_item(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"PM_HOME": tmp, "PM_DB":
                                              os.path.join(tmp, "pm.db")}):
                conn = db.connect()
                db.upsert_project(conn, "demo", goal="g")
                for what in ("started the lead of squad api",
                             "started the roadmap's product owner"):
                    db.log_event(conn, "demo", lan_rules.KIND, None, {
                        "action": "x", "what": what,
                        "device": {"addr": "192.168.1.30"}})
                items = inbox_feed.inbox(conn, "demo")["items"]
                conn.close()
        it = [i for i in items if i["key"] == "network"]
        self.assertEqual(len(it), 1, items)
        self.assertEqual(it[0]["title"],
                         "Done from a device on your network: 2 actions")
        self.assertEqual(it[0]["summary"], "A device on your network "
                         "(192.168.1.30) started the roadmap's product owner")
        self.assertFalse(it[0]["needs_you"])


if __name__ == "__main__":
    unittest.main()
