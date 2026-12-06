"""Every route that can start an agent goes through the one rule, reads
included (task lan-get-nudges-and-assistant-dash; pmtool/lan_rules.py,
pmtool/settle_starts.py, docs/lan.md "What a logged-in device can do").

A read can start an agent on its way: reading a request settles a run that
ended and reminds the PM assistant to record its outcome; reading the
roadmap resumes the product owner with your queued message. The walk in
tests/test_lan_rules.py looks for launch calls in a handler's own source,
which misses those. This one walks pmtool's call graph (``ast``, no code
run) from each route's handler to the functions that launch an agent, so a
new route whose handler can reach one fails here unless it carries
``@lan_rules.agent_action`` or ``@lan_rules.settles``. Then the network
listener, a logged-in device and a read that settles: one ``lan_action``
event; the same read at this computer: none. Nothing is launched: the
spawn is mocked and ``PM_CLAUDE_BIN`` points nowhere.
"""

import ast
import inspect
import json
import os
import unittest
from unittest import mock

import pmtool
from pmtool import (assistant, db, lan_gate, lan_rules, requests_store,
                    roadmap_run, routes, settle_starts)
from tests.test_lan import SECRET_PROJECT, LanCase

ROOT = os.path.dirname(os.path.abspath(pmtool.__file__))

# Where an agent process is started: every function that asks
# agent_guard.which for the agent's binary (found, not listed), and the two
# that start an already approved one.
LAUNCH_CALL = ("pmtool.agent_guard", "which")
LAUNCHERS = {("pmtool.squad_reach", "_spawn_detached"),
             ("pmtool.squad_runtime", "_spawn")}

FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)

# Routes the walk reaches that cannot start an agent, and why. Keep short.
NEVER_STARTS = {
    ("POST", "squads/<project>/<name>/read"):
        "marks the thread read through _do(kick=False); only a message or "
        "an answer (kick=True) wakes the lead",
    # Settings > Models' Codex parts (pmtool/routes/model_discover.py). They
    # reach agent_guard.which only so that pm asks the binary the guard
    # approves for its version, saved login and catalog: each call reads,
    # runs no model and no session (never codex exec), and is killed at its
    # timeout. No agent works or spends here. Being programs with the
    # user's access, they are this computer's only (lan_rules.LOOPBACK_ONLY
    # and LOOPBACK_ONLY_WHEN), not a device's agent action.
    ("POST", "model-discover/codex"):
        "runs codex --version and codex debug models only",
    ("POST", "model-discover/codex/register"):
        "runs codex --version and codex debug models only",
    ("POST", "models/<name>/test"):
        "for a codex model, codex --version, login status and debug models",
    # Skill board saved job runs (pmtool/routes/skill_runs.py) do start an
    # agent, with the user's full file and network access: so they are not
    # a device's agent action at all but this computer's only
    # (lan_rules.LOOPBACK_ONLY), refused to any network client before the
    # handler runs (docs/skill-board.md).
    ("POST", "skills/<project>/jobs/<slug>/run"):
        "loopback only: a device can never start a saved job run",
    ("POST", "skills/<project>/jobs/<slug>/schedule/run-now"):
        "loopback only: a device can never start a scheduled saved job run",
    ("POST", "skills/<project>/runs/<id>/answer"):
        "loopback only: a device can never resume a saved job run",
    # A saved job drafted from your words (pmtool/routes/skill_drafts.py):
    # starting, answering and retrying a draft start its assistant, and
    # stay on this computer (lan_rules.LOOPBACK_ONLY); a device may read
    # drafts, and a read never starts one.
    ("POST", "skills/<project>/drafts"):
        "loopback only: a device can never start a draft's assistant",
    ("POST", "skills/<project>/drafts/<id>/answers"):
        "loopback only: a device can never resume a draft's assistant",
    ("POST", "skills/<project>/drafts/<id>/retry"):
        "loopback only: a device can never restart a draft's assistant",
    ("POST", "skills/<project>/jobs/<slug>/schedule/run-now"):
        "loopback only: a device can never start a scheduled run",
}


def _module_names():
    out = {}
    for dirpath, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in ("static", "templates",
                                                 "__pycache__")]
        for f in files:
            if f.endswith(".py"):
                rel = os.path.relpath(os.path.join(dirpath, f),
                                      os.path.dirname(ROOT))
                name = rel[:-3].replace(os.sep, ".")
                if name.endswith(".__init__"):
                    name = name[:-len(".__init__")]
                out[name] = os.path.join(dirpath, f)
    return out


class CallGraph:
    """Which pmtool function may call which, read from the source: a call
    or a reference (a callback, a thread's target) to a name of the same
    module, a ``from pmtool.x import f`` name, or ``module.f`` of a pmtool
    module imported at the top or inside the function. Calls through an
    object (``self.x()``, ``conn.x()``) are not followed."""

    def __init__(self):
        self.mods = _module_names()
        self.edges = {}
        for m, path in self.mods.items():
            with open(path, encoding="utf-8") as fh:
                self._module(m, ast.parse(fh.read()))

    def with_module(self, m, src):
        """A copy of this graph with module ``m`` (source ``src``) added."""
        g = CallGraph.__new__(CallGraph)
        g.mods = dict(self.mods, **{m: None})
        g.edges = dict(self.edges)
        g._module(m, ast.parse(src))
        return g

    def _imports(self, m, nodes, al):
        for n in nodes:
            if isinstance(n, ast.ImportFrom) and n.module:
                base = n.module
                if n.level:
                    base = m.rsplit(".", n.level)[0] + "." + n.module
                for a in n.names:
                    full = base + "." + a.name
                    if full in self.mods:
                        al[a.asname or a.name] = ("mod", full)
                    elif base in self.mods:
                        al[a.asname or a.name] = ("fn", base, a.name)
            elif isinstance(n, ast.Import):
                for a in n.names:
                    if a.name in self.mods:
                        al[a.asname or a.name] = ("mod", a.name)
        return al

    def _module(self, m, tree):
        top = self._imports(m, tree.body, {})
        todo = [tree]
        while todo:  # the functions and methods outside any function
            for n in ast.iter_child_nodes(todo.pop()):
                if isinstance(n, FUNCS):
                    self._function(m, n, top)
                else:
                    todo.append(n)

    def _function(self, m, node, outer):
        """One pass over the function's own nodes; a function defined in
        it is its own node of the graph, which it may call."""
        own, inner, todo = [], [], list(ast.iter_child_nodes(node))
        while todo:
            n = todo.pop()
            if isinstance(n, FUNCS):
                inner.append(n)
                continue
            own.append(n)
            todo.extend(ast.iter_child_nodes(n))
        al = self._imports(m, own, dict(outer))
        # A name the function binds itself (an argument, a variable) is not
        # the module's function of that name.
        local = {n.arg for n in own if isinstance(n, ast.arg)}
        local |= {n.id for n in own if isinstance(n, ast.Name)
                  and isinstance(n.ctx, ast.Store)}
        out = self.edges.setdefault((m, node.name), set())
        for n in own:
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
                if n.id in local and n.id not in al:
                    continue
                a = al.get(n.id)
                out.add((a[1], a[2]) if a and a[0] == "fn" else (m, n.id))
            elif isinstance(n, ast.Attribute) and \
                    isinstance(n.value, ast.Name):
                a = al.get(n.value.id)
                if a and a[0] == "mod":
                    out.add((a[1], n.attr))
        for n in inner:
            out.add((m, n.name))
            self._function(m, n, al)

    def launchers(self):
        return {f for f, calls in self.edges.items()
                if LAUNCH_CALL in calls} | LAUNCHERS

    def path(self, start, sinks):
        """A call path from ``start`` to one of ``sinks``, or None."""
        parent, todo = {start: None}, [start]
        while todo:
            cur = todo.pop()
            if cur in sinks:
                out = [cur]
                while parent[out[-1]] is not None:
                    out.append(parent[out[-1]])
                return list(reversed(out))
            for nxt in self.edges.get(cur, ()):
                if nxt not in parent and nxt in self.edges:
                    parent[nxt] = cur
                    todo.append(nxt)
        return None


_GRAPH = []


def graph():
    if not _GRAPH:
        _GRAPH.append(CallGraph())
    return _GRAPH[0]


def reaching_routes(g=None):
    """{(method, path): call path} for each route whose handler reaches a
    launch."""
    g = g or graph()
    sinks = g.launchers()
    out = {}
    for r in routes.table():
        fn = inspect.unwrap(r.handler)
        p = g.path((fn.__module__, fn.__name__), sinks)
        if p:
            out[(r.method, r.path)] = p
    return out


def show(p):
    return " -> ".join("%s.%s" % f for f in p)


class LanRulesReachTest(unittest.TestCase):
    def test_every_route_that_can_start_an_agent_carries_the_rule(self):
        by_key = {(r.method, r.path): r for r in routes.table()}
        for key, p in sorted(reaching_routes().items()):
            if key in NEVER_STARTS:
                continue
            with self.subTest(route="%s %s" % key):
                self.assertIn(getattr(by_key[key].handler, "agent_action",
                                      None), lan_rules.ACTIONS,
                              "reaches a launch without the rule: "
                              + show(p))

    def test_the_exceptions_still_hold(self):
        reach = reaching_routes()
        by_key = {(r.method, r.path): r for r in routes.table()}
        for key in NEVER_STARTS:
            with self.subTest(route="%s %s" % key):
                self.assertIn(key, reach, "not reached any more: drop it")
                self.assertIsNone(getattr(by_key[key].handler,
                                          "agent_action", None))

    def test_the_walk_finds_what_it_must(self):
        g = graph()
        sinks = g.launchers()
        for f in (("pmtool.assistant", "_spawn_locked"),
                  ("pmtool.roadmap_run", "_spawn"),
                  ("pmtool.insights_run", "_spawn"),
                  ("pmtool.insights_ask_run", "_spawn")):
            self.assertIn(f, sinks)
        reach = reaching_routes(g)
        # The reads this task found, and the starts the source walk knew.
        for key in (("GET", "requests"), ("GET", "requests/<project>/<id>"),
                    ("GET", "roadmap/<project>"), ("GET", "needs"),
                    ("GET", "insights/<project>/current"),
                    ("POST", "requests/<project>/<id>/undo"),
                    ("POST", "squads/<project>/<name>/start"),
                    ("POST", "squads/<project>/<name>/messages"),
                    ("POST", "roadmap/<project>/run"),
                    ("POST", "insights/<project>/run")):
            self.assertIn(key, reach)
        self.assertNotIn(("GET", "tasks/<project>"), reach)

    def test_a_new_read_that_settles_a_request_would_fail(self):
        g = graph().with_module("pmtool.routes.zz_new", (
            "from pmtool import assistant\n"
            "def get_it(req):\n"
            "    return assistant.view(req.conn, 'p', 1)\n"
            "def get_quiet(req):\n"
            "    return assistant.view(req.conn, 'p', 1,"
            " reconcile_first=False)\n"
            "def get_other(req):\n"
            "    return assistant.row({})\n"))
        sinks = g.launchers()
        self.assertIsNotNone(g.path(("pmtool.routes.zz_new", "get_it"),
                                    sinks))
        # The walk follows calls, not arguments: a view without settling
        # still counts (its reconcile is in the same function); say why
        # in NEVER_STARTS or put it under the rule.
        self.assertIsNotNone(g.path(("pmtool.routes.zz_new", "get_quiet"),
                                    sinks))
        self.assertIsNone(g.path(("pmtool.routes.zz_new", "get_other"),
                                 sinks))

    def test_reads_that_settle_carry_a_settle_action(self):
        by_key = {(r.method, r.path): r for r in routes.table()}
        for key, action in (
                (("GET", "requests"), "assistant_nudge"),
                (("GET", "requests/<project>/<id>"), "assistant_nudge"),
                (("GET", "roadmap/<project>"), "roadmap_settle"),
                (("GET", "insights/<project>/runs"), "insights_ask_again"),
                (("GET", "needs"), "assistant_nudge")):
            self.assertEqual(by_key[key].handler.agent_action, action)


class FakeReq:
    def __init__(self, network=False, query=None):
        lan = type("L", (), {"trust_loopback": False})() if network else None
        self.server = type("S", (), {"lan": lan})()
        self.client_address = ("192.168.1.30", 50000)
        self.params = {}
        self.body = None
        self.query = query or {}


class SettleStartsTest(unittest.TestCase):
    def tearDown(self):
        lan_gate._current.session = None

    def test_what_settling_started_is_logged_for_a_device_only(self):
        import time
        now = time.time()
        rec = {"created": int(now) - 5, "expires": int(now) + 600,
               "addr": "192.168.1.30", "agent": "Phone", "pc": "pc-id"}
        logged = []

        @lan_rules.settles("assistant_nudge")
        def read(req):
            settle_starts.note("assistant_nudge")
            settle_starts.note("assistant_nudge")
            return {"ok": True}

        @lan_rules.settles("roadmap_settle")
        def quiet(req):
            return {"ok": True}

        @lan_rules.settles("roadmap_settle")
        def fails(req):
            settle_starts.note("roadmap_settle")
            raise ValueError("after the start")

        with mock.patch.object(lan_rules, "log", side_effect=lambda *a:
                               logged.append((a[1], a[2]))):
            read(FakeReq())                       # this computer
            lan_gate._current.session = rec
            read(FakeReq(network=True))
            quiet(FakeReq(network=True))
            with self.assertRaises(ValueError):
                fails(FakeReq(network=True))
        self.assertEqual(logged, [("assistant_nudge", rec),
                                  ("roadmap_settle", rec)])
        # Outside a request nothing is collected, and nothing breaks.
        settle_starts.note("assistant_nudge")

    def test_the_event_takes_the_project_from_the_query(self):
        conn = mock.Mock()
        req = FakeReq(network=True, query={"project": "demo"})
        req.conn = conn
        with mock.patch.object(db, "log_event") as m:
            lan_rules.log(req, "assistant_nudge", {"addr": "1.2.3.4"})
        self.assertEqual(m.call_args[0][1:3], ("demo", lan_rules.KIND))


class ReadsThatSettleOverTheNetworkTest(LanCase):
    """The real network listener: a logged-in device reads a request and
    the roadmap whose runs ended without recording anything."""

    def setUp(self):
        super().setUp()
        os.environ["PM_CLAUDE_BIN"] = os.path.join(self.tmp, "no-claude")
        conn = db.connect()
        self.rid = requests_store.add_request(conn, SECRET_PROJECT,
                                              "Rename a lane")["id"]
        conn.close()

    def ended_run(self, folder, name):
        """A run that ended with a plain success and recorded nothing."""
        os.makedirs(folder, exist_ok=True)
        log = os.path.join(folder, name + ".log")
        with open(log, "w") as f:
            f.write(json.dumps({"type": "result", "subtype": "success",
                                "result": "I renamed it."}) + "\n")
        return {"kind": "start", "session": "sid-1", "log": log,
                "err": os.path.join(folder, name + ".err"),
                "started": db.now(), "mark": 0, "offset": 0,
                "max_turns": 5, "budget_usd": None, "model": None}

    def arm_request(self):
        assistant.write_state(SECRET_PROJECT, self.rid, {
            "session": "sid-1", "runs": [self.ended_run(
                assistant._dir(SECRET_PROJECT), "r%d" % self.rid)]})

    def arm_roadmap(self):
        roadmap_run.write_state(SECRET_PROJECT, {"runs": [self.ended_run(
            roadmap_run._dir(), "owner")]})

    def lan_events(self):
        conn = db.connect()
        self.addCleanup(conn.close)
        return [e["data"] for e in db.list_events(conn, SECRET_PROJECT,
                                                  limit=500)
                if e["kind"] == lan_rules.KIND]

    def get(self, path, cookie=None, port=None):
        resp, data = self.request("GET", path, cookie=cookie, port=port)
        self.assertEqual(resp.status, 200, data[:300])
        return json.loads(data)

    def test_a_device_reading_a_request_nudges_and_it_is_logged(self):
        c = self.cookie()
        self.arm_request()
        with mock.patch.object(assistant, "_spawn") as spawn:
            self.get("/api/requests/%s/%d" % (SECRET_PROJECT, self.rid),
                     cookie=c)
        self.assertEqual([a[0][3] for a in spawn.call_args_list], ["nudge"])
        evs = self.lan_events()
        self.assertEqual([(d["action"], d["source"]) for d in evs],
                         [("assistant_nudge", "network-device")])
        self.assertEqual(lan_rules.sentence(evs[0]), "A device on your "
                         "network (127.0.0.1) reminded the PM assistant to "
                         "record its outcome")
        self.assertNotIn(c, json.dumps(evs))

    def test_the_list_and_needs_you_too(self):
        c = self.cookie()
        for path in ("/api/requests?project=%s" % SECRET_PROJECT,
                     "/api/needs?project=%s" % SECRET_PROJECT):
            with self.subTest(path=path):
                n = len(self.lan_events())
                conn = db.connect()
                requests_store.update_request(conn, SECRET_PROJECT,
                                              self.rid, status="working")
                conn.close()
                self.arm_request()
                with mock.patch.object(assistant, "_spawn") as spawn:
                    self.get(path, cookie=c)
                self.assertEqual(spawn.call_count, 1)
                evs = self.lan_events()
                self.assertEqual(len(evs), n + 1)
                self.assertEqual(evs[0]["action"], "assistant_nudge")

    def test_a_device_reading_the_roadmap_resumes_the_owner_logged(self):
        c = self.cookie()
        self.arm_roadmap()
        with mock.patch.object(roadmap_run, "_launch") as launch:
            self.get("/api/roadmap/%s" % SECRET_PROJECT, cookie=c)
        self.assertEqual([a[0][2] for a in launch.call_args_list],
                         ["nudge"])
        self.assertEqual([d["action"] for d in self.lan_events()],
                         ["roadmap_settle"])

    def test_the_same_reads_at_this_computer_log_nothing(self):
        self.arm_request()
        self.arm_roadmap()
        with mock.patch.object(assistant, "_spawn") as spawn, \
                mock.patch.object(roadmap_run, "_launch") as launch:
            self.get("/api/requests/%s/%d" % (SECRET_PROJECT, self.rid),
                     port=self.srv.server_address[1])
            self.get("/api/roadmap/%s" % SECRET_PROJECT,
                     port=self.srv.server_address[1])
        self.assertEqual((spawn.call_count, launch.call_count), (1, 1))
        self.assertEqual(self.lan_events(), [])

    def test_without_a_session_a_read_starts_nothing(self):
        self.arm_request()
        with mock.patch.object(assistant, "_spawn") as spawn:
            resp, _ = self.request("GET", "/api/requests/%s/%d"
                                   % (SECRET_PROJECT, self.rid))
        self.assertEqual(resp.status, 401)
        self.assertEqual(spawn.call_count, 0)


class AssistantDashTest(unittest.TestCase):
    """A prompt that starts with a dash is a prompt, not an option, for
    everything built on assistant.build_argv."""

    def test_a_leading_dash_is_not_an_option(self):
        cfg = {"max_turns": 5, "budget_usd": None, "model": None}
        for prompt in ("-x", "--model evil"):
            with self.subTest(prompt=prompt):
                argv = assistant.build_argv(prompt, "sid", cfg, "ask-p-1",
                                            resume=True)
                self.assertEqual(argv[1], "-p")
                self.assertFalse(argv[2].startswith("-"))
                self.assertEqual(argv[2].strip(), prompt)
                self.assertNotIn("evil", " ".join(argv[3:]))
        argv = assistant.build_argv("Do it", "sid", cfg, "ask-p-1")
        self.assertEqual(argv[2], "Do it")


if __name__ == "__main__":
    unittest.main()
