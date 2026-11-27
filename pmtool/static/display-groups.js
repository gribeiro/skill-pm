// PM local board: the grouping and order half of the display options
// (display.js has the options and their storage, and re-exports all of this):
//   - laneOrder(): a lane's sort, or null for board.js's own;
//   - groupTasks() / groupKeyOf() / groupName(): the swimlane rows;
//   - boardLayout(): #board's children, the plain lanes when not grouped.
import { LANES, OWNERS, PRIORITIES, boardEl, byPriorityThenUpdated, el, squadLabel, state, ui } from "/core.js";
import { currentDisplay, follow, readJson, setAttr, writeJson } from "/display.js";
import { knownLabels, labelsOf } from "/labels.js";
import { syncChildren } from "/reconcile.js";

var COLLAPSE_KEY = "pm-local-board:display-collapsed";

// ------------------------------------------------------------ order

function byText(k) {
  return function (a, b) { return String(a[k] || "").localeCompare(String(b[k] || "")); };
}
var COMPARE = {
  priority: byPriorityThenUpdated,
  updated: byText("updated"),
  created: byText("created"),
  title: function (a, b) {
    return String(a.title || "").localeCompare(String(b.title || ""), undefined, { sensitivity: "base", numeric: true }) ||
           String(a.slug || "").localeCompare(String(b.slug || ""));
  }
};

// The sort for a lane, or null for today's (priority, then newest; Done newest first).
export function laneOrder() {
  var cur = currentDisplay();
  if (cur.order === "priority" && cur.dir === "asc") return null;
  var c = COMPARE[cur.order];
  return cur.dir === "desc" ? function (a, b) { return c(b, a); } : c;
}

// ------------------------------------------------------------ groups

// The row a task is in ("" for none). A task with labels is in its first one.
export function groupKeyOf(t, group) {
  var g = group || currentDisplay().group;
  if (g === "label") return labelsOf(t).slice().sort()[0] || "";
  if (g === "priority" || g === "owner" || g === "sprint" || g === "squad") return t[g] ? String(t[g]) : "";
  return null;
}

export function groupName(key, group) {
  var g = group || currentDisplay().group;
  if (key) return g === "squad" ? squadLabel(key) : key;
  return { priority: "No priority", owner: "No owner", sprint: "No sprint", squad: "No squad",
           label: "No label" }[g] || "";
}

// The values a row can have, in order (the empty rows "Show empty groups" adds).
function known(g) {
  if (g === "priority") return PRIORITIES.slice();
  if (g === "owner") return OWNERS.slice();
  if (g === "sprint") {
    return state.sprints.filter(function (s) { return state.showClosed || s.status !== "closed"; })
      .map(function (s) { return String(s.name); });
  }
  if (g === "squad") {
    return state.squadRows.filter(function (r) { return !r.supervisor; }).map(function (r) { return r.name; });
  }
  return knownLabels(state.tasks);
}

// [{key, name, tasks}] in row order, or one {key: null} when not grouped.
export function groupTasks(tasks) {
  var g = currentDisplay().group;
  if (g === "none") return [{ key: null, name: "", tasks: tasks }];
  var by = {}, order = known(g);
  tasks.forEach(function (t) {
    var k = groupKeyOf(t, g);
    if (!by[k]) by[k] = [];
    by[k].push(t);
    if (k && order.indexOf(k) < 0) order.push(k); // e.g. a closed sprint's tasks
  });
  if (g === "label") order.sort();
  order.push(""); // "No sprint", "No label"... last, and only with tasks
  return order.filter(function (k) { return by[k] || (currentDisplay().showEmpty && k !== ""); })
    .map(function (k) { return { key: k, name: groupName(k, g), tasks: by[k] || [] }; });
}

// ------------------------------------------------------------ rows

function collapseKey() { return state.project + "\n" + currentDisplay().group; }
function isCollapsed(k) {
  var c = readJson(COLLAPSE_KEY)[collapseKey()];
  return Array.isArray(c) && c.indexOf(k) >= 0;
}
export function toggleRow(k) {
  var all = readJson(COLLAPSE_KEY), list = Array.isArray(all[collapseKey()]) ? all[collapseKey()] : [];
  all[collapseKey()] = list.indexOf(k) >= 0 ? list.filter(function (x) { return x !== k; }) : list.concat([k]);
  writeJson(COLLAPSE_KEY, all);
  ui.render();
}

var rows = {}, rowSeq = 0, cols = null, none = null;

function rowNode(g) {
  var id = currentDisplay().group + "\n" + g.key;
  if (rows[id]) return rows[id];
  var n = ++rowSeq, node = el("div", "swimlane"), head = el("h2", "swim-head");
  var btn = el("button", "swim-toggle"), name = el("span", "swim-name"), count = el("span", "swim-count");
  btn.type = "button";
  btn.id = "swim-" + n;
  btn.append(el("span", "swim-chev"), name, count);
  btn.addEventListener("click", function () { toggleRow(g.key); });
  head.append(btn);
  node.setAttribute("role", "group");
  node.setAttribute("aria-labelledby", btn.id);
  node.dataset.groupKey = g.key;
  rows[id] = { node: node, head: head, btn: btn, name: name, count: count };
  return rows[id];
}

// One line over the rows: each lane's name and total (phone.js reads it too).
function colHead(counts) {
  if (!cols) {
    cols = el("div", "swim-cols");
    cols.setAttribute("aria-hidden", "true");
    LANES.forEach(function (l) {
      var c = el("div", "swim-col " + l[0]);
      c.dataset.status = l[0];
      c.append(el("b", null, l[1]), el("span", null, "0"));
      cols.append(c);
    });
  }
  cols.querySelectorAll(".swim-col").forEach(function (c) {
    var s = c.querySelector("span"), v = String(counts[c.dataset.status] || 0);
    if (s.textContent !== v) s.textContent = v;
  });
  return cols;
}

function text(n, v) { if (n.textContent !== v) n.textContent = v; }

// #board's children: {nodes, changed}. lanesFor(tasks, rowKey) is board.js's
// five lanes for those tasks.
export function boardLayout(shown, lanesFor) {
  follow();
  var groups = groupTasks(shown);
  if (groups.length === 1 && groups[0].key === null) return { nodes: lanesFor(shown, null), changed: false };
  var counts = {}, changed = false;
  shown.forEach(function (t) { var s = t.status || "backlog"; counts[s] = (counts[s] || 0) + 1; });
  setAttr(boardEl, "data-empty-cols", LANES.filter(function (l) { return !counts[l[0]]; })
    .map(function (l) { return l[0]; }).join(" "));
  var nodes = [colHead(counts)];
  groups.forEach(function (g) {
    var r = rowNode(g), shut = isCollapsed(g.key), n = g.tasks.length;
    var lanes = shut ? [] : lanesFor(g.tasks, currentDisplay().group + ":" + g.key);
    lanes.forEach(function (lane) { if (lane.dataset.groupKey !== g.key) lane.dataset.groupKey = g.key; });
    text(r.name, g.name);
    text(r.count, String(n));
    r.btn.setAttribute("aria-expanded", shut ? "false" : "true");
    r.btn.setAttribute("aria-label", g.name + ", " + n + (n === 1 ? " task" : " tasks") + (shut ? ", collapsed" : ""));
    r.node.classList.toggle("collapsed", shut);
    changed = syncChildren(r.node, [r.head].concat(lanes)) || changed;
    nodes.push(r.node);
  });
  if (!groups.length) {
    none = none || el("p", "swim-none", "No tasks to show");
    nodes.push(none);
  }
  return { nodes: nodes, changed: changed };
}
