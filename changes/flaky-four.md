section: Fixed
- A squad lead woken by a message that stops before its first turn (at
  its budget or turn cap) is said in the thread again, and its messages
  stay unread, also when it ends before the wake has recorded it. Its
  after-run wake could run while the wake that started it was still
  writing the run and moving the lead's read mark (much more likely on a
  busy machine): it then found no run, or a mark not yet moved, and said
  nothing, so the thread stayed silent and the lead's messages counted as
  read though it never saw them. The after-run wake now waits while
  another live pm process holds the squad's launch claim
  (`pmtool/squad_reach.py`, docs/squad-messages.md 12.4). This was the
  flaky `test_squad_lead_delivery` failure ("timed out waiting for the
  after-run notice").
- A request sent in the same second as the PM session's last check no
  longer counts as seen by it: the board dropped the "A PM session is
  running ... and reads this at its next check" line for it, as if the PM
  had read it, though both times are whole seconds and the check may have
  come first. Only a check in a later second counts now
  (`static/request-wait.js`). This was the flaky `test_pm_presence`
  failure ("'' != 'A PM session is running ...'").
