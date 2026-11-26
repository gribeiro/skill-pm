// PM local board: the squad views (the /squads overview of squad cards and
// the squad filter that switches the board to /squad/<name>).
import {
  $, ALL, STATUS_LABEL, el, go, hasSquads, routeUrl, squadLabel, state
} from "/core.js";
import { openDetail } from "/detail.js";

var squadSel = $("squad"), squadsGrid = $("squads-grid");

export function renderSquadPicker() {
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
    runHead.append(el("span", "muted", " · lead pid " + r.squad.lead_pid));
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
  c.append(routeLink("Open board →", routeUrl("board", r.name), "open-board"));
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
  if (!any) { squadsGrid.textContent = ""; $("summary").textContent = ""; return; }
  squadsGrid.replaceChildren.apply(squadsGrid, rows.map(squadCard));
  var open = 0, done = 0, needs = 0;
  rows.forEach(function (r) { open += r.open_total || 0; done += r.done || 0; needs += r.needs_you || 0; });
  var n = rows.filter(function (r) { return !r.supervisor; }).length;
  $("summary").textContent = [n + (n === 1 ? " squad" : " squads"), open + " open",
                              done + " done", needs + " need you"].join(" · ");
}

export function bindSquads() {
  squadSel.addEventListener("change", function () {
    go(routeUrl("board", squadSel.value));
  });
}
