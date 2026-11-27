"""Saved views and favourites (board-saved-views): the definition keys the
board saves (pmtool/views.py), ``/api/views`` and ``/api/favourites``,
``pm view``, and the board modules (views.js, views-menu.js,
favourites.js) with their hooks into filter.js, display.js and quick.js."""
import json
import re
import unittest

from pmtool import db, views
from tests import board_files
from tests.test_cli import CLITestCase
from tests.test_server import ServerTestCase

DISPLAY = {"v": 1, "layout": "list", "group": "owner", "showEmpty": False,
           "order": "updated", "dir": "desc", "density": "compact",
           "fields": {"slug": True, "time": False}}


class DefinitionTest(unittest.TestCase):
    def test_board_keys(self):
        d = views.clean_definition({"display": DISPLAY, "show_closed": True,
                                    "running": True, "status": ["done"],
                                    "sprint": None})
        self.assertEqual(d["display"], DISPLAY)
        self.assertEqual((d["show_closed"], d["running"], d["sprint"]),
                         (True, True, None))
        for bad in ({"display": []}, {"display": {"nope": "x"}},
                    {"display": {"layout": 3}}, {"display": {"layout": ""}},
                    {"display": {"fields": {"slug": "yes"}}},
                    {"display": {"showEmpty": "no"}}, {"display": {"v": True}},
                    {"show_closed": 1}, {"running": "yes"}):
            with self.assertRaises(ValueError, msg=repr(bad)):
                views.clean_definition(bad)

    def test_builtin_names_are_reserved(self):
        for name in views.BUILTIN_NAMES + ("needs ME", " all  tasks "):
            with self.assertRaises(ValueError, msg=name):
                views.check_view_name(name)
        self.assertEqual(views.check_view_name("  My  P0s "), "My P0s")


class ViewsAPITest(ServerTestCase):
    def call(self, method, path, body=None, status=200):
        resp, data = self.request(method, path, body=body)
        self.assertEqual(resp.status, status, data)
        return json.loads(data)

    def test_views_crud_and_order(self):
        out = self.get("/api/views/alpha")
        self.assertEqual(out["views"], [])
        self.assertEqual(out["builtin"], list(views.BUILTIN_NAMES))
        a = self.post("/api/views/alpha", {"name": "Mine", "definition": {
            "owner": ["you"], "display": DISPLAY}}, status=201)
        b = self.post("/api/views/alpha", {"name": "Bugs", "definition": {
            "labels": ["bug"]}}, status=201)
        self.assertEqual(a["definition"]["display"], DISPLAY)
        err = self.call("POST", "/api/views/alpha",
                        {"name": "Recently done", "definition": {}}, 400)
        self.assertEqual(err["field"], "name")
        err = self.call("POST", "/api/views/alpha",
                        {"name": "Mine", "definition": {}}, 400)
        self.assertEqual(err["field"], "name")
        err = self.call("POST", "/api/views/alpha",
                        {"name": "X", "definition": {"pri": ["P9"]}}, 400)
        self.assertEqual(err["field"], "definition")
        self.call("POST", "/api/views/alpha", {"name": "X", "extra": 1}, 400)
        self.call("POST", "/api/views/nope", {"name": "X"}, 404)

        u = self.call("PUT", "/api/views/alpha/%d" % a["id"],
                      {"name": "Yours", "definition": {"q": "api"}})
        self.assertEqual((u["name"], u["definition"]), ("Yours", {"q": "api"}))
        self.call("PUT", "/api/views/alpha/%d" % a["id"], {"name": "Bugs"}, 400)
        self.call("PUT", "/api/views/alpha/999", {"name": "Z"}, 404)
        self.call("PUT", "/api/views/beta/%d" % a["id"], {"name": "Z"}, 404)

        order = self.call("PUT", "/api/views/alpha/order",
                          {"ids": [b["id"], a["id"]]})
        self.assertEqual([v["name"] for v in order["views"]], ["Bugs", "Yours"])
        self.call("PUT", "/api/views/alpha/order", {"ids": [b["id"], b["id"]]}, 400)
        self.call("PUT", "/api/views/alpha/order", {"ids": [999]}, 404)

        self.post("/api/favourites/alpha", {"kind": "view", "ref": b["id"]},
                  status=201)
        d = self.call("DELETE", "/api/views/alpha/%d" % b["id"])
        self.assertTrue(d["deleted"])
        self.assertEqual(self.get("/api/favourites/alpha")["favourites"], [])
        self.call("DELETE", "/api/views/alpha/%d" % b["id"], status=404)

    def test_writes_have_the_origin_guard(self):
        resp, _ = self.request("POST", "/api/views/alpha",
                               body={"name": "X", "definition": {}},
                               headers={"Origin": "http://evil.example"})
        self.assertEqual(resp.status, 403)
        resp, _ = self.request("POST", "/api/favourites/alpha",
                               body={"kind": "task", "ref": "api"},
                               headers={"Origin": "http://evil.example"})
        self.assertEqual(resp.status, 403)

    def test_favourites(self):
        v = self.post("/api/views/alpha", {"name": "Mine", "definition": {}},
                      status=201)
        self.post("/api/favourites/alpha", {"kind": "task", "ref": "api"},
                  status=201)
        out = self.post("/api/favourites/alpha", {"kind": "view",
                                                  "ref": v["id"]}, status=201)
        self.assertEqual([(f["kind"], f.get("title") or f.get("name"))
                          for f in out["favourites"]],
                         [("task", "Build the API"), ("view", "Mine")])
        self.assertEqual(out["favourites"][0]["status"], "backlog")
        out = self.call("PUT", "/api/favourites/alpha/order", {"items": [
            {"kind": "view", "ref": str(v["id"])}, {"kind": "task", "ref": "api"}]})
        self.assertEqual([f["kind"] for f in out["favourites"]], ["view", "task"])
        self.call("PUT", "/api/favourites/alpha/order",
                  {"items": [{"kind": "task", "ref": "ui"}]}, 404)
        self.call("PUT", "/api/favourites/alpha/order", {"items": ["x"]}, 400)
        self.call("POST", "/api/favourites/alpha", {"kind": "task", "ref": "nope"}, 404)
        self.call("POST", "/api/favourites/alpha", {"kind": "sprint", "ref": "x"}, 400)
        out = self.call("DELETE", "/api/favourites/alpha/task/api")
        self.assertTrue(out["removed"])
        self.assertEqual([f["kind"] for f in out["favourites"]], ["view"])
        self.assertFalse(self.call("DELETE", "/api/favourites/alpha/task/api")["removed"])
        self.call("DELETE", "/api/favourites/alpha/sprint/x", status=404)
        conn = db.connect()
        self.addCleanup(conn.close)
        kinds = [r[0] for r in conn.execute(
            "SELECT kind FROM events WHERE kind LIKE 'favourite_%'")]
        self.assertIn("favourite_move", kinds)
        self.assertIn("favourite_remove", kinds)


class ViewCLITest(CLITestCase):
    P = ("-p", "demo")

    def setUp(self):
        super().setUp()
        self.ok(*self.P, "task", "add", "fix-login", "Fix login")

    def test_add_list_show_delete(self):
        v = self.j(*self.P, "view", "add", "Mine", "--definition",
                   '{"owner": ["you"], "pri": ["P0"]}')
        self.assertEqual(v["definition"], {"owner": ["you"], "pri": ["P0"]})
        self.assertIn("Mine", self.ok(*self.P, "view", "list"))
        rows = self.j(*self.P, "view", "list")["views"]
        self.assertEqual([(r["name"], r["favourite"]) for r in rows], [("Mine", False)])
        self.assertEqual(self.j(*self.P, "view", "show", "Mine")["id"], v["id"])
        self.assertEqual(self.j(*self.P, "view", "show", "#%d" % v["id"])["name"], "Mine")
        self.assertIn("owner: you", self.ok(*self.P, "view", "show", "Mine"))
        _, err = self.pm_fail(*self.P, "view", "add", "Needs me", "--definition", "{}")
        self.assertIn("built-in", err)
        self.pm_fail(*self.P, "view", "add", "X", "--definition", "{nope")
        self.pm_fail(*self.P, "view", "add", "X", "--definition", '{"pri": "P0"}')
        self.pm_fail(*self.P, "view", "show", "Nope")
        self.assertTrue(self.j(*self.P, "view", "delete", "Mine")["deleted"])
        self.assertEqual(self.ok(*self.P, "view", "list").strip(), "no saved views")


class BoardModulesTest(unittest.TestCase):
    def test_features_and_orders(self):
        feats = board_files.features()
        for name, order in (("views", 300), ("views-menu", 301), ("favourites", 302)):
            self.assertIn(name, feats)
            self.assertEqual(feats[name][1], order)
        self.assertIn("render: render", feats["views"][2])
        self.assertIn("onEvents: onEvents", feats["favourites"][2])

    def test_event_kinds_stay_off_the_board(self):
        code = board_files.read("views.js")
        for kind in ("view_add", "view_update", "view_delete",
                     "favourite_add", "favourite_remove"):
            self.assertIn('eventKind("%s", { board: false });' % kind, code)
        feed = board_files.read("feed.js")
        for kind in ("view_add", "view_delete", "favourite_add"):
            self.assertIn('case "%s":' % kind, feed)  # they keep a sentence

    def test_builtins_and_url(self):
        code = board_files.read("views.js")
        for name in views.BUILTIN_NAMES:
            self.assertIn('name: "%s"' % name, code)
        self.assertIn('keep.push("view=" + enc(v.name));', code)
        self.assertIn('keep.push("d=" + tokens(s, r));', code)
        # A view's display options are held, not saved as the user's own.
        self.assertIn("holdDisplay(", code)
        display = board_files.read("display.js")
        self.assertIn("export function holdDisplay(obj)", display)
        self.assertIn("if (persist && !held) schedule();", display)
        self.assertIn("if (!held) cache(state.project, cur);", display)

    def test_hooks_in_shared_modules(self):
        self.assertIn("export function addTaskFilter(spec)", board_files.read("filter.js"))
        self.assertIn("export function setFilterState(f)", board_files.read("filter.js"))
        self.assertIn("export function cardAction(spec)", board_files.read("quick.js"))
        fav = board_files.read("favourites.js")
        self.assertIn('act: "star", hint: "F"', fav)
        self.assertIn("viewStars({", fav)

    def test_ui_text_keys_and_shortcuts(self):
        menu = board_files.read("views-menu.js")
        for text in ("Save current view…", "Manage views", "Update view",
                     "Save as new", '"View: " + v.name', "Save current view"):
            self.assertIn(text, menu)
        self.assertIn('btn.setAttribute("aria-keyshortcuts", "V");', menu)
        self.assertIn("row.prepend(wrap);", menu)  # first in the filter row
        page = board_files.page()
        self.assertIn("Views: switch view", page)
        self.assertIn("Add the task to favourites", page)

    def test_css_is_structural(self):
        css = board_files.read("css/300-board-saved-views.css")
        self.assertIsNone(re.search(r"#[0-9a-fA-F]{3,8}\b|rgb\(|hsl\(", css))
        self.assertIn("min-height: 44px", css)
        self.assertEqual(css.count("{"), css.count("}"))


if __name__ == "__main__":
    unittest.main()
