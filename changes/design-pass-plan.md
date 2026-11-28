- Board design pass 2 ([docs/design/pass-2.md](docs/design/pass-2.md)): an
  audit of every surface, the plan and the follow-up list, and the shared
  foundations every theme inherits. Section labels (lane names, Needs you,
  Activity, the task sheet's sections, Insights and Roadmap panels, menu
  and command-menu groups) are sentence case instead of tracked capitals,
  so screen readers no longer get "NEEDS YOU" as a name. Counts, ages and
  stats use the body font with tabular figures; mono is kept for slugs,
  branches, commands and keys. Panels lie flat; only cards you can pick up
  cast a shadow. The sprint bar is the pipeline: thicker, in the lanes'
  order (backlog on the left, Done filling in from the right), and each
  lane head carries its status colour as a 3 px edge, as does the current
  lane tab on a phone (no longer a solid green block). Squad cards say
  "Open board" without an arrow. New optional theme tokens
  `--font-figures`, `--label-caps` (normal or all-small-caps) and
  `--label-tracking`; `scripts/surface_shots.py` takes the before and after
  shots.
