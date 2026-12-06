"""New squad on the board's Squads page (squad-types-board; docs/squad-types.md
"On the board"): a dialog with the squad's name, goal, type and paths; the
type picker lists every type pm may use (its built-ins and your own you
accepted) with one line on what the squad does and how it delivers, and
"Define your own type" names the terminal commands. Create posts to
``POST /api/projects/<name>/squads`` (pmtool/routes/squad_create.py), which uses
:func:`pmtool.squad_create.create`, the function ``pm squad add`` uses,
and starts no lead.

- Static: the modules' shape, the primary button last, the command-menu
  entry, the stylesheet's tokens, the routes in the table, no agent rule.
- node: squad-new-words.js (the name, the paths, the picker's order, a
  type's line, the checks).
- The routes on a real server in this process: the types offered (one of
  yours not accepted is listed as not usable), creating a squad of each
  kind with the same row ``pm squad add`` makes, every refusal with its
  field in plain words, no lead started, the Origin and page-token checks,
  and a network device: the gate without a session, allowed with one.
- Chrome (PM_BROWSER_TESTS=1, tests/test_squad_new_chrome.py): a squad of each built-in type and of a type
  of yours you accepted, created by mouse and keyboard; the row appears
  without a reload and takes the focus; the squad's page shows its type
  and its Done when. Refusals under their field; typed text through
  polls; the command menu; 1440, 1024 and 390 px in both themes with no
  overflow and 44 px targets on a phone. PM_SHOTS_DIR keeps screenshots.
"""

import http.client
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

from pmtool import db, routes, server, squad_create, squad_grants, squad_type_use, squad_types, squads
from tests import board_files, repo_template

read = board_files.read
NODE = shutil.which("node")
MODULES = ("squad-new.js", "squad-new-words.js")
CSS = "css/879-squad-new.css"

GRANT = """---
description: Writes a grant application: a narrative, a budget and a summary the funder asks for.
delivers: document
review: checklist, user
scope: grant/**
---
## Lead

Each task is one part of the application. Move it to review owned by you.

## Worker

Write in Markdown under grant/. Quote the call's own words for every requirement.

## Done when

- Every requirement of the call is answered in the part it belongs to.
- The budget adds up.
"""


def user_type(name, text=GRANT):
    d = squad_types.user_dir()
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, name + ".md")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return squad_types.load_file(path, "user")


class SquadNewStaticTest(unittest.TestCase):
    def test_modules(self):
        for name in MODULES:
            with self.subTest(name=name):
                js = read(name)
                self.assertTrue(js.startswith("// PM local board: "), name)
                self.assertLessEqual(len(js.splitlines()), 400, name)
                self.assertIn(name, board_files.MODULES)
                for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
                    self.assertNotIn(bad, js, name)
        words = read("squad-new-words.js")
        self.assertIsNone(re.search(r"\bdocument\.|\bfetch\(|\bwindow\.", words))
        js = read("squad-new.js")
        self.assertIn("row.append(cancel, f.create);", js)   # primary last
        self.assertIn('api("POST", "/api/projects/" + enc(p) + "/squads", v)', js)
        self.assertIn('registerCommand({ id: "squads:new", title: "New squad"', js)
        # Accepting a type stays a command you run; the board never posts it.
        self.assertNotIn("accept\")", js)
        self.assertEqual(js.count('api("POST"'), 1)   # the squad, nothing else
        self.assertIn('command("pm squad type new NAME")', js)
        self.assertIn('command("pm squad type accept NAME")', js)

    def test_stylesheet(self):
        from pmtool import board_assets
        self.assertIn("/" + CSS, board_assets.stylesheets())
        css = read(CSS)
        self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b")
        self.assertNotRegex(css, r"rgba?\(|hsla?\(|box-shadow")
        self.assertNotRegex(css, r"font-size:\s*\d")
        self.assertEqual(css.count("{"), css.count("}"))
        touch = css[css.index("@media (pointer: coarse), (max-width: 640px)"):]
        self.assertIn(".sq-new-type { min-height: 44px; }", touch)

    def test_routes(self):
        post = routes.find("POST", "projects/<name>/squads")
        get = routes.find("GET", "projects/<name>/squad-types")
        for r in (post, get):
            self.assertIsNone(r.guard)
            # Creating starts no agent: no network-device agent rule.
            self.assertIsNone(getattr(r.handler, "agent_action", None))
        from pmtool import lan_rules
        self.assertIsNone(lan_rules.loopback_only_route("POST", "projects/<name>/squads"))
        with open(os.path.join(os.path.dirname(squads.__file__), "routes", "squad_create.py"),
                  encoding="utf-8") as f:
            src = f.read()
        self.assertIn("squad_create.create(", src)
        for bad in ("squad_runtime", "squad_reach", "lan_rules", ".start(", "accept("):
            self.assertNotIn(bad, src.split('"""', 2)[2])

    def test_cli_uses_the_same_function(self):
        with open(os.path.join(os.path.dirname(squads.__file__), "squad_cli.py"), encoding="utf-8") as f:
            src = f.read()
        body = src[src.index("def cmd_squad_add"):src.index("def cmd_squad_list")]
        self.assertIn("squad_create.create(", body)
        self.assertNotIn("add_squad(", body)


# ---------------------------------------------------------------- node

RUN = r"""
import * as w from "./squad-new-words.mjs";
const types = JSON.parse(process.argv[2]);
const out = {};
out.slugs = ["Docs Team", "  grant_writing!! ", "!!!", "a".repeat(60), "docs"].map(w.slug);
out.notes = ["Docs Team", "docs", "", "!!!"].map(w.nameNote);
out.scope = w.parseScope(" docs/**\n\nsrc/app/**, docs/** \n ,grant/*.md");
const p = w.pickable(types);
out.order = p.types.map(t => t.name);
out.waiting = p.waiting;
out.lines = Object.fromEntries(p.types.map(t => [t.name, w.typeLine(t)]));
out.needs = [w.needsLine(types.find(t => t.name === "research"), "My Survey"), w.needsLine(types[0], "x")];
out.suggested = w.suggested(types.find(t => t.name === "writing"));
out.check = [w.check({ name: "", type: "build" }), w.check({ name: "!!", type: "" }), w.check({ name: "ok", type: "qa" })];
out.created = w.createdText({ name: "docs", type: { name: "writing" } });
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node is not installed")
class SquadNewWordsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp, True)
        words = read("squad-new-words.js").replace('"/squad-type-words.js"', '"./squad-type-words.mjs"')
        for name, text in (("squad-new-words.mjs", words), ("squad-type-words.mjs", read("squad-type-words.js")),
                           ("run.mjs", RUN)):
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        types, _ = squad_types.load_all(None)
        rows = [dict(squad_types.summary(t), usable=True) for t in types.values()]
        rows.append({"name": "grant", "built_in": False, "origin": "user", "usable": True, "description": "Grants",
                     "delivers": "document", "review": ["user"], "needs": [], "scope": []})
        rows.append({"name": "draft", "built_in": False, "origin": "user", "usable": False})
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs"), json.dumps(rows)], cwd=tmp,
                             capture_output=True, text=True, timeout=60)
        if res.returncode:
            raise AssertionError(res.stderr)
        cls.out = json.loads(res.stdout)

    def test_names_as_pm_makes_them(self):
        for text, got in zip(["Docs Team", "  grant_writing!! ", "!!!", "a" * 60, "docs"], self.out["slugs"]):
            self.assertEqual(got, db.slugify(text), text)
        self.assertEqual(self.out["notes"], ["It will be called docs-team.", "", "", ""])

    def test_paths(self):
        self.assertEqual(self.out["scope"], ["docs/**", "src/app/**", "grant/*.md"])
        self.assertEqual(self.out["suggested"], "docs/**")

    def test_picker(self):
        self.assertEqual(self.out["order"], ["build", "writing", "research", "design", "qa", "grant"])
        self.assertEqual(self.out["waiting"], ["draft"])
        lines = self.out["lines"]
        self.assertEqual(lines["writing"], "Writes a document people will read: a draft against a brief, a review by "
                         "someone else, a final copy the user accepts. Delivers a document, reviewed by its Done "
                         "when checklist, a second worker and you.")
        self.assertTrue(lines["build"].endswith("Delivers a branch, merged when it passes, reviewed by the "
                                                "project's tests."), lines["build"])
        self.assertEqual(lines["grant"], "Grants. Delivers a document, reviewed by you.")
        self.assertEqual(self.out["needs"][0], "It asks for web access: grant it in a terminal with pm squad grant "
                         "my-survey web before its lead starts.")
        self.assertEqual(self.out["needs"][1], "")

    def test_checks(self):
        self.assertEqual(self.out["check"], [{"name": "Give the squad a name."},
                                             {"name": "A name needs at least one letter or digit, for example docs "
                                                      "or grant-writing.", "type": "Pick a type."}, {}])
        self.assertEqual(self.out["created"], "Squad docs created, type writing. Its lead hasn't started: start it "
                                              "when you are ready.")


# ---------------------------------------------------------------- the routes

class _Served(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.dbfile = os.path.join(self.tmp, "pm.db")
        env = mock.patch.dict(os.environ, {"PM_DB": self.dbfile, "PM_HOME": os.path.join(self.tmp, "home"),
                                           "PM_NO_PLUGINS": "1",
                                           "PM_CLAUDE_BIN": os.path.join(self.tmp, "no-claude")})
        env.start()
        self.addCleanup(env.stop)
        conn = db.connect(self.dbfile)
        db.upsert_project(conn, "alpha")
        self.grant = user_type("grant")
        squad_grants.accept(conn, "alpha", self.grant)
        user_type("draft", GRANT.replace("Writes a grant", "Drafts a grant"))   # not accepted
        conn.close()
        self.srv = server.BoardServer("127.0.0.1", 0, db_path=self.dbfile)
        self.srv.quiet = True
        th = threading.Thread(target=self.srv.serve_forever, args=(0.05,), daemon=True)
        th.start()
        self.addCleanup(lambda: (self.srv.shutdown(), self.srv.server_close(), th.join(5)))

    def call(self, method, path, body=None, token=True, origin=True):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.port, timeout=30)
        self.addCleanup(c.close)
        h = {"Host": "127.0.0.1:%d" % self.srv.port}
        if origin:
            h["Origin"] = "http://127.0.0.1:%d" % self.srv.port
        if token:
            h[server.TOKEN_HEADER] = self.srv.write_token
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        return r.status, json.loads(r.read() or b"null")

    def db(self):
        conn = db.connect(self.dbfile)
        self.addCleanup(conn.close)
        return conn


class SquadNewRouteTest(_Served):
    def test_types_offered(self):
        st, d = self.call("GET", "/api/projects/alpha/squad-types")
        self.assertEqual(st, 200, d)
        got = {t["name"]: t for t in d["types"]}
        self.assertEqual(sorted(got), ["build", "design", "draft", "grant", "qa", "research", "writing"])
        for n in squad_types.BUILTINS:
            self.assertTrue(got[n]["usable"] and got[n]["built_in"], n)
            self.assertEqual(got[n]["acceptance"]["state"], "built in")
        self.assertTrue(got["grant"]["usable"])
        self.assertEqual(got["grant"]["acceptance"]["state"], "accepted")
        self.assertFalse(got["draft"]["usable"])
        self.assertEqual(got["draft"]["acceptance"]["state"], "not accepted")
        self.assertIn("pm squad type accept draft", got["draft"]["problem"])
        self.assertNotIn("path", got["build"])   # where pm is installed: not shown
        self.assertEqual(d["default"], "build")
        self.assertEqual(self.call("GET", "/api/projects/nope/squad-types")[0], 404)

    def test_create_each_type_like_pm_squad_add(self):
        self.srv.repo_hint = repo_template.init_repo(os.path.join(self.tmp, "alpha"))
        for kind in squad_types.BUILTINS + ("grant",):
            with self.subTest(kind=kind):
                st, d = self.call("POST", "/api/projects/alpha/squads", {"name": "Team " + kind, "goal": " Do %s " % kind,
                                                                "scope": [kind + "/**", " ", "docs/*.md"],
                                                                "type": kind})
                self.assertEqual(st, 201, d)
                row = d["squad"]
                self.assertEqual(row["name"], "team-" + kind)
                self.assertEqual(row["type"]["name"], kind)
                self.assertTrue(row["type"]["usable"])
                self.assertIsNone(row["lead_action"])   # nothing under way: not started
                self.assertEqual(row["status"], "idle")
                sq = squads.get_squad(self.db(), "alpha", "team-" + kind)
                self.assertEqual((sq["goal"], sq["scope"], sq["status"], sq["lead_pid"]),
                                 ("Do " + kind, [kind + "/**", "docs/*.md"], "idle", None))
                self.assertEqual(squad_type_use.read(self.db(), "alpha")["types"]["team-" + kind], kind)
        # No type and no paths: what `pm squad add NAME` makes (build, no pref).
        st, d = self.call("POST", "/api/projects/alpha/squads", {"name": "plain"})
        self.assertEqual(st, 201, d)
        self.assertEqual((d["squad"]["type"]["name"], d["squad"]["type"]["default"]), ("build", True))
        evs = [e for e in db.list_events(self.db(), "alpha", limit=500) if e["kind"] == "squad"]
        self.assertEqual(sorted(e["data"]["name"] for e in evs if e["data"]["action"] == "create"),
                         sorted(["plain"] + ["team-" + k for k in squad_types.BUILTINS + ("grant",)]))

    def test_refusals_name_their_field(self):
        self.assertEqual(self.call("POST", "/api/projects/alpha/squads", {"name": "docs", "type": "writing"})[0], 201)
        cases = [
            ({"name": "Docs", "type": "build"}, 409, "name", "There is already a squad called docs in this project."),
            ({"name": "  "}, 400, "name", "Give the squad a name."),
            ({"name": "!!!"}, 400, "name", "A name needs at least one letter or digit, for example docs or "
                                           "grant-writing."),
            ({"name": "x", "type": "nope"}, 400, "type", "There is no squad type called nope. Pick one of the "
                                                         "types listed."),
            ({"name": "x", "type": "Bad Name"}, 400, "type", "There is no squad type called Bad Name. Pick one of "
                                                             "the types listed."),
            ({"name": "x", "type": ""}, 400, "type", "Pick a type."),
            ({"name": "x", "scope": "docs/**"}, 400, "scope", "The paths must be a list of path patterns."),
            ({"name": "x", "scope": ["sk-ant-api03-" + "a" * 90]}, 400, "scope", None),
            ({"name": "x", "goal": 3}, 400, "goal", "The goal must be text."),
            ({"name": "x", "goal": "g" * 2001}, 400, "goal", "The goal is too long: at most 2000 characters."),
        ]
        for body, status, field, text in cases:
            with self.subTest(body=str(body)[:60]):
                st, d = self.call("POST", "/api/projects/alpha/squads", body)
                self.assertEqual((st, d.get("field")), (status, field), d)
                if text:
                    self.assertEqual(d["error"], text)
        st, d = self.call("POST", "/api/projects/alpha/squads", {"name": "x", "type": "draft"})
        self.assertEqual((st, d["field"]), (400, "type"))
        self.assertIn("pm squad type accept draft", d["error"])
        st, d = self.call("POST", "/api/projects/alpha/squads", {"name": "x", "colour": "red"})
        self.assertEqual(st, 400)
        self.assertIn("unknown field(s): colour", d["error"])
        self.assertEqual(self.call("POST", "/api/projects/nope/squads", {"name": "x"})[0], 404)
        self.assertEqual([s["name"] for s in squads.list_squads(self.db(), "alpha")], ["docs"])

    def test_an_archived_name(self):
        from pmtool import squad_archive
        self.assertEqual(self.call("POST", "/api/projects/alpha/squads", {"name": "old"})[0], 201)
        squad_archive.archive(self.db(), "alpha", "old", yes=True)
        st, d = self.call("POST", "/api/projects/alpha/squads", {"name": "old"})
        self.assertEqual((st, d["field"]), (409, "name"))
        self.assertIn("(archived: restore it from the archived squads, or pick another name)", d["error"])

    def test_starts_no_lead(self):
        from pmtool import squad_reach, squad_runtime
        with mock.patch.object(squad_runtime, "_spawn", side_effect=AssertionError("launched")), \
                mock.patch.object(squad_reach, "_spawn_detached", side_effect=AssertionError("woke")):
            st, d = self.call("POST", "/api/projects/alpha/squads", {"name": "quiet", "type": "research"})
        self.assertEqual(st, 201, d)
        self.assertEqual(squads.get_squad(self.db(), "alpha", "quiet")["status"], "idle")

    def test_board_writes_only(self):
        st, _ = self.call("POST", "/api/projects/alpha/squads", {"name": "a"}, token=False)
        self.assertEqual(st, 403)
        st, _ = self.call("POST", "/api/projects/alpha/squads", {"name": "b"}, origin=False, token=False)
        self.assertEqual(st, 403)
        c = http.client.HTTPConnection("127.0.0.1", self.srv.port, timeout=30)
        self.addCleanup(c.close)
        c.request("POST", "/api/projects/alpha/squads", body=b'{"name": "c"}',
                  headers={"Host": "127.0.0.1:%d" % self.srv.port, "Origin": "http://evil.example",
                           "Content-Type": "application/json", server.TOKEN_HEADER: self.srv.write_token})
        self.assertEqual(c.getresponse().status, 403)
        self.assertEqual(squads.list_squads(self.db(), "alpha"), [])


class SquadNewCliSameTest(unittest.TestCase):
    """``create`` refuses in the order ``pm squad add`` always did, with the
    same errors (a ValueError), and names the field."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = mock.patch.dict(os.environ, {"PM_DB": os.path.join(tmp.name, "pm.db"),
                                           "PM_HOME": os.path.join(tmp.name, "home")})
        env.start()
        self.addCleanup(env.stop)
        self.conn = db.connect()
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "p")

    def test_order_and_fields(self):
        with self.assertRaises(squad_create.Refused) as e:   # the type first, as before
            squad_create.create(self.conn, "p", "!!!", type_name="nope")
        self.assertEqual(e.exception.field, "type")
        self.assertIsInstance(e.exception, ValueError)
        with self.assertRaises(squad_create.Refused) as e:
            squad_create.create(self.conn, "p", "!!!")
        self.assertEqual((e.exception.field, str(e.exception)), ("name", "invalid squad name '!!!'"))
        squad_create.create(self.conn, "p", "a")
        with self.assertRaises(squad_create.Refused) as e:
            squad_create.create(self.conn, "p", "A")
        self.assertEqual((e.exception.field, str(e.exception)), ("name", "squad 'a' already exists in project 'p'"))
        with self.assertRaises(squad_create.Refused) as e:
            squad_create.create(self.conn, "p", "b", max_workers=0)
        self.assertIsNone(e.exception.field)
        self.assertIsNone(squads.get_squad(self.conn, "p", "b"))


class SquadNewNetworkTest(unittest.TestCase):
    """Over the network listener (docs/lan.md): like editing tasks, a device
    that logged in may create a squad; one that didn't gets the gate."""

    def test_device(self):
        from tests.test_lan import SECRET_PROJECT, LanCase

        class Case(LanCase):
            def runTest(inner):
                pass
        case = Case()
        case.setUp()
        try:
            resp, _ = case.request("POST", "/api/projects/" + SECRET_PROJECT + "/squads", {"name": "net"},
                                   headers={"Origin": "http://" + case.host})
            self.assertEqual(resp.status, 401)
            c = case.cookie()
            tok = case.page_token(c)
            resp, data = case.request("POST", "/api/projects/" + SECRET_PROJECT + "/squads", {"name": "net", "type": "writing"},
                                      cookie=c, headers={server.TOKEN_HEADER: tok, "Origin": "http://" + case.host})
            self.assertEqual(resp.status, 201, data)
            conn = db.connect()
            try:
                self.assertEqual(squads.get_squad(conn, SECRET_PROJECT, "net")["status"], "idle")
                self.assertEqual([e for e in db.list_events(conn, SECRET_PROJECT, limit=100)
                                  if e["kind"] == "lan_action"], [])   # no agent: nothing to log
            finally:
                conn.close()
        finally:
            case.doCleanups()

