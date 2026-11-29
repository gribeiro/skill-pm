- Secret masking: a generated password after a secret's name is no longer
  kept because part of it looks like something else. Each exception now
  has to read as what it excuses: the next setting of a list
  (`;name=value` with plain values around it), code (names that are
  code's, a call that closes and ends the value), a regex (rising class
  ranges, every piece between its parts judged), a closing quote, a
  dotted name, a path, a template, a URL or an example word; a `%XX` or
  `\xXX` escape no longer shortens a value below 12 characters, and a URL
  password ending at a host and port is judged like any value after a
  name (`pmtool/mask_rules.py`). On seeds it was never tuned on, QA's
  generator keeps 0 of 14,128 values (round 8: 12 of 14,103); of full-ASCII
  values 0.016% are kept, most of them a quoted value under 12 characters
  inside its quotes (`docs/storage.md`, "What masking can't catch").
