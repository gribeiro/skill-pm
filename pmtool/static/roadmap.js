// PM local board: the Roadmap page (/roadmap), the "Plan future sprints"
// mode (docs/roadmap.md). You write the vision; an AI product owner
// proposes a goal per future sprint in a dialogue; you edit, reorder,
// remove and approve the goals; the PM creates sprints and tasks only for
// the approved ones. This module:
//   - registers the page and its ways in: a "Roadmap" link in the header's
//     views after Board (from 1024 px on every view, the row's later items
//     giving way for it: nav-room.js; below, css/800-roadmap.css), a
//     row in the phone's Filters disclosure, G then R, and "Go to Roadmap"
//     and "Plan future sprints" in the command menu;
//   - draws the page frame: the title, the counts, "Plan future sprints",
//     the empty state (what the mode is, and how it differs from Ask the
//     PM), and the vision, which you edit in place;
//   - loads the roadmap (roadmap-data.js) when the page shows, on every
//     roadmap_* event, and every few seconds while the owner works;
//   - leaves the goals to roadmap-list.js and the dialogue to
//     roadmap-dialogue.js.
// A poll never replaces a box you are typing in: the vision's editor and
// the dialogue's boxes are built once and only shown or hidden.
import { $, el, errorText, feature, go, routeUrl, state, ui } from "/core.js";
import { pageRoute } from "/route.js";
import { registerCommand } from "/cmdk.js";
import { goKey } from "/go-keys.js";
import { announce } from "/keys.js";
import { current, hasProject, items, load, onChange, rm, runState, write } from "/roadmap-data.js";

pageRoute("roadmap", "/roadmap");

var RUNNING_MS = 2500, DRAFT_KEY = "pm-roadmap-vision";
var view, sub, plan, status, empty, layout, main, visionSec, visionText, visionForm, visionBox, visionErr;
var link, phoneLink, editing = false, wasOn = false, timer = null, loadedFor = null, stale = true;

function readDraft() { try { return sessionStorage.getItem(DRAFT_KEY + ":" + state.project); } catch (e) { return null; } }
function writeDraft(v) {
  try {
    if (v === null) sessionStorage.removeItem(DRAFT_KEY + ":" + state.project);
    else sessionStorage.setItem(DRAFT_KEY + ":" + state.project, v);
  } catch (e) { /* ignore */ }
}

function build() {
  view = el("section", "roadmap-view page");
  view.id = "roadmap-view";
  view.setAttribute("aria-labelledby", "roadmap-title");
  view.hidden = true;
  var head = el("div", "rm-head page-head"), titles = el("div", "rm-titles page-head-titles"), h = el("h2", null, "Roadmap");
  h.id = "roadmap-title";
  h.tabIndex = -1;
  sub = el("p", "rm-sub page-head-sub");
  titles.append(h, sub);
  plan = el("button", "primary rm-plan", "Plan future sprints");
  plan.type = "button";
  plan.id = "rm-plan";
  plan.addEventListener("click", function () { planFuture(); });
  var acts = el("div", "page-head-acts");
  acts.append(plan);
  head.append(titles, acts);
  status = el("p", "rm-status");
  status.setAttribute("role", "status");
  empty = emptyState();
  layout = el("div", "rm-layout");
  main = el("div", "rm-main");
  main.append(buildVision());
  layout.append(main);
  view.append(head, status, empty, layout);
  document.querySelector("main .wrap").append(view);

  link = el("a", null, "Roadmap");
  link.href = "/roadmap";
  link.id = "nav-roadmap";
  link.dataset.route = "";
  link.title = "Roadmap: plan future sprints (G then R)";
  link.dataset.navFit = "";   // the header's rule for view links (nav-room.js)
  link.setAttribute("aria-current", "false");
  var board = $("nav-board");
  if (board) board.after(link);
  // On a phone, a row of the Filters disclosure (with Inbox and Settings),
  // in the header's page order: after Board, before Insights.
  phoneLink = el("a", "roadmap-open");
  phoneLink.id = "roadmap-open";
  phoneLink.href = "/roadmap";
  phoneLink.dataset.route = "";
  phoneLink.append(roadIcon(), el("span", null, "Roadmap"));
  var next = $("insights-open") || $("settings-open"), bar = document.querySelector("header.top .bar");
  if (next) next.before(phoneLink); else if (bar) bar.append(phoneLink);
  onChange(paint);
}

// Three stops on a line, in the header icons' style (16 px, 1.5 px strokes).
function roadIcon() {
  var NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg");
  [["width", "16"], ["height", "16"], ["viewBox", "0 0 16 16"], ["aria-hidden", "true"], ["focusable", "false"],
   ["class", "header-icon"]].forEach(function (a) { svg.setAttribute(a[0], a[1]); });
  var p = document.createElementNS(NS, "path");
  p.setAttribute("d", "M2 8h12M3.5 8a1.5 1.5 0 1 0 0 .01M8 8a1.5 1.5 0 1 0 0 .01M12.5 8a1.5 1.5 0 1 0 0 .01");
  svg.append(p);
  return svg;
}

function emptyState() {
  var box = el("div", "rm-empty");
  box.append(el("h3", null, "Plan the next sprints with a product owner"),
    el("p", null, "Write where this project should be in a few months. An AI product owner reads it with the " +
      "board, proposes a goal for each of the next sprints and adds its own ideas. You edit, reorder, remove " +
      "and approve them; the PM creates sprints and tasks only for the goals you approve."));
  var p = el("p", "muted");
  p.append("For one feature or change now, use Ask the PM (", el("kbd", null, "C"),
           ") instead: it files tasks right away. The roadmap is for the longer view.");
  box.append(p);
  return box;
}

// ------------------------------------------------------------ the vision

function buildVision() {
  // No label over the vision: the sentence speaks for itself; "Vision" is
  // the region's name and the edit button's ("Edit the vision").
  visionSec = el("section", "rm-vision");
  visionSec.setAttribute("aria-label", "Vision");
  var head = el("div", "rm-vision-row");
  var edit = el("button", "quiet rm-vision-edit", "Edit");
  edit.type = "button";
  edit.id = "rm-vision-edit";
  edit.setAttribute("aria-label", "Edit the vision");
  edit.addEventListener("click", function () { openVision(); });
  visionText = el("p", "rm-vision-text");
  visionText.id = "rm-vision-text";
  head.append(visionText, edit);
  visionForm = el("form", "rm-vision-form");
  visionForm.noValidate = true;
  visionForm.hidden = true;
  var lab = el("label", "field-label", "Where should this project be in three to six months?");
  lab.htmlFor = "rm-vision-box";
  visionBox = el("textarea");
  visionBox.id = "rm-vision-box";
  visionBox.rows = 4;
  visionBox.maxLength = 16000;
  visionBox.dataset.draft = "kept";
  visionBox.placeholder = "For example: the board works offline and on phones, and teams can share one board";
  visionBox.setAttribute("aria-describedby", "rm-vision-err");
  visionBox.addEventListener("input", function () { writeDraft(visionBox.value); visionErr.hidden = true; });
  visionErr = el("p", "field-error");
  visionErr.id = "rm-vision-err";
  visionErr.hidden = true;
  var row = el("div", "row rm-actions"), hint = el("span", "muted small rm-hint");
  hint.append(el("kbd", null, "Ctrl"), "+", el("kbd", null, "Enter"), " saves");
  var cancel = el("button", null, "Cancel"), save = el("button", "primary", "Save vision");
  cancel.type = "button";
  cancel.id = "rm-vision-cancel";
  save.type = "submit";
  save.id = "rm-vision-save";
  cancel.addEventListener("click", function () { closeVision(true); });
  row.append(hint, cancel, save);
  visionForm.append(lab, visionBox, visionErr, row);
  visionForm.addEventListener("submit", function (e) { e.preventDefault(); saveVision(); });
  visionForm.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); saveVision(); }
    else if (e.key === "Escape" && current() && current().vision) { e.preventDefault(); e.stopPropagation(); closeVision(true); }
  });
  visionSec.append(head, visionForm);
  return visionSec;
}

function openVision() {
  var d = current();
  editing = true;
  var draft = readDraft();
  visionBox.value = draft !== null ? draft : (d ? d.vision : "");
  paintVision();
  visionBox.focus();
}

function closeVision(back) {
  editing = false;
  writeDraft(null);
  visionErr.hidden = true;
  paintVision();
  if (back) $("rm-vision-edit").focus();
}

function saveVision() {
  var text = visionBox.value.trim(), d = current();
  if (d && text === d.vision) { closeVision(true); return; }
  write("PUT", "/vision", { vision: text }).then(function () {
    announce(text ? "Vision saved" : "Vision cleared");
    closeVision(!!text);
    if (!text) visionBox.focus();
  }, function (err) {
    visionErr.textContent = errorText("Couldn't save the vision: ", err);
    visionErr.hidden = false;
  });
}

function paintVision() {
  var d = current(), text = d ? d.vision : "";
  var open = editing || !text;
  if (!editing && !text && readDraft() !== null && visionBox.value !== readDraft()) visionBox.value = readDraft();
  visionForm.hidden = !open;
  $("rm-vision-cancel").hidden = !text;
  $("rm-vision-edit").hidden = open;
  visionText.hidden = open;
  if (visionText.textContent !== text) visionText.textContent = text;
}

// ------------------------------------------------------------ painting

function counts(d) {
  var c = d.counts || {}, bits = [];
  var sprints = state.sprints.filter(function (s) { return s.status === "planned" || s.status === "active"; }).length;
  if (sprints) bits.push(sprints + (sprints === 1 ? " sprint planned" : " sprints planned"));
  if (c.approved) bits.push(c.approved + " waiting for the PM");
  if (c.proposed) bits.push(c.proposed + " proposed");
  return bits.join(", ");
}

function paint() {
  if (!view || state.view !== "roadmap") return;
  if (!hasProject()) {
    sub.textContent = "";
    status.textContent = "The roadmap is per project. Pick a project in the header to see its roadmap.";
    empty.hidden = layout.hidden = plan.hidden = true;
    return;
  }
  plan.hidden = false;
  var d = current();
  if (!d) {
    status.textContent = rm.failed ? errorText("Couldn't load the roadmap: ", rm.failed) : "Loading…";
    empty.hidden = layout.hidden = true;
    return;
  }
  status.textContent = "";
  // The project is in the header: the line is the counts alone.
  var text = counts(d);
  if (sub.textContent !== text) sub.textContent = text;
  var blank = !d.vision && !d.messages.length && !d.items.length;
  empty.hidden = !blank;
  layout.hidden = false;
  paintVision();
  if (ui.paintRoadmapList) ui.paintRoadmapList(main);
  if (ui.paintRoadmapDialogue) ui.paintRoadmapDialogue(layout);
  var running = runState().state === "running";
  plan.disabled = false;
  plan.setAttribute("aria-describedby", running ? "rm-run" : "");
  if (timer) clearTimeout(timer);
  timer = running ? setTimeout(load, RUNNING_MS) : null;
}

// "Plan future sprints": the owner needs a vision to plan from; then the
// dialogue takes over (roadmap-dialogue.js starts the run or focuses it).
export function planFuture() {
  if (state.view !== "roadmap") { go(routeUrl("roadmap")); setTimeout(planFuture, 0); return; }
  var d = current();
  if (!d) return;
  if (!d.vision) {
    openVision();
    visionErr.textContent = "Write the vision first: the product owner plans from it.";
    visionErr.hidden = false;
    announce(visionErr.textContent);
    return;
  }
  if (ui.openRoadmapDialogue) ui.openRoadmapDialogue();
}

function render() {
  if (!view) return;
  var on = state.view === "roadmap";
  document.documentElement.classList.toggle("view-roadmap", on);
  view.hidden = !on;
  var cur = on ? "page" : "false", href = routeUrl("roadmap");
  [link, phoneLink].forEach(function (a) {
    if (a.getAttribute("aria-current") !== cur) a.setAttribute("aria-current", cur);
    if (a.getAttribute("href") !== href) a.setAttribute("href", href);
  });
  if (on && !wasOn) view.querySelector("#roadmap-title").focus({ preventScroll: true });
  wasOn = on;
  if (!on) { if (timer) { clearTimeout(timer); timer = null; } return; }
  document.title = "Roadmap · SkillPM";
  if (hasProject() && (stale || loadedFor !== state.project)) {
    stale = false;
    loadedFor = state.project;
    load();
  }
  paint();
}

// Every write logs a roadmap_* event (docs/roadmap.md, section 8); sprint
// events change the planned sprints, which come with the board's refetch.
function onEvents(events) {
  if (!events.some(function (e) { return /^roadmap_/.test(e.kind); })) return;
  if (state.view === "roadmap") load(); else stale = true;
}

export function openRoadmap() {
  if (state.view === "roadmap") { var h = $("roadmap-title"); if (h) h.focus(); return; }
  go(routeUrl("roadmap"));
}

goKey("r", "Roadmap", openRoadmap);

function canGo() { return state.ready && state.projects.length > 0; }
registerCommand({ id: "go:roadmap", title: "Go to Roadmap", group: "Go to", hint: "G R",
  keywords: "roadmap vision future sprints plan product owner goals long term",
  when: function () { return canGo() && state.view !== "roadmap"; },
  run: function () { openRoadmap(); } });
registerCommand({ id: "roadmap:plan", title: "Plan future sprints", group: "Roadmap",
  keywords: "roadmap product owner vision propose goals dialogue",
  when: function () { return canGo() && hasProject(); },
  run: function () { setTimeout(planFuture, 0); } });
registerCommand({ id: "roadmap:approve-all", title: "Approve all proposed goals", group: "Roadmap",
  keywords: "roadmap approve goals product owner",
  when: function () { return state.view === "roadmap" && items("proposed").length > 0; },
  run: function () { if (ui.approveAllRoadmap) setTimeout(ui.approveAllRoadmap, 0); } });

feature({ name: "roadmap", order: 800, bind: build, render: render, onEvents: onEvents,
          ui: { planFuture: planFuture, roadmapVisionEditing: function () { return editing; } } });
