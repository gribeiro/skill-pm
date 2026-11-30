- Squads page as rows: one row per squad, by name, with the lead's state in a word and since when
  ("Waiting for you", "Has work again", "Ended early", "Running", "Can't check now", ...), one
  sentence of what the lead does or needs, the active sprint's progress ("2 of 5 done", no bar when
  the squad has no task in it), a quiet "Last active 2 h ago, $38 so far", and the page head's
  sentence naming the squads that need you (docs/design/squads.md; `static/squad-state.js`,
  `static/squads.js`, `css/876-squads-list.css`).
- Start, Resume and Stop a squad's lead from its row: Start and Resume in one click ("Starting…",
  then the row follows the lead until it runs), Stop with a confirm in place; what came of it, or a
  refusal with the command that fixes it, shows under the actions, and a lead stopped at its budget
  or turn cap shows the command that raises it, with Copy (`static/squad-lead-actions.js`,
  `static/squad-stop-confirm.js`). The lead's question is the row's state, with Answer; unread stays
  on Messages. With no squads the page says "No squads yet", with Ask the PM about squads.
