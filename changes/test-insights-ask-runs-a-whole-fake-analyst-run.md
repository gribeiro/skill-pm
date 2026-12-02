section: Changed
- Tests: `tests/test_insights_ask.py` makes its finished fake analyst run once per class and copies it into each test (database, launcher state with its paths pointed at the copy, the fake's record; the run's times moved to now) instead of making a whole run in every test's set-up. Same tests and assertions.
