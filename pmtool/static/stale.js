// PM local board: keeps the page on the code the server runs. A classic
// script on purpose, not a module: it must work even when the modules fail
// to load because the page and the server come from different code.
// * /api/info's `build` changes (the server restarted itself or was
//   restarted) -> reload, at most once per build, when safe: no dialog,
//   menu or drag, no typed text, nothing focused in a form, the user idle a
//   few seconds. URL, scroll, sprint, Needs you, Activity and the focused
//   card are kept (sessionStorage), "Board updated" is announced. Until
//   then a note "A new version of the board is ready" with Reload shows (a
//   manual popover, moved into the top-most modal dialog while one is open;
//   it never takes the focus and warns when a reload would lose text).
// * Typed text: what the user typed (trusted input events) that differs
//   from what the field held, never what scripts set. It stops counting
//   when emptied or on "pm-draft-saved". Not drafts: comboboxes,
//   data-draft="none"; data-draft="kept": the page keeps it itself.
// * /api/build `stale`: a `pm serve --ensure` server restarts itself
//   (`self_restart`): "Updating the board…" while `restarting`. After a
//   grace period a banner says why it can't: it runs in a terminal, its new
//   code failed to start (`restart_error`), it has been `waiting` long (a
//   merge), or it is older code (no `self_restart`, or a route answers 404
//   "not found: /api/...") -> run `pm serve --ensure`.
// Timings can be overridden by setting window.pmRefreshTiming first (tests).
(function () {
  "use strict";
  var T = window.pmRefreshTiming || {};
  var POLL_MS = T.pollMs || 15000;        // build check while all is well
  var RETRY_MS = T.retryMs || 1000;       // first retry after a failed request
  var STALE_MS = T.staleMs || 20000;      // stale this long -> the banner
  var WAIT_MS = T.waitMs || 120000;       // waiting for a merge this long -> the banner
  var IDLE_MS = T.idleMs || 4000;         // no input this long -> may reload
  var SAFE_MS = T.safeMs || 1000;         // re-check safety while waiting
  var RESTORE_MAX_MS = 60000;
  var KEY = "pm-board-reloaded-for";
  var RESTORE_KEY = "pm-board-restore";
  var TEXT_TYPES = /^(text|search|email|url|tel|number|password)$/;
  var realFetch = window.fetch.bind(window);
  var known;            // build seen at the first answered poll (null: none)
  var pending = null;   // a newer build the page should reload for
  var banner = null, note = null, updating = null;
  var staleSince = null, routeMissing = false;
  var timer = null, dueAt = 0, failures = 0, checking = false;
  var safeTimer = null, reloading = false;
  var lastInput = 0, pointerDown = false, dragging = false;
  var edited = new Map(); // field the user typed in -> its text before that
  var POPOVER = typeof HTMLElement !== "undefined" && "popover" in HTMLElement.prototype;

  function store(get, k, v) {
    try {
      if (get) return window.sessionStorage.getItem(k);
      if (v === null) window.sessionStorage.removeItem(k);
      else window.sessionStorage.setItem(k, v);
    } catch (e) { /* storage blocked: no memory across reloads */ }
    return null;
  }
  function getJSON(path) {
    return realFetch(path, { cache: "no-store", headers: { "Accept": "application/json" } })
      .then(function (r) { return r.ok ? r.json() : false; })
      .catch(function () { return null; }); // null: unreachable; false: refused
  }
  function schedule(ms) {
    if (timer) clearTimeout(timer);
    dueAt = Date.now() + ms;
    timer = setTimeout(check, ms);
  }

  // Check soon (a request failed: the server may be restarting).
  function soon() {
    if (!timer || dueAt - Date.now() > RETRY_MS) schedule(RETRY_MS);
  }

  function check() {
    timer = null;
    if (document.hidden || checking || reloading) return;
    checking = true;
    getJSON("/api/info").then(function (data) {
      if (!data) {
        failures++;
        schedule(Math.min(POLL_MS, RETRY_MS * Math.pow(2, failures - 1)));
        return;
      }
      failures = 0;
      var build = data.build || null;
      if (known === undefined) known = build;
      if (build && build !== known && build !== pending) newBuild(build);
      if (pending) { schedule(POLL_MS); return; }
      return getJSON("/api/build").then(function (b) {
        if (b && b.stale) staleSince = staleSince || Date.now();
        else if (b && !routeMissing) staleSince = null;
        var soonNow = !!(b && b.stale && b.self_restart && b.restarting && !b.restart_error);
        showUpdating(soonNow);
        var why = staleSince && Date.now() - staleSince >= STALE_MS ? bannerText(b) : null;
        if (why) showBanner(why); else if (b && !routeMissing) hideBanner();
        schedule(soonNow ? RETRY_MS : staleSince && !banner ? Math.min(POLL_MS, STALE_MS / 4) : POLL_MS);
      });
    }).then(function () { checking = false; }, function () { checking = false; schedule(POLL_MS); });
  }
  function newBuild(build) {
    pending = build;
    staleSince = null;
    routeMissing = false;
    hideBanner();
    showUpdating(false);
    if (store(true, KEY) === build) { showNote(); return; } // never twice per build
    if (!safeReason()) { reload(); return; }
    showNote();
    if (!safeTimer) safeTimer = setInterval(function () { if (!safeReason()) reload(); else label(); }, SAFE_MS);
  }

  // Why a reload now would lose something, or "" when it wouldn't.
  function safeReason() {
    if (document.querySelector("dialog[open]")) return "dialog";
    if (menuOpen()) return "menu";
    if (dragging || pointerDown || document.querySelector(".dragging")) return "drag";
    if (formFocused()) return "focus";
    if (typed()) return "typed";
    if (document.querySelector(".card.saving")) return "saving";
    var toast = document.getElementById("undo-toast");
    if (toast && !toast.hidden) return "undo";
    if (window.getSelection && String(window.getSelection())) return "selection";
    if (!document.hidden && Date.now() - lastInput < IDLE_MS) return "busy";
    return "";
  }
  function shown(n) { return !n.hidden && n.getClientRects().length > 0; }

  function menuOpen() {
    var menus = document.querySelectorAll('[role="menu"], [role="listbox"]');
    for (var i = 0; i < menus.length; i++) if (shown(menus[i])) return true;
    if (document.querySelector('[aria-haspopup]:not([aria-haspopup="dialog"])[aria-expanded="true"],' +
                               ' #filters-toggle[aria-expanded="true"]')) return true;
    try { if (document.querySelector(":popover-open:not(.refresh-ready)")) return true; } catch (e) { /* old */ }
    return false;
  }
  function formFocused() {
    var a = document.activeElement;
    return !!(a && a !== document.body && a.matches && (a.isContentEditable || a.matches("textarea, select") ||
              (a.tagName === "INPUT" && TEXT_TYPES.test(a.type))));
  }
  function valueOf(f) {
    if (f.isContentEditable) return f.textContent.trim();
    if (f.tagName === "INPUT" && !TEXT_TYPES.test(f.type)) return null;
    return f.value;
  }

  // A field whose typed text is a draft (see the top of the file).
  function draftField(f) {
    return !!(f && f.matches && (f.isContentEditable || f.matches("textarea, input")) &&
              valueOf(f) !== null && !f.closest('[role="combobox"], [data-draft="none"]'));
  }
  function edit(e) {
    var f = e.target;
    if (!e.isTrusted || edited.has(f) || !draftField(f)) return;
    edited.set(f, e.type === "beforeinput" ? valueOf(f) || "" : ""); // no beforeinput: ""
  }

  // The fields holding text the user typed and hasn't saved, now shown.
  function typedFields() {
    var out = [];
    edited.forEach(function (was, f) {
      if (!f.isConnected) { edited.delete(f); return; }
      var v = valueOf(f);
      if (!v || v === was || f.closest("dialog:not([open])") || !shown(f)) return;
      out.push(f);
    });
    return out;
  }
  function typed() { return typedFields().length > 0; }
  function saved(e) {
    edited.forEach(function (was, f) { if (e.target === f || e.target.contains(f)) edited.delete(f); });
    label();
  }
  function reload() {
    if (reloading) return;
    reloading = true;
    if (safeTimer) { clearInterval(safeTimer); safeTimer = null; }
    if (pending) store(false, KEY, pending);
    store(false, RESTORE_KEY, JSON.stringify(viewState()));
    window.location.reload();
  }
  function viewState() {
    var s = { at: Date.now(), build: pending, x: window.scrollX, y: window.scrollY,
              scroll: {}, focus: focusInfo() };
    var b = document.getElementById("board");
    if (b) s.scroll["#board"] = [b.scrollLeft, b.scrollTop];
    var lanes = document.querySelectorAll(".lane[data-status]");
    for (var i = 0; i < lanes.length; i++) s.scroll["lane:" + lanes[i].dataset.status] = [lanes[i].scrollLeft, lanes[i].scrollTop];
    var sprint = document.getElementById("sprint");
    if (sprint && !document.getElementById("sprint-wrap").hidden) s.sprint = sprint.value;
    s.toggles = {};
    [["needs", "aria-pressed"], ["activity-toggle", "aria-expanded"]].forEach(function (p) {
      var n = document.getElementById(p[0]);
      if (n && shown(n)) s.toggles[p[0]] = [p[1], n.getAttribute(p[1])];
    });
    return s;
  }
  function focusInfo() {
    var a = document.activeElement;
    if (!a || a === document.body || !a.closest) return null;
    var c = a.closest(".card[data-id]");
    if (c) return { card: c.dataset.id, cls: a.classList[0] || null };
    if (a.id && !/^card-/.test(a.id)) return { id: a.id };
    return null;
  }
  function scrollEl(key) {
    if (key === "#board") return document.getElementById("board");
    var m = /^lane:(.*)$/.exec(key);
    if (!m) return null;
    var lanes = document.querySelectorAll(".lane[data-status]");
    for (var i = 0; i < lanes.length; i++) if (lanes[i].dataset.status === m[1]) return lanes[i];
    return null;
  }
  function restore() {
    var raw = store(true, RESTORE_KEY), s = null;
    if (!raw) return;
    store(false, RESTORE_KEY, null);
    try { s = JSON.parse(raw); } catch (e) { return; }
    if (!s || !(Date.now() - s.at < RESTORE_MAX_MS)) return;
    var waited = 0;
    (function wait() {
      var live = document.getElementById("live");
      if ((live && live.dataset.state === "live") || waited >= 10000) return apply(s);
      waited += 100;
      setTimeout(wait, 100);
    })();
  }
  function apply(s) {
    var sprint = document.getElementById("sprint");
    if (s.sprint && sprint && sprint.value !== s.sprint &&
        Array.prototype.some.call(sprint.options, function (o) { return o.value === s.sprint; })) {
      sprint.value = s.sprint;
      sprint.dispatchEvent(new Event("change", { bubbles: true }));
    }
    Object.keys(s.toggles || {}).forEach(function (id) {
      var n = document.getElementById(id), want = s.toggles[id];
      if (n && shown(n) && n.getAttribute(want[0]) !== want[1]) n.click();
    });
    requestAnimationFrame(function () {
      var f = s.focus, target = null;
      if (f && f.card) {
        var cards = document.querySelectorAll(".card[data-id]");
        for (var i = 0; i < cards.length; i++) {
          if (cards[i].dataset.id !== String(f.card)) continue;
          target = (f.cls && cards[i].querySelector("." + f.cls.replace(/[^\w-]/g, ""))) ||
                   cards[i].querySelector(".card-title");
          break;
        }
      } else if (f && f.id) target = document.getElementById(f.id);
      if (target) target.focus({ preventScroll: true });
      Object.keys(s.scroll || {}).forEach(function (k) {
        var n = scrollEl(k);
        if (n) { n.scrollLeft = s.scroll[k][0]; n.scrollTop = s.scroll[k][1]; }
      });
      window.scrollTo(s.x || 0, s.y || 0);
      say("Board updated");
    });
  }

  function say(msg) {
    var n = document.getElementById("announcer");
    if (!n) return;
    n.textContent = ""; setTimeout(function () { n.textContent = msg; }, 60);
  }

  function showNote() {
    if (!note) {
      note = document.createElement("div");
      note.className = "refresh-ready";
      note.setAttribute("role", "status");
      if (POPOVER) note.setAttribute("popover", "manual");
      var text = document.createElement("span"), btn = document.createElement("button");
      btn.type = "button"; btn.className = "primary";
      btn.textContent = "Reload";
      btn.addEventListener("click", reload);
      note.append(text, btn);
      // Follow the dialogs: into the top-most modal one, back to the body.
      new MutationObserver(place).observe(document.body,
        { subtree: true, attributes: true, attributeFilter: ["open"] });
    }
    place();
  }

  function modal(d) { try { return d.matches(":modal"); } catch (e) { return false; } } // none: not inert

  // The modal dialog on top (the one holding the focus, else the last
  // open), or null: everything outside it is inert.
  function topModal() {
    var open = document.querySelectorAll("dialog[open]"), top = null;
    for (var i = 0; i < open.length; i++) {
      if (!modal(open[i])) continue;
      if (open[i].contains(document.activeElement)) return open[i];
      top = open[i];
    }
    return top;
  }

  function place() {
    if (!note || reloading) return;
    var host = topModal() || document.body;
    if (note.parentNode !== host) {
      var had = note.contains(document.activeElement);
      host.appendChild(note); // moving it hides the popover: shown again below
      if (had) note.lastChild.focus({ preventScroll: true });
    }
    if (POPOVER && !note.matches(":popover-open")) try { note.showPopover(); } catch (e) { /* gone */ }
    label();
  }

  function label() {
    if (!note) return;
    var lost = typedFields().some(function (f) { return !f.closest('[data-draft="kept"]'); });
    var t = "A new version of the board is ready." + (lost ? " Reloading now loses the text you typed." : "");
    if (note.firstChild.textContent !== t) note.firstChild.textContent = t;
  }

  // [text, then "pm serve --ensure" and "." when it helps] for the banner,
  // or null while the server fixes it by itself.
  function bannerText(b) {
    if (!b || !b.stale || !("self_restart" in b)) // or a server from before self-restarts
      return b && !b.stale && !routeMissing ? null : ["The board server is out of date; run ", ""];
    if (b.restart_error) return ["The board server could not move to the new code and still runs the old code: " +
      b.restart_error + ". It tries again when the code changes, or run ", "."];
    if (!b.self_restart) return ["The board server is out of date: it runs in a terminal (pm serve), " +
      "which does not restart itself. Restart it, or run ", "."];
    return b.waiting && Date.now() - staleSince >= WAIT_MS ? ["The board server is waiting to update: " + b.waiting + "."] : null;
  }

  function showUpdating(on) {
    if ((!on || pending) && updating) { updating.remove(); updating = null; }
    if (!on || pending || updating) return;
    updating = document.createElement("div");
    updating.className = "refresh-ready updating";
    updating.setAttribute("role", "status");
    updating.textContent = "Updating the board…";
    document.body.appendChild(updating);
  }

  function showBanner(why) {
    if (banner && banner.dataset.why === why.join("|")) return;
    hideBanner();
    banner = document.createElement("div");
    banner.className = "stale-banner";
    banner.setAttribute("role", "alert");
    banner.dataset.why = why.join("|");
    banner.append(document.createTextNode(why[0]));
    if (why.length > 1) {
      var code = document.createElement("code");
      code.textContent = "pm serve --ensure";
      banner.append(code, document.createTextNode(why[1]));
    }
    var top = document.querySelector("header.top");
    if (top) top.insertAdjacentElement("afterend", banner);
    else document.body.insertBefore(banner, document.body.firstChild);
    document.documentElement.classList.add("pm-stale");
  }

  function hideBanner() {
    if (!banner) return;
    banner.remove(); banner = null;
    document.documentElement.classList.remove("pm-stale");
  }

  function isRouteMissing(url) {
    // Only 404s for a route this server doesn't know, not for a task that's gone.
    return url.origin === window.location.origin &&
      url.pathname.indexOf("/api/") === 0 && url.pathname !== "/api/info" &&
      url.pathname !== "/api/build";
  }

  window.fetch = function (input, opts) {
    var p = realFetch(input, opts);
    p.then(function (r) {
      if (r.status !== 404 || banner) return;
      var url;
      try { url = new URL(r.url || String(input && input.url || input), window.location.href); } catch (e) { return; }
      if (!isRouteMissing(url)) return;
      r.clone().json().then(function (d) {
        if (!d || typeof d.error !== "string" || d.error.indexOf("not found: /api/") !== 0) return;
        routeMissing = true;
        staleSince = staleSince || Date.now();
        soon();
      }).catch(function () { /* not JSON: not our server's 404 */ });
    }, function () { soon(); }); // the caller handles the error; we look for a restart
    return p;
  };

  function active(e) { lastInput = Date.now(); if (e && e.type === "input") { edit(e); if (note) label(); } }
  ["keydown", "input", "wheel", "pointermove", "touchstart", "scroll"].forEach(function (k) {
    window.addEventListener(k, active, { capture: true, passive: true });
  });
  window.addEventListener("pointerdown", function () { active(); pointerDown = true; }, true);
  ["pointerup", "pointercancel"].forEach(function (k) { window.addEventListener(k, function () { pointerDown = false; }, true); });
  window.addEventListener("dragstart", function () { dragging = true; }, true);
  ["dragend", "drop"].forEach(function (k) { window.addEventListener(k, function () { dragging = false; }, true); });
  document.addEventListener("visibilitychange", function () { if (!document.hidden) check(); });
  window.addEventListener("beforeinput", edit, true);
  document.addEventListener("pm-draft-saved", saved);
  window.pmBoardRefresh = { safeReason: safeReason, check: check };

  restore();
  check();
})();
