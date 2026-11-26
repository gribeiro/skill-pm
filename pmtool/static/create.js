// PM local board: creating a task from the board (POST /api/tasks).
//   - `C` (unless typing, or a dialog or menu is open), the Backlog lane's
//     "+" button and, on a phone, the "New task" button open a modal <dialog>
//     (#create in index.html): title, slug (made from the title until edited),
//     detail, priority, owner, sprint (the filtered open sprint, else the
//     active one) and, on "All projects", a project;
//   - Ctrl/Cmd+Enter creates; Enter in the title goes to the detail; Esc
//     closes, after a "Discard?" prompt when something was typed;
//   - the server's errors show under their field (its `field`), others above
//     the buttons;
//   - the new task goes into state.tasks at once (the next poll refetches
//     it), and its card gets focus and an announcement.
// The dialog is outside #board, so polls never touch what is typed in it.
import {
  $, ALL, NO_SPRINT, OWNERS, PRIORITIES, SPRINT_PREFIX, SUPERVISOR, api, boardEl,
  cssEscape, enc, feature, findTask, showNotice, state, ui
} from "/core.js";
import { announce } from "/keys.js";

var dialog = $("create"), form = $("create-form"), fab = $("new-task-fab");
var F = {
  project: $("create-project"), title: $("create-title"), slug: $("create-slug"),
  detail: $("create-detail"), priority: $("create-priority"), owner: $("create-owner"),
  sprint: $("create-sprint")
};
var FIELDS = ["project", "title", "slug", "detail", "priority", "owner", "sprint"];
var errBox = $("create-error"), confirmBox = $("create-confirm"), save = $("create-save");
var slugEdited = false, saving = false, created = false, returnTo = null, confirmFrom = null;
var sprintSeq = 0, escAt = 0;

// db.slugify: lowercase, runs of anything but a-z0-9 to one dash, trimmed,
// at most 48 characters.
export function slugify(text) {
  var s = String(text).toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/-+/g, "-");
  return s.replace(/^-+|-+$/g, "").slice(0, 48).replace(/^-+|-+$/g, "");
}

function typing(t) {
  if (!t || !t.tagName) return false;
  return /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || t.isContentEditable;
}

function canCreate() { return state.ready && state.projects.length > 0; }
function project() { return state.project !== ALL ? state.project : F.project.value; }

// ------------------------------------------------------------ errors

function fieldError(name, msg) {
  var p = $("create-" + name + "-err"), input = F[name];
  if (!p || !input) return false;
  p.textContent = msg || "";
  p.hidden = !msg;
  if (msg) input.setAttribute("aria-invalid", "true"); else input.removeAttribute("aria-invalid");
  return true;
}

function clearErrors() {
  FIELDS.forEach(function (f) { fieldError(f, ""); });
  errBox.hidden = true;
  errBox.textContent = "";
}

function generalError(msg) {
  errBox.textContent = msg;
  errBox.hidden = false;
}

// ------------------------------------------------------------ filling

function fill(sel, values, value) {
  if (!sel.options.length) values.forEach(function (v) { sel.append(new Option(v, v)); });
  sel.value = value;
}

function syncBranch() {
  var s = slugify(F.slug.value);
  $("create-branch").textContent = "pm/" + (s || "…");
}

// The open sprints of `sprints`: active first, then planned. Default: the
// sprint the board is filtered to, else the active one, else no sprint.
function fillSprints(sprints, mine) {
  var open = sprints.filter(function (s) { return s.status !== "closed"; });
  var sel = F.sprint, wrap = $("create-sprint-wrap");
  sel.textContent = "";
  wrap.hidden = !open.length;
  if (!open.length) return;
  open.forEach(function (s) {
    sel.append(new Option(s.name + (s.status === "active" ? " (active)" : ""), s.name));
  });
  sel.append(new Option("No sprint", ""));
  var active = open.filter(function (s) { return s.status === "active"; })[0];
  var want = active ? active.name : "";
  var picked = mine && state.sprint.indexOf(SPRINT_PREFIX) === 0 ? state.sprint.slice(SPRINT_PREFIX.length) : null;
  if (picked && open.some(function (s) { return s.name === picked; })) want = picked;
  if (mine && state.sprint === NO_SPRINT) want = "";
  sel.value = want;
}

function loadSprints() {
  var p = project(), seq = ++sprintSeq;
  if (p === state.project) { fillSprints(state.sprints, true); return; }
  F.sprint.textContent = "";
  $("create-sprint-wrap").hidden = true; // the server picks the active sprint meanwhile
  api("GET", "/api/sprints?project=" + enc(p)).then(function (data) {
    if (seq === sprintSeq && dialog.open) fillSprints((data && data.sprints) || [], false);
  }, function () { /* leave it to the server's default */ });
}

function reset() {
  var keep = F.project.value;
  clearErrors();
  hideConfirm(false);
  form.reset();
  slugEdited = false;
  created = false;
  saving = false;
  save.disabled = false;
  save.textContent = "Create task";
  form.removeAttribute("aria-busy");
  fill(F.priority, PRIORITIES, "P1");
  fill(F.owner, OWNERS, "pm");
  var all = state.project === ALL;
  $("create-project-wrap").hidden = !all;
  if (all) {
    F.project.textContent = "";
    state.projects.forEach(function (p) { F.project.append(new Option(p.name, p.name)); });
    if (keep && state.projects.some(function (p) { return p.name === keep; })) F.project.value = keep;
  }
  loadSprints();
  syncBranch();
}

// ------------------------------------------------------------ open / close

export function openCreate(from) {
  if (dialog.open) return;
  if (!canCreate()) { announce("There is no project to add a task to yet"); return; }
  returnTo = from || document.activeElement;
  reset();
  dialog.showModal();
  F.title.focus();
}

function dirty() {
  return !!(F.title.value.trim() || F.detail.value.trim() || (slugEdited && F.slug.value.trim()));
}

function showConfirm() {
  confirmFrom = document.activeElement;
  confirmBox.hidden = false;
  $("create-keep").focus();
}

function hideConfirm(refocus) {
  if (confirmBox.hidden) return;
  confirmBox.hidden = true;
  var to = confirmFrom;
  confirmFrom = null;
  if (refocus) (to && to.isConnected && dialog.contains(to) ? to : F.title).focus();
}

// Esc, the close button, Cancel and a backdrop click.
function requestClose() {
  if (saving) return;
  if (!confirmBox.hidden) { hideConfirm(true); return; }
  if (dirty()) { showConfirm(); return; }
  dialog.close();
}

function onClosed() {
  sprintSeq++;
  if (created) return; // focus went to the new card
  var to = returnTo;
  returnTo = null;
  if (to && to.isConnected && to !== document.body) to.focus({ preventScroll: true });
}

// ------------------------------------------------------------ creating

function body() {
  var b = {
    project: project(), title: F.title.value.trim(), slug: slugify(F.slug.value || F.title.value),
    detail: F.detail.value.trim(), priority: F.priority.value, owner: F.owner.value
  };
  // Hidden: the project has no open sprints, or they are still loading;
  // the server then uses the active sprint, as `pm task add` does.
  if (!$("create-sprint-wrap").hidden) b.sprint = F.sprint.value;
  // task-labels: add `b.labels` from the Labels field here.
  return b;
}

function submit() {
  if (saving || !dialog.open) return;
  hideConfirm(false);
  clearErrors();
  var b = body();
  if (!b.title) { fieldError("title", "Add a title."); F.title.focus(); return; }
  if (!b.slug) {
    fieldError("slug", "Add a slug: letters or digits, with dashes between words.");
    F.slug.focus();
    return;
  }
  F.slug.value = b.slug;
  syncBranch();
  saving = true;
  save.disabled = true;
  save.textContent = "Creating…";
  form.setAttribute("aria-busy", "true");
  api("POST", "/api/tasks", b).then(function (task) {
    saving = false;
    created = true;
    dialog.close();
    added(task);
  }, function (err) {
    saving = false;
    save.disabled = false;
    save.textContent = "Create task";
    form.removeAttribute("aria-busy");
    var input = err.field && F[err.field];
    if (input && !input.closest("[hidden]")) {
      fieldError(err.field, err.message);
      input.focus();
      return;
    }
    if (err.status === 405) {
      generalError("The board server is out of date and can't create tasks; run pm serve --ensure, then try again.");
    } else {
      generalError("Couldn't create the task: " + err.message);
    }
    save.focus();
  });
}

// Show the new task now; the poll's task_add event refetches it later.
function added(t) {
  var here = (state.project === ALL || state.project === t.project) &&
             (state.squad === ALL || state.squad === SUPERVISOR) && state.view === "board";
  if (here && !findTask(t.id)) state.tasks.push(t);
  if (here) ui.render();
  var back = returnTo;
  returnTo = null;
  // After the board's observers (phone.js keeps its lane in view on a render).
  setTimeout(function () { focusNew(t, here, back); }, 0);
}

function focusNew(t, here, back) {
  var title = boardEl.querySelector('.card-title[data-id="' + cssEscape(t.id) + '"]');
  var name = "“" + t.title + "”";
  if (title) {
    title.focus({ preventScroll: true });
    reveal(title);
    var card = title.closest(".card");
    card.classList.add("just-added");
    setTimeout(function () { card.classList.remove("just-added"); }, 2000);
    announce("Created " + name + " in Backlog");
  } else {
    var why = here ? "the current filters hide it" : "it isn't on this board";
    showNotice("Created " + name + " in Backlog of " + t.project + "; " + why + ".");
    if (back && back.isConnected) back.focus({ preventScroll: true });
  }
}

// On a phone, the lane bar's Backlog tab brings that lane into view first.
function reveal(title) {
  var tab = document.querySelector('.lane-tab[data-status="backlog"]');
  if (!tab || !tab.offsetParent) { title.scrollIntoView({ block: "nearest", inline: "nearest" }); return; }
  tab.click();
  setTimeout(function () {
    if (document.activeElement === title) title.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, 600);
}

// ------------------------------------------------------------ entry points

// The Backlog lane's "+" (in its sticky heading). The lane's region keeps
// the heading's name and count as its name, without the button's.
function laneButton() {
  var lane = boardEl.querySelector('.lane[data-status="backlog"]');
  var h = lane && lane.querySelector("h2");
  if (!h || h.querySelector(".lane-add")) return;
  var ids = [];
  Array.prototype.forEach.call(h.children, function (n, i) {
    if (!n.id) n.id = "lane-backlog-n" + i;
    ids.push(n.id);
  });
  lane.setAttribute("aria-labelledby", ids.join(" "));
  var b = document.createElement("button");
  b.type = "button";
  b.className = "lane-add";
  b.textContent = "+";
  b.title = "New task (C)";
  b.setAttribute("aria-label", "New task");
  b.setAttribute("aria-keyshortcuts", "c");
  b.addEventListener("click", function () { openCreate(b); });
  h.append(b);
}

function onBoardChange() {
  laneButton();
  fab.hidden = !canCreate();
}

export function bindCreate() {
  fab.addEventListener("click", function () { openCreate(fab); });
  if (window.MutationObserver) new MutationObserver(onBoardChange).observe(boardEl, { childList: true });
  if (/Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent || "")) $("create-mod").textContent = "⌘";

  F.title.addEventListener("input", function () {
    if (!slugEdited) F.slug.value = slugify(F.title.value);
    syncBranch();
    if (F.title.value.trim()) fieldError("title", "");
  });
  F.slug.addEventListener("input", function () {
    slugEdited = F.slug.value !== "";
    syncBranch();
    fieldError("slug", "");
  });
  F.slug.addEventListener("change", function () {
    if (F.slug.value) F.slug.value = slugify(F.slug.value);
    syncBranch();
  });
  F.project.addEventListener("change", function () { fieldError("project", ""); loadSprints(); });
  form.addEventListener("submit", function (e) { e.preventDefault(); submit(); });
  $("create-close").addEventListener("click", requestClose);
  $("create-cancel").addEventListener("click", requestClose);
  $("create-keep").addEventListener("click", function () { hideConfirm(true); });
  $("create-discard").addEventListener("click", function () { hideConfirm(false); dialog.close(); });
  dialog.addEventListener("click", function (e) { if (e.target === dialog) requestClose(); });
  dialog.addEventListener("close", onClosed);
  dialog.addEventListener("keydown", function (e) {
    if (e.key === "Escape") {
      // Handled here, so a second Esc can't force the dialog shut.
      e.preventDefault();
      e.stopPropagation();
      escAt = Date.now();
      requestClose();
    } else if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      submit();
    } else if (e.key === "Enter" && e.target === F.title && !e.shiftKey && !e.altKey) {
      e.preventDefault(); // Enter in the title doesn't create: on to the detail
      F.detail.focus();
    }
  });
  // Other close requests (e.g. a phone's back gesture) ask first, too.
  dialog.addEventListener("cancel", function (e) {
    e.preventDefault();
    if (Date.now() - escAt > 100) requestClose();
  });

  // `C` opens it, unless the user is typing, a dialog or a menu is open.
  document.addEventListener("keydown", function (e) {
    if ((e.key !== "c" && e.key !== "C") || e.shiftKey || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.defaultPrevented || e.isComposing || e.repeat || state.view !== "board") return;
    if (typing(e.target) || typing(document.activeElement)) return;
    if (document.querySelector('dialog[open], [role="menu"]:not([hidden])')) return;
    e.preventDefault();
    openCreate(document.activeElement);
  });
}

feature({ name: "create", order: 150, bind: bindCreate });
