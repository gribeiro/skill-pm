## git-review-test-merge-recover-gc.commands

45 | `pm merge --json` on a test failure | `failed_tests: [{test, kind, error}]` (FAIL or ERROR, first error line, up to 50). `flaky: [{test, error}]` appears when a retry passed. Each test-failed drop and single-branch error includes them. `merge_batch` and `merge_failed` store them. Unknown formats fall back to the output tail. |
