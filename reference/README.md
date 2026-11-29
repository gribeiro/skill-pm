# Reference fragments

README_AGENTS.md's shared tables and lists are generated from the files in
this folder, so that parallel branches never edit the same lines. Don't
edit a generated region of README_AGENTS.md (it starts with a
`<!-- generated: REGION ... -->` line); add a file here instead,
`reference/<task-slug>.md`, with your rows for every region they belong to:

```
## runs-and-stats.commands

415 | `pm run widget SLUG` | what it does, in one cell |

## json-api.routes

1035 | `GET /api/widgets/<project>` | `{widgets: [...]}`: what it returns |

## docs.list

215 - `docs/widgets.md`: what the widget feature decided and why.
```

- `## REGION` names a region; `scripts/reference.py --list` lists them all
  (the `.commands` table and `.notes` list of each "The `pm` CLI" section,
  `what-it-shows.list`, `keyboard-shortcuts.list`, `settings.list`,
  `json-api.routes`, `development.list`, `docs.list`).
- An entry is a sort key, one space, then the line exactly as
  README_AGENTS.md shows it (a `| ... |` row in a table, a `- ` item in a
  list); indented lines under an item belong to it. Leave a blank line
  between entries.
- A region's lines are sorted by key (as a number), then fragment file
  name, then place in the file. The rows that were there before have keys
  10, 20, 30...; pick a key between the two rows yours goes between
  (`scripts/reference.py --list REGION` shows them, `415.5` is fine too).
  Two branches that pick the same key still merge: file names break ties.
- To change or remove a row that exists, edit it where it is (each
  section's rows are in `reference/<section>.md`, e.g. `runs-and-stats.md`;
  `grep -rn` finds it).
- Prose (paragraphs, and the lists that aren't regions) stays in
  README_AGENTS.md: edit it there.

`scripts/check.sh` runs `scripts/reference.py --check`: it fails on a
fragment it can't read, a line in a region twice, or a region edited by
hand, and passes when README_AGENTS.md is only behind its fragments. On a
feature branch leave README_AGENTS.md behind: `pm merge` regenerates it on
the base branch (project pref `merge.regenerate`), and anyone can with
`scripts/reference.py --write` there. Tests that check README_AGENTS.md's
text read `reference.agents_text()` (`scripts/reference.py`), the generated
text, so they see your rows before the file is regenerated.
