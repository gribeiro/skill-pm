section: Fixed
- Launched workers close their runs as soon as they exit. A successful worker with new commits hands its task to the PM in Review, even with the board and PM session closed.
- A successful sub-agent finish moves its In progress task to Review unless the user owns it or the PM passes `--no-move`.
