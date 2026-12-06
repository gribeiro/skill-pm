# QA suites: what each one covers (STARTER)

**A starter for the QA squad to maintain.** It was written once by a
product task from the module file names only; the QA squad owns it from
now on: correct it, fill in the empty Covers cells, add a row for each new
suite.

`pm qa plan` (and `pm sprint close` with QA on) reads this table to write
each sprint's QA brief: a suite runs when a path one of the sprint's
merges changed matches its Covers cell (or a delivered task has a
`label:NAME` it lists); every other suite is listed in the brief as not
run. A suite whose Covers cell is empty never runs in a sprint's QA, only
in the full regression of a release (`pm qa plan --full`).

Covers: comma-separated path globs from the repository root (`*` also
crosses `/`; a plain folder covers what is under it) or `label:NAME`.
Don't put a `|` inside a cell. Browser suites need `PM_BROWSER_TESTS=1`;
see `tests/qa/README.md` for what each module needs.

| Suite | Run with | Covers |
|---|---|---|
| board-core | `python3 -m unittest discover -s tests/qa -t . -p test_board_core.py` |  |
| board-kb-s16 | `python3 -m unittest discover -s tests/qa -t . -p test_board_kb_s16.py` | pmtool/static/kb-* |
| board-pages | `python3 -m unittest discover -s tests/qa -t . -p test_board_pages.py` |  |
| board-pages-s10 | `python3 -m unittest discover -s tests/qa -t . -p test_board_pages_s10.py` |  |
| board-pages-s11 | `python3 -m unittest discover -s tests/qa -t . -p test_board_pages_s11.py` |  |
| board-pages-s12 | `python3 -m unittest discover -s tests/qa -t . -p test_board_pages_s12.py` |  |
| board-s10 | `python3 -m unittest discover -s tests/qa -t . -p test_board_s10.py` |  |
| board-s11 | `python3 -m unittest discover -s tests/qa -t . -p test_board_s11.py` |  |
| board-s12 | `python3 -m unittest discover -s tests/qa -t . -p test_board_s12.py` |  |
| board-s13 | `python3 -m unittest discover -s tests/qa -t . -p test_board_s13.py` |  |
| board-s14 | `python3 -m unittest discover -s tests/qa -t . -p test_board_s14.py` |  |
| board-s18 | `python3 -m unittest discover -s tests/qa -t . -p test_board_s18.py` |  |
| board-scroll-bottom | `python3 -m unittest discover -s tests/qa -t . -p test_board_scroll_bottom.py` |  |
| board-themes-s15 | `python3 -m unittest discover -s tests/qa -t . -p test_board_themes_s15.py` | pmtool/themes.py, pmtool/static/theme*, pmtool/static/themes |
| cli-s15 | `python3 -m unittest discover -s tests/qa -t . -p test_cli_s15.py` |  |
| cli-sprint10 | `python3 -m unittest discover -s tests/qa -t . -p test_cli_sprint10.py` |  |
| cli-sprint11 | `python3 -m unittest discover -s tests/qa -t . -p test_cli_sprint11.py` |  |
| cli-sprint12 | `python3 -m unittest discover -s tests/qa -t . -p test_cli_sprint12.py` |  |
| cli-sprint13 | `python3 -m unittest discover -s tests/qa -t . -p test_cli_sprint13.py` |  |
| cli-sprint14 | `python3 -m unittest discover -s tests/qa -t . -p test_cli_sprint14.py` |  |
| cli-sprint9 | `python3 -m unittest discover -s tests/qa -t . -p test_cli_sprint9.py` |  |
| guard-server-s18 | `python3 -m unittest discover -s tests/qa -t . -p test_guard_server_s18.py` |  |
| hosts-s14 | `python3 -m unittest discover -s tests/qa -t . -p test_hosts_s14.py` | pmtool/hosts*, pmtool/routes/hosts.py |
| insights-s24 | `PM_BROWSER_TESTS=1 python3 -m unittest -v tests.qa.test_sprint24_insights` | docs/design/mocks/insights, docs/design/mocks/insights-2, pmtool/insights_run.py, pmtool/static/insights-run.js, pmtool/static/insights.js |
| kb-s16 | `python3 -m unittest discover -s tests/qa -t . -p test_kb_s16.py` | pmtool/kb*, pmtool/static/kb-* |
| nudges-s18 | `python3 -m unittest discover -s tests/qa -t . -p test_nudges_s18.py` |  |
| roadmap-s18 | `python3 -m unittest discover -s tests/qa -t . -p test_roadmap_s18.py` | pmtool/roadmap*, pmtool/routes/roadmap*, pmtool/static/roadmap* |
| security-s11 | `python3 -m unittest discover -s tests/qa -t . -p test_security_s11.py` |  |
| security-s12 | `python3 -m unittest discover -s tests/qa -t . -p test_security_s12.py` |  |
| security-s13 | `python3 -m unittest discover -s tests/qa -t . -p test_security_s13.py` |  |
| security-s14 | `python3 -m unittest discover -s tests/qa -t . -p test_security_s14.py` |  |
| security-s15 | `python3 -m unittest discover -s tests/qa -t . -p test_security_s15.py` |  |
| security-s18 | `python3 -m unittest discover -s tests/qa -t . -p test_security_s18.py` |  |
| standalone-s15 | `python3 -m unittest discover -s tests/qa -t . -p test_standalone_s15.py` |  |
