section: Fixed
- `pm run start` follows the current host's launch plan and refuses before recording a run if it needs `pm worker launch` or cannot start here. Use `--model NAME` to record an explicit model or `--as-subagent` when the user asks for the session's model. A plain terminal still defaults to the routed model.
