// PM local board, core: a facade over the core modules, so the view modules
// keep importing everything from "/core.js". Only re-exports live here.
//   state.js  state, constants, DOM/format helpers, the `ui` hooks, feature()
//   api.js    api() and the status UI (live dot, notice bar)
//   route.js  routing between /, /squads and /squad/<name>
//   poll.js   fetching tasks/sprints/projects, the events poll, visibility

export {
  $, ALL, LANES, LANE_LABEL, NO_SPRINT, OWNERS, PRIORITIES, SPRINT_PREFIX,
  STATUS_LABEL, SUPERVISOR, ago, boardEl, byPriorityThenUpdated, closedSprints, cssEscape, el,
  enc, eventKind, eventKindSpec, feature, features, findTask, hasSquads, inClosedSprint,
  isEscalation, needsProject, needsYou, sprintMatch, squadLabel, squadRow, state,
  ui, when
} from "/state.js";
export { api, clearNotice, errorText, setLive, showNotice } from "/api.js";
export { applyRoute, go, initRoute, parseRoute, routeUrl, syncUrl } from "/route.js";
export { bindVisibility, refresh, schedule, switchProject } from "/poll.js";
