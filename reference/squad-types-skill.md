## squad-types.list

10 - **What a type is:** one Markdown file of lead text, worker text and a Done-when checklist, saying what the squad delivers and how its work is reviewed. Built in: `build` (the default), `qa`, `design`, `research`, `writing`; `pm squad type list|show|new` reads and copies them ([docs/squad-types.md](docs/squad-types.md)). `pm squad add|update NAME --type T` sets a squad's.

20 - **The lead:** every launch and resume appends the type's lead text and checklist to the lead's system prompt under `## Squad type: NAME`, framed: it can't widen the lead's tools, scope or limits. A resume after the type or its file changed says so first. `build` adds nothing.

30 - **The workers:** `pm squad type brief --task SLUG` prints the worker text of the task's squad type; the lead puts it in each worker's prompt, and `pm worker launch` adds it by itself.

40 - **Checks:** `pm test`, `pm review`, `pm merge` and `pm squad integrate` run the type's `check` instead of `test_cmd` when it has one; with neither they say "nothing was run", never a pass. `pm review` prints the checklist; the lead answers each item in a comment and sums it up in the run's verdict.

50 - **The user's acceptance:** a type reviewed by `user` merges only after the user's "Merge it" for the branch as it is (the lead moves the task to review owned by you); `--force` doesn't skip it.

60 - **Only the user** accepts a type that isn't built in (`pm squad type accept`) or grants a tool a type asks for (`pm squad grant SQUAD web`; a `research` squad needs it before its first launch). Both refuse agents; the PM asks with `pm task ask`.

70 - **The skill stays generic:** squad-lead mode has one paragraph on the squad's type and names no type's rules; the QA lead's rules are the `qa` type's (`pm squad type show qa`). A project's own rules reach a squad through its tasks' briefs.
