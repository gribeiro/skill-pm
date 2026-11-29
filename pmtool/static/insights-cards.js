// PM local board: one insight on the Insights page (docs/design/insights-2.md,
// sections 3.2, 3.3, 5.4 and 7), from the store's read shape
// (docs/insights-store.md, 3.3). Reading order, for the eye, the keyboard
// and a screen reader: the headline, what it rests on, what was counted,
// "Why.", "What to change.", then the actions (act, ask about it, look at
// the evidence, push back), the questions asked about it and the receipts. The trend sits beside the prose (under it
// below 1024 px) and is an image with every value in its name.
//   card(ins, ctx)   a new <li> for the list; ctx: {reload, react (bool)}
//   sig(ins)         what a card shows, as one string: a poll rebuilds a card
//                    only when it changed
// A card the user dismissed or marked wrong folds to one line with the
// reason and Undo; an action taken shows what it made ("Filed as SLUG on
// 29 Nov." and the task's status) in place of its button.
import { el, feature } from "/core.js";
import { drawTrend } from "/insights-trend.js";
import { day, hit, openEv, openEvidence, openTask, prose, receiptList, showReceipt, sources } from "/insights-receipts.js";
import { act, drafts, pushBack, undo } from "/insights-react.js";
import { askButton, talk } from "/insights-ask.js";
import { entryUrl, openUrl } from "/kb-events.js";

var STATUS = { backlog: ["Backlog", "neutral"], in_progress: ["In progress", "progress"], review: ["In review", "you"],
               blocked: ["Blocked", "danger"], done: ["Done", "accent"] };

export function sig(ins, react) { return JSON.stringify(ins) + (react ? "1" : "0"); }

function button(text, cls, onClick) {
  var b = el("button", cls, text);
  b.type = "button";
  if (onClick) b.addEventListener("click", onClick);
  return b;
}

// ------------------------------------------------------------ folded

function folded(li, art, ins, ctx) {
  var f = ins.folded || {}, wrong = ins.state === "wrong";
  art.dataset.folded = ins.state;
  var box = el("div", "ins-fold"), h = el("h3", null, ins.headline);
  h.id = "ins-h-" + ins.id;
  var what = el("span", "ins-fold-what", (wrong ? "You marked this wrong on " : "You dismissed this on ") + day(f.at));
  var why = el("p", "ins-fold-why");
  if (wrong) {
    var slug = f.ref || "analyst-corrections", a = el("a", null, slug);
    a.href = entryUrl(null, slug);
    a.addEventListener("click", function (e) { e.preventDefault(); openUrl(a.getAttribute("href")); });
    why.append("Saved as a correction in the knowledge base (", a, "): ");
  } else if (f.text) why.append("Your reason: ");
  if (wrong || f.text) why.append(el("span", "ins-fold-text", "“" + (f.text || "") + "”"));
  else why.append("No reason given.");
  var u = button("Undo", "quiet ins-undo", function () { u.disabled = true; undo(ins, ctx.reload); });
  u.setAttribute("aria-describedby", h.id + (ctx.react ? "" : " ins-off"));
  u.disabled = !ctx.react;
  box.append(what, el("span", "spacer"), u, h, why);
  art.append(box);
  return li;
}

// ------------------------------------------------------------ acted

// What an action made, read now (the store's followup).
function done(a, x) {
  var u = x.followup || {}, p = el("p", "ins-done"), who = x.by === "pm" ? "The PM" : null;
  if (u.kind === "task") {
    var t = el("a", null, u.slug);
    t.href = "#";
    t.addEventListener("click", function (e) { e.preventDefault(); openTask(u.slug, t); });
    if (who) p.append("The PM filed ", t, " from this on " + day(x.at) + ".");
    else p.append("Filed as ", t, " on " + day(x.at) + ".");
    var st = STATUS[u.status];
    if (st) { var b = el("span", "badge", st[0]); b.dataset.tone = st[1]; p.append(b); }
    else if (u.status === null) p.append(" It was deleted since.");
  } else if (u.kind === "kb") {
    var k = el("a", null, u.slug);
    k.href = entryUrl(null, u.slug);
    k.addEventListener("click", function (e) { e.preventDefault(); openUrl(k.getAttribute("href")); });
    p.append("Added as the convention ", k, " on " + day(x.at) + (u.exists === false ? "; it was removed since." : "; briefs include it from now on."));
  } else if (u.kind === "goal") {
    p.append("Proposed as roadmap goal #" + u.id + " on " + day(x.at) + "." + (u.state ? " " + u.state.charAt(0).toUpperCase() + u.state.slice(1) + "." : ""));
  } else if (u.kind === "setting") {
    p.append("You went to the setting " + u.name + " on " + day(x.at) + "." + (u.value != null ? " Now " + u.value + "." : ""));
  } else p.append(a.label + ": done on " + day(x.at) + ".");
  return p;
}

// ------------------------------------------------------------ the card

export function card(ins, ctx) {
  var li = el("li"), art = el("article", "ins");
  art.dataset.id = ins.id;
  art.dataset.key = ins.key;
  art.setAttribute("aria-labelledby", "ins-h-" + ins.id);
  li.append(art);
  if (ins.state === "dismissed" || ins.state === "wrong") return folded(li, art, ins, ctx);

  var h3 = el("h3", null, ins.headline);
  h3.id = "ins-h-" + ins.id;
  art.append(h3);
  var src = sources(ins);
  if (src) art.append(el("p", "ins-src", src));
  var grid = el("div", "ins-grid"), main = el("div", "ins-main");
  grid.dataset.trend = ins.trend ? "yes" : "none";
  main.append(prose(el("p", "ins-p ins-facts"), ins.facts, ins, art));
  if (ins.why) {
    var why = el("p", "ins-p ins-why");
    why.append(el("span", "ins-run-in", "Why. "));
    main.append(prose(why, ins.why, ins, art));
  }
  if (ins.change) {
    var ch = el("p", "ins-p ins-change");
    ch.append(el("span", "ins-run-in", "What to change. "));
    main.append(prose(ch, ins.change, ins, art));
  }
  var actedBy = {};
  (ins.acted || []).forEach(function (x) { (actedBy[x.action] = actedBy[x.action] || []).push(x); });
  (ins.actions || []).forEach(function (a) {
    (actedBy[a.index] || []).forEach(function (x) { main.append(done(a, x)); });
  });
  // A task filed from it that is none of its actions (action null).
  (actedBy["null"] || []).forEach(function (x) { main.append(done({ label: "File a task" }, x)); });
  grid.append(main);
  var fig = ins.trend ? drawTrend(ins.trend) : null;
  if (fig) {
    var aside = el("div", "ins-aside");
    aside.append(fig);
    grid.append(aside);
  } else grid.dataset.trend = "none";
  art.append(grid);

  var foot = el("div", "ins-foot"), offId = "ins-off";
  (ins.actions || []).forEach(function (a) {
    if (actedBy[a.index]) return;
    var b = button(a.label, "ins-act", function () { act(ins, a, b, ctx.reload); });
    b.dataset.action = a.index;
    b.setAttribute("aria-describedby", h3.id + (ctx.react ? "" : " " + offId));
    b.disabled = !ctx.react;
    foot.append(b);
  });
  // Ask about this: a short thread under the insight (insights-ask.js).
  foot.append(askButton(ins, art, ctx), el("span", "spacer"));
  var n = (ins.receipts || []).length;
  var evb = button("Evidence (" + n + ")", "quiet ins-ev-toggle ins-quiet");
  var chev = el("span", "chev", "▾");
  chev.setAttribute("aria-hidden", "true");
  evb.append(chev);
  evb.setAttribute("aria-expanded", "false");
  evb.setAttribute("aria-controls", "ev-" + ins.id);
  evb.addEventListener("click", function () { openEvidence(art, evb.getAttribute("aria-expanded") !== "true"); });
  var dis = button("Dismiss", "quiet ins-dismiss ins-quiet", function () { pushBack(art, ins, "dismissed", ctx.reload); });
  var wrong = button("This is wrong", "quiet ins-wrong ins-quiet", function () { pushBack(art, ins, "wrong", ctx.reload); });
  [dis, wrong].forEach(function (b) {
    b.setAttribute("aria-describedby", h3.id + (ctx.react ? "" : " " + offId));
    b.disabled = !ctx.react;
  });
  foot.append(evb, dis, wrong);
  art.append(foot);
  var thread = talk(ins, art, ctx);
  if (thread) art.append(thread);

  var ev = el("div", "ins-ev");
  ev.id = "ev-" + ins.id;
  ev.hidden = true;
  ev.append(receiptList(ins), el("p", "ins-ev-foot",
    "Written by the analyst from these records; pm checked that each figure is in its receipt before the insight was shown."));
  art.append(ev);

  // What a poll must not lose: the open receipts, the figure followed, a
  // reason being typed.
  if (openEv.has(ins.id)) openEvidence(art, true);
  if (hit.insight === ins.id && hit.rcpt) {
    var r = art.querySelector('.rcpt[data-rcpt="' + hit.rcpt + '"]');
    if (r) r.dataset.hit = "true";
    var c = art.querySelector('a.ins-cite[data-rcpt="' + hit.rcpt + '"]');
    if (c) c.setAttribute("aria-current", "true");
  }
  var d = drafts.get(ins.id);
  if (d && ctx.react) pushBack(art, ins, d.kind, ctx.reload, true);
  return li;
}

export { showReceipt };

feature({ name: "insights-cards", order: 542 });
