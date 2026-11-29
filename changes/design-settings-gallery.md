- Settings and the theme gallery, design pass 2: a theme card's description now ends at
  a whole word with "…" (it could stop mid-word, "ice-…"), comes right under the
  name in the text colour, with the credit under it; screen readers and the
  card's tooltip still get the whole description (`static/theme-gallery.js`).
  Settings > Board starts with Mode (System, Light, Dark), its own field, since the
  header's mode switch is the first thing a crowded header row gives up; then card
  density and the switches; the theme gallery comes last, under a rule, so the
  switches are no longer 22 cards down. Shorter help lines; the mode help no
  longer says "Also in the header". Settings > Project marks the lines that say
  what a switch makes the PM do on its own (Merge without asking, Push after each
  merge, QA at sprint end) with a rule beside them. Settings > Plugins drops the
  "Enabled: yes" fact that repeated the switch, and shows `pm plugin add PATH` as
  a command. `scripts/surface_shots.py gallery` now scrolls to the gallery.
