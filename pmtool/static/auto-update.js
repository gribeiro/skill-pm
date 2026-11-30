// PM local board: Settings > Updates, the automatic update (pmtool/
// auto_update.py; docs/releasing.md, "Updating an install").
//   - the switch "Update automatically" is the global pref update.auto (on
//     unless false; `pm prefs set update.auto false --global`), saved with
//     PUT /api/prefs like every board preference;
//   - the facts come from GET /api/auto-update: the installed version, the
//     newest release and the time of the last check when known, the next
//     check, the last automatic update, and the reason line: why the last
//     check did not update (in plain words), or why this board never checks;
//   - Check now is POST /api/auto-update/check: it answers at once and the
//     page reads the status again every two seconds until the check is
//     done. An update moves the board server to the new code, and the page
//     shows its usual new-version reload notice (stale.js);
//   - app_update events (pm update, by hand or automatic, logged under no
//     project) get an Activity sentence, and bring the section up to date.
import { api, el, errorText, eventKind, feature, state } from "/core.js";
import { announce } from "/keys.js";
import { settingsSection } from "/settings.js";

var KEY = "update.auto";
var POLL_MS = 2000, POLL_MAX = 150;   // five minutes at most
var row = null;        // the section's parts
var last = null;       // the latest GET /api/auto-update
var saving = false, polls = 0, pollTimer = null, waitingFor = null;

function when(iso) {
  if (!iso) return "";
  var t = new Date(iso);
  if (isNaN(t.getTime())) return iso;
  return t.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

function fact(name, value, id) {
  var dt = el("dt", null, name), dd = el("dd", null, value);
  if (id) dd.id = id;
  row.facts.append(dt, dd);
}

function setState(text, err) {
  row.state.textContent = text;
  row.error.hidden = !err;
  row.error.textContent = err || "";
}

// The reason line: why nothing happens here, an update under way, or what
// the last check found.
function reason(s) {
  if (s.why_not) return "Not here: " + s.why_not.charAt(0).toUpperCase() + s.why_not.slice(1) + ".";
  if (s.applying) return "Updating from " + (s.applying.from || "?") + " to " + (s.applying.to || "?") + "… The board reloads when it is done.";
  if (s.checking) return "Checking…";
  var c = s.last_check;
  if (!c) return s.enabled ? "No check yet. The first one comes within about an hour of starting the board." : "No check yet.";
  return c.reason || "";
}

function show(s) {
  last = s;
  row.input.disabled = false;
  if (!saving && row.input.checked !== !!s.enabled) row.input.checked = !!s.enabled;
  row.facts.textContent = "";
  fact("Installed", s.installed || "unknown", "set-auto-update-installed");
  var c = s.last_check || {};
  if (c.newest) fact("Newest release", c.newest);
  if (c.at) fact("Last check", when(c.at) + (c.by === "button" ? " (Check now)" : ""));
  if (s.enabled && s.next_check && !s.why_not) fact("Next check", "About " + when(s.next_check));
  if (s.last_auto) fact("Last update from the board", (s.last_auto.from || "?") + " to " + (s.last_auto.to || "?") + ", " + when(s.last_auto.at));
  var text = reason(s);
  if (row.reason.textContent !== text) row.reason.textContent = text;
  row.reason.dataset.kind = s.why_not ? "not-here" : (s.applying ? "updating" : (c.kind || "none"));
  var busy = !!(s.checking || s.applying);
  row.button.disabled = busy || s.can_check === false;
  row.button.textContent = busy ? "Checking…" : "Check now";
  row.button.title = s.can_check === false ? s.why_not : "";
  row.history.textContent = "";
  (s.history || []).forEach(function (h) {
    row.history.append(el("li", null, (h.from || "?") + " to " + (h.to || "?") + ", " + when(h.at) +
      (h.by === "auto" ? " (from the board)" : " (pm update)")));
  });
  row.historyWrap.hidden = !(s.history || []).length;
}

function load() {
  return api("GET", "/api/auto-update").then(function (s) {
    show(s);
    return s;
  }, function (err) {
    setState("", errorText("Couldn't read the update status: ", err));
    throw err;
  });
}

// After Check now: read the status until the check (and an update) ends.
function poll() {
  clearTimeout(pollTimer);
  pollTimer = null;
  if (polls++ > POLL_MAX) { waitingFor = null; return; }
  load().then(function (s) {
    if (s.checking || s.applying) { pollTimer = setTimeout(poll, POLL_MS); return; }
    if (waitingFor) {
      waitingFor = null;
      announce("Check done. " + reason(s));
    }
  }, function () {
    // The server is handing over to the new code: try again.
    pollTimer = setTimeout(poll, POLL_MS);
  });
}

function checkNow() {
  if (row.button.disabled) return;
  row.button.disabled = true;
  row.button.textContent = "Checking…";
  setState("", "");
  api("POST", "/api/auto-update/check", {}).then(function (res) {
    if (res && res.status) show(res.status);
    announce("Checking for a new release…");
    waitingFor = "check";
    polls = 0;
    pollTimer = setTimeout(poll, POLL_MS);
  }, function (err) {
    row.button.disabled = false;
    row.button.textContent = "Check now";
    setState("", errorText("Couldn't start the check: ", err));
  });
}

// A click while a save is out is sent after it (the box shows the wish).
function save() {
  if (saving) { row.queued = true; return; }
  var on = row.input.checked;
  saving = true;
  setState("Saving…", "");
  api("PUT", "/api/prefs", { scope: "global", key: KEY, value: on }).then(function () {
    saving = false;
    setState("Saved", "");
    announce(on ? "Automatic update on" : "Automatic update off: pm no longer checks for releases");
    if (row.queued && row.input.checked !== on) { row.queued = false; save(); return; }
    row.queued = false;
    load().catch(function () {});
  }, function (err) {
    saving = false;
    row.queued = false;
    row.input.checked = !on;
    setState("Not saved", err.message);
  });
}

function build(box) {
  var intro = el("p", "muted settings-intro", "pm keeps itself on the newest release of SkillPM. In a terminal, ");
  intro.append(el("code", "mono", "pm update --check"), document.createTextNode(" says the same and "),
               el("code", "mono", "pm update"), document.createTextNode(" updates now."));
  var wrap = el("div", "settings-field settings-switch settings-auto-update");
  var top = el("div", "settings-field-top");
  var label = el("label");
  var input = el("input");
  input.type = "checkbox";
  input.id = "set-auto-update";
  input.disabled = true; // until the status is read
  label.append(input, document.createTextNode("Update automatically"));
  var stateEl = el("span", "settings-state small", "");
  stateEl.setAttribute("role", "status");
  top.append(label, stateEl);
  var help = el("p", "small settings-help settings-effect",
                "About once a day, when no worker, squad lead, merge or request assistant is running, pm installs the newest release. " +
                "It runs whatever is tagged on the repository's default branch. Turning this off stops every check.");
  help.id = "set-auto-update-help";
  var error = el("p", "field-error");
  error.id = "set-auto-update-err";
  error.hidden = true;
  var facts = el("dl", "settings-facts settings-auto-update-facts");
  var why = el("p", "settings-help settings-auto-update-reason");
  why.id = "set-auto-update-reason";
  why.setAttribute("role", "status");
  input.setAttribute("aria-describedby", help.id + " " + why.id + " " + error.id);
  var actions = el("div", "settings-field settings-auto-update-actions");
  var button = el("button", null, "Check now");
  button.type = "button";
  button.id = "set-auto-update-check";
  button.setAttribute("aria-describedby", why.id);
  actions.append(button, el("p", "muted small settings-help",
    "Checks for a newer release now; with the switch on and nothing running, also installs it."));
  var historyWrap = el("div", "settings-field settings-auto-update-history");
  var hh = el("p", "settings-label", "Recent updates");
  hh.id = "set-auto-update-history-h";
  var history = el("ul", "small");
  history.setAttribute("aria-labelledby", hh.id);
  historyWrap.append(hh, history);
  historyWrap.hidden = true;
  wrap.append(top, help, error);
  box.append(intro, wrap, facts, why, actions, historyWrap);
  row = { input: input, state: stateEl, error: error, facts: facts, reason: why, button: button,
          history: history, historyWrap: historyWrap, queued: false };
  input.addEventListener("change", save);
  button.addEventListener("click", checkNow);
}

function open() {
  row.facts.textContent = "";
  row.facts.append(el("p", "muted", "Loading…"));
  load().then(function (s) {
    if ((s.checking || s.applying) && !pollTimer) { polls = 0; pollTimer = setTimeout(poll, POLL_MS); }
  }, function () {});
}

// An update or a change of the switch elsewhere (the CLI, another tab):
// read the status again while the section is open.
function onEvents(events) {
  if (!row || state.view !== "settings" || state.section !== "updates") return;
  var mine = (events || []).some(function (e) {
    var d = e && e.data && typeof e.data === "object" ? e.data : {};
    return e.kind === "app_update" || (/^pref_(set|unset)$/.test(e.kind || "") && d.key === KEY);
  });
  if (mine && !saving) load().catch(function () {});
}

eventKind("app_update", { board: false, sentence: function (d) {
  return ["Updated SkillPM from " + (d.from || "?") + " to " + (d.to || "?") + (d.by === "auto" ? " automatically" : "")];
} });

settingsSection({ id: "updates", title: "Updates", order: 42,
                  keywords: "update updates automatic upgrade version release new check now pm update",
                  build: build, show: open });

feature({ name: "auto-update", order: 375, onEvents: onEvents });
