// The Insights mock, second design (docs/design/insights-2.md). Plain script,
// no modules (they do not load from file://). It renders the analyst's run
// (data.js) above the engine's findings (findings-data.js, drawn by
// findings.js with the first design), so the design can be judged on real
// content; the build writes its own modules on the board's helpers.
// Hash: #state=real|none|running|failed|acted|dialogue &mode=light|dark
// &open=<insight key> (its evidence open) &bare=1 (hides the mock bar).
(function () {
  "use strict";
  var D = MOCK_INSIGHTS;
  var KINDS = { file_task: "Opens New task, filled in: ", convention: "Opens New knowledge base entry (a convention), filled in: ", roadmap_goal: "Opens Add a goal on the Roadmap, filled in: ", setting: "Opens Settings at: " };

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
  function button(text, cls, onClick) {
    var b = el("button", cls, text);
    b.type = "button";
    if (onClick) b.addEventListener("click", onClick);
    return b;
  }
  function toast(text) { window.mockToast(text); }
  function plural(n, one, many) { return n + " " + (n === 1 ? one : (many || one + "s")); }
  function andList(xs) { return xs.length < 2 ? xs.join("") : xs.slice(0, -1).join(", ") + " and " + xs[xs.length - 1]; }

  // Prose with cited figures: {{text|receipt}} becomes a link to the receipt.
  function prose(p, text, ins, art) {
    var re = /\{\{([^|}]+)\|([a-z0-9]+)\}\}/g, last = 0, m;
    while ((m = re.exec(text))) {
      p.append(text.slice(last, m.index));
      var a = el("a", "ins-cite", m[1]);
      a.href = "#rcpt-" + m[2];
      a.dataset.rcpt = m[2];
      a.addEventListener("click", function (e) { e.preventDefault(); showReceipt(art, this); });
      p.append(a);
      last = re.lastIndex;
    }
    p.append(text.slice(last));
    return p;
  }
  function showReceipt(art, cite) {
    var id = cite.dataset.rcpt, page = document.getElementById("insights-view");
    var target = page.querySelector("#rcpt-" + id);
    if (!target) return;
    var owner = target.closest(".ins");
    openEvidence(owner, true);
    page.querySelectorAll(".rcpt[data-hit]").forEach(function (r) { r.removeAttribute("data-hit"); });
    page.querySelectorAll("a.ins-cite[aria-current]").forEach(function (c) { c.removeAttribute("aria-current"); });
    target.dataset.hit = "true";
    cite.setAttribute("aria-current", "true");
    target.focus({ preventScroll: true });
    target.scrollIntoView({ block: "nearest", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  }
  function openEvidence(art, open) {
    var box = art.querySelector(".ins-ev"), b = art.querySelector(".ins-ev-toggle");
    if (!box) return;
    box.hidden = !open;
    b.setAttribute("aria-expanded", String(open));
  }

  // What the insight rests on, in one line: the receipts' kinds.
  function sources(ins) {
    var n = {}, order = [];
    ins.receipts.forEach(function (r) { if (!n[r.type]) { n[r.type] = 0; order.push(r.type); } n[r.type]++; });
    var words = { qa: ["QA report", "QA reports"], sprints: ["sprint figures", "sprint figures"], finding: ["finding below", "findings below"], kb: ["knowledge base entry", "knowledge base entries"], repo: ["place in the code", "places in the code"], doc: ["doc", "docs"] };
    return "Rests on " + andList(order.map(function (t) { return t === "sprints" ? words[t][0] : plural(n[t], words[t][0], words[t][1]); })) + ".";
  }

  function receipt(r) {
    var li = el("li", "rcpt");
    li.id = "rcpt-" + r.id;
    li.tabIndex = -1;
    var body = el("div", "rcpt-body");
    body.append(el("p", "rcpt-title", r.title));
    var where = el("p", "rcpt-where");
    if (r.finding) {
      var a = el("a", null, r.where);
      a.href = "#finding-" + r.finding.replace(/[^a-z0-9]+/gi, "-");
      a.addEventListener("click", function (e) {
        e.preventDefault();
        var f = document.getElementById(a.hash.slice(1));
        if (!f) return;
        document.querySelectorAll(".fnd[data-hit]").forEach(function (x) { x.removeAttribute("data-hit"); });
        f.dataset.hit = "true";
        f.scrollIntoView({ block: "center" });
        f.focus({ preventScroll: true });
      });
      where.append(a);
    } else if (r.type === "kb") {
      var k = el("a", null, r.where);
      k.href = "#";
      k.addEventListener("click", function (e) { e.preventDefault(); toast("Opens the knowledge base entry " + r.where.split(",")[0]); });
      where.append(k);
    } else if (r.type === "qa" || r.type === "doc" || r.type === "repo") {
      var d = el("a", null, r.where);
      d.href = "#";
      d.addEventListener("click", function (e) { e.preventDefault(); toast("Opens " + r.where + " (in the repository, at that line)"); });
      where.append(d);
    } else where.append(r.where);
    body.append(where);
    if (r.quote) body.append(el("blockquote", "rcpt-quote", r.quote));
    li.append(el("span", "rcpt-kind", r.kind), body);
    return li;
  }

  function actionButton(a) {
    return button(a.label, null, function () { toast(KINDS[a.kind] + a.title + ". Nothing is saved until you confirm there."); });
  }

  // The push-back form: Dismiss or This is wrong, with the reason.
  function pushBack(art, ins, kind) {
    var old = art.querySelector(".ins-why-form");
    if (old) old.remove();
    var f = el("form", "ins-why-form"), id = "why-" + ins.key + "-" + kind;
    var lab = el("label", null, kind === "wrong" ? "What is wrong with it?" : "Why dismiss it?");
    lab.htmlFor = id;
    var ta = el("textarea"); ta.id = id; ta.required = kind === "wrong";
    var hint = el("p", "hint", kind === "wrong"
      ? "Saved to the knowledge base as a correction (analyst-corrections). The analyst reads it on every run and must not repeat the claim."
      : "The analyst will not raise this again unless its evidence changes, and then it says what changed.");
    hint.id = id + "-hint"; ta.setAttribute("aria-describedby", hint.id);
    var row = el("div", "row");
    row.append(button("Cancel", null, function () { f.remove(); art.querySelector(kind === "wrong" ? ".ins-wrong" : ".ins-dismiss").focus(); }),
      button(kind === "wrong" ? "Mark as wrong" : "Dismiss", "primary", function () { toast(kind === "wrong" ? "Marked as wrong; saved as a correction" : "Dismissed"); f.remove(); }));
    f.append(lab, ta, hint, row);
    f.addEventListener("submit", function (e) { e.preventDefault(); });
    art.querySelector(".ins-foot").after(f);
    ta.focus();
  }

  function talk(ins, thread) {
    var box = el("section", "ins-talk"), hid = "talk-" + ins.key;
    box.setAttribute("aria-labelledby", hid);
    var h = el("h4", "sr-only", "Questions about this insight"); h.id = hid;
    box.append(h);
    if (thread && thread.length) {
      var ol = el("ol");
      thread.forEach(function (m) {
        var li = el("li", "ins-msg"); li.dataset.who = m.who;
        var who = el("p", "ins-msg-who");
        who.append(el("strong", null, m.who === "you" ? "You" : "Analyst"), ", " + m.at + (m.who === "you" ? "" : ", from the same evidence"));
        li.append(who, prose(el("p", "ins-msg-text"), m.text, ins, null));
        ol.append(li);
      });
      box.append(ol);
    }
    var form = el("form", "ins-ask"), inp = el("input");
    inp.type = "text"; inp.placeholder = "Ask the analyst about this insight"; inp.setAttribute("aria-label", "Ask the analyst about this insight");
    form.append(inp, button("Ask", null, function () { toast("Sends the question; the analyst answers here, from the same evidence (a short run, like the Roadmap's)"); }));
    form.addEventListener("submit", function (e) { e.preventDefault(); });
    box.append(form, el("p", "hint", "Answers cite the same evidence. Up to 5 questions per insight; then file a task or ask the PM."));
    return box;
  }

  function insight(ins, st) {
    var li = el("li"), art = el("article", "ins"), hid = "ins-h-" + ins.key;
    art.setAttribute("aria-labelledby", hid);
    li.append(art);
    var acted = st.state === "acted" ? D.acted[ins.key] : null;
    if (acted && (acted.dismissed || acted.wrong)) {
      art.dataset.folded = acted.wrong ? "wrong" : "dismissed";
      var fold = el("div", "ins-fold"), h = el("h3", null, ins.headline); h.id = hid;
      var what = el("span", "ins-fold-what", acted.wrong ? "You marked this wrong on " + acted.on : "You dismissed this on " + acted.on);
      var why = el("p", "ins-fold-why");
      why.append(acted.wrong ? "Saved as a correction in the knowledge base (" : "Your reason: ");
      if (acted.wrong) { var k = el("a", null, acted.kb); k.href = "#"; why.append(k, "): "); }
      why.append(el("q", null, acted.reason || acted.wrong || acted.dismissed));
      fold.append(what, el("span", "spacer"), button("Undo", "quiet", function () { toast("Undo: the insight shows again"); }), h, why);
      art.append(fold);
      return li;
    }
    var grid = el("div", "ins-grid"), main = el("div", "ins-main");
    grid.dataset.trend = ins.trend ? "yes" : "none";
    var h3 = el("h3", null, ins.headline); h3.id = hid;
    art.append(h3, el("p", "ins-src", sources(ins)));
    main.append(prose(el("p", "ins-p"), ins.facts, ins, art));
    var why = el("p", "ins-p ins-why"); why.append(el("span", "ins-run-in", "Why. "));
    main.append(prose(why, ins.why, ins, art));
    var ch = el("p", "ins-p ins-change"); ch.append(el("span", "ins-run-in", "What to change. "));
    main.append(prose(ch, ins.change, ins, art));
    grid.append(main);
    if (ins.trend) { var aside = el("div", "ins-aside"); aside.append(window.drawTrend(ins.trend)); grid.append(aside); }
    art.append(grid);

    var foot = el("div", "ins-foot");
    if (acted && acted.done === "task") {
      var p = el("p", "ins-done"), a = el("a", null, acted.slug); a.href = "#";
      var badge = el("span", "badge", "Backlog"); badge.dataset.tone = "neutral";
      p.append("Filed as ", a, " on " + acted.on + ".", badge);
      main.append(p);
    } else if (acted && acted.done === "convention") {
      var p2 = el("p", "ins-done"), a2 = el("a", null, acted.slug); a2.href = "#";
      p2.append("Added as the convention ", a2, " on " + acted.on + "; briefs include it from now on.");
      main.append(p2);
      foot.append(actionButton(ins.actions[0]));
    } else ins.actions.forEach(function (x) { foot.append(actionButton(x)); });
    var talking = st.state === "dialogue" && D.dialogue.key === ins.key;
    var ask = button("Ask about this", null, function () {
      var t = art.querySelector(".ins-talk");
      if (!t) { t = talk(ins, []); art.querySelector(".ins-ev").before(t); }
      t.querySelector("input").focus();
    });
    foot.append(ask, el("span", "spacer"));
    var evb = button("Evidence (" + ins.receipts.length + ")", "quiet ins-ev-toggle ins-quiet");
    evb.append(Object.assign(el("span", "chev", "▾"), { ariaHidden: "true" }));
    evb.setAttribute("aria-expanded", "false");
    evb.setAttribute("aria-controls", "ev-" + ins.key);
    evb.addEventListener("click", function () { openEvidence(art, evb.getAttribute("aria-expanded") !== "true"); });
    foot.append(evb,
      button("Dismiss", "quiet ins-dismiss ins-quiet", function () { pushBack(art, ins, "dismiss"); }),
      button("This is wrong", "quiet ins-wrong ins-quiet", function () { pushBack(art, ins, "wrong"); }));
    art.append(foot);
    if (talking) art.append(talk(ins, D.dialogue.thread));
    var ev = el("div", "ins-ev"); ev.id = "ev-" + ins.key; ev.hidden = true;
    var ol = el("ol"); ins.receipts.forEach(function (r) { ol.append(receipt(r)); });
    ev.append(ol, el("p", "ins-ev-foot", "Written by the analyst from these records; pm checked that each figure is in its receipt before the insight was shown."));
    art.append(ev);
    if (st.open === ins.key) openEvidence(art, true);
    return li;
  }

  function head(root, st) {
    var h = el("div", "page-head"), t = el("div", "page-head-titles"), h2 = el("h2", null, "Insights");
    h2.id = "insights-title"; h2.tabIndex = -1;
    var sub = el("p", "page-head-sub ins-sub");
    if (st.state === "none") sub.textContent = "Conclusions about how this project goes, written by an AI analyst from the project's own records. None yet.";
    else {
      sub.append(el("strong", null, plural(D.insights.length, "conclusion")), " the analyst, an AI, drew on " + D.run.at + " from " + D.run.read + ". Every figure links to where it comes from.");
    }
    t.append(h2, sub);
    var acts = el("div", "page-head-acts ins-head-acts");
    var again = button(st.state === "none" ? "Write insights now" : "Look again", st.state === "none" ? "primary" : null, function () { toast("Starts the analyst (pm insights write): it reads the project and replaces these when it finishes"); });
    if (st.state === "running") { again.disabled = true; again.title = "The analyst is already reading"; }
    if (st.state !== "none") acts.append(again);
    h.append(t, acts);
    root.append(h);
    if (st.state === "running") {
      var r = el("div", "ins-run"); r.dataset.state = "running"; r.setAttribute("role", "status");
      var p = el("p"); p.append("The analyst is reading the project: QA reports, 4 of 7. ", el("span", "ins-run-sub", "Started 2 minutes ago. The insights below are from " + D.run.at + "; the new ones replace them when it finishes."));
      r.append(el("span", "ins-pulse"), p);
      root.append(r);
    }
    if (st.state === "failed") {
      var f = el("div", "ins-run"); f.dataset.state = "failed"; f.setAttribute("role", "alert");
      var fp = el("p"); fp.append("The analyst stopped before it finished: it reached its limit of 40 turns. ", el("span", "ins-run-sub", "Nothing it wrote was kept. The insights below are from " + D.run.at + "."));
      f.append(fp, button("Open the log", "quiet", function () { toast("Opens the run's transcript"); }), button("Try again", null, function () { toast("Starts the analyst again"); }));
      root.append(f);
    }
  }

  function empty(root) {
    var box = el("div", "ins-empty");
    box.append(el("p", null, "The analyst reads this project's sprints, QA reports, knowledge base and the findings below, and writes three to five conclusions: what keeps happening, why, and what to change, each with the records it rests on."),
      button("Write insights now", "primary", function () { toast("Starts the analyst"); }),
      el("p", "hint", "It runs by itself when a sprint closes. It only writes here: it cannot change tasks, settings or code. It uses the assistant's model and budget (Settings > Assistant)."));
    root.append(box);
  }

  function findings(root, st) {
    var sec = el("section", "ins-findings"), hd = el("div", "ins-findings-head"), t = el("div");
    sec.setAttribute("aria-labelledby", "fnd-title");
    var h = el("h2", null, "Findings"); h.id = "fnd-title";
    t.append(h, el("p", null, plural(FINDINGS.findings.length, "thing") + " the engine counted in all sprints. " + (st.state === "none" ? "They are facts, not conclusions: the analyst reads them, with the rest of the project, to write insights." : "They are facts, not conclusions; the insights above cite them.")));
    var win = el("div", "segmented"); win.setAttribute("role", "group"); win.setAttribute("aria-label", "Time window");
    [["This sprint", false], ["Last 3 sprints", false], ["All sprints", true]].forEach(function (w) {
      var b = button(w[0], null, function () { toast("Changes the findings' window; the insights stay as written"); });
      b.setAttribute("aria-pressed", String(w[1])); win.append(b);
    });
    hd.append(t, win);
    sec.append(hd);
    window.renderFindings(sec, FINDINGS);
    root.append(sec);
  }

  function render(st) {
    var root = document.getElementById("insights-view");
    root.textContent = "";
    head(root, st);
    if (st.state === "none") empty(root);
    else {
      var ol = el("ol", "ins-list");
      ol.setAttribute("aria-label", "Insights, most important first");
      if (st.state === "running") ol.dataset.stale = "true";
      D.insights.forEach(function (ins) { ol.append(insight(ins, st)); });
      root.append(ol);
    }
    findings(root, st);
  }

  // ------------------------------------------------------------ mock frame
  var timer = null;
  window.mockToast = function (text) {
    var t = document.getElementById("mock-toast");
    t.textContent = text; t.hidden = false;
    clearTimeout(timer);
    timer = setTimeout(function () { t.hidden = true; }, 3600);
  };
  var STATES = ["real", "none", "running", "failed", "acted", "dialogue"];
  function readHash() {
    var o = { state: "real", mode: "system", open: "", bare: "" };
    location.hash.replace(/^#/, "").split("&").forEach(function (kv) { var p = kv.split("="); if (p[0] && p[1] != null) o[p[0]] = decodeURIComponent(p[1]); });
    if (STATES.indexOf(o.state) < 0) o.state = "real";
    return o;
  }
  function setHash(c) {
    var o = readHash(); for (var k in c) o[k] = c[k];
    location.hash = ["state", "mode", "open", "bare"].filter(function (k) { return o[k]; }).map(function (k) { return k + "=" + o[k]; }).join("&");
  }
  function applyMode(mode) {
    var r = document.documentElement;
    if (mode === "light" || mode === "dark") r.setAttribute("data-theme", mode); else r.removeAttribute("data-theme");
    document.querySelectorAll("[data-theme-choice]").forEach(function (b) { b.setAttribute("aria-pressed", String(b.getAttribute("data-theme-choice") === (mode === "light" || mode === "dark" ? mode : "system"))); });
  }
  var PHONE = window.matchMedia("(max-width: 640px)"), kind = null;
  function mountHeader() {
    var k = PHONE.matches ? "phone" : "desk";
    if (k === kind) return;
    kind = k;
    var old = document.querySelector("header.top");
    var node = document.getElementById("header-" + k).content.firstElementChild.cloneNode(true);
    if (old) old.replaceWith(node); else document.getElementById("mock-bar").after(node);
    document.documentElement.style.setProperty("--top-h", k === "phone" ? "57px" : "45px");
    node.querySelectorAll("[data-theme-choice]").forEach(function (b) { b.addEventListener("click", function () { setHash({ mode: b.getAttribute("data-theme-choice") }); }); });
    var combo = node.querySelector("#project-combo"); if (combo) combo.value = "servicepm";
    node.querySelectorAll("a").forEach(function (a) { a.addEventListener("click", function (e) { e.preventDefault(); }); });
    applyMode(readHash().mode);
  }
  function update() {
    var o = readHash();
    document.getElementById("mock-bar").hidden = !!o.bare;
    applyMode(o.mode);
    document.getElementById("mock-state").value = o.state;
    document.getElementById("mock-mode").value = o.mode;
    render(o);
  }
  document.addEventListener("DOMContentLoaded", function () {
    mountHeader();
    PHONE.addEventListener("change", mountHeader);
    ["state", "mode"].forEach(function (k) {
      document.getElementById("mock-" + k).addEventListener("change", function (e) { var c = {}; c[k] = e.target.value; setHash(c); });
    });
    window.addEventListener("hashchange", update);
    update();
  });
})();
