// PM local board: a header control shows only on views where it does
// something (docs/design/direction.md, Header, "A control shows where it
// acts"; s20-header-and-phone).
// The header's Activity button opens the Activity rail, which is part of
// the board's layout (main .board-layout, index.html). Every other page
// hides that layout with its own "the board's own parts are hidden" rule
// (Squads, Roadmap, Insights, plugin pages, Inbox, Triage, Settings), so
// there the button opened nothing. One rule instead of a line per page:
// after every render the button gets .no-rail while the board's layout is
// not laid out (no client rects), and css/870-view-controls.css hides it.
// A page added later that hides the layout loses the button with no change
// here. An open drawer is closed on the way out, so it is not open again on
// the next board. The floating Ask the PM button (#new-task-fab) follows the
// pages' own rules: shown on the views of one project's work (the Board, a
// squad's board, Squads, Roadmap, Insights, plugin pages), hidden on Inbox,
// Triage and Settings, whose rows carry their own actions.
import { $, feature } from "/core.js";

// True while the Activity rail can open: the board's layout is laid out.
export function railCanOpen() {
  var rail = $("activity"), layout = rail && rail.closest(".board-layout");
  return !!layout && layout.getClientRects().length > 0;
}

export function render() {
  var t = $("activity-toggle");
  if (!t) return;
  var off = !railCanOpen();
  if (t.classList.contains("no-rail") === off) return;
  t.classList.toggle("no-rail", off);
  var rail = $("activity");
  if (off && rail && rail.classList.contains("open")) {
    rail.classList.remove("open");
    t.setAttribute("aria-expanded", "false");
  }
}

// A page's html.view-* class can change outside a render (triage.js's
// showPage): watch it too.
function bind() {
  render();
  if (window.MutationObserver) {
    new MutationObserver(render).observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
  }
}

// After every page's html.view-* class (phone.js 980) and before the
// header's room is measured (nav-room.js 985), which then counts without it.
feature({ name: "view-controls", order: 870, renderOrder: 982, bind: bind, render: render });
