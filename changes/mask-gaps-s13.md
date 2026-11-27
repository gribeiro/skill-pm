- Secret masking reads past control characters (C0 controls, DEL and C1
  controls other than tab, line feed, vertical tab, form feed and carriage
  return) inside a key, as it already did for invisible format characters.
- `whsec_` webhook secrets in base64 (Svix format, used by Clerk, Resend
  and others: `+`, `/` and `=` padding) are masked whole.
- URL passwords are masked when they hold an unencoded `#`, `?`, `[` or
  `]`, when the user name is empty (`redis://:password@host`) or an e-mail
  address, and when the host is an IPv6 address (`@[2001:db8::10]:5432`).
- Password assignments inside escaped JSON (a JSON string inside JSON or a
  log line: `{\"password\":\"...\"}`, AWS `SecretString`, two levels of
  escaping) are masked, and a quoted value is read to its closing quote,
  escapes honoured.
- A quoted password holding `&`, `;`, `,`, `|`, brackets or a blank is
  masked whole, and string-literal forms are read as values: triple
  quotes, Python `r""`/`b''`/`f""` prefixes, bash `$'...'`, C# `@"..."`
  and `("...")`. Quoted prose (`password: "see the vault"`) is kept.
