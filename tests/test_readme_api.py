"""README_AGENTS.md's JSON API table agrees with the route registry
(``pmtool.routes.table()``): every registered route has a row (or is in
:data:`UNDOCUMENTED`, with why), and every row names a registered route or
a built-in plugin's route (``pmtool/plugins/builtin/*/pm-plugin.json``).

How a row's first cell names routes: each `` `METHOD /api/path` `` (query
left out); a later `` `.../rest` `` in the same cell is relative to the
cell's last full path: it continues from that path's own segment when
``rest`` starts with one (``.../<sprint>/<id>`` after ``.../<sprint>``),
else replaces its last segment when that is a word (``.../snooze`` after
``/api/inbox/read``), else is appended (``.../close`` after
``.../<id>``); `` `...` `` alone is that path again, and a code span without
a method keeps the previous one. A path ending in ``/...`` stands for any
depth under it (``/api/x/<plugin>/...``).
"""
import glob
import json
import os
import re
import sys
import unittest

from pmtool import routes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import reference  # noqa: E402
METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")

# Registered routes the table leaves out on purpose: (method, path): why.
UNDOCUMENTED = {}


def api_rows(text):
    """``[(line, method, segments)]`` for every route README_AGENTS.md's JSON API
    table names."""
    start = text.index("\n### JSON API")
    end = text.index("\n## ", start + 1)
    out = []
    first = text[:start].count("\n") + 2
    for n, line in enumerate(text[start:end].splitlines(), first):
        if not line.startswith("| `"):
            continue
        cell = re.split(r"(?<!\\)\|", line)[1]
        method, base = None, None
        for code in re.findall(r"`([^`]+)`", cell):
            m = re.match(r"(?:(%s) )?(\S+)$" % "|".join(METHODS), code)
            if not m:
                continue
            method = m.group(1) or method
            path = m.group(2).split("?")[0]
            if path.startswith("/api/"):
                segs = path[len("/api/"):].strip("/").split("/")
                base = segs
            elif path.startswith("...") and base is not None:
                rest = [s for s in path[3:].split("/") if s]
                prefix = base
                if rest and rest[0] in base:
                    prefix = base[:len(base) - base[::-1].index(rest[0]) - 1]
                elif rest and not base[-1].startswith("<"):
                    prefix = base[:-1]
                segs = prefix + rest
            else:
                continue
            out.append((n, method, tuple(segs)))
    return out


def shape(segs):
    return tuple("<>" if s.startswith(("<", "{")) else s for s in segs)


def covers(doc, segs):
    """Whether documented segments ``doc`` name the route ``segs``."""
    if doc and doc[-1] == "...":
        head = doc[:-1]
        return len(segs) >= len(head) and shape(segs[:len(head)]) == \
            shape(head) and all(s.startswith("<") for s in segs[len(head):])
    return shape(doc) == shape(segs)


def plugin_routes():
    """``{(method, shape)}`` of the built-in plugins' routes, under
    ``x/<name>/``."""
    out = set()
    for p in glob.glob(os.path.join(ROOT, "pmtool", "plugins", "builtin",
                                    "*", "pm-plugin.json")):
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        for r in (d.get("provides") or {}).get("routes") or ():
            segs = ["x", d["name"]] + [s for s in r["path"].split("/") if s]
            out.add((r["method"].upper(), shape(segs)))
    return out


class ReadmeApiTable(unittest.TestCase):
    def setUp(self):
        # As generated from reference/ (the table is the json-api.routes
        # region), so a branch's own rows count before regeneration.
        self.rows = api_rows(reference.agents_text(ROOT))
        self.assertGreater(len(self.rows), 50)

    def test_every_registered_route_has_a_row(self):
        missing = []
        for r in routes.table():
            if (r.method, r.path) in UNDOCUMENTED:
                continue
            segs = tuple(r.path.split("/"))
            if not any(m == r.method and covers(doc, segs)
                       for _, m, doc in self.rows):
                missing.append("%s /api/%s" % (r.method, r.path))
        self.assertEqual(missing, [], "routes missing from README_AGENTS.md's JSON "
                         "API table (add a row, or to UNDOCUMENTED with why)")

    def test_every_row_is_a_route(self):
        plugins = plugin_routes()
        self.assertIn(("GET", ("x", "burnup")), plugins)
        table = [(r.method, tuple(r.path.split("/"))) for r in routes.table()]
        stale = []
        for n, m, doc in self.rows:
            if doc[0] == "x" and doc[-1] != "...":
                if (m, shape(doc)) not in plugins:
                    stale.append("line %d: %s /api/%s" % (n, m, "/".join(doc)))
            elif not any(m == tm and covers(doc, segs) for tm, segs in table):
                stale.append("line %d: %s /api/%s" % (n, m, "/".join(doc)))
        self.assertEqual(stale, [], "README_AGENTS.md's JSON API table names "
                         "routes that don't exist")

    def test_undocumented_routes_exist(self):
        have = {(r.method, r.path) for r in routes.table()}
        self.assertEqual(set(UNDOCUMENTED) - have, set())

    def test_cell_parser(self):
        rows = api_rows(
            "\n### JSON API\n\n"
            "| `POST /api/a/<p>/<id>` / `.../close` / `DELETE ...` | x |\n"
            "| `POST /api/b/read` / `.../snooze` | x |\n"
            "| `POST /api/c/<p>/<s>` / `GET .../<s>/<id>` | x |\n"
            "| `GET /api/x/<plugin>/...` / `PUT ...` | x |\n"
            "\n## Next\n")
        self.assertEqual([(m, "/".join(s)) for _, m, s in rows], [
            ("POST", "a/<p>/<id>"), ("POST", "a/<p>/<id>/close"),
            ("DELETE", "a/<p>/<id>"), ("POST", "b/read"),
            ("POST", "b/snooze"), ("POST", "c/<p>/<s>"),
            ("GET", "c/<p>/<s>/<id>"), ("GET", "x/<plugin>/..."),
            ("PUT", "x/<plugin>/...")])
        self.assertTrue(covers(("x", "<plugin>", "..."),
                               ("x", "<plugin>", "<p1>", "<p2>")))
        self.assertFalse(covers(("x", "<plugin>", "..."), ("y", "<a>")))


if __name__ == "__main__":
    unittest.main()
