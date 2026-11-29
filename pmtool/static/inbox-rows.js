// PM local board: the Inbox's rows (inbox-view.js lays them out in its
// sections and owns the keys). One <li> per item, kept while the item is
// listed and redrawn only when its text changes, so focus, an open Snooze
// menu and an expanded roll-up survive polls. Kinds of row:
//   - an item: unread dot (its name, "Unread: ", is read out before the
//     title; the only unread mark), title, the sentence of its newest event
//     and when, on one line; Mark read and Snooze (an item
//     waiting on you has Snooze only: it goes away when you act on it);
//   - a sprint roll-up: the same row as a disclosure button (aria-expanded)
//     that opens in place to its merged tasks, one row per task (each opens
//     the task's sheet; an unread one has the dot too), with "5 new" once it was read and newer merges
//     joined it, and "warnings" on merges whose tests failed or warned;
//   - a planned goal request: Open sprint (request-goal.js's openSprint);
//   - the summary line: "N other updates", a disclosure button that opens
//     to one sentence of counts and a link to the Activity feed.
// Every row that takes the roving focus is a button.inbox-row with a
// data-id, in visual order.
import { ALL, ago, el, feature, state, when } from "/core.js";
import { itemId } from "/inbox.js";
import { fillMeta } from "/meta-line.js";
import { openSprint } from "/request-goal.js";
import { sprintLabel } from "/sprint-label.js";

export var EARLIER = "sprints:earlier:merged";

export function target(i, ui) {
  if (i.kind === "rollup") return { kind: "rollup" };
  if (i.task) return { kind: "task", id: i.project + "--" + i.task };
  var m = /^request:(\d+)$/.exec(i.key);
  if (m && ui.openAsk) return { kind: "request", id: Number(m[1]) };
  m = /^squad:(.+)$/.exec(i.key);
  if (m) return { kind: "squad", name: m[1] };
  return null;
}

export function memberId(i, m) { return itemId(i) + "/" + m.task; }

function action(label, fn, key) {
  var b = el("button", "inbox-act", label);
  b.type = "button";
  b.tabIndex = -1;
  if (key) b.setAttribute("aria-keyshortcuts", key);
  b.addEventListener("click", fn);
  return b;
}

function mode(i, snoozed) { return snoozed ? "snoozed" : i.section === "waiting" ? "waiting" : "plain"; }

// h: {open(item, button), toggleRead(item), menu(item, anchor),
//     member(item, member, button), unsnooze(item)}
export function createRows(h) {
  var rows = {};

  function make(id, md, rollup) {
    var li = el("li", "inbox-item");
    li.dataset.id = id;
    var main = el("button", "inbox-row");
    main.type = "button";
    main.dataset.id = id;
    main.tabIndex = -1;
    var dot = el("span", "inbox-dot");
    dot.setAttribute("aria-hidden", "true");
    var text = el("span", "inbox-text");
    main.append(dot);
    if (rollup) {
      var chev = el("span", "inbox-chev");
      chev.setAttribute("aria-hidden", "true");
      main.append(chev);
      main.setAttribute("aria-expanded", "false");
      main.setAttribute("aria-controls", "inbox-m-" + id.replace(/[^\w-]/g, "_"));
    }
    main.append(text);
    function item() { return rows[id] ? rows[id].item : null; }
    main.addEventListener("click", function () { if (item()) h.open(item(), main); });
    var box = el("span", "inbox-acts"), acts = [];
    if (md === "snoozed") acts = [action("Unsnooze", function () { h.unsnooze(item()); })];
    else {
      if (md === "plain") acts.push(action("Mark read", function () { h.toggleRead(item()); }, "E"));
      acts.push(action("Snooze", function (e) { h.menu(item(), e.currentTarget); }, "H"));
    }
    box.append.apply(box, acts);
    var top = el("div", "inbox-line");
    top.append(main, box);
    li.append(top);
    var sub = null;
    if (rollup) {
      sub = el("ul", "inbox-members");
      sub.id = main.getAttribute("aria-controls");
      sub.hidden = true;
      li.append(sub);
    }
    return { li: li, main: main, text: text, acts: acts, sub: sub, mode: md, rollup: rollup, sig: null, msig: null, item: null };
  }

  function members(c, i, open) {
    c.main.setAttribute("aria-expanded", String(open));
    c.sub.hidden = !open;
    var s = open ? (i.members || []).map(function (m) { return [m.task, m.title, m.unread, m.warnings, ago(m.time)].join("~"); }).join("|") : "";
    if (c.msig === s) return;
    c.msig = s;
    if (!open) { c.sub.replaceChildren(); return; }
    var a = document.activeElement, had = a && c.sub.contains(a) ? a.dataset.id : null;
    c.sub.replaceChildren.apply(c.sub, (i.members || []).map(function (m) {
      var li = el("li", "inbox-member"), b = el("button", "inbox-row");
      b.type = "button";
      b.tabIndex = -1;
      b.dataset.id = memberId(i, m);
      b.setAttribute("aria-haspopup", "dialog");
      var t = el("span", "inbox-title");
      if (m.unread) t.append(el("span", "sr-only", "Unread: "));
      t.append(m.title);
      var meta = el("span", "inbox-meta");
      if (m.warnings) meta.append(el("span", "inbox-warn", "warnings"));
      var tm = el("time", null, ago(m.time));
      tm.dateTime = m.time;
      tm.title = when(m.time);
      meta.append(tm);
      var dot = el("span", "inbox-dot");
      dot.setAttribute("aria-hidden", "true");
      li.dataset.unread = m.unread ? "true" : "false";
      var tx = el("span", "inbox-text");
      tx.append(t, meta);
      b.append(dot, tx);
      b.addEventListener("click", function () { h.member(c.item, m, b); });
      li.append(b);
      return li;
    }));
    if (had) {
      var back = c.sub.querySelector('[data-id="' + CSS.escape(had) + '"]');
      if (back) back.focus({ preventScroll: true });
    }
  }

  // A planned goal's row: "Open sprint" first among its actions (an
  // .inbox-act, so it joins the row's roving Tab stop like Mark read).
  function sprintAct(c, i) {
    var name = c.mode === "snoozed" ? null : i.sprint || null;
    if (c.sprintName === name) return;
    c.sprintName = name;
    if (c.sprintBtn) { c.sprintBtn.remove(); c.sprintBtn = null; }
    if (!name) return;
    var b = action("Open sprint", function () { openSprint(i.project, name); });
    b.classList.add("inbox-sprint");
    b.setAttribute("aria-label", "Open " + sprintLabel(name, true) + ": " + i.title);
    c.sprintBtn = b;
    c.main.parentNode.querySelector(".inbox-acts").prepend(b);
  }

  // o: {snoozed, expanded}
  function rowFor(i, o) {
    var id = itemId(i), md = mode(i, o.snoozed), rollup = i.kind === "rollup" && !o.snoozed, c = rows[id];
    if (!c || c.mode !== md || c.rollup !== rollup) c = rows[id] = make(id, md, rollup);
    c.item = i;
    if (rollup) members(c, i, !!o.expanded);
    var s = [i.title, i.summary, i.time, i.unread, i.count, i.new_count, state.project === ALL, ago(i.time)].join("|");
    sprintAct(c, i);
    if (c.sig === s) return c.li;
    c.sig = s;
    c.li.dataset.unread = i.unread ? "true" : "false";
    c.li.dataset.section = i.section || "";
    var t = target(i, {});
    if (t && t.kind === "task") c.main.setAttribute("aria-haspopup", "dialog");
    else c.main.removeAttribute("aria-haspopup");
    var title = el("span", "inbox-title");
    if (i.unread) title.append(el("span", "sr-only", "Unread: "));
    title.append(i.title);
    var meta = el("span", "inbox-meta"), facts = [];
    if (state.project === ALL) facts.push(el("span", "proj", i.project));
    // One unread mark per row: the dot (named "Unread" above). A read
    // roll-up that newer merges joined says how many are new.
    if (i.new_count) facts.push(el("span", "inbox-new", i.new_count + " new"));
    var age = ago(i.time);  // "waiting 6m" (since the task came to you)
    var tm = el("time", null, i.section === "waiting" && / ago$/.test(age) ? "waiting " + age.replace(/ ago$/, "") : age);
    tm.dateTime = i.time;
    tm.title = when(i.time);
    facts.push(tm);
    if (i.count > 1 && !rollup) facts.push(i.count + " updates");
    if (o.snoozed) {
      facts.push(i.snoozed_until && i.snoozed_until < "9999"
        ? "snoozed until " + when(i.snoozed_until) : "snoozed until it changes");
    }
    fillMeta(meta, facts);   // read aloud apart (meta-line.js)
    c.text.replaceChildren(title, el("span", "inbox-summary", i.summary), meta);
    c.acts.forEach(function (b) {
      var w = b.textContent === "Unsnooze" ? "Unsnooze" : b.textContent === "Snooze" ? "Snooze" : null;
      if (w) { b.setAttribute("aria-label", w + ": " + i.title); return; }
      b.textContent = i.unread ? "Mark read" : "Mark unread";
      b.setAttribute("aria-label", (i.unread ? "Mark read: " : "Mark unread: ") + i.title);
      b.hidden = i.key === EARLIER;
    });
    return c.li;
  }

  return {
    rowFor: rowFor,
    get: function (id) { return rows[id] || null; },
    // The item and, for a merged task's row, which member it is.
    find: function (id) {
      if (rows[id]) return { item: rows[id].item, member: null };
      var cut = id.lastIndexOf("/"), c = cut > 0 ? rows[id.slice(0, cut)] : null;
      if (!c || !c.item || !c.item.members) return null;
      var m = c.item.members.filter(function (x) { return x.task === id.slice(cut + 1); })[0];
      return m ? { item: c.item, member: m } : null;
    },
    forget: function (keep) { Object.keys(rows).forEach(function (id) { if (!keep[id]) delete rows[id]; }); }
  };
}

// The summary line: one row, "N other updates", that opens in place.
export function createSummary(onToggle, onActivity) {
  var li = el("li", "inbox-item inbox-other"), sig = null;
  var top = el("div", "inbox-line");
  var main = el("button", "inbox-row");
  main.type = "button";
  main.dataset.id = "other";
  main.tabIndex = -1;
  main.setAttribute("aria-expanded", "false");
  main.setAttribute("aria-controls", "inbox-other-text");
  var label = el("span", "inbox-title"), chev = el("span", "inbox-chev");
  chev.setAttribute("aria-hidden", "true");
  var spacer = el("span", "inbox-dot");
  spacer.setAttribute("aria-hidden", "true");
  var tx = el("span", "inbox-text");
  tx.append(label);
  main.append(spacer, chev, tx);
  main.addEventListener("click", onToggle);
  top.append(main);
  var body = el("div", "inbox-other-text");
  body.id = "inbox-other-text";
  body.hidden = true;
  li.append(top, body);
  function paint(summaries, open) {
    var total = summaries.reduce(function (n, s) { return n + (s.total || 0); }, 0);
    main.setAttribute("aria-expanded", String(open));
    body.hidden = !open;
    var s = [total, open, summaries.map(function (x) { return x.project + ":" + x.text; }).join("|")].join("|");
    if (s === sig) return li;
    sig = s;
    label.textContent = total + " other update" + (total === 1 ? "" : "s");
    var many = summaries.length > 1;
    var lines = summaries.filter(function (x) { return !many || x.total; }).map(function (x) {
      return el("p", null, (many ? x.project + ": " : "") + (x.text || ""));
    });
    var link = el("button", "link inbox-activity", "Open the Activity feed");
    link.type = "button";
    link.addEventListener("click", onActivity);
    body.replaceChildren.apply(body, lines.concat([link]));
    return li;
  }
  return { li: li, paint: paint, button: main };
}

feature({ name: "inbox-rows", order: 470 });
