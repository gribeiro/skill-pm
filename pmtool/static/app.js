// PM local board: a kanban view over `pm serve`'s JSON API.
// Vanilla JS, no dependencies. Every DB value is rendered with textContent.
(function () {
  "use strict";

  var LANES = [["backlog", "Backlog"], ["in_progress", "In progress"],
               ["review", "Review"], ["blocked", "Blocked"], ["done", "Done"]];
  var LANE_LABEL = {};
  LANES.forEach(function (l) { LANE_LABEL[l[0]] = l[1]; });
  var PRIORITIES = ["P0", "P1", "P2"];
  var OWNERS = ["pm", "worker", "you"];
  var PRI_ORDER = { P0: 0, P1: 1, P2: 2 };
  var POLL_MS = 2000;
  var PROJECTS_EVERY = 15; // refetch the project list every N quiet polls
  var STORE_KEY = "pm-local-board:project";
  var DRAG_TYPE = "application/x-pm-task";
  var ALL = "", NO_SPRINT = "none", SPRINT_PREFIX = "s:";
  var SUPERVISOR = "(supervisor)"; // the API's name for tasks in no squad
  var STATUS_LABEL = { idle: "Idle", running: "Running", stopped: "Stopped" };

  var state = {
    ready: false,        // projects loaded and a baseline fetched
    projects: [],
    project: ALL,        // "" = all projects
    tasks: [],
    sprints: [],
    sprint: ALL,         // "", "none" or "s:<name>"
    sprintFor: null,     // project the sprint default was chosen for
    needsOnly: false,
    view: "board",       // "board" or "squads" (from the URL path)
    squad: ALL,          // "" = all squads, a squad name, or SUPERVISOR
    squadRows: [],       // /api/squads rows for the selected project
    squadsFor: null,     // project squadRows were fetched for
    squadMissing: null,  // error text when the URL names an unknown squad
    urlProject: null,    // ?project= from the URL, honoured on first load
    latestId: null,
    gen: 0,              // bumps on project switch; stale fetches are dropped
    pending: {},         // task id -> optimistic fields awaiting the server
    pendingSeq: {},
    errors: {},          // task id -> last write error
    openId: null,
    detailEvents: [],
    dragging: null,
    renderQueued: false,
    quietPolls: 0
  };
  var writeSeq = 0;
  var pollTimer = null;
  var polling = false;

  var $ = function (id) { return document.getElementById(id); };
  var boardEl = $("board"), projSel = $("project"), sprintSel = $("sprint");
  var squadSel = $("squad"), squadsGrid = $("squads-grid");
  var dialog = $("detail");

  // ------------------------------------------------------------ helpers

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) n.textContent = String(text);
    return n;
  }

  function enc(s) { return encodeURIComponent(s); }

  function readStore() {
    try { return window.localStorage.getItem(STORE_KEY); } catch (e) { return null; }
  }
  function writeStore(v) {
    try { window.localStorage.setItem(STORE_KEY, v); } catch (e) { /* ignore */ }
  }

  function ago(iso) {
    var t = Date.parse(iso);
    if (!t) return "";
    var m = Math.round((Date.now() - t) / 60000);
    if (m < 1) return "just now";
    if (m < 60) return m + "m ago";
    var h = Math.round(m / 60);
    if (h < 48) return h + "h ago";
    return Math.round(h / 24) + "d ago";
  }

  function when(iso) {
    var t = Date.parse(iso);
    return t ? new Date(t).toLocaleString() : (iso || "");
  }

  function api(method, path, body) {
    var opts = { method: method, cache: "no-store",
                 headers: { "Accept": "application/json" } };
    if (body !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    return fetch(path, opts).then(function (r) {
      return r.text().then(function (text) {
        var data = null;
        try { data = text ? JSON.parse(text) : null; } catch (e) { data = null; }
        if (!r.ok) {
          var err = new Error((data && data.error) || ("HTTP " + r.status));
          err.status = r.status;
          throw err;
        }
        return data;
      });
    });
  }

  function needsYou(t) {
    // Owner "you" on anything not done; blocked/review owned by you are
    // the main case, but a backlog task assigned to you also waits on you.
    return t.owner === "you" && t.status !== "done";
  }

  function sprintMatch(t) {
    if (state.sprint === ALL || !state.sprints.length) return true;
    if (state.sprint === NO_SPRINT) return !t.sprint;
    return t.sprint === state.sprint.slice(SPRINT_PREFIX.length);
  }

  function findTask(id) {
    for (var i = 0; i < state.tasks.length; i++) {
      if (state.tasks[i].id === id) return state.tasks[i];
    }
    return null;
  }

  function byPriorityThenUpdated(a, b) {
    var pa = PRI_ORDER[a.priority], pb = PRI_ORDER[b.priority];
    pa = pa === undefined ? 9 : pa;
    pb = pb === undefined ? 9 : pb;
    if (pa !== pb) return pa - pb;
    return String(b.updated || "").localeCompare(String(a.updated || ""));
  }

  function squadLabel(name) { return name === SUPERVISOR ? "No squad" : name; }

  function hasSquads() {
    return state.squadRows.some(function (r) { return !r.supervisor; });
  }

  function squadRow(name) {
    return state.squadRows.filter(function (r) { return r.name === name; })[0] || null;
  }

  // A project must be picked on /squads and /squad/<name>.
  function needsProject() { return state.view === "squads" || state.squad !== ALL; }

  // ------------------------------------------------------------ routing

  function parseRoute() {
    var path = window.location.pathname;
    if (/^\/squads\/?$/.test(path)) return { view: "squads", squad: ALL };
    var m = /^\/squad\/([^\/]+)\/?$/.exec(path);
    if (m) {
      var name;
      try { name = decodeURIComponent(m[1]); } catch (e) { name = m[1]; }
      return { view: "board", squad: name };
    }
    return { view: "board", squad: ALL };
  }

  function routeUrl(view, squad) {
    var path = view === "squads" ? "/squads" : squad !== ALL ? "/squad/" + enc(squad) : "/";
    return path + (state.project ? "?project=" + enc(state.project) : "");
  }

  function syncUrl() {
    var url = routeUrl(state.view, state.squad);
    if (url !== window.location.pathname + window.location.search) {
      try { history.replaceState(null, "", url); } catch (e) { /* ignore */ }
    }
  }

  // Apply the URL's view; refetch when the task set it needs changed.
  function applyRoute() {
    var r = parseRoute();
    var squadChanged = r.squad !== state.squad;
    state.view = r.view;
    state.squad = r.squad;
    state.squadMissing = null;
    var projectChanged = false;
    if (needsProject() && state.project === ALL && state.projects.length) {
      switchProject(state.projects[0].name, false);
      projectChanged = true;
    }
    if (state.ready) renderProjectPicker();
    renderSquadPicker();
    render();
    if (state.ready && (squadChanged || projectChanged)) {
      state.gen++;
      state.tasks = [];
      render();
      refresh().catch(function (err) { showNotice("Couldn't load tasks: " + err.message); });
    }
  }

  function go(url) {
    try { history.pushState(null, "", url); } catch (e) { window.location.assign(url); return; }
    applyRoute();
    window.scrollTo(0, 0);
  }

  // ------------------------------------------------------------ status UI

  function setLive(s) {
    var node = $("live");
    node.dataset.state = s;
    $("live-text").textContent = s;
  }

  function showNotice(msg) {
    $("notice-text").textContent = msg;
    $("notice").hidden = false;
  }
  function clearNotice() {
    $("notice").hidden = true;
    $("notice-text").textContent = "";
  }

  // ------------------------------------------------------------ pickers

  function renderProjectPicker() {
    var names = state.projects.map(function (p) { return p.name; });
    projSel.textContent = "";
    if (names.length !== 1 && !needsProject()) projSel.append(new Option("All projects", ALL));
    names.forEach(function (n) { projSel.append(new Option(n, n)); });
    projSel.value = state.project;
    projSel.disabled = names.length === 0;
    $("empty").hidden = names.length > 0;
    boardEl.hidden = names.length === 0;
  }

  function pickProject(names) {
    var want = state.ready ? state.project : (state.urlProject || readStore());
    if (want === ALL && needsProject()) want = null;
    if (want !== null && (want === ALL ? names.length !== 1 : names.indexOf(want) >= 0)) {
      return want;
    }
    return names.length ? names[0] : ALL;
  }

  function renderSprintPicker() {
    var wrap = $("sprint-wrap");
    if (!state.sprints.length) { wrap.hidden = true; state.sprint = ALL; return; }
    if (state.sprintFor !== state.project) {
      var active = state.sprints.filter(function (s) { return s.status === "active"; })[0];
      state.sprint = active ? SPRINT_PREFIX + active.name : ALL;
      state.sprintFor = state.project;
    }
    sprintSel.textContent = "";
    sprintSel.append(new Option("All sprints", ALL));
    var names = {};
    state.sprints.forEach(function (s) {
      names[SPRINT_PREFIX + s.name] = true;
      var label = String(s.name) + (s.status && s.status !== "planned" ? " (" + s.status + ")" : "");
      sprintSel.append(new Option(label, SPRINT_PREFIX + s.name));
    });
    sprintSel.append(new Option("No sprint", NO_SPRINT));
    if (state.sprint !== ALL && state.sprint !== NO_SPRINT && !names[state.sprint]) {
      state.sprint = ALL;
    }
    sprintSel.value = state.sprint;
    wrap.hidden = false;
  }

  function renderSquadPicker() {
    var wrap = $("squad-wrap");
    var show = state.view === "board" && state.project !== ALL &&
               (hasSquads() || state.squad !== ALL);
    wrap.hidden = !show;
    if (!show) return;
    squadSel.textContent = "";
    squadSel.append(new Option("All squads", ALL));
    var known = {};
    known[ALL] = true;
    state.squadRows.forEach(function (r) {
      known[r.name] = true;
      squadSel.append(new Option(squadLabel(r.name), r.name));
    });
    if (!known[state.squad]) squadSel.append(new Option(state.squad + " (unknown)", state.squad));
    squadSel.value = state.squad;
  }

  // ------------------------------------------------------------ board

  function renderNav() {
    $("nav-board").setAttribute("aria-current", state.view === "board" && state.squad === ALL ? "page" : "false");
    $("nav-squads").setAttribute("aria-current", state.view === "squads" ? "page" : "false");
    ["nav-board", "nav-squads"].forEach(function (id) {
      var a = $(id);
      var view = id === "nav-squads" ? "squads" : "board";
      a.href = routeUrl(view, ALL);
    });
    var crumb = $("crumb");
    var inSquad = state.view === "board" && state.squad !== ALL;
    crumb.hidden = !inSquad;
    if (inSquad) {
      crumb.querySelector("a").href = routeUrl("squads", ALL);
      $("crumb-name").textContent = squadLabel(state.squad);
      var row = squadRow(state.squad);
      var st = $("crumb-status");
      var status = row && row.status;
      st.hidden = !status;
      st.textContent = status ? (STATUS_LABEL[status] || status) : "";
      st.dataset.status = status || "";
    }
    var title = "PM Local Board";
    if (state.view === "squads") title = "Squads \u00b7 " + title;
    else if (inSquad) title = squadLabel(state.squad) + " \u00b7 " + title;
    document.title = title;
  }

  function render() {
    if (state.dragging) { state.renderQueued = true; return; }
    state.renderQueued = false;
    renderNav();

    var squadsView = state.view === "squads";
    var noProjects = state.ready && !state.projects.length;
    $("squads-view").hidden = !squadsView || noProjects;
    $("needs").hidden = squadsView;
    var missing = !squadsView && !!state.squadMissing;
    $("squad-missing").hidden = !missing;
    if (missing) {
      $("squad-missing-title").textContent = "No squad \u201c" + state.squad + "\u201d";
      $("squad-missing-text").textContent = state.squadMissing;
    }
    boardEl.hidden = squadsView || missing || noProjects;
    if (squadsView) { renderSquads(); return; }

    var focusedId = document.activeElement && document.activeElement.dataset
      ? document.activeElement.dataset.id : null;

    var inSprint = state.tasks.filter(sprintMatch);
    var needs = inSprint.filter(needsYou);
    var shown = state.needsOnly ? needs : inSprint;

    $("needs-count").textContent = String(needs.length);
    $("needs").setAttribute("aria-pressed", state.needsOnly ? "true" : "false");

    var counts = {};
    var lanes = LANES.map(function (l) {
      var key = l[0];
      var items = shown.filter(function (t) { return (t.status || "backlog") === key; })
        .sort(byPriorityThenUpdated);
      counts[key] = items.length;
      var lane = el("section", "lane " + key);
      lane.dataset.status = key;
      lane.setAttribute("aria-label", l[1] + ", " + items.length + " tasks");
      var h = el("h2", null, l[1]);
      h.append(el("span", null, items.length));
      lane.append(h);
      if (!items.length) lane.append(el("div", "lane-empty", "Nothing here"));
      items.forEach(function (t) { lane.append(card(t)); });
      bindLaneDrop(lane);
      return lane;
    });
    boardEl.replaceChildren.apply(boardEl, lanes);

    var done = counts.done || 0;
    var parts = [];
    if (shown.length) {
      parts.push((shown.length - done) + " open", done + " done");
      if (counts.blocked) parts.push(counts.blocked + " blocked");
    }
    $("summary").textContent = parts.join(" \u00b7 ");

    var goalEl = $("goal");
    var proj = state.projects.filter(function (p) { return p.name === state.project; })[0];
    var sprint = state.sprints.filter(function (s) {
      return SPRINT_PREFIX + s.name === state.sprint;
    })[0];
    var row = state.squad !== ALL && state.squad !== SUPERVISOR ? squadRow(state.squad) : null;
    var goalLabel = "Goal: ", goalText = "";
    if (row && row.goal) { goalLabel = "Squad goal: "; goalText = row.goal; }
    else if (sprint && sprint.goal) { goalLabel = "Sprint goal: "; goalText = sprint.goal; }
    else if (proj && proj.goal) goalText = proj.goal;
    goalEl.hidden = !goalText || missing;
    if (goalText) {
      goalEl.replaceChildren(el("b", null, goalLabel), document.createTextNode(String(goalText)));
    }

    if (focusedId) {
      var again = boardEl.querySelector('.card[data-id="' + cssEscape(focusedId) + '"]');
      if (again) again.focus({ preventScroll: true });
    }
  }

  function cssEscape(s) {
    return window.CSS && CSS.escape ? CSS.escape(s) : String(s).replace(/["\\]/g, "\\$&");
  }

  function card(t) {
    var c = el("article", "card");
    c.dataset.id = t.id;
    c.tabIndex = 0;
    c.draggable = true;
    c.setAttribute("role", "button");
    c.setAttribute("aria-haspopup", "dialog");
    var you = needsYou(t);
    if (you) c.classList.add("you");
    if (state.pending[t.id]) c.classList.add("saving");

    var head = el("div", "head");
    if (t.priority) head.append(el("span", "pri " + t.priority, t.priority));
    head.append(el("h3", null, t.title || "Untitled task"));
    if (you) head.append(el("span", "needs-badge", "Needs you"));
    c.append(head);
    if (t.notes) c.append(el("p", "note", t.notes));

    var meta = el("div", "meta");
    if (state.project === ALL && t.project) meta.append(el("span", "proj", t.project));
    if (t.owner) meta.append(el("span", t.owner === "you" ? "owner-you" : null, t.owner));
    if (t.branch) meta.append(el("span", null, t.branch));
    if (Array.isArray(t.depends_on) && t.depends_on.length && t.status !== "done") {
      meta.append(el("span", null, "after " + t.depends_on.join(", ")));
    }
    if (t.sprint && state.sprint === ALL && state.sprints.length) meta.append(el("span", null, t.sprint));
    if (t.squad && state.squad === ALL && hasSquads()) meta.append(el("span", "squad-tag", t.squad));
    if (t.updated) {
      var u = el("span", null, ago(t.updated));
      u.title = when(t.updated);
      meta.append(u);
    }
    c.append(meta);
    c.setAttribute("aria-label", (t.priority ? t.priority + " " : "") + (t.title || "Untitled task") +
                   ", " + (LANE_LABEL[t.status] || t.status) + ", owner " + t.owner +
                   (you ? ", needs you" : ""));

    c.addEventListener("click", function () { openDetail(t.id); });
    c.addEventListener("keydown", function (e) {
      if (e.target !== c) return;
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openDetail(t.id); }
    });
    c.addEventListener("dragstart", function (e) {
      state.dragging = t.id;
      e.dataTransfer.effectAllowed = "move";
      e.dataTransfer.setData(DRAG_TYPE, t.id);
      e.dataTransfer.setData("text/plain", t.title || t.id);
      c.classList.add("dragging");
    });
    c.addEventListener("dragend", function () {
      state.dragging = null;
      c.classList.remove("dragging");
      boardEl.querySelectorAll(".lane.drop").forEach(function (n) { n.classList.remove("drop"); });
      if (state.renderQueued) render();
    });
    return c;
  }

  function hasTaskDrag(e) {
    var types = e.dataTransfer && e.dataTransfer.types;
    return !!types && Array.prototype.indexOf.call(types, DRAG_TYPE) >= 0;
  }

  function bindLaneDrop(lane) {
    lane.addEventListener("dragover", function (e) {
      if (!hasTaskDrag(e)) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "move";
      lane.classList.add("drop");
    });
    lane.addEventListener("dragleave", function (e) {
      if (!lane.contains(e.relatedTarget)) lane.classList.remove("drop");
    });
    lane.addEventListener("drop", function (e) {
      if (!hasTaskDrag(e)) return;
      e.preventDefault();
      lane.classList.remove("drop");
      var id = e.dataTransfer.getData(DRAG_TYPE);
      state.dragging = null;
      if (id && findTask(id)) edit(id, { status: lane.dataset.status });
      else if (state.renderQueued) render();
    });
  }

  // ------------------------------------------------------------ squads

  function routeLink(text, url, cls) {
    var a = el("a", cls, text);
    a.href = url;
    a.dataset.route = "";
    return a;
  }

  function stat(label, n, cls) {
    var s = el("span", "stat" + (cls ? " " + cls : "") + (n ? "" : " zero"));
    s.append(el("b", null, n), document.createTextNode(" " + label));
    return s;
  }

  function squadCard(r) {
    var c = el("article", "squad-card" + (r.supervisor ? " supervisor" : ""));
    c.dataset.squad = r.name;
    var head = el("div", "squad-head");
    var h = el("h2");
    h.append(routeLink(squadLabel(r.name), routeUrl("board", r.name)));
    head.append(h);
    if (r.supervisor) head.append(el("span", "squad-status", "Supervisor"));
    else {
      var st = el("span", "squad-status", STATUS_LABEL[r.status] || r.status);
      st.dataset.status = r.status || "";
      head.append(st);
    }
    c.append(head);

    var goal = r.supervisor ? "Tasks outside every squad, run by the supervisor PM."
                            : (r.goal || "No goal set");
    c.append(el("p", "squad-goal" + (r.goal || r.supervisor ? "" : " muted"), goal));

    var prog = el("div", "progress");
    var bar = el("progress");
    bar.max = Math.max(r.total || 0, 1);
    bar.value = r.done || 0;
    var pct = r.total ? Math.round(100 * r.done / r.total) : 0;
    bar.textContent = pct + "%";
    bar.setAttribute("aria-label", "Progress of " + squadLabel(r.name));
    prog.append(bar, el("span", "progress-text", r.done + "/" + r.total + " done"));
    c.append(prog);

    var counts = r.counts || {};
    var stats = el("div", "stats");
    stats.append(stat("needs you", r.needs_you || 0, "you"),
                 stat("in progress", counts.in_progress || 0),
                 stat("ready", (r.ready || []).length),
                 stat("blocked", counts.blocked || 0, "blocked"),
                 stat("review", counts.review || 0));
    c.append(stats);

    var run = el("div", "running");
    var runHead = el("h3", null, "Running");
    if (!r.supervisor && r.squad && r.squad.lead_pid && r.status === "running") {
      runHead.append(el("span", "muted", " \u00b7 lead pid " + r.squad.lead_pid));
    }
    run.append(runHead);
    var running = r.running || [];
    if (!running.length) run.append(el("p", "muted small", "Nothing in progress"));
    else {
      var ul = el("ul");
      running.forEach(function (t) {
        var li = el("li");
        var b = el("button", "link task-link", t.title || t.slug);
        b.type = "button";
        b.addEventListener("click", function () {
          var task = state.tasks.filter(function (x) { return x.slug === t.slug; })[0];
          if (task) openDetail(task.id);
        });
        li.append(b);
        if (t.owner) li.append(el("span", "muted small", " " + t.owner));
        ul.append(li);
      });
      run.append(ul);
    }
    c.append(run);
    c.append(routeLink("Open board \u2192", routeUrl("board", r.name), "open-board"));
    return c;
  }

  function renderSquads() {
    $("goal").hidden = true;
    var rows = state.squadRows;
    var any = hasSquads();
    var loaded = state.project !== ALL && state.squadsFor === state.project;
    $("squads-empty").hidden = !loaded || any;
    $("squads-empty-project").textContent = state.project;
    squadsGrid.hidden = !any;
    if (!any) { squadsGrid.textContent = ""; $("summary").textContent = ""; return; }
    squadsGrid.replaceChildren.apply(squadsGrid, rows.map(squadCard));
    var open = 0, done = 0, needs = 0;
    rows.forEach(function (r) { open += r.open_total || 0; done += r.done || 0; needs += r.needs_you || 0; });
    var n = rows.filter(function (r) { return !r.supervisor; }).length;
    $("summary").textContent = [n + (n === 1 ? " squad" : " squads"), open + " open",
                                done + " done", needs + " need you"].join(" \u00b7 ");
  }

  // ------------------------------------------------------------ writes

  function edit(id, fields) {
    var t = findTask(id);
    if (!t) return Promise.resolve();
    var changed = {};
    Object.keys(fields).forEach(function (k) {
      if (t[k] !== fields[k]) changed[k] = fields[k];
    });
    if (!Object.keys(changed).length) return Promise.resolve();

    var before = {};
    Object.keys(changed).forEach(function (k) { before[k] = t[k]; });
    var seq = ++writeSeq;
    state.pending[id] = Object.assign(state.pending[id] || {}, changed);
    state.pendingSeq[id] = seq;
    delete state.errors[id];
    Object.assign(t, changed);
    render();
    renderDetail();

    var path = "/api/tasks/" + enc(t.project) + "/" + enc(t.slug);
    return api("POST", path, changed).then(function (after) {
      if (state.pendingSeq[id] === seq) {
        delete state.pending[id];
        delete state.pendingSeq[id];
        var cur = findTask(id);
        if (cur && after && after.id === id) Object.assign(cur, after);
      }
    }, function (err) {
      if (state.pendingSeq[id] === seq) {
        delete state.pending[id];
        delete state.pendingSeq[id];
      }
      // Roll back only the fields that still hold this write's values.
      var cur = findTask(id);
      if (cur) {
        Object.keys(changed).forEach(function (k) {
          if (cur[k] === changed[k]) cur[k] = before[k];
        });
      }
      var what = Object.keys(changed).join(", ");
      var msg = "Couldn't update " + what + " of \u201c" + (t.title || t.slug) + "\u201d: " + err.message;
      state.errors[id] = msg;
      showNotice(msg);
    }).then(function () {
      render();
      renderDetail();
    });
  }

  // ------------------------------------------------------------ detail

  function fillSelect(sel, values, labels) {
    if (sel.options.length) return;
    values.forEach(function (v) { sel.append(new Option(labels ? labels[v] : v, v)); });
  }

  function openDetail(id) {
    var t = findTask(id);
    if (!t) return;
    state.openId = id;
    state.detailEvents = [];
    $("detail-notes").value = t.notes || "";
    $("detail-notes").dataset.base = t.notes || "";
    $("detail-notes-state").textContent = "";
    renderDetail();
    if (!dialog.open) {
      if (dialog.showModal) dialog.showModal(); else dialog.setAttribute("open", "");
    }
    fetchDetail();
  }

  function closeDetail() {
    if (dialog.open) {
      if (dialog.close) dialog.close(); else { dialog.removeAttribute("open"); onDialogClosed(); }
    }
  }

  function onDialogClosed() {
    var id = state.openId;
    state.openId = null;
    if (id) {
      var c = boardEl.querySelector('.card[data-id="' + cssEscape(id) + '"]');
      if (c) c.focus();
    }
  }

  function fetchDetail() {
    var id = state.openId;
    var t = id && findTask(id);
    if (!t) return Promise.resolve();
    return api("GET", "/api/tasks/" + enc(t.project) + "/" + enc(t.slug)).then(function (data) {
      if (state.openId !== id) return;
      state.detailEvents = (data && data.events) || [];
      renderDetailEvents();
    }, function (err) {
      if (state.openId !== id) return;
      if (err.status === 404) { closeDetail(); return; }
      var list = $("detail-events");
      list.replaceChildren(el("li", "muted", "Couldn't load events: " + err.message));
    });
  }

  function renderDetail() {
    var id = state.openId;
    if (!id) return;
    var t = findTask(id);
    if (!t) return;
    var pri = $("detail-pri");
    pri.className = "pri " + (t.priority || "");
    pri.textContent = t.priority || "";
    $("detail-title").textContent = t.title || "Untitled task";
    $("detail-id").textContent = t.project + " / " + t.slug;
    $("detail-needs").hidden = !needsYou(t);

    var statusSel = $("detail-status"), priSel = $("detail-priority"), ownerSel = $("detail-owner");
    fillSelect(statusSel, LANES.map(function (l) { return l[0]; }), LANE_LABEL);
    fillSelect(priSel, PRIORITIES);
    fillSelect(ownerSel, OWNERS);
    statusSel.value = t.status;
    priSel.value = t.priority;
    ownerSel.value = t.owner;
    var busy = !!state.pending[id];
    $("detail-notes-save").disabled = busy;

    var errEl = $("detail-error");
    errEl.hidden = !state.errors[id];
    errEl.textContent = state.errors[id] || "";

    $("detail-detail-wrap").hidden = !t.detail;
    $("detail-detail").textContent = t.detail || "";

    // Refresh the notes box only when the user hasn't edited it.
    var notes = $("detail-notes");
    if (notes.value === notes.dataset.base) {
      notes.value = t.notes || "";
      notes.dataset.base = notes.value;
    }

    var fields = [
      ["Status", LANE_LABEL[t.status] || t.status],
      ["Owner", t.owner],
      ["Branch", t.branch || "\u2014"],
      ["Depends on", (t.depends_on || []).join(", ") || "\u2014"]
    ];
    if ("sprint" in t) fields.push(["Sprint", t.sprint || "\u2014"]);
    fields.push(["Created", when(t.created)], ["Updated", when(t.updated)], ["ID", t.id]);
    var dl = $("detail-fields");
    dl.textContent = "";
    fields.forEach(function (f) {
      dl.append(el("dt", null, f[0]), el("dd", null, f[1]));
    });
  }

  function describeEvent(ev) {
    var d = ev.data;
    if (!d || typeof d !== "object") return d ? String(d) : "";
    var parts = [];
    var rest = Object.assign({}, d);
    if ("from" in rest && "to" in rest) {
      parts.push(String(rest.from) + " \u2192 " + String(rest.to));
      delete rest.from;
      delete rest.to;
    }
    if (rest.fields && typeof rest.fields === "object") rest = rest.fields;
    else if (rest.changes && typeof rest.changes === "object") rest = rest.changes;
    Object.keys(rest).forEach(function (k) {
      var v = rest[k];
      if (v && typeof v === "object" && "old" in v && "new" in v) {
        v = String(v.old) + " \u2192 " + String(v["new"]);
      } else if (v !== null && typeof v === "object") {
        v = JSON.stringify(v);
      }
      v = String(v);
      if (v.length > 140) v = v.slice(0, 140) + "\u2026";
      parts.push(k + ": " + v);
    });
    return parts.join(" \u00b7 ");
  }

  function renderDetailEvents() {
    var list = $("detail-events");
    list.textContent = "";
    if (!state.detailEvents.length) {
      list.append(el("li", "muted", "No events yet"));
      return;
    }
    state.detailEvents.forEach(function (ev) {
      var li = el("li");
      li.append(el("span", "kind", ev.kind));
      var tm = el("time", null, ago(ev.ts));
      tm.dateTime = ev.ts || "";
      tm.title = when(ev.ts);
      li.append(tm);
      var text = describeEvent(ev);
      if (text) li.append(el("span", "data", text));
      list.append(li);
    });
  }

  // ------------------------------------------------------------ fetching

  function applyTasks(tasks) {
    Object.keys(state.pending).forEach(function (id) {
      for (var i = 0; i < tasks.length; i++) {
        if (tasks[i].id === id) Object.assign(tasks[i], state.pending[id]);
      }
    });
    state.tasks = tasks;
  }

  function loadProjects() {
    return api("GET", "/api/projects").then(function (data) {
      state.projects = (data && data.projects) || [];
      var names = state.projects.map(function (p) { return p.name; });
      var next = pickProject(names);
      if (next !== state.project) switchProject(next, false);
      renderProjectPicker();
    });
  }

  function refresh() {
    var gen = state.gen, p = state.project, squad = state.squad;
    var q = p ? "?project=" + enc(p) : "";
    var tq = q + (p && squad !== ALL && state.view === "board" ? "&squad=" + enc(squad) : "");
    var needBaseline = state.latestId === null;
    return Promise.all([
      api("GET", "/api/tasks" + tq).catch(function (err) {
        // Unknown squad in the URL: show that instead of an empty board.
        if (err.status === 404 && tq !== q) return { tasks: [], missing: err.message };
        throw err;
      }),
      p ? api("GET", "/api/sprints" + q).catch(function () { return { sprints: [] }; })
        : Promise.resolve({ sprints: [] }),
      needBaseline ? api("GET", "/api/events?limit=1" + (p ? "&project=" + enc(p) : ""))
                   : Promise.resolve(null),
      p ? api("GET", "/api/squads" + q).catch(function (err) {
        if (err.status === 404) throw err; // project vanished
        return { squads: [] };
      }) : Promise.resolve({ squads: [] })
    ]).then(function (res) {
      if (gen !== state.gen) return;
      applyTasks((res[0] && res[0].tasks) || []);
      state.squadMissing = (res[0] && res[0].missing) || null;
      state.sprints = (res[1] && res[1].sprints) || [];
      if (res[2]) state.latestId = res[2].latest_id || 0;
      state.squadRows = (res[3] && res[3].squads) || [];
      state.squadsFor = p;
      renderSprintPicker();
      renderSquadPicker();
      render();
      renderDetail();
      if (state.openId) fetchDetail();
    });
  }

  function switchProject(name, persist) {
    state.project = name;
    state.gen++;
    state.latestId = null;
    state.tasks = [];
    state.sprints = [];
    state.sprintFor = null;
    state.squadRows = [];
    state.squadsFor = null;
    state.squadMissing = null;
    if (persist) writeStore(name);
    closeDetail();
  }

  // ------------------------------------------------------------ polling

  function schedule(ms) {
    if (pollTimer) clearTimeout(pollTimer);
    pollTimer = setTimeout(tick, ms);
  }

  function tick() {
    pollTimer = null;
    if (document.hidden) { setLive("paused"); return; }
    if (polling) return;
    polling = true;
    var again = POLL_MS;
    step().then(function (more) {
      setLive("live");
      if (more) again = 0;
    }, function (err) {
      setLive("reconnecting");
      if (err && err.status === 404) state.ready = false; // project vanished
    }).then(function () {
      polling = false;
      if (!document.hidden) schedule(again);
      else setLive("paused");
    });
  }

  // One poll. Resolves true when more events are waiting.
  function step() {
    if (!state.ready) {
      return loadProjects().then(function () { return refresh(); })
        .then(function () { state.ready = true; return false; });
    }
    if (state.latestId === null) return refresh().then(function () { return false; });
    var gen = state.gen;
    var q = "/api/events?since=" + state.latestId +
            (state.project ? "&project=" + enc(state.project) : "");
    return api("GET", q).then(function (data) {
      if (gen !== state.gen) return true;
      var events = (data && data.events) || [];
      if (data.latest_id < state.latestId) {
        // The store was reset or replaced: start over.
        state.latestId = data.latest_id;
        return refresh().then(function () { return false; });
      }
      if (!events.length) {
        if (++state.quietPolls >= PROJECTS_EVERY) {
          state.quietPolls = 0;
          return loadProjects().then(function () { return false; });
        }
        return false;
      }
      state.quietPolls = 0;
      state.latestId = data.more ? events[events.length - 1].id : data.latest_id;
      var projectsChanged = events.some(function (e) { return /^project/.test(e.kind || ""); });
      return (projectsChanged ? loadProjects() : Promise.resolve())
        .then(function () { return refresh(); })
        .then(function () { return !!data.more; });
    });
  }

  // ------------------------------------------------------------ wiring

  projSel.addEventListener("change", function () {
    switchProject(projSel.value, true);
    state.squad = ALL; // squads belong to one project
    syncUrl();
    renderSquadPicker();
    render();
    refresh().catch(function (err) { showNotice("Couldn't load tasks: " + err.message); });
  });
  squadSel.addEventListener("change", function () {
    go(routeUrl("board", squadSel.value));
  });
  // In-page navigation for links marked data-route (plain links still work).
  document.addEventListener("click", function (e) {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var a = e.target.closest ? e.target.closest("a[data-route]") : null;
    if (!a || a.origin !== window.location.origin) return;
    e.preventDefault();
    go(a.pathname + a.search);
  });
  window.addEventListener("popstate", applyRoute);
  sprintSel.addEventListener("change", function () {
    state.sprint = sprintSel.value;
    render();
  });
  $("needs").addEventListener("click", function () {
    state.needsOnly = !state.needsOnly;
    render();
  });
  $("notice-close").addEventListener("click", clearNotice);

  ["status", "priority", "owner"].forEach(function (field) {
    $("detail-" + field).addEventListener("change", function (e) {
      if (!state.openId) return;
      var f = {};
      f[field] = e.target.value;
      edit(state.openId, f);
    });
  });
  $("detail-notes").addEventListener("input", function () {
    $("detail-notes-state").textContent = "unsaved";
  });
  $("detail-notes-save").addEventListener("click", function () {
    var id = state.openId;
    if (!id) return;
    var notes = $("detail-notes");
    var value = notes.value;
    $("detail-notes-state").textContent = "saving\u2026";
    edit(id, { notes: value }).then(function () {
      if (state.openId !== id) return;
      var t = findTask(id);
      if (t && t.notes === value) {
        notes.dataset.base = value;
        $("detail-notes-state").textContent = "saved";
      } else {
        $("detail-notes-state").textContent = state.errors[id] ? "not saved" : "";
      }
    });
  });
  $("detail-close").addEventListener("click", closeDetail);
  dialog.addEventListener("close", onDialogClosed);
  dialog.addEventListener("click", function (e) {
    if (e.target === dialog) closeDetail(); // backdrop click
  });
  document.addEventListener("keydown", function (e) {
    // Fallback for browsers without a native modal <dialog>.
    if (e.key === "Escape" && dialog.open && !dialog.showModal) closeDetail();
  });
  document.addEventListener("visibilitychange", function () {
    if (document.hidden) {
      if (pollTimer) { clearTimeout(pollTimer); pollTimer = null; }
      setLive("paused");
    } else {
      schedule(0);
    }
  });
  // Keep the "5m ago" labels honest while nothing changes.
  setInterval(function () { if (!document.hidden && state.ready) render(); }, 60000);

  (function initRoute() {
    var r = parseRoute();
    state.view = r.view;
    state.squad = r.squad;
    var m = /[?&]project=([^&]*)/.exec(window.location.search);
    if (m) {
      try { state.urlProject = decodeURIComponent(m[1].replace(/\+/g, " ")); } catch (e) { /* ignore */ }
    }
  })();

  setLive("connecting");
  schedule(0);
})();
