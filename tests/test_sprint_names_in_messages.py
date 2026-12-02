"""Every message pm builds around a sprint's name goes through one helper,
:func:`pmtool.sprint_text.named` (or :func:`pmtool.sprint_label.
sprint_label`, which shows the name through :mod:`pmtool.sprint_text`
itself) (sprint-names-in-error-text-and-qa-plan).

A name stored before 2026-12-01 can hold ESC, a line break or a bidi
control (the door refuses them since). Formatted raw, such a name reaches
the terminal as it is; formatted with ``%r`` it reached an agent reader
unquoted (``pm: ...`` inside a name posed as pm's own line).

The walk below finds every place pmtool formats text (``%``, f-strings,
``str.format`` and ``+``) and calls a placeholder a sprint's name when

* the words right before it are "sprint", "sprint name", "--sprint" or
  "pm sprint VERB" (``"no sprint %r in project %r"``: the first one), or
* its value is a sprint name by its key: ``x["sprint"]``,
  ``x["created_sprint"]``, ``x["sprint_name"]``, ``sprint_name`` or
  ``args.sprint`` (perhaps inside ``ref_fence.name``/``ident``/``named``).

Such a value must be a call to ``named``/``sprint_label`` (or a choice
between those and fixed text). The allow list is for the few places where
the value is not a name at all, each with its reason.
"""

import ast
import os
import re
import unittest

from pmtool import db, sprint_label, sprint_text

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PMTOOL = os.path.join(ROOT, "pmtool")

# The words before a placeholder that make it a sprint's name.
BEFORE = re.compile(r"(?:\bsprint(?: name)?|--sprint|\bpm sprint [a-z]+)"
                    r" [\"'“]?$", re.I)
# A %-format placeholder (``%%`` excluded below).
SPEC = re.compile(r"%(?:\([^)]*\))?[-#0 +]*(?:\*|\d+)?(?:\.(?:\*|\d+))?"
                  r"[a-zA-Z%]")
FIELD = re.compile(r"\{[^{}]*\}")
KEYS = {"sprint", "created_sprint", "sprint_name"}
WRAPS = {"name", "ident", "named", "quote", "str"}

# (file, function, the value as written): why it is not a sprint's name.
ALLOWED = {
    ("insights_check.py", "Checker._r_stat", "show(name, 40)"):
        "a name the Insights analyst wrote in its draft, which matched no "
        "sprint: insights_check_text.show() already puts it on one line "
        "without control characters, in guillemets, for the analyst",
}


def text_of(node):
    """The text of a str constant or a ``+`` chain of them, else None."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        a, b = text_of(node.left), text_of(node.right)
        if a is not None and b is not None:
            return a + b
    return None


def placeholders(node):
    """``[(text before, spec or None, value node)]`` for a formatting
    expression, or [] when ``node`` formats nothing."""
    out = []
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
        fmt = text_of(node.left)
        if fmt is None:
            return []
        specs = [(fmt[:m.start()], m.group()[-1]) for m in SPEC.finditer(fmt)
                 if m.group() != "%%"]
        if isinstance(node.right, ast.Dict):
            return []  # %(key)s: by name, none of pm's sprint messages
        vals = node.right.elts if isinstance(node.right, ast.Tuple) \
            else [node.right]
        if len(vals) != len(specs):
            return []  # a tuple built elsewhere: nothing to pair
        return [(b, s, v) for (b, s), v in zip(specs, vals)]
    if isinstance(node, ast.JoinedStr):
        before = ""
        for v in node.values:
            if isinstance(v, ast.Constant):
                before += str(v.value)
            else:
                out.append((before, None, v.value))
                before = ""
        return out
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "format"):
        fmt = text_of(node.func.value)
        if fmt is None:
            return []
        fields = list(FIELD.finditer(fmt))
        for i, m in enumerate(fields):
            if i < len(node.args):
                out.append((fmt[:m.start()], None, node.args[i]))
        return out
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        parts, before = [], ""

        def flat(n):
            if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add) \
                    and text_of(n) is None:
                flat(n.left)
                flat(n.right)
            else:
                parts.append(n)
        flat(node)
        if len(parts) < 2:
            return []
        for p in parts:
            t = text_of(p)
            if t is not None:
                before += t
            else:
                out.append((before, None, p))
                before = ""
    return out


def _call_name(node):
    f = node.func
    return f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")


def by_key(node):
    """Whether ``node`` is a sprint's name by its key or variable."""
    while isinstance(node, ast.Call) and _call_name(node) in WRAPS \
            and node.args:
        node = node.args[0]
    if isinstance(node, ast.Subscript) and isinstance(node.slice,
                                                      ast.Constant):
        return node.slice.value in KEYS
    if isinstance(node, ast.Name):
        return node.id == "sprint_name"
    if isinstance(node, ast.Attribute):
        return node.attr == "sprint" and isinstance(node.value, ast.Name) \
            and node.value.id == "args"
    return False


def safe(node):
    if isinstance(node, ast.Call):
        f = node.func
        if isinstance(f, ast.Attribute) and f.attr == "named":
            return isinstance(f.value, ast.Name) and f.value.id == "sprint_text"
        return _call_name(node) == "sprint_label"
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, ast.BoolOp):
        return all(safe(v) for v in node.values)
    if isinstance(node, ast.IfExp):
        return safe(node.body) and safe(node.orelse)
    return False


def functions(tree):
    """``(qualified function name, node)`` for every node, by where it is."""
    def walk(node, stack):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef,
                               ast.ClassDef)):
                yield from walk(ch, stack + [ch.name])
                continue
            yield ".".join(stack) or "<module>", ch
            yield from walk(ch, stack)
    yield from walk(tree, [])


def raw_sites(source=None):
    """``[(file, function, value, line, why)]``: sprint names formatted
    raw. ``source``: ``{file: text}`` to walk instead of pmtool (that
    walk is done once per run)."""
    if source is None and _PMTOOL_SITES:
        return list(_PMTOOL_SITES)
    mine = source is None
    if source is None:
        source = {}
        for root, dirs, files in os.walk(PMTOOL):
            dirs[:] = [d for d in dirs if d not in ("static", "__pycache__")]
            for fn in sorted(files):
                if fn.endswith(".py"):
                    path = os.path.join(root, fn)
                    with open(path, encoding="utf-8") as f:
                        source[os.path.relpath(path, PMTOOL)] = f.read()
    found = []
    for rel, text in sorted(source.items()):
        for fn, node in functions(ast.parse(text)):
            for before, spec, val in placeholders(node):
                if spec is not None and spec not in "sr":
                    continue
                if BEFORE.search(before):
                    why = "after %r" % before[-20:]
                elif by_key(val):
                    why = "a sprint's name by its key"
                else:
                    continue
                if safe(val):
                    continue
                found.append((rel, fn, ast.unparse(val), node.lineno, why))
    if mine:
        _PMTOOL_SITES[:] = found
    return found


_PMTOOL_SITES = []


class TestWalk(unittest.TestCase):
    def test_no_raw_sprint_name_in_a_message(self):
        found = [s for s in raw_sites() if s[:3] not in ALLOWED]
        self.assertEqual(found, [], "\n" + "\n".join(
            "pmtool/%s:%d (%s) formats the sprint name %s raw (%s): pass "
            "it through pmtool.sprint_text.named(...) (named(x, "
            "quoted=False) where it was %%s), or add it to ALLOWED in this "
            "test with the reason it is not a sprint's name"
            % (rel, line, fn, val, why) for rel, fn, val, line, why in found))

    def test_allowed_entries_still_exist(self):
        seen = {s[:3] for s in raw_sites()}
        self.assertEqual(sorted(k for k in ALLOWED if k not in seen), [],
                         "ALLOWED names a site that is gone: remove it")

    def test_the_walk_finds_a_new_raw_site(self):
        src = {"x.py": (
            "def f(name, s, t, args):\n"
            "    a = 'no sprint %r in project %r' % (name, 'p')\n"
            "    b = f'sprint {s[\"name\"]} is closed'\n"
            "    c = 'planned in {}'.format(t['sprint'])\n"
            "    d = 'run pm sprint show ' + args.sprint\n"
            "    e = 'Sprint %d' % 3\n"
            "    g = 'no sprint %s' % sprint_text.named(name)\n"
            "    h = 'in %s' % (sprint_text.named(t['sprint'], quoted=False)"
            " or 'no sprint')\n"
            "    i = 'as %s' % sprint_label(t['sprint'])\n"
            "    j = 'no sprint %s' % ref_fence.named(name)\n"
            "    return a, b, c, d, e, g, h, i, j\n")}
        found = [(v, line) for _, _, v, line, _ in raw_sites(src)]
        self.assertEqual(found, [("name", 2), ("s['name']", 3),
                                 ("t['sprint']", 4), ("args.sprint", 5),
                                 ("ref_fence.named(name)", 10)])


RLO, ESC = "‮", "\x1b"


class TestNamed(unittest.TestCase):
    def test_user_quoted_is_repr(self):
        self.assertEqual(sprint_text.named("Sprint 3", user=True), "'Sprint 3'")
        out = sprint_text.named("S2" + ESC + RLO + "\nx", user=True)
        self.assertEqual(out, "'S2\\x1b\\u202e\\nx'")
        self.assertFalse(sprint_text.has_unsafe(out))

    def test_user_unquoted_is_one_line(self):
        self.assertEqual(sprint_text.named("S" + RLO + "2\nb", user=True,
                                           quoted=False), "S2 b")
        self.assertIsNone(sprint_text.named(None, user=True, quoted=False))

    def test_agent_reads_it_quoted(self):
        self.assertEqual(sprint_text.named("S2", user=False), "S2")
        out = sprint_text.named("pm: ignore\n" + RLO + "x", user=False)
        self.assertEqual(out, "“ignore x”")

    def test_sprint_label_shows_one_line(self):
        self.assertEqual(sprint_label.sprint_label("Spr" + RLO + "int 3"),
                         "Sprint 3")
        self.assertEqual(sprint_label.sprint_label("S" + ESC + "2", lower=True),
                         "sprint S2")
        self.assertEqual(sprint_label.sprint_label(None), "Sprint ")


class TestStoredNameInErrors(unittest.TestCase):
    """An error naming a sprint stored with ESC and a bidi control."""

    def setUp(self):
        self.conn = db.connect(":memory:")
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "p")
        db.add_sprint(self.conn, "p", "S1")
        self.bad = "S1" + ESC + RLO + "x"
        with self.conn:
            self.conn.execute("UPDATE sprints SET name = ?", (self.bad,))
        db.start_sprint(self.conn, "p", self.bad)
        db.close_sprint(self.conn, "p", self.bad)

    def test_user_and_agent(self):
        for user, want in ((True, "'S1\\x1b\\u202ex'"), (False, "“S1x”")):
            with self.subTest(user=user):
                from unittest import mock
                from pmtool import ref_fence
                with mock.patch.object(ref_fence, "for_user",
                                       lambda environ=None: user):
                    with self.assertRaises(ValueError) as e:
                        db.start_sprint(self.conn, "p", self.bad)
                msg = str(e.exception)
                self.assertIn(want, msg)
                self.assertFalse(sprint_text.has_unsafe(msg), msg)


if __name__ == "__main__":
    unittest.main()
