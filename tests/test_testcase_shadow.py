"""Guard: no test class in tests/ shadows a unittest.TestCase method.

A helper named ``fail`` on a test class once made every failing assertion in
that class pass silently (assertEqual calls ``self.fail(msg)``). The check
itself lives in ``tests/testcase_shadow.py``.
"""

import tempfile
import textwrap
import unittest
from pathlib import Path

import testcase_shadow


class TestCaseShadowTest(unittest.TestCase):
    def test_no_test_class_shadows_testcase(self):
        found = testcase_shadow.find_shadowing()
        self.assertEqual(found, [], "\n".join(
            "tests/%s:%d: %s.%s shadows unittest.TestCase.%s; rename it"
            % (path, line, cls, attr, attr)
            for path, line, cls, attr in found))

    def test_check_finds_shadows_through_bases_and_mixins(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "helpers.py").write_text(textwrap.dedent("""
                import unittest

                class Mixin:
                    def assertTrue(self, x): pass
                    def debug(self): pass

                class Base(unittest.TestCase):
                    def fail(self, *argv): pass
                    def setUp(self): pass

                class Unrelated:
                    def run(self): pass
            """))
            (root / "test_x.py").write_text(textwrap.dedent("""
                from unittest import TestCase, IsolatedAsyncioTestCase
                from helpers import Base, Mixin

                class Direct(TestCase):
                    maxDiff = None
                    id = "x"
                    def tearDownClass(cls): pass
                    def helper(self): pass

                class Through(Mixin, Base):
                    def run(self, result=None): pass

                class Async(IsolatedAsyncioTestCase):
                    def asyncSetUp(self): pass
                    async def assertEqual(self, a, b): pass
            """))
            found = testcase_shadow.find_shadowing(root)
        self.assertEqual(
            [(cls, attr) for _, _, cls, attr in found],
            [("Mixin", "assertTrue"), ("Mixin", "debug"), ("Base", "fail"),
             ("Direct", "id"), ("Through", "run"), ("Async", "assertEqual")])

    def test_hooks_are_allowed(self):
        for name in ("setUp", "tearDown", "setUpClass", "tearDownClass",
                     "asyncSetUp", "asyncTearDown", "maxDiff"):
            self.assertNotIn(name, testcase_shadow.SHADOWABLE)
        for name in ("fail", "run", "debug", "id", "assertEqual",
                     "addCleanup", "subTest", "skipTest"):
            self.assertIn(name, testcase_shadow.SHADOWABLE)


if __name__ == "__main__":
    unittest.main()
