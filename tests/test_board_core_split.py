"""core.js is a facade over state.js, api.js, route.js and poll.js."""
import os
import re
import unittest

from pmtool import server

# Every name core.js exported before the split (board-core-split); the view
# modules import these from "/core.js", so none may go missing (isEscalation
# came later, with needs-you-one-rule; feature/features with
# conflict-free-lists; closedSprints/inClosedSprint with
# board-closed-leftovers).
CORE_EXPORTS = (
    "$", "ALL", "LANES", "LANE_LABEL", "NO_SPRINT", "OWNERS", "PRIORITIES",
    "SPRINT_PREFIX", "STATUS_LABEL", "SUPERVISOR", "ago", "api", "applyRoute",
    "bindVisibility", "boardEl", "byPriorityThenUpdated", "clearNotice",
    "closedSprints", "cssEscape", "el", "enc", "errorText", "eventKind", "eventKindSpec", "feature", "features", "findTask", "go", "hasSquads", "inClosedSprint", "initRoute",
    "isEscalation", "needsProject", "needsYou", "parseRoute", "refresh", "routeUrl",
    "schedule", "setLive", "showNotice", "sprintMatch", "squadLabel",
    "squadRow", "state", "switchProject", "syncUrl", "ui", "when",
)
PARTS = ("state.js", "api.js", "route.js", "poll.js")
REEXPORT_RE = re.compile(r'export\s*\{([^}]*)\}\s*from\s*"([^"]+)";')
IMPORT_RE = re.compile(r'^(?:import\b|export\s*\{)[^;]*?\bfrom\s+"([^"]+)";',
                       re.M | re.S)


def read(name):
    with open(os.path.join(server.STATIC_DIR, name), encoding="utf-8") as f:
        return f.read()


def strip_comments(src):
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"//[^\n]*", "", src)


def own_exports(src):
    names = set(re.findall(r"^export function ([\w$]+)", src, re.M))
    for decl in re.findall(r"^export var ([^;]*)", src, re.M | re.S):
        names.update(re.findall(r"(?:^|,)\s*([\w$]+)\s*=", decl))
    return names


class TestCoreFacade(unittest.TestCase):
    def test_facade_is_only_reexports(self):
        src = strip_comments(read("core.js"))
        self.assertEqual(REEXPORT_RE.sub("", src).strip(), "")
        self.assertTrue(REEXPORT_RE.search(src))

    def test_facade_exports_every_name_it_had(self):
        names = []
        for group, target in REEXPORT_RE.findall(strip_comments(read("core.js"))):
            self.assertIn(target.lstrip("/"), PARTS)
            part = own_exports(read(target.lstrip("/")))
            for name in (n.strip() for n in group.split(",") if n.strip()):
                self.assertNotIn(" as ", name)
                with self.subTest(name=name, source=target):
                    self.assertIn(name, part)
                names.append(name)
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(sorted(names), sorted(CORE_EXPORTS))

    def test_facade_is_tiny_and_parts_stay_small(self):
        self.assertLessEqual(read("core.js").count("\n"), 30)
        for name in PARTS:
            with self.subTest(module=name):
                self.assertLessEqual(read(name).count("\n"), 300)

    def test_parts_import_only_each_other_without_cycles(self):
        graph = {}
        for name in PARTS:
            targets = IMPORT_RE.findall(read(name))
            for t in targets:
                # Same absolute URL as everyone else: one shared instance.
                self.assertRegex(t, r"^/[\w-]+\.js$")
            graph[name] = [t.lstrip("/") for t in targets]
            self.assertLessEqual(set(graph[name]), set(PARTS) - {name})

        def visit(node, path):
            self.assertNotIn(node, path, "import cycle: %r" % (path + [node]))
            for nxt in graph[node]:
                visit(nxt, path + [node])

        for name in PARTS:
            visit(name, [])

    def test_no_module_imports_the_parts_under_another_url(self):
        for name in sorted(os.listdir(server.STATIC_DIR)):
            if not name.endswith(".js"):
                continue
            for t in IMPORT_RE.findall(read(name)):
                with self.subTest(module=name, imports=t):
                    self.assertRegex(t, r"^/[\w-]+\.js$")


if __name__ == "__main__":
    unittest.main()
