section: Fixed
- Give workers a safe command to remove their temporary directories and provide a sweep for stale directories that live processes no longer name.
- Keep all worker directories and report an incomplete process list when the stale sweep cannot read every live command line.
