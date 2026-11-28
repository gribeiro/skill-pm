// PM local board: the command menu. Cmd/Ctrl+K (or the header's Command
// menu button) opens a modal <dialog> with one search box over the loaded
// tasks (slug, title) and the commands: move the selected task to a lane, set
// its priority or owner, switch sprint or project, go to Board or Squads,
// show or hide Activity, change the mode (the themes: theme-commands.js),
// show the shortcuts.
//   - the "selected task" is the one whose card (or needs-you / Activity row,
//     or open detail sheet) had focus when the menu opened;
//   - an ARIA combobox: focus stays in the box, Up/Down pick a row
//     (aria-activedescendant), Enter runs it, Esc closes and puts focus back;
//   - recently used rows come first (the global pref "board.cmdk-recent",
//     prefs.js: the same in every browser);
//   - registerCommand() adds commands, so other features can add theirs.
// Edits go through detail.js's optimistic edit() (moves through keys.js's
// moveTask()) and are confirmed by keys.js's announcer. The list is rebuilt
// after each board render (a poll), keeping the row the user was on.
import {
  $, ALL, LANES, LANE_LABEL, NO_SPRINT, OWNERS, PRIORITIES, boardEl,
  byPriorityThenUpdated, cssEscape, el, feature, findTask, state
} from "/core.js";
import { edit, openDetail } from "/detail.js";
import { getPref, setPref } from "/prefs.js";
import { announce, moveTask, showHelp } from "/keys.js";

var dialog = $("cmdk"), input = $("cmdk-q"), list = $("cmdk-list");
var RECENT_KEY = "board.cmdk-recent", RECENT_MAX = 6, TASKS = "Open task";
var LIMIT = 50, EMPTY_TASKS = 8; // rows for a query; tasks before anything is typed
var registry = [];
var ctx = null;                  // {task, from, fromId} while the menu is open
var shown = [], active = -1, sayTimer = null; // the option rows, in order

// ------------------------------------------------------------ registry

// spec: {id, title, group, keywords?, hint?, when?(ctx), run(ctx)}, or a
// function(ctx) returning a list of those (for lists that change, such as
// lanes or sprints). ctx.task is the selected task or null; ctx.from is the
// element that had focus. run() is called after the menu closed and focus
// went back.
export function registerCommand(spec) { registry.push(spec); }

// ------------------------------------------------------------ matching

// How well `q` matches `text`: null for no match, else higher is better.
// Every word of the query must match: as a substring (best at the start,
// then at a word start), else its letters in order (worse the more spread).
export function score(q, text) {
  var words = String(q || "").toLowerCase().trim().split(/\s+/).filter(Boolean);
  var hay = String(text || "").toLowerCase(), total = 0;
  for (var i = 0; i < words.length; i++) {
    var w = words[i], at = hay.indexOf(w), s;
    if (at === 0) s = 100;
    else if (at > 0) s = /[\s\-_\/:.(“"]/.test(hay.charAt(at - 1)) ? 80 : 60;
    else {
      var pos = -1, gaps = 0;
      for (var j = 0; j < w.length; j++) {
        var k = hay.indexOf(w.charAt(j), pos + 1);
        if (k < 0) return null;
        if (pos >= 0) gaps += k - pos - 1;
        pos = k;
      }
      s = Math.max(1, 30 - gaps);
    }
    total += s;
  }
  return total - hay.length / 1000; // the shorter text first on a tie
}

// Rows in groups: [{name, items}]. With no query, recent rows first, then
// each group in registry order and the first few tasks; with a query, one
// ranked "Results" group (commands rank above tasks that match as well,
// and recent rows get a small boost).
export function rank(items, q, recent) {
  var pos = {};
  (recent || []).forEach(function (k, i) { pos[k] = i; });
  if (!String(q || "").trim()) {
    var groups = [], byName = {}, rec = [], tasks = 0;
    items.forEach(function (it) {
      if (it.key in pos) { rec[pos[it.key]] = it; return; }
      if (it.group === TASKS && tasks++ >= EMPTY_TASKS) return;
      if (!byName[it.group]) { byName[it.group] = { name: it.group, items: [] }; groups.push(byName[it.group]); }
      byName[it.group].items.push(it);
    });
    rec = rec.filter(Boolean);
    return rec.length ? [{ name: "Recent", items: rec }].concat(groups) : groups;
  }
  var hits = [];
  items.forEach(function (it, i) {
    var s = score(q, it.text);
    if (s !== null) hits.push({ it: it, s: s + (it.key in pos ? 15 : 0) + (it.group === TASKS ? 0 : 25), i: i });
  });
  hits.sort(function (a, b) { return b.s - a.s || a.i - b.i; });
  return hits.length ? [{ name: "Results", items: hits.slice(0, LIMIT).map(function (h) { return h.it; }) }] : [];
}

// Every row for this context: the registered commands, then the tasks.
export function collect(c) {
  var out = [];
  registry.forEach(function (spec) {
    var specs = typeof spec === "function" ? spec(c) || [] : [spec];
    specs.forEach(function (s) {
      if (!s || (s.when && !s.when(c))) return;
      out.push({ key: "cmd:" + s.id, label: s.title, group: s.group || "Commands", hint: s.hint || "",
                 text: s.title + " " + (s.keywords || ""), run: s.run });
    });
  });
  state.tasks.slice().sort(byPriorityThenUpdated).forEach(function (t) {
    out.push({ key: "task:" + t.id, label: t.title || t.slug || "Untitled task", group: TASKS,
               hint: t.slug + " · " + (LANE_LABEL[t.status] || t.status), text: t.slug + " " + (t.title || ""),
               run: function () { openTask(t.id); } });
  });
  return out;
}

// ------------------------------------------------------------ recent

function loadRecent() {
  var v = getPref(RECENT_KEY, []);
  return Array.isArray(v) ? v.filter(function (k) { return typeof k === "string"; }).slice(0, RECENT_MAX) : [];
}

function remember(key) {
  setPref(RECENT_KEY, [key].concat(loadRecent().filter(function (k) { return k !== key; })).slice(0, RECENT_MAX));
}

// ------------------------------------------------------------ built-in commands

function name(t) { return t.title || t.slug || "Untitled task"; }
function live(c) { return c.task && findTask(c.task.id); }

function setField(c, field, value) {
  var t = live(c), f = {};
  if (!t) return;
  f[field] = value;
  edit(t.id, f).then(function () {
    announce((state.errors[t.id] ? "Couldn't change the " : "Set the ") + field + " of " + name(t) +
             (state.errors[t.id] ? "" : " to " + value));
  });
}

// The options of a header select, as commands that pick them (board.js's
// change handlers do the rest).
function pick(id, c, label) {
  var sel = $(id);
  if (!sel || sel.disabled || sel.closest("[hidden]")) return [];
  return Array.prototype.map.call(sel.options, function (o) {
    if (o.value === sel.value || o.disabled) return null;
    return label(o.value, o.textContent, function () {
      sel.value = o.value;
      sel.dispatchEvent(new Event("change", { bubbles: true }));
    });
  });
}

function click(id) { var n = $(id); if (n) n.click(); }

registerCommand(function (c) {
  var t = live(c); // the poll's copy: its lane may have changed
  if (!t) return [];
  return LANES.filter(function (l) { return l[0] !== t.status; }).map(function (l) {
    return { id: "move:" + l[0], title: "Move to " + l[1], group: "Selected task", keywords: "status lane",
             run: function (c2) { if (live(c2)) moveTask(c2.task.id, l[0], false); } };
  }).concat(PRIORITIES.filter(function (p) { return p !== t.priority; }).map(function (p) {
    return { id: "priority:" + p, title: "Set priority to " + p, group: "Selected task", keywords: "priority",
             run: function (c2) { setField(c2, "priority", p); } };
  }), OWNERS.filter(function (o) { return o !== t.owner; }).map(function (o) {
    return { id: "owner:" + o, title: "Set owner to " + o, group: "Selected task", keywords: "owner assign assignee",
             run: function (c2) { setField(c2, "owner", o); } };
  }));
});

registerCommand(function () {
  // The board is the "board" view of every squad: Squads, Triage, Settings
  // and the pages (Inbox, Insights, ...) are not, so they offer Go to Board.
  var onBoard = state.view === "board" && state.squad === ALL, act = $("activity-toggle");
  var out = [
    { id: "go:board", title: "Go to Board", group: "Go to", keywords: "view lanes", when: function () { return !onBoard; },
      run: function () { click("nav-board"); } },
    { id: "go:squads", title: "Go to Squads", group: "Go to", keywords: "view", when: function () { return state.view !== "squads"; },
      run: function () { click("nav-squads"); } }
  ];
  // Simple view hides the Activity rail (it is one of the extras it strips).
  if (act && !act.hidden && !document.documentElement.hasAttribute("data-simple")) {
    var open = act.getAttribute("aria-expanded") === "true";
    out.push({ id: "activity", title: open ? "Hide Activity" : "Show Activity", group: "Go to", keywords: "feed events toggle",
               run: function () { click("activity-toggle"); } });
  }
  return out;
});

registerCommand(function (c) {
  if (state.view === "squads") return [];
  return pick("sprint", c, function (v, text, run) {
    var title = v === ALL ? "Show all sprints" : v === NO_SPRINT ? "Show tasks in no sprint" : "Show " + (/^sprint\b/i.test(text) ? "" : "sprint ") + text;
    return { id: "sprint:" + v, title: title, group: "Sprint", keywords: "sprint cycle filter",
             run: function () { run(); announce(title.replace(/^Show/, "Showing")); } };
  });
});

registerCommand(function (c) {
  return pick("project", c, function (v, text, run) {
    return { id: "project:" + v, title: v ? "Switch to project " + text : "Show all projects", group: "Project",
             keywords: "project switch", run: function () { run(); announce(v ? "Showing project " + text : "Showing all projects"); } };
  });
});

// The mode, theme.js's buttons (a classic script): clicking one applies and
// saves it. (The themes themselves: theme-commands.js.)
registerCommand(function () {
  return [["system", "System", "Following the computer's light or dark mode"], ["light", "Light", "Using light mode"],
          ["dark", "Dark", "Using dark mode"]].map(function (m) {
    var b = document.querySelector('[data-theme-choice="' + m[0] + '"]');
    if (!b || b.getAttribute("aria-pressed") === "true") return null;
    return { id: "theme:" + m[0], title: "Mode: " + m[1], group: "Mode", keywords: "mode appearance light dark night day colour scheme theme",
             run: function () { b.click(); announce(m[2]); } };
  });
});

registerCommand({ id: "shortcuts", title: "Show keyboard shortcuts", group: "Help", keywords: "help keys keyboard ?",
                  run: function () { showHelp(); } });

// ------------------------------------------------------------ the menu

function openTask(id) {
  if (!findTask(id)) return;
  if ($("detail").open) { openDetail(id, null, true); return; }
  var from = document.activeElement;
  openDetail(id, from && from !== document.body ? from : null);
}

function selectedTask() {
  if (state.openId && $("detail").open) return findTask(state.openId);
  var a = document.activeElement;
  var n = a && a.closest ? a.closest("[data-id], [data-move]") : null;
  return n ? findTask(n.dataset.id || n.dataset.move) : null;
}

export function openCmdk() {
  if (!dialog || dialog.open) return;
  var from = document.activeElement, t = selectedTask(), tgt = $("cmdk-target");
  ctx = { task: t, from: from, fromId: from && from.classList && from.classList.contains("card-title") ? from.dataset.id : null };
  tgt.hidden = !t;
  tgt.textContent = t ? "Selected task: " + name(t) : "";
  input.value = "";
  active = -1;
  dialog.showModal(); input.setAttribute("aria-expanded", "true");
  refresh();
  input.focus();
}

// Focus back where it was: the same node, else (a render replaced it) the
// same task's card title, else the header button (on a phone, the Filters
// button that holds it; at mid widths, the Project picker): not <body>,
// where Tab would start from the closed dialog.
function restore(c) {
  var n = c.from;
  if (!n || !n.isConnected) n = c.fromId ? boardEl.querySelector('.card-title[data-id="' + cssEscape(c.fromId) + '"]') : null;
  if (n && n !== document.body && n.focus) n.focus({ preventScroll: true });
  else fallback();
}

function fallback() {
  var a = document.activeElement;
  if ((a && a !== document.body) || document.querySelector("dialog[open]")) return;
  ["cmdk-open", "filters-toggle", "project"].some(function (id) {
    var n = $(id);
    if (n) n.focus({ preventScroll: true });
    return n && document.activeElement === n;
  });
}

export function closeCmdk() {
  var c = ctx;
  if (!c) return null;
  ctx = null;
  shown = [];
  clearTimeout(sayTimer);
  if (dialog.open) dialog.close();
  list.replaceChildren(); input.setAttribute("aria-expanded", "false");
  restore(c);
  return c;
}

function choose(i) {
  var it = shown[i];
  if (!it) return;
  remember(it.key);
  var c = closeCmdk();
  if (!c) return;
  it.run(c);
  // After keys.js's render observer put focus back on the same card, if it
  // could: else the command rendered the focused node away (project, view).
  setTimeout(fallback, 0);
}

function setActive(i, scroll) {
  var old = active >= 0 ? $("cmdk-o" + active) : null;
  if (old) old.setAttribute("aria-selected", "false");
  active = i;
  var n = i >= 0 ? $("cmdk-o" + i) : null;
  if (n) {
    n.setAttribute("aria-selected", "true");
    input.setAttribute("aria-activedescendant", n.id);
    if (scroll) n.scrollIntoView({ block: "nearest" });
  } else input.removeAttribute("aria-activedescendant");
}

// Rebuild the rows for the box's text. A board render (a poll) keeps the
// row the user was on; typed (the query changed) highlights the top match,
// so Enter runs what is shown first (recents only order the empty list).
function refresh(typed) {
  if (!ctx) return;
  if (ctx.task && !findTask(ctx.task.id)) { ctx.task = null; $("cmdk-target").hidden = true; }
  var keep = typed !== true && shown[active] && shown[active].key, q = input.value;
  var groups = rank(collect(ctx), q, loadRecent());
  var tag = !!q.trim();
  shown = [];
  var nodes = groups.map(function (g, gi) {
    var box = el("div", "cmdk-group"), head = el("div", "cmdk-head", g.name);
    head.id = "cmdk-g" + gi;
    head.setAttribute("role", "presentation"); // its text names the group
    box.setAttribute("role", "group");
    box.setAttribute("aria-labelledby", head.id);
    box.append(head);
    g.items.forEach(function (it) {
      var o = el("div", "cmdk-item");
      o.id = "cmdk-o" + shown.length;
      o.dataset.i = String(shown.length);
      o.setAttribute("role", "option");
      o.setAttribute("aria-selected", "false");
      o.append(el("span", "cmdk-label", it.label));
      if (it.hint) o.append(el("span", "cmdk-hint", it.hint));
      if (tag) o.append(el("span", "cmdk-tag", it.group));
      box.append(o);
      shown.push(it);
    });
    return box;
  });
  list.replaceChildren.apply(list, nodes);
  $("cmdk-empty").hidden = shown.length > 0;
  var at = shown.map(function (it) { return it.key; }).indexOf(keep);
  active = -1;
  setActive(shown.length ? Math.max(at, 0) : -1, true);
  sayLater(tag ? (shown.length ? shown.length + (shown.length === 1 ? " result" : " results") : "No matches") : "");
}

// The count, once typing pauses (a live region inside the modal dialog).
function sayLater(text) {
  clearTimeout(sayTimer);
  var st = $("cmdk-status");
  if (!text) { st.textContent = ""; return; }
  sayTimer = setTimeout(function () { st.textContent = text; }, 600);
}

function onKey(e) {
  var k = e.key, n = shown.length;
  if (k === "Escape") { closeCmdk(); }
  else if (e.target !== input) return;
  else if (k === "ArrowDown" && n) setActive((active + 1) % n, true);
  else if (k === "ArrowUp" && n) setActive((active - 1 + n) % n, true);
  else if (k === "Enter" && !e.isComposing) choose(active);
  else return;
  e.preventDefault();
  e.stopPropagation(); // feed.js's Esc must not close Activity as well
}

export function bindCmdk() {
  if (!dialog) return;
  var btn = $("cmdk-open"), mac = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent || "");
  btn.title = "Command menu (" + (mac ? "Cmd+K" : "Ctrl+K") + ")";
  btn.addEventListener("click", openCmdk);
  $("cmdk-close").addEventListener("click", closeCmdk);
  input.addEventListener("input", function () { refresh(true); });
  dialog.addEventListener("keydown", onKey);
  dialog.addEventListener("cancel", function (e) { e.preventDefault(); closeCmdk(); });
  dialog.addEventListener("close", function () { if (ctx) closeCmdk(); });
  dialog.addEventListener("click", function (e) {
    if (e.target === dialog) { closeCmdk(); return; } // backdrop
    var o = e.target.closest ? e.target.closest(".cmdk-item") : null;
    if (o) choose(Number(o.dataset.i));
  });
  // Keep focus in the box when a row is clicked.
  list.addEventListener("mousedown", function (e) { e.preventDefault(); });
  list.addEventListener("pointermove", function (e) {
    var o = e.target.closest ? e.target.closest(".cmdk-item") : null;
    if (o && Number(o.dataset.i) !== active) setActive(Number(o.dataset.i), false);
  });
  // Cmd/Ctrl+K anywhere, even in a text box; again to close.
  document.addEventListener("keydown", function (e) {
    if (!(e.metaKey || e.ctrlKey) || e.altKey || e.shiftKey || e.isComposing) return;
    if (String(e.key).toLowerCase() !== "k") return;
    e.preventDefault();
    if (dialog.open) closeCmdk(); else openCmdk();
  }, true);
  // A poll re-rendered the lanes: new tasks, lanes or sprints.
  if (window.MutationObserver) new MutationObserver(function () { if (ctx) refresh(); }).observe(boardEl, { childList: true });
}

feature({ name: "cmdk", order: 100, bind: bindCmdk });
