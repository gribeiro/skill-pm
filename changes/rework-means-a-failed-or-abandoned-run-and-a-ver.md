section: Fixed
- Count a task as reworked in delivery stats and Insights only when it has a failed or abandoned run. Sent-back findings quote written failure verdicts.
- Use `pm run finish SLUG --replace-verdict --verdict TEXT` to edit the latest closed run's verdict and record the edit in the event log.
