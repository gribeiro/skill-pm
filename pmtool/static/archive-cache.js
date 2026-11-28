// PM local board: archived tasks kept between refreshes (db-batch-task-reads).
import { api, feature, state } from "/core.js";

// Archived tasks (each has `archived`: true; archive.js keeps them out of
// the lanes, while dependency and relation links, search, the command menu
// and the pickers still find them). A refresh asks /api/tasks for the
// others only (archived=0) with `archived_sig`, a fingerprint of the
// archived ones (pmtool/archive.py signature()); they are fetched with
// archived=only the first time a scope (project, squad) is shown and again
// only when the fingerprint changes, so the history isn't resent every
// refresh. Merged in the server's order (priority, then age).
var archivedCache = { key: null, sig: null, tasks: [] };
var PRI = { P0: 0, P1: 1, P2: 2 };

function serverOrder(a, b) {
  var pa = a.priority in PRI ? PRI[a.priority] : 3, pb = b.priority in PRI ? PRI[b.priority] : 3;
  if (pa !== pb) return pa - pb;
  return a.created < b.created ? -1 : a.created > b.created ? 1 : 0;
}

function merged(tasks, archived) {
  if (!archived.length) return tasks;
  var fresh = {};
  tasks.forEach(function (t) { fresh[t.id] = true; });
  // A task reopened since the archived ones were fetched comes fresh.
  return tasks.concat(archived.filter(function (t) { return !fresh[t.id]; })).sort(serverOrder);
}

function withArchived(tq, data, gen) {
  var c = archivedCache;
  if (!data.archived_count) {
    archivedCache = { key: tq, sig: data.archived_sig, tasks: [] };
    return data;
  }
  if (c.key === tq && c.sig === data.archived_sig) {
    return Object.assign({}, data, { tasks: merged(data.tasks || [], c.tasks) });
  }
  return api("GET", "/api/tasks" + tq + (tq ? "&" : "?") + "archived=only&sig=1").then(function (arch) {
    if (gen === state.gen) archivedCache = { key: tq, sig: arch.archived_sig, tasks: arch.tasks || [] };
    return Object.assign({}, data, { tasks: merged(data.tasks || [], arch.tasks || []) });
  }, function () {
    // Keep what this scope had; the next refresh asks again.
    return Object.assign({}, data, { tasks: merged(data.tasks || [], c.key === tq ? c.tasks : []) });
  });
}


export { withArchived };

feature({ name: "archive-cache", order: 345, ui: { withArchived: withArchived } });
