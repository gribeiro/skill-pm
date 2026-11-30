section: Fixed
- `./install.sh` no longer makes a git worktree's unmerged code the
  installed app: run from a linked worktree it refuses and changes
  nothing, saying to run it in the main clone (or `--force` if you mean
  it). When an agent runs it, it refuses to install from a worktree, to
  move an install that points at another clone, or to uninstall, whatever
  the flags; a first install, or running it again in the installed clone,
  still works. Moving the install between full clones says so first.
- `./install.sh --uninstall` removes only the links that point at the
  clone it runs from, as its help always said; run from another checkout
  it leaves `~/.skillpm/app` and the host links and says which and why.
