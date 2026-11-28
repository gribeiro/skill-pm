// PM local board: Settings > Data, where pm keeps its data (GET /api/home,
// as `pm home status --json`): the data folder, the database, why that one
// was chosen, and warnings (a network drive or a file-sync folder). When
// the data is still in the old home inside Claude Code's folder it says a
// migration is available and gives the commands; there is no button,
// because `pm home migrate` needs this board server stopped first.
import { api, el, errorText, eventKind, feature } from "/core.js";
import { settingsSection } from "/settings.js";

var box = null, facts = null, notes = null;

var STATE = {
  override: "Set by PM_DB or PM_HOME in the server's environment.",
  old: "In the old home inside Claude Code's folder.",
  migrating: "A move to the ServicePM home has started and not finished.",
  migrated: "In the ServicePM home (moved there from the old home).",
  home: "In the ServicePM home.",
  fresh: "In the ServicePM home."
};

function fact(name, value, mono) {
  facts.append(el("dt", null, name), el("dd", mono ? "mono" : null, value));
}

function command(text) {
  return el("code", "mono", text);
}

function para(cls, parts) {
  var p = el("p", cls);
  parts.forEach(function (x) { p.append(typeof x === "string" ? document.createTextNode(x) : x); });
  return p;
}

function build(b) {
  box = b;
  facts = el("dl", "settings-facts settings-home-facts");
  notes = el("div", "settings-home-notes");
  notes.setAttribute("role", "status");
  b.append(para("muted settings-intro", [
    "Where pm keeps the database and its other files (squad logs, worker state, plugins, backups). Every agent host (Claude Code, Codex, Antigravity) uses this one place. Read-only; in a terminal, ",
    command("pm home status"), " shows the same."]), facts, notes);
}

function show(s) {
  facts.textContent = "";
  notes.textContent = "";
  fact("Data folder", s.home, true);
  fact("Database", s.db + (s.db_exists ? "" : " (not created yet)"), true);
  fact("Where", STATE[s.state] || s.state);
  fact("Chosen because", s.why ? s.why.charAt(0).toUpperCase() + s.why.slice(1) : "");
  if (s.migrated && s.migrated.from) fact("Moved from", s.migrated.from, true);
  if (s.migration_available) {
    notes.append(para("settings-help settings-home-move", [
      "A move is available, to ", command(s.dest), ". Stop this board first (", command("pm serve --stop"),
      ") and any squad leads or workers, then run ", command("pm home migrate --dry-run"), " and ",
      command("pm home migrate"), " in a terminal. Your data stays in the old folder too until you remove it."]));
  }
  if (s.journal) {
    notes.append(para("field-error", [
      "The move from " + (s.journal.from || "?") + " stopped after step " + (s.journal.step || "(none)") +
      ", so pm commands refuse to run. Finish it with ", command("pm home migrate"), " or undo it with ",
      command("pm home migrate --rollback"), "."]));
  }
  (s.warnings || []).forEach(function (w) { notes.append(el("p", "field-error", w)); });
}

function open() {
  facts.textContent = "";
  notes.textContent = "";
  facts.append(el("p", "muted", "Loading…"));
  api("GET", "/api/home").then(show, function (err) {
    facts.textContent = "";
    facts.append(el("p", "field-error", errorText("Couldn't read where the data is: ", err)));
  });
}

eventKind("home_migrate", { sentence: function () { return ["Moved pm's data to the ServicePM home"]; } });

settingsSection({ id: "data", title: "Data", order: 45, keywords: "data folder home database where migrate move servicepm claude storage location backup",
                  build: build, show: open });

feature({ name: "settings-home", order: 216 });
