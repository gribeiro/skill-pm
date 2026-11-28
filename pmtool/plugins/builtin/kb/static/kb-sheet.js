// PM local board, knowledge base: the task sheet's Knowledge section (a
// board.detailSection that kb.js registers). It lists the entries linked to
// the task (GET /api/x/kb/<project>?task=SLUG), each a link to the entry on
// the knowledge base page (the sheet closes first) with an Unlink button,
// and "Link an entry": a picker of the project's other entries and Link.
// A spike task's result page comes first, as "Spike result" with its
// decision line (kb-spike.js). Refetched when a kb_* event arrives while the
// sheet shows the task. A helper module (no mount).
import { el, state } from "/core.js";
import { announce } from "/keys.js";
import { closeDetail } from "/detail.js";
import { button, tally } from "./kb-list.js";
import { spikeBlock, spikePage } from "./kb-spike.js";

var cur = null;    // {box, t, ctx, seq}

// render(box, t) of the section; ctx: {board, url(slug), go(url)}.
export function renderSheet(box, t, ctx) {
  cur = { box: box, t: t, ctx: ctx, seq: 0, linked: null, all: null, error: null };
  box.classList.add("kb-sheet");
  box.append(el("p", "muted small", "Loading…"));
  load(cur);
}

export function sheetEvents(events) {
  if (!cur || !cur.box.isConnected || state.openId !== cur.t.id) return;
  if (events.some(function (e) { return e.project === cur.t.project; })) load(cur, null);
}

function load(c, focusK) {
  var n = ++c.seq, b = c.ctx.board, p = b.enc(c.t.project);
  Promise.all([b.api("GET", p + "?task=" + b.enc(c.t.slug)), b.api("GET", p)]).then(function (res) {
    if (c !== cur || n !== c.seq) return;
    c.linked = res[0].entries || [];
    c.all = res[1].entries || [];
    c.error = null;
    draw(c, focusK);
  }, function (err) {
    if (c !== cur || n !== c.seq) return;
    c.error = err.message;
    draw(c, focusK);
  });
}

function draw(c, focusK) {
  var box = c.box;
  if (!box.isConnected) return;
  var active = document.activeElement, k = focusK || (active && box.contains(active) ? active.dataset.k : null);
  if (c.error && !c.linked) {
    box.replaceChildren(el("p", "muted small", "Couldn't load the knowledge base: " + c.error));
    return;
  }
  var out = [];
  function link(text, e, cls) {
    var a = el("a", cls, text);
    a.href = c.ctx.url(e.slug);
    a.dataset.k = "open:" + e.slug;
    a.addEventListener("click", function (ev) {
      if (ev.button !== 0 || ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey) return;
      ev.preventDefault();
      closeDetail();
      c.ctx.go(c.ctx.url(e.slug));
    });
    return a;
  }
  var page = spikePage(c.t, c.linked), block = spikeBlock(c.t, page, link);
  if (block) out.push(block);
  var others = c.linked.filter(function (e) { return e !== page; });
  if (!others.length) {
    if (!page) out.push(el("p", "muted small", "No knowledge base entries are linked to this task."));
  } else {
    var ul = el("ul", "kb-sheet-list");
    others.forEach(function (e) {
      var li = el("li");
      var a = link(e.title, e, "kb-sheet-entry");
      var t = tally(e.counts, e.attempts);
      var un = button("Unlink", "quiet kb-unlink", "unlink:" + e.slug, "Unlink " + e.title + " from this task");
      un.addEventListener("click", function () { setLink(c, e, false, un); });
      var what = el("div", "kb-sheet-what");
      what.append(a, el("span", "muted small", (e.kind === "page" ? "Page" : "Problem") + (t ? ", " + t : "")));
      li.append(what, un);
      ul.append(li);
    });
    out.push(ul);
  }
  var linked = c.linked.map(function (e) { return e.slug; });
  var rest = c.all.filter(function (e) { return linked.indexOf(e.slug) < 0; });
  if (rest.length) {
    var row = el("div", "kb-sheet-link");
    var sel = el("select");
    sel.id = "kb-sheet-pick";
    sel.dataset.k = "pick";
    sel.setAttribute("aria-label", "Entry to link to this task");
    rest.slice().sort(function (x, y) { return x.title.localeCompare(y.title); }).forEach(function (e) {
      var o = el("option", null, e.title);
      o.value = e.slug;
      sel.append(o);
    });
    var go = button("Link", null, "link", "Link the chosen entry to this task");
    go.addEventListener("click", function () {
      var e = rest.filter(function (x) { return x.slug === sel.value; })[0];
      if (e) setLink(c, e, true, go);
    });
    var lab = el("label", "kb-label", "Link an entry");
    lab.htmlFor = sel.id;
    row.append(lab, sel, go);
    out.push(row);
  } else if (!c.all.length) {
    out.push(el("p", "muted small", "The knowledge base has no entries yet."));
  }
  box.replaceChildren.apply(box, out);
  if (k) {
    var again = box.querySelector('[data-k="' + k + '"]') || box.querySelector('[data-k^="unlink:"]') || box.querySelector('[data-k="pick"]');
    if (again) again.focus();
  }
}

function setLink(c, e, on, btn) {
  btn.disabled = true;
  var b = c.ctx.board;
  b.api("POST", b.enc(c.t.project) + "/" + b.enc(e.slug) + (on ? "/link" : "/unlink"), { task: c.t.slug }).then(function () {
    announce((on ? "Linked " : "Unlinked ") + e.title + (on ? " to " : " from ") + (c.t.title || c.t.slug));
    load(c, on ? "unlink:" + e.slug : "pick");
  }, function (err) {
    btn.disabled = false;
    announce("Couldn't " + (on ? "link " : "unlink ") + e.title + ": " + err.message);
  });
}
