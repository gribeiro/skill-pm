- Secret masking closes the gaps QA found in Sprint 11: AWS secret access
  keys, URL passwords and `?token=` values, `password=` assignments with a
  random-looking value, Stripe, GitLab, Slack app, Google OAuth, npm, PyPI,
  SendGrid, Twilio, DigitalOcean and Hugging Face keys, and two private-key
  body lines alone are masked in task text and transcripts, also when a key
  is split by zero-width or other invisible characters (`pmtool/mask_rules.py`).
  Identifiers (slugs, labels, branch names, sprint, squad, view and model
  names, squad scopes, saved-view filters, model fields, pref keys) that
  hold a secret are refused; pref values are masked; commit subjects in the
  git links and `pm review` are masked when read. Every DB column is
  classified (`pmtool/secret_columns.py`, tested) and `pm doctor secrets`
  scans the new ones.
