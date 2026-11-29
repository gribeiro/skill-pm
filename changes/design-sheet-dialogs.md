- Board design pass 2, task sheet and dialogs. The task sheet's top block
  is one unit with no rule inside it: Status, Priority, Owner and Sprint,
  then Model and Size in the same two-column grid (they were a separate
  "Model" section under Labels with inline labels), then one line naming
  the model that runs the task ("Model: opus (rule 1: label design)") and
  a "How models are chosen" disclosure in place of the always-shown help
  sentence; Labels follow in the same block. The Status field carries its
  lane's 3 px pipeline edge, and in Fields the Created and Updated dates are
  in the body face (mono stays for the branch, sprint, squad and id). The
  shortcuts dialog (`?`) sorts its sections into three groups, "Anywhere
  and on the board", "Cards" and "Pages and dialogs", each a heading over
  its sections in two columns from 1024 px, with a row of buttons that
  jump to a group; the dialog is 1200 px wide at 1440, fits the window
  and scrolls under a fixed head, and the "G then" keys sit together. The
  command menu's footer reads "↑ ↓ to choose, Enter to run, Esc to close"
  (`detail.js`, `task-model.js`, new `keys-help.js`, `index.html`,
  `css/080-detail.css`, `css/050-keys.css`,
  `css/780-task-model-routing.css`).
