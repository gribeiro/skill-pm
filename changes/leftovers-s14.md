- `pm`'s usage errors (unrecognized arguments, invalid choice, invalid int
  value, ambiguous option; plain and `--json`) no longer repeat a value that
  may be a secret: values the masker masks, values under a flag named like a
  secret (`--password`, `--api-token=`) and random-looking values are shown as
  `[masked]`; flag names, words and slugs stay (`pmtool/usage_mask.py`).
  Other `pm: error:` messages go through the masker too.
