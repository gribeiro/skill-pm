- Secret masking closes the gaps QA found in Sprint 12: more password
  forms (`DB_PASS=`, `--password=` and `--password value`, `:=`, `=>`,
  backticks, aligned values, `<password>` and `value="..."` in XML,
  `passphrase=`, `signing_key=`, `encryption_key=`, `master_key=`,
  `private-key=`), URL passwords holding an unencoded `/` or `@`, Stripe
  `whsec_` webhook secrets and GitLab `gldt-`/`glrt-` (and other `gl*-`)
  tokens, and keys split by any Unicode default-ignorable character
  (variation selectors, the combining grapheme joiner, Hangul fillers) or
  a combining mark. Dates, times, short SHAs, and SHAs and UUIDs after a
  name such as `token_expires_at`, `secret_id` or `token-refresh` are no
  longer masked. `pm project rename` refuses a name holding a secret, and
  squad lead and request session ids must look like session ids.
