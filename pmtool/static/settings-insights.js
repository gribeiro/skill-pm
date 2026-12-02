// PM local board: Settings > Project's "Insights at sprint end" switch, the
// project pref insights.auto (`pm prefs set insights.auto false`; on by
// default). On: closing a sprint starts the Insights analyst, which writes
// three to five checked conclusions on the Insights page (pmtool/
// insights_run.py, docs/insights-store.md section 13). It reads GET
// /api/prefs?project=<name> and a change goes to PUT /api/prefs. A poll
// that brings an insights.* pref refetches the setting.
import { api, el, enc, errorText, feature, state } from "/core.js";
import { projectRow } from "/settings-project.js";
import { settingsProject } from "/settings.js";
// Loaded first, so its rows (QA at sprint end, then the QA budget, which
// imports settings-qa.js) come before this one.
import "/settings-qa-budget.js";

var KEY = "insights.auto";
var cfg = {};          // project -> {auto, turns, budget} or "loading"
var saving = false;
var row = null;        // {wrap, input, state, error, limits, for}

function setState(text, err) {
  row.state.textContent = text;
  row.error.hidden = !err;
  row.error.textContent = err || "";
}

function parse(view) {
  var p = (view && view.prefs) || {};
  var turns = typeof p["insights.max_turns"] === "number" && p["insights.max_turns"] > 0 ? p["insights.max_turns"] : 40;
  var budget = typeof p["insights.budget_usd"] === "number" && p["insights.budget_usd"] > 0 ? p["insights.budget_usd"] : 2;
  return { auto: p[KEY] !== false, turns: turns, budget: budget };
}

function fetchFor(name) {
  cfg[name] = "loading";
  api("GET", "/api/prefs?project=" + enc(name)).then(function (v) {
    cfg[name] = parse(v);
    var p = settingsProject();
    if (p && p.name === name) show(cfg[name]);
  }, function (err) {
    delete cfg[name];
    var p = settingsProject();
    if (p && p.name === name) setState("", errorText("Couldn't read the Insights setting: ", err));
  });
}

function show(c) {
  row.input.disabled = false;
  if (!saving && row.input.checked !== c.auto) row.input.checked = c.auto;
  var limits = "Each run takes at most " + c.turns + " turns and $" + c.budget + " (insights.max_turns, insights.budget_usd).";
  if (row.limits.textContent !== limits) row.limits.textContent = limits;
}

// A click while a save is out is sent after it (the box shows the wish).
function save() {
  var p = settingsProject();
  if (!p) return;
  if (saving) { row.queued = true; return; }
  var on = row.input.checked;
  saving = true;
  setState("Saving…", "");
  api("PUT", "/api/prefs", { scope: "project", project: p.name, key: KEY, value: on }).then(function (v) {
    saving = false;
    cfg[p.name] = parse(v);
    setState("Saved", "");
    if (row.queued && row.input.checked !== cfg[p.name].auto) { row.queued = false; save(); return; }
    row.queued = false;
    show(cfg[p.name]);
  }, function (err) {
    saving = false;
    row.queued = false;
    row.input.checked = !on;
    setState("Not saved", err.message);
  });
}

function build() {
  var wrap = el("div", "settings-field settings-switch settings-insights");
  var top = el("div", "settings-field-top");
  var label = el("label");
  var input = el("input");
  input.type = "checkbox";
  input.id = "set-insights-auto";
  input.disabled = true; // until the setting is read
  label.append(input, document.createTextNode("Insights at sprint end"));
  var stateEl = el("span", "settings-state small", "");
  stateEl.setAttribute("role", "status");
  top.append(label, stateEl);
  var help = el("p", "small settings-help settings-effect",
                "On: closing a sprint starts the analyst, an AI, which reads the project and writes three to five conclusions on the Insights page; pm checks every figure first. " +
                "Off: it runs only when you ask (Look again on the Insights page, or pm insights write). It uses the assistant's model (Settings > Assistant).");
  help.id = "set-insights-help";
  var limits = el("p", "muted small settings-help", "…");
  limits.id = "set-insights-limits";
  var error = el("p", "field-error");
  error.id = "set-insights-err";
  error.hidden = true;
  input.setAttribute("aria-describedby", help.id + " " + limits.id + " " + error.id);
  wrap.append(top, help, limits, error);
  row = { wrap: wrap, input: input, state: stateEl, error: error, limits: limits, for: null };
  input.addEventListener("change", save);
  return wrap;
}

function render(p) {
  if (!row) return;
  if (row.for !== p.name) {
    row.for = p.name;
    setState("", "");
    row.input.disabled = true;
    row.limits.textContent = "…";
  }
  var c = cfg[p.name];
  if (!c) fetchFor(p.name);
  else if (c !== "loading") show(c);
}

// An insights.* pref changed (the CLI, another tab): read it again.
function onEvents(events) {
  (events || []).forEach(function (e) {
    var d = e && e.data && typeof e.data === "object" ? e.data : {};
    var mine = /^pref_(set|unset)$/.test(e.kind || "") && /^insights\./.test(String(d.key || ""));
    if (mine && cfg[e.project] && cfg[e.project] !== "loading") delete cfg[e.project];
  });
  var p = settingsProject();
  if (p && row && state.view === "settings" && !cfg[p.name]) fetchFor(p.name);
}

projectRow({ after: "test_cmd", build: build, render: render });

feature({ name: "settings-insights", order: 371, onEvents: onEvents });
