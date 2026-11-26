// PM local board: spots a board server that runs older code than this page (it was started
// before a merge, so it serves new static files from disk but answers with
// old Python). Self-contained on purpose: a classic script with its own
// /api/info poll, a fetch wrapper and its own banner.
//
// * /api/info's `build` changes between polls -> reload the page once.
// * an API route the page asked for answers 404 "not found: /api/..." while
//   /api/info still answers -> banner telling the user to run
//   `pm serve --ensure`, instead of "reconnecting" forever.
(function () {
  "use strict";
  var POLL_MS = 15000;
  var KEY = "pm-board-reloaded-for";
  var realFetch = window.fetch.bind(window);
  var known; // build seen at the first answered poll (null: none reported)
  var banner = null;

  function info() {
    return realFetch("/api/info", { cache: "no-store",
                                    headers: { "Accept": "application/json" } })
      .then(function (r) { return r.ok ? r.json() : null; })
      .catch(function () { return null; });
  }

  function reloadedFor() {
    try { return window.sessionStorage.getItem(KEY); } catch (e) { return null; }
  }

  function remember(build) {
    try { window.sessionStorage.setItem(KEY, build); } catch (e) { /* ok */ }
  }

  function check() {
    return info().then(function (data) {
      if (!data) return;
      var build = data.build || null;
      if (known === undefined) { known = build; return; }
      if (build && build !== known && reloadedFor() !== build) {
        remember(build); // once per build, so a reload can never loop
        window.location.reload();
      }
    });
  }

  function showBanner() {
    if (banner) return;
    banner = document.createElement("div");
    banner.className = "stale-banner";
    banner.setAttribute("role", "alert");
    var code = document.createElement("code");
    code.textContent = "pm serve --ensure";
    banner.appendChild(document.createTextNode(
      "The board server is out of date; run "));
    banner.appendChild(code);
    var top = document.querySelector("header.top");
    if (top) top.insertAdjacentElement("afterend", banner);
    else document.body.insertBefore(banner, document.body.firstChild);
    document.documentElement.classList.add("pm-stale");
  }

  function routeMissing(url) {
    // Only 404s for a route this server doesn't know ("not found: /api/..."),
    // not for a task or project that's gone.
    return url.origin === window.location.origin &&
      url.pathname.indexOf("/api/") === 0 && url.pathname !== "/api/info";
  }

  window.fetch = function (input, opts) {
    var p = realFetch(input, opts);
    p.then(function (r) {
      if (r.status !== 404 || banner) return;
      var url;
      try { url = new URL(r.url || String(input && input.url || input),
                          window.location.href); } catch (e) { return; }
      if (!routeMissing(url)) return;
      r.clone().json().then(function (d) {
        if (!d || typeof d.error !== "string" ||
            d.error.indexOf("not found: /api/") !== 0) return;
        return info().then(function (data) { if (data) showBanner(); });
      }).catch(function () { /* not JSON: not our server's 404 */ });
    }, function () { /* the caller handles network errors */ });
    return p;
  };

  check();
  window.setInterval(function () { if (!document.hidden) check(); }, POLL_MS);
  document.addEventListener("visibilitychange", function () {
    if (!document.hidden) check();
  });
})();
