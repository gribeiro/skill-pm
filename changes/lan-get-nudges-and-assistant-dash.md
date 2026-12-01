section: Security
- Network devices: a read that settles a run that ended and starts its
  agent again (a request, the roadmap, an Insights question, Needs you)
  now goes through the same rule as the routes that start one,
  and each agent it starts for a device is a `lan_action` event
  (`pmtool/settle_starts.py`). A test walks pmtool's call graph from every
  route to where an agent is launched, so a new route that can start one
  without the rule fails it. The PM assistant, the roadmap's product owner
  and the Insights analyst no longer read a prompt that starts with a dash
  as an option.
