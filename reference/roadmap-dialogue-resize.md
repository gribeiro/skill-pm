## keyboard-shortcuts.list

115 - **Roadmap dialogue width** (from 1024 px, on the divider between the goals and the dialogue): `←`/`→` make the dialogue wider or narrower by 16 px (with `Shift`, 64 px); `Home` or `Enter` put the dialogue back to its default width (so does a double-click on the divider); `End` makes the dialogue as wide as it goes.

## what-it-shows.list

182 - **The Roadmap's dialogue width** (from 1024 px): drag the divider between the goals and the dialogue, or use its keys, to make the dialogue wider or narrower; it stays between 320 px and what leaves the goals 480 px, and is kept in this browser (localStorage `pm-roadmap-dialogue-width`), shown clamped when the window is too narrow for it; a double-click resets it. Below 1024 px the dialogue sits under the goals at full width, with no divider. Code: `static/roadmap-resize.js`, `css/808-roadmap-resize.css`.
