// PM local board: favourites (the idea of Linear's). A star on a task (the
// detail sheet, the card menu, F on a focused card) or on a saved view (the
// Views menu) pins it to a compact Favourites row under the filter row:
// starred tasks (with their status; a click opens the sheet) and starred
// views (a click applies them). The row is hidden while empty; its items
// move with Alt+Left/Right (or Up/Down) and by dragging. Stored per project
// in the database (GET/POST /api/favourites/<project>), so the board
// fetches the list once and on favourite events, not per card.
import { $, ALL, LANE_LABEL, api, boardEl, el, enc, errorText, feature, findTask, showNotice, state } from "/core.js";
import { openDetail } from "/detail.js";
import { announce, typing } from "/keys.js";
import { cardAction } from "/quick.js";
import { applyView, viewById } from "/views.js";
import { viewStars } from "/views-menu.js";

var favs = [], favsFor = null, rowEl = null, listEl = null, starBtn = null, rowSig = "", dragKey = null;

function keyOf(f) { return f.kind + ":" + f.ref; }
function taskOf(f) {
  for (var i = 0; i < state.tasks.length; i++) {
    var t = state.tasks[i];
    if (t.slug === f.ref && t.project === state.project) return t;
  }
  return null;
}
export function isFavourite(kind, ref) {
  return favs.some(function (f) { return f.kind === kind && f.ref === String(ref); });
}
function usable() { return state.project !== ALL && state.view === "board"; }

// ------------------------------------------------------------ the API

function load() {
  var p = state.project;
  favsFor = p;
  if (!p) { favs = []; sync(); return; }
  api("GET", "/api/favourites/" + enc(p)).then(function (res) {
    if (state.project !== p) return;
    favs = (res && res.favourites) || [];
    sync();
  }, function () { /* keep the list; the next event retries */ });
}

function took(p, res) {
  if (state.project === p && res && res.favourites) { favs = res.favourites; sync(); }
}

export function toggleFavourite(kind, ref, name) {
  var p = state.project, on = !isFavourite(kind, ref), was = favs.slice();
  if (on) favs = favs.concat([{ kind: kind, ref: String(ref), name: name, title: name }]);
  else favs = favs.filter(function (f) { return !(f.kind === kind && f.ref === String(ref)); });
  sync();
  var req = on ? api("POST", "/api/favourites/" + enc(p), { kind: kind, ref: kind === "view" ? Number(ref) : ref })
               : api("DELETE", "/api/favourites/" + enc(p) + "/" + kind + "/" + enc(ref));
  req.then(function (res) { took(p, res); }, function (err) {
    favs = was;
    sync();
    showNotice(errorText("Couldn't change the favourites: ", err));
  });
  announce((on ? "Added " : "Removed ") + name + (on ? " to favourites" : " from favourites"));
}

function toggleTask(t) {
  if (!t) return;
  if (t.project !== state.project) { announce("Pick the task's project to use favourites"); return; }
  toggleFavourite("task", t.slug, t.title || t.slug);
}

function reorder(order) {
  var p = state.project, byKey = {};
  favs.forEach(function (f) { byKey[keyOf(f)] = f; });
  favs = order.map(function (k) { return byKey[k]; }).filter(Boolean);
  sync();
  api("PUT", "/api/favourites/" + enc(p) + "/order", { items: favs.map(function (f) {
    return { kind: f.kind, ref: f.ref };
  }) }).then(function (res) { took(p, res); }, function (err) {
    showNotice(errorText("Couldn't reorder the favourites: ", err));
    load();
  });
}

// ------------------------------------------------------------ the row

function label(f) {
  if (f.kind === "view") { var v = viewById(f.ref); return v ? v.name : f.name || "View"; }
  var t = taskOf(f);
  return t ? t.title || t.slug : f.title || f.ref;
}
function status(f) { var t = taskOf(f); return t ? t.status : f.status; }

function itemNode(f, i, n) {
  var li = el("li", "fav"), b = el("button", "fav-item");
  b.type = "button";
  b.dataset.key = keyOf(f);
  li.dataset.key = keyOf(f);
  li.draggable = true;
  var what;
  if (f.kind === "view") {
    b.append(el("span", "fav-kind", "View"), el("span", "fav-name", label(f)));
    what = "view " + label(f);
  } else {
    var st = status(f) || "backlog", s = el("span", "fav-status", LANE_LABEL[st] || st);
    s.dataset.status = st;
    b.append(el("span", "fav-name", label(f)), s);
    what = label(f) + ", " + (LANE_LABEL[st] || st);
  }
  b.setAttribute("aria-label", what + ", " + (i + 1) + " of " + n);
  b.setAttribute("aria-keyshortcuts", "Alt+ArrowLeft Alt+ArrowRight");
  b.title = f.kind === "view" ? "Apply this view" : "Open this task";
  li.append(b);
  return li;
}

function sync() {
  syncStar();
  if (!rowEl) return;
  var show = usable() && favs.length > 0 && !$("filter-row").hidden;
  rowEl.hidden = !show;
  if (!show) return;
  var s = favs.map(function (f) { return keyOf(f) + "=" + label(f) + "=" + status(f); }).join("|");
  if (s === rowSig) return;
  rowSig = s;
  var a = document.activeElement, key = a && listEl.contains(a) ? a.dataset.key : null;
  listEl.replaceChildren.apply(listEl, favs.map(function (f, i) { return itemNode(f, i, favs.length); }));
  if (key) focusKey(key);
}

function focusKey(key) {
  var n = listEl.querySelector('.fav-item[data-key="' + key.replace(/["\\]/g, "\\$&") + '"]');
  if (n) n.focus({ preventScroll: true });
}

function onRowClick(e) {
  var b = e.target.closest ? e.target.closest(".fav-item") : null;
  if (!b) return;
  var f = favs.filter(function (x) { return keyOf(x) === b.dataset.key; })[0];
  if (!f) return;
  if (f.kind === "view") {
    var v = viewById(f.ref);
    if (v) applyView(v); else announce("That view is gone");
    return;
  }
  var t = taskOf(f);
  if (t) openDetail(t.id, b);
  else announce(label(f) + " isn't on this board right now (another squad or filter)");
}

function onRowKey(e) {
  var b = e.target.closest ? e.target.closest(".fav-item") : null;
  if (!b) return;
  var keys = favs.map(keyOf), i = keys.indexOf(b.dataset.key), k = e.key;
  var back = k === "ArrowLeft" || k === "ArrowUp", fwd = k === "ArrowRight" || k === "ArrowDown";
  if (!back && !fwd && k !== "Home" && k !== "End") return;
  e.preventDefault();
  if (e.altKey && (back || fwd)) {
    var j = i + (back ? -1 : 1);
    if (j < 0 || j >= keys.length) return;
    keys.splice(j, 0, keys.splice(i, 1)[0]);
    reorder(keys);
    focusKey(b.dataset.key);
    announce("Moved " + label(favs[j]) + " to " + (j + 1) + " of " + keys.length);
    return;
  }
  var to = k === "Home" ? 0 : k === "End" ? keys.length - 1 : (i + (back ? -1 : 1) + keys.length) % keys.length;
  focusKey(keys[to]);
}

function bindDrag() {
  listEl.addEventListener("dragstart", function (e) {
    var li = e.target.closest ? e.target.closest(".fav") : null;
    if (!li) return;
    dragKey = li.dataset.key;
    li.classList.add("dragging");
    try { e.dataTransfer.setData("text/plain", dragKey); e.dataTransfer.effectAllowed = "move"; } catch (x) { /* old browsers */ }
  });
  listEl.addEventListener("dragover", function (e) { if (dragKey) e.preventDefault(); });
  listEl.addEventListener("drop", function (e) {
    var li = e.target.closest ? e.target.closest(".fav") : null;
    if (!dragKey || !li || li.dataset.key === dragKey) return;
    e.preventDefault();
    var keys = favs.map(keyOf), from = keys.indexOf(dragKey), to = keys.indexOf(li.dataset.key);
    var r = li.getBoundingClientRect(), after = e.clientX > r.left + r.width / 2;
    keys.splice(from, 1);
    to = keys.indexOf(li.dataset.key) + (after ? 1 : 0);
    keys.splice(to, 0, dragKey);
    var moved = dragKey;
    reorder(keys);
    announce("Moved " + label(favs[to]) + " to " + (to + 1) + " of " + keys.length);
    focusKey(moved);
  });
  listEl.addEventListener("dragend", function () {
    dragKey = null;
    listEl.querySelectorAll(".dragging").forEach(function (n) { n.classList.remove("dragging"); });
  });
}

// ------------------------------------------------------------ the stars

function starText(b, on, name) {
  b.setAttribute("aria-pressed", on ? "true" : "false");
  b.textContent = on ? "★" : "☆";
  b.setAttribute("aria-label", (on ? "Remove " : "Add ") + name + (on ? " from favourites" : " to favourites"));
  b.title = on ? "Remove from favourites" : "Add to favourites";
}

function syncStar() {
  if (!starBtn) return;
  var t = state.openId ? findTask(state.openId) : null;
  starBtn.hidden = !t || t.project !== state.project || !state.project;
  if (!starBtn.hidden) starText(starBtn, isFavourite("task", t.slug), t.title || t.slug);
}

viewStars({
  sig: function () { return favs.filter(function (f) { return f.kind === "view"; }).map(keyOf).join(","); },
  star: function (v) {
    var b = el("button", "views-star");
    b.type = "button";
    b.dataset.key = "s:" + v.id;
    starText(b, isFavourite("view", v.id), "view " + v.name);
    b.addEventListener("click", function (e) {
      e.stopPropagation();
      toggleFavourite("view", v.id, v.name);
      starText(b, isFavourite("view", v.id), "view " + v.name);
    });
    return b;
  }
});

cardAction({
  act: "star", hint: "F",
  label: function (t) { return isFavourite("task", t.slug) ? "Remove from favourites" : "Add to favourites"; },
  when: function (t) { return t.project === state.project && !!state.project; },
  run: function (id) { toggleTask(findTask(id)); }
});

// F on a focused card.
function onKey(e) {
  if (e.defaultPrevented || e.isComposing || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || e.repeat) return;
  if (e.key !== "f" && e.key !== "F") return;
  if (typing(e.target) || typing(document.activeElement) || document.querySelector("dialog[open]")) return;
  var a = document.activeElement, c = a && boardEl.contains(a) && a.closest ? a.closest(".card") : null;
  if (!c) return;
  e.preventDefault();
  toggleTask(findTask(c.dataset.id));
}

function render() {
  if (favsFor !== state.project && (state.projects.length || state.ready)) load();
  sync();
}

function onEvents(events) {
  if ((events || []).some(function (e) {
    return e.project === state.project && /^(favourite_|view_delete|task_delete)/.test(e.kind || "");
  })) load();
}

function bindFavourites() {
  rowEl = el("nav", "wrap favs-row");
  rowEl.id = "favs-row";
  rowEl.hidden = true;
  rowEl.setAttribute("aria-label", "Favourites");
  var h = el("span", "favs-title", "Favourites");
  h.setAttribute("aria-hidden", "true");
  listEl = el("ul", "favs-list");
  rowEl.append(h, listEl);
  $("filter-row").after(rowEl);
  listEl.addEventListener("click", onRowClick);
  listEl.addEventListener("keydown", onRowKey);
  bindDrag();
  starBtn = el("button", "icon detail-star", "☆");
  starBtn.type = "button";
  starBtn.id = "detail-star";
  starBtn.hidden = true;
  starBtn.addEventListener("click", function () { toggleTask(findTask(state.openId)); });
  $("detail-close").before(starBtn);
  // The sheet re-renders its title for each task it shows.
  if (window.MutationObserver) new MutationObserver(syncStar).observe($("detail-title"), { childList: true });
  document.addEventListener("keydown", onKey);
}

feature({ name: "favourites", order: 302, bind: bindFavourites, render: render, onEvents: onEvents });
