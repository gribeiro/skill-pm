## keyboard-shortcuts.list

10 - **Anywhere:** `Esc` closes a dialog or menu; `?` shows the shortcuts; `C` opens Ask the PM (in it, `Ctrl+Enter` or `⌘+Enter` sends; `1`–`5` picks an answer to the question you're on and `Enter` sends your answers; its "Write the task myself" opens the New task form, where `Ctrl+Enter` creates the task); `G` then a letter goes to a page (a hint lists the letters for a second; `Esc` or waiting cancels), such as `G` then `S` to open [Settings](#settings); `M` turns Simple view on or off (cards show only the title, priority, sprint and labels; a card that needs you keeps its purple left edge).

20 - **On the board:** `/` searches tasks (focuses the search box); `Esc` clears the search box; `Shift+V` opens the display options; `Ctrl+B` (`⌘B`) switches between the board and the list; `V` opens the Views menu (`↑`/`↓` move between views, `Enter` applies one, `Esc` closes).

30 - **On a card:** `↑`/`↓` previous or next card in the lane; `←`/`→` card in the lane to the left or right; `Shift+←`/`Shift+→` move the card to that lane; `Enter` or `Space` opens the card; `Tab` goes to the card's Move button, then out of the lanes; `U` opens the task it is part of (its parent); `Alt+↑`/`↓` move the card one place up or down and `Alt+Shift+↑`/`↓` move the card to the top or bottom of its lane (Manual order). Only one card's title and Move button are in the Tab order.

40 - **Peek** (the idea of Linear's): hold `Space` on a focused card, a needs-you row, or with the mouse resting on a card, to see a read-only preview beside it (title, slug, status, priority, owner, sprint, labels, the detail's first 12 lines, notes, parent and sub-tasks, dependencies with their statuses, the latest run and the last comment). The arrow keys move it to the next card, `Enter` opens the card, letting go or `Esc` closes it; a quick tap of `Space` still opens the card. If holding a key is hard, press `I` to pin it instead (or choose **Peek** in the card's menu): it stays while the arrow keys move between cards, each new card is read out again, and `I` again, `Esc`, a click or leaving the cards closes it; while one is pinned, the board's auto-reload waits and shows its Reload note. A running run's time keeps moving while it shows. It never takes focus and is not offered on touch screens or phones.

50 - **Move menu** (each card's Move button): `Enter`, `Space` or `↓` opens it; `↑`/`↓`, `Home`/`End` (or a lane's first letter) choose a lane; `Enter` or `Space` moves the card; `Esc` closes it. A status message confirms each move or its rollback.

60 - **Needs you list:** a single Tab stop; `↑`/`↓` and `Home`/`End` move between rows; `Enter` or `Space` shows the question and its choices; `1`–`9` pick that choice (on a row, it opens the question with it picked); `Enter` on a choice sends your answer; `Esc` closes the question without sending, and `Esc` from the sheet returns to the row; `Cmd+V` or `Ctrl+V` in a question adds the image on the clipboard to your answer.

70 - **Command menu:** `Ctrl+K` or `Cmd+K` (anywhere, even in a text box), or the header's Command menu button (shown at 1280 px and wider and on touch screens; in the Filters disclosure on a phone), opens one search box over the board's tasks (slug, title) and commands: move the selected task (the card, needs-you row or open sheet that had focus) to a lane, set its priority or owner, switch sprint or project, go to Board or Squads, show or hide Activity, change the theme, show the shortcuts. `↑`/`↓` choose a row, `Enter` runs it, `Esc` closes the menu and goes back where you were. Recently used rows come first (the `board.cmdk-recent` pref, the same in every browser). Edits go through the same writes as the sheet. Code adds commands with `registerCommand()` in `static/cmdk.js`.

80 - **Theme gallery** (Settings > Board): `←`/`→`/`↑`/`↓` and `Home`/`End` move between the themes, and the one you rest on is tried on the whole page; `Enter` or `Space` uses it (saved); `Esc` stops trying it.

90 - **Knowledge base:** `G` then `K` opens it (while it is on for the project); there `Tab` goes through the search box, Kind, Tag, Spikes, Removed, New entry and the entries, `Enter` opens one and its "All entries" link goes back to the list.

100 - **Insights:** `G` then `N` opens it; `Tab` reaches a chart's marks, `←`/`→` (or `↑`/`↓`, `Home`/`End`) move between them.

105 - **Skill board:** “Go to Skill board” in the command menu opens it. `Enter`, `Space`, `↑` or `↓` open the focused saved job’s Actions menu; `↑`, `↓`, `Home`, `End` move within the Actions menu; `Enter` or `Space` choose the focused action; `Esc` closes the menu or editor and returns focus.

110 - **Roadmap:** `G` then `R` opens the Roadmap (plan future sprints with the product owner); on a goal, `Alt+↑`/`↓` (or `↑`/`↓` on the goal's grip) move the goal one place up or down in its group (a planned goal: its sprint moves with it) and `Alt+Shift+↑`/`↓` move the goal to the top or bottom of its group; `Ctrl+Z` undoes the last move; `Ctrl+Enter` saves the vision or a goal, or sends a message to the product owner; `Esc` cancels an edit, a drag, a move on its way or its warning.

120 - **Squad messages** (a squad's thread, from Messages on its card or board): `Ctrl+Enter` sends your message to the squad; `1`–`9` pick that answer to the lead's question; `Esc` closes the squad's messages, and your draft is kept.

130 - **Inbox:** `G` then `I` opens it; there `J`/`K` or `↓`/`↑` go to the next or previous item, `Enter` or `Space` opens the item's task and marks it read (or opens or closes a sprint's merged tasks), `E` marks read or unread, `Shift+E` marks all read and `H` snoozes (1 hour, tomorrow morning, until it changes).

140 - **Transcript:** `T` on a card views the agent transcript of the card's latest run; in the viewer `J`/`K` or `↓`/`↑` go to the next or previous item, `Home`/`End` go to the first or last, `Enter` expands a tool call, `/` searches the transcript and `Esc` closes.

150 - **Quick edits** (the focused card, or the card under the mouse): `S` changes the status, `P` the priority and `A` the owner, each in a small list where `1`–`5` (or `↑`/`↓` and `Enter`) picks a value. `Shift+F10`, the `Menu` key or a right-click on a card opens a card menu: Open, Change status, Change priority, Change owner and Copy slug. A right-click on selected text or a long-press on a touch screen keeps the browser's own menu; on touch, the same edits are in the detail sheet and the Move menu.

160 - **Selecting cards:** `X` picks or unpicks the focused card, `Shift+X` or `Shift+↑`/`↓` extend, `Ctrl+A` (`⌘A`) picks the card's lane, `Esc` clears; with cards picked, `S`/`P`/`A` and `Shift+←`/`→` act on all of them and `Ctrl+Z` (`⌘Z`) undoes the whole batch.

170 - **Triage page** (`/triage`; `G` then `T` anywhere opens it): `J`/`K` (or `↓`/`↑` in the list) go to the next or previous item, `1` accept, `2` decline, `3` marks it as a duplicate of a task, `H` snooze, `Enter` confirms a form and `Esc` closes it.

180 - **Task comments** (in the detail sheet): `Ctrl+Enter` (`⌘+Enter` on a Mac) posts the comment, or saves the one you're editing; `Esc` cancels an edit or a delete (the draft you're typing is kept for that task).

190 - **Undo:** after a move or edit made on the board (drag, Move menu, `Shift+←`/`→`, quick edits), a message at the bottom says what changed, with an Undo button; `Ctrl+Z` (`⌘Z` on a Mac) undoes the last change made on the board, but not while you're typing in a field or a dialog is open. Undo writes the previous value back the same way. If the task changed again since (a worker, the PM or another tab), it says so and leaves the task alone.
