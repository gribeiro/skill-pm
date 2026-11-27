- Secret masking reads past control characters (C0 controls, DEL and C1
  controls other than tab, line feed, vertical tab, form feed and carriage
  return) inside a key, as it already did for invisible format characters.
- `whsec_` webhook secrets in base64 (Svix format, used by Clerk, Resend
  and others: `+`, `/` and `=` padding) are masked whole.
