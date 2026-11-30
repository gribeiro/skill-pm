// PM local board: a done card said its merge twice, in the note `pm merge`
// writes ("Merged into main (c161650)") and in the gitlinks plugin's
// "merged c161650" chip right under it (board-nits-from-demo-shots). The
// chip is kept (its tooltip says the same sentence; the card's description
// reads ", merged c161650"), and a note that says only that is marked here;
// css/895-board-nits.css hides it while the card has the merged chip. A
// note that says more, or a card without the chip (the plugin off, git not
// reachable), keeps it, and the task sheet always shows the whole note.
// Marked after every render and single-task refetch: the chip may come
// later (the plugin's own refresh), the rule waits for it in CSS.
import { boardEl, feature } from "/core.js";

export var MERGE_ONLY = /^\s*Merged into \S+ \([0-9a-f]{7,40}\)\.?\s*$/;

export function markMergeNotes() {
  boardEl.querySelectorAll(".card > p.note").forEach(function (p) {
    var only = MERGE_ONLY.test(p.textContent);
    if (only !== p.hasAttribute("data-merge-only")) p.toggleAttribute("data-merge-only", only);
  });
}

feature({ name: "merge-note", order: 262, render: markMergeNotes, taskFetched: markMergeNotes });
