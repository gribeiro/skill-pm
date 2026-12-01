section: Docs
- CONTRIBUTING.md, Styles: stylesheet numbers are three digits from 200 to 998 (a four-digit
  number would sort before a three-digit one), and 999 is kept for
  `tests/test_parallel_features.py`, whose demo features now use it to sort last (they used 900,
  so any real stylesheet numbered 900 or more broke the test). Numbers may repeat, so they never
  run out. `tests/test_stylesheet_numbers.py` checks every stylesheet's number with a message
  that says what to do.
