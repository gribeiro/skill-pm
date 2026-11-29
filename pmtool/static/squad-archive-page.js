// PM local board: an archived squad's own page (/squad/<name>) and its
// thread (README_AGENTS.md "Archiving a squad"):
//   - under the page head, a banner: "Archived <when>", what that means
//     (its tasks, runs and thread stay readable; its lead isn't launched,
//     resumed or woken and its thread takes no new message) and Restore.
//     A restore that another squad's scope blocks says why in the banner;
//   - the crumb's status says "Archived" and the squad's goal stays (the
//     squad filter says "name (archived)", squads.js), never "unknown";
//   - its message thread stays readable; the box to write in and the
//     lead's question form give way to one line saying the squad is
//     archived (the server refuses a post anyway), and the lead's line
//     says it isn't woken while archived. This applies wherever the thread
//     opens (the archived cards on the Squads page too).
// The command menu has "Restore squad <name>" on that page.
import { $, ALL, SUPERVISOR, ago, el, feature, state, when } from "/core.js";
import { registerCommand } from "/cmdk.js";
import { archivedRow, isArchived, loadRows, onRows, restoreSquad } from "/squad-archive-data.js";
import { onThreadChange } from "/squad-thread.js";

var banner = null, parts = {};

function current() {
  var n = state.squad;
  return state.view === "board" && n && n !== ALL && n !== SUPERVISOR && !state.squadMissing && isArchived(n) ? n : null;
}

function build() {
  banner = el("section", "sq-arch-banner");
  banner.id = "sq-arch-banner";
  banner.setAttribute("aria-labelledby", "sq-arch-banner-title");
  var title = el("p", "sq-arch-banner-title");
  title.id = "sq-arch-banner-title";
  parts.time = el("time");
  title.append("Archived ", parts.time);
  parts.text = el("p", "sq-arch-banner-text",
    "Its tasks, runs and thread stay readable. Its lead isn't launched, resumed or woken, and its thread takes no new messages, until you restore it.");
  parts.btn = el("button", "sq-arch-restore", "Restore");
  parts.btn.type = "button";
  parts.problem = el("p", "sq-arch-problem");
  parts.problem.id = "sq-arch-banner-problem";
  parts.problem.hidden = true;
  parts.btn.setAttribute("aria-describedby", "sq-arch-banner-problem");
  parts.btn.addEventListener("click", function () { restoreHere(parts.btn); });
  var words = el("div", "sq-arch-banner-words");
  words.append(title, parts.text);
  banner.append(words, parts.btn, parts.problem);
  var goal = $("goal");
  goal.after(banner);
}

function restoreHere(from) {
  var name = current();
  if (!name || parts.btn.disabled) return;
  parts.btn.disabled = true;
  parts.btn.textContent = "Restoring…";
  parts.problem.hidden = true;
  restoreSquad(name, false).then(function (r) {
    parts.btn.disabled = false;
    parts.btn.textContent = "Restore";
    if (r.ok) return;
    parts.problem.textContent = r.text;
    parts.problem.hidden = false;
    if (from && from.isConnected) from.focus();
  });
}

function paintPage() {
  var name = current();
  if (!banner && !name) return;
  if (!banner) build();
  banner.hidden = !name;
  if (!name) { parts.problem.hidden = true; return; }
  loadRows();
  var row = archivedRow(name), at = row && row.archived_at;
  parts.btn.setAttribute("aria-label", "Restore squad " + name);
  if (parts.time.dataset.ts !== (at || "")) {
    parts.time.dataset.ts = at || "";
    parts.time.dateTime = at || "";
    parts.time.title = at ? when(at) : "";
    parts.time.textContent = at ? ago(at) : "";
  }
  var st = $("crumb-status");
  st.hidden = false;
  st.textContent = "Archived";
  st.dataset.status = "archived";
  var goal = $("goal");
  if (row && row.goal) {
    goal.hidden = false;
    if (goal.textContent !== String(row.goal)) goal.textContent = String(row.goal);
  }
}

// ------------------------------------------------------------ the thread

var threadLine = null;

function paintThread(cur) {
  var dlg = $("sq-thread");
  if (!dlg) return;
  var name = cur && cur.project === state.project ? cur.name : null;
  var off = !!name && isArchived(name);
  var compose = dlg.querySelector(".sq-compose"), q = dlg.querySelector(".sq-q-box");
  if (!threadLine) {
    threadLine = el("p", "sq-arch-closed");
    threadLine.id = "sq-arch-closed";
    compose.after(threadLine);
  }
  threadLine.hidden = !off;
  if (compose.hidden !== off) compose.hidden = off;
  if (q) q.classList.toggle("sq-arch-gone", off);
  if (!off) return;
  var t = "Squad " + name + " is archived, so its thread is read only. Restore it to write to its lead.";
  if (threadLine.textContent !== t) threadLine.textContent = t;
  var detail = dlg.querySelector(".sq-lead-detail");
  var d = "The squad is archived: its lead isn't launched, resumed or woken until you restore it.";
  if (detail && detail.textContent !== d) { detail.textContent = d; detail.hidden = false; }
  var empty = dlg.querySelector(".sq-msg-empty");
  if (empty && /^Nothing written yet/.test(empty.textContent)) empty.textContent = "Nothing was written in this thread.";
  if (compose.contains(document.activeElement)) $("sq-scroll").focus();
}

var lastCur = null;
onThreadChange(function (cur) { lastCur = cur; paintThread(cur); });

function render() {
  if (!state.ready) return;
  paintPage();
  if (lastCur) paintThread(lastCur);
}

registerCommand(function () {
  var name = current();
  if (!name) return [];
  return [{ id: "squads:restore", title: "Restore squad " + name, group: "Squads", keywords: "archive unarchive",
            run: function () { restoreHere(parts.btn); } }];
});

onRows(function () { if (current()) paintPage(); });

feature({ name: "squad-archive-page", order: 835, render: render });
