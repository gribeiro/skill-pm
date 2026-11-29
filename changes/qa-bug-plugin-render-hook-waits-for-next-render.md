- Plugins: a `board.onRender` hook added after the board rendered (as from a
  plugin's `mount()`) now runs once at once for the board already drawn, so a
  plugin's panel or header button no longer waits up to 35 s for the next
  render on a quiet project (`static/plugins.js`).
