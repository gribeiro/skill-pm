## project-and-tasks.notes

12.5 - In a plain folder the folder's name is the project for reads only: a first write that would create it (`pm task add`, `pm sprint add`, `pm milestone add`, `pm request add`, `pm squad add`, `pm kb add`, `pm kb import`) is refused with one sentence; `pm project set` starts it on purpose, `-p NAME` names another. A repository still creates its project on a first write (docs/plain-folders.md).

12.6 - `pm project init-repo` runs no git hook (`core.hooksPath` off for its git calls), needs the user's name and email set in git (not git's guess from the computer's name), and checks the 50 MB limit on a file's own size, so a decomposed (NFD) name can't skip it.
