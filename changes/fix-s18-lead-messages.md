- Squad messages reach a running lead once: several `pm` commands at once
  no longer all show the same message (one claims it, the others say it is
  being shown elsewhere), and a command whose output never got out (a
  closed pipe) leaves it unread instead of losing it; a claim that was
  never confirmed shows the message again, marked "(shown again: ...)".
  Wake and launch prompts claim their messages the same way
  (`pmtool/squad_claim.py`, docs/squad-messages.md 12.1).
- A wake whose resumed lead stops at its budget or turn cap before a turn
  says the cap and how to raise it; a wake that dies at Python start-up
  quotes Python's error line.
- `pm squad say` to a squad never launched says its first prompt will
  carry the message; `pm squad thread` ends with `Lead: not started`.
