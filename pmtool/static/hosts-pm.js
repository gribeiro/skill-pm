// PM local board: Settings > Project's "Preferred PM" (which AI host is the
// project's PM when several are connected: any, Claude Code, Codex or
// Antigravity) and a small "Connected" list saying who is the PM now.
// GET /api/projects/<name>/hosts reads both (as `pm pm status --json`); a
// change goes to PUT /api/projects/<name>/hosts. The PM role's events
// (pm_claim, pm_demote, pm_release, pm_force) get Activity sentences here
// and make the row read again; heartbeats are not events (docs/hosts.md).
import { api, el, enc, errorText, eventKind, feature, state } from "/core.js";
import { projectRow } from "/settings-project.js";
import { settingsProject } from "/settings.js";

var cfg = {};          // project -> GET payload, or "loading"
var saving = false;
var row = null;        // {wrap, select, state, error, list, pm, for, queued}

var NAMES = { "claude-code": "Claude Code", codex: "Codex", antigravity: "Antigravity" };

function host(d, k, s) {
  var name = NAMES[d[k]] || d[k] || "a host";
  var sid = String(d[s] || "").slice(0, 8);
  return sid ? name + " session " + sid : name;
}

eventKind("pm_claim", { board: false, sentence: function (d) {
  var why = { preferred: " (the preferred PM)", stale: " (the PM before it had gone quiet)",
              ended: " (the PM before it had exited)", forced: " (forced)" }[d.how] || "";
  return [host(d, "host", "session") + " became the PM" + why];
} });
eventKind("pm_demote", { board: false, sentence: function (d) {
  return [host(d, "host", "session") + " is no longer the PM: " + host(d, "by_host", "by_session") + " took over"];
} });
eventKind("pm_release", { board: false, sentence: function (d) {
  return [host(d, "host", "session") + (d.by === "self" ? " gave up the PM role" : " lost the PM role: " +
          (d.by === "you" ? "you released it" : "released by another session"))];
} });
eventKind("pm_force", { board: false, sentence: function (d) {
  return [host(d, "host", "session") + " ran " + (d.command || "a PM-only command") + " without being the PM (forced)"];
} });

function setState(text, err) {
  row.state.textContent = text;
  row.error.hidden = !err;
  row.error.textContent = err || "";
}

function fetchFor(name) {
  var old = cfg[name];
  cfg[name] = "loading";
  api("GET", "/api/projects/" + enc(name) + "/hosts").then(function (c) {
    c.at = Date.now();
    cfg[name] = c;
    var p = settingsProject();
    if (p && p.name === name) show(c);
  }, function (err) {
    if (old && old !== "loading") cfg[name] = old; else delete cfg[name];
    var p = settingsProject();
    if (p && p.name === name) setState("", errorText("Couldn't read who is the PM: ", err));
  });
}

function pmText(c) {
  if (!c.pm) return "Nobody yet. The first host session to claim it becomes the PM.";
  var t = c.pm.label + ", since " + c.pm.since.replace("T", " ").replace("Z", " UTC") + ", last seen " + c.pm.last_seen_ago;
  return c.stale ? t + ". It has gone quiet: the next host to claim takes over." : t + ".";
}

function show(c) {
  if (row.select.options.length !== c.choices.length) {
    row.select.textContent = "";
    c.choices.forEach(function (ch) {
      row.select.append(new Option(ch.value === "any" ? "Any (the first connected host)" : ch.label, ch.value));
    });
  }
  row.select.disabled = false;
  if (!saving && document.activeElement !== row.select && row.select.value !== c.preferred) row.select.value = c.preferred;
  var pm = pmText(c);
  if (row.pm.textContent !== pm) row.pm.textContent = pm;
  // "n" first: an empty list must not match the cleared sig and show nothing.
  var sig = "n" + c.connected.map(function (s) { return s.label + "|" + s.is_pm + "|" + s.last_seen_ago + "|" + subText(s); }).join("\n");
  if (row.list.dataset.sig === sig) return;
  row.list.dataset.sig = sig;
  row.list.textContent = "";
  if (!c.connected.length) {
    row.list.append(el("li", "muted", "No host session ran pm here in the last " + c.connected_minutes + " minutes."));
    return;
  }
  c.connected.forEach(function (s) {
    var li = el("li", "hosts-pm-item");
    li.append(el("span", "hosts-pm-name", s.label));
    if (s.is_pm) li.append(el("span", "hosts-pm-badge", "PM"));
    li.append(el("span", "muted small", "seen " + s.last_seen_ago));
    if (subText(s)) li.append(el("span", "muted small hosts-pm-subs", subText(s)));
    row.list.append(li);
  });
}

// A Codex or Antigravity session's sub-agents (PM_PARENT_SESSION) are on
// its row, not rows of their own: "with 3 sub-agents".
export function subText(s) {
  var n = (s.subagents || []).length;
  return n ? "with " + n + (n === 1 ? " sub-agent" : " sub-agents") : "";
}

// A change while a save is out is sent after it (the select shows the wish).
function save() {
  var p = settingsProject();
  if (!p) return;
  if (saving) { row.queued = true; return; }
  var want = row.select.value;
  saving = true;
  setState("Saving…", "");
  api("PUT", "/api/projects/" + enc(p.name) + "/hosts", { preferred: want }).then(function (c) {
    c.at = Date.now();
    saving = false;
    cfg[p.name] = c;
    setState("Saved", "");
    if (row.queued && row.select.value !== c.preferred) { row.queued = false; save(); return; }
    row.queued = false;
    show(c);
  }, function (err) {
    saving = false;
    row.queued = false;
    var c = cfg[p.name];
    if (c && c !== "loading") row.select.value = c.preferred;
    setState("Not saved", err.message);
  });
}

function build() {
  var wrap = el("div", "settings-field hosts-pm");
  var top = el("div", "settings-field-top");
  var label = el("label", null, "Preferred PM");
  var select = el("select");
  select.id = "set-preferred-pm";
  select.disabled = true; // until the setting is read
  label.htmlFor = select.id;
  var stateEl = el("span", "settings-state small", "");
  stateEl.setAttribute("role", "status");
  top.append(label, stateEl);
  var help = el("p", "muted small settings-help",
                "When several AI hosts work on this project, this one is the PM: it plans, merges and closes sprints. " +
                "Another host is the PM only while this one isn't connected, and gives the role back when it claims it. " +
                "The others work as workers or observers.");
  help.id = "set-preferred-pm-help";
  var error = el("p", "field-error");
  error.id = "set-preferred-pm-err";
  error.hidden = true;
  select.setAttribute("aria-describedby", help.id + " " + error.id);
  var now = el("p", "settings-label hosts-pm-head", "PM now");
  var pm = el("p", "small hosts-pm-now");
  pm.setAttribute("role", "status");
  var head = el("p", "settings-label hosts-pm-head", "Connected");
  head.id = "hosts-pm-connected";
  var list = el("ul", "hosts-pm-list");
  list.setAttribute("aria-labelledby", head.id);
  var how = el("p", "muted small settings-help", "In a terminal: ");
  how.append(el("code", "mono", "pm pm status"), document.createTextNode(" shows the same; "),
             el("code", "mono", "pm pm release"), document.createTextNode(" frees the role; "),
             el("code", "mono", "pm pm set --stale-minutes N"),
             document.createTextNode(" sets how long a quiet PM keeps it."));
  wrap.append(top, select, help, error, now, pm, head, list, how);
  row = { wrap: wrap, select: select, state: stateEl, error: error, list: list, pm: pm, for: null, queued: false };
  select.addEventListener("change", save);
  return wrap;
}

function render(p) {
  if (!row) return;
  if (row.for !== p.name) {
    row.for = p.name;
    setState("", "");
    row.select.disabled = true;
    row.pm.textContent = "…";
    row.list.textContent = "";
    row.list.dataset.sig = "";
  }
  var c = cfg[p.name];
  // Heartbeats are not events, so "seen N min ago" is read again after a minute.
  if (!c || c !== "loading" && Date.now() - c.at > 60000) fetchFor(p.name);
  if (c && c !== "loading") show(c);
}

// The role changed, or a hosts.* pref (the CLI, another tab): read it again.
function onEvents(events) {
  (events || []).forEach(function (e) {
    var d = e && e.data && typeof e.data === "object" ? e.data : {};
    var pref = /^pref_(set|unset)$/.test(e.kind || "") && /^hosts\./.test(String(d.key || ""));
    if ((pref || /^pm_(claim|demote|release)$/.test(e.kind || "")) && cfg[e.project] && cfg[e.project] !== "loading") delete cfg[e.project];
  });
  var p = settingsProject();
  if (p && row && state.view === "settings" && !cfg[p.name]) fetchFor(p.name);
}

projectRow({ after: "worker_model", build: build, render: render });

feature({ name: "hosts-pm", order: 760, onEvents: onEvents });
