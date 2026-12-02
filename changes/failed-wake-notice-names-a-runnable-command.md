section: Fixed
- A squad thread's notice for a lead that stopped at its cap before reading your messages now gives a
  command you can run as it is, the same one the Squads row's cap note gives: twice the stored cap
  (`pm squad resume web --budget 40` for a $20 cap, `--max-turns 800` for 400 turns) instead of
  `--budget USD` / `--max-turns N`. The board shows it with Copy in the thread too. When the cap's
  value isn't known, neither place shows a placeholder command; they say to resume with a higher
  `--budget` or `--max-turns` (`squad_reach.raise_cap_command`).
