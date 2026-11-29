// PM local board, knowledge base: the list of entries (kb.js shows it at
// /kb). A search box (plain text, every word must match: GET
// /api/x/kb/<project>?q=, which also searches attempts), Kind (All,
// Problems, Pages), Tag, Claimed (entries with a claimed outcome nobody else
// has observed yet), Removed and New entry; then one row per entry:
// its title (a link to the entry, in the text colour: a list to read, not a
// page of links), the first line of its diagnosis or summary (or the search
// snippet), and one meta line: kind, attempts by outcome, tags and age.
// Rows come PAGE at a time ("Show more"), so 300 entries stay light. The
// filters live in ctx.list and survive going to an entry and back; polls
// refresh the rows only when the data changed, keeping focus and the typed
// search. A helper module (no mount).
import { ago, el, when } from "/core.js";
import { announce } from "/keys.js";
import { fillMeta } from "/meta-line.js";
import { firstLine } from "./kb-text.js";
import { openEntryForm } from "./kb-forms.js";
import { SPIKE } from "./kb-spike.js";

var PAGE = 50;
var WORDS = { worked: "worked", failed: "failed", mixed: "mixed", unknown: "unknown",
              pending: "awaiting an outcome" };
var ORDER = ["worked", "failed", "mixed", "unknown", "pending"];

export function plural(n, one, many) { return n + " " + (n === 1 ? one : many || one + "s"); }

// "4 attempts: 1 worked (claimed), 2 failed, 1 awaiting an outcome" ("" for
// none): a claimed status never reads plain (kb.counts_text). claims:
// {status: n} of the claims nobody else has observed yet.
export function tally(counts, n, claims) {
  if (!n) return "";
  var parts = ORDER.filter(function (k) { return counts && counts[k]; })
    .map(function (k) {
      var m = (claims && claims[k]) || 0;
      return counts[k] + " " + WORDS[k] + (m ? (m === counts[k] ? " (claimed)" : " (" + m + " claimed)") : "");
    });
  return plural(n, "attempt") + (parts.length ? ": " + parts.join(", ") : "");
}

export function stamp(iso, prefix) {
  var t = el("time", null, (prefix || "") + ago(iso));
  t.dateTime = iso || "";
  t.title = when(iso);
  if (!prefix) t.dataset.ts = iso || ""; // tickAgo() keeps it current
  return t;
}

export function button(text, cls, k, label) {
  var b = el("button", cls || null, text);
  b.type = "button";
  if (k) b.dataset.k = k;
  if (label) b.setAttribute("aria-label", label);
  return b;
}

// A link to an entry that navigates in the page (a plain link otherwise).
export function entryLink(ctx, slug, text, cls) {
  var a = el("a", cls || null, text);
  a.href = ctx.entryUrl(slug);
  a.dataset.k = "row:" + slug;
  a.addEventListener("click", function (e) {
    if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    ctx.open(slug);
  });
  return a;
}

export function kindLabel(kind) { return kind === "page" ? "Page" : "Problem"; }

function intro(ctx) {
  return "What agents working on " + ctx.project + " have learned: problems that keep coming back, with every " +
         "attempt to fix them and what happened, and pages on how the project works.";
}

// The page head's one sentence (css/820-page-head.css), under the title
// plugin-pages.js puts in the page's .page-head; "" takes it away.
export function headSub(box, text) {
  var sec = box.closest(".plugin-page"), titles = sec && sec.querySelector(".page-head-titles");
  if (!titles) return;
  var p = titles.querySelector(".kb-intro");
  if (!text) { if (p) p.remove(); return; }
  if (!p) { p = el("p", "kb-intro page-head-sub"); titles.append(p); }
  if (p.textContent !== text) p.textContent = text;
}

function emptyState(ctx) {
  var box = el("div", "kb-empty");
  box.append(el("h3", null, "No knowledge yet"),
             el("p", null, "This is where agents keep what they learn about " + ctx.project + ": problems that keep " +
                "coming back, with every attempt to fix them (what was changed, why, what it should do and what it " +
                "did, failures included), and pages on how the project works and its conventions."),
             el("p", null, "Agents fill it as they work, and each worker's brief brings the entries that match its " +
                "task. You can read it here, correct anything, or add an entry yourself."));
  var cmds = el("p", "kb-cmds");
  cmds.append("From a terminal: ", el("code", null, "pm kb add"), " ", el("code", null, "pm kb search"));
  box.append(cmds);
  var add = button("New entry", "primary", "empty-new");
  add.addEventListener("click", function () { newEntry(ctx); });
  box.append(add);
  return box;
}

function newEntry(ctx) {
  openEntryForm(ctx, null, function (e) { ctx.open(e.slug); });
}

// The list view: renders into `box`; returns {project, refresh}.
export function renderList(box, ctx) {
  var st = ctx.list, all = null, found = null, error = null, sig = null, timer = null, seq = 0;
  if (!st.shown) st.shown = PAGE;
  var q = el("input");
  q.type = "search";
  q.id = "kb-q";
  q.value = st.q;
  q.placeholder = "Search titles, diagnoses, pages and attempts";
  q.setAttribute("aria-label", "Search the knowledge base");
  q.autocomplete = "off";
  var kinds = el("div", "segmented kb-kinds");
  kinds.setAttribute("role", "group");
  kinds.setAttribute("aria-label", "Kind");
  [["", "All"], ["problem", "Problems"], ["page", "Pages"]].forEach(function (k) {
    var b = button(k[1], "kb-kind", "kind:" + k[0]);
    b.dataset.kind = k[0];
    kinds.append(b);
  });
  var tag = el("select");
  tag.id = "kb-tag";
  tag.setAttribute("aria-label", "Tag");
  // Spikes: the spike results (pages tagged spike), shown once there is one.
  var spikes = button("Spikes", "kb-spikes", "spikes");
  spikes.title = "Show the spike results: what each spike found and decided";
  // Claimed: entries whose outcome only its author or merger has seen.
  var claimed = button("Claimed", "kb-claimed", "claimed");
  claimed.title = "Show the entries with a claimed outcome nobody else has observed yet, to confirm or refute";
  var removed = button("Removed", "kb-removed", "removed");
  removed.title = "Show the entries you removed, to read or restore them";
  var add = button("New entry", "primary", "new");
  var bar = el("div", "kb-toolbar");
  bar.setAttribute("role", "search");
  bar.append(q, kinds, tag, spikes, claimed, removed, add);
  var count = el("p", "kb-count");
  var list = el("ul", "kb-list");
  list.setAttribute("aria-label", "Entries");
  var more = button("", "kb-more", "more");
  var body = el("div", "kb-list-body");
  body.append(count, list, more);
  headSub(box, intro(ctx));
  box.replaceChildren(bar, body);

  q.addEventListener("input", function () {
    clearTimeout(timer);
    timer = setTimeout(function () { st.q = q.value.trim(); st.shown = PAGE; load(true); }, 250);
  });
  q.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && q.value) { e.preventDefault(); e.stopPropagation(); q.value = ""; st.q = ""; load(true); }
  });
  kinds.addEventListener("click", function (e) {
    var b = e.target.closest("button");
    if (!b) return;
    st.kind = b.dataset.kind;
    st.shown = PAGE;
    load(true);
  });
  tag.addEventListener("change", function () { st.tag = tag.value; st.shown = PAGE; draw(true); });
  spikes.addEventListener("click", function () { st.tag = st.tag === SPIKE ? "" : SPIKE; st.shown = PAGE; draw(true); });
  claimed.addEventListener("click", function () { st.claimed = !st.claimed; st.shown = PAGE; draw(true); });
  removed.addEventListener("click", function () { st.removed = !st.removed; st.shown = PAGE; all = null; load(true); });
  add.addEventListener("click", function () { newEntry(ctx); });
  more.addEventListener("click", function () {
    var before = st.shown;
    st.shown += PAGE;
    draw(false);
    var next = list.children[before] && list.children[before].querySelector("a");
    if (next) next.focus();
  });

  function load(say) {
    var n = ++seq, removedNow = st.removed, words = removedNow ? "" : st.q;
    var reqs = [ctx.api("GET", removedNow ? "?removed=1" : "")];
    if (words) reqs.push(ctx.api("GET", "?q=" + encodeURIComponent(words) + "&limit=100" + (st.kind ? "&kind=" + st.kind : "")));
    Promise.all(reqs).then(function (res) {
      if (n !== seq) return;
      all = res[0].entries || [];
      found = words ? (res[1].results || []) : null;
      error = null;
      draw(say);
    }, function (err) {
      if (n !== seq) return;
      error = err.message || String(err);
      draw(say);
    });
  }

  function rows() {
    var src = found || all || [];
    return src.filter(function (e) {
      if (st.kind && e.kind !== st.kind) return false;
      if (st.tag && e.tags.indexOf(st.tag) < 0) return false;
      if (st.claimed && !st.removed && !(e.counts && e.counts.claimed)) return false;
      if (st.removed && st.q) {
        var hay = (e.title + " " + e.slug + " " + e.summary + " " + e.tags.join(" ")).toLowerCase();
        return st.q.toLowerCase().split(/\s+/).every(function (w) { return hay.indexOf(w) >= 0; });
      }
      return true;
    });
  }

  function tagOptions() {
    var n = {};
    (all || []).forEach(function (e) { e.tags.forEach(function (t) { n[t] = (n[t] || 0) + 1; }); });
    var names = Object.keys(n).sort();
    if (st.tag && !n[st.tag]) names.unshift(st.tag);
    var want = [""].concat(names).join("|");
    if (tag.dataset.sig !== want) {
      tag.dataset.sig = want;
      var opts = [el("option", null, "Any tag")];
      opts[0].value = "";
      names.forEach(function (t) {
        var o = el("option", null, t + (n[t] ? " (" + n[t] + ")" : ""));
        o.value = t;
        opts.push(o);
      });
      tag.replaceChildren.apply(tag, opts);
    }
    tag.value = st.tag;
    tag.hidden = !names.length;
    spikes.hidden = !n[SPIKE] && st.tag !== SPIKE;
    spikes.setAttribute("aria-pressed", st.tag === SPIKE ? "true" : "false");
    var anyClaim = (all || []).some(function (e) { return e.counts && e.counts.claimed; });
    claimed.hidden = st.removed || (!anyClaim && !st.claimed);
    claimed.setAttribute("aria-pressed", st.claimed ? "true" : "false");
  }

  function row(e) {
    var li = el("li", "kb-row");
    li.dataset.kind = e.kind;
    var head = el("p", "kb-row-head");
    head.append(entryLink(ctx, e.slug, e.title, "kb-row-title"));
    li.append(head);
    var line = e.snippet || firstLine(e.summary, 220);
    if (line) li.append(el("p", "kb-row-sum", line));
    // The facts on one quiet line: kind, attempts, tags, age.
    var meta = el("p", "kb-row-meta"), tags = null;
    if (e.tags.length) {
      tags = el("span", "kb-tags");
      e.tags.forEach(function (x) { tags.append(el("span", "tag", x)); });
    }
    fillMeta(meta, [el("span", "kb-kind-word", kindLabel(e.kind)), tally(e.counts, e.attempts, e.claims), tags,
                    e.removed ? stamp(e.removed, "removed ") : stamp(e.updated, "updated ")]);
    li.append(meta);
    if (e.removed) {
      var r = button("Restore", "kb-restore", "restore:" + e.slug, "Restore " + e.title);
      r.addEventListener("click", function () { restore(e, r); });
      li.append(r);
    }
    return li;
  }

  function restore(e, btn) {
    btn.disabled = true;
    ctx.api("POST", ctx.board.enc(e.slug) + "/restore", {}).then(function () {
      announce("Restored " + e.title + ". Agents see it again.");
      load(false);
      q.focus();
    }, function (err) {
      btn.disabled = false;
      announce("Couldn't restore " + e.title + ": " + err.message);
    });
  }

  function draw(say) {
    kinds.querySelectorAll("button").forEach(function (b) {
      b.setAttribute("aria-pressed", b.dataset.kind === st.kind ? "true" : "false");
    });
    removed.setAttribute("aria-pressed", st.removed ? "true" : "false");
    tagOptions();
    var shownRows = rows(), total = (all || []).length;
    var key = JSON.stringify([all, found, error, st, shownRows.length]);
    if (key === sig) return;
    sig = key;
    var active = document.activeElement, k = active && list.contains(active) ? active.dataset.k : null;
    if (error && !all) {
      count.textContent = "Couldn't load the knowledge base: " + error;
      list.replaceChildren();
      more.hidden = true;
      return;
    }
    if (!all) { count.textContent = "Loading…"; more.hidden = true; return; }
    var filtered = !!(st.q || st.kind || st.tag || (st.claimed && !st.removed));
    if (!total && !st.removed && !filtered) {
      count.textContent = "";
      list.replaceChildren();
      more.hidden = true;
      list.hidden = true;
      if (!body.querySelector(".kb-empty")) body.append(emptyState(ctx));
      return;
    }
    var empty = body.querySelector(".kb-empty");
    if (empty) empty.remove();
    list.hidden = false;
    var what = st.removed ? "removed " : "";
    count.textContent = filtered ? shownRows.length + " of " + plural(total, what + "entry", what + "entries") + " match"
      : plural(total, what + "entry", what + "entries");
    var page = shownRows.slice(0, st.shown);
    list.replaceChildren.apply(list, page.map(row));
    if (!shownRows.length) {
      var none = el("li", "kb-none");
      none.append(st.removed && !filtered ? "No removed entries." : "No entries match. ");
      if (filtered) {
        var clear = button("Clear search and filters", "link", "clear");
        clear.addEventListener("click", function () { st.q = ""; st.kind = ""; st.tag = ""; st.claimed = false; q.value = ""; load(true); q.focus(); });
        none.append(clear);
      }
      list.append(none);
    }
    more.hidden = shownRows.length <= st.shown;
    more.textContent = "Show " + Math.min(PAGE, shownRows.length - st.shown) + " more (" + page.length + " of " +
      shownRows.length + " shown)";
    var wasBack = !!back;
    if (back) { k = "row:" + back; back = ""; }
    if (k) {
      var again = list.querySelector('[data-k="' + k.replace(/"/g, "") + '"]');
      if (again) {
        again.focus({ preventScroll: !wasBack });
        if (wasBack) again.scrollIntoView({ block: "center" });
      }
      else if (k.indexOf("row:") === 0) q.focus();
    }
    if (say) announce(count.textContent);
  }

  // Back from an entry: its row takes focus once the rows are there.
  var back = ctx.focus ? st.from : "";
  st.from = "";
  draw(false);
  load(false);
  if (ctx.focus && !back) setTimeout(function () { q.focus(); }, 0);
  return { project: ctx.project, refresh: function () { load(false); } };
}
