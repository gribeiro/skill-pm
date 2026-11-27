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
- More password names and flags are recognised: a number or camelCase
  word after the secret word (`PASSWORD2=`, `passwordValue=`,
  `apiKeyProd=`, `secretString=`), `api.key=` (Spring properties),
  single-dash flags (`keytool -storepass`, `-keypass`), `curl -u
  user:password`, `.netrc` lines (`login deploy password ...`) and
  `password<TAB>value`.
- Identifiers (slugs, labels, project names on `pm project rename`, squad
  lead session ids...) holding an AWS key id joined to other characters
  (`team_akia...`, `xakia...`, `akia...2`) are refused, in either case.
- More password forms are masked: a subscript (`os.environ["DB_PASSWORD"]
  = "..."`, `$config['password'] = '...'`), a call's arguments
  (`define('DB_PASSWORD', '...')`, `setdefault("API_KEY", "...")`) and a
  blank before a quoted value (`#define API_KEY "..."`, `ENV PASSWORD
  "..."`, SQL `WITH PASSWORD '...'`). Fewer ordinary values are masked by
  mistake: an invisible character inside a date or a dotted name no
  longer makes it look random, and code or a path after an `api-key` name
  is kept.
