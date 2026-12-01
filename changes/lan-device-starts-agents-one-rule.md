- Network access (`pm serve --lan`): one rule for what a logged-in device
  may do, in `pmtool/lan_rules.py`. It may start, resume and stop agents
  (squad leads from the Squads page, a message that wakes a stopped lead,
  the roadmap's product owner, the PM assistant, the Insights analyst),
  which spend money and run commands on the computer that runs the board;
  model keys, plugins, the preferred host, QA on or off and updates stay
  on that computer. A device that has not logged in gets nothing. Each
  agent a device starts or stops is a `lan_action` event naming the
  device, shown in the Activity feed, the Inbox ("Done from a device on
  your network") and `pm lan status`. docs/lan.md, the login page,
  Settings > Network and `pm serve --lan` say so.
- `pm squad resume --message=-x`: a message that starts with a dash now
  reaches the lead as a message instead of being read as an option.
- The Inbox words a squad lead started, stopped or resumed from the board
  (`squad_board`) as the Activity feed does.
