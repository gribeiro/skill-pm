## development.list

145 - **`scripts/tui_shots.py OUT_DIR [--depth true|256|8|none ...] [--background dark|light ...] [--only NAME ...] [--unknown] [--html-only]`** renders every `pm tui` screen of the demo project with the real render code at each colour depth, over a dark and a light terminal, and screenshots it with headless Chrome, to judge the terminal app's colours by eye ([docs/tui.md](docs/tui.md)). Use a temp `PM_HOME`. It is not part of `scripts/check.sh`.

## docs.list

247 - `docs/tui.md`: the terminal app's colours: the board token behind each style word, which board mode the hues come from, how the depth and the background are decided, and how to turn colour off.
