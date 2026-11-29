- Board design pass 2, consistency: every page (Inbox, Triage, Insights,
  Knowledge, Settings, Roadmap, Squads, plugin pages) opens with one page
  head (`css/820-page-head.css`): 24 px under the header, the title, one
  sentence, the page's actions on the right; a squad's board uses it on its
  crumb, with the squad's goal as the sentence. The Squads summary moved
  from the header row into the Squads page head ("2 squads, 20 open, 40
  done, ..."), so `nav-room.js` has no filler to measure.
- No " · " in page text: facts sit side by side with a gap, or read as a
  sentence with commas ("running, run 1, 12m", "Live, 3m", "1 message, 2
  tool calls, 0 errors", "Bash: scripts/check.sh"); document titles keep
  the dot. Facts in a meta line are read apart by screen readers
  (`static/meta-line.js`). The squad card's escalation list is headed
  "Waiting on the supervisor PM".
- A request waiting on the PM with no PM session running says it once
  (the alert), as approved roadmap goals do. A squad lead that can't be
  woken because its folder is gone no longer says "Your next message
  tries again": the top line says why and points to the notice's fix.
