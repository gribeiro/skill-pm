section: Fixed
- Codex runs now show their token counts where pm shows a run's cost: the transcript (`pm run transcript`, the board's task sheet) gets a line such as "Used 20,000 input tokens (15,000 cached), 1,000 output tokens; cost not known for gpt-x", and `pm worker ps` shows the same for the `codex` runner (`tokens` in `--json`). Codex session files and `codex exec --json` logs record tokens, never a cost.
- A cost is shown only when the model registry has a price for the model the run used: the new `options.price` (`{"input", "cached_input", "output"}`, US dollars per million tokens; `pm model update NAME --option 'price={...}'`). pm ships no price and never shows zero for an unknown cost.
- The host trial report's step 11 says "works with limits: tokens recorded, cost not known for MODEL" for Codex runs instead of "none of the transcripts carries a cost".
- Codex `token_usage_record` lines are no longer shown as raw output in a transcript.
