section: Fixed
- Tests: three test classes (`test_squad_cli`, `test_squad_runtime`, `test_worker_runtime`) had a `fail()` helper that
  shadowed `unittest.TestCase.fail`, so failing assertions in them passed silently. The helper is now `pfail()`,
  the one stale assertion it hid is fixed, and `tests/test_testcase_shadow.py` fails if any test class in `tests/`
  shadows a `unittest.TestCase` name again (`python3 tests/testcase_shadow.py` lists offenders).
