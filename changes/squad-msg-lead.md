- Squad messages reach the lead: a running lead finds its unread messages,
  fenced, at the head of the commands it runs between tasks (`pm next`,
  `pm status`, `pm run finish`, `pm squad show`, ...; `lead_messages` in
  `--json`); a stopped lead is resumed with them in its prompt by the write
  itself (`pm squad say|answer` and the board start `pm squad wake NAME`
  detached, under the launch claim), and again by its wrapper when a
  message came in as it ended its turn. A wake that fails says so in the
  thread (`notices`, `lead: unreachable`) and leaves the messages unread.
  A lead's open question shows under needs you (`pm status`, `pm orient`,
  the Inbox), and lead messages the PM hasn't read are a `needs_pm` kind
  (`squads`), so `pm request wait` returns for them (docs/squad-messages.md,
  section 12).
