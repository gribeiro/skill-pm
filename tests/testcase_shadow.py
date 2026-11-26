"""Find test classes that shadow a ``unittest.TestCase`` attribute.

A helper named ``fail``, ``run``, ``id``, ``debug`` or ``assertSomething``
on a test class replaces the unittest method of the same name. When the
shadowed name is ``fail``, every failing ``assertEqual``/``assertIn`` in that
class calls the helper instead of raising, so broken assertions pass.

The check walks every ``tests/*.py`` file with ``ast`` (nothing is imported),
finds classes that derive from ``unittest.TestCase`` directly or through a
base class or mixin defined in ``tests/``, and reports each method or class
attribute whose name exists on ``unittest.TestCase``, apart from the hooks
meant to be overridden (``HOOKS``).

Run it on its own to list offenders: ``python3 tests/testcase_shadow.py``.
``tests/test_testcase_shadow.py`` runs the same check as a guard.
"""

import ast
import sys
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent

# Names a TestCase subclass is meant to override.
HOOKS = frozenset({
    "setUp", "tearDown", "setUpClass", "tearDownClass",
    "asyncSetUp", "asyncTearDown",
    "maxDiff", "longMessage", "failureException",
})

ROOTS = frozenset({"TestCase", "IsolatedAsyncioTestCase"})

SHADOWABLE = frozenset(
    name for name in dir(unittest.IsolatedAsyncioTestCase)
    if not (name.startswith("__") and name.endswith("__"))
) - HOOKS


def _base_name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _defined_names(cls):
    for item in cls.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield item.name, item.lineno
        elif isinstance(item, ast.Assign):
            for target in item.targets:
                if isinstance(target, ast.Name):
                    yield target.id, item.lineno
        elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
            yield item.target.id, item.lineno


def find_shadowing(root=TESTS):
    """Return sorted ``(file, line, class, name)`` tuples for every shadow."""
    classes = {}  # class name -> list of (path, ClassDef)
    for path in sorted(Path(root).glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                classes.setdefault(node.name, []).append((path, node))

    def bases(name):
        return {b for _, node in classes.get(name, ())
                for b in map(_base_name, node.bases) if b}

    # Classes that are TestCases, transitively through local base classes.
    cases = set()
    changed = True
    while changed:
        changed = False
        for name in classes:
            if name not in cases and bases(name) & (ROOTS | cases):
                cases.add(name)
                changed = True

    # Plus every local class in their base chains (mixins included).
    checked = set(cases)
    todo = list(cases)
    while todo:
        for base in bases(todo.pop()):
            if base in classes and base not in checked:
                checked.add(base)
                todo.append(base)

    found = []
    for name in checked:
        for path, node in classes[name]:
            for attr, line in _defined_names(node):
                if attr in SHADOWABLE:
                    found.append((path.name, line, name, attr))
    return sorted(found)


def main():
    found = find_shadowing()
    for path, line, cls, attr in found:
        print(f"tests/{path}:{line}: {cls}.{attr} shadows unittest.TestCase.{attr}")
    print(f"{len(found)} shadowing definition(s)")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
