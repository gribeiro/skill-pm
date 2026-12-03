## development.list

145 - **`scripts/tui_shots.py OUT_DIR [--depth true|256|8|none ...] [--background dark|light ...] [--only NAME ...] [--unknown] [--html-only]`** renders every `pm tui` screen of the demo project with the real render code at each colour depth, over a dark and a light terminal, and screenshots it with headless Chrome, to judge the terminal app's colours by eye ([docs/tui.md](docs/tui.md)). Use a temp `PM_HOME`. It is not part of `scripts/check.sh`.

## docs.list

247 - `docs/tui.md`: the terminal app's keys, supported actions, SSH setup and colour settings, with a recorded keyboard walkthrough.

248 - `docs/tui-proof/` records the same keyboard round at 80 × 24 and 160 × 45, with 256 colours and with colour off.
