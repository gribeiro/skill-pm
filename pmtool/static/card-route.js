// PM local board: a route chip on each open card whose task will not go to
// the project's default model (docs/spikes/mixed-model-routing.md 7, build
// task 6), from GET /api/route-map/<project>: one request per project for
// the whole board.
//   - "gpt-6.2-sol · Codex" (pm worker launch on runner codex), "opus ·
//     Claude" (runner claude), "sonnet" (the PM host's own sub-agent); a
//     task that can't start shows "gpt-6.2-sol · can't start" in the
//     failed-chip style, whatever its model. A default-routed card that
//     can start shows nothing;
//   - the chip's title says where and how ("Routed to gpt-6.2-sol (set on
//     this task); starts with pm worker launch (runner codex)"), and the
//     same sentence is in the chip as visually hidden text; the task sheet
//     says it in plain sight under the Model row ("How it starts: ...", or
//     "Can't start: ..."), so the reason is never colour or hover alone;
//   - runs.js's runChips() adds the chip and runKey() includes routeKey(),
//     so a card is rebuilt only when its chip changed;
//   - the map is fetched again only when what routing reads changed: an
//     open task's model, size, priority, squad or labels (a task added or
//     edited, by the sheet, a bulk edit, a poll), or a rule, model, squad or
//     project event; never while an edit is on its way (its answer could be
//     the old route).
import { $, ALL, api, el, enc, feature, findTask, state, ui } from "/core.js";

var RUNNER = { codex: "Codex", claude: "Claude", command: "command" };
var maps = {};     // project -> {tasks, host} of the last answer
var fetched = {};  // project -> signature the answer was for
var asking = {};   // project -> signature of the request in flight
var gen = 0;       // bumped by rule, model, squad and project events

// ------------------------------------------------------------ text

// The route entry of `t`, or null.
function entryOf(t) {
  var m = t && maps[t.project];
  return m && m.tasks[t.slug] || null;
}

// Whether a card shows a chip for entry `r`: not the project default, or
// it can't start.
export function chipShown(r) {
  return !!r && !!r.launch && (!r.default || r.launch.how === "none");
}

// {model, how, cant, start, fallback, title} for entry `r` (null: no
// chip). `model` is the model it will run on (a fallback the user set, when
// the routed one can't start); `start` how it starts, or why it can't.
export function chipParts(r) {
  if (!chipShown(r)) return null;
  var L = r.launch, cant = L.how === "none", fb = L.fallback_from ? L.why : "";
  var p = { model: cant ? r.model : L.model || r.model, how: "", cant: cant, fallback: fb };
  if (cant) {
    p.how = "can't start";
    p.start = L.why;
    p.title = "Routed to " + r.model + " (" + r.why + "); " + (fb ? L.why : "can't start: " + L.why);
    return p;
  }
  if (L.how === "worker_launch") {
    p.how = RUNNER[L.runner] || L.runner || "";
    var flags = [];
    if (fb) flags.push("--model " + L.model);
    if (/ --runner /.test(L.command || "")) flags.push("--runner " + L.runner);
    p.start = "pm worker launch " + (flags.length ? flags.join(" ") : "(runner " + L.runner + ")");
  } else {
    p.start = "as the host's own sub-agent (model " + (L.host_model || p.model) + ")";
  }
  p.title = "Routed to " + r.model + " (" + r.why + "); " + (fb ? fb + "; " : "") + "starts " +
    (L.how === "worker_launch" ? "with " : "") + p.start;
  return p;
}

// The sheet's line: "How it starts: pm worker launch (runner codex)." or
// "Can't start: the codex program is not on PATH.".
export function startLine(p) {
  if (!p) return "";
  if (p.cant) return "Can't start: " + p.start + ".";
  return "How it starts: " + p.start + (p.fallback ? " (" + p.fallback + ")" : "") + ".";
}

// ------------------------------------------------------------ cards

// runs.js's runKey(): what the chip shows, or null.
export function routeKey(t) {
  var p = chipParts(entryOf(t));
  return p ? [p.model, p.how, p.title] : null;
}

// runs.js's runChips(): the chip, or null.
export function routeChip(t) {
  var p = chipParts(entryOf(t));
  if (!p) return null;
  var c = el("span", "run-chip route-chip" + (p.cant ? " failed" : ""));
  c.dataset.route = entryOf(t).launch.how;
  c.title = p.title;
  c.append(el("span", "route-model", p.model));
  if (p.how) {
    var how = el("span", "route-how");
    var dot = el("span", null, "· ");
    dot.setAttribute("aria-hidden", "true");
    how.append(dot, el("span", "sr-only", ", "), p.how);
    c.append(how);
  }
  c.append(el("span", "sr-only", ". " + p.title));
  return c;
}

// ------------------------------------------------------------ fetching

function projects() {
  if (state.project !== ALL) return state.project ? [state.project] : [];
  var seen = {};
  state.tasks.forEach(function (t) { if (t.project) seen[t.project] = 1; });
  return Object.keys(seen).sort();
}

// What routing reads of `project`'s open tasks, plus the events' counter.
function sigOf(project) {
  var rows = [];
  state.tasks.forEach(function (t) {
    if (t.project !== project || t.status === "done") return;
    rows.push([t.slug, t.model || "", t.size || "", t.priority || "", t.squad || "",
               (t.labels || []).slice().sort()]);
  });
  rows.sort(function (a, b) { return a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0; });
  return JSON.stringify([gen, rows]);
}

function editing(project) {
  return Object.keys(state.pending).some(function (id) {
    var t = findTask(id);
    return !t || t.project === project;
  });
}

function sync() {
  if (!state.ready) return;
  projects().forEach(function (p) {
    var sig = sigOf(p);
    if (fetched[p] === sig || asking[p] === sig || editing(p)) return;
    asking[p] = sig;
    api("GET", "/api/route-map/" + enc(p)).then(function (d) {
      if (asking[p] !== sig) return; // a newer request is on its way
      delete asking[p];
      fetched[p] = sig;
      var next = { tasks: (d && d.tasks) || {}, host: d && d.host };
      var same = maps[p] && JSON.stringify(maps[p]) === JSON.stringify(next);
      maps[p] = next;
      if (!same) ui.render();
      else sheetLine();
    }, function () {
      if (asking[p] === sig) delete asking[p];
      // Keep the old chips; the next change or render asks again.
    });
  });
}

// ------------------------------------------------------------ the sheet

function sheetLine() {
  var sec = $("detail-route");
  if (!sec) return;
  var line = $("detail-route-start");
  if (!line) {
    line = el("p", "route-start");
    line.id = "detail-route-start";
    var why = $("detail-route-why");
    if (why) why.after(line);
    else sec.prepend(line);
  }
  var t = state.openId && findTask(state.openId);
  var text = t && t.status !== "done" ? startLine(chipParts(entryOf(t))) : "";
  line.hidden = !text;
  line.classList.toggle("cant", /^Can't/.test(text));
  if (line.textContent !== text) line.textContent = text;
}

function render() {
  sync();
  sheetLine();
}

function onEvents(events) {
  if (events.some(function (e) {
    return e.kind === "route_rule" || e.kind === "project" || e.kind === "squad" || /^model_/.test(e.kind || "");
  })) {
    gen++;
    sync();
  }
}

feature({ name: "card-route", order: 785, render: render, onEvents: onEvents });
