- Logo files from the tokens: `scripts/logo.py` holds the mark's and the
  wordmark's shapes once and generates `favicon.svg`, `logo.svg`,
  `logo-light.svg` and `logo-dark.svg` from the `--accent`, `--accent-fg`
  and `--fg` tokens in `app.css` (`--write`); `--check`, a new
  `scripts/check.sh` step, fails with the differing colours or shapes when
  a committed file is not its output.
