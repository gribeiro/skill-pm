section: Fixed
- Stop QA helpers when their test process dies and preserve the deadline on QA board servers.
- Require a readable process check before reporting QA helpers gone, and use monotonic clocks for QA wait timing.
- Wait for the new document during QA board navigation and retain the cause in home-test failure summaries.
