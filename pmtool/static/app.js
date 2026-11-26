// PM local board: a kanban view over `pm serve`'s JSON API.
// Vanilla JS, no dependencies, no build step. This bootstrap wires the
// modules together and starts polling:
//   core.js    a facade: the view modules import everything below from it
//     state.js   state, constants, DOM/format helpers, the `ui` hooks
//     api.js     api() and the status UI (live dot, notice bar)
//     route.js   routing between /, /squads and /squad/<name>, routeUrl()
//     poll.js    fetching tasks/sprints/projects, the events poll, visibility
//   board.js   header pickers, lanes, cards
//   closed.js  hiding closed sprints: the "Show closed" checkbox, its notes
//   drag.js    drag and drop: the cards' grips, the lanes as drop targets
//   detail.js  the task detail sheet and edit() (optimistic writes)
//   squads.js  the /squads overview and the squad filter
//   needs.js   needs-you reasons, the `pm status` ranking, the strip
//   runs.js    worker runs: /api/stats polling, card chips, the Runs table
//   sprint.js  the sprint strip: progress bar, stats totals, retro
//   feed.js    the Activity feed and describeEvent() (event sentences)
//   filter.js  search and quick filters (?q=&pri=&owner=), `/` to search
//   keys.js    keyboard: Move menu, arrow keys, roving Tab stop, skip link, `?`
//   phone.js   the phone layout (<= 640 px): lane bar, Filters disclosure
//   deps.js    the detail sheet's Depends on / Blocks lists
//   reconcile.js  keeping nodes across renders; the "ago" labels
//   cmdk.js    the Cmd/Ctrl+K command menu and registerCommand()
//   code.js    git: the cards' "3 commits"/"merged abc1234" chips, the sheet's Code section
//   undo.js    the undo stack for board edits, its toast, Ctrl/Cmd+Z
//   quick.js   S/P/A pickers and the card menu (right-click, Shift+F10)
//   labels.js  task labels: card chips, the sheet's label editor
//   burnup.js  the sprint strip's burn-up graph (/api/burnup)
//   create.js  the New task dialog (C, the Backlog "+"), POST /api/tasks
// Classic scripts, not modules: theme.js (the System/Light/Dark switch, run
// in <head> before the first paint) and stale.js (the "server is older" banner).
import {
  applyRoute, bindVisibility, clearNotice, go, initRoute, schedule, setLive,
  ui, $
} from "/core.js";
import { bindBoard, render, renderProjectPicker, renderSprintPicker } from "/board.js";
import { bindClosed } from "/closed.js";
import {
  applyDetail, bindDetail, closeDetail, detailLimit, fetchDetail, onEvents as detailEvents,
  openDetail, renderDetail
} from "/detail.js";
import { bindSquads, renderSquadPicker } from "/squads.js";
import { bindRuns, noteRuns, onEvents } from "/runs.js";
import { renderSprint } from "/sprint.js";
import { bindFeed, onEvents as feedEvents, renderFeed } from "/feed.js";
import { bindFilter, renderFilters } from "/filter.js";
import { bindKeys } from "/keys.js";
import { bindPhone } from "/phone.js";
import { bindAgo } from "/reconcile.js";
import { bindCmdk } from "/cmdk.js";
import { bindCode } from "/code.js";
import { bindUndo } from "/undo.js";
import { bindQuick } from "/quick.js";
import { bindBurnup, onEvents as burnupEvents } from "/burnup.js";
import { bindCreate } from "/create.js";

Object.assign(ui, {
  // Each poll's new events go to runs.js, the Activity feed and the sheet.
  onEvents: function (events) { onEvents(events); feedEvents(events); detailEvents(events); },
  render: function () { render(); renderFeed(); renderFilters(); },
  renderSprint: renderSprint,
  renderProjectPicker: renderProjectPicker,
  renderSprintPicker: renderSprintPicker,
  renderSquadPicker: renderSquadPicker,
  renderDetail: renderDetail,
  fetchDetail: fetchDetail,
  closeDetail: closeDetail,
  // poll.js's single-task refetches: their runs and the open sheet's events.
  detailLimit: detailLimit,
  applyDetail: applyDetail,
  taskFetched: function (t, data) { noteRuns(t, data.runs); }
});

bindBoard();
bindClosed();
bindSquads();
bindDetail();
bindRuns();
bindFeed(openDetail);
// Before the popstate listener below, so back/forward renders its filters.
bindFilter();
bindKeys();
bindPhone();
bindCmdk();
bindCode();
bindUndo();
bindQuick();
// The burn-up graph: its fold toggle, and each poll's events after the above.
bindBurnup();
ui.onEvents = (function (base) {
  return function (events) { base(events); burnupEvents(events); };
})(ui.onEvents);
bindCreate();

// In-page navigation for links marked data-route (plain links still work).
document.addEventListener("click", function (e) {
  if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
  var a = e.target.closest ? e.target.closest("a[data-route]") : null;
  if (!a || a.origin !== window.location.origin) return;
  e.preventDefault();
  go(a.pathname + a.search);
});
window.addEventListener("popstate", applyRoute);
$("notice-close").addEventListener("click", clearNotice);
bindVisibility();
// Keep the "5m ago" labels honest while nothing changes, without a render.
bindAgo();

initRoute();
setLive("connecting");
schedule(0);
