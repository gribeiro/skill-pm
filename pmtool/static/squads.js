// PM local board: the squad views (the /squads overview of squad cards and
// the squad filter that switches the board to /squad/<name>).
import {
  $, ALL, STATUS_LABEL, el, feature, go, hasSquads, routeUrl, squadLabel, state
} from "/core.js";
import { openDetail } from "/detail.js";
import { metaGap } from "/meta-line.js";

var squadSel = $("squad"), squadsGrid = $("squads-grid");

export function renderSquadPicker() {
  var wrap = $("squad-wrap");
  var board = state.project !== ALL && (hasSquads() || state.squad !== ALL);
  wrap.hidden = !(board && state.view === "board");
  // Filled off the Board too: nav-room.js measures the header as the
  // Board's on every view, this picker as wide as it is there.
  if (!board) return;
  squadSel.textContent = "";
  squadSel.append(new Option("All squads", ALL));
  var known = {};
  known[ALL] = true;
  state.squadRows.forEach(function (r) {
    known[r.name] = true;
    squadSel.append(new Option(squadLabel(r.name), r.name));
  });
  // An archived squad is listed only while it is the one picked.
  var gone = (state.squadArchived || []).indexOf(state.squad) >= 0 ? " (archived)" : " (unknown)";
  if (!known[state.squad]) squadSel.append(new Option(state.squad + gone, state.squad));
  squadSel.value = state.squad;
}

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


function plural(n, word) { return n + " " + word + (n === 1 ? "" : "s"); }

function findTask(slug) {
  return state.tasks.filter(function (x) { return x.slug === slug; })[0];
}

// A task title (or its slug when it is not loaded) that opens its sheet.
function taskButton(slug, title) {
  var b = el("button", "link task-link", title || slug);
  b.type = "button";
  b.addEventListener("click", function () {
    var task = findTask(slug);
    if (task) openDetail(task.id);
  });
  return b;
}

// Blocked tasks owned by pm: they wait on the supervisor PM, not on you.
function escalationList(slugs) {
  var box = el("div", "running squad-escalations");
  var h = el("h3", null, "Waiting on the supervisor PM");
  box.append(h);
  var ul = el("ul");
  slugs.forEach(function (slug) {
    var task = findTask(slug);
    var li = el("li");
    li.dataset.slug = slug;
    li.append(taskButton(slug, task && task.title));
    ul.append(li);
  });
  box.append(ul);
  return box;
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
  stats.append(stat("needs you", r.needs_you || 0, "you"));
  var esc = r.escalations || 0;
  if (esc) {
    var e = stat(esc === 1 ? "escalation" : "escalations", esc, "escalated");
    e.title = plural(esc, "blocked task") + " waiting on the supervisor PM";
    stats.append(e);
  }
  stats.append(stat("in progress", counts.in_progress || 0),
               stat("ready", (r.ready || []).length),
               stat("blocked", counts.blocked || 0, "blocked"),
               stat("review", counts.review || 0));
  c.append(stats);

  var run = el("div", "running");
  var runHead = el("h3", null, "Running");
  if (!r.supervisor && r.squad && r.squad.lead_pid && r.status === "running") {
    runHead.append(metaGap(), el("span", "muted", "lead pid " + r.squad.lead_pid));
  }
  run.append(runHead);
  var running = r.running || [];
  if (!running.length) run.append(el("p", "muted small", "Nothing in progress"));
  else {
    var ul = el("ul");
    running.forEach(function (t) {
      var li = el("li");
      li.append(taskButton(t.slug, t.title));
      if (t.owner) li.append(el("span", "muted small", " " + t.owner));
      ul.append(li);
    });
    run.append(ul);
  }
  c.append(run);
  var escTasks = r.escalation_tasks || [];
  if (escTasks.length) c.append(escalationList(escTasks));
  c.append(routeLink("Open board", routeUrl("board", r.name), "open-board"));
  return c;
}

export function renderSquads() {
  $("goal").hidden = true;
  var rows = state.squadRows;
  var any = hasSquads();
  var loaded = state.project !== ALL && state.squadsFor === state.project;
  $("squads-empty").hidden = !loaded || any;
  $("squads-empty-project").textContent = state.project;
  squadsGrid.hidden = !any;
  var sum = $("squads-summary");
  if (!any) { squadsGrid.textContent = ""; sum.textContent = ""; return; }
  squadsGrid.replaceChildren.apply(squadsGrid, rows.map(squadCard));
  var open = 0, done = 0, needs = 0, esc = 0;
  rows.forEach(function (r) {
    open += r.open_total || 0; done += r.done || 0;
    needs += r.needs_you || 0; esc += r.escalations || 0;
  });
  var n = rows.filter(function (r) { return !r.supervisor; }).length;
  var parts = [plural(n, "squad"), open + " open", done + " done", needs + (needs === 1 ? " needs you" : " need you")];
  if (esc) parts.push(plural(esc, "escalation"));
  // The page head's one sentence (css/820-page-head.css).
  var text = parts.join(", ");
  if (sum.textContent !== text) sum.textContent = text;
}

export function bindSquads() {
  squadSel.addEventListener("change", function () {
    go(routeUrl("board", squadSel.value));
  });
}

feature({ name: "squads", order: 30, bind: bindSquads, ui: { renderSquadPicker: renderSquadPicker } });
